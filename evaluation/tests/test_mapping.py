"""确定性证据映射测试：精确文本、段落/页码定位、歧义、跨块与运行时导出。"""

from __future__ import annotations

import pytest
from xuemai_eval.mapping import (
    map_evidence,
    mapping_summary,
    reference_corpora,
    runtime_chunks_from_export,
)


def _child(
    chunk_id: str,
    content: str,
    para_start: int,
    para_end: int,
    page: int | None = 3,
) -> dict[str, object]:
    return {
        "chunk_id": chunk_id,
        "chunk_type": "child",
        "content": content,
        "page_start": page,
        "page_end": page,
        "para_start": para_start,
        "para_end": para_end,
    }


def _inventory(
    *,
    paragraphs: list[dict[str, object]],
    children: list[dict[str, object]],
    file_id: str = "D1",
    logical_doc_id: str = "L1",
) -> dict[str, object]:
    return {
        "documents": [
            {
                "file_id": file_id,
                "logical_doc_id": logical_doc_id,
                "file_sha256": "sha-" + file_id,
                "semester": "2024-2025-1",
                "course": "测试课程",
                "duplicate_of": None,
                "paragraphs": paragraphs,
                "chunks": {"parents": [], "children": children},
            }
        ]
    }


def _evidence(**extra: object) -> dict[str, object]:
    row: dict[str, object] = {
        "query_id": "q1",
        "doc_id": "D1",
        "para_index": 1,
        "page": 3,
        "grade": 2,
        "evidence_quote": "Alpha beta gamma",
        "necessary": True,
    }
    row.update(extra)
    return row


def test_exact_quote_matches_reference_chunk_without_fuzz() -> None:
    inventory = _inventory(
        paragraphs=[
            {"para_index": 1, "text": "Alpha  beta gamma", "page": 3},
            {"para_index": 2, "text": "delta epsilon", "page": 4},
        ],
        children=[
            _child("c1", "Alpha  beta gamma", 1, 1, 3),
            _child("c2", "delta epsilon", 2, 2, 4),
        ],
    )
    mapped = map_evidence(inventory, [_evidence(evidence_quote="Alpha beta gamma")])
    row = mapped[0]
    assert row["match_status"] == "matched"
    assert row["matched_chunk_id"] == "c1"
    assert row["file_id"] == "D1"
    assert row["logical_doc_id"] == "L1"
    assert row["file_sha256"] == "sha-D1"
    assert row["runtime_verified"] is False
    assert row["verification_scope"] == "stage6_reference"
    assert row["manual_review_required"] is False


def test_unannotated_necessary_is_not_promoted_to_true() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    evidence = _evidence()
    del evidence["necessary"]
    row = map_evidence(inventory, [evidence])[0]
    assert row["match_status"] == "matched"
    assert row["necessary"] is None


def test_fuzzy_similarity_is_not_accepted() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    row = map_evidence(inventory, [_evidence(evidence_quote="Alpha beta gama")])[0]
    assert row["match_status"] == "unmatched_quote"
    assert row["matched_chunk_id"] is None


def test_runtime_scope_requires_full_export_contract() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    runtime_map = {
        "schema_version": "stage07-runtime-chunk-map-v3",
        "provenance": "real_runtime",
        "documents": [
            {
                "file_id": "D1",
                "logical_doc_id": "L1",
                "file_sha256": "sha-D1",
                "version_id": "runtime-version-0001",
                "chunks": [_child("runtime-c1", "Alpha beta gamma", 1, 1)],
            }
        ],
    }
    row = map_evidence(inventory, [_evidence()], runtime_map=runtime_map)[0]
    assert row["match_status"] == "matched"
    assert row["matched_chunk_id"] == "runtime-c1"
    assert row["version_id"] == "runtime-version-0001"
    assert row["runtime_verified"] is True
    assert row["verification_scope"] == "runtime"
    with pytest.raises(ValueError, match="schema_version"):
        runtime_chunks_from_export(
            {"schema_version": "wrong", "documents": []}, inventory["documents"]
        )
    with pytest.raises(ValueError, match="version_id"):
        runtime_chunks_from_export(
            {
                "schema_version": "stage07-runtime-chunk-map-v3",
                "provenance": "real_runtime",
                "documents": [{"file_id": "D1", "logical_doc_id": "L1", "chunks": []}],
            },
            inventory["documents"],
        )
    missing = map_evidence(
        inventory,
        [_evidence()],
        runtime_map={
            "schema_version": "stage07-runtime-chunk-map-v3",
            "provenance": "real_runtime",
            "documents": [],
        },
    )[0]
    assert missing["match_status"] == "runtime_missing_document"

    with pytest.raises(ValueError, match="provenance"):
        runtime_chunks_from_export(
            {"schema_version": "stage07-runtime-chunk-map-v3", "documents": []},
            inventory["documents"],
        )

    synthetic = dict(runtime_map, provenance="synthetic_fixture")
    synthetic_row = map_evidence(inventory, [_evidence()], runtime_map=synthetic)[0]
    assert synthetic_row["match_status"] == "matched"
    assert synthetic_row["verification_scope"] == "runtime_synthetic"
    assert synthetic_row["runtime_verified"] is False
    assert synthetic_row["runtime_map_provenance"] == "synthetic_fixture"
    assert synthetic_row["manual_review_required"] is True

    external = dict(runtime_map, provenance="external_unverified")
    external_row = map_evidence(inventory, [_evidence()], runtime_map=external)[0]
    assert external_row["verification_scope"] == "runtime_external_unverified"
    assert external_row["runtime_verified"] is False
    assert external_row["manual_review_required"] is True


