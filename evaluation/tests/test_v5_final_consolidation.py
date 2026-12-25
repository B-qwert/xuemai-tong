"""Final consolidation invariants (v5 candidate; AI/version/audit checks only)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from xuemai_eval.dataset import load_dataset

EVAL = Path(__file__).resolve().parents[1]


def _v5():
    q, r, meta = load_dataset(EVAL / "datasets" / "v5-candidate")
    return q, r, meta, {x["id"]: x for x in q}


def _qrels_by_query(r):
    out: dict[str, list[dict]] = {}
    for row in r:
        out.setdefault(row["query_id"], []).append(row)
    return out


def test_v5_base_counts_types_and_fixed_split():
    q, r, meta, qm = _v5()
    assert len(q) == 40 and len({x["id"] for x in q}) == 40
    assert [x["id"] for x in q] == [f"q{i:03d}" for i in range(1, 41)]
    assert [x["id"] for x in q if x["split"] == "test"] == [
        "q005",
        "q010",
        "q015",
        "q020",
        "q025",
        "q030",
        "q035",
        "q040",
    ]
    assert Counter(x["split"] for x in q) == {"tune": 32, "test": 8}
    assert Counter(x["type"] for x in q) == {
        "cross_semester": 12,
        "multi_hop": 6,
        "single_hop": 15,
        "no_answer": 6,
        "ambiguous": 1,
    }
    assert len(r) == 68 == meta["qrel_count"]
    assert meta["version"] == "v5-candidate" and meta["derived_from"] == "v4-candidate"
    assert meta["status"] == "FINAL_CANDIDATE_READY_PENDING_HUMAN_CONFIRMATION"
    assert meta["frozen"] is False and meta["human_verified"] is False
    assert meta["human_review_required"] is True
    assert meta["split_counts"] == {"tune": 32, "test": 8}
    assert meta["type_counts"] == {
        "ambiguous": 1,
        "cross_semester": 12,
        "multi_hop": 6,
        "single_hop": 15,
        "no_answer": 6,
    }
    assert all(x["human_verified"] is False for x in q)
    assert all(x.get("reviewer_type") == "ai" for x in q)
    assert qm["q015"]["split"] == "test"


def test_v5_second_round_and_central_decisions_are_accurately_counted():
    _, _, meta, qm = _v5()
    cov = meta["human_decision_coverage"]
    assert cov["round1_judgments"] == 15 and cov["round2_judgments"] == 10
    assert cov["total_judgments"] == 25 and cov["distinct_questions"] == 18
    assert cov["overlap_7"] is True and cov["round2_newly_covered_ids"] == [
        "q016",
        "q028",
        "q029",
    ]
    assert cov["covered_test_count"] == 8 and cov["covered_tune_count"] == 10
    assert cov["unreviewed_count"] == 22
    assert cov["central_decision_count"] == 6
    assert cov["central_decisions_are_not_question_verifications"] is True
    assert meta["round2_human_decisions"] == {
        "judgments": 10,
        "agree_keep": 9,
        "pending_redesign": 1,
        "pending_redesign_query_ids": ["q029"],
    }
    assert meta["central_decisions_count"] == 6
    r2 = [x for x in qm.values() if "round2_human_decision_2026_12_24" in x]
    assert len(r2) == 10
    assert Counter(x["round2_human_decision_2026_12_24"]["decision"] for x in r2) == {
        "A": 9,
        "B": 1,
    }
    assert qm["q029"]["round2_human_decision_2026_12_24"]["decision"] == "B"
    # The six central decisions are recorded separately and are not counted as
    # six additional question-level human verifications.
    assert (
        len({x["id"] for x in qm.values() if x.get("central_decisions_2026_12_24")})
        >= 6
    )
    assert sorted(
        x["id"] for x in qm.values() if x.get("requires_human_reconfirmation")
    ) == [
        "q009",
        "q029",
        "q032",
    ]
    assert meta["requires_human_reconfirmation_count"] == 3


def test_v5_authorized_classification_changes_and_hold():
    _, _, _, qm = _v5()
    assert qm["q016"]["type"] == "single_hop" and qm["q016"]["split"] == "tune"
    assert qm["q019"]["type"] == "single_hop" and qm["q019"]["split"] == "tune"
    assert qm["q015"]["type"] == "multi_hop" and qm["q015"]["split"] == "test"
    assert qm["q029"]["type"] == "single_hop" and qm["q029"]["split"] == "tune"
    assert qm["q032"]["type"] == "single_hop" and qm["q032"]["split"] == "tune"
    assert qm["q009"]["type"] == "cross_semester" and qm["q009"]["split"] == "tune"
    assert qm["q029"]["query"] != "事务的 ACID 分别指哪四个特性？"
    assert qm["q032"]["query"] != "B+ 树为什么适合范围查询和排序？"
    assert (
        qm["q009"]["query"]
        != "数据库笔记第2版中 B+ 树的结构特征，与数据结构课程中的二叉搜索树有什么异同？"
    )


def test_v5_historical_snapshot_keeps_pre_correction_record_and_missing_approval_markers():
    # v5 is an immutable historical candidate created before the authorized
    # BCNF correction (v6 is authoritative).  This assertion preserves the
    # archived pre-correction snapshot, not the correct definition.
    _, r, _, qm = _v5()
    by_q = _qrels_by_query(r)
    expected = {
        "q009": [("D01", 4, 2, True), ("D02", 3, 2, True)],
        "q029": [("D07", 8, 2, True)],
        "q032": [("D08", 3, 2, True)],
    }
    for qid, values in expected.items():
        assert [
            (x["doc_id"], x["para_index"], x["grade"], x["necessary"])
            for x in by_q[qid]
        ] == values
        assert qm[qid]["requires_human_reconfirmation"] is True
        assert qm[qid]["human_verified"] is False
        assert qm[qid]["reviewer_type"] == "ai"
        assert qm[qid]["review_recommendation"] == "pending_final_human_confirmation"
    assert qm["q029"]["expected_answer_points"] == [
        "巴斯范式（BCNF）要求每个非平凡函数依赖的决定因素都是候选键。"
    ]
    assert {x["doc_id"] for x in by_q["q009"]} == {"D01", "D02"}
    assert qm["q009"]["requires_multi_semester_evidence"] is True
    assert qm["q009"]["history_scope"] is None
    assert qm["q029"]["history_scope"] is None and qm["q032"]["history_scope"] is None


def test_v5_fresh_history_scope_and_current_only_markers():
    _, r, meta, qm = _v5()
    by_q = _qrels_by_query(r)
    assert meta["requires_explicit_history_query_ids"] == ["q014", "q028"]
    hist = meta["history_scope_runtime"]
    assert hist["mapping_dataset_version"] == "v5-candidate"
    assert len(hist["q014_version_ids"]) == 2 and len(hist["q028_version_ids"]) == 1
    assert len(set(hist["q014_version_ids"])) == 2
    assert hist["q028_version_ids"][0] == hist["q014_version_ids"][0]
    for qid in ("q014", "q028"):
        scope = qm[qid]["history_scope"]
        assert scope["include_history"] is True
        assert scope["runtime_index_build_id"] == hist["index_build_id"]
    assert qm["q014"]["history_scope"]["version_ids"] == hist["q014_version_ids"]
    assert qm["q028"]["history_scope"]["version_ids"] == hist["q028_version_ids"]
    # D06 is referenced only by the two explicitly scoped questions; all other
    # logical qrels use current documents.
    assert sorted({x["query_id"] for x in r if x["doc_id"] == "D06"}) == [
        "q014",
        "q028",
    ]
    assert all(hist[f"q{qid}_version_ids"] for qid in ("014", "028"))
    assert len(by_q["q014"]) == 4 and len(by_q["q028"]) == 1


def test_v5_multisemester_special_paths_and_residual_subsumption_are_visible():
    q, r, meta, qm = _v5()
    by_q = _qrels_by_query(r)
    required = [x["id"] for x in q if x.get("requires_multi_semester_evidence") is True]
    assert required == [
        "q001",
        "q002",
        "q003",
        "q004",
        "q005",
        "q006",
        "q007",
        "q008",
        "q009",
        "q010",
        "q011",
        "q013",
        "q020",
    ]
    assert meta["requires_multi_semester_evidence_count"] == 13
    assert meta["secondary_cross_semester_multi_hop_ids"] == ["q020"]
    assert meta["quality_audit"]["dataset_validation_ok"] is True
    assert meta["quality_audit"]["validation_errors"] == []
    assert meta["quality_audit"]["unordered_pairs_audited"] == 780
    assert "q019/q033" in meta["quality_audit"]["unresolved_substantive_overlap"]
    assert all(
        not by_q.get(x) for x in ("q034", "q035", "q036", "q037", "q038", "q039")
    )
    assert qm["q040"]["type"] == "ambiguous" and len(by_q["q040"]) == 2
    assert all(x["necessary"] is False for x in by_q["q040"])
    assert all(x["grade"] == 2 for x in by_q["q040"])
    assert [x["path_id"] for x in qm["q040"]["answer_paths"]] == [
        "clarification",
        "algorithm_classification",
    ]
    assert qm["q019"]["expected_answer_points"][0].startswith("数组栈、链栈、循环队列")
    assert "O(1)" in qm["q033"]["expected_answer_points"][0]
    assert [
        (x["doc_id"], x["para_index"]) for x in qm["q019"]["expected_evidence"]
    ] == [("D04", 7)]
    assert [
        (x["doc_id"], x["para_index"]) for x in qm["q033"]["expected_evidence"]
    ] == [("D04", 7)]
