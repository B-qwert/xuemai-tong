"""Markdown 解析器（使用 markdown-it-py，对应设计文档 04 §2.3.3）。

约束：
- 不执行 Markdown 中的代码，不访问外部链接。
- 文件中的文字一律视为数据，不作为指令。
- 代码块保留原文（含缩进）作为不可分割段落；表格整表作为一段；列表项不跨项切分。
- 章节路径由标题栈构建；链接保留文本丢弃 URL；图片保留 alt 文本。
"""

from __future__ import annotations

import logging
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token

from app.parsers.base import (
    ParsedDocument,
    ParsedParagraph,
    ParsedWarning,
    ParseEmptyError,
    ParseFailedError,
    finalize_paragraphs,
)

logger = logging.getLogger(__name__)

PARSER_VERSION = "md-v1"

_HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


def _line_offsets(text: str) -> list[int]:
    """计算每行起始字符偏移（0 基行号 → 字符下标）。"""
    offsets = [0]
    for index, ch in enumerate(text):
        if ch == "\n":
            offsets.append(index + 1)
    return offsets


def _range_of(token: Token, line_offsets: list[int], text_len: int) -> tuple[int, int]:
    if not token.map:
        return 0, 0
    start_line, end_line = token.map
    start = line_offsets[start_line] if start_line < len(line_offsets) else text_len
    end = line_offsets[end_line] if end_line < len(line_offsets) else text_len
    return start, min(end, text_len)


def _inline_text(inline_token: Token) -> str:
    """把 inline token 的子 token 转为纯文本：保留文字与行内代码，丢弃链接 URL。"""
    parts: list[str] = []
    for child in inline_token.children or []:
        if child.type == "text":
            parts.append(child.content)
        elif child.type == "code_inline":
            content = child.content
            # 保留行内代码文本；含反引号时使用更长围栏
            parts.append(f"`{content}`")
        elif child.type == "softbreak" or child.type == "hardbreak":
            parts.append("\n")
        elif child.type == "image":
            alt = ""
            if child.children:
                alt = "".join(c.content for c in child.children if c.type == "text")
            parts.append(alt or child.content or "")
        elif child.type == "html_inline":
            continue
        elif child.children:
            parts.append(_inline_text(child))
    return "".join(parts)


def _find_close(tokens: list[Token], start: int, open_type: str) -> int:
    """给定开标签下标，查找其后的匹配闭标签下标。"""
    open_tag = tokens[start].tag
    depth = 0
    for index in range(start, len(tokens)):
        token = tokens[index]
        if token.nesting == 1 and token.tag == open_tag:
            depth += 1
        elif token.nesting == -1 and token.tag == open_tag:
            depth -= 1
            if depth == 0:
                return index
    del open_type
    return len(tokens) - 1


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


def _table_to_markdown(tokens: list[Token], start: int, close_index: int) -> str:
    """把 table token 范围转为 Markdown 表格文本。"""
    rows: list[list[str]] = []
    current: list[str] | None = None
    cell_tokens: list[Token] = []
    in_cell = False
    for index in range(start, close_index + 1):
        token = tokens[index]
        if token.type == "tr_open":
            current = []
        elif token.type == "tr_close":
            if current is not None:
                rows.append(current)
            current = None
        elif token.type in ("th_open", "td_open"):
            in_cell = True
            cell_tokens = []
        elif token.type in ("th_close", "td_close"):
            if current is not None:
                text = " ".join(
                    _inline_text(t).strip() for t in cell_tokens if t.type == "inline"
                ).strip()
                current.append(text.replace("|", "\\|").replace("\n", " "))
            in_cell = False
        elif token.type == "inline" and in_cell:
            cell_tokens.append(token)
    if not rows:
        return ""
    lines = ["| " + " | ".join(rows[0]) + " |"]
    lines.append("| " + " | ".join("---" for _ in rows[0]) + " |")
    for row in rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _extract_inline_paragraphs(
    tokens: list[Token],
    start: int,
    close_index: int,
    *,
    kind: str,
    section: str | None,
    line_offsets: list[int],
    text_len: int,
) -> list[ParsedParagraph]:
    """从列表/引用等容器内提取段落级 inline 文本。"""
    out: list[ParsedParagraph] = []
    for index in range(start, close_index + 1):
        token = tokens[index]
        if token.type == "inline":
            text = _inline_text(token).strip()
            if not text:
                continue
            offset_start, offset_end = _range_of(token, line_offsets, text_len)
            out.append(
                ParsedParagraph(
                    text=text,
                    section=section,
                    kind=kind,  # type: ignore[arg-type]
                    char_offset_start=offset_start,
                    char_offset_end=offset_end,
                )
            )
    return out


