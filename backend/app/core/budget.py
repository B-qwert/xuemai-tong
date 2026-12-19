"""统一 API 调用预算管理。

★ 背景（阶段五教训）：
   阶段五实际调用 DeepSeek 约 29 次，超出原定 20 次限制。
   根因是多处脚本与智能体模块**各自独立计数**，没有共享机制：
   - `minimal_agent.py` 用自己的 `state["llm_call_count"]`
   - 各验证脚本各写一份循环
   - 重试与失败请求未统一计入
   - 脚本重启即重置计数

★ 本模块提供**轻量、可复用**的预算对象，区分三类预算：

   A. 任务预算（TaskBudget）—— 单次智能体任务
      LLM ≤ 3 次，工具 ≤ 6 次，重试 ≤ 1 次，总时长 ≤ 90 秒

   B. 批次预算（BatchBudget）—— 一次技术验证批次
      所有付费脚本共享同一份计数；支持落盘持久化，
      避免"重启脚本即重置"的漏洞。

   C. 零授权预算（ZeroBudget）—— 阶段 5.5 等禁止真实调用的场景
      任何真实调用都被拒绝。

★ 设计原则：
   1. **先预留后调用**：额度在请求发出**之前**扣除，失败也计入。
   2. **并发安全**：计数操作在锁内完成，并发调用不能绕过。
   3. **网络错误 ≠ 预算超限**：两类异常分开定义，不得混淆。
   4. **不宣称绝对硬超时**：同步 HTTP 调用无法被强制中断，
      `MAX_SECONDS` 只能在请求前检查剩余时间与在响应后检查是否超时，
      不能保证"到点立刻杀死"。此限制在文档与代码中如实说明。

★ 本模块**不包含**任何密钥，不发起网络请求。
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

# ---------------------------------------------------------------------------
# 异常类型（★ 必须区分，不得混用）
# ---------------------------------------------------------------------------


class BudgetError(RuntimeError):
    """预算相关错误的基类。"""


class BudgetExceededError(BudgetError):
    """预算已耗尽（LLM / 工具 / 重试 / 全局）。"""


class TaskTimeoutError(BudgetError):
    """任务执行时间超出上限。"""


class CallNotAuthorizedError(BudgetError):
    """当前预算不允许真实调用（如阶段 5.5 零授权）。"""


class UpstreamCallError(RuntimeError):
    """上游调用失败（网络、HTTP 状态、JSON 解析）。

    ★ 与 `BudgetExceededError` **严格区分**：
      网络错误不代表预算耗尽，预算耗尽也不应被当成网络错误。
      但两者**都会**消耗已预留的额度。
    """


# ---------------------------------------------------------------------------
# 通用计数器
# ---------------------------------------------------------------------------


@dataclass
class CallCounter:
    """线程安全的调用计数器。

    ★ 计数在**调用前**递增（先预留），因此失败的调用也会被计入。
    """

    name: str
    limit: int
    used: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reserve(self) -> int:
        """预留一次调用额度。

        Returns:
            预留后的已用次数。

        Raises:
            BudgetExceededError: 额度已耗尽。
        """
        with self._lock:
            if self.used >= self.limit:
                msg = f"{self.name} 预算已耗尽（{self.used}/{self.limit}）"
                raise BudgetExceededError(msg)
            self.used += 1
            return self.used

    def remaining(self) -> int:
        """剩余额度。"""
        with self._lock:
            return max(self.limit - self.used, 0)

    def snapshot(self) -> dict[str, int]:
        """当前计数快照。"""
        with self._lock:
            return {"limit": self.limit, "used": self.used, "remaining": self.limit - self.used}

    def reset(self) -> None:
        """重置计数（★ 仅用于测试与新批次）。"""
        with self._lock:
            self.used = 0


# ---------------------------------------------------------------------------
# A. 任务预算
# ---------------------------------------------------------------------------

DEFAULT_MAX_LLM_CALLS = 3
DEFAULT_MAX_TOOL_CALLS = 6
DEFAULT_MAX_RETRIES = 1
DEFAULT_MAX_SECONDS = 90.0


@dataclass
class TaskBudget:
    """单次智能体任务的预算。

    ★ 时间限制的实现边界（如实说明）：
       - `check_time()` 在**每次调用前**检查已耗时；
       - `remaining_seconds()` 可用于设置单次 HTTP 超时上限；
       - **无法**在同步阻塞调用中途强制中断。
       因此这是"协作式超时"（cooperative timeout），不是硬超时。

    Attributes:
        llm: LLM 调用计数。
        tool: 工具调用计数。
        retry: 重试计数。
        max_seconds: 任务最大执行秒数。
        started_at: 任务开始时间（perf_counter）。
    """

    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS
    max_retries: int = DEFAULT_MAX_RETRIES
    max_seconds: float = DEFAULT_MAX_SECONDS
    started_at: float = field(default_factory=time.perf_counter)
    llm: CallCounter = field(init=False)
    tool: CallCounter = field(init=False)
    retry: CallCounter = field(init=False)
    _timeout_flagged: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        """初始化计数器。"""
        self.llm = CallCounter("LLM 调用", self.max_llm_calls)
        self.tool = CallCounter("工具调用", self.max_tool_calls)
        self.retry = CallCounter("重试", self.max_retries)

    # -- 时间 -----------------------------------------------------------

    def elapsed_seconds(self) -> float:
        """已耗时（秒）。"""
        return time.perf_counter() - self.started_at

    def remaining_seconds(self) -> float:
        """剩余可用秒数（可能为负）。"""
        return self.max_seconds - self.elapsed_seconds()

    def check_time(self) -> float:
        """检查是否仍有剩余时间。

        Returns:
            剩余秒数（> 0）。

        Raises:
            TaskTimeoutError: 已超出时间上限。
        """
        remaining = self.remaining_seconds()
        if remaining <= 0:
            self._timeout_flagged = True
            msg = f"任务已超出 {self.max_seconds:.0f}s 上限（实际 {self.elapsed_seconds():.1f}s）"
            raise TaskTimeoutError(msg)
        return remaining

    def clamp_timeout(self, requested: float) -> float:
        """把单次请求超时钳制在剩余任务时间内。

        Args:
            requested: 期望超时（秒）。

        Returns:
            实际可用超时（不超过剩余时间，且至少 0.1 秒）。
        """
        return max(min(requested, self.remaining_seconds()), 0.1)

    @property
    def timed_out(self) -> bool:
        """是否曾触发超时标记。"""
        return self._timeout_flagged

    # -- 计数 -----------------------------------------------------------

    def reserve_llm(self) -> int:
        """预留一次 LLM 调用。

        Raises:
            BudgetExceededError: LLM 次数耗尽。
            TaskTimeoutError: 已超时。
        """
        self.check_time()
        return self.llm.reserve()

    def reserve_tool(self) -> int:
        """预留一次工具调用。"""
        self.check_time()
        return self.tool.reserve()

    def reserve_retry(self) -> int:
        """预留一次重试。"""
        return self.retry.reserve()

    def snapshot(self) -> dict[str, Any]:
        """预算快照（可用于轨迹记录与测试断言）。"""
        return {
            "llm": self.llm.snapshot(),
            "tool": self.tool.snapshot(),
            "retry": self.retry.snapshot(),
            "elapsed_seconds": round(self.elapsed_seconds(), 3),
            "max_seconds": self.max_seconds,
            "remaining_seconds": round(self.remaining_seconds(), 3),
        }


# ---------------------------------------------------------------------------
# B. 批次预算（跨脚本共享，可落盘）
# ---------------------------------------------------------------------------


@dataclass
class BatchBudget:
    """技术验证批次预算。

    ★ 所有付费验证脚本共享同一实例（或同一持久化文件），
      避免"每个脚本各自从 0 开始计数"。

    ★ 持久化：`state_file` 存在时，每次预留都会写回，
      因此**重启脚本不会重置**同一批次的计数。

    Attributes:
        batch_id: 批次标识（写入状态文件，用于校验是否同一批次）。
        max_calls: 本批次允许的真实请求总数。
        state_file: 持久化路径（None 表示纯内存）。
    """

    batch_id: str
    max_calls: int
    state_file: Path | None = None
    calls: CallCounter = field(init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _records: list[dict[str, Any]] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        """初始化并尝试从状态文件恢复计数。"""
        self.calls = CallCounter(f"批次 {self.batch_id}", self.max_calls)
        self._restore()

    # -- 持久化 ---------------------------------------------------------

    def _restore(self) -> None:
        """从状态文件恢复计数。

        ★ 只有 `batch_id` 一致时才恢复；不一致视为新批次。
        """
        if self.state_file is None or not self.state_file.exists():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        if not isinstance(data, dict):
            return
        if data.get("batch_id") != self.batch_id:
            # 不同批次：不继承计数，但保留文件由调用方决定是否清理
            return
        used = data.get("used")
        if isinstance(used, int) and 0 <= used <= self.max_calls:
            self.calls.used = used
        records = data.get("records")
        if isinstance(records, list):
            self._records = [r for r in records if isinstance(r, dict)]

    def _persist(self) -> None:
        """写回状态文件。"""
        if self.state_file is None:
            return
        payload = {
            "batch_id": self.batch_id,
            "limit": self.max_calls,
            "used": self.calls.used,
            "remaining": self.calls.remaining(),
            "records": self._records[-200:],
        }
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            # 落盘失败不应让业务崩溃，但计数仍在内存中有效
            pass

    # -- 预留与记录 -----------------------------------------------------

    def reserve(self, *, purpose: str = "") -> int:
        """预留一次真实请求额度。

        Args:
            purpose: 用途说明（写入记录，便于审计）。

        Returns:
            预留后的已用次数。

        Raises:
            BudgetExceededError: 批次额度耗尽。
        """
        with self._lock:
            n = self.calls.reserve()
            self._records.append(
                {
                    "seq": n,
                    "purpose": purpose,
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
            )
            self._persist()
            return n

    def record_outcome(
        self,
        *,
        success: bool,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error: str | None = None,
    ) -> None:
        """记录一次已预留调用的结果。

        ★ 无论成功失败，额度都**已经**被消耗。
          本方法只补充审计信息，不回滚额度。

        Args:
            success: 是否成功。
            input_tokens: 输入 token（无法获得时为 None）。
            output_tokens: 输出 token（无法获得时为 None）。
            error: 错误描述（**不得包含密钥**）。
        """
        with self._lock:
            if not self._records:
                return
            last = self._records[-1]
            last["success"] = success
            if input_tokens is not None:
                last["input_tokens"] = input_tokens
            if output_tokens is not None:
                last["output_tokens"] = output_tokens
            if error:
                last["error"] = error[:200]
            self._persist()

    def snapshot(self) -> dict[str, Any]:
        """批次预算快照。"""
        with self._lock:
            total_in = sum(r.get("input_tokens", 0) for r in self._records)
            total_out = sum(r.get("output_tokens", 0) for r in self._records)
            failed = sum(1 for r in self._records if r.get("success") is False)
            return {
                "batch_id": self.batch_id,
                "limit": self.max_calls,
                "used": self.calls.used,
                "remaining": self.calls.remaining(),
                "failed_calls": failed,
                "input_tokens": total_in,
                "output_tokens": total_out,
                "records": len(self._records),
            }


# ---------------------------------------------------------------------------
# C. 零授权预算（阶段 5.5 等场景）
# ---------------------------------------------------------------------------


class ZeroBudget:
    """禁止任何真实调用的预算。

    ★ 阶段 5.5 明确要求"新增真实 DeepSeek 请求授权次数为 0"。
      本类用于在代码层面**强制**该约束，而不是仅靠约定。

    ★ 所有预留操作都抛 `CallNotAuthorizedError`。
      测试中用它确认"零真实调用"确实生效。
    """

    name = "零授权预算"

    def reserve_llm(self) -> int:
        """拒绝任何 LLM 调用。"""
        msg = "当前预算为 0：禁止任何真实 API 调用（测试必须使用 Mock）"
        raise CallNotAuthorizedError(msg)

    def reserve_tool(self) -> int:
        """工具调用不涉及外部付费，允许（但仍受任务预算约束时由上层控制）。"""
        msg = "零授权预算下不允许任何外部调用"
        raise CallNotAuthorizedError(msg)

    def reserve_retry(self) -> int:
        """拒绝重试。"""
        msg = "零授权预算下不允许重试"
        raise CallNotAuthorizedError(msg)

    def check_time(self) -> float:
        """零授权预算不限制时间。"""
        return float("inf")

    def remaining_seconds(self) -> float:
        """无时间限制。"""
        return float("inf")

    def clamp_timeout(self, requested: float) -> float:
        """原样返回。"""
        return requested

    def elapsed_seconds(self) -> float:
        """无意义，返回 0。"""
        return 0.0

    @property
    def timed_out(self) -> bool:
        """永不为真。"""
        return False

    def snapshot(self) -> dict[str, Any]:
        """快照。"""
        return {"mode": "zero", "llm": 0, "tool": 0, "retry": 0}


# ---------------------------------------------------------------------------
# 费用估算
# ---------------------------------------------------------------------------

# ★ DeepSeek 官方价格（2026-12 参考值，单位：元 / 百万 token）
#   这些数值仅用于**粗略估算**，不得当作精确账单。
DEEPSEEK_INPUT_CNY_PER_M = 2.0
DEEPSEEK_OUTPUT_CNY_PER_M = 8.0


def estimate_cost_cny(input_tokens: int, output_tokens: int) -> float:
    """粗略估算费用。

    Args:
        input_tokens: 输入 token 数。
        output_tokens: 输出 token 数。

    Returns:
        估算费用（元）。

    ★ **不得**把本函数结果当作精确账单：
       - 未计入缓存命中折扣、阶梯价、汇率波动；
       - token 数来自响应体的 usage 字段，若服务未返回则为 0。
    """
    return (
        input_tokens / 1_000_000 * DEEPSEEK_INPUT_CNY_PER_M
        + output_tokens / 1_000_000 * DEEPSEEK_OUTPUT_CNY_PER_M
    )


# ---------------------------------------------------------------------------
# 便捷工厂
# ---------------------------------------------------------------------------

BudgetMode = Literal["task", "batch", "zero"]


def make_budget(mode: BudgetMode = "task", **kwargs: Any) -> Any:
    """按模式创建预算对象。

    Args:
        mode: `task` / `batch` / `zero`。
        **kwargs: 传给对应类的参数。

    Returns:
        预算对象。

    Raises:
        ValueError: 未知模式。
    """
    if mode == "task":
        return TaskBudget(**kwargs)
    if mode == "batch":
        return BatchBudget(**kwargs)
    if mode == "zero":
        return ZeroBudget()
    msg = f"未知预算模式: {mode}"
    raise ValueError(msg)
