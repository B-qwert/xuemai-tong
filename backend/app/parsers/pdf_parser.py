"""PDF 解析器（使用 pypdf，对应设计文档 04 §2.3.1）。

约束：
- 只使用 pypdf 提取文本层，不做 OCR、不伪造文本。
- 页码统一 1 基（pypdf reader.pages 0 基索引 + 1）。
- 先按页提取，再在页内按启发式切分段落，段落在页边界处断开。
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.parsers.base import (
    ParsedDocument,
    ParsedParagraph,
    ParsedWarning,
    ParseEncryptedError,
    ParseFailedError,
    ParseFormatMismatchError,
    ParseNoTextLayerError,
    finalize_paragraphs,
)
from app.parsers.cleaner import strip_page_noise

logger = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF"
PARSER_VERSION = "pdf-pypdf-v1"
#: 无可提取文本的判定阈值（设计文档 04 §2.3.1：len(text.strip()) < 50）
NO_TEXT_LAYER_THRESHOLD = 50

_SENTENCE_END = frozenset("。！？；.!?;")
_CJK_RANGES = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x3000, 0x303F),
    (0xFF00, 0xFFEF),
)
_CHAPTER_RE = re.compile(r"^第[一二三四五六七八九十百\d]+[章节篇]\s*\S*")
_NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(\S.*)$")


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return any(start <= code <= end for start, end in _CJK_RANGES)


def _join_soft_wrap(left: str, right: str) -> str:
    """软换行合并：中英文按相邻字符决定是否补空格。"""
    if not left:
        return right
    if not right:
        return left
    if _is_cjk(left[-1]) or _is_cjk(right[0]):
        return left + right
    return f"{left} {right}"


def _match_heading(line: str) -> tuple[int, str] | None:
    """识别章节标题行，返回 (层级, 标题文本)。

    规则来自设计文档：`第X章` 与 `数字编号 + 空格 + 非空`。
    为避免把正文句子误判为标题，限制长度并排除以句末标点结尾的行。
    """
    stripped = line.strip()
    if not stripped or len(stripped) > 60:
        return None
    if stripped[-1] in _SENTENCE_END:
        return None
    chapter = _CHAPTER_RE.match(stripped)
    if chapter:
        return 1, stripped
    numbered = _NUMBERED_HEADING_RE.match(stripped)
    if numbered:
        number, title = numbered.groups()
        # 排除明显的小数（如 "3.14 是圆周率"）与过长的编号
        parts = number.split(".")
        if len(parts) > 4 or any(len(p) > 2 for p in parts):
            return None
        # 章节号通常为 "3.2 二叉树" 形式，标题部分不应包含句内标点过多
        if len(title) > 60:
            return None
        return len(parts), stripped
    return None


@dataclass
class _HeadingContext:
    """维护章节路径栈。"""

    stack: list[tuple[int, str]]

    def push(self, level: int, text: str) -> str:
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        self.stack.append((level, text))
        return " > ".join(item[1] for item in self.stack)

    @property
    def path(self) -> str | None:
        return " > ".join(item[1] for item in self.stack) if self.stack else None


def _split_page_paragraphs(
    lines: list[str],
    *,
    page: int,
    heading: _HeadingContext,
) -> list[ParsedParagraph]:
    """把单页行列表按启发式切分为结构化段落（带 section 与 kind）。"""
    paragraphs: list[ParsedParagraph] = []
    buffer: list[str] = []

    def flush() -> None:
        if not buffer:
            return
        text = buffer[0]
        for part in buffer[1:]:
            text = _join_soft_wrap(text, part)
        buffer.clear()
        text = text.strip()
        if text:
            paragraphs.append(
                ParsedParagraph(
                    text=text,
                    page=page,
                    section=heading.path,
                    kind="text",
                )
            )

    for raw_line in lines:
        line = raw_line.rstrip()
        if not line.strip():
            flush()
            continue
        heading_match = _match_heading(line)
        if heading_match is not None:
            flush()
            level, heading_text = heading_match
            section = heading.push(level, heading_text)
            paragraphs.append(
                ParsedParagraph(
                    text=heading_text,
                    page=page,
                    section=section,
                    kind="heading",
                    level=level,
                )
            )
            continue

        stripped = line.strip()
        if buffer:
            prev = buffer[-1]
            prev_stripped = prev.strip()
            # 规则 2：上一行以句末标点结尾 → 段落结束
            if (prev_stripped and prev_stripped[-1] in _SENTENCE_END) or (
                len(prev_stripped) > 60
                and stripped
                and (_is_cjk(stripped[0]) or stripped[0].isdigit())
            ):
                flush()
        buffer.append(stripped)

    flush()
    return paragraphs


def _extract_pages(reader: PdfReader) -> list[list[str]]:
    pages_lines: list[list[str]] = []
    for page_index in range(len(reader.pages)):
        page = reader.pages[page_index]
        try:
            raw = page.extract_text()
        except Exception as exc:  # pypdf 内部可能在损坏页上抛出多种异常
            raise ParseFailedError(f"第 {page_index + 1} 页文本提取失败：{exc}") from exc
        text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
        pages_lines.append(text.split("\n") if text else [])
    return pages_lines


class PdfParser:
    """基于 pypdf 的 PDF 解析器。"""

    parser_version = PARSER_VERSION

    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument:
        """解析 PDF 字节内容，返回统一 ParsedDocument。"""
        if not data.lstrip()[: len(PDF_MAGIC)] == PDF_MAGIC:
            raise ParseFormatMismatchError(
                "文件内容不是 PDF（缺少 %PDF 魔数）", code="FORMAT_MISMATCH"
            )
        try:
            reader = PdfReader(io.BytesIO(data))
        except PdfReadError as exc:
            raise ParseFailedError(f"PDF 文件已损坏或无法读取：{exc}") from exc
        except Exception as exc:
            raise ParseFailedError(f"PDF 解析失败：{exc}") from exc

        if reader.is_encrypted:
            try:
                decrypted = reader.decrypt("")
            except Exception as exc:
                raise ParseEncryptedError("PDF 已加密且无法解密") from exc
            if not decrypted:
                raise ParseEncryptedError("PDF 已加密，无法解析（需要密码）")

        try:
            page_count = len(reader.pages)
        except Exception as exc:
            raise ParseFailedError(f"PDF 页面结构无法读取：{exc}") from exc
        if page_count == 0:
            raise ParseFailedError("PDF 不包含任何页面")

        pages_lines = _extract_pages(reader)

        raw_text = "\n".join("\n".join(lines) for lines in pages_lines)
        if len(raw_text.strip()) < NO_TEXT_LAYER_THRESHOLD:
            raise ParseNoTextLayerError(
                f"PDF 无可提取文本层（提取字符数 {len(raw_text.strip())} < {NO_TEXT_LAYER_THRESHOLD}），"
                "疑似扫描件或图片型 PDF，暂不支持 OCR"
            )

        warnings: list[ParsedWarning] = []
        for page_index, lines in enumerate(pages_lines):
            if not "\n".join(lines).strip():
                warnings.append(
                    ParsedWarning(
                        code="EMPTY_PAGE",
                        message=f"第 {page_index + 1} 页无可提取文本",
                        page=page_index + 1,
                    )
                )

        # 页眉页脚：跨页重复率 >= 60% 的首/末行 + 页首页尾孤立页码
        stripped_pages, noise_info = strip_page_noise(pages_lines)
        if noise_info["header_footer_removed"] or noise_info["page_number_removed"]:
            logger.debug(
                "PDF 噪声行移除：header_footer=%s page_number=%s",
                noise_info["header_footer_removed"],
                noise_info["page_number_removed"],
            )

        heading = _HeadingContext(stack=[])
        paragraphs: list[ParsedParagraph] = []
        for page_index, lines in enumerate(stripped_pages):
            page_no = page_index + 1
            page_paragraphs = _split_page_paragraphs(lines, page=page_no, heading=heading)
            if not page_paragraphs and "\n".join(lines).strip():
                warnings.append(
                    ParsedWarning(
                        code="EMPTY_PAGE_AFTER_NOISE_REMOVAL",
                        message=f"第 {page_no} 页在过滤页眉页脚/页码后无正文",
                        page=page_no,
                    )
                )
            paragraphs.extend(page_paragraphs)

        if not paragraphs:
            raise ParseNoTextLayerError("PDF 在过滤页眉页脚与页码后无可提取正文")

        finalize_paragraphs(paragraphs)
        metadata: dict[str, object] = {
            "page_count": page_count,
            "parser_version": PARSER_VERSION,
            "layout_risk": False,
            "noise_removal": noise_info,
            "pages_with_text": sum(1 for lines in pages_lines if "\n".join(lines).strip()),
        }
        return ParsedDocument(
            file_type="pdf",
            file_name=file_name,
            paragraphs=paragraphs,
            metadata=metadata,
            warnings=warnings,
            status="warning" if warnings else "ok",
        )