class MarkdownParser:
    """基于 markdown-it-py 的 Markdown 解析器。"""

    parser_version = PARSER_VERSION

    def __init__(self) -> None:
        self._md = MarkdownIt("commonmark", {"html": True, "linkify": False}).enable("table")

    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument:
        """解析 Markdown 字节内容，返回统一 ParsedDocument。"""
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ParseFailedError(f"Markdown 文件不是有效 UTF-8 编码：{exc}") from exc

        if not text.strip():
            raise ParseEmptyError("Markdown 文件为空")

        try:
            tokens = self._md.parse(text)
        except Exception as exc:  # markdown-it 极少抛异常，但需明确失败
            raise ParseFailedError(f"Markdown 解析失败：{exc}") from exc

        line_offsets = _line_offsets(text)
        text_len = len(text)
        paragraphs: list[ParsedParagraph] = []
        warnings: list[ParsedWarning] = []
        heading = _HeadingStack()
        index = 0
        while index < len(tokens):
            token = tokens[index]
            token_type = token.type

            if token_type == "heading_open":
                level = _HEADING_TAGS.get(token.tag, 1)
                inline = tokens[index + 1] if index + 1 < len(tokens) else None
                heading_text = _inline_text(inline).strip() if inline is not None else ""
                if heading_text:
                    section = heading.update(level, heading_text)
                    start, end = _range_of(token, line_offsets, text_len)
                    paragraphs.append(
                        ParsedParagraph(
                            text=heading_text,
                            section=section,
                            kind="heading",
                            level=level,
                            char_offset_start=start,
                            char_offset_end=end,
                        )
                    )
                index += 3
                continue

            if token_type == "paragraph_open":
                inline = tokens[index + 1] if index + 1 < len(tokens) else None
                paragraph_text = _inline_text(inline).strip() if inline is not None else ""
                if paragraph_text:
                    start, end = _range_of(token, line_offsets, text_len)
                    paragraphs.append(
                        ParsedParagraph(
                            text=paragraph_text,
                            section=heading.path,
                            kind="text",
                            char_offset_start=start,
                            char_offset_end=end,
                        )
                    )
                index += 3
                continue

            if token_type in ("fence", "code_block"):
                content = token.content.rstrip("\n")
                if content.strip():
                    start, end = _range_of(token, line_offsets, text_len)
                    paragraphs.append(
                        ParsedParagraph(
                            text=content,
                            section=heading.path,
                            kind="code",
                            char_offset_start=start,
                            char_offset_end=end,
                            extra={"info": token.info.strip(), "fenced": token_type == "fence"},
                        )
                    )
                index += 1
                continue

            if token_type == "table_open":
                close_index = _find_close(tokens, index, "table_open")
                table_text = _table_to_markdown(tokens, index, close_index)
                if table_text.strip():
                    start, end = _range_of(token, line_offsets, text_len)
                    paragraphs.append(
                        ParsedParagraph(
                            text=table_text,
                            section=heading.path,
                            kind="table",
                            char_offset_start=start,
                            char_offset_end=end,
                        )
                    )
                index = close_index + 1
                continue

            if token_type in ("bullet_list_open", "ordered_list_open"):
                close_index = _find_close(tokens, index, token_type)
                paragraphs.extend(
                    _extract_inline_paragraphs(
                        tokens,
                        index,
                        close_index,
                        kind="list",
                        section=heading.path,
                        line_offsets=line_offsets,
                        text_len=text_len,
                    )
                )
                index = close_index + 1
                continue

            if token_type == "blockquote_open":
                close_index = _find_close(tokens, index, "blockquote_open")
                paragraphs.extend(
                    _extract_inline_paragraphs(
                        tokens,
                        index,
                        close_index,
                        kind="quote",
                        section=heading.path,
                        line_offsets=line_offsets,
                        text_len=text_len,
                    )
                )
                index = close_index + 1
                continue

            if token_type == "html_block":
                warnings.append(
                    ParsedWarning(
                        code="HTML_BLOCK_SKIPPED",
                        message="已跳过原始 HTML 块（仅保留 Markdown 结构文本）",
                    )
                )
                index += 1
                continue

            index += 1

        if not paragraphs:
            raise ParseEmptyError("Markdown 文件在解析后不包含任何文本内容")

        finalize_paragraphs(paragraphs)
        metadata: dict[str, Any] = {
            "page_count": None,
            "parser_version": PARSER_VERSION,
            "line_count": len(line_offsets),
            "heading_count": sum(1 for p in paragraphs if p.kind == "heading"),
            "code_block_count": sum(1 for p in paragraphs if p.kind == "code"),
            "table_count": sum(1 for p in paragraphs if p.kind == "table"),
            "page_number_available": False,
        }
        return ParsedDocument(
            file_type="md",
            file_name=file_name,
            paragraphs=paragraphs,
            metadata=metadata,
            warnings=warnings,
            status="warning" if warnings else "ok",
        )
