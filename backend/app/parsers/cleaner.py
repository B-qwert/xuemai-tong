"""可独立调用的文本清洗模块（对应设计文档 04 §2.4）。

兼容性说明
----------
设计文档 C3 规则为"连续空白（≥3 个空格/换行）→ 单个换行"。本实现默认
``preserve_paragraphs=True`` 时把连续空行折叠为单个空行（``\\n\\n``），
以免破坏原文的段落结构；需要严格 C3 语义时可传 ``preserve_paragraphs=False``。

偏移对应策略
------------
清洗后每个字符都在 ``offset_map`` 中记录其在原文中的起始下标
（原文指清洗函数的输入字符串）。调用方可用 :meth:`CleanResult.map_span`
把清洗后区间 ``[start, end)`` 映射回原文区间。代码块（``code=True``）
保留缩进与内部换行，仅去除控制字符、规范换行并去掉行尾空白。
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any

from app.parsers.base import ParsedDocument, ParsedParagraph, finalize_paragraphs

logger = logging.getLogger(__name__)

#: C1：需要去除的控制字符（保留 \t=0x09 与 \n=0x0a，\r 已先规范化为 \n）
_CONTROL_CHARS = frozenset(chr(code) for code in range(0x00, 0x20)) - {"\t", "\n"}
_CONTROL_CHARS |= {"\x7f"}

_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'）)\]]+")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

#: 页眉页脚过滤参数（设计文档 04 §2.3.1 / §2.4 C4）
DEFAULT_HEADER_MIN_PAGE_SHARE = 0.6
DEFAULT_HEADER_MAX_LINE_LEN = 100


@dataclass
class CleaningStats:
    """清洗前后统计信息（审计用，单位均为字符）。"""

    original_chars: int = 0
    cleaned_chars: int = 0
    unicode_normalized: int = 0
    control_chars_removed: int = 0
    whitespace_collapsed: int = 0
    newline_runs_collapsed: int = 0
    url_emails_removed: int = 0
    header_footer_lines_removed: int = 0
    page_number_lines_removed: int = 0
    paragraphs_removed: int = 0

    def to_dict(self) -> dict[str, int]:
        """转换为普通字典，便于写入元数据。"""
        return {
            "original_chars": self.original_chars,
            "cleaned_chars": self.cleaned_chars,
            "unicode_normalized": self.unicode_normalized,
            "control_chars_removed": self.control_chars_removed,
            "whitespace_collapsed": self.whitespace_collapsed,
            "newline_runs_collapsed": self.newline_runs_collapsed,
            "url_emails_removed": self.url_emails_removed,
            "header_footer_lines_removed": self.header_footer_lines_removed,
            "page_number_lines_removed": self.page_number_lines_removed,
            "paragraphs_removed": self.paragraphs_removed,
        }


@dataclass
class CleanResult:
    """单段文本清洗结果，含原文到清洗后的字符偏移映射。"""

    text: str
    original_text: str
    offset_map: list[int] = field(default_factory=list)
    stats: CleaningStats = field(default_factory=CleaningStats)

    def map_start(self, offset: int) -> int | None:
        """清洗后起始下标 → 原文起始下标。"""
        if offset < 0 or offset > len(self.text):
            return None
        if offset == len(self.text):
            return len(self.original_text) if self.text else None
        return self.offset_map[offset]

    def map_span(self, start: int, end: int) -> tuple[int, int] | None:
        """清洗后区间 ``[start, end)`` → 原文区间 ``[orig_start, orig_end)``。"""
        if start < 0 or end < start or end > len(self.text):
            return None
        if start == end:
            base = self.map_start(start)
            return None if base is None else (base, base)
        first = self.offset_map[start]
        last = self.offset_map[end - 1]
        return first, last + 1


@dataclass
class CleanedDocument:
    """整篇文档清洗结果。"""

    document: ParsedDocument
    stats: CleaningStats
    paragraph_results: list[CleanResult] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 内部：带偏移映射的字符变换
# ---------------------------------------------------------------------------


def _normalize_newlines(text: str) -> tuple[list[str], list[int], int]:
    chars: list[str] = []
    idx: list[int] = []
    normalized = 0
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if ch == "\r":
            chars.append("\n")
            idx.append(i)
            if i + 1 < length and text[i + 1] == "\n":
                i += 1
            normalized += 1
        else:
            chars.append(ch)
            idx.append(i)
        i += 1
    return chars, idx, normalized


def _nfc_with_map(chars: list[str], idx: list[int]) -> tuple[list[str], list[int], int]:
    out_chars: list[str] = []
    out_idx: list[int] = []
    changed = 0
    i = 0
    length = len(chars)
    while i < length:
        j = i + 1
        while j < length and unicodedata.combining(chars[j]):
            j += 1
        cluster = "".join(chars[i:j])
        normalized = unicodedata.normalize("NFC", cluster)
        if normalized != cluster:
            changed += 1
        for ch in normalized:
            out_chars.append(ch)
            out_idx.append(idx[i])
        i = j
    return out_chars, out_idx, changed


def _filter_controls(chars: list[str], idx: list[int]) -> tuple[list[str], list[int], int]:
    out_chars: list[str] = []
    out_idx: list[int] = []
    removed = 0
    for ch, source in zip(chars, idx, strict=True):
        if ch in _CONTROL_CHARS:
            removed += 1
            continue
        if ch == "\u3000":
            ch = " "
        out_chars.append(ch)
        out_idx.append(source)
    return out_chars, out_idx, removed


def _remove_patterns(chars: list[str], idx: list[int]) -> tuple[list[str], list[int], int]:
    """删除 URL 与邮箱（C6，默认关闭）。"""
    text = "".join(chars)
    drop: set[int] = set()
    for pattern in (_URL_RE, _EMAIL_RE):
        for match in pattern.finditer(text):
            drop.update(range(match.start(), match.end()))
    if not drop:
        return chars, idx, 0
    out_chars = [ch for k, ch in enumerate(chars) if k not in drop]
    out_idx = [source for k, source in enumerate(idx) if k not in drop]
    return out_chars, out_idx, len(drop)


def _collapse_spaces(
    chars: list[str], idx: list[int], *, code: bool
) -> tuple[list[str], list[int], int]:
    """逐行处理水平空白。

    非代码：去除行首缩进与行尾空白，行内连续空格/制表符折叠为单个空格。
    代码：保留缩进与行内空格，仅去除行尾空白。
    """
    out_chars: list[str] = []
    out_idx: list[int] = []
    collapsed = 0
    n = len(chars)
    i = 0
    at_line_start = True
    while i < n:
        ch = chars[i]
        if ch == "\n":
            while out_chars and out_chars[-1] == " ":
                out_chars.pop()
                out_idx.pop()
            out_chars.append("\n")
            out_idx.append(idx[i])
            at_line_start = True
            i += 1
            continue
        if code or ch not in (" ", "\t"):
            out_chars.append(ch)
            out_idx.append(idx[i])
            at_line_start = False
            i += 1
            continue
        # 非代码且当前是空格/制表符：折叠连续空白
        j = i
        while j < n and chars[j] in (" ", "\t"):
            j += 1
        if at_line_start:
            # 行首缩进移除
            collapsed += 1
            i = j
            continue
        if j - i >= 2:
            collapsed += 1
        out_chars.append(" ")
        out_idx.append(idx[i])
        i = j
    return out_chars, out_idx, collapsed


def _collapse_newline_runs(
    chars: list[str], idx: list[int], *, preserve_paragraphs: bool
) -> tuple[list[str], list[int], int]:
    """折叠连续换行：返回 (字符, 下标, 折叠次数)。

    ``preserve_paragraphs=True``：保留一个空行（``\\n\\n``）。
    ``preserve_paragraphs=False``：折叠为单个换行（严格 C3 语义）。
    """
    out_chars: list[str] = []
    out_idx: list[int] = []
    collapsed = 0
    n = len(chars)
    i = 0
    while i < n:
        if chars[i] != "\n":
            out_chars.append(chars[i])
            out_idx.append(idx[i])
            i += 1
            continue
        j = i
        while j < n and chars[j] == "\n":
            j += 1
        run = j - i
        keep = 2 if preserve_paragraphs and run >= 2 else 1
        if run > keep:
            collapsed += 1
        out_chars.extend(["\n"] * keep)
        out_idx.extend([idx[i]] * keep)
        i = j
    return out_chars, out_idx, collapsed


def clean_text(
    text: str,
    *,
    code: bool = False,
    remove_urls: bool = False,
    preserve_paragraphs: bool = True,
) -> CleanResult:
    """清洗单段文本，返回清洗结果及偏移映射。

    Args:
        text: 原始文本。
        code: 是否为代码/公式等保留缩进的块。
        remove_urls: 是否移除 URL 与邮箱（C6，默认关闭）。
        preserve_paragraphs: 保留段落空行（默认 True）。为 False 时连续换行折叠为单个换行。
    """
    stats = CleaningStats(original_chars=len(text))
    if not text:
        return CleanResult(text="", original_text=text, offset_map=[], stats=stats)

    chars, idx, newline_changed = _normalize_newlines(text)
    chars, idx, nfc_changed = _nfc_with_map(chars, idx)
    chars, idx, controls = _filter_controls(chars, idx)
    stats.unicode_normalized = nfc_changed + newline_changed
    stats.control_chars_removed = controls

    chars, idx, spaces = _collapse_spaces(chars, idx, code=code)
    stats.whitespace_collapsed = spaces

    if not code:
        chars, idx, runs_collapsed = _collapse_newline_runs(
            chars, idx, preserve_paragraphs=preserve_paragraphs
        )
        stats.newline_runs_collapsed = runs_collapsed
        if remove_urls:
            chars, idx, removed_urls = _remove_patterns(chars, idx)
            stats.url_emails_removed = removed_urls

    start = 0
    end = len(chars)
    if not code:
        while start < end and chars[start] in (" ", "\t", "\n"):
            start += 1
    while end > start and chars[end - 1] in (" ", "\t", "\n"):
        end -= 1
    cleaned_chars = chars[start:end]
    cleaned_idx = idx[start:end]
    cleaned = "".join(cleaned_chars)
    stats.cleaned_chars = len(cleaned)
    return CleanResult(
        text=cleaned,
        original_text=text,
        offset_map=cleaned_idx,
        stats=stats,
    )


# ---------------------------------------------------------------------------
# 页眉页脚与孤立页码噪声（PDF 解析与整篇清洗共用）
# ---------------------------------------------------------------------------


def is_page_number_line(line: str) -> bool:
    """判断一行是否为孤立页码行（纯数字且长度 ≤ 4）。"""
    stripped = line.strip()
    return stripped.isdigit() and 1 <= len(stripped) <= 4


def _normalize_noise_line(line: str) -> str:
    return " ".join(line.split())


def detect_repeated_page_lines(
    pages_lines: list[list[str]],
    *,
    min_page_share: float = DEFAULT_HEADER_MIN_PAGE_SHARE,
    max_line_len: int = DEFAULT_HEADER_MAX_LINE_LEN,
) -> set[str]:
    """识别跨页重复的页眉页脚行（设计文档 04 §2.3.1 / §2.4 C4）。

    仅统计每页第一条/最后一条非空行；出现页数占比 ≥ ``min_page_share``
    且总页数 ≥ 2 的行才判定为重复噪声。返回规范化后的行文本集合。
    """
    page_count = len(pages_lines)
    if page_count < 2:
        return set()
    counter: dict[str, int] = {}
    for lines in pages_lines:
        non_empty = [line for line in lines if line.strip()]
        if not non_empty:
            continue
        edge_lines = {_normalize_noise_line(non_empty[0]), _normalize_noise_line(non_empty[-1])}
        for key in edge_lines:
            if key and len(key) <= max_line_len:
                counter[key] = counter.get(key, 0) + 1
    threshold = max(2, int(min_page_share * page_count + 0.9999))
    return {key for key, count in counter.items() if count >= threshold}


def strip_page_noise(
    pages_lines: list[list[str]],
    *,
    min_page_share: float = DEFAULT_HEADER_MIN_PAGE_SHARE,
    max_line_len: int = DEFAULT_HEADER_MAX_LINE_LEN,
) -> tuple[list[list[str]], dict[str, Any]]:
    """从每页行列表中移除重复页眉页脚及页首页尾的孤立页码行。"""
    repeated = detect_repeated_page_lines(
        pages_lines, min_page_share=min_page_share, max_line_len=max_line_len
    )
    header_footer_removed = 0
    page_number_removed = 0
    result: list[list[str]] = []
    for lines in pages_lines:
        non_empty_positions = [i for i, line in enumerate(lines) if line.strip()]
        first_pos = non_empty_positions[0] if non_empty_positions else None
        last_pos = non_empty_positions[-1] if non_empty_positions else None
        kept: list[str] = []
        for pos, line in enumerate(lines):
            key = _normalize_noise_line(line)
            if key in repeated:
                header_footer_removed += 1
                continue
            if (
                len(non_empty_positions) > 1
                and pos in (first_pos, last_pos)
                and is_page_number_line(line)
            ):
                page_number_removed += 1
                continue
            kept.append(line)
        result.append(kept)
    info = {
        "repeated_lines": sorted(repeated),
        "header_footer_removed": header_footer_removed,
        "page_number_removed": page_number_removed,
    }
    return result, info


# ---------------------------------------------------------------------------
# 整篇文档清洗
# ---------------------------------------------------------------------------


def _strip_repeated_lines(text: str, repeated: set[str]) -> tuple[str, list[int], int]:
    """删除页眉页脚重复行，返回新文本、新文本下标→原段文本下标映射、删除行数。

    映射为半开区间语义下的字符级对应：新文本每个字符下标都对应原段文本中的
    真实字符下标；连接保留行之间的换行映射到上一保留行尾的原始换行位置。
    未删除任何行时返回原文本与恒等映射。
    """
    kept_contents: list[str] = []
    kept_starts: list[int] = []
    removed = 0
    position = 0
    for raw_line in text.splitlines(keepends=True):
        content = raw_line.rstrip("\r\n")
        if _normalize_noise_line(content) in repeated:
            removed += 1
        else:
            kept_contents.append(content)
            kept_starts.append(position)
        position += len(raw_line)
    if removed == 0:
        return text, list(range(len(text))), 0

    parts: list[str] = []
    mapping: list[int] = []
    for index, (content, start) in enumerate(zip(kept_contents, kept_starts, strict=True)):
        if index:
            parts.append("\n")
            prev_content, prev_start = kept_contents[index - 1], kept_starts[index - 1]
            newline_pos = prev_start + len(prev_content)
            mapping.append(newline_pos if newline_pos < len(text) else max(len(text) - 1, 0))
        parts.append(content)
        mapping.extend(range(start, start + len(content)))
    return "".join(parts), mapping, removed


def clean_paragraph(paragraph: ParsedParagraph, *, remove_urls: bool = False) -> CleanResult:
    """按段落类型清洗单个段落（代码/公式保留缩进）。"""
    if paragraph.kind == "code":
        return clean_text(paragraph.text, code=True, preserve_paragraphs=True)
    return clean_text(
        paragraph.text,
        code=False,
        remove_urls=remove_urls,
        preserve_paragraphs=False,
    )


def clean_document(
    document: ParsedDocument,
    *,
    remove_urls: bool = False,
    remove_repeated_noise: bool = True,
    remove_page_numbers: bool = True,
) -> CleanedDocument:
    """清洗整篇解析结果，返回新的 ParsedDocument 与偏移映射。

    不修改入参对象。编号会重新按清洗后剩余段落分配；可通过
    ``paragraph_results`` 追溯每段的原文偏移映射。
    """
    total = CleaningStats()
    paragraphs = [replace(p, extra=dict(p.extra)) for p in document.paragraphs]
    original_texts = [p.text for p in document.paragraphs]
    # 去页眉页脚后，段内文本坐标变化；记录 段索引→(原段落文本, 新文本下标→原文下标)，
    # 在字符清洗后把偏移映射组合回"清洗前段落原文"坐标，保证 paragraph_results 可追溯。
    stripped_sources: dict[int, tuple[str, list[int]]] = {}

    if remove_repeated_noise or remove_page_numbers:
        page_to_indices: dict[int | None, list[int]] = {}
        for i, paragraph in enumerate(paragraphs):
            page_to_indices.setdefault(paragraph.page, []).append(i)
        ordered_pages = [page for page in page_to_indices if page is not None]
        if remove_repeated_noise and len(ordered_pages) > 1:
            pages_lines: list[list[str]] = []
            for page in ordered_pages:
                lines: list[str] = []
                for i in page_to_indices[page]:
                    lines.extend(paragraphs[i].text.splitlines())
                pages_lines.append(lines)
            repeated = detect_repeated_page_lines(pages_lines)
            if repeated:
                for page in ordered_pages:
                    for i in page_to_indices[page]:
                        source_text = paragraphs[i].text
                        stripped, mapping, removed = _strip_repeated_lines(source_text, repeated)
                        if removed == 0:
                            continue
                        total.header_footer_lines_removed += removed
                        stripped_sources[i] = (source_text, mapping)
                        paragraphs[i] = replace(paragraphs[i], text=stripped)
        if remove_page_numbers:
            for page in ordered_pages:
                non_empty = [i for i in page_to_indices[page] if paragraphs[i].text.strip()]
                if len(non_empty) <= 1:
                    continue
                for i in (non_empty[0], non_empty[-1]):
                    if is_page_number_line(paragraphs[i].text):
                        stripped_sources[i] = (original_texts[i], [])
                        paragraphs[i] = replace(paragraphs[i], text="")
                        total.page_number_lines_removed += 1

    cleaned_paragraphs: list[ParsedParagraph] = []
    results: list[CleanResult] = []
    for index, paragraph in enumerate(paragraphs):
        result = clean_paragraph(paragraph, remove_urls=remove_urls)
        stripped_source = stripped_sources.get(index)
        if stripped_source is not None:
            source_text, source_map = stripped_source
            result = replace(
                result,
                original_text=source_text,
                offset_map=[source_map[offset] for offset in result.offset_map],
            )
        stats = result.stats
        total.original_chars += stats.original_chars
        total.cleaned_chars += stats.cleaned_chars
        total.unicode_normalized += stats.unicode_normalized
        total.control_chars_removed += stats.control_chars_removed
        total.whitespace_collapsed += stats.whitespace_collapsed
        total.newline_runs_collapsed += stats.newline_runs_collapsed
        total.url_emails_removed += stats.url_emails_removed
        results.append(result)
        if not result.text:
            total.paragraphs_removed += 1
            continue
        cleaned_paragraphs.append(replace(paragraph, text=result.text))

    finalize_paragraphs(cleaned_paragraphs)
    new_document = ParsedDocument(
        file_type=document.file_type,
        file_name=document.file_name,
        paragraphs=cleaned_paragraphs,
        metadata=dict(document.metadata),
        warnings=list(document.warnings),
        status=document.status,
    )
    new_document.metadata["cleaning"] = total.to_dict()
    return CleanedDocument(document=new_document, stats=total, paragraph_results=results)
