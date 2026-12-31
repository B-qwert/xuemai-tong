"""R4 D-03: frozen cross-version current-only rule and fail-safe boundaries."""

from __future__ import annotations

import hashlib

from app.rag.retrieval.dedup import (
    DedupCandidate,
    suppress_near_duplicates,
    suppress_near_duplicates_report,
)
from rapidfuzz import fuzz


def _candidate(
    chunk_id: str,
    content: str,
    *,
    document_id: str = "doc-r4",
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


def test_cross_version_identical_keeps_current_even_when_history_ranks_first() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("v1", "相同内容", version_id="v1"),
            _candidate("v2", "相同内容", version_id="v2"),
        ],
        current_version_ids={"doc-r4": "v2"},
    )
    assert _ids(report.kept) == ["v2"]
    assert len(report.drops) == 1
    drop = report.drops[0]
    assert (drop.dropped_chunk_id, drop.kept_chunk_id) == ("v1", "v2")
    assert drop.reason == "cross_version_same_content"
    assert drop.scope == "cross_version"
    assert drop.kept_version_id == "v2"


def test_cross_version_identical_current_first_drops_later_history() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("v2", "相同内容", version_id="v2"),
            _candidate("v1", "相同内容", version_id="v1"),
        ],
        current_version_ids={"doc-r4": "v2"},
    )
    assert _ids(report.kept) == ["v2"]
    assert report.drops[0].dropped_chunk_id == "v1"
    assert report.degraded == []


def test_current_priority_does_not_reorder_remaining_rrf_results() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("v1", "same", version_id="v1"),
            _candidate("unique-before", "unique alpha", version_id="v1"),
            _candidate("v2", "same", version_id="v2"),
            _candidate("unique-after", "unique omega", version_id="v2"),
        ],
        current_version_ids={"doc-r4": "v2"},
    )
    assert _ids(report.kept) == ["unique-before", "v2", "unique-after"]
    assert report.drops[0].dropped_chunk_id == "v1"


def test_cross_version_identical_with_current_v1_keeps_v1() -> None:
    report = suppress_near_duplicates_report(
        [_candidate("v1", "same", version_id="v1"), _candidate("v2", "same", version_id="v2")],
        current_version_ids={"doc-r4": "v1"},
    )
    assert _ids(report.kept) == ["v1"]
    assert report.drops[0].reason == "cross_version_same_content"


def test_same_version_exact_duplicates_still_keep_higher_rrf() -> None:
    report = suppress_near_duplicates_report(
        [_candidate("a", "same", version_id="v1"), _candidate("b", "same", version_id="v1")],
    )
    assert _ids(report.kept) == ["a"]
    assert report.drops[0].reason == "content_hash"
    assert report.drops[0].scope == "same_version"


def test_same_version_near_duplicates_keep_higher_rrf() -> None:
    first = "a" * 100
    second = "a" * 96 + "b" * 4
    assert fuzz.ratio(first, second) == 96.0
    kept, drops = suppress_near_duplicates(
        [_candidate("high", first, version_id="v1"), _candidate("low", second, version_id="v1")]
    )
    assert _ids(kept) == ["high"]
    assert drops[0].reason == "rapidfuzz_ratio_gt_95"


def test_cross_version_near_duplicate_keeps_higher_rrf_when_history_ranks_first() -> None:
    first = "a" * 100
    second = "a" * 96 + "b" * 4
    assert fuzz.ratio(first, second) == 96.0
    # R7 D-03/B removes R4's unfrozen ">95 current-priority" extension.
    # Outside the explicit multi-version exception, frozen 04 keeps the higher
    # RRF candidate for near text even when the current version ranks lower.
    report = suppress_near_duplicates_report(
        [
            _candidate("history-high", first, version_id="v2"),
            _candidate("current-low", second, version_id="v3"),
        ],
        current_version_ids={"doc-r4": "v3"},
    )
    assert _ids(report.kept) == ["history-high"]
    assert report.drops[0].reason == "rapidfuzz_ratio_gt_95"
    assert report.drops[0].scope == "cross_version"
    assert report.drops[0].dropped_chunk_id == "current-low"
    assert report.drops[0].kept_version_id == "v2"


def test_cross_version_near_duplicate_keeps_higher_rrf_when_current_ranks_first() -> None:
    first = "a" * 100
    second = "a" * 96 + "b" * 4
    report = suppress_near_duplicates_report(
        [
            _candidate("current-high", first, version_id="v3"),
            _candidate("history-low", second, version_id="v2"),
        ],
        current_version_ids={"doc-r4": "v3"},
    )
    assert _ids(report.kept) == ["current-high"]
    assert report.drops[0].scope == "cross_version"


def test_cross_version_ratio_exactly_95_is_not_suppressed() -> None:
    first = "A" * 20
    second = "A" * 19 + "B"
    assert fuzz.ratio(first, second) == 95.0
    report = suppress_near_duplicates_report(
        [
            _candidate("history", first, version_id="v1"),
            _candidate("current", second, version_id="v2"),
        ],
        current_version_ids={"doc-r4": "v2"},
    )
    assert _ids(report.kept) == ["history", "current"]
    assert report.drops == []


