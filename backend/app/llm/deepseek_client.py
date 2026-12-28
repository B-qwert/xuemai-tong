"""DeepSeek 统一调用客户端（★ 阶段五最终修复一）。

★ 为什么需要这个模块
   阶段五与阶段 5.5 存在三个真实缺陷：

   1. `v_ai_04_deepseek.py` 与 `v_ai_e2e_rag.py` **直接**用 `httpx`
      调 DeepSeek，完全绕过 `app/core/budget.py`。
   2. `v_ai_05_agent.py` 调用 `run_agent` 时未传入共享批次预算，
      每个脚本各自从 0 计数。
   3. 阶段五实际调用 29 次，超出 20 次上限，正是上述两点的后果。

★ 本模块的定位
   **所有真实 DeepSeek 请求的唯一入口**。任何脚本、智能体、服务
   都必须通过 `DeepSeekClient.chat()`，不得自行 `import httpx` 直连。

★ 强制约束（在代码层面，而非仅靠约定）
   1. 构造时必须传入一个预算对象（`SqliteBatchBudget` / `TaskBudget` /
      `ZeroBudget`），否则拒绝构造。
   2. **先预留后请求**：额度在 HTTP 发出之前扣除。
   3. 失败与重试**都计入**额度（预留已发生，不回滚）。
   4. 预算状态异常（`BudgetStateError`）→ **直接抛出，不发起请求**。
   5. 默认使用 `ZeroBudget`，即"未明确授权则不允许付费调用"。

★ 与 `minimal_agent.call_llm` 的关系
   `minimal_agent.call_llm` 保留（已有测试依赖其行为），但内部改为
   调用本模块，从而同时受**任务预算**与**批次预算**约束。

★ 本模块不记录、不打印、不返回任何密钥。
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.budget import (
    BudgetExceededError,
    CallNotAuthorizedError,
    TaskBudget,
    UpstreamCallError,
    ZeroBudget,
)
from app.core.budget_store import BudgetStateError, SqliteBatchBudget
from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 预算协议
# ---------------------------------------------------------------------------


class ReserveBudget(Protocol):
    """可预留 LLM 额度的预算对象。"""

    def reserve_llm(self) -> int:
        """预留一次 LLM 调用。"""
        ...


# ---------------------------------------------------------------------------
# 结果
# ---------------------------------------------------------------------------


@dataclass
class ChatResult:
    """一次对话调用的结果。

    Attributes:
        data: 原始响应字典。
        latency_ms: 耗时（毫秒）。
        batch_seq: 批次预算序号（None 表示未使用批次预算）。
        task_seq: 任务预算序号（None 表示未使用任务预算）。
    """

    data: dict[str, Any]
    latency_ms: float = 0.0
    batch_seq: int | None = None
    task_seq: int | None = None


@dataclass(frozen=True)
class ChatStreamEvent:
    """One parsed SSE delta from the single authorized DeepSeek entry."""

    content: str = ""
    finish_reason: str = ""
    usage: dict[str, Any] | None = None


@dataclass
class CallAudit:
    """调用审计记录（★ 不含任何密钥）。"""

    purpose: str
    model: str
    ok: bool
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reason: str = ""
    error: str = ""
    batch_seq: int | None = None


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------


@dataclass
class DeepSeekClient:
    """受预算约束的 DeepSeek 客户端。

    ★ 必须显式传入预算。默认 `budget=None` 时使用 `ZeroBudget`，
      即**默认禁止**真实付费调用。

    Attributes:
        budget: 任务级预算（LLM 次数 / 时间）。
        batch_budget: 批次级预算（跨进程共享的总额度）。
        transport: 可选 httpx transport（测试注入 MockTransport）。
        audit: 已发生的调用审计记录。
    """

    budget: ReserveBudget | None = None
    batch_budget: SqliteBatchBudget | None = None
    transport: Any = None
    audit: list[CallAudit] = field(default_factory=list, repr=False)
    http_request_count: int = field(default=0, init=False, repr=False)
    cost_guard: Any | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        """未显式提供预算时，使用零授权预算（默认禁止付费调用）。"""
        if self.budget is None and self.batch_budget is None:
            from app.core.budget import ZeroBudget

            self.budget = ZeroBudget()

    # -- 内部 -----------------------------------------------------------

    def _api_key(self) -> str:
        """读取密钥（不落日志、不进异常消息）。

        Raises:
            UpstreamCallError: 未配置或配置为空字符串。

        ★ 必须用 `settings.has_deepseek_key` 而不是 `key is None`：
          `.env` 里写 `DEEPSEEK_API_KEY=`（空值）或环境变量被置空时，
          `SecretStr` 不是 `None` 而是空字符串。只判 `None` 会让空 Key
          一路穿透到 httpx，最终抛出一个与"未配置"无关的协议错误
          （`LocalProtocolError`），掩盖真实原因。
        """
        if not settings.has_deepseek_key:
            msg = "DEEPSEEK_API_KEY 未配置，无法发起请求"
            raise UpstreamCallError(msg)
        key = settings.DEEPSEEK_API_KEY
        assert key is not None
        return key.get_secret_value().strip()

    def _reserve(self, purpose: str) -> tuple[int | None, int | None]:
        """★ 先预留（批次 → 任务），任一失败都拒绝请求。

        Returns:
            `(batch_seq, task_seq)`。

        Raises:
            BudgetExceededError: 任一预算耗尽。
            BudgetStateError: 批次状态库不可用（必须拒绝放行）。
            CallNotAuthorizedError: 零授权预算。
        """
        batch_seq: int | None = None
        task_seq: int | None = None

        # ★ 顺序：先批次（跨进程全局额度），再任务（本次运行内部额度）
        if self.batch_budget is not None:
            batch_seq = self.batch_budget.reserve(purpose=purpose)

        if self.budget is not None:
            try:
                task_seq = self.budget.reserve_llm()
            except BaseException:
                # 任务预算失败时，批次额度已消耗 —— 这是**正确**行为：
                # 已经决定要发请求，只是被另一层预算拦下，额度不退还。
                self._record(batch_seq, purpose, ok=False, error="task_budget_rejected")
                raise

        return batch_seq, task_seq

    def _record(
        self,
        batch_seq: int | None,
        purpose: str,
        *,
        ok: bool,
        latency_ms: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        finish_reason: str = "",
        error: str = "",
    ) -> None:
        """记录审计信息（★ 不含密钥与用户正文）。"""
        self.audit.append(
            CallAudit(
                purpose=purpose,
                model=settings.DEEPSEEK_MODEL,
                ok=ok,
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                finish_reason=finish_reason,
                error=error[:200],
                batch_seq=batch_seq,
            )
        )
        if self.batch_budget is not None and batch_seq is not None:
            try:
                self.batch_budget.record_outcome(
                    success=ok,
                    input_tokens=input_tokens or None,
                    output_tokens=output_tokens or None,
                    error=error[:200] or None,
                )
            except BudgetStateError as exc:
                # ★ 结果回写失败不影响"额度已消耗"的事实，但要留痕
                logger.warning("预算结果回写失败：%s", type(exc).__name__)

    # -- 公共 API -------------------------------------------------------

    def chat(
        self,
        purpose: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 400,
        thinking: bool | None = None,
        temperature: float | None = None,
        timeout: float | None = None,
    ) -> ChatResult:
        """发起一次对话请求（★ 唯一允许的真实请求入口）。

        Args:
            purpose: 用途标签（写入预算审计）。
            messages: 消息列表。
            tools: 工具定义。
            max_tokens: 输出上限。
            thinking: 是否启用 thinking；None 用配置默认。
            temperature: 可选采样温度；None 不发送该字段，0.0 用于受控对照实验。
            timeout: 超时秒数；None 用配置默认。

        Returns:
            `ChatResult`。

        Raises:
            BudgetExceededError: 预算耗尽（**未发出请求**）。
            BudgetStateError: 预算状态不可用（**未发出请求**）。
            CallNotAuthorizedError: 零授权预算（**未发出请求**）。
            UpstreamCallError: 网络 / HTTP / JSON 错误（**已消耗额度**）。
        """
        import time as _time

        # Build the exact outbound payload before reserving any budget so the
        # guarded path can enforce a hard serialized-request byte ceiling. A
        # rejected oversized request must not consume Task/Batch/Cost quota.
        payload: dict[str, Any] = {
            "model": settings.DEEPSEEK_MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if tools:
            payload["tools"] = tools

        # thinking 策略：None 时用配置
        enable_thinking = settings.DEEPSEEK_THINKING_ENABLED if thinking is None else thinking
        if enable_thinking:
            payload["thinking"] = {"type": "enabled"}
            payload["reasoning_effort"] = settings.DEEPSEEK_REASONING_EFFORT
        else:
            payload["thinking"] = {"type": "disabled"}

        request_size_bytes = len(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )

        # Conservative cost reservation is also before any HTTP. If a later
        # pre-HTTP step rejects (task/batch budget or missing key), the cost
        # reservation is released; after any HTTP attempt it stays reserved
        # until actual provider usage is available.
        guard_reservation: str | None = None
        if self.cost_guard is not None:
            guard_reservation = self.cost_guard.reserve(
                purpose=purpose,
                max_tokens=max_tokens,
                model=settings.DEEPSEEK_MODEL,
                request_size_bytes=request_size_bytes,
            )
        try:
            # ★ 关键：预留在 HTTP 之前，失败即不请求
            batch_seq, task_seq = self._reserve(purpose)
        except BaseException:
            if guard_reservation is not None:
                with contextlib.suppress(Exception):
                    self.cost_guard.release(guard_reservation)
            raise

        try:
            key = self._api_key()
        except BaseException:
            if guard_reservation is not None:
                with contextlib.suppress(Exception):
                    self.cost_guard.release(guard_reservation)
            raise

        # 超时：优先用调用方指定，其次配置；若任务预算可用则钳制
        req_timeout = settings.DEEPSEEK_TIMEOUT if timeout is None else timeout
        clamp = getattr(self.budget, "clamp_timeout", None)
        if callable(clamp):
            # 钳制失败不阻断请求，沿用原超时值
            with contextlib.suppress(Exception):
                req_timeout = clamp(req_timeout)

        t0 = _time.perf_counter()
        try:
            with httpx.Client(timeout=req_timeout, transport=self.transport) as client:
                self.http_request_count += 1
                resp = client.post(
                    f"{settings.DEEPSEEK_BASE_URL.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            latency = (_time.perf_counter() - t0) * 1000
            self._record(batch_seq, purpose, ok=False, latency_ms=latency, error="timeout")
            msg = f"DeepSeek 请求超时（{req_timeout:.1f}s）"
            raise UpstreamCallError(msg) from exc
        except httpx.HTTPError as exc:
            latency = (_time.perf_counter() - t0) * 1000
            self._record(batch_seq, purpose, ok=False, latency_ms=latency, error=type(exc).__name__)
            msg = f"DeepSeek 网络错误：{type(exc).__name__}"
            raise UpstreamCallError(msg) from exc

        latency = (_time.perf_counter() - t0) * 1000

        if resp.status_code != 200:
            # ★ 不输出响应正文，避免泄露密钥或用户文本
            self._record(
                batch_seq,
                purpose,
                ok=False,
                latency_ms=latency,
                error=f"http_{resp.status_code}",
            )
            raise _upstream_error(f"DeepSeek 返回状态码 {resp.status_code}", resp.status_code)

        try:
            data = resp.json()
        except ValueError as exc:
            self._record(batch_seq, purpose, ok=False, latency_ms=latency, error="invalid_json")
            msg = "DeepSeek 返回的不是合法 JSON"
            raise UpstreamCallError(msg) from exc

        if not isinstance(data, dict):
            self._record(
                batch_seq,
                purpose,
                ok=False,
                latency_ms=latency,
                error="not_object",
            )
            msg = "DeepSeek 响应不是 JSON 对象"
            raise UpstreamCallError(msg)

        usage = data.get("usage") or {}
        usage = usage if isinstance(usage, dict) else {}
        finish = ""
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            fr = choices[0].get("finish_reason")
            finish = fr if isinstance(fr, str) else ""

        self._record(
            batch_seq,
            purpose,
            ok=True,
            latency_ms=latency,
            input_tokens=_as_int(usage.get("prompt_tokens")),
            output_tokens=_as_int(usage.get("completion_tokens")),
            finish_reason=finish,
        )
        if guard_reservation is not None:
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            if (
                isinstance(prompt_tokens, int)
                and not isinstance(prompt_tokens, bool)
                and isinstance(completion_tokens, int)
                and not isinstance(completion_tokens, bool)
                and prompt_tokens >= 0
                and completion_tokens >= 0
            ):
                try:
                    self.cost_guard.settle(
                        guard_reservation,
                        input_tokens=prompt_tokens,
                        output_tokens=completion_tokens,
                    )
                except Exception:
                    # The request has already been sent and billed; keep the
                    # reservation if state persistence fails.
                    logger.warning("stage08 cost guard settle failed; reservation retained")

        return ChatResult(
            data=data,
            latency_ms=latency,
            batch_seq=batch_seq,
            task_seq=task_seq,
        )

    def stream_chat(
        self,
        purpose: str,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 400,
        thinking: bool | None = None,
        temperature: float | None = None,
        timeout: float | None = None,
    ) -> Iterator[ChatStreamEvent]:
        """Stream text deltas under the same reserve-before-call budget.

        This is a low-level capability from the single unique real-call entry.
        The P0 HTTP endpoint deliberately keeps final answer text buffered until
        whole-answer citation validation; invalid markers cannot be retracted
        from a client. Tool/plan events are emitted live instead of replayed.
        """
        import time as _time

        if self.cost_guard is not None:
            # The formal cost guard models one conservative request/settle
            # boundary. Refuse the streaming path rather than allowing a
            # guarded batch client to bypass its pre-request ceiling.
            raise CallNotAuthorizedError(
                "stage08 cost-guarded client requires the non-stream chat path"
            )

        batch_seq, _task_seq = self._reserve(purpose)
        key = self._api_key()
        payload: dict[str, Any] = {
            "model": settings.DEEPSEEK_MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            payload["temperature"] = temperature
        enable_thinking = settings.DEEPSEEK_THINKING_ENABLED if thinking is None else thinking
        if enable_thinking:
            payload["thinking"] = {"type": "enabled"}
            payload["reasoning_effort"] = settings.DEEPSEEK_REASONING_EFFORT
        else:
            payload["thinking"] = {"type": "disabled"}
        req_timeout = settings.DEEPSEEK_TIMEOUT if timeout is None else timeout
        clamp = getattr(self.budget, "clamp_timeout", None)
        if callable(clamp):
            with contextlib.suppress(Exception):
                req_timeout = clamp(req_timeout)

        started = _time.perf_counter()
        usage: dict[str, Any] = {}
        finish = ""
        try:
            self.http_request_count += 1
            with (
                httpx.Client(timeout=req_timeout, transport=self.transport) as client,
                client.stream(
                    "POST",
                    f"{settings.DEEPSEEK_BASE_URL.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                ) as response,
            ):
                if response.status_code != 200:
                    raise _upstream_error(
                        f"DeepSeek 返回状态码 {response.status_code}", response.status_code
                    )
                for line in response.iter_lines():
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        item = json.loads(raw)
                    except ValueError as exc:
                        raise _upstream_error("DeepSeek 流式响应不是合法 JSON") from exc
                    if not isinstance(item, dict):
                        raise _upstream_error("DeepSeek 流式响应块不是对象")
                    chunk_usage = item.get("usage")
                    if isinstance(chunk_usage, dict):
                        usage = chunk_usage
                    choices = item.get("choices") or []
                    content = ""
                    if choices and isinstance(choices[0], dict):
                        choice = choices[0]
                        finish_raw = choice.get("finish_reason")
                        if isinstance(finish_raw, str):
                            finish = finish_raw
                        delta = choice.get("delta") or {}
                        if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                            content = delta["content"]
                    if content:
                        yield ChatStreamEvent(content=content, finish_reason=finish)
            latency = (_time.perf_counter() - started) * 1000
            self._record(
                batch_seq,
                purpose,
                ok=True,
                latency_ms=latency,
                input_tokens=_as_int(usage.get("prompt_tokens")),
                output_tokens=_as_int(usage.get("completion_tokens")),
                finish_reason=finish,
            )
            yield ChatStreamEvent(finish_reason=finish, usage=usage or None)
        except UpstreamCallError as exc:
            self._record(
                batch_seq,
                purpose,
                ok=False,
                latency_ms=(_time.perf_counter() - started) * 1000,
                error=str(exc),
            )
            raise
        except httpx.HTTPError as exc:
            self._record(
                batch_seq,
                purpose,
                ok=False,
                latency_ms=(_time.perf_counter() - started) * 1000,
                error=type(exc).__name__,
            )
            raise _upstream_error(f"DeepSeek 流式网络错误：{type(exc).__name__}") from exc
        except GeneratorExit:
            self._record(
                batch_seq,
                purpose,
                ok=False,
                latency_ms=(_time.perf_counter() - started) * 1000,
                error="stream_closed",
            )
            raise


def _upstream_error(message: str, status_code: int | None = None) -> UpstreamCallError:
    """Carry transient HTTP classification without exposing response bodies."""
    error = UpstreamCallError(message)
    error.status_code = status_code
    return error


def _as_int(value: Any) -> int:
    """安全转 int。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# 便捷构造
