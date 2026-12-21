"""DOCX 解析器（使用 python-docx，对应设计文档 04 §2.3.2）。

约束：
- DOCX 没有可靠的实际分页，因此 ``page`` 一律为 ``None``，不伪造页码。
- 来源定位使用 ``section_path + para_index`` 以及表格的 ``table_index`` / ``row_index`` / ``cell_index``。
- 正文段落与表格按文档顺序输出；页眉页脚不读取。
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.parsers.base import (
    ParsedDocument,
    ParsedParagraph,
    ParseFailedError,
    ParseFormatMismatchError,
    finalize_paragraphs,
)

logger = logging.getLogger(__name__)

DOCX_MAGIC = b"PK\x03\x04"
PARSER_VERSION = "docx-v1"

_HEADING_RE = re.compile(r"^(?:Heading|标题)\s*(\d+)$", re.IGNORECASE)


def _heading_level(paragraph: Paragraph) -> int | None:
    """从段落样式名识别标题层级（Heading 1~6 / 标题 1~6）。"""
    style = paragraph.style
    name = getattr(style, "name", None) if style is not None else None
    if not name:
        return None
    match = _HEADING_RE.match(name.strip())
    if match:
        level = int(match.group(1))
        return min(level, 6) if level >= 1 else None
    if name.strip().lower() == "title":
        return 1
    return None


def _is_list_paragraph(paragraph: Paragraph) -> bool:
    style = paragraph.style
    name = getattr(style, "name", None) if style is not None else None
    if name and "list" in name.lower():
        return True
    p_pr = paragraph._p.pPr
    return p_pr is not None and p_pr.numPr is not None


def _is_quote_style(paragraph: Paragraph) -> bool:
    style = paragraph.style
    name = getattr(style, "name", None) if style is not None else None
    return bool(name and ("quote" in name.lower() or "引用" in name))


class _HeadingStack:
    def __init__(self) -> None:
        self.stack: dict[int, str] = {}

    def update(self, level: int, text: str) -> str:
        self.stack = {lvl: value for lvl, value in self.stack.items() if lvl < level}
        self.stack[level] = text
        return self.path

    @property
    def path(self) -> str | None:
        if not self.stack:
            return None
        return " > ".join(self.stack[level] for level in sorted(self.stack))


def _cell_text(cell: Any) -> str:
    """单元格文本：多段落以空格连接，表格内字符标准化。"""
    texts = [p.text.strip() for p in cell.paragraphs if p.text.strip()]
    return " ".join(texts).replace("\n", " ").replace("|", "\\|")


def _table_to_markdown(table: Table, table_index: int) -> tuple[str, dict[str, Any]]:
    """把 DOCX 表格转为 Markdown 表格文本，并记录每个单元格的字符偏移。"""
    rows: list[str] = []
    cell_map: list[dict[str, Any]] = []
    cursor = 0
    for row_index, row in enumerate(table.rows):
        cells = [_cell_text(cell) for cell in row.cells]
        line = "| " + " | ".join(cells) + " |"
        row_start = cursor
        cell_cursor = row_start + 2
        for cell_index, text in enumerate(cells):
            cell_map.append(
                {
                    "row_index": row_index,
                    "cell_index": cell_index,
                    "char_start": cell_cursor,
                    "char_end": cell_cursor + len(text),
                }
            )
            cell_cursor += len(text) + 3
        rows.append(line)
        cursor += len(line) + 1
        if row_index == 0:
            separator = "| " + " | ".join("---" for _ in cells) + " |"
            rows.append(separator)
            cursor += len(separator) + 1
    text = "\n".join(rows)
    extra = {
        "table_index": table_index,
        "row_count": len(table.rows),
        "col_count": len(table.columns) if table.rows else 0,
        "cell_map": cell_map,
    }
    return text, extra


class DocxParser:
    """基于 python-docx 的 DOCX 解析器。"""

    parser_version = PARSER_VERSION

    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument:
        """解析 DOCX 字节内容，返回统一 ParsedDocument。"""
        if not data.startswith(DOCX_MAGIC):
            raise ParseFormatMismatchError("文件内容不是 DOCX（缺少 ZIP 魔数）")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = archive.namelist()
        except zipfile.BadZipFile as exc:
            raise ParseFailedError(f"DOCX 文件已损坏（ZIP 结构损坏）：{exc}") from exc
        if "word/document.xml" not in names:
            raise ParseFormatMismatchError("文件是 ZIP 但不包含 DOCX 主体 word/document.xml")
        try:
            doc = Document(io.BytesIO(data))
        except Exception as exc:
            raise ParseFailedError(f"DOCX 文件已损坏或无法读取：{exc}") from exc

        paragraphs_out: list[ParsedParagraph] = []
        heading = _HeadingStack()
        table_index = 0
        table_count = 0

        body = doc.element.body
        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                paragraph = Paragraph(child, doc)
                text = paragraph.text.strip()
                if not text:
                    continue
                level = _heading_level(paragraph)
                if level is not None:
                    section = heading.update(level, text)
                    paragraphs_out.append(
                        ParsedParagraph(
                            text=text,
                            page=None,
                            section=section,
                            kind="heading",
                            level=level,
                        )
                    )
                    continue
                if _is_list_paragraph(paragraph):
                    kind = "list"
                elif _is_quote_style(paragraph):
                    kind = "quote"
                else:
                    kind = "text"
                paragraphs_out.append(
                    ParsedParagraph(
                        text=text,
                        page=None,
                        section=heading.path,
                        kind=kind,
                    )
                )
            elif child.tag == qn("w:tbl"):
                table = Table(child, doc)
                table_text, extra = _table_to_markdown(table, table_index)
                if not table_text.strip():
                    table_index += 1
                    continue
                paragraphs_out.append(
                    ParsedParagraph(
                        text=table_text,
                        page=None,
                        section=heading.path,
                        kind="table",
                        table_index=extra["table_index"],
                        extra=extra,
                    )
                )
                table_index += 1
                table_count += 1

        if not paragraphs_out:
            raise ParseFailedError("DOCX 不包含可提取的正文段落或表格")

        finalize_paragraphs(paragraphs_out)
        metadata: dict[str, Any] = {
            "page_count": None,
            "parser_version": PARSER_VERSION,
            "table_count": table_count,
            "paragraph_count": sum(1 for p in paragraphs_out if p.kind != "table"),
            "page_number_available": False,
        }
        return ParsedDocument(
            file_type="docx",
            file_name=file_name,
            paragraphs=paragraphs_out,
            metadata=metadata,
            warnings=[],
            status="ok",
        )
