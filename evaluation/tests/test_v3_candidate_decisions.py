"""Acceptance checks for leader-approved v3-candidate technical corrections."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from xuemai_eval.dataset import load_dataset

EVAL = Path(__file__).resolve().parents[1]


def _v3():
    return load_dataset(EVAL / "datasets" / "v3-candidate")


def test_v3_candidate_is_still_unfrozen_ai_assisted_candidate_with_original_40_32_8():
    queries, qrels, meta = _v3()
    assert len(queries) == 40 and len(qrels) == 71
    assert meta["version"] == "v3-candidate" and meta["derived_from"] == "v2-candidate"
    assert meta["frozen"] is False and meta["human_verified"] is False
    assert meta["human_review_required"] is True
    assert meta["review_method"] == "ai_assisted" and meta["reviewer_type"] == "ai"
    assert meta["status"] == "leader_decision_applied_pending_human_spotcheck"
    assert {q["split"] for q in queries} == {"tune", "test"}
    assert sum(1 for q in queries if q["split"] == "test") == 8
    assert sum(1 for q in queries if q["split"] == "tune") == 32
    assert all(q["human_verified"] is False for q in queries)
    assert all(r["human_verified"] is False for r in qrels)
    v2meta = json.loads(
        (EVAL / "datasets" / "v2-candidate" / "META.json").read_text(encoding="utf-8")
    )
    assert v2meta["version"] == "v2-candidate" and v2meta["human_verified"] is False


def test_q005_direct_necessary_function_evidence_grade_is_two():
    queries, qrels, _ = _v3()
    q005 = next(q for q in queries if q["id"] == "q005")
    direct = [
        e
        for e in q005["expected_evidence"]
        if e["doc_id"] == "D01" and e["para_index"] == 11
    ]
    assert (
        len(direct) == 1 and direct[0]["necessary"] is True and direct[0]["grade"] == 2
    )
    qrel = next(
        r
        for r in qrels
        if r["query_id"] == "q005" and r["doc_id"] == "D01" and r["para_index"] == 11
    )
    assert qrel["grade"] == 2 and qrel["necessary"] is True
    assert "函数" in q005["query"] and any(
        "函数" in point for point in q005["expected_answer_points"]
    )


def test_q010_now_requires_database_bplus_structure_not_only_data_structure_paragraph():
    queries, qrels, _ = _v3()
    q010 = next(q for q in queries if q["id"] == "q010")
    assert "B+ 树" in q010["query"] and "结构" in q010["query"]
    joined = " ".join(q010["expected_answer_points"])
    assert "非叶子节点" in joined and "叶子节点" in joined and "范围查询" in joined
    rows = [r for r in qrels if r["query_id"] == "q010" and r["necessary"] is True]
    assert {r["doc_id"] for r in rows} == {"D02", "D07"}
    assert all(
        "B+ 树的非叶子节点" in r["evidence_quote"] for r in rows if r["doc_id"] == "D07"
    )
    assert q010["requires_multi_semester_evidence"] is True
    assert "2024-2025-2" in q010["necessary_evidence_semesters"]
    assert "2025-2026-1" in q010["necessary_evidence_semesters"]


def test_q007_is_knowledge_relation_only_while_q020_keeps_primary_multi_hop_with_attribute():
    queries, _, meta = _v3()
    q = {item["id"]: item for item in queries}
    assert q["q007"]["type"] == "cross_semester"
    assert q["q007"]["requires_multi_semester_evidence"] is False
    assert q["q007"]["necessary_evidence_semesters"] == ["2025-2026-1"]
    assert q["q007"]["cross_semester_attribute"] == "knowledge_relation_only"
    assert q["q015"]["type"] == "multi_hop"
    qrels = _v3()[1]
    d08 = next(r for r in qrels if r["query_id"] == "q015" and r["doc_id"] == "D08")
    assert d08["necessary"] is False
    assert q["q020"]["type"] == "multi_hop"
    assert q["q020"]["requires_multi_semester_evidence"] is True
    assert q["q020"]["cross_semester_attribute"] == "secondary_required_evidence"
    assert q["q020"]["split"] == "test"
    assert "q020" in meta["requires_multi_semester_evidence_query_ids"]
    assert "q007" not in meta["requires_multi_semester_evidence_query_ids"]
    assert meta["cross_semester_required_count"] == 12


def test_q014_versions_confirmed_and_only_q014_has_explicit_history_scope():
    queries, qrels, meta = _v3()
    q014 = next(q for q in queries if q["id"] == "q014")
    assert q014["requires_explicit_history"] is True
    assert q014["history_scope"]["include_history"] is True
    assert q014["history_scope"]["file_ids"] == ["D06", "D07"]
    assert meta["requires_explicit_history_query_ids"] == ["q014"]
    assert all(
        not q.get("requires_explicit_history") for q in queries if q["id"] != "q014"
    )
    evidence = [
        e
        for q in queries
        for e in q.get("expected_evidence", [])
        if e.get("doc_id") in {"D06", "D07"}
    ]
    assert evidence and all(
        e["version_relation"].startswith("confirmed_") for e in evidence
    )
    assert all(
        r["version_relation"].startswith("confirmed_")
        for r in qrels
        if r["doc_id"] in {"D06", "D07"}
    )


def test_q035_narrow_no_answer_and_q040_remains_ambiguous():
    queries, qrels, _ = _v3()
    q = {item["id"]: item for item in queries}
    assert q["q035"]["type"] == "no_answer" and q["q035"]["split"] == "test"
    assert "当前提供" in q["q035"]["query"] and "快照读" in q["q035"]["query"]
    assert "实现" in q["q035"]["query"]
    assert not [r for r in qrels if r["query_id"] == "q035"]
    assert q["q040"]["type"] == "ambiguous" and q["q040"]["split"] == "test"
    assert any(
        "澄清" in p or "分情况" in p or "不同排序" in p
        for p in q["q040"]["expected_answer_points"]
    )


def test_q011_description_matches_original_p17_and_inventory_hashes_match_canonical_files():
    inventory = json.loads(
        (EVAL / "reports" / "stage07-parser-inventory.json").read_text(encoding="utf-8")
    )
    docs = {d["file_id"]: d for d in inventory["documents"]}
    for doc in docs.values():
        actual = hashlib.sha256(
            (EVAL.parent / doc["relative_path"]).read_bytes()
        ).hexdigest()
        assert doc["file_sha256"] == actual
    p17 = docs["D07"]["paragraphs"][17]["text"]
    assert p17.startswith("程序设计基础中的循环与数组")
    assert "联合索引" not in p17 and "覆盖索引" not in p17
    assert "联合索引" in docs["D07"]["paragraphs"][14]["text"]
    queries, _, _ = _v3()
    q011 = next(q for q in queries if q["id"] == "q011")
    assert "D07 p17" in q011["review_note"]
    assert "D07 p14" in q011["review_note"]
