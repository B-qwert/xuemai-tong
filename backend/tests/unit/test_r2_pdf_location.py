"""R2 D-01: truthful exact PDF quote-to-page location and explicit degradation."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.rag.citation.pdf_location import (
    PDF_LOCATION_AMBIGUOUS,
    PDF_LOCATION_CHUNK_FALLBACK,
    PDF_LOCATION_EXACT_PAGE,
    PDF_LOCATION_PAGE_RANGE,
    locate_pdf_quote,
    normalize_pdf_text,
    read_pdf_pages,
)


def _make_pdf(path: Path, pages: list[list[str]]) -> None:
    objects: list[bytes] = []
    page_ids: list[int] = []
    next_id = 3
    for _page in pages:
        page_ids.append(next_id)
        next_id += 2
    font_id = next_id
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{item} 0 R" for item in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode())
    for page_id, lines in zip(page_ids, pages, strict=True):
        content_id = page_id + 1
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode()
        )
        stream_lines = ["BT", "/F1 14 Tf"]
        y = 720
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_lines.append(f"1 0 0 1 72 {y} Tm ({escaped}) Tj")
            y -= 24
        stream_lines.append("ET")
        content = ("\n".join(stream_lines) + "\n").encode("ascii")
        objects.append(
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{obj_id} 0 obj\n".encode())
        data.extend(body)
        data.extend(b"\nendobj\n")
    xref_pos = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    data.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
        ).encode()
    )
    path.write_bytes(data)


@pytest.fixture()
def two_page_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "two.pdf"
    _make_pdf(
        path,
        [
            ["PAGE ONE ONLY", "SHARED PREFIX"],
            ["PAGE TWO TARGET", "SECOND PAGE TAIL", "SHARED PREFIX"],
        ],
    )
    return path


def test_read_pdf_pages_preserves_page_order(two_page_pdf: Path) -> None:
    pages = read_pdf_pages(two_page_pdf)
    assert len(pages) == 2
    assert "PAGE ONE ONLY" in pages[0]
    assert "PAGE TWO TARGET" in pages[1]


def test_normalize_pdf_text_removes_whitespace_zero_width_and_nfkc() -> None:
    assert normalize_pdf_text(" 梯度\u00a0下降\n法\u200b ") == "梯度下降法"
    assert normalize_pdf_text("ＡＢＣ") == "ABC"
    assert normalize_pdf_text("   ") == ""


def test_single_page_target_page1(two_page_pdf: Path) -> None:
    result = locate_pdf_quote(two_page_pdf, "PAGE ONE ONLY", scope_page_start=1, scope_page_end=2)
    assert result.precision == PDF_LOCATION_EXACT_PAGE
    assert (result.page_no, result.page_end) == (1, 1)
    assert result.highlight_complete is True
    assert [segment.page_no for segment in result.segments] == [1]


def test_cross_page_chunk_later_page_target_is_page2(two_page_pdf: Path) -> None:
    result = locate_pdf_quote(two_page_pdf, "PAGE TWO TARGET", scope_page_start=1, scope_page_end=2)
    assert result.precision == PDF_LOCATION_EXACT_PAGE
    assert (result.page_no, result.page_end) == (2, 2)
    assert result.segments[0].page_no == 2


def test_cross_page_chunk_start_page_target_is_page1(two_page_pdf: Path) -> None:
    result = locate_pdf_quote(two_page_pdf, "PAGE ONE ONLY", scope_page_start=1, scope_page_end=2)
    assert result.page_no == 1


def test_quote_spanning_pages_has_segments_on_both_pages(tmp_path: Path) -> None:
    path = tmp_path / "span.pdf"
    _make_pdf(path, [["ALPHA END"], ["BETA START"]])
    result = locate_pdf_quote(path, "ALPHA END BETA START", scope_page_start=1, scope_page_end=2)
    assert result.precision == PDF_LOCATION_PAGE_RANGE
    assert (result.page_no, result.page_end) == (1, 2)
    assert [segment.page_no for segment in result.segments] == [1, 2]
    assert result.highlight_complete is True


def test_repeated_quote_is_ambiguous_not_guessed(two_page_pdf: Path) -> None:
    result = locate_pdf_quote(two_page_pdf, "SHARED PREFIX", scope_page_start=1, scope_page_end=2)
    assert result.precision == PDF_LOCATION_AMBIGUOUS
    assert result.match_count == 2
    assert result.segments == ()
    assert result.highlight_complete is False
    assert result.reason == "quote_repeated_in_scope:2"


def test_quote_not_found_degrades_to_chunk_scope(two_page_pdf: Path) -> None:
    result = locate_pdf_quote(two_page_pdf, "NOT PRESENT", scope_page_start=1, scope_page_end=2)
    assert result.precision == PDF_LOCATION_CHUNK_FALLBACK
    assert (result.page_no, result.page_end) == (1, 2)
    assert "quote_not_found" in (result.reason or "")
    assert result.segments == ()


def test_out_of_scope_repeat_does_not_create_ambiguity(two_page_pdf: Path) -> None:
    result = locate_pdf_quote(two_page_pdf, "SHARED PREFIX", scope_page_start=2, scope_page_end=2)
    assert (result.page_no, result.page_end) == (2, 2)
    assert result.precision == PDF_LOCATION_EXACT_PAGE


def test_no_text_layer_degrades(tmp_path: Path) -> None:
    path = tmp_path / "blank.pdf"
    _make_pdf(path, [[]])
    result = locate_pdf_quote(path, "ANY", scope_page_start=1, scope_page_end=1)
    assert result.precision == PDF_LOCATION_CHUNK_FALLBACK
    assert result.reason == "pdf_has_no_text_layer"


def test_unreadable_pdf_degrades(tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"not a pdf")
    result = locate_pdf_quote(path, "ANY", scope_page_start=2, scope_page_end=3)
    assert result.precision == PDF_LOCATION_CHUNK_FALLBACK
    assert (result.page_no, result.page_end) == (2, 3)
    assert result.reason == "pdf_source_unreadable"


def test_long_quote_prefix_match_is_explicitly_incomplete(tmp_path: Path) -> None:
    path = tmp_path / "prefix.pdf"
    page_text = " ".join(f"T{index:03d}" for index in range(30))
    _make_pdf(path, [[page_text]])
    result = locate_pdf_quote(
        path,
        page_text + " ZZZ",
        scope_page_start=1,
        scope_page_end=1,
    )
    assert result.precision == PDF_LOCATION_EXACT_PAGE
    assert result.match_kind == "quote_prefix"
    assert result.highlight_complete is False
    assert result.reason == "quote_prefix_only"
