"""从已解析的源文件还原章节、知识单元、题目位置与可定位图片。

本模块是确定性的预处理层（不调用模型）：

- 使用现有解析器（PDF/DOCX/MD/TXT）重新读取**原始文件字节**，保留段落顺序与页码；
- 识别原题/例题/练习，并记录它前面紧邻的知识单元（`after_source_id`）；
- 题目题干与自带答案随源保留，模型只负责生成解答；
- 图片只接受能可靠定位的位图：PDF 按页、DOCX 按相邻段落文本、MD 内嵌 data URI；
  无法可靠定位或格式不支持时，不编造图片，只记录“未提取”提示。
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.parsers.base import ParseError
from app.parsers.registry import parse_bytes
from app.services.study_site.errors import StudySiteSourceEmptyError

logger = logging.getLogger(__name__)

_IMAGE_EXT: dict[str, tuple[str, str]] = {
    "image/png": ("png", "png"),
    "image/jpeg": ("jpg", "jpg"),
    "image/gif": ("gif", "gif"),
    "image/webp": ("webp", "webp"),
}

_EXERCISE_HEADING_RE = re.compile(
    r"^(?:第?\s*[0-9一二三四五六七八九十]+\s*[章节部分]?\s*[、.．:：]?\s*)?"
    r"(?:随堂练习|巩固练习|课后练习|课后习题|练习题?|习题课?|例题|思考题|自测题|作业题?|练习与思考)"
)
_ANSWER_HEADING_RE = re.compile(r"^(?:参考答案|习题答案|答案与解析|答案|解析|解答)\s*[：:]?$")
_EXERCISE_LABEL_RE = re.compile(
    r"^[\s>*_#]*[【\[（(]?\s*(例题?|习题|练习|题目|思考题|自测题)\s*"
    r"([0-9一二三四五六七八九十百]+)?\s*[】\]）)]?\s*"
)
_NUMBERED_QUESTION_RE = re.compile(
    r"^\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[.、．)）]\s*"
    r"(?:已知|求|计算|证明|判断|下列|若|设|选择|简答|简述|讨论|分析|说明|某|一个|为什么|如何|试)"
)
_OBJECTIVE_START_RE = re.compile(
    r"^(?:已知|求|计算|证明|判断|下列|若|设|选择|简答|简述|讨论|分析|说明|某|一个|"
    r"为什么|如何|怎样|什么|是否|哪|试述|比较|解释|思考)"
)
_OPTION_MARK_RE = re.compile(r"(?:(?<=^)|(?<=[\s；;]))([A-FＡ-Ｆ])\s*[.、．:：)）]\s*")
_ANSWER_PREFIX_RE = re.compile(
    r"^\s*(?:[*_]{0,2})\s*(?:【\s*(?:参考)?答案\s*】\s*[:：]?|(?:参考)?答案|解析|解答|解题过程|答|解)\s*[:：]",
    re.MULTILINE,
)
_INSTRUCTION_START_RE = re.compile(
    r"^(?:以下|下列|请(?:完成|回答|阅读|写出|简述|说明|判断)|完成|回答|阅读|本练习|本部分|练习说明|说明)"
)
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
_HEADING_MD_RE = re.compile(r"^#{1,6}\s+")


def sniff_image(data: bytes) -> str | None:
    """按魔数识别允许的位图类型（仅 PNG/JPEG/GIF/WebP，不接受 SVG/HTML）。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class SourceUnit:
    """一个按原顺序保留的知识单元（段落/列表/表格/代码/引用）。"""

    id: str
    kind: str
    text: str
    page: int | None
    para_index: int


@dataclass(frozen=True)
class SourceImage:
    """已可靠定位并提取的源图片。"""

    id: str
    asset_path: str
    media_type: str
    data: bytes
    sha256: str
    caption: str
    source_unit_id: str
    section_id: str
    page: int | None


@dataclass(frozen=True)
class SourceQuestion:
    """原资料题目：题干、选项、原答案与所在位置。"""

    id: str
    number: int
    section_id: str
    stem: str
    options: tuple[str, ...]
    original_text: str
    source_answer: str | None
    after_source_id: str | None
    source_unit_ids: tuple[str, ...]
    page: int | None
    placement_note: str | None = None


