"""运行时 qrels 转换测试：只接受真实、唯一、完整的运行时证据映射。"""

from __future__ import annotations

import pytest
from xuemai_eval.runtime_qrels import RuntimeQrelsError, convert_runtime_qrels


def _qrel(**extra: object) -> dict[str, object]:
    row: dict[str, object] = {
        "query_id": "q1",
        "doc_id": "D1",
        "file_name": "demo.pdf",
        "para_index": 1,
        "grade": 2,
        "evidence_quote": "Alpha beta",
        "chunk_id": None,
        "status": "draft_pending_human_annotation",
    }
    row.update(extra)
    return row


def _mapping(**extra: object) -> dict[str, object]:
    row: dict[str, object] = {
        "query_id": "q1",
        "source_doc_id": "D1",
        "para_index": 1,
        "grade": 2,
        "quote": "Alpha beta",
        "match_status": "matched",
        "matched_chunk_id": "runtime-chunk-1",
        "matched_chunk_ids": ["runtime-chunk-1"],
        "chunk_type": "child",
        "version_id": "runtime-version-1",
        "runtime_verified": True,
        "verification_scope": "runtime",
        "runtime_map_provenance": "real_runtime",
        "manual_review_required": False,
    }
    row.update(extra)
    return row


def test_convert_matched_child_to_runtime_qrels() -> None:
    conversion = convert_runtime_qrels([_qrel()], [_mapping()])
    assert conversion.report["converted_count"] == 1
    assert conversion.report["rejected_count"] == 0
    row = conversion.rows[0]
    assert row["chunk_id"] == "runtime-chunk-1"
    assert row["version_id"] == "runtime-version-1"
    assert row["verification_scope"] == "runtime"
    assert row["runtime_map_provenance"] == "real_runtime"
    assert row["status"] == "draft_pending_human_annotation"


def test_convert_is_deterministic() -> None:
    first = convert_runtime_qrels(
        [_qrel(), _qrel(query_id="q2")], [_mapping(), _mapping(query_id="q2")]
    )
    second = convert_runtime_qrels(
        [_qrel(), _qrel(query_id="q2")], [_mapping(), _mapping(query_id="q2")]
    )
    assert first.rows == second.rows
    assert first.report == second.report


def test_non_real_runtime_is_rejected_by_default_but_preserved_when_allowed() -> None:
    synthetic = _mapping(
        runtime_map_provenance="synthetic_fixture",
        verification_scope="runtime_synthetic",
        runtime_verified=False,
    )
    with pytest.raises(RuntimeQrelsError, match="real_runtime"):
        convert_runtime_qrels([_qrel()], [synthetic])
    conversion = convert_runtime_qrels(
        [_qrel()], [synthetic], require_real_runtime=False
    )
    assert conversion.report["converted_count"] == 1
    assert conversion.rows[0]["runtime_map_provenance"] == "synthetic_fixture"
    assert conversion.rows[0]["verification_scope"] == "runtime_synthetic"
    assert conversion.rows[0]["chunk_id"] == "runtime-chunk-1"
    assert any(
        "不得标记为真实运行时映射" in item for item in conversion.report["warnings"]
    )


def test_ambiguous_mapping_is_rejected() -> None:
    conversion = convert_runtime_qrels(
        [_qrel()],
        [_mapping(matched_chunk_ids=["runtime-chunk-1", "runtime-chunk-2"])],
    )
    assert conversion.rows == []
    assert conversion.report["rejected_count"] == 1
    assert "匹配不唯一" in conversion.report["rejected"][0]["reason"]


def test_parent_chunk_is_rejected() -> None:
    conversion = convert_runtime_qrels([_qrel()], [_mapping(chunk_type="parent")])
    assert conversion.rows == []
    assert "chunk_type 不是 child" in conversion.report["rejected"][0]["reason"]


def test_missing_version_or_chunk_is_rejected() -> None:
    no_version = convert_runtime_qrels([_qrel()], [_mapping(version_id="")])
    assert "缺少完整 version_id" in no_version.report["rejected"][0]["reason"]
    no_chunk = convert_runtime_qrels(
        [_qrel()], [_mapping(matched_chunk_id="", matched_chunk_ids=[])]
    )
    assert "缺少 matched_chunk_id" in no_chunk.report["rejected"][0]["reason"]


def test_unmatched_or_manual_review_mapping_is_rejected() -> None:
    unmatched = convert_runtime_qrels(
        [_qrel()], [_mapping(match_status="runtime_version_mismatch")]
    )
    assert "映射状态不是 matched" in unmatched.report["rejected"][0]["reason"]
    manual = convert_runtime_qrels([_qrel()], [_mapping(manual_review_required=True)])
    assert "manual_review_required 不是 false" in manual.report["rejected"][0]["reason"]


def test_missing_or_duplicate_mapping_is_rejected() -> None:
    missing = convert_runtime_qrels([_qrel()], [_mapping(query_id="other")])
    assert "无唯一对应" in missing.report["rejected"][0]["reason"]
    duplicate = convert_runtime_qrels([_qrel()], [_mapping(), _mapping()])
    assert "无唯一对应（找到 2 条）" in duplicate.report["rejected"][0]["reason"]


def test_existing_ids_must_match_the_mapping() -> None:
    mismatch_chunk = convert_runtime_qrels([_qrel(chunk_id="old-chunk")], [_mapping()])
    assert (
        "原 qrel chunk_id 与新映射不一致"
        in mismatch_chunk.report["rejected"][0]["reason"]
    )
    mismatch_version = convert_runtime_qrels(
        [_qrel(version_id="old-version")], [_mapping(version_id="new-version")]
    )
    assert (
        "原 qrel version_id 与新映射不一致"
        in mismatch_version.report["rejected"][0]["reason"]
    )
    same = convert_runtime_qrels(
        [_qrel(chunk_id="runtime-chunk-1", version_id="runtime-version-1")],
        [_mapping()],
    )
    assert same.report["converted_count"] == 1


def test_mixed_provenance_is_rejected() -> None:
    rows = [
        _mapping(runtime_map_provenance="real_runtime"),
        _mapping(query_id="q2", runtime_map_provenance="synthetic_fixture"),
    ]
    with pytest.raises(RuntimeQrelsError, match="多个 provenance"):
        convert_runtime_qrels([_qrel()], rows)
