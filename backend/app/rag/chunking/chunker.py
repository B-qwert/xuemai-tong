"""父子文本块切分器（对应设计文档 04 §2.5、03 §6.4）。

参数单位均为**字符数**（不是模型 token 数）。切分算法：
1. 按 ``section`` 变化把段落分组成"段组"（章节边界不跨越）。
2. 段组内贪心累积段落到父块目标长度 ``parent_size``（1600 字符）。
   - 代码/表格段落作为原子单元单独成父块，不拆分（允许超长）。
   - 普通超长段落按句子边界拆成多个段落再累积。
3. 每个父块内部按 ``chunk_size``（400）切子块，重叠 ``chunk_overlap``（80）；
   优先在句子边界（可延伸至 ``max_chunk_size`` 600）断开，无合适边界时按字符硬切。
   - 小于 ``min_chunk_size``（80）的尾块在不超过硬上限时并入前一块。
4. 子块记录 ``parent_id``、父块内相对偏移与清洗后全文绝对偏移。
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from app.parsers.base import ParsedDocument, ParsedParagraph

logger = logging.getLogger(__name__)

#: 初始参数（设计文档 04 §2.5.3）
DEFAULT_PARENT_CHUNK_SIZE = 1600
DEFAULT_PARENT_CHUNK_OVERLAP = 0
DEFAULT_CHUNK_SIZE = 400
DEFAULT_CHUNK_OVERLAP = 80
DEFAULT_MIN_CHUNK_SIZE = 80
DEFAULT_MAX_CHUNK_SIZE = 600

CHUNKER_VERSION = "chunker-v1"

#: 句子边界字符（设计文档：`。！？；\n.!?;`）
SENTENCE_BOUNDARIES = frozenset("。！？；\n.!?;")
#: 句子边界后可能紧跟的收尾引号/括号，与句子一起保留
TRAILING_CHARS = frozenset("”’」』）)]}\"'")

ChunkType = Literal["parent", "child"]
ATOMIC_KINDS = ("code", "table")

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？；.!?;\n])")


@dataclass(frozen=True)
class ChunkConfig:
    """切分参数（全部为字符数）。"""

    parent_chunk_size: int = DEFAULT_PARENT_CHUNK_SIZE
    parent_chunk_overlap: int = DEFAULT_PARENT_CHUNK_OVERLAP
    chunk_size: int = DEFAULT_CHUNK_SIZE
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP
    min_chunk_size: int = DEFAULT_MIN_CHUNK_SIZE
    max_chunk_size: int = DEFAULT_MAX_CHUNK_SIZE

    def validate(self) -> None:
        """校验参数合法性。"""
        if self.parent_chunk_size <= 0:
            raise ValueError("parent_chunk_size 必须大于 0")
        if self.chunk_size <= 0:
            raise ValueError("chunk_size 必须大于 0")
        if self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap 必须满足 0 <= overlap < chunk_size")
        if self.min_chunk_size < 0:
            raise ValueError("min_chunk_size 不能为负")
        if self.max_chunk_size < self.chunk_size:
            raise ValueError("max_chunk_size 不能小于 chunk_size")
        if self.parent_chunk_overlap != 0:
            raise ValueError("当前设计 parent_chunk_overlap 必须为 0")


@dataclass
class Chunk:
    """切分后的单个文本块。"""

    chunk_id: str
    chunk_type: ChunkType
    chunk_index: int
    content: str
    char_count: int
    parent_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    para_start: int | None = None
    para_end: int | None = None
    section_path: str | None = None
    content_hash: str = ""
    char_offset_start: int | None = None
    char_offset_end: int | None = None
    relative_char_offset_start: int | None = None
    relative_char_offset_end: int | None = None
    chunk_kind: str = "text"

    def to_dict(self) -> dict[str, object]:
        """转为普通字典（不含数据库对象）。"""
        return {
            "chunk_id": self.chunk_id,
            "chunk_type": self.chunk_type,
            "chunk_index": self.chunk_index,
            "content": self.content,
            "char_count": self.char_count,
            "parent_id": self.parent_id,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "para_start": self.para_start,
            "para_end": self.para_end,
            "section_path": self.section_path,
            "content_hash": self.content_hash,
            "char_offset_start": self.char_offset_start,
            "char_offset_end": self.char_offset_end,
            "relative_char_offset_start": self.relative_char_offset_start,
            "relative_char_offset_end": self.relative_char_offset_end,
            "chunk_kind": self.chunk_kind,
        }


@dataclass
class ChunkResult:
    """切分结果：父块与子块列表。"""

    parents: list[Chunk] = field(default_factory=list)
    children: list[Chunk] = field(default_factory=list)

    def child_of(self, parent_id: str) -> list[Chunk]:
        """返回某父块的全部子块。"""
        return [child for child in self.children if child.parent_id == parent_id]


def make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str:
    """确定性 chunk_id：``{version_id}_{chunk_index:05d}_{chunk_type}``。

    ``version_id`` 使用完整值（不再截断为前 8 位），避免不同版本 ID 前 8 位相同
    时产生块 ID 碰撞。不含时间戳、随机数、模型名或块文本内容；相同三元组永远
    得到相同结果。
    """
    if not version_id:
        raise ValueError("version_id 不能为空")
    if chunk_index < 0:
        raise ValueError("chunk_index 不能为负")
    if chunk_type not in ("parent", "child"):
        raise ValueError("chunk_type 必须为 'parent' 或 'child'")
    return f"{version_id}_{chunk_index:05d}_{chunk_type}"


def make_vector_id(chunk_id: str) -> str:
    """Chroma 向量 ID 与 chunk_id 完全一致。"""
    return chunk_id


def content_hash(content: str) -> str:
    """内容哈希：sha256(content)[:16]（设计文档 04 §2.6）。"""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def _split_sentences(text: str) -> list[str]:
    """按句子边界切分文本，保留句末标点；空字符串返回空列表。"""
    raw_parts = [part for part in _SENTENCE_SPLIT_RE.split(text) if part]
    merged: list[str] = []
    for part in raw_parts:
        if (merged and part and part[0] in TRAILING_CHARS) or (
            merged
            and merged[-1]
            and merged[-1][-1] in SENTENCE_BOUNDARIES
            and part[0] in SENTENCE_BOUNDARIES
        ):
            merged[-1] += part
        else:
            merged.append(part)
    return merged


def _split_long_paragraph(
    paragraph: ParsedParagraph,
    *,
    max_size: int,
) -> list[ParsedParagraph]:
    """把超过 max_size 的普通段落按句子边界拆成多段（代码/表格不拆）。"""
    if paragraph.kind in ATOMIC_KINDS:
        return [paragraph]
    text = paragraph.text
    if len(text) <= max_size:
        return [paragraph]

    pieces: list[str] = []
    current = ""
    for sentence in _split_sentences(text):
        if len(sentence) > max_size:
            if current:
                pieces.append(current)
                current = ""
            for i in range(0, len(sentence), max_size):
                pieces.append(sentence[i : i + max_size])
            continue
        if current and len(current) + len(sentence) > max_size:
            pieces.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        pieces.append(current)
    if not pieces:
        pieces = [text]

    result: list[ParsedParagraph] = []
    search_from = 0
    for piece in pieces:
        if not piece.strip():
            continue
        # 拆分后的子段保留其在原段落文本中的位置，供子块绝对偏移换算使用。
        found = text.find(piece, search_from)
        piece_start: int | None = found if found >= 0 else None
        if piece_start is not None:
            search_from = piece_start + len(piece)
        base_start = paragraph.char_offset_start
        child_start = (
            base_start + piece_start if base_start is not None and piece_start is not None else None
        )
        child_end = child_start + len(piece) if child_start is not None else None
        result.append(
            ParsedParagraph(
                text=piece,
                para_index=paragraph.para_index,
                page=paragraph.page,
                section=paragraph.section,
                kind=paragraph.kind,
                level=paragraph.level,
                line_start=paragraph.line_start,
                line_end=paragraph.line_end,
                char_offset_start=child_start,
                char_offset_end=child_end,
                table_index=paragraph.table_index,
                row_index=paragraph.row_index,
                cell_index=paragraph.cell_index,
                extra=dict(paragraph.extra),
            )
        )
    return result


@dataclass
class _ParentGroup:
    section: str | None
    paragraphs: list[ParsedParagraph]
    content: str = ""
    paragraph_spans: list[tuple[int, int, ParsedParagraph]] = field(default_factory=list)
    absolute_start: int | None = None
    absolute_end: int | None = None
    offsets_complete: bool = False


def _new_parent(
    paragraphs: list[ParsedParagraph],
    document_text: str | None = None,
) -> _ParentGroup:
    group = _ParentGroup(section=paragraphs[0].section, paragraphs=list(paragraphs))
    first = group.paragraphs[0]
    last = group.paragraphs[-1]
    spans: list[tuple[int, int, ParsedParagraph]] = []
    offsets_complete = all(
        p.char_offset_start is not None and p.char_offset_end is not None for p in group.paragraphs
    )
    use_document_slice = (
        document_text is not None
        and offsets_complete
        and first.char_offset_start is not None
        and last.char_offset_end is not None
        and first.char_offset_start <= last.char_offset_end <= len(document_text)
        and all(
            document_text[p.char_offset_start : p.char_offset_end] == p.text
            for p in group.paragraphs
        )
    )
    if use_document_slice:
        # 父块文本直接取清洗后全文的片段：段落之间被跳过的空段落/空隙会原样保留，
        # 保证 `document.text[absolute_start:absolute_end] == parent.content`，
        # 子块的绝对偏移也就能直接由 `absolute_start + relative_offset` 得到。
        assert first.char_offset_start is not None
        assert last.char_offset_end is not None
        group.absolute_start = first.char_offset_start
        group.absolute_end = last.char_offset_end
        group.content = document_text[first.char_offset_start : last.char_offset_end]
        for paragraph in group.paragraphs:
            assert paragraph.char_offset_start is not None
            assert paragraph.char_offset_end is not None
            spans.append(
                (
                    paragraph.char_offset_start - first.char_offset_start,
                    paragraph.char_offset_end - first.char_offset_start,
                    paragraph,
                )
            )
        group.offsets_complete = True
    else:
        group.content = "\n\n".join(p.text for p in group.paragraphs)
        offset = 0
        for paragraph in group.paragraphs:
            spans.append((offset, offset + len(paragraph.text), paragraph))
            offset += len(paragraph.text) + 2
        group.absolute_start = first.char_offset_start
        group.absolute_end = (
            last.char_offset_end if offsets_complete and last.char_offset_end is not None else None
        )
    group.paragraph_spans = spans
    return group


def _build_parents(
    paragraphs: list[ParsedParagraph],
    config: ChunkConfig,
    *,
    document_text: str | None = None,
) -> list[_ParentGroup]:
    """按章节分组并把段落贪心累积成父块。"""
    # 1) 按 section 分组（相邻同 section 为一组）
    groups: list[list[ParsedParagraph]] = []
    current_group: list[ParsedParagraph] = []
    current_section: str | None = None
    for paragraph in paragraphs:
        if not paragraph.text.strip():
            continue
        if current_group and paragraph.section != current_section:
            groups.append(current_group)
            current_group = []
        current_section = paragraph.section
        current_group.append(paragraph)
    if current_group:
        groups.append(current_group)

    # 2) 每组内累积父块；原子段落单独成父块
    parents: list[_ParentGroup] = []
    for group in groups:
        current: list[ParsedParagraph] = []
        current_len = 0
        for paragraph in group:
            expanded = _split_long_paragraph(paragraph, max_size=config.parent_chunk_size)
            for item in expanded:
                if item.kind in ATOMIC_KINDS:
                    if current:
                        parents.append(_new_parent(current, document_text))
                        current = []
                        current_len = 0
                    parents.append(_new_parent([item], document_text))
                    continue
                if not current:
                    current = [item]
                    current_len = len(item.text)
                elif current_len + 2 + len(item.text) <= config.parent_chunk_size:
                    current.append(item)
                    current_len += 2 + len(item.text)
                else:
                    parents.append(_new_parent(current, document_text))
                    current = [item]
                    current_len = len(item.text)
        if current:
            parents.append(_new_parent(current, document_text))
    return parents


def _choose_break(
    text: str,
    start: int,
    *,
    chunk_size: int,
    max_size: int,
    min_size: int,
) -> int:
    """选择子块结束位置。

    优先在 ``[start + min_size, start + chunk_size]`` 内找最靠右的句子边界；
    其次在 ``(start + chunk_size, start + max_size]`` 内找第一个句子边界；
    都没有则硬切在 ``min(start + chunk_size, len(text))``。
    """
    length = len(text)
    ideal_end = min(start + chunk_size, length)
    max_end = min(start + max_size, length)
    if ideal_end >= length:
        return length
    lower = min(start + max(1, min(min_size, chunk_size)), ideal_end)
    for pos in range(ideal_end, lower - 1, -1):
        if text[pos - 1] in SENTENCE_BOUNDARIES:
            return pos
    for pos in range(ideal_end + 1, max_end + 1):
        if text[pos - 1] in SENTENCE_BOUNDARIES:
            return pos
    return ideal_end


def _split_children(
    parent: _ParentGroup,
    *,
    parent_id: str,
    config: ChunkConfig,
) -> list[Chunk]:
    """把父块内部切分成子块（不跨父块边界）。"""
    text = parent.content
    if not text.strip():
        return []

    # 代码/表格父块：整体作为单个子块，不切断
    if len(parent.paragraphs) == 1 and parent.paragraphs[0].kind in ATOMIC_KINDS:
        kind = parent.paragraphs[0].kind
        return [
            Chunk(
                chunk_id="",
                chunk_type="child",
                chunk_index=0,
                content=text,
                char_count=len(text),
                parent_id=parent_id,
                content_hash=content_hash(text),
                relative_char_offset_start=0,
                relative_char_offset_end=len(text),
                chunk_kind=kind,
            )
        ]

    children: list[Chunk] = []
    start = 0
    length = len(text)
    while start < length:
        end = _choose_break(
            text,
            start,
            chunk_size=config.chunk_size,
            max_size=config.max_chunk_size,
            min_size=config.min_chunk_size,
        )
        if end <= start:
            end = min(start + config.chunk_size, length)
        piece = text[start:end]
        if piece.strip():
            children.append(
                Chunk(
                    chunk_id="",
                    chunk_type="child",
                    chunk_index=len(children),
                    content=piece,
                    char_count=len(piece),
                    parent_id=parent_id,
                    content_hash=content_hash(piece),
                    relative_char_offset_start=start,
                    relative_char_offset_end=end,
                    chunk_kind=parent.paragraphs[0].kind if len(parent.paragraphs) == 1 else "text",
                )
            )
        if end >= length:
            break
        next_start = end - config.chunk_overlap
        if next_start <= start:
            next_start = end
        start = next_start

    # 小于 min_chunk_size 的尾块并入前一块（合并后不超过 max_chunk_size）
    if len(children) > 1:
        last = children[-1]
        prev = children[-2]
        if last.char_count < config.min_chunk_size:
            prev_start = prev.relative_char_offset_start or 0
            merged_end = last.relative_char_offset_end or (prev.relative_char_offset_end or 0)
            merged_text = text[prev_start:merged_end]
            if len(merged_text) <= config.max_chunk_size:
                prev.content = merged_text
                prev.char_count = len(merged_text)
                prev.content_hash = content_hash(merged_text)
                prev.relative_char_offset_end = merged_end
                children.pop()
    return children


def chunk_document(
    document: ParsedDocument,
    *,
    version_id: str,
    config: ChunkConfig | None = None,
) -> ChunkResult:
    """对解析文档进行父子切分。

    Args:
        document: 解析结果（通常是清洗后的 ``ParsedDocument``）。
        version_id: 版本 ID（完整值参与 chunk_id 生成与归属）。
        config: 切分配置，默认 04 §2.5.3 初始参数。
    """
    cfg = config or ChunkConfig()
    cfg.validate()
    if not version_id:
        raise ValueError("version_id 不能为空")
    if not document.paragraphs:
        return ChunkResult()

    parent_groups = _build_parents(document.paragraphs, cfg, document_text=document.text)
    if not parent_groups:
        return ChunkResult()

    parents: list[Chunk] = []
    children_all: list[Chunk] = []
    global_index = 0
    for group in parent_groups:
        pages = [p.page for p in group.paragraphs if p.page is not None]
        paras = [p.para_index for p in group.paragraphs]
        parent_id = make_chunk_id(version_id, global_index, "parent")
        parent_kind = group.paragraphs[0].kind if len(group.paragraphs) == 1 else "text"
        parents.append(
            Chunk(
                chunk_id=parent_id,
                chunk_type="parent",
                chunk_index=global_index,
                content=group.content,
                char_count=len(group.content),
                parent_id=None,
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
                para_start=min(paras),
                para_end=max(paras),
                section_path=group.section,
                content_hash=content_hash(group.content),
                char_offset_start=group.absolute_start,
                char_offset_end=group.absolute_end,
                chunk_kind=parent_kind,
            )
        )
        global_index += 1

        local_children = _split_children(group, parent_id=parent_id, config=cfg)
        for local in local_children:
            rel_start = local.relative_char_offset_start or 0
            rel_end = local.relative_char_offset_end or len(group.content)
            pages_in_chunk: list[int] = []
            paras_in_chunk: list[int] = []
            for span_start, span_end, paragraph in group.paragraph_spans:
                if span_end <= rel_start or span_start >= rel_end:
                    continue
                if paragraph.page is not None:
                    pages_in_chunk.append(paragraph.page)
                paras_in_chunk.append(paragraph.para_index)
            absolute_start = (
                group.absolute_start + rel_start
                if group.offsets_complete and group.absolute_start is not None
                else None
            )
            absolute_end = (
                group.absolute_start + rel_end
                if group.offsets_complete and group.absolute_start is not None
                else None
            )
            children_all.append(
                Chunk(
                    chunk_id=make_chunk_id(version_id, global_index, "child"),
                    chunk_type="child",
                    chunk_index=global_index,
                    content=local.content,
                    char_count=local.char_count,
                    parent_id=parent_id,
                    page_start=min(pages_in_chunk) if pages_in_chunk else None,
                    page_end=max(pages_in_chunk) if pages_in_chunk else None,
                    para_start=min(paras_in_chunk) if paras_in_chunk else None,
                    para_end=max(paras_in_chunk) if paras_in_chunk else None,
                    section_path=group.section,
                    content_hash=local.content_hash,
                    char_offset_start=absolute_start,
                    char_offset_end=absolute_end,
                    relative_char_offset_start=rel_start,
                    relative_char_offset_end=rel_end,
                    chunk_kind=local.chunk_kind,
                )
            )
            global_index += 1
    return ChunkResult(parents=parents, children=children_all)
