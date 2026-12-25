"""检索指标、统计口径和导出相关行为测试（全部使用 synthetic fixtures）。"""

from __future__ import annotations

import math

import pytest
from xuemai_eval.metrics import (
    evaluate_answer_points,
    evaluate_retrieval,
    normalize_ranking,
    percentile,
)


def _q(
    query_id: str, query_type: str = "single_hop", split: str = "tune"
) -> dict[str, object]:
    return {"id": query_id, "query": "测试问题", "type": query_type, "split": split}


def _qrel(
    query_id: str,
    doc_id: str | None = None,
    chunk_id: str | None = None,
    **extra: object,
) -> dict[str, object]:
    row: dict[str, object] = {
        "query_id": query_id,
        "doc_id": doc_id,
        "chunk_id": chunk_id,
        "grade": 2,
        "necessary": True,
    }
    row.update(extra)
    return row


def test_normalize_ranking_dedupes_truncates_and_reports_anomalies() -> None:
    norm = normalize_ranking(
        [" c1 ", "bad", "", None, "c1", "c2", "c3"],
        k=2,
        valid_ids={"c1", "c2", "c3"},
    )
    assert norm.ids == ["c1", "c2"]
    assert norm.duplicates == 1
    assert norm.empty_or_null == 2
    assert norm.invalid == ["bad"]
    assert norm.truncated == 1
    assert norm.raw_count == 7


def test_multi_evidence_hit_recall_precision_mrr_ndcg() -> None:
    queries = [_q("q1")]
    qrels = [
        _qrel("q1", chunk_id="c1", doc_id="D1", grade=2),
        _qrel("q1", chunk_id="c2", doc_id="D2", grade=1),
    ]
    results = [
        {
            "query_id": "q1",
            "status": "ok",
            "chunk_ids": ["c2", "c2", "c1"],
            "latency_ms": 120,
        }
    ]
    summary = evaluate_retrieval(
        queries,
        qrels,
        results,
        k=3,
        valid_chunk_ids={"c1", "c2"},
    )
    chunk = summary.per_query[0]["chunk_metrics"]
    assert chunk["hit"] == 1
    assert chunk["recall"] == pytest.approx(1.0)
    assert chunk["precision"] == pytest.approx(2 / 3)
    assert chunk["mrr"] == pytest.approx(1.0)
    dcg = 1 / math.log2(2) + 3 / math.log2(3)
    idcg = 3 / math.log2(2) + 1 / math.log2(3)
    assert chunk["ndcg"] == pytest.approx(dcg / idcg)
    # 文档级有真值但未提供文档结果，文档指标是 0，不能拿分块指标冒充。
    assert summary.per_query[0]["doc_metrics"]["hit"] == 0
    assert summary.per_query[0]["doc_metrics"]["recall"] == 0.0
    assert summary.overall["duplicate_recall_count"] == 1
    assert summary.overall["latency_ms"]["mean"] == pytest.approx(120.0)


def test_hit_and_recall_are_not_confused() -> None:
    queries = [_q("q1")]
    qrels = [_qrel("q1", doc_id="D1"), _qrel("q1", doc_id="D2")]
    results = [{"query_id": "q1", "status": "ok", "doc_ids": ["D1"]}]
    summary = evaluate_retrieval(
        queries, qrels, results, k=5, valid_doc_ids={"D1", "D2"}
    )
    doc = summary.per_query[0]["doc_metrics"]
    assert doc["hit"] == 1
    assert doc["recall"] == pytest.approx(0.5)
    assert doc["precision"] == pytest.approx(0.2)


def test_empty_result_is_executed_zero_not_missing() -> None:
    queries = [_q("q1")]
    qrels = [_qrel("q1", chunk_id="c1", doc_id="D1")]
    results = [{"query_id": "q1", "status": "ok", "chunk_ids": []}]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    row = summary.per_query[0]
    assert row["status"] == "empty"
    assert row["chunk_metrics"]["hit"] == 0
    assert row["chunk_metrics"]["recall"] == 0.0
    assert summary.overall["attempted_count"] == 1
    assert summary.overall["successful_count"] == 1
    assert summary.overall["successful_empty_count"] == 1
    assert summary.overall["missing_count"] == 0