@dataclass
class SourceSection:
    """章节：知识单元 + 原位置题目 + 图片 + 未提取提示。"""

    index: int
    id: str
    title: str
    intro: str = ""
    units: list[SourceUnit] = field(default_factory=list)
    questions: list[SourceQuestion] = field(default_factory=list)
    images: list[SourceImage] = field(default_factory=list)
    missing_image_note: str | None = None

    @property
    def page_start(self) -> int | None:
        pages = [unit.page for unit in self.units if unit.page is not None]
        return min(pages) if pages else None

    @property
    def page_end(self) -> int | None:
        pages = [unit.page for unit in self.units if unit.page is not None]
        return max(pages) if pages else None

    def source_label(self) -> str:
        """轻量来源标签（章节/页码/源块）。"""
        if self.page_start is None:
            return "原资料章节"
        if self.page_end and self.page_end != self.page_start:
            return f"原资料第 {self.page_start}–{self.page_end} 页"
        return f"原资料第 {self.page_start} 页"


@dataclass
class SourceBundle:
    """一份资料的完整源结构。"""

    title: str
    source_name: str
    sections: list[SourceSection]
    images: list[SourceImage] = field(default_factory=list)

    def knowledge_units(self) -> list[SourceUnit]:
        return [unit for section in self.sections for unit in section.units]

    def questions(self) -> list[SourceQuestion]:
        return [question for section in self.sections for question in section.questions]

    def section_for_unit(self, unit_id: str) -> SourceSection | None:
        for section in self.sections:
            if any(unit.id == unit_id for unit in section.units):
                return section
        return None


@dataclass(frozen=True)
class _RawParagraph:
    index: int
    kind: str
    text: str
    page: int | None
    level: int | None
    question_hint: bool = False


@dataclass(frozen=True)
class _RawImage:
    data: bytes | None
    page: int | None = None
    para_index: int | None = None
    anchor_text: str = ""
    neighbor_texts: tuple[str, ...] = ()
    caption: str = ""
    note_para_index: int | None = None
    error: str | None = None


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _clean_heading(text: str) -> str:
    return _HEADING_MD_RE.sub("", text.strip()).strip().strip("*_ ")


def _strip_md_images(text: str) -> str:
    return _MD_IMAGE_RE.sub("", text).strip()


def _as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _load_paragraphs(
    data: bytes, file_name: str, *, question_hints: set[str] | None = None
) -> list[_RawParagraph]:
    """用现有解析器解析原始字节；把扫描件/空文件等转成可读中文错误。"""
    try:
        parsed = parse_bytes(data, file_name)
    except ParseError as exc:
        code = getattr(exc, "code", "PARSE_FAILED")
        if code in {
            "PARSE_NO_TEXT_LAYER",
            "EMPTY_FILE",
            "BINARY_CONTENT",
            "PARSE_ENCODING_ERROR",
            "PARSE_FORMAT_MISMATCH",
        }:
            raise StudySiteSourceEmptyError(
                "未检测到可提取的文字（可能是扫描件或空文件），本期不支持 OCR，无法生成学习网页",
                details={"reason": code},
            ) from exc
        raise StudySiteSourceEmptyError(
            f"无法读取源文件的文字内容：{exc.message}", details={"reason": code}
        ) from exc
    except Exception as exc:  # 解析器内部异常不得泄漏路径/堆栈到响应
        logger.warning("学习网页源解析失败：%s", type(exc).__name__)
        raise StudySiteSourceEmptyError("无法解析源文件的文字内容") from exc

    paragraphs: list[_RawParagraph] = []
    for index, paragraph in enumerate(parsed.paragraphs):
        text = str(getattr(paragraph, "text", "") or "").strip()
        if not text:
            continue
        kind = str(getattr(paragraph, "kind", None) or "text")
        page = _as_int(getattr(paragraph, "page", None))
        level = _as_int(getattr(paragraph, "level", None))
        hint = kind == "list" and _normalize_text(text) in (question_hints or set())
        paragraphs.append(
            _RawParagraph(
                index=index, kind=kind, text=text, page=page, level=level, question_hint=hint
            )
        )
    if not any(_strip_md_images(p.text) for p in paragraphs if p.kind != "heading"):
        raise StudySiteSourceEmptyError(
            "未检测到可提取的正文文字（可能是扫描件），本期不支持 OCR，无法生成学习网页"
        )
    return paragraphs


def _decode_markdown(data: bytes) -> str:
    """尽力解码 MD 原文（仅用于图片/有序题号等原始 Markdown 线索）。"""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def _markdown_blocks(raw_text: str) -> list[str]:
    """按空行切分 Markdown 块，先去掉围栏代码块，避免把示例代码当图片/题目。"""
    without_code = re.sub(r"```.*?```|~~~.*?~~~", "\n\n", raw_text, flags=re.DOTALL)
    return [block.strip() for block in re.split(r"\n\s*\n", without_code) if block.strip()]


