"""FR-RAG-05 post-fusion duplicate suppression (R7 D-03 option B).

Approved rule (R7 decision D2 / R6 R7-03B):

* Ordinary queries (``include_history=false``) only retrieve current READY
  versions; within-version ID/hash/>95 dedup keeps the higher RRF candidate.
* When the caller explicitly requests history with multiple ``version_ids``
  (``include_history=true``), the retrieval pipeline sets
  ``preserve_explicit_history_versions=True``. For a document with candidates
  from at least two versions, **no cross-version** exact/near comparison is
  applied: requested historical evidence is retained. Within each version the
  normal ID/hash/>95 rules still apply (higher RRF kept).
* Single explicit historical version, missing/ambiguous/non-current authority
  and other non-explicit cases never expand the scope: only same-version dedup
  runs and a degradation diagnostic is recorded when cross-version comparison
  would otherwise have been required.
* Outside the explicit multi-version exception, cross-version *identical* text
  keeps current when a valid current candidate is present; cross-version
  *near* (>95 but not identical) text is not current-prioritised and keeps the
  higher RRF candidate (frozen 04 "同文档保留高分者"). The R4 unfrozen
  extension ">95 also current-priority" is removed.
* Different documents are never compared. RRF order/scores are unchanged;
  filtering happens after fusion and before Top-K, so the caller still refills
  from later RRF candidates.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from rapidfuzz import fuzz

DEFAULT_NEAR_DUPLICATE_THRESHOLD = 0.95
type CurrentVersionAuthorities = Mapping[str, str | Sequence[str] | None]

DropReason = Literal[
    "content_hash",
    "rapidfuzz_ratio_gt_95",
    "cross_version_same_content",
]
DropScope = Literal["same_version", "cross_version"]


@dataclass(frozen=True)
class DedupCandidate:
    chunk_id: str
    document_id: str
    version_id: str
    content: str
    content_hash: str


@dataclass(frozen=True)
class DedupDrop:
    dropped_chunk_id: str
    kept_chunk_id: str
    document_id: str
    version_id: str
    reason: DropReason
    similarity: float | None = None
    kept_version_id: str | None = None
    scope: DropScope = "same_version"


@dataclass(frozen=True)
class DedupReport:
    """Detailed deterministic outcome; existing callers may keep using the tuple API."""

    kept: list[DedupCandidate]
    drops: list[DedupDrop]
    policy: dict[str, Any] = field(default_factory=dict)
    degraded: list[dict[str, Any]] = field(default_factory=list)


def _normalize_current_authorities(
    current_version_ids: CurrentVersionAuthorities | None,
) -> tuple[dict[str, frozenset[str]], dict[str, str]]:
    """Return valid single current IDs plus reasons for unusable authorities."""
    valid: dict[str, frozenset[str]] = {}
    invalid: dict[str, str] = {}
    if current_version_ids is None:
        return valid, invalid
    for document_id, raw in current_version_ids.items():
        if raw is None:
            invalid[document_id] = "current_version_missing"
            continue
        values = {raw} if isinstance(raw, str) else {item for item in raw if item}
        if not values:
            invalid[document_id] = "current_version_missing"
        elif len(values) > 1:
            invalid[document_id] = "multiple_current_versions"
        else:
            valid[document_id] = frozenset(values)
    return valid, invalid


def _duplicate_against(
    candidate: DedupCandidate,
    prior: Sequence[DedupCandidate],
    *,
    threshold: float,
    allow_cross_version: bool,
    cross_version_exact_reason: Literal["content_hash", "cross_version_same_content"],
) -> tuple[DedupCandidate, DropReason, float, DropScope] | None:
    for previous in prior:
        same_version = previous.version_id == candidate.version_id
        if not same_version and not allow_cross_version:
            continue
        exact = (
            bool(candidate.content_hash) and previous.content_hash == candidate.content_hash
        ) or candidate.content == previous.content
        if exact:
            if same_version:
                return previous, "content_hash", 1.0, "same_version"
            return previous, cross_version_exact_reason, 1.0, "cross_version"
        score = float(fuzz.ratio(candidate.content, previous.content))
        if score > threshold * 100.0:
            return (
                previous,
                "rapidfuzz_ratio_gt_95",
                round(score / 100.0, 6),
                "same_version" if same_version else "cross_version",
            )
    return None


def _same_version_dedup(
    items: list[tuple[int, DedupCandidate]],
    *,
    threshold: float,
    drops_by_index: dict[int, DedupDrop],
) -> list[tuple[int, DedupCandidate]]:
    """Keep the higher-RRF representative inside each version only."""
    kept: list[tuple[int, DedupCandidate]] = []
    for index, candidate in items:
        match = _duplicate_against(
            candidate,
            [item for _idx, item in kept],
            threshold=threshold,
            allow_cross_version=False,
            cross_version_exact_reason="content_hash",
        )
        if match is None:
            kept.append((index, candidate))
            continue
        previous, reason, similarity, scope = match
        drops_by_index[index] = DedupDrop(
            dropped_chunk_id=candidate.chunk_id,
            kept_chunk_id=previous.chunk_id,
            document_id=candidate.document_id,
            version_id=candidate.version_id,
            reason=reason,
            similarity=similarity,
            kept_version_id=previous.version_id,
            scope=scope,
        )
    return kept


def suppress_near_duplicates_report(
    ordered_candidates: Sequence[DedupCandidate],
    *,
    threshold: float = DEFAULT_NEAR_DUPLICATE_THRESHOLD,
    current_version_ids: CurrentVersionAuthorities | None = None,
    preserve_explicit_history_versions: bool = False,
) -> DedupReport:
    """Apply R7 D-03/B rules without changing RRF order or scores.

    ``preserve_explicit_history_versions`` must only be set by the retrieval
    caller after verifying ``include_history=true`` **and** multiple requested
    ``version_ids``. It disables cross-version comparison per document with
    ≥2 candidate versions; requested history is never suppressed by a current
    duplicate. Same-version suppression, Top-K order and audit remain.
    """
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold 必须在 [0, 1]")

    valid_current, invalid_current = _normalize_current_authorities(current_version_ids)
    versions_by_doc: dict[str, set[str]] = {}
    for candidate in ordered_candidates:
        versions_by_doc.setdefault(candidate.document_id, set()).add(candidate.version_id)

    active_docs: set[str] = set()
    preserved_docs: set[str] = set()
    degraded: list[dict[str, Any]] = []
    for document_id, versions in sorted(versions_by_doc.items()):
        if len(versions) < 2:
            continue
        if preserve_explicit_history_versions:
            preserved_docs.add(document_id)
            continue
        if document_id in valid_current:
            current_id = next(iter(valid_current[document_id]))
            if current_id in versions:
                active_docs.add(document_id)
            else:
                degraded.append(
                    {
                        "document_id": document_id,
                        "reason": "current_version_not_in_candidates",
                        "current_version_id": current_id,
                        "candidate_versions": sorted(versions),
                    }
                )
        elif document_id in invalid_current:
            degraded.append(
                {
                    "document_id": document_id,
                    "reason": invalid_current[document_id],
                    "current_version_id": None,
                    "candidate_versions": sorted(versions),
                }
            )
        else:
            degraded.append(
                {
                    "document_id": document_id,
                    "reason": "current_authority_not_available",
                    "current_version_id": None,
                    "candidate_versions": sorted(versions),
                }
            )

    drops_by_index: dict[int, DedupDrop] = {}
    indexed_by_doc: dict[str, list[tuple[int, DedupCandidate]]] = {}
    for index, candidate in enumerate(ordered_candidates):
        indexed_by_doc.setdefault(candidate.document_id, []).append((index, candidate))

    for document_id in sorted(indexed_by_doc):
        items = indexed_by_doc[document_id]
        versions = versions_by_doc[document_id]
        if len(versions) < 2 or document_id in preserved_docs or document_id not in active_docs:
            # Same-version only: ordinary single-version queries, explicit
            # multi-version history preservation, or fail-safe degradation.
            _same_version_dedup(items, threshold=threshold, drops_by_index=drops_by_index)
            continue

        current_id = next(iter(valid_current[document_id]))
        by_version: dict[str, list[tuple[int, DedupCandidate]]] = {}
        for index, candidate in items:
            by_version.setdefault(candidate.version_id, []).append((index, candidate))

        kept_current = _same_version_dedup(
            by_version[current_id],
            threshold=threshold,
            drops_by_index=drops_by_index,
        )
        kept_other: list[tuple[int, DedupCandidate]] = []
        for version_id in sorted(by_version):
            if version_id == current_id:
                continue
            kept_other.extend(
                _same_version_dedup(
                    by_version[version_id],
                    threshold=threshold,
                    drops_by_index=drops_by_index,
                )
            )
        kept_other.sort(key=lambda item: item[0])

        # Frozen 04 exact rule: keep current for identical text on the same
        # document, even if a historical chunk ranked earlier in RRF.
        current_candidates = [candidate for _index, candidate in kept_current]
        surviving_other: list[tuple[int, DedupCandidate]] = []
        for index, candidate in kept_other:
            exact_current = next(
                (
                    current
                    for current in current_candidates
                    if (
                        bool(candidate.content_hash)
                        and current.content_hash == candidate.content_hash
                    )
                    or current.content == candidate.content
                ),
                None,
            )
            if exact_current is not None:
                drops_by_index[index] = DedupDrop(
                    dropped_chunk_id=candidate.chunk_id,
                    kept_chunk_id=exact_current.chunk_id,
                    document_id=document_id,
                    version_id=candidate.version_id,
                    reason="cross_version_same_content",
                    similarity=1.0,
                    kept_version_id=exact_current.version_id,
                    scope="cross_version",
                )
            else:
                surviving_other.append((index, candidate))

        # Outside the explicit multi-version exception, >95 near text follows
        # frozen 04's higher-score rule (not current-priority). Preserve the
        # original RRF order among the surviving representatives.
        pool = sorted(kept_current + surviving_other, key=lambda item: item[0])
        kept_pool: list[tuple[int, DedupCandidate]] = []
        for index, candidate in pool:
            match = _duplicate_against(
                candidate,
                [item for _idx, item in kept_pool],
                threshold=threshold,
                allow_cross_version=True,
                cross_version_exact_reason="cross_version_same_content",
            )
            if match is None:
                kept_pool.append((index, candidate))
                continue
            previous, reason, similarity, scope = match
            drops_by_index[index] = DedupDrop(
                dropped_chunk_id=candidate.chunk_id,
                kept_chunk_id=previous.chunk_id,
                document_id=candidate.document_id,
                version_id=candidate.version_id,
                reason=reason,
                similarity=similarity,
                kept_version_id=previous.version_id,
                scope=scope,
            )

    kept = [
        candidate
        for index, candidate in enumerate(ordered_candidates)
        if index not in drops_by_index
    ]
    drops = [drops_by_index[index] for index in sorted(drops_by_index)]
    policy: dict[str, Any] = {
        "stage": "post_rrf_before_top_n",
        "scope": "same_document_with_current_authority",
        "threshold": 0.95,
        "comparison": "strictly_greater_than",
        "algorithm": "content_hash_or_rapidfuzz_fuzz_ratio",
        "current_authority": "documents.current_version_id",
        "within_version_representative": "higher_rrf_order",
        "cross_version_exact": (
            "preserved_in_explicit_history_multi_version"
            if preserve_explicit_history_versions
            else "current_version_when_present"
        ),
        "cross_version_near": (
            "preserved_in_explicit_history_multi_version"
            if preserve_explicit_history_versions
            else "higher_rrf_order_when_present"
        ),
        "explicit_history_multi_version": (
            "preserve_all_requested_versions_same_version_dedup_only"
            if preserve_explicit_history_versions
            else "not_requested"
        ),
        "preserved_explicit_history_documents": sorted(preserved_docs),
        "degraded_fallback": "per_version_only",
        "active_cross_version_documents": len(active_docs),
    }
    return DedupReport(kept=kept, drops=drops, policy=policy, degraded=degraded)


def suppress_near_duplicates(
    ordered_candidates: Sequence[DedupCandidate],
    *,
    threshold: float = DEFAULT_NEAR_DUPLICATE_THRESHOLD,
    current_version_ids: CurrentVersionAuthorities | None = None,
    preserve_explicit_history_versions: bool = False,
) -> tuple[list[DedupCandidate], list[DedupDrop]]:
    """Backward-compatible tuple API over :func:`suppress_near_duplicates_report`."""
    report = suppress_near_duplicates_report(
        ordered_candidates,
        threshold=threshold,
        current_version_ids=current_version_ids,
        preserve_explicit_history_versions=preserve_explicit_history_versions,
    )
    return report.kept, report.drops


__all__ = [
    "DEFAULT_NEAR_DUPLICATE_THRESHOLD",
    "CurrentVersionAuthorities",
    "DedupCandidate",
    "DedupDrop",
    "DedupReport",
    "suppress_near_duplicates",
    "suppress_near_duplicates_report",
]
