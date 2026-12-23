"""Round-2 controlled DeepSeek SSE primitive test (httpx.MockTransport only)."""

from __future__ import annotations

import json

import httpx
from app.core.budget import TaskBudget
from app.core.config import settings
from app.llm.deepseek_client import DeepSeekClient
from pydantic import SecretStr


def test_controlled_sse_client_stream_parses_deltas_and_reserves_exactly_once():
    requests: list[dict] = []

    def chunks():
        yield {"choices": [{"delta": {"content": "安全"}}]}
        yield {"choices": [{"delta": {"content": "回答[1]。"}, "finish_reason": "stop"}]}
        yield {
            "choices": [],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        }

    raw = (
        "".join("data: " + json.dumps(item, ensure_ascii=False) + "\n\n" for item in chunks())
        + "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        assert body["stream"] is True and body["model"] == settings.DEEPSEEK_MODEL
        return httpx.Response(
            200, content=raw.encode("utf-8"), headers={"content-type": "text/event-stream"}
        )

    prior = settings.DEEPSEEK_API_KEY
    settings.DEEPSEEK_API_KEY = SecretStr("test-only-stream-sentinel-not-real")
    budget = TaskBudget(max_llm_calls=3)
    client = DeepSeekClient(budget=budget, transport=httpx.MockTransport(handler))
    try:
        events = list(
            client.stream_chat(
                "agent_answer",
                [{"role": "user", "content": "合成流测试"}],
                max_tokens=20,
                thinking=False,
                timeout=5,
            )
        )
    finally:
        settings.DEEPSEEK_API_KEY = prior
    assert "".join(event.content for event in events) == "安全回答[1]。"
    assert events[-2].finish_reason == "stop" and events[-1].usage == {
        "prompt_tokens": 7,
        "completion_tokens": 3,
        "total_tokens": 10,
    }
    assert len(requests) == 1
    # One reserve-before-call for one streaming HTTP request; no second TaskBudget charge.
    assert budget.llm.used == 1 and len(client.audit) == 1 and client.audit[0].ok is True
    assert client.audit[0].input_tokens == 7 and client.audit[0].output_tokens == 3


def test_controlled_stream_client_http_failure_is_counted_and_raises_safe_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "synthetic"})

    prior = settings.DEEPSEEK_API_KEY
    settings.DEEPSEEK_API_KEY = SecretStr("test-only-stream-sentinel-not-real")
    budget = TaskBudget(max_llm_calls=3)
    client = DeepSeekClient(budget=budget, transport=httpx.MockTransport(handler))
    try:
        try:
            list(client.stream_chat("agent_answer", [{"role": "user", "content": "x"}]))
        except Exception as exc:  # UpstreamCallError; assert stable safe message below
            assert type(exc).__name__ == "UpstreamCallError"
            assert getattr(exc, "status_code", None) == 503
            assert "synthetic" not in str(exc)
        else:
            raise AssertionError("HTTP 503 must fail the stream")
    finally:
        settings.DEEPSEEK_API_KEY = prior
    assert budget.llm.used == 1 and client.audit[-1].ok is False
    assert client.audit[-1].error == "DeepSeek 返回状态码 503"