def _markdown_question_hints(raw_text: str) -> set[str]:
    """从原始 MD 有序列表识别“1. 求/证明/判断…”题号线索。

    现有 Markdown 解析器会去掉列表序号（text 只剩“求极限…”），因此需要原始
    Markdown 线索把有序列表项与普通要点列表区分开。
    """
    hints: set[str] = set()
    without_code = re.sub(r"```.*?```|~~~.*?~~~", "", raw_text, flags=re.DOTALL)
    for line in without_code.splitlines():
        match = re.match(r"^\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[.、．)）]\s+(.+)$", line)
        if not match:
            continue
        rest = _strip_md_images(match.group(1)).strip()
        if not rest:
            continue
        if _OBJECTIVE_START_RE.match(rest) or "？" in rest or "?" in rest:
            hints.add(_normalize_text(rest))
    return hints


def _scan_markdown_images(raw_text: str) -> tuple[list[_RawImage], set[str]]:
    """从原始 MD 扫描图片（现有解析器只保留 alt 文本，会丢失图片地址）。

    - 内嵌 data URI 位图：解码并保留字节，锚定到所在块或相邻正文块的文本；
    - 外链/相对路径图片或无效 data URI：只能标“未提取”，绝不编造；
    - 仅含图片的块：其 alt 会被现有解析器当作一个普通段落，返回给调用方过滤掉。
    """
    candidates: list[_RawImage] = []
    image_only_alts: set[str] = set()
    max_bytes = settings.STUDY_SITE_MAX_ASSET_BYTES
    blocks = _markdown_blocks(raw_text)
    cleaned_blocks = [_normalize_text(_strip_md_images(block)) for block in blocks]
    for block_index, block in enumerate(blocks):
        matches = list(_MD_IMAGE_RE.finditer(block))
        if not matches:
            continue
        cleaned = cleaned_blocks[block_index]
        before = [text for text in reversed(cleaned_blocks[:block_index]) if text][:2]
        after = [text for text in cleaned_blocks[block_index + 1 :] if text][:2]
        neighbors = tuple(before + after)
        if not cleaned:
            image_only_alts.update(
                match.group(1).strip() for match in matches if match.group(1).strip()
            )
        for match in matches:
            alt = match.group(1).strip()
            target = match.group(2).strip()
            data_uri = re.match(r"^data:(image/(?:png|jpeg|gif|webp));base64,(.+)$", target, re.I)
            raw: bytes | None = None
            error: str | None = "unsupported_or_external"
            if data_uri:
                try:
                    decoded = base64.b64decode(data_uri.group(2), validate=True)
                except (binascii.Error, ValueError):
                    decoded = None
                if (
                    decoded is not None
                    and 256 <= len(decoded) <= max_bytes
                    and sniff_image(decoded) is not None
                ):
                    raw = decoded
                    error = None
            candidates.append(
                _RawImage(
                    data=raw,
                    anchor_text=cleaned,
                    neighbor_texts=neighbors,
                    caption=alt or "原资料插图（图内文字未 OCR）",
                    error=error,
                )
            )
    return candidates, image_only_alts


def _extract_docx_inline_images(
    data: bytes,
) -> list[tuple[Any, str, tuple[str, ...]]]:
    """返回 python-docx 中含内联图片的段落 (paragraph, text, neighbor_texts)。"""
    try:
        from docx import Document
        from docx.text.paragraph import Paragraph
    except Exception:  # pragma: no cover - 依赖缺失时按未提取处理
        return []
    try:
        document = Document(BytesIO(data))
    except Exception:
        return []
    paragraphs = list(document.paragraphs)
    non_empty = [(i, _normalize_text(p.text)) for i, p in enumerate(paragraphs) if p.text.strip()]
    result: list[tuple[Any, str, tuple[str, ...]]] = []
    seen_parts: set[str] = set()

    def _has_blip(p: Any) -> list[str]:
        try:
            return list(p._p.xpath(".//a:blip/@r:embed"))
        except Exception:
            return []

    def _neighbors(index: int) -> tuple[str, ...]:
        before = next((text for i, text in reversed(non_empty) if i < index), "")
        after = next((text for i, text in non_empty if i > index), "")
        return tuple(item for item in (before, after) if item)

    for index, paragraph in enumerate(paragraphs):
        rids = _has_blip(paragraph)
        if not rids:
            continue
        text = _normalize_text(paragraph.text)
        result.append((paragraph, text, _neighbors(index)))
        seen_parts.update(str(rid) for rid in rids)

    # 表格单元格中的内联图片同样尝试提取（以单元格文字作为锚点）。
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    rids = _has_blip(paragraph)
                    if not rids:
                        continue
                    text = _normalize_text(paragraph.text)
                    if text:
                        result.append((paragraph, text, ()))
                    else:
                        result.append((paragraph, "", ()))

    # 图片全部在页眉/文本框等非内联位置时无法可靠定位，仅由调用方记录未提取。
    del Paragraph, seen_parts
    return result


