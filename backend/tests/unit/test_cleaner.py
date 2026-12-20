"""文本清洗模块单元测试（离线）。"""

from __future__ import annotations

from app.parsers.base import ParsedDocument, ParsedParagraph, finalize_paragraphs
from app.parsers.cleaner import (
    clean_document,
    clean_paragraph,
    clean_text,
    detect_repeated_page_lines,
    is_page_number_line,
    strip_page_noise,
)


class TestCleanText:
    """单段文本清洗。"""

    def test_control_chars_removed(self) -> None:
        result = clean_text("正文\x00\x07内容\x7f结束")
        assert "\x00" not in result.text
        assert "\x07" not in result.text
        assert "\x7f" not in result.text
        assert result.text == "正文内容结束"
        assert result.stats.control_chars_removed == 3

    def test_ideographic_space_to_ascii(self) -> None:
        result = clean_text("A\u3000B")
        assert result.text == "A B"

    def test_whitespace_collapsed(self) -> None:
        result = clean_text("第一段   多个空格\t制表。")
        assert result.text == "第一段 多个空格 制表。"

    def test_newline_normalization(self) -> None:
        result = clean_text("line1\r\nline2\rline3")
        assert "\r" not in result.text
        assert result.text == "line1\nline2\nline3"

    def test_paragraph_preserved(self) -> None:
        result = clean_text("甲\n\n\n\n乙", preserve_paragraphs=True)
        assert result.text == "甲\n\n乙"

    def test_strict_c3_mode(self) -> None:
        result = clean_text("甲\n\n\n乙", preserve_paragraphs=False)
        assert result.text == "甲\n乙"

    def test_unicode_nfc(self) -> None:
        result = clean_text("e\u0301")
        assert result.text == "\u00e9"
        assert result.stats.unicode_normalized >= 1

    def test_url_removed_only_when_enabled(self) -> None:
        text = "访问 https://example.invalid/a 或联系 user@example.invalid 获取。"
        kept = clean_text(text)
        assert "https://example.invalid/a" in kept.text
        removed = clean_text(text, remove_urls=True)
        assert "https://example.invalid/a" not in removed.text
        assert "user@example.invalid" not in removed.text
        assert removed.stats.url_emails_removed > 0

    def test_code_preserves_indentation(self) -> None:
        code = "def f():\n    x = 1   \n\treturn x"
        result = clean_text(code, code=True)
        assert "    x = 1" in result.text
        assert "\treturn x" in result.text
        assert "1   " not in result.text

    def test_math_and_punctuation_kept(self) -> None:
        text = "公式 ∑_{i=1}^{n} x_i，包含符号 ≤ ≥ α β。"
        result = clean_text(text)
        assert "∑_{i=1}^{n}" in result.text
        assert "≤" in result.text
        assert "α" in result.text

    def test_empty_and_whitespace(self) -> None:
        assert clean_text("").text == ""
        assert clean_text("   \n\t  ").text == ""

    def test_stats_chars(self) -> None:
        result = clean_text("  你好   世界  ")
        assert result.stats.original_chars == len("  你好   世界  ")
        assert result.stats.cleaned_chars == len(result.text) == len("你好 世界")


class TestOffsetMap:
    """清洗偏移映射。"""

    def test_map_span(self) -> None:
        original = "  你好   世界  "
        result = clean_text(original)
        assert result.text == "你好 世界"
        mapped = result.map_span(0, 2)
        assert mapped is not None
        start, end = mapped
        assert original[start:end] == "你好"

    def test_map_after_control_removal(self) -> None:
        original = "A\x00B"
        result = clean_text(original)
        assert result.text == "AB"
        assert result.map_start(1) == 2

    def test_out_of_range(self) -> None:
        result = clean_text("abc")
        assert result.map_span(-1, 2) is None
        assert result.map_span(0, 10) is None
        assert result.map_start(10) is None


