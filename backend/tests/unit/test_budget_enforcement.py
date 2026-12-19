"""阶段五最终修复一：API 全局预算实际接入的验证。

★ 覆盖要求（对应任务书第三节）：
   1. 所有真实 DeepSeek 请求入口受统一预算控制
   2. 请求发出前必须成功预留额度
   3. 失败请求和重试均计入额度
   4. 智能体内部请求同时遵守单任务预算和批次预算
   5. 禁止通过重新运行脚本重置同一批次预算
   6. 跨进程一致性（SQLite 原子计数）
   7. 状态损坏 / 读取失败 / 写入失败 → 拒绝继续
   8. 不引入 Redis 等额外服务
   9. 默认禁止未经明确授权的真实付费验证
   10. 本次真实请求授权次数为 0

★ 全部使用临时目录与 MockTransport，**不发起任何真实请求**。
"""

from __future__ import annotations

import json
import multiprocessing as mp
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.agent.minimal_agent import run_agent
from app.core.budget import (
    BudgetExceededError,
    CallNotAuthorizedError,
    TaskBudget,
    ZeroBudget,
)
from app.core.budget_store import (
    DEFAULT_STATE_DB_NAME,
    SCHEMA_VERSION,
    BudgetStateError,
    SqliteBatchBudget,
)
from app.llm.deepseek_client import DeepSeekClient, make_client

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def llm_payload(content: str = "回答") -> dict[str, Any]:
    """构造一个最小的成功响应。"""
    return {
        "id": "mock",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def install_transport(
    monkeypatch: pytest.MonkeyPatch, responses: list[dict[str, Any]] | None = None
) -> list[int]:
    """安装 MockTransport，返回调用计数列表。"""
    calls: list[int] = []
    queue = responses or [llm_payload()]

    def handler(request: httpx.Request) -> httpx.Response:
        idx = len(calls)
        calls.append(idx)
        payload = queue[idx] if idx < len(queue) else queue[-1]
        return httpx.Response(200, json=payload)

    original = httpx.Client

    def patched(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched)
    return calls


@pytest.fixture(autouse=True)
def _fake_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """注入假 Key（绝不使用真实密钥）。"""
    from app.core.config import settings
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-FOR-TEST-ONLY"))


def make_batch(
    tmp_path: Path, max_calls: int = 3, batch_id: str = "test-batch"
) -> SqliteBatchBudget:
    """构造临时批次预算。"""
    return SqliteBatchBudget(
        batch_id=batch_id,
        max_calls=max_calls,
        state_file=tmp_path / "budget.sqlite3",
    )


# ---------------------------------------------------------------------------
# 1. SQLite 原子计数基础行为
# ---------------------------------------------------------------------------


class TestSqliteBatchBudgetBasics:
    """SQLite 批次预算的基础语义。"""

    def test_reserve_within_limit(self, tmp_path: Path) -> None:
        """额度内可正常预留。"""
        b = make_batch(tmp_path, max_calls=3)
        assert b.reserve(purpose="t1") == 1
        assert b.reserve(purpose="t2") == 2
        assert b.used() == 2
        assert b.remaining() == 1

    def test_reserve_beyond_limit_raises(self, tmp_path: Path) -> None:
        """★ 超限抛 BudgetExceededError。"""
        b = make_batch(tmp_path, max_calls=2)
        b.reserve()
        b.reserve()
        with pytest.raises(BudgetExceededError, match="已耗尽"):
            b.reserve()
        assert b.used() == 2, "失败的预留不得增加计数"

    def test_persistence_across_reopen(self, tmp_path: Path) -> None:
        """★ 重新打开（模拟重启脚本）不重置计数。"""
        path = tmp_path / "b.sqlite3"
        b1 = SqliteBatchBudget(batch_id="x", max_calls=5, state_file=path)
        b1.reserve()
        b1.reserve()

        b2 = SqliteBatchBudget(batch_id="x", max_calls=5, state_file=path)
        assert b2.used() == 2, "重启后必须继承已用额度"
        assert b2.reserve() == 3

    def test_different_batch_isolated(self, tmp_path: Path) -> None:
        """★ 不同批次互不影响。"""
        path = tmp_path / "b.sqlite3"
        a = SqliteBatchBudget(batch_id="a", max_calls=2, state_file=path)
        a.reserve()
        a.reserve()

        c = SqliteBatchBudget(batch_id="c", max_calls=2, state_file=path)
        assert c.used() == 0
        assert c.reserve() == 1

    def test_record_outcome_does_not_rollback(self, tmp_path: Path) -> None:
        """★ 记录失败结果不回滚额度。"""
        b = make_batch(tmp_path, max_calls=3)
        b.reserve(purpose="p")
        b.record_outcome(success=False, error="http_500")
        assert b.used() == 1, "失败调用已消耗额度"
        snap = b.snapshot()
        assert snap["failed_calls"] == 1
        assert snap["records"][0]["success"] is False

    def test_snapshot_structure(self, tmp_path: Path) -> None:
        """快照结构完整。"""
        b = make_batch(tmp_path, max_calls=5)
        b.reserve(purpose="a")
        snap = b.snapshot()
        assert snap["backend"] == "sqlite"
        assert snap["limit"] == 5
        assert snap["used"] == 1
        assert snap["remaining"] == 4
        assert len(snap["records"]) == 1

    def test_invalid_params_rejected(self, tmp_path: Path) -> None:
        """非法构造参数被拒绝。"""
        with pytest.raises(ValueError, match="batch_id"):
            SqliteBatchBudget(batch_id="", max_calls=1, state_file=tmp_path / "x.db")
        with pytest.raises(ValueError, match="max_calls"):
            SqliteBatchBudget(batch_id="x", max_calls=0, state_file=tmp_path / "x.db")
        with pytest.raises(ValueError, match="max_calls"):
            SqliteBatchBudget(batch_id="x", max_calls=True, state_file=tmp_path / "x.db")


# ---------------------------------------------------------------------------
# 2. 跨进程竞争（★ 核心）
# ---------------------------------------------------------------------------


def _worker_reserve(args: tuple[str, int, str]) -> tuple[int, int]:
    """子进程工作函数：尝试预留 N 次。

    Returns:
        `(成功次数, 失败次数)`。
    """
    db_path, attempts, batch_id = args
    budget = SqliteBatchBudget(
        batch_id=batch_id,
        max_calls=10,
        state_file=Path(db_path),
    )
    ok = 0
    fail = 0
    for _ in range(attempts):
        try:
            budget.reserve(purpose="concurrent")
            ok += 1
        except BudgetExceededError:
            fail += 1
        except BudgetStateError:
            fail += 1
    return ok, fail


def _worker_init_and_reserve(args: tuple[str, int, str]) -> tuple[bool, str]:
    """子进程工作函数：并发初始化状态库并预留一次。

    Args:
        args: `(db_path, max_calls, batch_id)`。

    Returns:
        `(是否成功, 错误信息)`。
    """
    db_path, max_calls, batch_id = args
    try:
        budget = SqliteBatchBudget(
            batch_id=batch_id,
            max_calls=max_calls,
            state_file=Path(db_path),
        )
        budget.reserve(purpose="init-race")
        return True, ""
    except BudgetStateError as exc:
        return False, f"BudgetStateError: {exc}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


class TestCrossProcessAtomicity:
    """★ 跨进程竞争：额度绝不能被超发。"""

    def test_concurrent_first_init_no_unique_violation(self, tmp_path: Path) -> None:
        """★ 回归：多进程**同时首次**初始化同一状态库不得失败。

        历史缺陷：`_ensure_schema()` 采用"先 SELECT 判空再 INSERT"，
        多个进程同时初始化时都会看到空表，后者触发
        `sqlite3.IntegrityError: UNIQUE constraint failed: budget_meta.key`，
        进而被包装成 `BudgetStateError`，导致 GitHub Actions 失败。

        该缺陷在本地单进程测试中无法暴露（竞态窗口极小），
        由 CI 的 4 进程并发测试首次发现。

        修复：改用 `INSERT OR IGNORE`（单条原子语句）+ `BEGIN IMMEDIATE`。
        """
        db = str(tmp_path / "init_race.sqlite3")
        args = [(db, 100, "init-race") for _ in range(8)]

        with mp.get_context("spawn").Pool(8) as pool:
            results = pool.map(_worker_init_and_reserve, args)

        failures = [(ok, err) for ok, err in results if not ok]
        assert not failures, f"★ 并发初始化失败: {failures[:3]}"

        # 每个进程各预留 1 次
        b = SqliteBatchBudget(batch_id="init-race", max_calls=100, state_file=Path(db))
        assert b.used() == 8

    def test_multiprocess_never_exceeds_limit(self, tmp_path: Path) -> None:
        """★ 4 个进程各抢 5 次，总额度 10 → 恰好成功 10 次。"""
        db = str(tmp_path / "concurrent.sqlite3")
        args = [(db, 5, "race") for _ in range(4)]

        with mp.get_context("spawn").Pool(4) as pool:
            results = pool.map(_worker_reserve, args)

        total_ok = sum(r[0] for r in results)
        total_fail = sum(r[1] for r in results)

        assert total_ok == 10, f"成功次数必须恰好等于额度 10，实际 {total_ok}"
        assert total_ok + total_fail == 20

        # 复核数据库中的真实记录数
        b = SqliteBatchBudget(batch_id="race", max_calls=10, state_file=Path(db))
        assert b.used() == 10

    def test_multiprocess_sequential_reopen(self, tmp_path: Path) -> None:
        """★ 子进程预留后，父进程能读到相同计数（跨进程可见）。"""
        db = str(tmp_path / "seq.sqlite3")
        code = (
            "import sys;"
            "from pathlib import Path;"
            "sys.path.insert(0, sys.argv[1]);"
            "from app.core.budget_store import SqliteBatchBudget;"
            "b = SqliteBatchBudget(batch_id='seq', max_calls=10, state_file=Path(sys.argv[2]));"
            "b.reserve(); b.reserve();"
            "print(b.used())"
        )
        backend_dir = Path(__file__).resolve().parent.parent.parent
        proc = subprocess.run(
            [sys.executable, "-c", code, str(backend_dir), db],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, f"子进程失败: {proc.stderr[-500:]}"
        assert proc.stdout.strip().endswith("2")

        parent = SqliteBatchBudget(batch_id="seq", max_calls=10, state_file=Path(db))
        assert parent.used() == 2, "★ 父进程必须看到子进程的消耗"


# ---------------------------------------------------------------------------
# 3. 状态损坏 / 读取失败 / 写入失败（★ 必须拒绝放行）
# ---------------------------------------------------------------------------


class TestStateFailureRejects:
    """★ 状态异常时必须拒绝继续，而不是静默放行。"""

    def test_corrupt_file_rejected(self, tmp_path: Path) -> None:
        """★ 文件不是合法 SQLite → BudgetStateError。"""
        bad = tmp_path / "corrupt.sqlite3"
        bad.write_bytes(b"this is definitely not a sqlite database" * 20)
        with pytest.raises(BudgetStateError):
            SqliteBatchBudget(batch_id="x", max_calls=5, state_file=bad)

    def test_schema_version_mismatch_rejected(self, tmp_path: Path) -> None:
        """★ schema 版本不符 → 拒绝使用。"""
        path = tmp_path / "v.sqlite3"
        b = SqliteBatchBudget(batch_id="x", max_calls=5, state_file=path)
        b.reserve()

        # 篡改版本号
        conn = sqlite3.connect(str(path))
        conn.execute(
            "UPDATE budget_meta SET value = ? WHERE key = 'schema_version'",
            (str(SCHEMA_VERSION + 99),),
        )
        conn.commit()
        conn.close()

        with pytest.raises(BudgetStateError, match="schema"):
            SqliteBatchBudget(batch_id="x", max_calls=5, state_file=path)

    def test_unparsable_schema_version_rejected(self, tmp_path: Path) -> None:
        """★ schema_version 不可解析 → 拒绝。"""
        path = tmp_path / "bad_ver.sqlite3"
        SqliteBatchBudget(batch_id="x", max_calls=5, state_file=path)
        conn = sqlite3.connect(str(path))
        conn.execute("UPDATE budget_meta SET value = 'not-a-number' WHERE key = 'schema_version'")
        conn.commit()
        conn.close()

        with pytest.raises(BudgetStateError, match="不可解析"):
            SqliteBatchBudget(batch_id="x", max_calls=5, state_file=path)

    def test_directory_instead_of_file_rejected(self, tmp_path: Path) -> None:
        """★ 路径是目录 → 拒绝。"""
        d = tmp_path / "adir"
        d.mkdir()
        with pytest.raises(BudgetStateError):
            SqliteBatchBudget(batch_id="x", max_calls=5, state_file=d)

    def test_write_failure_raises(self, tmp_path: Path) -> None:
        """★ 写入失败（只读目录）→ BudgetStateError。"""
        b = make_batch(tmp_path, max_calls=5)
        b.reserve()

        # 破坏数据库：删除表，使后续 INSERT 失败
        conn = sqlite3.connect(str(b.state_file))
        conn.execute("DROP TABLE budget_calls")
        conn.commit()
        conn.close()

        with pytest.raises(BudgetStateError, match="预留失败"):
            b.reserve()

    def test_read_failure_raises(self, tmp_path: Path) -> None:
        """★ 读取失败 → BudgetStateError（无法确认剩余额度）。"""
        b = make_batch(tmp_path, max_calls=5)
        b.reserve()

        conn = sqlite3.connect(str(b.state_file))
        conn.execute("DROP TABLE budget_calls")
        conn.commit()
        conn.close()

        with pytest.raises(BudgetStateError, match="读取失败"):
            b.used()


# ---------------------------------------------------------------------------
# 4. DeepSeekClient：预留失败即不请求
# ---------------------------------------------------------------------------


class TestClientReserveBeforeRequest:
    """★ 请求发出前必须成功预留额度。"""

    def test_reserve_before_http(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 正常路径：预留成功后才发请求。"""
        calls = install_transport(monkeypatch)
        batch = make_batch(tmp_path, max_calls=3)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=batch)

        result = client.chat("test", [{"role": "user", "content": "hi"}])
        assert result.data["choices"][0]["message"]["content"] == "回答"
        assert len(calls) == 1
        assert batch.used() == 1
        assert result.batch_seq == 1

    def test_batch_exhausted_blocks_request(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 批次额度耗尽 → 抛异常且**不发出** HTTP 请求。"""
        calls = install_transport(monkeypatch)
        batch = make_batch(tmp_path, max_calls=1)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=batch)

        client.chat("first", [{"role": "user", "content": "a"}])
        assert len(calls) == 1

        with pytest.raises(BudgetExceededError):
            client.chat("second", [{"role": "user", "content": "b"}])
        assert len(calls) == 1, "★ 额度耗尽时绝不能发出第二个请求"

    def test_task_budget_exhausted_blocks_request(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 任务预算耗尽 → 不发出请求。"""
        calls = install_transport(monkeypatch)
        task = TaskBudget(max_llm_calls=1)
        client = DeepSeekClient(budget=task, batch_budget=make_batch(tmp_path, max_calls=10))

        client.chat("first", [{"role": "user", "content": "a"}])
        with pytest.raises(BudgetExceededError):
            client.chat("second", [{"role": "user", "content": "b"}])
        assert len(calls) == 1

    def test_zero_budget_blocks_everything(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 零授权预算 → 任何请求都被拒绝。"""
        calls = install_transport(monkeypatch)
        client = DeepSeekClient(budget=ZeroBudget())
        with pytest.raises(CallNotAuthorizedError):
            client.chat("x", [{"role": "user", "content": "a"}])
        assert calls == [], "零授权时不得发出任何请求"

    def test_default_is_zero_budget(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 未传预算时默认使用 ZeroBudget（默认禁止付费）。"""
        calls = install_transport(monkeypatch)
        client = DeepSeekClient()
        with pytest.raises(CallNotAuthorizedError):
            client.chat("x", [{"role": "user", "content": "a"}])
        assert calls == []

    def test_state_error_blocks_request(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 批次状态损坏 → 拒绝请求。"""
        calls = install_transport(monkeypatch)
        bad = tmp_path / "bad.sqlite3"
        bad.write_bytes(b"garbage" * 100)
        with pytest.raises(BudgetStateError):
            SqliteBatchBudget(batch_id="x", max_calls=5, state_file=bad)
        assert calls == []


# ---------------------------------------------------------------------------
# 5. 失败与重试都计入额度
# ---------------------------------------------------------------------------


class TestFailuresCount:
    """★ 失败请求与重试均计入额度。"""

    def test_http_error_consumes_budget(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ HTTP 500 也消耗额度。"""
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(500)

        original = httpx.Client

        def patched(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", patched)

        batch = make_batch(tmp_path, max_calls=3)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=batch)

        from app.core.budget import UpstreamCallError

        with pytest.raises(UpstreamCallError):
            client.chat("fails", [{"role": "user", "content": "x"}])

        assert len(calls) == 1
        assert batch.used() == 1, "★ 失败请求必须计入额度"
        snap = batch.snapshot()
        assert snap["failed_calls"] == 1

    def test_retry_consumes_two_slots(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 两次尝试（含重试）各占一个额度。

        ★ 说明：`DeepSeekClient` 本身**不做**自动重试——重试策略由调用方
          （脚本的 `chat()` 循环）决定。本测试验证的是"每次尝试都预留一次"，
          这正是重试计入额度得以成立的基础机制。
        """
        calls = install_transport(monkeypatch, [llm_payload()])
        batch = make_batch(tmp_path, max_calls=5)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=batch)

        # 第一次尝试（模拟失败后的重试由脚本层发起，这里直接再调一次）
        client.chat("attempt1", [{"role": "user", "content": "x"}])
        assert batch.used() == 1

        client.chat("attempt2", [{"role": "user", "content": "x"}])
        assert batch.used() == 2, "★ 每次尝试各占一个额度"
        assert len(calls) == 2
        # 两次的序号必须是 1 和 2
        assert client.audit[0].batch_seq == 1
        assert client.audit[1].batch_seq == 2

    def test_timeout_consumes_budget(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 超时也消耗额度。"""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.TimeoutException("timeout")

        original = httpx.Client

        def patched(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", patched)

        batch = make_batch(tmp_path, max_calls=3)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=batch)

        from app.core.budget import UpstreamCallError

        with pytest.raises(UpstreamCallError, match="超时"):
            client.chat("t", [{"role": "user", "content": "x"}])
        assert batch.used() == 1


# ---------------------------------------------------------------------------
# 6. 智能体同时受两层预算约束
# ---------------------------------------------------------------------------


class TestAgentDualBudget:
    """★ 智能体内部请求同时遵守任务预算与批次预算。"""

    def _registry(self) -> Any:
        from app.agent.minimal_agent import ToolRegistry

        class FakeProvider:
            model_name = "fake"

            def embed_documents(self, texts: list[str]) -> Any:
                from app.rag.embedding.ollama_provider import EmbeddingResult

                return EmbeddingResult(
                    vectors=[[1.0, 0.0, 0.0] for _ in texts],
                    dim=3,
                    model="fake",
                    normalized=True,
                )

            def embed_query(self, text: str) -> list[float]:
                return [1.0, 0.0, 0.0]

        registry = ToolRegistry(embedding_provider=FakeProvider())
        registry.prepare()
        return registry

    def test_agent_consumes_batch_budget(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 智能体每次 LLM 调用都消耗批次额度。"""
        tool_resp = {
            "id": "m",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "c1",
                                "type": "function",
                                "function": {
                                    "name": "search_knowledge",
                                    "arguments": '{"query": "梯度"}',
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        answer_resp = llm_payload("梯度是向量 [E2]。")

        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            idx = len(calls)
            calls.append(idx)
            return httpx.Response(200, json=tool_resp if idx == 0 else answer_resp)

        original = httpx.Client

        def patched(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", patched)

        batch = make_batch(tmp_path, max_calls=10)
        out = run_agent("什么是梯度", self._registry(), TaskBudget(), batch_budget=batch)

        assert len(calls) >= 2, "至少两次 LLM 调用"
        assert batch.used() == len(calls), "★ 批次计数必须等于实际请求数"
        assert out["status"] == "completed", f"实际状态: {out['status']}"
        assert "E2" in out["citations"]

    def test_agent_batch_exhausted_stops(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 批次额度耗尽时智能体降级，不再发请求。"""
        calls = install_transport(monkeypatch, [llm_payload("x")])
        batch = make_batch(tmp_path, max_calls=1)
        batch.reserve()  # 预先耗尽

        out = run_agent("问题", self._registry(), TaskBudget(), batch_budget=batch)
        assert out["status"] == "budget_exceeded"
        assert calls == [], "★ 额度耗尽时不得发出任何请求"


# ---------------------------------------------------------------------------
# 7. 禁止通过重跑脚本重置（模拟）
# ---------------------------------------------------------------------------


class TestNoResetByRerun:
    """★ 禁止通过重新运行脚本重置同一批次预算。"""

    def test_reopen_does_not_reset(self, tmp_path: Path) -> None:
        """★ 反复"新建预算对象"不重置计数。"""
        path = tmp_path / "rerun.sqlite3"
        for i in range(5):
            b = SqliteBatchBudget(batch_id="same", max_calls=10, state_file=path)
            assert b.used() == i, f"第 {i + 1} 次打开应看到 {i} 次已用"
            b.reserve()

        final = SqliteBatchBudget(batch_id="same", max_calls=10, state_file=path)
        assert final.used() == 5

    def test_exhausted_stays_exhausted(self, tmp_path: Path) -> None:
        """★ 额度用尽后，重开仍是耗尽状态。"""
        path = tmp_path / "ex.sqlite3"
        b = SqliteBatchBudget(batch_id="e", max_calls=2, state_file=path)
        b.reserve()
        b.reserve()

        again = SqliteBatchBudget(batch_id="e", max_calls=2, state_file=path)
        with pytest.raises(BudgetExceededError):
            again.reserve()


# ---------------------------------------------------------------------------
# 8. 默认路径与无额外服务
# ---------------------------------------------------------------------------


class TestDefaultConfig:
    """默认配置与依赖约束。"""

    def test_default_state_path_under_backend_data(self) -> None:
        """★ 默认状态库位于 backend/data/（已被 gitignore）。"""
        from app.core.budget_store import default_state_path

        p = default_state_path()
        assert p.name == DEFAULT_STATE_DB_NAME
        assert p.parent.name == "data"

    def test_no_redis_import(self) -> None:
        """★ 不引入 Redis 等额外服务。"""
        import app.core.budget_store as mod

        source = Path(mod.__file__).read_text(encoding="utf-8")
        for banned in ("import redis", "from redis", "celery", "pika", "kafka"):
            assert banned not in source, f"不得引入 {banned}"

    def test_no_network_in_budget_store(self) -> None:
        """★ 预算模块不发起网络请求。"""
        import app.core.budget_store as mod

        source = Path(mod.__file__).read_text(encoding="utf-8")
        for banned in ("httpx", "requests", "urllib.request", "socket"):
            assert banned not in source, f"预算模块不得使用 {banned}"


# ---------------------------------------------------------------------------
# 9. 审计与隐私
# ---------------------------------------------------------------------------


class TestAuditPrivacy:
    """审计记录不得泄露密钥。"""

    def test_audit_has_no_secret(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 审计记录不含密钥。"""
        install_transport(monkeypatch)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=make_batch(tmp_path, max_calls=3))
        client.chat("purpose", [{"role": "user", "content": "x"}])

        dumped = json.dumps([a.__dict__ for a in client.audit], ensure_ascii=False)
        assert "sk-" not in dumped
        assert "Bearer" not in dumped
        assert "FAKE-FOR-TEST" not in dumped

    def test_snapshot_has_no_secret(self, tmp_path: Path) -> None:
        """★ 批次快照不含密钥。"""
        b = make_batch(tmp_path, max_calls=3)
        b.reserve(purpose="test")
        dumped = json.dumps(b.snapshot(), ensure_ascii=False)
        assert "sk-" not in dumped

    def test_audit_records_purpose_and_tokens(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """审计记录包含用途与 token 数。"""
        install_transport(monkeypatch)
        client = DeepSeekClient(budget=TaskBudget(), batch_budget=make_batch(tmp_path, max_calls=3))
        client.chat("my-purpose", [{"role": "user", "content": "x"}])
        assert client.audit[0].purpose == "my-purpose"
        assert client.audit[0].ok is True
        assert client.audit[0].input_tokens == 10
        assert client.audit[0].output_tokens == 5


# ---------------------------------------------------------------------------
# 10. make_client 便捷工厂
# ---------------------------------------------------------------------------


class TestMakeClient:
    """工厂函数。"""

    def test_make_client_default_zero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 不传预算时默认零授权。"""
        calls = install_transport(monkeypatch)
        client = make_client()
        with pytest.raises(CallNotAuthorizedError):
            client.chat("x", [{"role": "user", "content": "a"}])
        assert calls == []

    def test_make_client_with_batch(self, tmp_path: Path) -> None:
        """传入批次预算时可构造。"""
        b = make_batch(tmp_path, max_calls=2)
        client = make_client(batch_budget=b)
        assert client.batch_budget is b


# ---------------------------------------------------------------------------
# 11. 脚本授权门禁（静态检查）
# ---------------------------------------------------------------------------


class TestScriptAuthorizationGate:
    """★ 付费脚本必须有显式授权门禁。"""

    @pytest.mark.parametrize(
        "script",
        ["v_ai_04_deepseek.py", "v_ai_e2e_rag.py", "v_ai_05_agent.py"],
    )
    def test_script_has_gate(self, script: str) -> None:
        """★ 三个付费脚本都必须检查授权环境变量。"""
        root = Path(__file__).resolve().parent.parent.parent.parent
        p = root / "scripts" / "verification" / script
        assert p.is_file(), f"脚本不存在: {p}"
        text = p.read_text(encoding="utf-8")
        assert "XUEMAI_ALLOW_PAID_VERIFICATION" in text, f"{script} 缺少授权门禁"
        assert "require_paid_authorization" in text, f"{script} 未调用授权检查"

    @pytest.mark.parametrize(
        "script",
        ["v_ai_04_deepseek.py", "v_ai_e2e_rag.py", "v_ai_05_agent.py"],
    )
    def test_script_uses_batch_budget(self, script: str) -> None:
        """★ 三个付费脚本都必须接入批次预算。"""
        root = Path(__file__).resolve().parent.parent.parent.parent
        p = root / "scripts" / "verification" / script
        text = p.read_text(encoding="utf-8")
        assert "open_batch_budget" in text or "SqliteBatchBudget" in text, (
            f"{script} 未接入批次预算"
        )

    def test_e2e_no_direct_httpx_deepseek(self) -> None:
        """★ e2e 脚本不得再直接 import httpx 调 DeepSeek。"""
        root = Path(__file__).resolve().parent.parent.parent.parent
        p = root / "scripts" / "verification" / "v_ai_e2e_rag.py"
        text = p.read_text(encoding="utf-8")
        assert "import httpx" not in text, "e2e 脚本不得再直接使用 httpx"
        assert "DeepSeekClient" in text, "e2e 脚本必须使用统一客户端"