def _read_docx_images(data: bytes) -> tuple[list[_RawImage], set[int]]:
    """DOCX：只为能取得字节的内联图片建立候选；定位在后续按文本匹配。"""
    if not data.startswith(b"PK\x03\x04"):
        return [], set()
    candidates: list[_RawImage] = []
    missing_para: set[int] = set()
    max_bytes = settings.STUDY_SITE_MAX_ASSET_BYTES
    processed: set[int] = set()
    try:
        from docx import Document
    except Exception:  # pragma: no cover
        return [], set()
    try:
        document = Document(BytesIO(data))
        items = _extract_docx_inline_images(data)
        for paragraph, text, neighbors in items:
            pkey = id(paragraph._p)
            rids = list(paragraph._p.xpath(".//a:blip/@r:embed"))
            if pkey in processed:
                continue
            processed.add(pkey)
            for rid in rids:
                try:
                    blob = document.part.related_parts[rid].blob
                except Exception:
                    missing_para.add(0)
                    continue
                if len(blob) < 256 or len(blob) > max_bytes or sniff_image(blob) is None:
                    missing_para.add(0)
                    continue
                candidates.append(
                    _RawImage(
                        data=blob,
                        anchor_text=text,
                        neighbor_texts=neighbors,
                        caption="原资料插图（图内文字未 OCR）",
                    )
                )
        # 资源包里有图片但没有可用的内联锚点 → 只能标“未提取”。
        try:
            media = [
                name
                for name in document.part.package.parts
                if getattr(name, "content_type", "").startswith("image/")
                and "media" in str(getattr(name, "partname", ""))
            ]
            if media and not candidates:
                missing_para.add(0)
        except Exception:
            pass
    except Exception:
        return [], {0}
    return candidates, missing_para


def _read_pdf_images(data: bytes) -> tuple[list[_RawImage], set[int]]:
    """PDF：按页抽取位图；每页图片与该页正文邻近。"""
    candidates: list[_RawImage] = []
    missing_pages: set[int] = set()
    max_bytes = settings.STUDY_SITE_MAX_ASSET_BYTES
    try:
        from pypdf import PdfReader
    except Exception:  # pragma: no cover
        return [], set()
    try:
        reader = PdfReader(BytesIO(data))
    except Exception:
        return [], set()
    for page_no, page in enumerate(reader.pages, start=1):
        try:
            images = list(page.images)
        except Exception:
            missing_pages.add(page_no)
            continue
        for image in images:
            try:
                blob = image.data
                name = str(getattr(image, "name", "") or "")
            except Exception:
                missing_pages.add(page_no)
                continue
            if not isinstance(blob, (bytes, bytearray)):
                missing_pages.add(page_no)
                continue
            blob = bytes(blob)
            if len(blob) < 512 or len(blob) > max_bytes or sniff_image(blob) is None:
                missing_pages.add(page_no)
                continue
            caption = "原资料第 " + str(page_no) + " 页插图（图内文字未 OCR）"
            if name and not name.lower().startswith("image"):
                caption = f"原资料第 {page_no} 页插图 · {Path(name).name[:60]}"
            candidates.append(_RawImage(data=blob, page=page_no, caption=caption))
    return candidates, missing_pages


def _strip_exercise_label(text: str) -> str:
    """去掉题号前缀（如“例1.”）前的引导，保留题号信息在 stem 中不是必须的。"""
    return text.strip()


def _extract_options(text: str) -> tuple[str, list[str]]:
    """从题干中拆出 A/B/C/D 选项（保留在题干中的换行内容）。"""
    matches = list(_OPTION_MARK_RE.finditer(text))
    if len(matches) < 2:
        return text.strip(), []
    letters = [match.group(1) for match in matches]
    if len(set(letters)) < len(letters):
        return text.strip(), []
    stem = text[: matches[0].start()].strip()
    if not stem:
        return text.strip(), []
    options: list[str] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        option = text[match.end() : end].strip().rstrip("；;")
        if option:
            options.append(f"{match.group(1)}. {option}")
    if len(options) < 2:
        return text.strip(), []
    return stem, options


