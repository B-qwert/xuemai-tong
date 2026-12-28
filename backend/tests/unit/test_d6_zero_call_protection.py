"""D6 zero-call hard protection tests for the DeepSeek client boundary.

No test uses the real API key or real network. A ZeroBudget client is exercised
through the real DeepSeekClient.chat/stream_chat entrypoints with a counting
MockTransport. Any HTTP attempt would be observed and fail these tests.
"""

from __future__ import annotations

import concurrent.futures
import threading

import httpx
import pytest
from app.core.budget import CallNotAuthorizedError, ZeroBudget
from app.llm.deepseek_client import DeepSeekClient


class _CountingTransport:
    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.calls += 1
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )


def _zero_client() -> tuple[DeepSeekClient, _CountingTransport, list[str]]:
    transport = _CountingTransport()
    key_access: list[str] = []
    client = DeepSeekClient(budget=ZeroBudget(), transport=httpx.MockTransport(transport.handler))

    def forbidden_key() -> str:
        key_access.append("called")
        raise AssertionError("zero-call path must not read the API key")

    client._api_key = forbidden_key  # type: ignore[method-assign]
    return client, transport, key_access


def test_zero_budget_chat_and_stream_reject_before_transport() -> None:
    client, transport, key_access = _zero_client()
    with pytest.raises(CallNotAuthorizedError):
        client.chat("planner", [{"role": "user", "content": "no call"}], max_tokens=450)
    with pytest.raises(CallNotAuthorizedError):
        client.chat("final_answer", [{"role": "user", "content": "no call"}], max_tokens=1500)
    with pytest.raises(CallNotAuthorizedError):
        list(client.stream_chat("stream_probe", [{"role": "user", "content": "no call"}]))
    assert transport.calls == 0
    assert client.http_request_count == 0
    assert key_access == []
    assert len(client.audit) == 3
    assert all(
        entry.ok is False and entry.error == "task_budget_rejected" for entry in client.audit
    )


def test_zero_budget_retry_and_concurrent_attempts_stay_blocked() -> None:
    client, transport, key_access = _zero_client()
    for _ in range(3):
        with pytest.raises(CallNotAuthorizedError):
            client.chat("retry_probe", [{"role": "user", "content": "no call"}], max_tokens=450)

    def attempt(i: int) -> str:
        try:
            client.chat(f"concurrent-{i}", [{"role": "user", "content": "no call"}], max_tokens=450)
            return "allowed"
        except CallNotAuthorizedError:
            return "denied"
        except Exception as exc:  # pragma: no cover - would be a test failure
            return type(exc).__name__

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as executor:
        outcomes = list(executor.map(attempt, range(64)))
    assert outcomes == ["denied"] * 64
    assert transport.calls == 0
    assert client.http_request_count == 0
    assert key_access == []