def test_failed_missing_and_not_executed_are_separate_statuses() -> None:
    queries = [_q("q1"), _q("q2"), _q("q3")]
    qrels = [
        _qrel("q1", doc_id="D1"),
        _qrel("q2", doc_id="D1"),
        _qrel("q3", doc_id="D1"),
    ]
    results = [
        {"query_id": "q1", "status": "failed", "error": "boom"},
        {"query_id": "q2", "status": "not_executed", "error": "未运行"},
    ]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    assert summary.per_query[0]["status"] == "failed"
    assert summary.per_query[1]["status"] == "not_executed"
    assert summary.per_query[2]["status"] == "missing"
    assert summary.overall["attempted_count"] == 1
    assert summary.overall["successful_count"] == 0
    assert summary.overall["failed_count"] == 1
    assert summary.overall["not_executed_count"] == 1
    assert summary.overall["missing_count"] == 1
    assert summary.overall["success_rate"] == 0.0
    assert summary.overall["success_rate_denominator"] == 3
    assert summary.overall["hit"]["doc"] is None


def test_success_rate_uses_planned_denominator_and_zero_filled_is_separate() -> None:
    queries = [_q("q1"), _q("q2"), _q("q3")]
    qrels = [
        _qrel("q1", doc_id="D1", chunk_id="c1"),
        _qrel("q2", doc_id="D1", chunk_id="c1"),
        _qrel("q3", doc_id="D1", chunk_id="c1"),
    ]
    results = [
        {"query_id": "q1", "status": "ok", "chunk_ids": ["c1"]},
        {"query_id": "q2", "status": "failed", "error": "boom"},
    ]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    overall = summary.overall
    assert overall["planned_count"] == 3
    assert overall["attempted_count"] == 2
    assert overall["successful_count"] == 1
    assert overall["failed_count"] == 1
    assert overall["missing_count"] == 1
    assert overall["success_rate"] == pytest.approx(1 / 3)
    assert overall["success_rate_denominator"] == 3
    assert overall["hit"]["chunk"] == pytest.approx(1.0)
    zero = overall["zero_filled_ranking"]
    assert zero["denominator"]["chunk"] == 3
    assert zero["successful_count"]["chunk"] == 1
    assert zero["zero_filled_count"]["chunk"] == 2
    assert zero["hit"]["chunk"] == pytest.approx(1 / 3)
    assert zero["recall"]["chunk"] == pytest.approx(1 / 3)


def test_no_answer_queries_are_not_ranked_and_have_refusal_signal() -> None:
    queries = [_q("q1", "no_answer", "tune")]
    results = [
        {
            "query_id": "q1",
            "status": "ok",
            "chunk_ids": ["c1"],
            "refused": True,
            "answer": "",
            "citations": [],
        }
    ]
    summary = evaluate_retrieval(queries, [], results, k=10)
    assert summary.overall["ranking_query_count"] == 0
    assert summary.overall["no_answer_query_count"] == 1
    assert summary.overall["no_answer_refusal_signal_rate"] == pytest.approx(1.0)
    assert summary.overall["no_answer_correct_refusal_rate"] is None
    assert summary.overall["hit"]["chunk"] is None
    assert summary.per_query[0]["no_answer_refusal_signal"] is True


def test_no_answer_refusal_signal_can_be_inferred_from_answer_text() -> None:
    queries = [_q("q1", "no_answer", "tune")]
    results = [{"query_id": "q1", "status": "ok", "answer": "资料库中没有足够证据"}]
    summary = evaluate_retrieval(queries, [], results, k=10)
    assert summary.per_query[0]["no_answer_refusal_signal"] is True
    assert summary.overall["no_answer_refusal_signal_rate"] == 1.0


def test_formal_no_answer_judgment_is_required_for_correct_refusal_rate() -> None:
    queries = [_q("q1", "no_answer", "tune")]
    results = [{"query_id": "q1", "status": "ok", "refused": True}]
    judgments = [
        {
            "query_id": "q1",
            "correct_refusal": True,
            "reviewer": "human-auditor",
            "note": "已核对资料库",
        }
    ]
    summary = evaluate_retrieval(
        queries, [], results, k=10, no_answer_judgments=judgments
    )
    overall = summary.overall
    assert overall["no_answer_correct_refusal_rate"] == pytest.approx(1.0)
    assert overall["no_answer_correct_refusal_count"] == 1
    assert overall["no_answer_human_reviewed_count"] == 1
    assert overall["no_answer_human_review_coverage"] == pytest.approx(1.0)
    assert summary.per_query[0]["no_answer_reviewer"] == "human-auditor"


def test_no_answer_judgment_rejects_non_no_answer_or_unsuccessful_query() -> None:
    queries = [_q("q1"), _q("q2", "no_answer", "tune")]
    with pytest.raises(ValueError, match="只能用于 no_answer"):
        evaluate_retrieval(
            queries,
            [],
            [{"query_id": "q1", "status": "ok"}],
            k=5,
            no_answer_judgments=[
                {"query_id": "q1", "correct_refusal": True, "reviewer": "human"}
            ],
        )
    with pytest.raises(ValueError, match="只能用于成功执行"):
        evaluate_retrieval(
            queries,
            [],
            [{"query_id": "q2", "status": "failed"}],
            k=5,
            no_answer_judgments=[
                {"query_id": "q2", "correct_refusal": True, "reviewer": "human"}
            ],
        )


