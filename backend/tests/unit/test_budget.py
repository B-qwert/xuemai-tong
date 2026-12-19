"""统一调用预算管理的单元测试。

★ 全部使用 Mock / 纯内存，**不发起任何真实 API 请求**。
★ 阶段 5.5 要求：新增真实 DeepSeek 请求授权次数为 0。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from app.core.budget import (
    BatchBudget,
    BudgetExceededError,
    CallCounter,
    CallNotAuthorizedError,
    TaskBudget,
    TaskTimeoutError,
    UpstreamCallError,
    ZeroBudget,
    estimate_cost_cny,
    make_budget,
)

pytestmark = pytest.mark.unit


class TestCallCounter:
    """计数器基础行为。"""

    def test_reserve_within_limit(self) -> None:
        """额度内可正常预留。"""
        c = CallCounter("测试", 3)
        assert c.reserve() == 1
        assert c.reserve() == 2
        assert c.reserve() == 3
        assert c.remaining() == 0

    def test_reserve_beyond_limit_raises(self) -> None:
        """超限抛异常。"""
        c = CallCounter("测试", 2)
        c.reserve()
        c.reserve()
        with pytest.raises(BudgetExceededError):
            c.reserve()

    def test_failed_call_still_consumes(self) -> None:
        """★ 失败调用也必须消耗额度（先预留后调用）。"""
        c = CallCounter("测试", 2)
        c.reserve()  # 模拟第 1 次调用失败
        # 额度已被消耗，只剩 1 次
        assert c.remaining() == 1
        c.reserve()
        with pytest.raises(BudgetExceededError):
            c.reserve()

    def test_concurrent_reserve_never_exceeds(self) -> None:
        """★ 并发预留不得突破上限。"""
        limit = 50
        c = CallCounter("并发", limit)
        success: list[int] = []
        lock = threading.Lock()

        def worker() -> None:
            try:
                n = c.reserve()
                with lock:
                    success.append(n)
            except BudgetExceededError:
                pass

        threads = [threading.Thread(target=worker) for _ in range(200)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(success) == limit
        assert c.used == limit

    def test_snapshot(self) -> None:
        """快照字段完整。"""
        c = CallCounter("测试", 5)
        c.reserve()
        snap = c.snapshot()
        assert snap == {"limit": 5, "used": 1, "remaining": 4}


class TestTaskBudget:
    """任务预算。"""

    def test_defaults(self) -> None:
        """默认限制符合设计要求。"""
        b = TaskBudget()
        assert b.max_llm_calls == 3
        assert b.max_tool_calls == 6
        assert b.max_retries == 1
        assert b.max_seconds == 90.0

    def test_fourth_llm_call_rejected(self) -> None:
        """★ 第 4 次 LLM 调用必须被拒绝。"""
        b = TaskBudget()
        assert b.reserve_llm() == 1
        assert b.reserve_llm() == 2
        assert b.reserve_llm() == 3
        with pytest.raises(BudgetExceededError):
            b.reserve_llm()

    def test_seventh_tool_call_rejected(self) -> None:
        """★ 第 7 次工具调用必须被拒绝。"""
        b = TaskBudget()
        for _ in range(6):
            b.reserve_tool()
        with pytest.raises(BudgetExceededError):
            b.reserve_tool()

    def test_retry_limit(self) -> None:
        """重试上限为 1。"""
        b = TaskBudget()
        assert b.reserve_retry() == 1
        with pytest.raises(BudgetExceededError):
            b.reserve_retry()

    def test_timeout_detection(self) -> None:
        """★ 超时后拒绝新调用。"""
        b = TaskBudget(max_seconds=0.05)
        time.sleep(0.08)
        with pytest.raises(TaskTimeoutError):
            b.check_time()
        with pytest.raises(TaskTimeoutError):
            b.reserve_llm()
        assert b.timed_out is True

    def test_clamp_timeout(self) -> None:
        """★ 单次超时被钳制在任务剩余时间内。"""
        b = TaskBudget(max_seconds=10.0)
        assert b.clamp_timeout(60.0) <= 10.0
        assert b.clamp_timeout(0.5) == 0.5
        # 极端情况：剩余时间为负时仍返回最小正数
        b2 = TaskBudget(max_seconds=0.01)
        time.sleep(0.03)
        assert b2.clamp_timeout(60.0) == pytest.approx(0.1)

    def test_snapshot_structure(self) -> None:
        """快照含三类计数与时间信息。"""
        b = TaskBudget()
        b.reserve_llm()
        b.reserve_tool()
        snap = b.snapshot()
        assert snap["llm"]["used"] == 1
        assert snap["tool"]["used"] == 1
        assert snap["retry"]["used"] == 0
        assert "elapsed_seconds" in snap
        assert "remaining_seconds" in snap


class TestBatchBudget:
    """批次预算（跨脚本共享）。"""

    def test_shared_between_callers(self) -> None:
        """★ 多调用方共享同一预算。"""
        b = BatchBudget(batch_id="t1", max_calls=5)
        b.reserve(purpose="脚本A")
        b.reserve(purpose="脚本B")
        assert b.calls.used == 2
        assert b.calls.remaining() == 3

    def test_persistence_across_restart(self, tmp_path: Path) -> None:
        """★ 重启后不得重置同一批次计数。"""
        state = tmp_path / "budget.json"
        b1 = BatchBudget(batch_id="batch-x", max_calls=5, state_file=state)
        b1.reserve(purpose="第一次运行")
        b1.reserve(purpose="第一次运行")
        assert b1.calls.used == 2

        # 模拟"脚本重启"：新建实例，同一状态文件
        b2 = BatchBudget(batch_id="batch-x", max_calls=5, state_file=state)
        assert b2.calls.used == 2, "重启后必须继承同一批次计数"
        b2.reserve(purpose="第二次运行")
        assert b2.calls.used == 3

    def test_different_batch_does_not_inherit(self, tmp_path: Path) -> None:
        """不同批次 ID 不继承计数。"""
        state = tmp_path / "budget2.json"
        b1 = BatchBudget(batch_id="batch-a", max_calls=5, state_file=state)
        b1.reserve()
        b2 = BatchBudget(batch_id="batch-b", max_calls=5, state_file=state)
        assert b2.calls.used == 0

    def test_record_outcome(self, tmp_path: Path) -> None:
        """结果记录补充审计信息，不回滚额度。"""
        b = BatchBudget(batch_id="t2", max_calls=3, state_file=tmp_path / "s.json")
        b.reserve(purpose="对话")
        b.record_outcome(success=True, input_tokens=100, output_tokens=50)
        snap = b.snapshot()
        assert snap["used"] == 1
        assert snap["input_tokens"] == 100
        assert snap["output_tokens"] == 50

    def test_failed_calls_counted(self, tmp_path: Path) -> None:
        """★ 失败请求计入次数。"""
        b = BatchBudget(batch_id="t3", max_calls=3, state_file=tmp_path / "s.json")
        b.reserve(purpose="失败调用")
        b.record_outcome(success=False, error="HTTP 500")
        assert b.snapshot()["used"] == 1
        assert b.snapshot()["failed_calls"] == 1

    def test_exhaustion(self) -> None:
        """额度耗尽后拒绝。"""
        b = BatchBudget(batch_id="t4", max_calls=2)
        b.reserve()
        b.reserve()
        with pytest.raises(BudgetExceededError):
            b.reserve()

    def test_concurrent_batch_reserve(self) -> None:
        """★ 并发下批次预算同样不被突破。"""
        b = BatchBudget(batch_id="t5", max_calls=20)
        ok = []
        lock = threading.Lock()

        def worker() -> None:
            try:
                b.reserve(purpose="并发")
                with lock:
                    ok.append(1)
            except BudgetExceededError:
                pass

        threads = [threading.Thread(target=worker) for _ in range(60)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(ok) == 20


class TestZeroBudget:
    """零授权预算（阶段 5.5 场景）。"""

    def test_llm_call_rejected(self) -> None:
        """★ 任何真实 LLM 调用都被拒绝。"""
        z = ZeroBudget()
        with pytest.raises(CallNotAuthorizedError):
            z.reserve_llm()

    def test_tool_call_rejected(self) -> None:
        """工具调用同样被拒绝。"""
        z = ZeroBudget()
        with pytest.raises(CallNotAuthorizedError):
            z.reserve_tool()

    def test_retry_rejected(self) -> None:
        """重试被拒绝。"""
        z = ZeroBudget()
        with pytest.raises(CallNotAuthorizedError):
            z.reserve_retry()

    def test_snapshot(self) -> None:
        """快照标明零模式。"""
        assert ZeroBudget().snapshot()["mode"] == "zero"


class TestExceptions:
    """异常类型必须区分。"""

    def test_budget_and_upstream_are_distinct(self) -> None:
        """★ 网络错误与预算超限是不同类型，不得混淆。"""
        assert not issubclass(UpstreamCallError, BudgetExceededError)
        assert not issubclass(BudgetExceededError, UpstreamCallError)

    def test_timeout_not_budget_exceeded(self) -> None:
        """超时与预算超限是不同类型。"""
        assert not issubclass(TaskTimeoutError, BudgetExceededError)

    def test_not_authorized_not_budget_exceeded(self) -> None:
        """零授权与额度耗尽语义不同。"""
        assert not issubclass(CallNotAuthorizedError, BudgetExceededError)


class TestCostEstimate:
    """费用估算。"""

    def test_basic(self) -> None:
        """基础估算。"""
        assert estimate_cost_cny(0, 0) == 0.0
        assert estimate_cost_cny(1_000_000, 0) > 0
        assert estimate_cost_cny(0, 1_000_000) > estimate_cost_cny(1_000_000, 0)

    def test_is_estimate_not_bill(self) -> None:
        """★ 估算函数文档必须声明不是精确账单。"""
        assert estimate_cost_cny.__doc__ is not None
        assert "不得" in estimate_cost_cny.__doc__


class TestFactory:
    """工厂函数。"""

    def test_task_mode(self) -> None:
        """创建任务预算。"""
        assert isinstance(make_budget("task"), TaskBudget)

    def test_batch_mode(self) -> None:
        """创建批次预算。"""
        assert isinstance(make_budget("batch", batch_id="b", max_calls=1), BatchBudget)

    def test_zero_mode(self) -> None:
        """创建零授权预算。"""
        assert isinstance(make_budget("zero"), ZeroBudget)

    def test_unknown_mode(self) -> None:
        """未知模式抛 ValueError。"""
        with pytest.raises(ValueError):
            make_budget("unknown")  # type: ignore[arg-type]


class TestPersistenceFile:
    """持久化文件内容。"""

    def test_state_file_is_valid_json(self, tmp_path: Path) -> None:
        """★ 状态文件必须是合法 JSON，且不含任何密钥字段。"""
        state = tmp_path / "s.json"
        b = BatchBudget(batch_id="t6", max_calls=3, state_file=state)
        b.reserve(purpose="测试")
        data = json.loads(state.read_text(encoding="utf-8"))
        assert data["batch_id"] == "t6"
        assert data["used"] == 1
        dumped = json.dumps(data).lower()
        assert "sk-" not in dumped
        assert "authorization" not in dumped
        assert "api_key" not in dumped
