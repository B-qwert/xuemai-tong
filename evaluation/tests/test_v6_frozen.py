"""G1 authorized freeze integrity: v6-frozen is v6-candidate with metadata only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from xuemai_eval.dataset import load_dataset

EVAL = Path(__file__).resolve().parents[1]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_v6_frozen_is_g1_authorized_metadata_freeze_of_identical_content():
    cand = EVAL / "datasets" / "v6-candidate"
    frozen = EVAL / "datasets" / "v6-frozen"
    q, r, meta = load_dataset(frozen)
    cq, cr, cmeta = load_dataset(cand)
    assert meta["version"] == "v6-frozen" and meta["dataset_version"] == "v6-frozen"
    assert meta["status"] == "FROZEN_STAGE_07_G1_AUTHORIZED"
    assert meta["frozen"] is True and cmeta["frozen"] is False
    assert meta["frozen_from"] == "v6-candidate"
    assert meta["freeze_authorization"]["gate"] == "G1"
    assert meta["freeze_authorization"]["authorized"] is True
    assert "2026-12-24" in meta["frozen_at"]
    assert meta["human_verified"] is False
    assert all(x["human_verified"] is False for x in q)
    assert all(x["requires_human_reconfirmation"] is False for x in q)
    assert len(q) == 40 and len(r) == 68
    assert (frozen / "queries.jsonl").read_bytes() == (
        cand / "queries.jsonl"
    ).read_bytes()
    assert (frozen / "qrels.jsonl").read_bytes() == (cand / "qrels.jsonl").read_bytes()
    assert q == cq and r == cr
    assert meta["freeze_source_candidate_queries_sha256"] == _sha(
        cand / "queries.jsonl"
    )
    assert meta["freeze_source_candidate_qrels_sha256"] == _sha(cand / "qrels.jsonl")
    assert meta["freeze_source_candidate_meta_sha256"] == _sha(cand / "META.json")
    # Actual logical qrels are portable, no runtime UUID baked into chunk_id.
    assert all(row["chunk_id"] is None for row in r)
    bind = meta["runtime_binding"]
    assert bind["index_build_id"] == "stage07-delivery-6cb4287151de"
    assert bind["index_rebuilt_for_freeze"] is False
    assert bind["index_build_reused_without_change_for_frozen"] is True
    assert (
        bind["history_only"]["q014_version_ids"]
        == meta["history_scope_runtime"]["q014_version_ids"]
    )
    assert (
        bind["history_only"]["q028_version_ids"]
        == meta["history_scope_runtime"]["q028_version_ids"]
    )
    receipt = json.loads((frozen / "FREEZE_RECEIPT.json").read_text(encoding="utf-8"))
    assert receipt["dataset_version"] == "v6-frozen" and receipt["frozen"] is True
    assert receipt["authorized_gate"] == "G1"
    assert receipt["queries_bytes_identical_to_candidate"] is True
    assert receipt["qrels_bytes_identical_to_candidate"] is True
    assert receipt["index_rebuilt_for_freeze"] is False
    assert receipt["queries_sha256"] == _sha(frozen / "queries.jsonl")
    assert receipt["qrels_sha256"] == _sha(frozen / "qrels.jsonl")
    assert receipt["frozen_meta_sha256"] == _sha(frozen / "META.json")
    # Frozen copy still carries q029 superkey correction and q033 new D04 p4 evidence.
    qmap = {x["id"]: x for x in q}
    rmap: dict[str, list[dict]] = {}
    for row in r:
        rmap.setdefault(row["query_id"], []).append(row)
    assert qmap["q029"]["expected_answer_points"][0].endswith("超键（Superkey）。")
    assert qmap["q033"]["query"].startswith("实验要求分别用哪两种存储方式")
    assert [(x["doc_id"], x["para_index"]) for x in rmap["q033"]] == [("D04", 4)]
    assert all(
        x["type"] == "single_hop"
        for x in (qmap["q029"], qmap["q033"], qmap["q016"], qmap["q019"])
    )
    assert qmap["q015"]["type"] == "multi_hop" and qmap["q018"]["type"] == "multi_hop"
    assert (
        qmap["q009"]["final_new_question_decision_2026_12_24"]["decision_code"] == "A"
    )
    assert (
        qmap["q032"]["final_new_question_decision_2026_12_24"]["decision_code"] == "A"
    )
