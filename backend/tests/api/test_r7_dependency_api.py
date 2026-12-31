"""R7 API integration: prerequisite semantic gate response shapes and fail-closed 400/503."""

from __future__ import annotations

from types import SimpleNamespace

from app.core import constants as C
from app.knowledge_graph import service as graph
from app.utils.ids import new_uuid
from sqlalchemy.orm import Session

from tests.unit._dependency_test_helpers import (
    ScriptedDependencyJudge,
    positive_judge,
    scripted_decision,
)
from tests.unit.test_r7_dependency_semantics import SOURCE, TARGET, _seed


def _seed_api(db_engine, content: str) -> dict:
    with Session(bind=db_engine) as session:
        ctx = _seed(session, content)
        return {
            "source_id": ctx["concepts"][SOURCE].id,
            "target_id": ctx["concepts"][TARGET].id,
            "chunk_id": ctx["chunks"]["child"],
            "concepts": {
                name: SimpleNamespace(id=concept.id) for name, concept in ctx["concepts"].items()
            },
            "chunks": dict(ctx["chunks"]),
        }


def _payload(ctx: dict, *, source: str = SOURCE, target: str = TARGET) -> dict:
    return {
        "source_concept_id": ctx["concepts"][source].id,
        "target_concept_id": ctx["concepts"][target].id,
        "evidence_chunk_id": ctx["chunks"]["child"],
        "human_confirmed": True,
    }


def _prereq_count(db_engine) -> int:
    with Session(bind=db_engine) as session:
        return (
            session.query(graph.KnowledgeRelation)
            .filter(graph.KnowledgeRelation.relation_type == "prerequisite_of")
            .count()
        )


def test_default_real_judge_boundary_fails_closed_without_authorized_budget(api_client, db_engine):
    ctx = _seed_api(db_engine, f"{SOURCE}是{TARGET}的前置基础。")
    # api_client's fresh app has the real DeepSeekDependencyJudge with default
    # ZeroBudget. No HTTP, key read or prerequisite row may occur.
    assert type(api_client.app.state.dependency_judge).__name__ == "DeepSeekDependencyJudge"
    response = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == C.ERR_LLM_UNAVAILABLE
    assert error["details"]["reason_code"] == "judge_not_authorized_or_budget_unavailable"
    assert error["details"]["classification"] == "unsupported"
    assert error["details"]["evidence_chunk_id"] == ctx["chunk_id"]
    assert _prereq_count(db_engine) == 0


def test_injected_local_judge_success_reports_server_confidence_and_sentence(api_client, db_engine):
    ctx = _seed_api(db_engine, f"背景。{SOURCE}是{TARGET}的前置基础。后记。")
    api_client.app.state.dependency_judge = positive_judge(0.8)
    response = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert response.status_code == 201, response.text
    body = response.json()
    relation = body["relation"]
    assert relation["judge_method"] == "llm"
    assert relation["verification_status"] == "semantic_verified"
    assert relation["confidence"] == 0.8
    assert relation["evidence"]["quote"] == f"{SOURCE}是{TARGET}的前置基础。"
    assert body["assessment"]["direction"] == "A_to_B"
    assert body["assessment"]["sentence"] == f"{SOURCE}是{TARGET}的前置基础。"
    assert body["assessment"]["evidence_chunk_id"] == ctx["chunk_id"]
    assert body["assessment"]["judge_impl"] == "ScriptedDependencyJudge"
    assert _prereq_count(db_engine) == 1


def test_cooccurrence_only_and_conditional_are_rejected_with_classification(api_client, db_engine):
    for content, reason, classification in [
        (
            f"{SOURCE}与{TARGET}经常一起讨论，二者都是优化算法的参数。",
            "no_explicit_dependency_predicate",
            "related_to",
        ),
        (
            f"如果先学{SOURCE}，则更容易理解{TARGET}。",
            "conditional_or_advisory",
            "related_to",
        ),
        (
            f"{TARGET}不需要先学{SOURCE}。",
            "negated_dependency",
            "related_to",
        ),
    ]:
        ctx = _seed_api(db_engine, content)
        api_client.app.state.dependency_judge = positive_judge(0.95)
        response = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
        assert response.status_code == 400, response.text
        error = response.json()["error"]
        assert error["code"] == C.ERR_VALIDATION
        assert error["details"]["reason_code"] == reason
        assert error["details"]["classification"] == classification
        assert _prereq_count(db_engine) == 0