def test_formal_judgment_is_impossible_to_infer_from_heuristic() -> None:
    queries = [_q("q1", "no_answer", "tune")]
    results = [{"query_id": "q1", "status": "ok", "refused": True}]
    summary = evaluate_retrieval(queries, [], results, k=10)
    assert summary.overall["no_answer_refusal_signal_rate"] == pytest.approx(1.0)
    assert summary.overall["no_answer_correct_refusal_rate"] is None
    assert summary.per_query[0]["no_answer_correct_refusal"] is None


def test_duplicate_recall_and_invalid_ids_are_counted() -> None:
    queries = [_q("q1")]
    qrels = [_qrel("q1", chunk_id="c1")]
    results = [
        {
            "query_id": "q1",
            "status": "ok",
            "chunk_ids": ["c1", "c1", "unknown", None],
        }
    ]
    summary = evaluate_retrieval(queries, qrels, results, k=5, valid_chunk_ids={"c1"})
    assert summary.per_query[0]["duplicate_recall"] == 1
    assert summary.per_query[0]["invalid_id_count"] == 1
    assert summary.per_query[0]["chunk_metrics"]["recall"] == 1.0
    assert summary.overall["invalid_id_count"] == 1
    assert summary.overall["duplicate_recall_count"] == 1


def test_chunk_to_document_derivation_and_logical_deduplication() -> None:
    queries = [_q("q1")]
    qrels = [
        _qrel("q1", chunk_id="c1", doc_id="D1", grade=2),
        _qrel("q1", chunk_id="c2", doc_id="D2", grade=2),
    ]
    results = [{"query_id": "q1", "status": "ok", "chunk_ids": ["c1", "c2"]}]
    summary = evaluate_retrieval(
        queries,
        qrels,
        results,
        k=5,
        chunk_to_doc={"c1": "D1", "c2": "D3"},
        # D3 是 D1 的精确重复文件，必须折算到同一个逻辑资料。
        doc_to_logical={"D1": "L1", "D3": "L1", "D2": "L2"},
    )
    row = summary.per_query[0]
    # 两个实际文件都对应同一逻辑 D1，文档排名去重后只剩 D1；D2 未被召回。
    assert row["doc_metrics"]["hit"] == 1
    assert row["doc_metrics"]["recall"] == pytest.approx(0.5)
    assert row["doc_metrics"]["precision"] == pytest.approx(0.2)
    assert row["duplicate_recall"] >= 1
    assert summary.overall["duplicate_recall_count"] >= 1


def test_necessary_evidence_recall_requires_explicit_annotation() -> None:
    queries = [_q("q1")]
    results = [{"query_id": "q1", "status": "ok", "chunk_ids": ["c1"]}]
    explicit = evaluate_retrieval(
        queries,
        [_qrel("q1", chunk_id="c1", necessary=True)],
        results,
        k=5,
    )
    assert explicit.per_query[0]["necessary_recall"] == pytest.approx(1.0)

    unannotated_qrel = _qrel("q1", chunk_id="c1")
    unannotated_qrel.pop("necessary")
    unannotated = evaluate_retrieval(
        queries,
        [unannotated_qrel],
        results,
        k=5,
    )
    assert unannotated.per_query[0]["necessary_recall"] is None
    assert unannotated.overall["necessary_recall"] is None


def test_necessary_evidence_recall() -> None:
    queries = [_q("q1")]
    qrels = [
        _qrel("q1", chunk_id="c1", necessary=True),
        _qrel("q1", chunk_id="c2", necessary=False),
    ]
    results = [{"query_id": "q1", "status": "ok", "chunk_ids": ["c1"]}]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    assert summary.per_query[0]["necessary_recall"] == pytest.approx(1.0)
    assert summary.overall["necessary_recall"] == pytest.approx(1.0)


def test_cross_semester_coverage_requires_all_real_semesters() -> None:
    queries = [_q("q1", "cross_semester", "test")]
    qrels = [
        _qrel("q1", doc_id="D1", semester="2024-2025-1"),
        _qrel("q1", doc_id="D2", semester="2025-2026-1"),
    ]
    results = [{"query_id": "q1", "status": "ok", "doc_ids": ["D1"]}]
    summary = evaluate_retrieval(queries, qrels, results, k=5)
    cross = summary.per_query[0]["cross_semester"]
    assert cross["coverage"] == pytest.approx(0.5)
    assert cross["all_required"] is False
    assert summary.overall["cross_semester_mean_semester_coverage"] == pytest.approx(
        0.5
    )
    assert summary.overall["cross_semester_all_required_rate"] == 0.0


