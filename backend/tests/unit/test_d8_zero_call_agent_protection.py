"""D8 regression tests for the immutable zero-call client and agent bypass fix."""

from __future__ import annotations

import concurrent.futures
import threading
from typing import Any

import httpx
import pytest
from app.agent.production import ProductionAgent
from app.core.budget import CallNotAuthorizedError, TaskBudget, ZeroBudget
from app.llm.deepseek_client import DeepSeekClient, ZeroCallClient


class DummyAgent:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.budget = TaskBudget(max_llm_calls=3, max_tool_calls=6, max_retries=1, max_seconds=90)
        self.retry_on_unknown_http_outcome = False

    def _cancelled(self) -> bool:
        return False

    def _failed_update(
        self,
        state: dict[str, Any],
        error_code: str,
        message: str,
        *,
        recoverable: bool = False,
    ) -> dict[str, Any]:
        return {
            "status": "failed",
            "error_code": error_code,
            "error_message": message,
            "recoverable": recoverable,
        }


class CountingTransport:
    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.calls += 1
        return httpx.Response(
            200,
            json={
                "model": "deepseek-flash",
                "choices": [{"finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )


def _llm_call(agent: DummyAgent, purpose: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    state: dict[str, Any] = {}
    result = ProductionAgent._llm(
        agent,
        state,
        [{"role": "user", "content": "D8 zero-paid mock probe"}],
        tools=None,
        purpose=purpose,
    )
    return result, state


def test_zero_call_client_is_immutable_and_all_model_entries_reject() -> None:
    client = ZeroCallClient()
    assert not isinstance(client, DeepSeekClient)
    assert client._allow_direct is False
    assert isinstance(client.budget, ZeroBudget)
    assert client.batch_budget is None
    assert client.cost_guard is None
    with pytest.raises(CallNotAuthorizedError):
        client.chat("planner", [{"role": "user", "content": "no call"}], max_tokens=450)
    with pytest.raises(CallNotAuthorizedError):
        list(client.stream_chat("stream", [{"role": "user", "content": "no call"}]))
    original_budget = client.budget
    with pytest.raises(CallNotAuthorizedError):
        client.budget = TaskBudget(max_llm_calls=3)
    assert client.budget is original_budget
    assert client.http_request_count == 0
    assert client.audit == []


def test_production_agent_zero_call_client_planner_final_and_retry_are_blocked() -> None:
    client = ZeroCallClient()
    for purpose in ("agent_planner", "agent_answer", "agent_planner"):
        dummy = DummyAgent(client)
        result, state = _llm_call(dummy, purpose)
        assert result is None
        assert state.get("status") == "failed"
        assert state.get("error_code") is not None
        assert dummy.budget.llm.used == 1
        assert dummy.budget.retry.used == 0
        assert client.http_request_count == 0
        assert client.audit == []
    # A repeated attempt after the failure is also rejected; no exception
    # recovery path may replace the immutable client or reach a transport.
    assert client.budget is not None
    with pytest.raises(CallNotAuthorizedError):
        client.chat("after_failure", [{"role": "user", "content": "no call"}])


def test_d7_forward_task_budget_bypass_is_blocked_for_deepseek_zero_budget() -> None:
    transport = CountingTransport()
    key_calls: list[str] = []
    client = DeepSeekClient(budget=ZeroBudget(), transport=httpx.MockTransport(transport.handler))

    def forbidden_key() -> str:
        key_calls.append("called")
        raise AssertionError("zero-budget agent path must not read the API key")

    client._api_key = forbidden_key  # type: ignore[method-assign]
    dummy = DummyAgent(client)
    for purpose in ("agent_planner", "agent_answer", "agent_planner"):
        dummy.budget = TaskBudget(max_llm_calls=3, max_tool_calls=6, max_retries=1, max_seconds=90)
        result, state = _llm_call(dummy, purpose)
        assert result is None
        assert state.get("status") == "failed"
        assert isinstance(client.budget, ZeroBudget)
        assert dummy.budget.llm.used == 1
        assert dummy.budget.retry.used == 0
    assert transport.calls == 0
    assert client.http_request_count == 0
    assert key_calls == []


def test_mock_500_retry_cannot_bypass_agent_zero_budget() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(500, content=b"mock-500")
        return httpx.Response(200, json={"choices": [], "usage": {}})

    client = DeepSeekClient(budget=ZeroBudget(), transport=httpx.MockTransport(handler))
    key_calls: list[str] = []
    client._api_key = lambda: key_calls.append("called") or "d8-mock-not-real"  # type: ignore[method-assign]
    dummy = DummyAgent(client)
    result, state = _llm_call(dummy, "agent_planner")
    assert result is None
    assert state.get("status") == "failed"
    assert calls["count"] == 0
    assert dummy.budget.retry.used == 0
    assert client.http_request_count == 0
    assert key_calls == []
    assert isinstance(client.budget, ZeroBudget)


def test_agent_zero_budget_concurrent_calls_all_rejected() -> None:
    transport = CountingTransport()
    client = DeepSeekClient(budget=ZeroBudget(), transport=httpx.MockTransport(transport.handler))
    client._api_key = lambda: (_ for _ in ()).throw(AssertionError("key must not be read"))  # type: ignore[method-assign]

    def attempt(i: int) -> str:
        dummy = DummyAgent(client)
        result, state = _llm_call(dummy, "agent_planner")
        return "denied" if result is None and state.get("status") == "failed" else "allowed"

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as executor:
        outcomes = list(executor.map(attempt, range(64)))
    assert outcomes == ["denied"] * 64
    assert transport.calls == 0
    assert client.http_request_count == 0
    assert isinstance(client.budget, ZeroBudget)