def test_different_documents_with_identical_or_near_text_are_kept() -> None:
    text = "same text in two different documents"
    report = suppress_near_duplicates_report(
        [
            _candidate("doc-a", text, document_id="doc-a", version_id="v1"),
            _candidate("doc-b", text, document_id="doc-b", version_id="v1"),
            _candidate("doc-c", text[:-1] + "!", document_id="doc-c", version_id="v1"),
        ],
        current_version_ids={"doc-a": "v1", "doc-b": "v1", "doc-c": "v1"},
    )
    assert _ids(report.kept) == ["doc-a", "doc-b", "doc-c"]
    assert report.drops == []


def test_historical_unique_content_is_preserved_with_current_present() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("history-unique", "v1 独有内容：旧版实验步骤", version_id="v1"),
            _candidate("current-unique", "v2 当前内容：新版实验步骤", version_id="v2"),
        ],
        current_version_ids={"doc-r4": "v2"},
    )
    assert _ids(report.kept) == ["history-unique", "current-unique"]


def test_multiple_historical_versions_collapse_only_after_current_is_present() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("v1", "same", version_id="v1"),
            _candidate("v2", "same", version_id="v2"),
            _candidate("v3", "current different", version_id="v3"),
        ],
        current_version_ids={"doc-r4": "v3"},
    )
    # Among historical versions, the higher RRF candidate is kept by the
    # same-document >95 rule; current unique content remains.
    assert _ids(report.kept) == ["v1", "v3"]
    assert report.drops[0].dropped_chunk_id == "v2"
    assert report.drops[0].scope == "cross_version"


def test_missing_current_authority_degrades_to_per_version_results() -> None:
    report = suppress_near_duplicates_report(
        [_candidate("v1", "same", version_id="v1"), _candidate("v2", "same", version_id="v2")],
        current_version_ids={"doc-r4": None},
    )
    assert _ids(report.kept) == ["v1", "v2"]
    assert report.drops == []
    assert report.degraded == [
        {
            "document_id": "doc-r4",
            "reason": "current_version_missing",
            "current_version_id": None,
            "candidate_versions": ["v1", "v2"],
        }
    ]


def test_current_not_in_candidates_degrades_and_preserves_explicit_history() -> None:
    report = suppress_near_duplicates_report(
        [_candidate("v1", "same", version_id="v1"), _candidate("v2", "same", version_id="v2")],
        current_version_ids={"doc-r4": "v3"},
    )
    assert _ids(report.kept) == ["v1", "v2"]
    assert report.drops == []
    assert report.degraded[0]["reason"] == "current_version_not_in_candidates"
    assert report.degraded[0]["current_version_id"] == "v3"


def test_multiple_current_versions_are_rejected_as_ambiguous_authority() -> None:
    report = suppress_near_duplicates_report(
        [_candidate("v1", "same", version_id="v1"), _candidate("v2", "same", version_id="v2")],
        current_version_ids={"doc-r4": ("v1", "v2")},
    )
    assert _ids(report.kept) == ["v1", "v2"]
    assert report.drops == []
    assert report.degraded[0]["reason"] == "multiple_current_versions"
    assert report.policy["active_cross_version_documents"] == 0


def test_without_current_authority_cross_version_comparison_stays_disabled() -> None:
    report = suppress_near_duplicates_report(
        [_candidate("v1", "same", version_id="v1"), _candidate("v2", "same", version_id="v2")]
    )
    assert _ids(report.kept) == ["v1", "v2"]
    assert report.drops == []
    assert report.degraded[0]["reason"] == "current_authority_not_available"


def test_degraded_document_still_applies_same_version_dedup() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("v1-a", "same", version_id="v1"),
            _candidate("v1-b", "same", version_id="v1"),
            _candidate("v2-a", "same", version_id="v2"),
        ],
        current_version_ids={"doc-r4": ("v1", "v2")},
    )
    assert _ids(report.kept) == ["v1-a", "v2-a"]
    assert report.drops[0].dropped_chunk_id == "v1-b"
    assert report.drops[0].reason == "content_hash"


def test_mixed_documents_apply_policy_independently() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("a-v1", "same", document_id="doc-a", version_id="v1"),
            _candidate("a-v2", "same", document_id="doc-a", version_id="v2"),
            _candidate("b-v1", "same", document_id="doc-b", version_id="v1"),
            _candidate("b-v2", "same", document_id="doc-b", version_id="v2"),
        ],
        current_version_ids={"doc-a": "v2", "doc-b": None},
    )
    assert _ids(report.kept) == ["a-v2", "b-v1", "b-v2"]
    assert [drop.dropped_chunk_id for drop in report.drops] == ["a-v1"]
    assert [item["document_id"] for item in report.degraded] == ["doc-b"]


def test_content_hash_is_used_for_exact_cross_version_even_for_empty_text() -> None:
    report = suppress_near_duplicates_report(
        [
            _candidate("v1-empty", "", version_id="v1"),
            _candidate("v2-empty", "", version_id="v2"),
        ],
        current_version_ids={"doc-r4": "v2"},
    )
    assert _ids(report.kept) == ["v2-empty"]
    assert report.drops[0].reason == "cross_version_same_content"


def test_repeated_calls_are_deterministic() -> None:
    items = [
        _candidate("a", "same", version_id="v1"),
        _candidate("b", "same", version_id="v2"),
        _candidate("c", "unique", version_id="v2"),
    ]
    first = suppress_near_duplicates_report(items, current_version_ids={"doc-r4": "v2"})
    second = suppress_near_duplicates_report(items, current_version_ids={"doc-r4": "v2"})
    assert first == second