def test_cross_semester_can_use_logical_semester_map() -> None:
    queries = [_q("q1", "cross_semester", "test")]
    qrels = [_qrel("q1", doc_id="D1"), _qrel("q1", doc_id="D2")]
    results = [{"query_id": "q1", "status": "ok", "doc_ids": ["D1", "D2"]}]
    summary = evaluate_retrieval(
        queries,
        qrels,
        results,
        k=5,
        logical_semester={"D1": "2024-2025-1", "D2": "2025-2026-1"},
    )
    assert summary.per_query[0]["cross_semester"]["all_required"] is True


def test_citation_legality_with_and_without_valid_id_universe() -> None:
    queries = [_q("q1")]
    qrels = [_qrel("q1", chunk_id="c1")]
    result = {
        "query_id": "q1",
        "status": "ok",
        "chunk_ids": ["c1"],
        "answer": "答案",
        "citations": ["c2", "bad", {"chunk_id": "c2"}],
    }
    with_universe = evaluate_retrieval(
        queries, qrels, [result], k=5, valid_chunk_ids={"c1", "c2"}
    )
    assert with_universe.per_query[0]["citation_legal_rate"] == pytest.approx(2 / 3)
    # 未提供运行时 ID 全集时，只能保守地以本次检索结果为准。
    without_universe = evaluate_retrieval(queries, qrels, [result], k=5)
    assert without_universe.per_query[0]["citation_legal_rate"] == pytest.approx(0.0)
    # 引用合法率单独记录，不被当作事实正确率。
    assert without_universe.overall["citation_legal_rate"] == pytest.approx(0.0)


def test_answer_points_are_independent_manual_judgments() -> None:
    queries = [{"id": "q1"}]
    judgments = [
        {"query_id": "q1", "point_id": "p1", "status": "covered", "reviewer": "human"},
        {"query_id": "q1", "point_id": "p2", "status": "partial", "reviewer": "human"},
        {"query_id": "q1", "point_id": "p3", "status": "missing", "reviewer": "human"},
    ]
    result = evaluate_answer_points(queries, judgments)
    assert result["judgment_count"] == 3
    assert result["status_counts"] == {"covered": 1, "partial": 1, "missing": 1}
    assert result["covered_rate"] == pytest.approx((1 + 0.5) / 3)
    with pytest.raises(ValueError, match="未知 query_id"):
        evaluate_answer_points(queries, [{"query_id": "unknown", "status": "covered"}])


def test_percentile_and_k_validation() -> None:
    assert percentile([], 0.95) is None
    assert percentile(list(range(1, 21)), 0.95) == 19
    assert percentile(list(range(1, 21)), 1.0) == 20
    assert percentile([42], 0.5) == 42
    with pytest.raises(ValueError):
        percentile([1], 1.5)
    with pytest.raises(ValueError, match="K"):
        normalize_ranking([], k=0)


def test_duplicate_and_unknown_result_ids_are_rejected() -> None:
    queries = [_q("q1")]
    with pytest.raises(ValueError, match="未知 query_id"):
        evaluate_retrieval(queries, [], [{"query_id": "q2", "status": "ok"}], k=5)
    with pytest.raises(ValueError, match="重复 query_id"):
        evaluate_retrieval(
            queries,
            [],
            [{"query_id": "q1", "status": "ok"}, {"query_id": "q1", "status": "ok"}],
            k=5,
        )


def test_latency_llm_calls_tokens_and_cost_aggregation() -> None:
    queries = [_q("q1"), _q("q2")]
    results = [
        {
            "query_id": "q1",
            "status": "ok",
            "doc_ids": ["D1"],
            "latency_ms": 10,
            "llm_calls": 1,
            "tool_calls": 2,
            "tokens": 100,
            "cost": 0.01,
        },
        {
            "query_id": "q2",
            "status": "ok",
            "doc_ids": ["D2"],
            "latency_ms": 30,
            "llm_calls": 2,
            "tool_calls": 1,
            "tokens": 200,
            "cost": 0.02,
        },
    ]
    summary = evaluate_retrieval(queries, [], results, k=5)
    assert summary.overall["latency_ms"]["mean"] == pytest.approx(20.0)
    assert summary.overall["latency_ms"]["p95"] == pytest.approx(30.0)
    assert summary.overall["llm_calls"] == 3
    assert summary.overall["tool_calls"] == 3
    assert summary.overall["tokens"] == 300
    assert summary.overall["cost"] == pytest.approx(0.03)