def _extract_source_answer(text: str) -> tuple[str, str | None]:
    """把“答案/解析/解：”之后的原文拆为原资料自带答案；无则返回 None。"""
    match = _ANSWER_PREFIX_RE.search(text)
    if match is None:
        return text.strip(), None
    before = text[: match.start()].strip()
    after = text[match.end() :].strip()
    if not before:
        # 整段以“答案：...”开头时，前面题干已在上一段，不能把它当题干。
        return text.strip(), None
    if not after:
        return text.strip(), None
    return before, text[match.start() :].strip()


def _is_question_start(text: str) -> bool:
    """判断段落是否开启一道新题（识别例题/练习/编号题/问句）。"""
    stripped = text.strip()
    if not stripped or len(stripped) > 4000:
        return False
    match = _EXERCISE_LABEL_RE.match(stripped)
    if match:
        label = match.group(1)
        rest = stripped[match.end() :].strip()
        has_number = bool(match.group(2))
        delimiter = stripped[: match.end()].rstrip().endswith(("：", ":", "、", ".", "．"))
        if label != "例" or not rest.startswith(("如", "子", "外", "证", "会", "行")):
            if has_number or delimiter or label in {"例题", "思考题", "自测题"}:
                return True
            if rest.startswith(
                (
                    "下列",
                    "已知",
                    "求",
                    "计算",
                    "证明",
                    "判断",
                    "若",
                    "设",
                    "试",
                    "请",
                    "某",
                    "一个",
                    "为什么",
                    "如何",
                    "什么",
                    "是否",
                    "哪",
                    "简述",
                    "说明",
                    "比较",
                    "选择",
                    "填空",
                    "简答",
                    "讨论",
                    "分析",
                )
            ):
                return True
    if _NUMBERED_QUESTION_RE.match(stripped):
        return True
    if ("？" in stripped or "?" in stripped) and len(stripped) <= 320:
        return stripped.startswith(
            (
                "为什么",
                "如何",
                "怎样",
                "什么",
                "是否",
                "哪",
                "简述",
                "试述",
                "比较",
                "判断",
                "解释",
                "说明",
                "思考",
                "问题",
            )
        ) or stripped.endswith(("?", "？"))
    return False


def _is_question_paragraph(paragraph: _RawParagraph) -> bool:
    """题干判断：原始 Markdown 有序题号线索，或正文中的显式题目/问句。"""
    return paragraph.question_hint or _is_question_start(paragraph.text)


def _is_question_continuation(text: str, kind: str, group_text: str) -> bool:
    """判断非新题段落是否属于上一题的选项/小问/原解析。"""
    stripped = text.strip()
    if not stripped:
        return False
    if _OPTION_MARK_RE.match(stripped) or stripped.startswith(
        ("（1）", "(1)", "①", "A.", "A、", "A．")
    ):
        return True
    if _ANSWER_PREFIX_RE.match(stripped):
        return True
    if kind == "code":
        return False
    if kind in {"list"} and len(stripped) <= 240:
        return True
    ended = any(mark in group_text for mark in ("？", "?", "（1）", "(1)", "A.", "答案", "解析"))
    return not ended and len(stripped) <= 180 and kind in {"text", "quote"}


def _looks_like_instruction(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) > 80 or "？" in stripped or "?" in stripped:
        return False
    return bool(_INSTRUCTION_START_RE.match(stripped))


def _build_question(
    *,
    index: int,
    texts: list[tuple[str, str, int | None]],
    section_id: str,
    after_source_id: str | None,
    placement_note: str | None,
) -> SourceQuestion:
    combined = "\n".join(text for text, _kind, _page in texts).strip()
    page = next((page for _text, _kind, page in texts if page is not None), None)
    stem_with_options, source_answer = _extract_source_answer(combined)
    stem, options = _extract_options(stem_with_options)
    return SourceQuestion(
        id=f"tmp-{index}",
        number=0,
        section_id=section_id,
        stem=_strip_exercise_label(stem),
        options=tuple(options),
        original_text=combined,
        source_answer=source_answer,
        after_source_id=after_source_id,
        source_unit_ids=(after_source_id,) if after_source_id else (),
        page=page,
        placement_note=placement_note,
    )


def _section_page_label(page: int | None) -> str:
    return f"第 {page} 页" if page is not None else "原资料"


def _unit_label(unit: SourceUnit) -> str:
    return f"{_section_page_label(unit.page)} · 源块 {unit.id}"


def _question_label(question: SourceQuestion) -> str:
    base = _section_page_label(question.page)
    return (
        f"{base} · 原题位置（紧跟源块 {question.after_source_id}）"
        if question.after_source_id
        else f"{base} · 原题位置（章节开头）"
    )


