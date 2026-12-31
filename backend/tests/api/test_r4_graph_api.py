"""R4 API integration (R7 semantics): verified prerequisite registration and evidence shape."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from tests.unit._dependency_test_helpers import positive_judge
from tests.unit.test_r4_knowledge_graph import _seed_context


def _seed_api(db_engine) -> dict:
    with Session(bind=db_engine) as session:
        ctx = _seed_context(session)
        return {
            "concepts": {
                name: SimpleNamespace(id=concept.id) for name, concept in ctx["concepts"].items()
            },
            "chunks": dict(ctx["chunks"]),
        }


def _payload(ctx: dict, *, source: str, target: str, evidence: str = "a", **extra):
    payload = {
        "source_concept_id": ctx["concepts"][source].id,
        "target_concept_id": ctx["concepts"][target].id,
        "evidence_chunk_id": ctx["chunks"][evidence],
        "human_confirmed": True,
    }
    payload.update(extra)
    return payload


@pytest.fixture(autouse=True)
def _default_local_judge(api_client):
    # Injected local test double, explicitly not a real LLM.
    api_client.app.state.dependency_judge = positive_judge(0.9)
    yield


def test_prerequisite_api_creates_direction_evidence_and_is_idempotent(api_client, db_engine):
    ctx = _seed_api(db_engine)
    payload = _payload(ctx, source="先修概念甲", target="后继概念乙")
    response = api_client.post("/api/v1/graph/prerequisites", json=payload)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["outcome"] == "created"
    relation = body["relation"]
    assert relation["relation_type"] == "prerequisite_of"
    assert relation["judge_method"] == "llm"
    assert relation["verification_status"] == "semantic_verified"
    assert relation["source"]["name"] == "先修概念甲"
    assert relation["target"]["name"] == "后继概念乙"
    # Server computes 0.9 * (0.6*1 + 0.4) = 0.9; the client never sends confidence.
    assert relation["confidence"] == 0.9
    assert relation["evidence"]["chunk_id"] == ctx["chunks"]["a"]
    assert relation["evidence"]["quote"]
    assert relation["cross_course"] is True and relation["cross_semester"] is True
    assessment = body["assessment"]
    assert assessment["classification"] == "prerequisite"
    assert assessment["reason_code"] == "semantic_verified"
    assert assessment["direction"] == "A_to_B"
    assert assessment["final_confidence"] == 0.9
    assert assessment["sentence"]
    assert assessment["judge_impl"] == "ScriptedDependencyJudge"

    duplicate = api_client.post("/api/v1/graph/prerequisites", json=payload)
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["outcome"] == "unchanged"
    assert duplicate.json()["relation"]["id"] == relation["id"]

    concept = api_client.get(f"/api/v1/graph/concepts/{ctx['concepts']['先修概念甲'].id}").json()
    occurrence_ids = {item["chunk_id"] for item in concept["occurrences"]}
    assert {ctx["chunks"]["a"], ctx["chunks"]["b"]} <= occurrence_ids
    assert all(item["quote"] for item in concept["occurrences"])

    overview = api_client.get("/api/v1/graph", params={"root_type": "overview"}).json()
    edge = next(
        item["data"]
        for item in overview["elements"]["edges"]
        if item["data"]["type"] == "prerequisite_of"
    )
    assert edge["source"] == ctx["concepts"]["先修概念甲"].id
    assert edge["target"] == ctx["concepts"]["后继概念乙"].id
    assert edge["has_evidence"] is True and edge["directed"] is True and edge["cycle"] is False

    detail = api_client.get(f"/api/v1/graph/relations/{relation['id']}").json()
    assert detail["evidence"]["chunk_id"] == ctx["chunks"]["a"]
    assert detail["evidence"]["is_valid"] is True
    assert detail["verification_status"] == "semantic_verified"


def test_prerequisite_api_reverse_conflict_returns_downgraded_related(api_client, db_engine):
    ctx = _seed_api(db_engine)
    first = api_client.post(
        "/api/v1/graph/prerequisites",
        json=_payload(ctx, source="先修概念甲", target="后继概念乙"),
    )
    assert first.status_code == 201, first.text
    api_client.app.state.dependency_judge = positive_judge(0.8)
    reverse = api_client.post(
        "/api/v1/graph/prerequisites",
        json=_payload(ctx, source="后继概念乙", target="先修概念甲", evidence="rev_ba"),
    )
    assert reverse.status_code == 200, reverse.text
    body = reverse.json()
    assert body["outcome"] == "reverse_conflict_kept_existing"
    assert body["relation"]["id"] == first.json()["relation"]["id"]
    assert body["related_relation_id"]
    related = api_client.get(f"/api/v1/graph/relations/{body['related_relation_id']}").json()
    assert related["relation_type"] == "related_to"
    assert {related["source"]["name"], related["target"]["name"]} == {
        "先修概念甲",
        "后继概念乙",
    }

    overview = api_client.get("/api/v1/graph", params={"root_type": "overview"}).json()
    prerequisites = [
        item["data"]
        for item in overview["elements"]["edges"]
        if item["data"]["type"] == "prerequisite_of"
    ]
    assert len(prerequisites) == 1
    assert prerequisites[0]["source"] == ctx["concepts"]["先修概念甲"].id


def test_prerequisite_api_rejects_self_loop_unrelated_old_evidence_and_client_confidence(
    api_client, db_engine
):
    ctx = _seed_api(db_engine)
    source_id = ctx["concepts"]["先修概念甲"].id
    self_loop = api_client.post(
        "/api/v1/graph/prerequisites",
        json={
            "source_concept_id": source_id,
            "target_concept_id": source_id,
            "evidence_chunk_id": ctx["chunks"]["a"],
            "human_confirmed": True,
        },
    )
    assert self_loop.status_code == 400
    assert self_loop.json()["error"]["code"] == "VALIDATION_ERROR"

    older = api_client.post(
        "/api/v1/graph/prerequisites",
        json=_payload(ctx, source="先修概念甲", target="后继概念乙", evidence="a_old"),
    )
    assert older.status_code == 400
    unrelated = api_client.post(
        "/api/v1/graph/prerequisites",
        json=_payload(ctx, source="先修概念甲", target="后继概念乙", evidence="b"),
    )
    assert unrelated.status_code == 400

    # A client-supplied confidence is rejected as an unknown field and can never
    # substitute for server semantic verification / the confidence formula.
    client_confidence = api_client.post(
        "/api/v1/graph/prerequisites",
        json=_payload(ctx, source="先修概念甲", target="后继概念乙", confidence=0.59),
    )
    assert client_confidence.status_code == 400
    assert client_confidence.json()["error"]["code"] == "VALIDATION_ERROR"

    missing_confirmation = api_client.post(
        "/api/v1/graph/prerequisites",
        json={
            "source_concept_id": ctx["concepts"]["先修概念甲"].id,
            "target_concept_id": ctx["concepts"]["后继概念乙"].id,
            "evidence_chunk_id": ctx["chunks"]["a"],
        },
    )
    assert missing_confirmation.status_code == 400
    assert missing_confirmation.json()["error"]["code"] == "VALIDATION_ERROR"

    graph_data = api_client.get("/api/v1/graph", params={"root_type": "overview"}).json()
    assert not any(
        edge["data"]["type"] == "prerequisite_of" for edge in graph_data["elements"]["edges"]
    )