def test_page_mismatch_flags_manual_review_but_keeps_text_match() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    row = map_evidence(inventory, [_evidence(page=9)])[0]
    assert row["match_status"] == "matched"
    assert row["manual_review_required"] is True
    assert any("page 不一致" in issue for issue in row["issues"])


def test_para_index_mismatch_is_manual_review_not_automatic() -> None:
    inventory = _inventory(
        paragraphs=[
            {"para_index": 1, "text": "Alpha beta gamma", "page": 3},
            {"para_index": 2, "text": "delta epsilon", "page": 4},
        ],
        children=[
            _child("c1", "Alpha beta gamma", 1, 1, 3),
            _child("c2", "delta epsilon", 2, 2, 4),
        ],
    )
    row = map_evidence(
        inventory, [_evidence(para_index=1, evidence_quote="delta epsilon", page=4)]
    )[0]
    assert row["match_status"] == "matched"
    assert row["matched_chunk_id"] == "c2"
    assert row["manual_review_required"] is True
    assert any("para_index 不一致" in issue for issue in row["issues"])


def test_same_word_in_two_paragraphs_is_disambiguated_by_paragraph() -> None:
    inventory = _inventory(
        paragraphs=[
            {"para_index": 1, "text": "结构是系统的组织方式", "page": 2},
            {"para_index": 2, "text": "结构", "page": 2},
        ],
        children=[
            _child("c1", "结构是系统的组织方式", 1, 1, 2),
            _child("c2", "结构", 2, 2, 2),
        ],
    )
    row = map_evidence(
        inventory,
        [_evidence(para_index=1, page=2, evidence_quote="结构")],
    )[0]
    assert row["match_status"] == "matched"
    assert row["matched_chunk_id"] == "c1"


def test_multiple_chunks_in_same_paragraph_are_ambiguous() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta alpha", "page": 3}],
        children=[
            _child("c1", "Alpha beta", 1, 1),
            _child("c2", "Alpha alpha", 1, 1),
        ],
    )
    row = map_evidence(inventory, [_evidence(evidence_quote="Alpha")])[0]
    assert row["match_status"] == "ambiguous_chunk"
    assert row["matched_chunk_id"] is None
    assert set(row["candidate_chunk_ids"]) == {"c1", "c2"}
    assert set(row["matched_chunk_ids"]) == {"c1", "c2"}
    assert row["manual_review_required"] is True


def test_quote_across_chunks_is_not_auto_assigned() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma delta", "page": 3}],
        children=[
            _child("c1", "Alpha beta", 1, 1),
            _child("c2", "gamma delta", 1, 1),
        ],
    )
    row = map_evidence(inventory, [_evidence(evidence_quote="beta gamma")])[0]
    assert row["match_status"] == "spans_multiple_chunks"
    assert row["matched_chunk_id"] is None
    assert set(row["candidate_chunk_ids"]) == {"c1", "c2"}


def test_unmatched_doc_empty_quote_and_missing_paragraph() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    assert (
        map_evidence(inventory, [_evidence(doc_id="NOPE")])[0]["match_status"]
        == "unmatched_doc"
    )
    assert (
        map_evidence(inventory, [_evidence(evidence_quote="")])[0]["match_status"]
        == "unmatched_empty_quote"
    )
    assert (
        map_evidence(inventory, [_evidence(evidence_quote="not present")])[0][
            "match_status"
        ]
        == "unmatched_quote"
    )


