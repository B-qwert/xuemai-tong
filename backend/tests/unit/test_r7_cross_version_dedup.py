"""R7 D-03/B: explicit historical multi-version evidence preservation."""

from __future__ import annotations

import hashlib

from app.rag.retrieval.dedup import (
    DedupCandidate,
    suppress_near_duplicates,
    suppress_near_duplicates_report,
)


def _candidate(
    chunk_id: str,
    content: str,
    *,
    document_id: str = "doc-r7",
    version_id: str = "v1",
) -> DedupCandidate:
    return DedupCandidate(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id=version_id,
        content=content,
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )


def _ids(items: list[DedupCandidate]) -> list[str]:
    return [item.chunk_id for item in items]


def test_explicit_history_multi_version_preserves_exact_near_and_unique_evidence() -> None:
    near_one = "a" * 100
    near_two = "a" * 96 + "b" * 4
    items = [
        _candidate("v1-exact", "跨版本相同的原文。", version_id="v1"),
        _candidate("v2-exact", "跨版本相同的原文。", version_id="v2"),
        _candidate("v1-near", near_one, version_id="v1"),
        _candidate("v2-near", near_two, version_id="v2"),
        _candidate("v1-unique", "历史版本独有内容。", version_id="v1"),
        _candidate("v2-unique", "当前版本独有内容。", version_id="v2"),
    ]
    report = suppress_near_duplicates_report(
        items,
        current_version_ids={"doc-r7": "v2"},
        preserve_explicit_history_versions=True,
    )
    assert _ids(report.kept) == [item.chunk_id for item in items]
    assert report.drops == []
    assert report.policy["explicit_history_multi_version"] == (
        "preserve_all_requested_versions_same_version_dedup_only"
    )
    assert report.policy["preserved_explicit_history_documents"] == ["doc-r7"]
    assert report.policy["cross_version_exact"] == "preserved_in_explicit_history_multi_version"
    assert report.policy["cross_version_near"] == "preserved_in_explicit_history_multi_version"
    assert report.policy["active_cross_version_documents"] == 0


def test_explicit_multi_version_still_deduplicates_within_each_version() -> None:
    items = [
        _candidate("v1-a", "同一版本重复内容。", version_id="v1"),
        _candidate("v1-b", "同一版本重复内容。", version_id="v1"),
        _candidate("v2-a", "同一版本重复内容。", version_id="v2"),
        _candidate("v2-b", "同一版本重复内容。", version_id="v2"),
    ]
    report = suppress_near_duplicates_report(
        items,
        current_version_ids={"doc-r7": "v2"},
        preserve_explicit_history_versions=True,
    )
    assert _ids(report.kept) == ["v1-a", "v2-a"]
    assert [(d.dropped_chunk_id, d.scope, d.reason) for d in report.drops] == [
        ("v1-b", "same_version", "content_hash"),
        ("v2-b", "same_version", "content_hash"),
    ]


def test_single_explicit_history_version_uses_same_version_rules_only() -> None:
    items = [
        _candidate("v1-a", "历史版本内相同内容。", version_id="v1"),
        _candidate("v1-b", "历史版本内相同内容。", version_id="v1"),
        _candidate("v1-unique", "历史版本独有内容。", version_id="v1"),
    ]
    report = suppress_near_duplicates_report(
        items,
        current_version_ids={"doc-r7": "v2"},
        preserve_explicit_history_versions=False,
    )
    assert _ids(report.kept) == ["v1-a", "v1-unique"]
    assert report.drops[0].scope == "same_version"
    assert report.policy["explicit_history_multi_version"] == "not_requested"


def test_explicit_history_preservation_survives_missing_current_authority() -> None:
    items = [
        _candidate("v1", "相同内容", version_id="v1"),
        _candidate("v2", "相同内容", version_id="v2"),
        _candidate("v3", "相同内容", version_id="v3"),
    ]
    report = suppress_near_duplicates_report(
        items,
        current_version_ids={"doc-r7": None},
        preserve_explicit_history_versions=True,
    )
    assert _ids(report.kept) == ["v1", "v2", "v3"]
    assert report.drops == []
    assert report.degraded == []


def test_preserve_documents_are_independent_from_other_documents(tmp_path) -> None:
    items = [
        _candidate("a-v1", "同文", document_id="doc-a", version_id="v1"),
        _candidate("a-v2", "同文", document_id="doc-a", version_id="v2"),
        _candidate("b-v1", "同文", document_id="doc-b", version_id="v1"),
        _candidate("b-v2", "同文", document_id="doc-b", version_id="v2"),
    ]
    report = suppress_near_duplicates_report(
        items,
        current_version_ids={"doc-a": "v2", "doc-b": "v2"},
        preserve_explicit_history_versions=True,
    )
    assert _ids(report.kept) == ["a-v1", "a-v2", "b-v1", "b-v2"]
    assert report.policy["preserved_explicit_history_documents"] == ["doc-a", "doc-b"]


def test_tuple_api_accepts_preserve_flag() -> None:
    items = [
        _candidate("v1", "相同内容", version_id="v1"),
        _candidate("v2", "相同内容", version_id="v2"),
    ]
    kept, drops = suppress_near_duplicates(
        items,
        current_version_ids={"doc-r7": "v2"},
        preserve_explicit_history_versions=True,
    )
    assert _ids(kept) == ["v1", "v2"]
    assert drops == []