class TestPageNoise:
    """页眉页脚与孤立页码识别。"""

    def test_repeated_line_detection(self) -> None:
        pages = [
            ["某大学讲义", "正文一", "1"],
            ["某大学讲义", "正文二", "2"],
            ["某大学讲义", "正文三", "3"],
        ]
        repeated = detect_repeated_page_lines(pages)
        assert "某大学讲义" in repeated
        assert "正文一" not in repeated
        assert "1" not in repeated

    def test_single_page_no_detection(self) -> None:
        assert detect_repeated_page_lines([["页眉", "正文"]]) == set()

    def test_threshold_needs_60_percent(self) -> None:
        pages = [["重复行", "正文"], ["重复行", "正文"], ["其他", "正文"], ["其他", "正文"]]
        repeated = detect_repeated_page_lines(pages)
        # 4 页中出现 2 页 = 50% < 60%，不应识别
        assert "重复行" not in repeated

    def test_strip_page_noise(self) -> None:
        pages = [
            ["某大学讲义", "第一页正文", "1"],
            ["某大学讲义", "第二页正文", "2"],
            ["某大学讲义", "第三页正文", "3"],
        ]
        stripped, info = strip_page_noise(pages)
        assert stripped == [["第一页正文"], ["第二页正文"], ["第三页正文"]]
        assert info["header_footer_removed"] == 3
        assert info["page_number_removed"] == 3

    def test_is_page_number_line(self) -> None:
        assert is_page_number_line("12")
        assert is_page_number_line(" 9999 ")
        assert not is_page_number_line("12345")
        assert not is_page_number_line("第一页")
        assert not is_page_number_line("-1")


class TestCleanDocument:
    """整篇文档清洗。"""

    def _doc(self) -> ParsedDocument:
        paragraphs = finalize_paragraphs(
            [
                ParsedParagraph(text="某大学讲义", page=1, kind="text"),
                ParsedParagraph(text="第一页正文  内容。", page=1, kind="text"),
                ParsedParagraph(text="1", page=1, kind="text"),
                ParsedParagraph(text="某大学讲义", page=2, kind="text"),
                ParsedParagraph(text="第二页正文\x00内容。", page=2, kind="text"),
                ParsedParagraph(text="def f():\n    pass", page=2, kind="code"),
                ParsedParagraph(text="2", page=2, kind="text"),
            ]
        )
        return ParsedDocument(file_type="pdf", file_name="a.pdf", paragraphs=paragraphs)

    def test_cleans_and_keeps_source_fields(self) -> None:
        original = self._doc()
        cleaned = clean_document(original)
        texts = [p.text for p in cleaned.document.paragraphs]
        assert "某大学讲义" not in texts
        assert "1" not in texts
        assert "2" not in texts
        assert "第一页正文 内容。" in texts
        assert "第二页正文内容。" in texts
        assert "def f():\n    pass" in texts
        assert cleaned.stats.header_footer_lines_removed == 2
        assert cleaned.stats.page_number_lines_removed == 2
        assert cleaned.document.metadata["cleaning"]["cleaned_chars"] > 0
        pages = [p.page for p in cleaned.document.paragraphs]
        assert pages == [1, 2, 2]

    def test_does_not_mutate_input(self) -> None:
        original = self._doc()
        before = original.text
        clean_document(original)
        assert original.text == before

    def test_keeps_section_and_kind(self) -> None:
        paragraphs = finalize_paragraphs(
            [
                ParsedParagraph(text="标题", kind="heading", level=1, section="标题"),
                ParsedParagraph(text="正文  内容。", kind="text", section="标题"),
            ]
        )
        doc = ParsedDocument(file_type="md", file_name="a.md", paragraphs=paragraphs)
        cleaned = clean_document(doc)
        assert cleaned.document.paragraphs[0].kind == "heading"
        assert cleaned.document.paragraphs[0].section == "标题"
        assert cleaned.document.paragraphs[1].section == "标题"

    def test_clean_paragraph_code(self) -> None:
        result = clean_paragraph(ParsedParagraph(text="    x = 1", kind="code"))
        assert result.text == "    x = 1"


