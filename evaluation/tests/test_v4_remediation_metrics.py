"""Path-specific ambiguous scoring and v4 candidate invariants."""

from __future__ import annotations

from pathlib import Path

import pytest
from xuemai_eval.answers import evaluate_ambiguous_handling
from xuemai_eval.dataset import load_dataset
from xuemai_eval.metrics import evaluate_retrieval

EVAL = Path(__file__).resolve().parents[1]


def test_ambiguous_and_no_answer_are_separate_from_standard_ranking_denominator():
    queries = [
        {"id": "answerable", "type": "single_hop", "split": "test"},
        {"id": "amb", "type": "ambiguous", "split": "test"},
        {"id": "noans", "type": "no_answer", "split": "test"},
    ]
    qrels = [
        {
            "query_id": "answerable",
            "doc_id": "D1",
            "chunk_id": "c1",
            "grade": 2,
            "necessary": True,
        },
        {
            "query_id": "amb",
            "doc_id": "D2",
            "chunk_id": "c2",
            "grade": 2,
            "necessary": False,
        },
    ]
    results = [
        {"query_id": "answerable", "status": "ok", "ranked_chunk_ids": ["c1"]},
        {"query_id": "amb", "status": "ok", "ranked_chunk_ids": ["c2"]},
        {"query_id": "noans", "status": "ok", "ranked_chunk_ids": []},
    ]
    summary = evaluate_retrieval(queries, qrels, results, k=10)
    assert summary.overall["ranking_query_count"] == 1
    assert summary.overall["no_answer_query_count"] == 1
    assert summary.overall["ambiguous_query_count"] == 1
    assert summary.overall["ranking_metric_counts"]["hit"]["chunk"] == 1
    assert summary.overall["hit"]["chunk"] == 1.0
    assert summary.per_query[1]["answerable"] is False
    assert summary.per_query[2]["answerable"] is False
    assert summary.overall["zero_filled_ranking"]["denominator"]["chunk"] == 1
    # No-answer and ambiguous counts are counters, not merged with each other.
    assert summary.by_type["no_answer"]["no_answer_query_count"] == 1
    assert summary.by_type["ambiguous"]["ambiguous_query_count"] == 1
    assert summary.by_type["ambiguous"]["ranking_metric_counts"]["hit"]["chunk"] == 0


def test_ambiguous_handling_is_separate_optional_human_path_metric():
    queries = [{"id": "q040", "type": "ambiguous"}]
    missing = evaluate_ambiguous_handling(queries, None)
    assert missing["status"] == "not_provided"
    assert missing["pass_rate"] is None and missing["judged_count"] == 0
    provided = evaluate_ambiguous_handling(
        queries,
        [
            {
                "query_id": "q040",
                "answer_path": "clarification",
                "handling_pass": True,
                "evidence_supported": None,
                "reviewer": "synthetic-test-fixture-only",
                "note": "unit test only, not a real human judgment",
            }
        ],
    )
    assert provided["status"] == "provided"
    assert provided["judged_count"] == 1 and provided["pass_count"] == 1
    assert provided["pass_rate"] == 1.0 and provided["human_review_coverage"] == 1.0
    assert provided["path_counts"] == {
        "clarification": 1,
        "algorithm_classification": 0,
        "other": 0,
    }
    assert provided["classification_evidence_supported_rate"] is None


@pytest.mark.parametrize(
    ("path", "passes", "reviewer"),
    [
        ("invalid_path", True, "x"),
        ("clarification", "yes", "x"),
        ("clarification", True, ""),
    ],
)
def test_invalid_path_judgment_is_rejected(path, passes, reviewer):
    with pytest.raises(ValueError):
        evaluate_ambiguous_handling(
            [{"id": "q040", "type": "ambiguous"}],
            [
                {
                    "query_id": "q040",
                    "answer_path": path,
                    "handling_pass": passes,
                    "reviewer": reviewer,
                }
            ],
        )


def test_v4_candidate_remains_unfrozen_and_all_required_decisions_are_recorded():
    q, r, meta = load_dataset(EVAL / "datasets" / "v4-candidate")
    qmap = {x["id"]: x for x in q}
    assert len(q) == 40 and len(r) == 69 == meta["qrel_count"]
    assert meta["version"] == "v4-candidate" and meta["derived_from"] == "v3-candidate"
    assert meta["frozen"] is False and meta["human_verified"] is False
    assert meta["human_review_required"] is True
    assert meta["split_counts"] == {"tune": 32, "test": 8}
    assert (
        meta["requires_multi_semester_evidence_count"],
        meta["primary_cross_semester_required_count"],
    ) == (13, 12)
    assert meta["requires_explicit_history_query_ids"] == ["q014", "q028"]
    assert meta["requires_human_reconfirmation_count"] == 10
    assert meta["leader_spotcheck_2026_12_24"]["original_agree_retain_count"] == 8
    assert meta["leader_spotcheck_2026_12_24"]["original_pending_revision_count"] == 7
    assert qmap["q003"]["split"] == "tune" and qmap["q003"]["type"] == "cross_semester"
    assert qmap["q007"]["requires_multi_semester_evidence"] is True
    assert qmap["q011"]["type"] == "cross_semester"
    assert qmap["q020"]["split"] == "test" and qmap["q020"]["type"] == "multi_hop"
    assert qmap["q020"]["requires_multi_semester_evidence"] is True
    assert qmap["q028"]["requires_explicit_history"] is True
    assert qmap["q028"]["history_scope"]["version_ids"]
    assert (
        qmap["q013"]["query"]
        != "数据库原理 SQL 查询与程序设计基础中的循环、数组有什么关系？"
    )
    assert qmap["q040"]["answer_paths"][0]["path_id"] == "clarification"
    assert qmap["q040"]["answer_paths"][0]["citation_requirement"] == "none"
    assert qmap["q040"]["expected_evidence"][0]["grade"] == 2
    # The two chosen path-specific evidence rows are relevant but not globally
    # necessary for all answer paths.
    assert all(row["necessary"] is False for row in r if row["query_id"] == "q040")
    assert all(qmap[qid]["human_verified"] is False for qid in qmap)
    # D06 is only cited by the two explicitly history-scoped questions.
    assert sorted({row["query_id"] for row in r if row["doc_id"] == "D06"}) == [
        "q014",
        "q028",
    ]
    # New and revised questions carry no inferred human confirmation marker.
    for qid in ("q003", "q007", "q011", "q020"):
        assert qmap[qid]["status"] == "leader_revision_draft_pending_reconfirmation"
        assert qmap[qid]["reviewer_type"] == "ai"