def test_duplicate_logical_documents_keep_separate_reference_corpora() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    duplicate = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c2", "Alpha beta gamma", 1, 1)],
        file_id="D2",
        logical_doc_id="L1",
    )
    inventory["documents"].extend(duplicate["documents"])
    corpora = reference_corpora(inventory["documents"])
    assert list(corpora) == ["D1", "D2"]
    assert [chunk.chunk_id for chunk in corpora["D1"].chunks] == ["c1"]
    assert [chunk.chunk_id for chunk in corpora["D2"].chunks] == ["c2"]
    row = map_evidence(inventory, [_evidence(doc_id="D2")])[0]
    assert row["match_status"] == "matched"
    assert row["matched_chunk_id"] == "c2"
    ambiguous = map_evidence(inventory, [_evidence(doc_id="", logical_doc_id="L1")])[0]
    assert ambiguous["match_status"] == "ambiguous_document"
    assert ambiguous["matched_chunk_id"] is None


def test_full_chunk_id_is_checked_exactly() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta alpha", "page": 3}],
        children=[
            _child("c1", "Alpha beta", 1, 1),
            _child("c2", "Alpha alpha", 1, 1),
        ],
    )
    exact = map_evidence(inventory, [_evidence(chunk_id="c1", evidence_quote="Alpha")])[
        0
    ]
    assert exact["match_status"] == "matched"
    assert exact["matched_chunk_id"] == "c1"
    missing = map_evidence(
        inventory, [_evidence(chunk_id="c9", evidence_quote="Alpha")]
    )[0]
    assert missing["match_status"] == "chunk_id_not_in_version"
    assert missing["matched_chunk_id"] is None
    wrong = map_evidence(
        inventory, [_evidence(chunk_id="c2", evidence_quote="Alpha beta")]
    )[0]
    assert wrong["match_status"] == "chunk_id_mismatch"
    assert wrong["matched_chunk_id"] is None


def test_section_mismatch_requires_manual_review() -> None:
    inventory = _inventory(
        paragraphs=[
            {
                "para_index": 1,
                "text": "Alpha beta gamma",
                "page": 3,
                "section": "第1章",
            }
        ],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    row = map_evidence(inventory, [_evidence(section="第2章")])[0]
    assert row["match_status"] == "matched"
    assert row["manual_review_required"] is True
    assert any("section 不一致" in issue for issue in row["issues"])


def test_runtime_version_id_must_match_and_never_default() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    runtime_map = {
        "schema_version": "stage07-runtime-chunk-map-v3",
        "provenance": "real_runtime",
        "documents": [
            {
                "file_id": "D1",
                "logical_doc_id": "L1",
                "file_sha256": "sha-D1",
                "version_id": "version-A",
                "chunks": [_child("runtime-A", "Alpha beta gamma", 1, 1)],
            },
            {
                "file_id": "D1",
                "logical_doc_id": "L1",
                "file_sha256": "sha-D1",
                "version_id": "version-B",
                "chunks": [_child("runtime-B", "Alpha beta gamma", 1, 1)],
            },
        ],
    }
    missing_version = map_evidence(inventory, [_evidence()], runtime_map=runtime_map)[0]
    assert missing_version["match_status"] == "runtime_version_ambiguous"
    mismatch = map_evidence(
        inventory, [_evidence(version_id="version-C")], runtime_map=runtime_map
    )[0]
    assert mismatch["match_status"] == "runtime_version_mismatch"
    exact = map_evidence(
        inventory, [_evidence(version_id="version-B")], runtime_map=runtime_map
    )[0]
    assert exact["match_status"] == "matched"
    assert exact["version_id"] == "version-B"
    assert exact["matched_chunk_id"] == "runtime-B"


def test_mapping_summary_counts_statuses() -> None:
    inventory = _inventory(
        paragraphs=[{"para_index": 1, "text": "Alpha beta gamma", "page": 3}],
        children=[_child("c1", "Alpha beta gamma", 1, 1)],
    )
    rows = map_evidence(
        inventory,
        [_evidence(), _evidence(doc_id="NOPE")],
    )
    summary = mapping_summary(rows)
    assert summary["evidence_count"] == 2
    assert summary["matched_count"] == 1
    assert summary["unmatched_count"] == 1
    assert summary["runtime_verified_count"] == 0
