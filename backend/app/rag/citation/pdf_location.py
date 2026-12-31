"""Truthful PDF quote-to-page location for citations and search evidence.

The locator only uses exact text after deterministic Unicode/whitespace
normalization. It never guesses a page with fuzzy matching. Ambiguous,
unreadable, text-layer-free or out-of-scope text degrades explicitly to the
known chunk page range with a machine-readable reason.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pypdf import PdfReader
from rapidfuzz import fuzz

PDF_LOCATION_EXACT_PAGE = "exact_page"
PDF_LOCATION_PAGE_RANGE = "page_range"
PDF_LOCATION_AMBIGUOUS = "ambiguous"
PDF_LOCATION_CHUNK_FALLBACK = "chunk_start_fallback"
PDF_LOCATION_SNAPSHOT_ONLY = "snapshot_only"
PDF_LOCATION_UNAVAILABLE = "unavailable"
PDF_LOCATION_NOT_APPLICABLE = "not_applicable"

PDFHighlightKind = Literal["full_quote", "quote_prefix", "none"]

_IGNORED_CHARS = frozenset({"\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff"})
_SENTENCE_RE = re.compile(r"[^\n。！？!?；;]+[。！？!?；;]?")


@dataclass(frozen=True)
class PdfHighlightSegment:
    """Normalized exact text for one page; the UI maps it to PDF.js text items."""

    page_no: int
    text: str


@dataclass(frozen=True)
class PdfLocation:
    page_no: int | None
    page_end: int | None
    precision: str
    reason: str | None = None
    segments: tuple[PdfHighlightSegment, ...] = ()
    highlight_complete: bool = False
    match_kind: PDFHighlightKind = "none"
    match_count: int = 0


def normalize_pdf_text(value: str) -> str:
    """NFKC + remove whitespace/zero-width/soft-hyphen for exact comparison.

    The same rule is mirrored in the frontend before matching PDF.js text
    items. No punctuation/case folding is performed: changed text must fail,
    not be highlighted at a guessed location.
    """
    normalized = unicodedata.normalize("NFKC", value or "")
    return "".join(char for char in normalized if not char.isspace() and char not in _IGNORED_CHARS)


@lru_cache(maxsize=32)
def _extract_pages_cached(path_text: str, mtime_ns: int, size: int) -> tuple[str, ...]:
    del mtime_ns, size  # part of the cache key; file content is immutable in practice
    reader = PdfReader(path_text)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ValueError("pdf_encrypted_or_unreadable") from exc
    return tuple((page.extract_text() or "") for page in reader.pages)


def read_pdf_pages(path: Path) -> tuple[str, ...]:
    stat = path.stat()
    return _extract_pages_cached(str(path.resolve()), stat.st_mtime_ns, stat.st_size)


def _find_all(haystack: str, needle: str) -> list[int]:
    starts: list[int] = []
    cursor = 0
    while True:
        found = haystack.find(needle, cursor)
        if found < 0:
            return starts
        starts.append(found)
        cursor = found + 1


def _prefix_candidates(normalized_quote: str) -> list[str]:
    lengths = [len(normalized_quote)]
    for length in (240, 120, 60):
        if length < len(normalized_quote) and length >= 12:
            lengths.append(length)
    return [normalized_quote[:length] for length in dict.fromkeys(lengths)]


def _fallback(
    *,
    page_start: int | None,
    page_end: int | None,
    reason: str,
    match_count: int = 0,
) -> PdfLocation:
    if page_start is None:
        return PdfLocation(
            page_no=None,
            page_end=None,
            precision=PDF_LOCATION_UNAVAILABLE,
            reason=reason,
            match_count=match_count,
        )
    return PdfLocation(
        page_no=int(page_start),
        page_end=int(page_end or page_start),
        precision=PDF_LOCATION_CHUNK_FALLBACK,
        reason=reason,
        match_count=match_count,
    )


def locate_pdf_quote(
    path: Path,
    quote: str,
    *,
    scope_page_start: int | None = None,
    scope_page_end: int | None = None,
) -> PdfLocation:
    """Locate an exact quote inside the known PDF chunk page scope.

    Multiple identical matches are reported as ambiguous and do not produce
    highlight segments. A single match spanning pages yields one normalized
    segment per page. A prefix shorter than the quote is allowed only for page
    location and is marked not highlight-complete.
    """
    normalized_quote = normalize_pdf_text(quote)
    if not normalized_quote:
        return _fallback(
            page_start=scope_page_start,
            page_end=scope_page_end,
            reason="empty_quote",
        )
    try:
        pages = read_pdf_pages(path)
    except Exception:
        return _fallback(
            page_start=scope_page_start,
            page_end=scope_page_end,
            reason="pdf_source_unreadable",
        )
    if not pages:
        return _fallback(
            page_start=scope_page_start,
            page_end=scope_page_end,
            reason="pdf_has_no_pages",
        )
    start_page = max(1, min(scope_page_start or 1, len(pages)))
    end_page = max(start_page, min(scope_page_end or len(pages), len(pages)))
    normalized_pages = [normalize_pdf_text(text) for text in pages[start_page - 1 : end_page]]
    if not any(normalized_pages):
        return _fallback(
            page_start=scope_page_start or start_page,
            page_end=scope_page_end or end_page,
            reason="pdf_has_no_text_layer",
        )
    joined = "".join(normalized_pages)
    offsets: list[tuple[int, int]] = []
    cursor = 0
    for page_text in normalized_pages:
        offsets.append((cursor, cursor + len(page_text)))
        cursor += len(page_text)

    candidates = _prefix_candidates(normalized_quote)
    matched_candidate: str | None = None
    matches: list[int] = []
    for candidate in candidates:
        found = _find_all(joined, candidate)
        if found:
            matched_candidate = candidate
            matches = found
            break
    if matched_candidate is None:
        return _fallback(
            page_start=scope_page_start or start_page,
            page_end=scope_page_end or end_page,
            reason="quote_not_found_in_pdf_text_layer",
        )
    if len(matches) > 1:
        # We do not guess which repeated occurrence was intended. The UI
        # reports ambiguity and keeps the truthful chunk page scope.
        return PdfLocation(
            page_no=int(scope_page_start or start_page),
            page_end=int(scope_page_end or end_page),
            precision=PDF_LOCATION_AMBIGUOUS,
            reason=f"quote_repeated_in_scope:{len(matches)}",
            segments=(),
            highlight_complete=False,
            match_kind="none",
            match_count=len(matches),
        )

    match_start = matches[0]
    match_end = match_start + len(matched_candidate)
    segments: list[PdfHighlightSegment] = []
    for index, (page_start_offset, page_end_offset) in enumerate(offsets):
        overlap_start = max(match_start, page_start_offset)
        overlap_end = min(match_end, page_end_offset)
        if overlap_end <= overlap_start:
            continue
        segment_text = matched_candidate[overlap_start - match_start : overlap_end - match_start]
        if segment_text:
            segments.append(
                PdfHighlightSegment(
                    page_no=start_page + index,
                    text=segment_text,
                )
            )
    if not segments:
        return _fallback(
            page_start=scope_page_start or start_page,
            page_end=scope_page_end or end_page,
            reason="quote_page_mapping_failed",
            match_count=len(matches),
        )
    full_match = len(matched_candidate) == len(normalized_quote)
    return PdfLocation(
        page_no=segments[0].page_no,
        page_end=segments[-1].page_no,
        precision=(
            PDF_LOCATION_EXACT_PAGE
            if segments[0].page_no == segments[-1].page_no
            else PDF_LOCATION_PAGE_RANGE
        ),
        reason=None if full_match else "quote_prefix_only",
        segments=tuple(segments),
        highlight_complete=full_match,
        match_kind="full_quote" if full_match else "quote_prefix",
        match_count=1,
    )


def select_pdf_quote(
    content: str,
    *,
    query: str | None = None,
    answer: str | None = None,
    max_chars: int = 500,
) -> str:
    """Choose a deterministic query/answer-relevant verbatim sentence.

    This is the design-04 §5 quote rule (most relevant sentence, otherwise the
    chunk prefix). The selected string is always a verbatim substring of the
    child content (possibly truncated only when it exceeds max_chars).
    """
    body = content or ""
    if not body.strip():
        return ""
    probe = " ".join(part.strip() for part in (query, answer) if part and part.strip())
    if not probe:
        return body[:max_chars]
    candidates: list[tuple[float, int, int, str]] = []
    for match in _SENTENCE_RE.finditer(body):
        candidate = match.group(0).strip()
        if not candidate or len(normalize_pdf_text(candidate)) < 4:
            continue
        score = float(fuzz.partial_ratio(candidate, probe)) / 100.0
        candidates.append((score, min(len(candidate), max_chars), -match.start(), candidate))
    if not candidates:
        return body[:max_chars]
    candidates.sort(reverse=True)
    best_score, _length, _negative_start, best = candidates[0]
    if best_score < 0.55:
        return body[:max_chars]
    return best[:max_chars]


def resolve_pdf_path(
    session: Any,
    *,
    user_id: str,
    document_id: str,
    version_id: str,
) -> Path | None:
    """Resolve an owned READY source file through the existing safe service."""
    try:
        from app.services import document_service

        _version, path = document_service.resolve_version_file(
            session,
            user_id=user_id,
            document_id=document_id,
            version_id=version_id,
        )
        return path
    except Exception:
        return None


def snapshot_location(page_no: int | None, *, reason: str = "source_unavailable") -> PdfLocation:
    if page_no is None:
        return PdfLocation(
            page_no=None,
            page_end=None,
            precision=PDF_LOCATION_SNAPSHOT_ONLY,
            reason=reason,
        )
    return PdfLocation(
        page_no=int(page_no),
        page_end=None,
        precision=PDF_LOCATION_SNAPSHOT_ONLY,
        reason=reason,
    )


__all__ = [
    "PDF_LOCATION_AMBIGUOUS",
    "PDF_LOCATION_CHUNK_FALLBACK",
    "PDF_LOCATION_EXACT_PAGE",
    "PDF_LOCATION_NOT_APPLICABLE",
    "PDF_LOCATION_PAGE_RANGE",
    "PDF_LOCATION_SNAPSHOT_ONLY",
    "PDF_LOCATION_UNAVAILABLE",
    "PdfHighlightSegment",
    "PdfLocation",
    "locate_pdf_quote",
    "normalize_pdf_text",
    "read_pdf_pages",
    "resolve_pdf_path",
    "select_pdf_quote",
    "snapshot_location",
]