# ---------------------------------------------------------------------------


def make_client(
    *,
    batch_budget: SqliteBatchBudget | None = None,
    task_budget: TaskBudget | None = None,
    transport: Any = None,
) -> DeepSeekClient:
    """构造受预算约束的客户端。

    Args:
        batch_budget: 批次预算（跨进程）。
        task_budget: 任务预算。
        transport: 测试用 MockTransport。

    Returns:
        `DeepSeekClient`。

    ★ 两者都为 None 时使用 `ZeroBudget`，即默认禁止真实调用。
    """
    return DeepSeekClient(
        budget=task_budget,
        batch_budget=batch_budget,
        transport=transport,
    )


class ZeroCallClient:
    """Immutable deny-all model client for experiments with no LLM call sites.

    Deliberately not a ``DeepSeekClient`` subclass: ``ProductionAgent._llm``
    rewrites a ``DeepSeekClient.budget`` field with ``_ForwardTaskBudget`` for
    normal experiments, so a mutable ZeroBudget on that class is not a hard
    zero-call boundary. This client has no transport, no API-key access path,
    and read-only budget/batch/cost attributes. All model entrypoints raise
    ``CallNotAuthorizedError`` before any key lookup or HTTP.
    """

    __slots__ = ("_zero_budget", "audit", "http_request_count")

    _allow_direct = False
    synthetic_test_only = False

    def __init__(self) -> None:
        self.audit: list[Any] = []
        self.http_request_count = 0
        self._zero_budget = ZeroBudget()

    @property
    def budget(self) -> ZeroBudget:
        return self._zero_budget

    @budget.setter
    def budget(self, _value: Any) -> None:
        raise CallNotAuthorizedError("零调用客户端禁止替换 budget")

    @property
    def batch_budget(self) -> None:
        return None

    @property
    def cost_guard(self) -> None:
        return None

    def chat(self, *_args: Any, **_kwargs: Any) -> Any:
        raise CallNotAuthorizedError("零调用客户端禁止任何模型调用")

    def stream_chat(self, *_args: Any, **_kwargs: Any) -> Any:
        raise CallNotAuthorizedError("零调用客户端禁止任何模型流调用")


__all__ = [
    "BudgetExceededError",
    "BudgetStateError",
    "CallAudit",
    "CallNotAuthorizedError",
    "ChatResult",
    "ChatStreamEvent",
    "DeepSeekClient",
    "ZeroCallClient",
    "make_client",
]
