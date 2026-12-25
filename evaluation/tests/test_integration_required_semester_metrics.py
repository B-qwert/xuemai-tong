"""Integration-round metric regressions for the required-evidence cross-semester rule."""

from __future__ import annotations

import pytest
from xuemai_eval.metrics import evaluate_retrieval


def _q(qid: str, qtype: str = "single_hop", **extra: object) -> dict[str, object]:
    return {"id": qid, "query": "测试问题", "type": qtype, "split": "tune", **extra}


def _rel(qid: str, doc_id: str = "D1", chunk_id: str | None = None, **extra: object):
    row: dict[str, object] = {
        "query_id": qid,
        "doc_id": doc_id,
        "chunk_id": chunk_id,
        "grade": 2,
        "necessary": True,
        **extra,
    }
    return row


def test_relevant_evidence_defined_but_no_hit_has_mrr_zero():
    summary = evaluate_retrieval(
        [_q("q1")],
        [_rel("q1", doc_id="D1", chunk_id="c1")],
        [{"query_id": "q1", "status": "ok", "doc_ids": ["D2"], "chunk_ids": ["c2"]}],
        k=5,
    )
    row = summary.per_query[0]
    assert row["has_doc_qrels"] and row["has_chunk_qrels"]
    assert row["doc_metrics"]["mrr"] == pytest.approx(0.0)
    assert row["chunk_metrics"]["mrr"] == pytest.approx(0.0)
    assert row["doc_metrics"]["hit"] == 0 and row["chunk_metrics"]["hit"] == 0


def test_no_relevant_evidence_definition_is_not_applicable_not_zero():
    summary = evaluate_retrieval(
        [_q("q1")],
        [],
        [{"query_id": "q1", "status": "ok", "doc_ids": ["D1"], "chunk_ids": ["c1"]}],
        k=5,
    )
    row = summary.per_query[0]
    assert not row["has_doc_qrels"] and not row["has_chunk_qrels"]
    assert row["doc_metrics"]["mrr"] is None and row["chunk_metrics"]["mrr"] is None
    assert row["doc_metrics"]["recall"] is None


def test_success_empty_is_distinct_from_failed_and_denominator_is_planned():
    queries = [_q("q1"), _q("q2"), _q("q3")]
    qrels = [_rel("q1"), _rel("q2"), _rel("q3")]
    results = [
        {"query_id": "q1", "status": "ok", "doc_ids": []},
        {"query_id": "q2", "status": "failed", "error": "synthetic failure"},
    ]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    by_id = {r["query_id"]: r for r in summary.per_query}
    assert by_id["q1"]["status"] == "empty" and by_id["q2"]["status"] == "failed"
    assert by_id["q3"]["status"] == "missing"
    overall = summary.overall
    assert overall["planned_count"] == 3 and overall["success_rate_denominator"] == 3
    assert overall["successful_count"] == 1
    assert overall["successful_empty_count"] == 1
    assert overall["failed_count"] == 1 and overall["missing_count"] == 1
    assert overall["success_rate"] == pytest.approx(1 / 3)
    assert overall["zero_filled_ranking"]["denominator"]["doc"] == 3
    assert overall["zero_filled_ranking"]["successful_count"]["doc"] == 1


def test_no_answer_not_mixed_into_ranking_or_success_rate_denominator():
    # no_answer questions are planned for refusal, not ranked as relevant docs.
    summary = evaluate_retrieval(
        [_q("q1", "no_answer", split="test"), _q("q2", "single_hop")],
        [_rel("q2")],
        [
            {"query_id": "q1", "status": "ok", "doc_ids": []},
            {"query_id": "q2", "status": "ok", "doc_ids": ["D1"]},
        ],
        k=5,
    )
    no_answer = next(r for r in summary.per_query if r["query_id"] == "q1")
    assert no_answer["answerable"] is False
    assert all(value is None for value in no_answer["doc_metrics"].values())
    assert all(value is None for value in no_answer["chunk_metrics"].values())
    assert summary.overall["ranking_query_count"] == 1
    assert summary.overall["no_answer_query_count"] == 1
    assert summary.overall["planned_count"] == 2
    assert summary.overall["success_rate_denominator"] == 2


def test_duplicate_ids_do_not_increase_recall_and_missing_necessary_is_not_true():
    summary = evaluate_retrieval(
        [_q("q1")],
        [
            {"query_id": "q1", "doc_id": "D1", "chunk_id": "c1", "grade": 2},
            {"query_id": "q1", "doc_id": "D2", "chunk_id": "c2", "grade": 2},
        ],
        [
            {
                "query_id": "q1",
                "status": "ok",
                "doc_ids": ["D1", "D1"],
                "chunk_ids": ["c1", "c1"],
            }
        ],
        k=5,
    )
    row = summary.per_query[0]
    # One of two relevant docs/chunks was retrieved; repeated IDs add no recall.
    assert row["doc_metrics"]["recall"] == pytest.approx(0.5)
    assert row["chunk_metrics"]["recall"] == pytest.approx(0.5)
    assert row["duplicate_recall"] == 2
    assert row["necessary_recall"] is None
    assert summary.overall["necessary_recall"] is None


def test_cross_semester_attribute_uses_necessary_evidence_only_not_primary_type():
    queries = [
        _q("q007_like", "cross_semester", requires_multi_semester_evidence=False),
        _q("q020_like", "multi_hop", requires_multi_semester_evidence=True),
        _q("q001_like", "cross_semester", requires_multi_semester_evidence=True),
    ]
    qrels = [
        _rel("q007_like", doc_id="D7", semester="2025-2026-1", necessary=True),
        _rel("q007_like", doc_id="D2", semester="2024-2025-2", necessary=False),
        _rel("q020_like", doc_id="D2", semester="2024-2025-2", necessary=True),
        _rel("q020_like", doc_id="D7", semester="2025-2026-1", necessary=True),
        _rel("q001_like", doc_id="D1", semester="2024-2025-1", necessary=True),
        _rel("q001_like", doc_id="D2", semester="2024-2025-2", necessary=True),
    ]
    results = [
        {"query_id": "q007_like", "status": "ok", "doc_ids": ["D7", "D2"]},
        {"query_id": "q020_like", "status": "ok", "doc_ids": ["D2"]},
        {"query_id": "q001_like", "status": "ok", "doc_ids": ["D1", "D2"]},
    ]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    rows = {row["query_id"]: row for row in summary.per_query}
    assert rows["q001_like"]["cross_semester"]["required_semesters"] == [
        "2024-2025-1",
        "2024-2025-2",
    ]
    assert rows["q020_like"]["cross_semester"]["required_semesters"] == [
        "2024-2025-2",
        "2025-2026-1",
    ]
    assert rows["q020_like"]["cross_semester"]["coverage"] == pytest.approx(0.5)
    assert rows["q007_like"]["cross_semester"] is None
    # q007 is still counted in primary type but excluded from required-attribute stats.
    assert summary.by_type["cross_semester"]["query_count"] == 2
    assert summary.overall["cross_semester_evaluated_query_ids"] == [
        "q020_like",
        "q001_like",
    ]
    assert summary.overall["cross_semester_attribute_count"] == 2
