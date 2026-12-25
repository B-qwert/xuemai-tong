"""Final v6 delivery invariants: corrected BCNF, q033 revision, final decisions.

These are AI-assisted data/code consistency tests, not human-verification claims.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path

from xuemai_eval.dataset import load_dataset

REPO = Path(__file__).resolve().parents[2]
EVAL = REPO / "evaluation"
ARCHIVE = EVAL / "reports" / "archive" / "pre-bcnf-correction-2026-12-24"
OLD_D07_SHA = "3ba3709ff9c4b638ecc74d4f441de3ffb9e296edbd912fe2c812e137eeb630f7"
NEW_D07_SHA = "55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc"


def _load(version: str):
    q, r, meta = load_dataset(EVAL / "datasets" / version)
    return q, r, meta, {x["id"]: x for x in q}


def _rels_by_query(r):
    out: dict[str, list[dict]] = {}
    for row in r:
        out.setdefault(row["query_id"], []).append(row)
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_v6_counts_fixed_split_are_final_candidate_not_frozen():
    q, r, meta, _ = _load("v6-candidate")
    assert len(q) == 40 and len({x["id"] for x in q}) == 40
    assert len(r) == 68 == meta["qrel_count"]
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
    assert meta["version"] == "v6-candidate" and meta["derived_from"] == "v5-candidate"
    assert meta["status"] == "FINAL_CANDIDATE_READY_FOR_G1_FREEZE_AUTHORIZATION"
    assert meta["frozen"] is False and meta["human_verified"] is False
    assert meta["requires_human_reconfirmation_count"] == 0
    assert all(x["human_verified"] is False for x in q)
    assert all(x["requires_human_reconfirmation"] is False for x in q)
    assert "frozen=false" in (
        EVAL / "datasets" / "v6-candidate" / "README.md"
    ).read_text(encoding="utf-8")


def test_v6_real_human_coverage_28_judgments_20_distinct():
    _, _, meta, qm = _load("v6-candidate")
    c = meta["human_decision_coverage"]
    assert c["round1_judgments"] == 15 and c["round2_judgments"] == 10
    assert c["round3_final_new_question_judgments"] == 3
    assert c["total_judgments"] == 28 and c["distinct_questions"] == 20
    assert c["round1_round2_overlap"] == 7
    assert c["round3_repeat_covered"] == ["q029"]
    assert c["round3_newly_covered"] == ["q009", "q032"]
    assert c["covered_test_questions"] == 8 and c["covered_tune_questions"] == 12
    assert c["unreviewed_questions"] == 20 and len(c["unreviewed_ids"]) == 20
    assert c["final_legacy_decisions"] == 3
    assert (
        c["central_and_legacy_are_policy_authorizations_not_per_question_judgments"]
        is True
    )
    assert c["q033_minimal_revision_not_added_to_coverage"] is True
    assert qm["q009"]["final_new_question_decision_2026_12_24"]["decision_code"] == "A"
    assert qm["q029"]["final_new_question_decision_2026_12_24"]["decision_code"] == "B"
    assert qm["q032"]["final_new_question_decision_2026_12_24"]["decision_code"] == "A"
    assert qm["q015"]["final_legacy_decision_2026_12_24"]["id"] == 2
    assert qm["q018"]["final_legacy_decision_2026_12_24"]["id"] == 3
    assert qm["q033"]["final_legacy_decision_2026_12_24"]["id"] == 1
    # q018/q033 remain unreviewed individually; q015 was already reviewed in
    # round 2. The final legacy decisions add no individual coverage to any.
    assert {"q018", "q033"} <= set(c["unreviewed_ids"])


def test_v6_q029_superkey_correction_and_no_wrong_bcnf_in_current_candidate():
    q, r, _, qm = _load("v6-candidate")
    q029 = qm["q029"]
    assert (
        q029["query"]
        == "数据库原理笔记第2版中的巴斯范式（BCNF）要求：每个非平凡函数依赖的决定因素必须是什么？"
    )
    assert q029["expected_answer_points"] == [
        "每个非平凡函数依赖的决定因素必须是该关系模式的超键（Superkey）。",
        "对于关系模式中的每一个非平凡函数依赖 X→Y，X 必须是该关系模式的超键；候选键是最小超键，但超键不一定是候选键。",
    ]
    assert q029["split"] == "tune" and q029["type"] == "single_hop"
    assert q029["requires_explicit_history"] is False
    assert q029["requires_multi_semester_evidence"] is False
    q029_r = [row for row in r if row["query_id"] == "q029"]
    assert len(q029_r) == 1 and (q029_r[0]["doc_id"], q029_r[0]["para_index"]) == (
        "D07",
        8,
    )
    assert q029_r[0]["grade"] == 2 and q029_r[0]["necessary"] is True
    assert "超键（Superkey）" in q029_r[0]["evidence_quote"]
    assert "决定因素都是候选键" not in q029_r[0]["evidence_quote"]
    assert "决定因素都是候选键" not in " ".join(q029["expected_answer_points"])
    assert all("决定因素都是候选键" not in row["evidence_quote"] for row in r)
    assert all("决定因素都是候选键" not in q["expected_answer_points"][0] for q in q)
    assert all(
        "决定因素都是候选键" not in row["quote"]
        for q in q
        for row in q.get("expected_evidence", [])
    )


def test_v6_q033_minimal_revision_is_supported_by_d04p4_and_q019_unchanged():
    _q, r, _, qm = _load("v6-candidate")
    _q5, r5, _, q5m = _load("v5-candidate")
    q033 = qm["q033"]
    assert (
        q033["query"]
        == "实验要求分别用哪两种存储方式实现栈和队列，并要求分析哪些操作的时间复杂度？"
    )
    assert q033["expected_answer_points"] == [
        "使用数组和链表两种存储方式实现栈和队列。",
        "分析入栈、出栈、入队、出队操作的时间复杂度。",
    ]
    assert q033["split"] == "tune" and q033["type"] == "single_hop"
    assert (
        q033["requires_multi_semester_evidence"] is False
        and q033["requires_explicit_history"] is False
    )
    by_q = _rels_by_query(r)
    assert [
        (x["doc_id"], x["para_index"], x["grade"], x["necessary"]) for x in by_q["q033"]
    ] == [("D04", 4, 2, True)]
    quote = by_q["q033"][0]["evidence_quote"]
    assert "分别用数组和链表实现栈与队列" in quote
    assert "入栈、出栈、入队、出队操作的时间复杂度" in quote
    assert (
        q033["final_legacy_decision_2026_12_24"]["effective_evidence_para_index"] == 4
    )
    # q019 was already approved/fixed in v5; its question/answer/qrel/type stay.
    for key in (
        "query",
        "expected_answer_points",
        "expected_evidence",
        "type",
        "split",
    ):
        assert qm["q019"][key] == q5m["q019"][key]
    assert not (
        {(x["doc_id"], x["para_index"]) for x in by_q["q033"]}
        & {(x["doc_id"], x["para_index"]) for x in by_q["q019"]}
    )
    assert (
        _load("v6-candidate")[1] != r5
    )  # actual evidence dataset changed (q033 plus D07 quote)


def test_v6_q009_q032_final_A_keep_content_and_q016_only_syncs_corrected_quote():
    _q, r, _, qm = _load("v6-candidate")
    _, _, _, v5 = _load("v5-candidate")
    for qid in ("q009", "q032"):
        for key in (
            "query",
            "expected_answer_points",
            "expected_concepts",
            "expected_evidence",
            "type",
            "split",
        ):
            assert qm[qid][key] == v5[qid][key], (qid, key)
        assert qm[qid]["requires_human_reconfirmation"] is False
        assert qm[qid]["final_new_question_decision_2026_12_24"]["decision_code"] == "A"
    # q016 is confirmed unchanged in content/category; only paragraph text synced.
    assert qm["q016"]["query"] == v5["q016"]["query"]
    assert qm["q016"]["expected_answer_points"] == v5["q016"]["expected_answer_points"]
    assert qm["q016"]["type"] == "single_hop" and qm["q016"]["split"] == "tune"
    by_q = _rels_by_query(r)
    assert len(by_q["q016"]) == 1
    assert "超键（Superkey）" in by_q["q016"][0]["evidence_quote"]
    assert by_q["q016"][0]["evidence_quote"] == by_q["q029"][0]["evidence_quote"]


def test_v6_q015_q018_retain_multi_hop_and_history_uses_only_fresh_v6_ids():
    _q, _, meta, qm = _load("v6-candidate")
    _, _, _, v5m = _load("v5-candidate")
    assert qm["q015"]["type"] == "multi_hop" and qm["q015"]["split"] == "test"
    assert qm["q018"]["type"] == "multi_hop" and qm["q018"]["split"] == "tune"
    for qid in ("q015", "q018"):
        assert qm[qid]["expected_answer_points"] == v5m[qid]["expected_answer_points"]
        assert qm[qid]["query"] == v5m[qid]["query"]
    assert meta["requires_explicit_history_query_ids"] == ["q014", "q028"]
    hist = meta["history_scope_runtime"]
    assert hist["mapping_dataset_version"] == "v6-candidate"
    assert hist["index_build_id"] == "stage07-delivery-6cb4287151de"
    for qid in ("q014", "q028"):
        assert (
            qm[qid]["history_scope"]["runtime_index_build_id"] == hist["index_build_id"]
        )
        assert set(qm[qid]["history_scope"]["version_ids"]) != set(
            v5m[qid]["history_scope"]["version_ids"]
        )
    assert qm["q014"]["history_scope"]["version_ids"] == hist["q014_version_ids"]
    assert qm["q028"]["history_scope"]["version_ids"] == hist["q028_version_ids"]
    assert len(hist["q014_version_ids"]) == 2 and len(hist["q028_version_ids"]) == 1
    assert hist["q028_version_ids"][0] == hist["q014_version_ids"][0]
    for vid in hist["q014_version_ids"] + hist["q028_version_ids"]:
        assert (
            len(vid) == 36 and vid.count("-") == 4
        )  # actual UUIDs, not string placeholders


def test_v6_generator_d07_inventory_manifest_and_archive_are_consistent():
    d07_path = (
        REPO
        / "sample-data"
        / "public"
        / "markdown"
        / "2025-2026-1_数据库原理_笔记_02.md"
    )
    assert _sha(d07_path) == NEW_D07_SHA
    text = d07_path.read_text(encoding="utf-8")
    assert "必须是该关系模式的超键（Superkey）" in text
    assert "决定因素都是候选键" not in text
    # Generator's actual string constant must match the generated file bytes.
    spec = importlib.util.spec_from_file_location(
        "stage07_generate_samples", REPO / "sample-data" / "generate_samples.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    assert module.MD_NOTES_V2.encode("utf-8") == d07_path.read_bytes()
    # Current inventory and manifest reference the corrected hash/text.
    inventory = json.loads(
        (EVAL / "reports" / "stage07-parser-inventory.json").read_text(encoding="utf-8")
    )
    inv_d07 = next(d for d in inventory["documents"] if d["file_id"] == "D07")
    assert inv_d07["file_sha256"] == NEW_D07_SHA
    assert inv_d07["paragraphs"][8]["text"] in module.MD_NOTES_V2
    manifest = json.loads((EVAL / "docs_manifest.json").read_text(encoding="utf-8"))
    correction = manifest["content_corrections"][0]
    assert (
        correction["previous_sha256"] == OLD_D07_SHA
        and correction["corrected_sha256"] == NEW_D07_SHA
    )
    pre_file = ARCHIVE / "2025-2026-1_数据库原理_笔记_02.md"
    assert _sha(pre_file) == OLD_D07_SHA
    assert "决定因素都是候选键" in pre_file.read_text(encoding="utf-8")
    pre_inv = ARCHIVE / "stage07-parser-inventory-pre-bcnf.json"
    assert (
        _sha(pre_inv)
        == json.loads((ARCHIVE / "baseline.json").read_text(encoding="utf-8"))[
            "old_inventory_sha256"
        ]
    )


def test_v6_embedded_quality_audit_summary_matches_final_counts():
    _, _, meta, _ = _load("v6-candidate")
    qa = meta["quality_audit"]
    assert qa["dataset_validation_ok"] is True
    assert qa["validation_errors"] == [] and qa["bad_quotes_or_metadata"] == 0
    assert qa["qrel_count"] == 68 and qa["unordered_pairs_audited"] == 780
    assert qa["split_pair_counts"] == {
        "tune/tune": 496,
        "tune/test": 256,
        "test/test": 28,
    }
    assert qa["shared_evidence_paragraph_pairs"] == 52
    assert qa["shared_child_chunk_pairs"] == 102
    assert qa["q033_resolution"].startswith("authorized minimal revision applied")
    assert (
        "q015" in qa["q015_q018_retention_limitation"]
        and "q018" in qa["q015_q018_retention_limitation"]
    )
    fp = meta["corpus_fingerprint"]
    assert fp["d07_file_sha256"] == NEW_D07_SHA
    assert fp["file_count"] == 10 and fp["unique_sha_count"] == 8