def test_direction_mismatch_timeout_invalid_output_and_low_confidence_write_nothing(
    api_client, db_engine
):
    ctx = _seed_api(db_engine, f"{SOURCE}是{TARGET}的前置基础。")

    api_client.app.state.dependency_judge = ScriptedDependencyJudge(
        scripted_decision(direction="B_to_A")
    )
    mismatch = api_client.post(
        "/api/v1/graph/prerequisites",
        json=_payload(ctx, source=TARGET, target=SOURCE),
    )
    assert mismatch.status_code == 400, mismatch.text
    error = mismatch.json()["error"]
    assert error["details"]["reason_code"] == "direction_mismatch"
    assert error["details"]["suggested_source_concept_id"] == ctx["concepts"][SOURCE].id
    assert error["details"]["suggested_target_concept_id"] == ctx["concepts"][TARGET].id

    def raises_timeout(_request):
        raise TimeoutError("simulated")

    api_client.app.state.dependency_judge = ScriptedDependencyJudge(raises_timeout)
    timeout = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert timeout.status_code == 503
    assert timeout.json()["error"]["details"]["reason_code"] == "judge_timeout"

    api_client.app.state.dependency_judge = ScriptedDependencyJudge(lambda _req: "not-json")
    invalid = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert invalid.status_code == 503
    assert invalid.json()["error"]["details"]["reason_code"] == "judge_invalid_output"

    api_client.app.state.dependency_judge = positive_judge(0.59)
    low = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert low.status_code == 400
    assert low.json()["error"]["details"]["reason_code"] == "low_llm_confidence"

    api_client.app.state.dependency_judge = ScriptedDependencyJudge(
        scripted_decision(has_dependency=False)
    )
    semantic_no = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert semantic_no.status_code == 400
    assert semantic_no.json()["error"]["details"]["reason_code"] == "judge_no_dependency"

    assert _prereq_count(db_engine) == 0


def test_legacy_manual_row_hidden_from_graph_then_upgraded_by_api(api_client, db_engine):
    content = f"{SOURCE}是{TARGET}的前置基础。"
    ctx = _seed_api(db_engine, content)
    with Session(bind=db_engine) as session:
        relation = graph.KnowledgeRelation(
            id=new_uuid(),
            user_id=C.DEFAULT_USER_ID,
            source_concept_id=ctx["source_id"],
            target_concept_id=ctx["target_id"],
            relation_type="prerequisite_of",
            confidence=0.99,
            evidence_chunk_id=ctx["chunk_id"],
            evidence_quote=content[:300],
            judge_method="manual",
            cross_semester=0,
            cross_course=0,
        )
        session.add(relation)
        session.commit()
        relation_id = relation.id

    overview = api_client.get("/api/v1/graph", params={"root_type": "overview"}).json()
    assert not any(
        edge["data"]["type"] == "prerequisite_of" for edge in overview["elements"]["edges"]
    )
    detail = api_client.get(f"/api/v1/graph/relations/{relation_id}").json()
    assert detail["verification_status"] == "legacy_unverified"

    api_client.app.state.dependency_judge = positive_judge(0.8)
    response = api_client.post("/api/v1/graph/prerequisites", json=_payload(ctx))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "updated"
    assert body["relation"]["id"] == relation_id
    assert body["relation"]["verification_status"] == "semantic_verified"
    assert body["relation"]["judge_method"] == "llm"
    overview = api_client.get("/api/v1/graph", params={"root_type": "overview"}).json()
    assert any(edge["data"]["type"] == "prerequisite_of" for edge in overview["elements"]["edges"])