class TestCleanDocumentTraceability:
    """paragraph_results 与清洗前段落对应关系、偏移方向与半开区间约定。"""

    def test_paragraph_results_match_original_paragraphs(self) -> None:
        paragraphs = finalize_paragraphs(
            [
                ParsedParagraph(text="某大学讲义\n第一页正文  内容。", page=1, kind="text"),
                ParsedParagraph(text="1", page=1, kind="text"),
                ParsedParagraph(text="某大学讲义\n第二页正文  内容。", page=2, kind="text"),
                ParsedParagraph(text="2", page=2, kind="text"),
            ]
        )
        doc = ParsedDocument(file_type="pdf", file_name="a.pdf", paragraphs=paragraphs)
        cleaned = clean_document(doc)
        # 与清洗前段落一一对应（长度相等、original_text 为清洗前该段原文）
        assert len(cleaned.paragraph_results) == len(doc.paragraphs)
        for index, result in enumerate(cleaned.paragraph_results):
            assert result.original_text == doc.paragraphs[index].text

    def test_noise_line_removal_maps_back_to_original_paragraph(self) -> None:
        paragraphs = finalize_paragraphs(
            [
                ParsedParagraph(text="某大学讲义\n第一页正文  内容。", page=1, kind="text"),
                ParsedParagraph(text="某大学讲义\n第二页正文  内容。", page=2, kind="text"),
            ]
        )
        doc = ParsedDocument(file_type="pdf", file_name="a.pdf", paragraphs=paragraphs)
        cleaned = clean_document(doc)
        first = cleaned.paragraph_results[0]
        assert first.original_text == doc.paragraphs[0].text
        # 清洗后每个字符都能映射回清洗前段落原文中的同一字符
        for index, source in enumerate(first.offset_map):
            assert first.original_text[source] == first.text[index]
        span = first.map_span(0, len(first.text))
        assert span is not None
        start, end = span
        # 起始位置落在页眉行之后
        assert start >= len("某大学讲义\n")
        assert end <= len(first.original_text)
        assert first.original_text[start : start + 4] == "第一页正"
        assert "某大学讲义" not in first.original_text[start:end]
        assert first.text.startswith("第一页正文")
        assert first.original_text[start] == first.text[0]

    def test_removed_page_number_paragraphs_keep_empty_results(self) -> None:
        paragraphs = finalize_paragraphs(
            [
                ParsedParagraph(text="1", page=1, kind="text"),
                ParsedParagraph(text="第一页正文内容。", page=1, kind="text"),
                ParsedParagraph(text="2", page=2, kind="text"),
                ParsedParagraph(text="第二页正文内容。", page=2, kind="text"),
            ]
        )
        doc = ParsedDocument(file_type="pdf", file_name="a.pdf", paragraphs=paragraphs)
        cleaned = clean_document(doc)
        assert len(cleaned.paragraph_results) == 4
        assert len(cleaned.document.paragraphs) == 2
        assert cleaned.paragraph_results[0].text == ""
        assert cleaned.paragraph_results[0].original_text == "1"
        assert cleaned.paragraph_results[2].text == ""
        assert cleaned.paragraph_results[2].original_text == "2"

    def test_map_span_is_half_open_and_points_into_original_paragraph(self) -> None:
        result = clean_text("  正文  内容。 \n\n")
        assert result.text == "正文 内容。"
        span = result.map_span(1, 3)
        assert span is not None
        start, end = span
        assert end - start == 2
        assert result.original_text[start:end] == result.text[1:3]
        assert result.map_start(1) == start

    def test_cleaned_document_paragraph_offsets_are_contiguous(self) -> None:
        paragraphs = finalize_paragraphs(
            [
                ParsedParagraph(text="第一段  内容。", page=1, kind="text"),
                ParsedParagraph(text="第二段内容。", page=2, kind="text"),
            ]
        )
        doc = ParsedDocument(file_type="pdf", file_name="a.pdf", paragraphs=paragraphs)
        cleaned = clean_document(doc)
        for index, paragraph in enumerate(cleaned.document.paragraphs):
            assert paragraph.para_index == index
            assert (
                cleaned.document.text[paragraph.char_offset_start : paragraph.char_offset_end]
                == paragraph.text
            )

    def test_offset_map_direction_cleaned_to_original(self) -> None:
        result = clean_text("A\u3000  B")
        assert result.text == "A B"
        for index, source in enumerate(result.offset_map):
            if result.text[index] == " ":
                continue
            assert result.original_text[source] == result.text[index]

    def test_map_start_out_of_range(self) -> None:
        result = clean_text("abc")
        assert result.map_start(-1) is None
        assert result.map_start(4) is None
        assert result.map_start(3) == 3
