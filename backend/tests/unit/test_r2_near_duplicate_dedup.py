"""R2 D-03: FR-RAG-05 post-fusion dedup rules and provenance boundaries."""

from __future__ import annotations

import hashlib
import time

import pytest
from app.rag.retrieval.dedup import (
    DedupCandidate,
    suppress_near_duplicates,
)
from rapidfuzz import fuzz


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _candidate(
    chunk_id: str,
    content: str,
    *,
    document_id: str = "doc-a",
    version_id: str = "ver-a",
    content_hash: str | None = None,
) -> DedupCandidate:
    return DedupCandidate(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id=version_id,
        content=content,
        content_hash=content_hash or _hash(content),
    )


def test_same_chunk_id_in_ordered_list_counts_once() -> None:
    first = _candidate("c1", "same text")
    kept, drops = suppress_near_duplicates([first, first])
    assert [item.chunk_id for item in kept] == ["c1"]
    assert len(drops) == 1
    assert drops[0].reason == "content_hash"


def test_different_chunk_ids_same_content_hash_are_deduped() -> None:
    kept, drops = suppress_near_duplicates(
        [_candidate("c1", "完全重复文本"), _candidate("c2", "完全重复文本")]
    )
    assert [item.chunk_id for item in kept] == ["c1"]
    assert drops[0].dropped_chunk_id == "c2"
    assert drops[0].kept_chunk_id == "c1"
    assert drops[0].reason == "content_hash"


def test_high_similarity_greater_than_95_drops_later_candidate() -> None:
    text_100 = "a" * 100
    text_96 = "a" * 96 + "b" * 4
    assert fuzz.ratio(text_100, text_96) == 96.0
    kept, drops = suppress_near_duplicates(
        [_candidate("keep", text_100), _candidate("drop", text_96)]
    )
    assert [item.chunk_id for item in kept] == ["keep"]
    assert drops[0].reason == "rapidfuzz_ratio_gt_95"
    assert drops[0].similarity == 0.96


def test_similarity_exactly_95_is_not_suppressed() -> None:
    text_100 = "a" * 100
    text_95 = "a" * 95 + "b" * 5
    assert fuzz.ratio(text_100, text_95) == 95.0
    kept, drops = suppress_near_duplicates(
        [_candidate("keep", text_100), _candidate("boundary", text_95)]
    )
    assert [item.chunk_id for item in kept] == ["keep", "boundary"]
    assert drops == []


def test_similarity_below_95_is_not_suppressed() -> None:
    kept, drops = suppress_near_duplicates(
        [_candidate("keep", "a" * 90 + "b" * 10), _candidate("keep2", "a" * 100)]
    )
    assert len(kept) == 2
    assert drops == []


def test_non_duplicate_is_not_suppressed() -> None:
    kept, drops = suppress_near_duplicates(
        [_candidate("a", "梯度下降"), _candidate("b", "数据库事务 ACID")]
    )
    assert len(kept) == 2
    assert drops == []


def test_chinese_high_similarity_is_suppressed() -> None:
    base = "机器学习梯度下降算法用于优化模型参数" * 3
    variant = base[:-1] + "据"
    assert fuzz.ratio(base, variant) > 95
    kept, drops = suppress_near_duplicates([_candidate("cn1", base), _candidate("cn2", variant)])
    assert [item.chunk_id for item in kept] == ["cn1"]
    assert drops[0].reason == "rapidfuzz_ratio_gt_95"


def test_empty_and_very_short_text_boundaries() -> None:
    kept, drops = suppress_near_duplicates(
        [
            _candidate("empty1", ""),
            _candidate("empty2", ""),
            _candidate("one", "a"),
            _candidate("two", "b"),
            _candidate("one-space", "a "),
        ]
    )
    assert [item.chunk_id for item in kept] == ["empty1", "one", "two", "one-space"]
    assert [drop.dropped_chunk_id for drop in drops] == ["empty2"]


def test_cross_course_same_content_is_never_dropped() -> None:
    text = "same text in two courses"
    kept, drops = suppress_near_duplicates(
        [
            _candidate("c1", text, document_id="doc-course-a"),
            _candidate("c2", text, document_id="doc-course-b"),
        ]
    )
    assert len(kept) == 2
    assert drops == []


def test_cross_semester_same_content_is_never_dropped() -> None:
    text = "same text in two semesters"
    kept, drops = suppress_near_duplicates(
        [
            _candidate("s1", text, document_id="doc-sem1"),
            _candidate("s2", text, document_id="doc-sem2"),
        ]
    )
    assert len(kept) == 2
    assert drops == []


def test_different_versions_same_document_same_content_are_never_dropped() -> None:
    text = "same text across versions"
    kept, drops = suppress_near_duplicates(
        [
            _candidate("v1", text, version_id="version-1"),
            _candidate("v2", text, version_id="version-2"),
        ]
    )
    assert len(kept) == 2
    assert drops == []


def test_key_difference_between_versions_or_chunks_is_preserved() -> None:
    base = "机器学习梯度下降" * 10
    changed = base[:-4] + "数据库事务"
    assert fuzz.ratio(base, changed) <= 95
    kept, drops = suppress_near_duplicates(
        [_candidate("base", base), _candidate("different", changed)]
    )
    assert len(kept) == 2
    assert drops == []


def test_order_is_deterministic_and_keeps_highest_ranked() -> None:
    candidates = [
        _candidate("high", "a" * 100),
        _candidate("near", "a" * 96 + "b" * 4),
        _candidate("other", "unique evidence"),
    ]
    first = suppress_near_duplicates(candidates)
    second = suppress_near_duplicates(candidates)
    assert [item.chunk_id for item in first[0]] == [item.chunk_id for item in second[0]]
    assert [item.chunk_id for item in first[0]] == ["high", "other"]
    assert first[1] == second[1]


def test_retained_candidate_preserves_source_identity_fields() -> None:
    kept, _drops = suppress_near_duplicates(
        [
            _candidate("keep", "证据", document_id="doc-keep", version_id="ver-keep"),
            _candidate("drop", "证据", document_id="doc-keep", version_id="ver-keep"),
        ]
    )
    assert kept[0].chunk_id == "keep"
    assert kept[0].document_id == "doc-keep"
    assert kept[0].version_id == "ver-keep"
    assert kept[0].content == "证据"
    assert kept[0].content_hash == _hash("证据")


def test_large_authorized_candidate_set_performance_is_bounded() -> None:
    candidates = [
        _candidate(
            f"c{index}",
            hashlib.sha256(f"unique-authorized-evidence-{index}".encode()).hexdigest() * 2,
        )
        for index in range(60)
    ]
    started = time.perf_counter()
    kept, drops = suppress_near_duplicates(candidates)
    elapsed = time.perf_counter() - started
    assert len(kept) == 60
    assert drops == []
    assert elapsed < 2.0, f"dedup too slow for bounded retrieval candidates: {elapsed:.3f}s"


@pytest.mark.parametrize("threshold", [-0.01, 1.01])
def test_invalid_threshold_is_rejected(threshold: float) -> None:
    with pytest.raises(ValueError):
        suppress_near_duplicates([], threshold=threshold)