def _nearest_section_index(
    sections: list[SourceSection], *, para_index: int | None, page: int | None
) -> int:
    if not sections:
        return 0
    if page is not None:
        for index, section in enumerate(sections):
            start, end = section.page_start, section.page_end
            if start is not None and end is not None and start <= page <= end:
                return index
        best = min(
            range(len(sections)),
            key=lambda i: abs((sections[i].page_start or page) - page),
        )
        return best
    if para_index is not None:
        best_index = 0
        best_gap = 10**9
        for index, section in enumerate(sections):
            for unit in section.units:
                gap = abs(unit.para_index - para_index)
                if gap < best_gap:
                    best_gap = gap
                    best_index = index
        return best_index
    return 0


def _anchor_image(candidate: _RawImage, sections: list[SourceSection]) -> tuple[int, str] | None:
    """把图片锚定到知识单元：只有可靠定位才返回 (section_index, unit_id)。"""
    all_units = [(section.index, unit) for section in sections for unit in section.units]
    if not all_units:
        return None

    if candidate.page is not None:
        same_page = [(si, unit) for si, unit in all_units if unit.page == candidate.page]
        if same_page:
            return same_page[0]
        near = [
            (abs(unit.page - candidate.page), si, unit)
            for si, unit in all_units
            if unit.page is not None and abs(unit.page - candidate.page) <= 1
        ]
        if near:
            near.sort(key=lambda item: item[0])
            return near[0][1], near[0][2].id
        return None

    if candidate.para_index is not None:
        exact = [(si, unit) for si, unit in all_units if unit.para_index == candidate.para_index]
        if exact:
            return exact[0]

    anchors = [candidate.anchor_text, *candidate.neighbor_texts]
    for anchor in anchors:
        normalized = _normalize_text(anchor)
        if len(normalized) < 2:
            continue
        for si, unit in all_units:
            unit_text = _normalize_text(unit.text)
            if unit_text == normalized:
                return si, unit.id
        if len(normalized) >= 10:
            for si, unit in all_units:
                unit_text = _normalize_text(unit.text)
                if normalized in unit_text or (len(unit_text) >= 10 and unit_text in normalized):
                    return si, unit.id
    # MD 原块文本可能带 Markdown 标记或被解析器插入 alt 文本；用最长公共子串做稳健匹配。
    best: tuple[int, int, str] | None = None
    for anchor in anchors:
        normalized = _normalize_text(anchor)
        if len(normalized) < 6:
            continue
        for si, unit in all_units:
            unit_text = _normalize_text(unit.text)
            match = SequenceMatcher(None, normalized, unit_text, autojunk=False).find_longest_match(
                0, len(normalized), 0, len(unit_text)
            )
            threshold = min(10, max(5, len(normalized) // 3))
            if match.size >= threshold and (best is None or match.size > best[0]):
                best = (match.size, si, unit.id)
    if best is not None:
        return best[1], best[2]
    return None


def _attach_images(
    sections: list[SourceSection],
    candidates: list[_RawImage],
    *,
    pdf_missing_pages: set[int],
    docx_missing: bool,
) -> list[SourceImage]:
    """把候选图片附着到可靠定位的知识单元；其余只记录未提取提示。"""
    images: list[SourceImage] = []
    missing_notes: dict[int, int] = {}

    def add_missing(section_index: int, count: int = 1) -> None:
        if sections:
            missing_notes[section_index] = missing_notes.get(section_index, 0) + count

    for candidate in candidates:
        anchored = _anchor_image(candidate, sections)
        if candidate.data is None:
            section_index = (
                anchored[0]
                if anchored is not None
                else _nearest_section_index(
                    sections, para_index=candidate.note_para_index, page=candidate.page
                )
            )
            add_missing(section_index)
            continue
        if anchored is None:
            add_missing(
                _nearest_section_index(
                    sections, para_index=candidate.note_para_index, page=candidate.page
                )
            )
            continue
        section_index, unit_id = anchored
        media_type = sniff_image(candidate.data)
        if media_type is None:
            add_missing(section_index)
            continue
        number = len(images) + 1
        ext_plain, ext_asset = _IMAGE_EXT[media_type]
        del ext_plain
        asset_path = f"assets/img-{number:02d}.{ext_asset}"
        import hashlib

        image = SourceImage(
            id=f"img-{number}",
            asset_path=asset_path,
            media_type=media_type,
            data=candidate.data,
            sha256=hashlib.sha256(candidate.data).hexdigest(),
            caption=candidate.caption or "原资料插图（图内文字未 OCR）",
            source_unit_id=unit_id,
            section_id=sections[section_index].id,
            page=candidate.page,
        )
        sections[section_index].images.append(image)
        images.append(image)

    for page in pdf_missing_pages:
        add_missing(_nearest_section_index(sections, para_index=None, page=page))
    if docx_missing:
        add_missing(0)

    for section_index, count in missing_notes.items():
        if sections:
            sections[section_index].missing_image_note = (
                f"原资料有 {count} 张图片因无法可靠定位、格式不支持或体积限制而未提取；"
                "请对照原资料查看。"
            )
    return images


def _finalize_question_ids(sections: list[SourceSection]) -> None:
    """按原顺序全局编号 q-1..q-n，并生成题目来源标签所需的 section_id。"""
    counter = 0
    for section in sections:
        updated: list[SourceQuestion] = []
        for question in section.questions:
            counter += 1
            updated.append(replace(question, id=f"q-{counter}", number=counter))
        section.questions = updated


def load_source_bundle(
    *, data: bytes, file_ext: str, file_name: str, document_title: str
) -> SourceBundle:
    """从原始文件字节还原章节/知识单元/题目/图片（确定性，不调用模型）。"""
    ext = file_ext.lower().lstrip(".")
    if ext not in {"pdf", "docx", "md", "txt"}:
        raise StudySiteSourceEmptyError("仅支持 PDF、DOCX、MD、TXT 文档生成学习网页")
    raw_md = _decode_markdown(data) if ext == "md" else ""
    question_hints = _markdown_question_hints(raw_md) if ext == "md" else set()
    paragraphs = _load_paragraphs(data, file_name, question_hints=question_hints)

    candidates: list[_RawImage] = []
    md_image_only_alts: set[str] = set()
    pdf_missing: set[int] = set()
    docx_missing = False
    if ext == "pdf":
        candidates, pdf_missing = _read_pdf_images(data)
    elif ext == "docx":
        candidates, docx_missing_set = _read_docx_images(data)
        docx_missing = bool(docx_missing_set)
    elif ext == "md":
        candidates, md_image_only_alts = _scan_markdown_images(raw_md)
        # 现有 Markdown 解析器把“仅含图片的段落”变成只有 alt 文字的普通段落；
        # 过滤掉它们，避免把图片说明误当知识单元。
        paragraphs = [
            p
            for p in paragraphs
            if p.kind == "heading" or _normalize_text(p.text) not in md_image_only_alts
        ]

    # ---------- 标题与章节 ----------
    heading_positions = [
        index for index, paragraph in enumerate(paragraphs) if paragraph.kind == "heading"
    ]
    title = document_title.strip() or Path(file_name).stem
    skip_heading_indices: set[int] = set()
    if heading_positions and heading_positions[0] == 0:
        first_heading = paragraphs[0]
        first_level = first_heading.level if (first_heading.level or 0) >= 1 else None
        # 只有首段是更低层级的文档标题（通常是 H1）时才跳过并作为标题；
        # 若全文都从 H2 开始（没有文档总标题），首段仍是第一个章节的标题。
        is_document_title = first_level == 1
        if is_document_title:
            title = _clean_heading(first_heading.text) or title
            skip_heading_indices.add(0)

    raw_sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    exercise_region = False

    def new_section(name: str, *, exercise: bool) -> dict[str, Any]:
        section = {"title": name, "items": [], "exercise_only": exercise}
        raw_sections.append(section)
        return section

    for index, paragraph in enumerate(paragraphs):
        if paragraph.kind == "heading":
            if index in skip_heading_indices:
                continue
            heading = _clean_heading(paragraph.text)
            is_exercise = bool(_EXERCISE_HEADING_RE.match(heading))
            if exercise_region and _ANSWER_HEADING_RE.match(heading):
                # 练习后的“参考答案/解析”标题不作为新章节；题目原答案留在题目内。
                continue
            if is_exercise and current is not None and current["items"]:
                # 只把此后的段落标记为题区；此前已收集的知识单元保持为讲解来源。
                exercise_region = True
                continue
            current = new_section(heading or "补充内容", exercise=is_exercise)
            exercise_region = is_exercise
            continue
        if current is None:
            current = new_section("核心内容", exercise=False)
            exercise_region = False
        current["items"].append((paragraph, exercise_region))

    raw_sections = [section for section in raw_sections if section["items"] or section["title"]]
    if not raw_sections:
        raise StudySiteSourceEmptyError("未检测到可讲解的正文内容")

    # 去掉只有标题、没有任何正文的空章节（如尾随空标题）。
    non_empty = [section for section in raw_sections if section["items"]]
    if non_empty:
        raw_sections = non_empty

    sections: list[SourceSection] = []
    for section_index, raw in enumerate(raw_sections):
        section_id = f"sec-{section_index + 1}"
        section = SourceSection(index=section_index, id=section_id, title=raw["title"])
        flagged_items: list[tuple[_RawParagraph, bool]] = raw["items"]
        # 按“知识区 / 题区”切分；区间用 (start, end, is_question) 表示。
        ranges: list[tuple[int, int, bool]] = []
        region_start = 0
        while region_start < len(flagged_items):
            region_flag = bool(flagged_items[region_start][1])
            region_end = region_start
            while (
                region_end < len(flagged_items)
                and bool(flagged_items[region_end][1]) == region_flag
            ):
                region_end += 1
            region = [flagged_items[k][0] for k in range(region_start, region_end)]
            cursor = 0
            if region_flag:
                # 题区开头若只是“请完成以下练习”之类的说明，归入章节导语，不伪造题目。
                if (
                    region
                    and _looks_like_instruction(region[0].text)
                    and not _is_question_paragraph(region[0])
                    and any(_is_question_paragraph(p) for p in region[1:])
                ):
                    section.intro = (section.intro + " " + region[0].text.strip()).strip()
                    cursor = 1
                while cursor < len(region):
                    start = cursor
                    cursor += 1
                    # 题区内：每道新题一直吸收到下一道新题开始（含小问、选项与原解析）。
                    while cursor < len(region) and not _is_question_paragraph(region[cursor]):
                        cursor += 1
                    ranges.append((region_start + start, region_start + cursor, True))
            else:
                while cursor < len(region):
                    if _is_question_paragraph(region[cursor]):
                        start = cursor
                        cursor += 1
                        group_text = region[start].text
                        while cursor < len(region):
                            nxt = region[cursor]
                            if _is_question_paragraph(nxt):
                                break
                            if _is_question_continuation(nxt.text, nxt.kind, group_text):
                                group_text += "\n" + nxt.text
                                cursor += 1
                                continue
                            break
                        ranges.append((region_start + start, region_start + cursor, True))
                    else:
                        start = cursor
                        cursor += 1
                        while cursor < len(region) and not _is_question_paragraph(region[cursor]):
                            cursor += 1
                        ranges.append((region_start + start, region_start + cursor, False))
            region_start = region_end

        last_knowledge_id: str | None = None
        knowledge_counter = 0
        question_counter = 0
        for start, end, is_question in ranges:
            group = [flagged_items[k][0] for k in range(start, end)]
            if not group:
                continue
            if not is_question:
                for paragraph in group:
                    knowledge_counter += 1
                    unit_id = f"s{section_index + 1}-{knowledge_counter}"
                    section.units.append(
                        SourceUnit(
                            id=unit_id,
                            kind=paragraph.kind or "text",
                            text=paragraph.text.strip(),
                            page=paragraph.page,
                            para_index=paragraph.index,
                        )
                    )
                    last_knowledge_id = unit_id
                continue
            question_counter += 1
            texts = [(p.text, p.kind or "text", p.page) for p in group]
            note: str | None = None
            if last_knowledge_id is None:
                note = "归属不清：按原位置保留在章节开头"
            question = _build_question(
                index=section_index * 1000 + question_counter,
                texts=texts,
                section_id=section_id,
                after_source_id=last_knowledge_id,
                placement_note=note,
            )
            section.questions.append(question)
        sections.append(section)

    _finalize_question_ids(sections)
    images = _attach_images(
        sections,
        candidates,
        pdf_missing_pages=pdf_missing,
        docx_missing=docx_missing,
    )
    return SourceBundle(
        title=title, source_name=Path(file_name).name, sections=sections, images=images
    )


def unit_source_label(unit_ids: list[str], bundle: SourceBundle) -> str:
    """为一个知识块生成轻量来源标签：页码 + 源块 ID。"""
    units = {unit.id: unit for unit in bundle.knowledge_units()}
    pages = sorted(
        {units[uid].page for uid in unit_ids if uid in units and units[uid].page is not None}
    )
    if pages:
        page_label = f"第 {pages[0]}–{pages[-1]} 页" if len(pages) > 1 else f"第 {pages[0]} 页"
    else:
        page_label = "原资料"
    return f"{page_label} · 源块 {'、'.join(unit_ids)}"


def question_source_label(question: SourceQuestion) -> str:
    """题目的轻量来源标签。"""
    return _question_label(question)


__all__ = [
    "SourceBundle",
    "SourceImage",
    "SourceQuestion",
    "SourceSection",
    "SourceUnit",
    "load_source_bundle",
    "question_source_label",
    "sniff_image",
    "unit_source_label",
]
