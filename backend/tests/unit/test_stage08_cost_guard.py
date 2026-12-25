"""Offline stage-08 cost guard checks via real DeepSeekClient + MockTransport."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from app.core.budget import (
    BudgetExceededError,
    CallNotAuthorizedError,
    TaskBudget,
    estimate_cost_cny,
)
from app.core.config import settings
from app.core.cost_guard import Stage08CostGuard
from app.llm.deepseek_client import DeepSeekClient
from pydantic import SecretStr


@pytest.fixture(autouse=True)
def _fake_key(monkeypatch):
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-STAGE08-COST"))


def _response(*, usage: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "mock-cost-guard",
        "model": settings.DEEPSEEK_MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "ok"},
                "finish_reason": "stop",
            }
        ],
    }
    if usage:
        data["usage"] = {"prompt_tokens": 40, "completion_tokens": 15, "total_tokens": 55}
    return data


def _task_budget(max_calls: int = 5) -> TaskBudget:
    return TaskBudget(
        max_llm_calls=max_calls,
        max_tool_calls=0,
        max_retries=0,
        max_seconds=90,
    )


def test_cost_guard_reserves_before_http_blocks_next_call_persists_and_counts_only_one(tmp_path):
    calls: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.content)
        return httpx.Response(200, json=_response(usage=False))

    state_file = tmp_path / "cost.sqlite3"
    guard = Stage08CostGuard(
        state_file=state_file,
        batch_id="stage08-cost-unit",
        max_cost_cny=0.06,
        max_input_tokens_per_call=20_000,
    )
    client = DeepSeekClient(
        budget=_task_budget(),
        transport=httpx.MockTransport(handler),
        cost_guard=guard,
    )
    first = client.chat("stage08_guard_test", [{"role": "user", "content": "hi"}], max_tokens=1500)
    assert first.data["choices"][0]["message"]["content"] == "ok"
    assert len(calls) == 1
    assert client.http_request_count == 1
    summary = guard.summary()
    assert summary["reserved_count"] == 1 and summary["settled_count"] == 0
    assert summary["used_cny"] == pytest.approx(0.052)
    assert summary["remaining_cny"] == pytest.approx(0.008)

    with pytest.raises(BudgetExceededError):
        client.chat("stage08_guard_test", [{"role": "user", "content": "again"}], max_tokens=1500)
    assert len(calls) == 1 and client.http_request_count == 1
    assert client.budget.llm.used == 1

    restarted = Stage08CostGuard(
        state_file=state_file,
        batch_id="stage08-cost-unit",
        max_cost_cny=0.06,
        max_input_tokens_per_call=20_000,
    )
    again = restarted.summary()
    assert again["used_cny"] == pytest.approx(0.052)
    assert again["reserved_count"] == 1


def test_cost_guard_settles_actual_usage_and_releases_when_task_budget_rejects_before_http(
    tmp_path,
):
    calls: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.content)
        return httpx.Response(200, json=_response(usage=True))

    guard = Stage08CostGuard(
        state_file=tmp_path / "cost.sqlite3",
        batch_id="stage08-cost-settle",
        max_cost_cny=1.0,
        max_input_tokens_per_call=20_000,
    )
    client = DeepSeekClient(
        budget=_task_budget(max_calls=1),
        transport=httpx.MockTransport(handler),
        cost_guard=guard,
    )
    result = client.chat("stage08_guard_test", [{"role": "user", "content": "hi"}], max_tokens=1500)
    assert result.data["model"] == settings.DEEPSEEK_MODEL
    settled = guard.summary()
    assert settled["settled_count"] == 1 and settled["reserved_count"] == 0
    assert settled["used_cny"] == pytest.approx(estimate_cost_cny(40, 15))
    assert settled["used_cny"] < 0.052

    with pytest.raises(BudgetExceededError):
        client.chat("stage08_guard_test", [{"role": "user", "content": "again"}], max_tokens=1500)
    assert len(calls) == 1
    after_reject = guard.summary()
    assert after_reject["released_count"] == 1
    assert after_reject["reserved_count"] == 0
    assert after_reject["used_cny"] == pytest.approx(estimate_cost_cny(40, 15))


def test_cost_guarded_client_refuses_stream_path_before_reserving(tmp_path):
    guard = Stage08CostGuard(
        state_file=tmp_path / "cost.sqlite3",
        batch_id="stage08-cost-stream",
        max_cost_cny=1.0,
    )
    client = DeepSeekClient(
        budget=_task_budget(),
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
        cost_guard=guard,
    )
    with pytest.raises(CallNotAuthorizedError):
        next(
            client.stream_chat(
                "stage08_guard_test", [{"role": "user", "content": "hi"}], max_tokens=10
            )
        )
    summary = guard.summary()
    assert summary["used_cny"] == 0
    assert summary["reserved_count"] == 0 and summary["settled_count"] == 0
    assert client.http_request_count == 0


def test_cost_guard_cross_instance_concurrent_reservations_never_oversubscribe(tmp_path):
    state_file = tmp_path / "concurrent-cost.sqlite3"
    guards = [
        Stage08CostGuard(
            state_file=state_file,
            batch_id="stage08-cost-concurrent",
            max_cost_cny=0.11,
            max_input_tokens_per_call=20_000,
        )
        for _ in range(10)
    ]

    def reserve(guard: Stage08CostGuard) -> str:
        try:
            guard.reserve(purpose="stage08_concurrent_test", max_tokens=1500)
        except BudgetExceededError:
            return "rejected"
        return "reserved"

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(reserve, guards))
    assert outcomes.count("reserved") == 2
    assert outcomes.count("rejected") == 8
    summary = guards[0].summary()
    assert summary["reserved_count"] == 2
    assert summary["used_cny"] == pytest.approx(0.104)
    assert summary["used_cny"] <= summary["max_cost_cny"]


def test_cost_guard_settle_uses_instance_rates_not_only_global_defaults(tmp_path):
    guard = Stage08CostGuard(
        state_file=tmp_path / "custom-rate.sqlite3",
        batch_id="stage08-cost-custom-rate",
        max_cost_cny=1.0,
        max_input_tokens_per_call=100,
        input_cny_per_million=10.0,
        output_cny_per_million=20.0,
    )
    reservation = guard.reserve(purpose="stage08_custom_rate_test", max_tokens=50)
    assert guard.settle(reservation, input_tokens=100, output_tokens=50) is True
    assert guard.summary()["used_cny"] == pytest.approx(0.002)


def test_cost_guard_rejects_non_finite_cost_configuration(tmp_path):
    with pytest.raises(ValueError):
        Stage08CostGuard(
            state_file=tmp_path / "nan-cost.sqlite3",
            batch_id="stage08-cost-nan",
            max_cost_cny=float("nan"),
        )
