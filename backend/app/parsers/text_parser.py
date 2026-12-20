"""TXT 解析器（对应设计文档 04 §2.3.4）。

约束：
- 编码依次尝试 utf-8 / utf-8-sig / gb18030 / utf-16（带 BOM 优先），均失败则抛出
  :class:`ParseEncodingError`，不静默忽略乱码。
- 二进制内容（含 NUL 字节或大量不可打印控制字符）抛出 :class:`ParseBinaryError`。
- 连续空行（≥2 个 ``\\n``）作为段落边界；行号 1 基。
- 识别常见章节标题模式（``第X章``、``1.2 标题``），无则 ``section = None``。
- 无可靠分页，``page`` 一律 ``None``。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.parsers.base import (
    ParseBinaryError,
    ParsedDocument,
    ParsedParagraph,
    ParsedWarning,
    ParseEmptyError,
    ParseEncodingError,
    finalize_paragraphs,
)

logger = logging.getLogger(__name__)

PARSER_VERSION = "txt-v1"

_CHAPTER_RE = re.compile(r"^\s*(第[一二三四五六七八九十百\d]+[章节篇])\s*(.*)$")
_NUMBERED_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s+(\S.*)$")
_SENTENCE_END = frozenset("。！？；.!?;")

#: 被允许出现在文本文件中的控制字符（\t \n \r \f）
_BINARY_CONTROL_CHARS = frozenset(
    chr(c) for c in range(0x00, 0x20) if chr(c) not in ("\t", "\n", "\r", "\x0c")
) | {"\x7f"}


def _has_utf16_bom(data: bytes) -> bool:
    return data.startswith((b"\xff\xfe", b"\xfe\xff"))


def _has_binary_controls(text: str) -> bool:
    """解码结果中是否含有大量不可打印控制字符（防止被错误编码“解码成功”）。"""
    sample = text[:512]
    if not sample:
        return False
    count = sum(1 for ch in sample if ch in _BINARY_CONTROL_CHARS)
    return count / len(sample) > 0.05


def _detect_binary(data: bytes) -> bool:
    """判断字节内容是否为二进制（NUL 或高比例不可打印控制字符）。

    带 UTF-16 BOM 的文件本身含 NUL，交由解码阶段验证。
    """
    if _has_utf16_bom(data):
        return False
    if b"\x00" in data[:8192]:
        return True
    sample = data[:4096]
    if not sample:
        return False
    control_count = sum(1 for b in sample if b < 0x20 and b not in (9, 10, 12, 13))
    return control_count / len(sample) > 0.05


def _decode(data: bytes) -> tuple[str, str]:
    """按顺序尝试编码，返回 (文本, 使用的编码名)。"""
    candidates: list[tuple[bytes, str]] = []
    if data.startswith(b"\xef\xbb\xbf"):
        candidates.append((data, "utf-8-sig"))
    elif _has_utf16_bom(data):
        candidates.append((data, "utf-16"))
    candidates.extend(
        [
            (data, "utf-8"),
            (data, "gb18030"),
        ]
    )
    last_error: Exception | None = None
    for payload, encoding in candidates:
        try:
            text = payload.decode(encoding)
        except (UnicodeDecodeError, UnicodeError) as exc:
            last_error = exc
            continue
        if _has_binary_controls(text):
            last_error = UnicodeDecodeError(
                encoding, payload, 0, 1, "解码结果含大量控制字符，疑似非文本内容"
            )
            continue
        return text, encoding
    raise ParseEncodingError(
        f"文本文件无法可靠解码（已尝试 utf-8 / gb18030 / utf-16）：{last_error}"
    )


def _match_heading(line: str) -> tuple[int, str] | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 60:
        return None
    if stripped[-1] in _SENTENCE_END:
        return None
    chapter = _CHAPTER_RE.match(stripped)
    if chapter:
        return 1, stripped
    numbered = _NUMBERED_RE.match(stripped)
    if numbered:
        number, title = numbered.groups()
        parts = number.split(".")
        if len(parts) > 4 or any(len(p) > 2 for p in parts):
            return None
        if len(title) > 60 or title[-1] in _SENTENCE_END:
            return None
        return len(parts), stripped
    return None


class _HeadingStack:
    def __init__(self) -> None:
        self.stack: list[tuple[int, str]] = []

    def push(self, level: int, text: str) -> str:
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        self.stack.append((level, text))
        return self.path

    @property
    def path(self) -> str | None:
        return " > ".join(item[1] for item in self.stack) if self.stack else None


class TextParser:
    """TXT 纯文本解析器。"""

    parser_version = PARSER_VERSION

    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument:
        """解析 TXT 字节内容，返回统一 ParsedDocument。"""
        if not data:
            raise ParseEmptyError("文本文件为空")
        if _detect_binary(data):
            raise ParseBinaryError("文件内容疑似二进制数据，不是文本文件")

        text, encoding = _decode(data)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            raise ParseEmptyError("文本文件仅包含空白字符，没有可提取内容")

        paragraphs: list[ParsedParagraph] = []
        warnings: list[ParsedWarning] = []
        heading = _HeadingStack()
        lines = text.split("\n")
        buffer: list[str] = []
        buffer_start_line = 1
        buffer_end_line = 1

        def flush() -> None:
            nonlocal buffer
            if not buffer:
                return
            raw_block = lines[buffer_start_line - 1 : buffer_end_line]
            joined = "\n".join(raw_block).strip("\n")
            if not joined.strip():
                buffer = []
                return
            # 块内可能是标题 + 正文；逐行处理
            current_text_lines: list[str] = []
            current_start = buffer_start_line
            current_end = buffer_start_line

            def emit_text(start_line: int, end_line: int, text_lines: list[str]) -> None:
                value = "\n".join(text_lines).strip()
                if value:
                    paragraphs.append(
                        ParsedParagraph(
                            text=value,
                            section=heading.path,
                            kind="text",
                            line_start=start_line,
                            line_end=end_line,
                        )
                    )

            for offset, raw in enumerate(raw_block):
                line_no = buffer_start_line + offset
                match = _match_heading(raw)
                if match is not None:
                    if current_text_lines:
                        emit_text(current_start, current_end, current_text_lines)
                    current_text_lines = []
                    level, heading_text = match
                    section = heading.push(level, heading_text)
                    paragraphs.append(
                        ParsedParagraph(
                            text=heading_text,
                            section=section,
                            kind="heading",
                            level=level,
                            line_start=line_no,
                            line_end=line_no,
                        )
                    )
                    current_start = line_no + 1
                    current_end = line_no + 1
                    continue
                if not current_text_lines:
                    current_start = line_no
                current_text_lines.append(raw)
                current_end = line_no
            if current_text_lines:
                emit_text(current_start, current_end, current_text_lines)
            buffer = []

        for index, line in enumerate(lines, start=1):
            if not line.strip():
                flush()
                continue
            if not buffer:
                buffer_start_line = index
            buffer.append(line)
            buffer_end_line = index
        flush()

        if not paragraphs:
            raise ParseEmptyError("文本文件解析后不包含任何内容")

        finalize_paragraphs(paragraphs)
        metadata: dict[str, Any] = {
            "page_count": None,
            "encoding": encoding,
            "parser_version": PARSER_VERSION,
            "line_count": len(lines),
            "page_number_available": False,
        }
        return ParsedDocument(
            file_type="txt",
            file_name=file_name,
            paragraphs=paragraphs,
            metadata=metadata,
            warnings=warnings,
            status="warning" if warnings else "ok",
        )
