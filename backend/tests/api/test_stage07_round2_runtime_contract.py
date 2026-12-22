"""Round-2 runtime JSON-schema validation of actual API/SSE response bodies.

Unlike ``scripts/validate_contracts.py`` (structure/path checks only), this test
validates real JSON responses from the FastAPI routes and live SSE event data
against the shared OpenAPI document.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from tests.api.test_stage07_api import ChoiceLLM, _choice, _parse_sse, _tool

# Importing a fixture into this module's namespace registers it for pytest.
from tests.api.test_stage07_api import api_env as api_env

ROOT = Path(__file__).resolve().parents[3]


@lru_cache(maxsize=1)
def _contract() -> dict:
    return yaml.safe_load((ROOT / "docs/contracts/openapi.yaml").read_text(encoding="utf-8"))


def _registry() -> Registry:
    return Registry().with_resource(
        "urn:xuemai-openapi", Resource.from_contents(_contract(), default_specification=DRAFT202012)
    )


def _assert_schema(instance: object, pointer: str) -> None:
    """Validate using only the shared document; fail with concise path/errors."""
    validator = Draft202012Validator(
        {"$ref": f"urn:xuemai-openapi#{pointer}"},
        registry=_registry(),
        format_checker=FormatChecker(),
    )
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    assert not errors, "\n".join(
        f"{'/'.join(str(p) for p in error.path)}: {error.message}" for error in errors[:8]
    )


def _validate(instance: object, schema_name: str) -> None:
    _assert_schema(instance, f"/components/schemas/{schema_name}")


def test_real_get_post_search_graph_sessions_stats_bodies_match_openapi(api_env):
    c = api_env["client"]
    created_response = c.post("/api/v1/sessions", json={"title": "契约运行时验证"})
    assert created_response.status_code == 201
    summary = created_response.json()
    _validate(summary, "SessionSummary")
    sid = summary["id"]
    _validate(c.get("/api/v1/sessions").json(), "SessionPage")
    _validate(c.get(f"/api/v1/sessions/{sid}").json(), "SessionDetail")
    _validate(c.get(f"/api/v1/sessions/{sid}/messages").json(), "MessagePage")
    _validate(
        c.patch(f"/api/v1/sessions/{sid}", json={"title": "运行时验证改名"}).json(),
        "SessionSummary",
    )
    _validate(
        c.post("/api/v1/search", json={"query": "导数", "mode": "bm25"}).json(), "SearchResponse"
    )
    concepts = c.get("/api/v1/graph/concepts").json()
    _validate(concepts, "ConceptPage")
    concept = next(item for item in concepts["items"] if item["name"] == "导数")
    _validate(c.get(f"/api/v1/graph/concepts/{concept['id']}").json(), "ConceptDetail")
    _validate(c.get(f"/api/v1/graph/concepts/{concept['id']}/timeline").json(), "ConceptTimeline")
    graph = c.get("/api/v1/graph", params={"root_type": "overview"}).json()
    _validate(graph, "GraphResponse")
    node_types = {node["data"]["id"]: node["data"]["type"] for node in graph["elements"]["nodes"]}
    for edge in graph["elements"]["edges"]:
        data = edge["data"]
        source_type, target_type = node_types[data["source"]], node_types[data["target"]]
        if source_type == "course" and target_type == "semester":
            assert data["type"] == "belongs_to_semester"
        if source_type == "document" and target_type == "course":
            assert data["type"] == "belongs_to_course"
        if data["type"] == "related_to":
            assert data["directed"] is False and data["confidence"] is None
    relation_edge = next(
        edge["data"]
        for edge in graph["elements"]["edges"]
        if edge["data"].get("relation_id") and edge["data"].get("type") == "related_to"
    )
    _validate(
        c.get(f"/api/v1/graph/relations/{relation_edge['relation_id']}").json(), "RelationDetail"
    )
    _validate(
        c.get(f"/api/v1/documents/{api_env['doc_id']}/citations").json(), "DocumentCitationPage"
    )
    _validate(c.get("/api/v1/system/stats").json(), "SystemStats")
    error = c.get("/api/v1/sessions/no-such-session")
    assert error.status_code == 404
    _validate(error.json(), "ErrorResponse")


def test_real_chat_session_message_citation_agentrun_bodies_match_openapi(api_env, monkeypatch):
    c = api_env["client"]
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("导数描述函数变化率[1]。"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    response = c.post("/api/v1/chat", json={"question": "导数是什么？", "stream": False})
    assert response.status_code == 200
    body = response.json()
    _validate(body, "ChatResponse")
    sid = body["session_id"]
    _validate(c.get(f"/api/v1/sessions/{sid}").json(), "SessionDetail")
    _validate(c.get(f"/api/v1/sessions/{sid}/messages").json(), "MessagePage")
    _validate(c.get(f"/api/v1/agent/runs/{body['run_id']}").json(), "AgentRun")
    for citation in body["citations"]:
        _validate(c.get(f"/api/v1/citations/{citation['id']}").json(), "CitationDetail")
    _validate(
        c.get(f"/api/v1/documents/{api_env['old_doc_id']}/citations").json(), "DocumentCitationPage"
    )


def test_real_sse_event_data_matches_every_observed_sse_schema(api_env, monkeypatch):
    c = api_env["client"]
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("导数描述函数变化率[1]，这是从资料提取的内容。"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    response = c.post("/api/v1/chat/stream", json={"question": "导数是什么？", "stream": True})
    assert response.status_code == 200
    events = _parse_sse(response.text)
    assert events and events[0][0] == "agent_start" and events[-1][0] == "done"
    known = set(_contract()["components"]["schemas"]["SseEventMap"]["properties"])
    for name, data in events:
        assert name in known
        _assert_schema(data, f"/components/schemas/SseEventMap/properties/{name}")
    # Exercise a trace event path so graph_update's actual payload is also validated.
    llm.scripts.extend(
        [
            _tool("trace_knowledge", {"query": "梯度下降", "top_n": 3}),
            _choice("根据追溯到的真实资料回答[1]。"),
        ]
    )
    response2 = c.post(
        "/api/v1/chat/stream",
        json={"session_id": events[0][1]["session_id"], "question": "梯度下降跨学期"},
    )
    assert response2.status_code == 200
    events2 = _parse_sse(response2.text)
    assert any(name == "graph_update" for name, _d in events2)
    for name, data in events2:
        _assert_schema(data, f"/components/schemas/SseEventMap/properties/{name}")


def test_all_stage7_affected_shared_mocks_conform_to_updated_openapi():
    base = ROOT / "docs/contracts/mock"

    def load(name: str) -> dict:
        return json.loads((base / name).read_text(encoding="utf-8"))

    chat = load("chat-response.json")
    _validate(chat, "ChatResponse")
    _validate(chat["degraded_variant"], "ChatResponse")
    citations = load("citations.json")
    _validate(citations["detail"], "CitationDetail")
    _validate(citations["invalid_variant"], "CitationDetail")
    _validate(citations["document_citations"], "DocumentCitationPage")
    _validate(load("session-detail.json"), "SessionDetail")
    _validate(load("sessions.json"), "SessionPage")
    _validate(load("stats.json"), "SystemStats")
    _validate(load("graph.json"), "GraphResponse")
    concepts = load("graph-concepts.json")
    _validate(concepts["concepts"], "ConceptPage")
    _validate(concepts["concept_detail"], "ConceptDetail")
    _validate(concepts["timeline"], "ConceptTimeline")
    _validate(concepts["relation_detail"], "RelationDetail")
    sse = load("sse-events.json")
    for key, items in [
        ("events", sse["events"]),
        ("scenario_degraded", sse["scenario_degraded"]["events"]),
        ("scenario_multi_tool", sse["scenario_multi_tool"]["events"]),
        ("scenario_error_terminal", sse["scenario_error_terminal"]["events"]),
    ]:
        for index, item in enumerate(items):
            name = item["event"]
            assert name in _contract()["components"]["schemas"]["SseEventMap"]["properties"], (
                key,
                index,
                name,
            )
            _assert_schema(item["data"], f"/components/schemas/SseEventMap/properties/{name}")
