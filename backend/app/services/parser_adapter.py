"""队员 B 解析器的薄适配器（服务层侧，★ 不修改 B 的代码）。

## 为什么需要这一层

队员 B 的实现位于 `backend/app/parsers/`，其对外接口与队长的
`DocumentParserPort` 存在**字段命名差异**（`page` vs `page_no`、
`section` vs `section_path`、`kind` vs `is_atomic` 等）。

项目决策：**保留 B 现有接口，不要求 B 重写**，由服务层做薄适配。
本文件即该适配层，职责严格限定为：

1. **字段映射**：B 的字段 → 端口字段（含派生 `is_atomic`）
2. **信息保全**：B 的原始字段（`kind`/`line_*`/`char_offset_*`/`table_*`/`extra`）
   全部原样保留，**不得**因简化而丢失
3. **ext 规范化**：统一为不带点的小写 `pdf`/`docx`/`md`/`txt`
4. **char_count 计算**：按明确口径 `len(full_text)`
5. **异常映射**：B 的异常 → 服务层异常（区分"未实现"与"真实失败"）

## 明确不做的事

- ❌ 不实现任何解析逻辑（不复制 B 的算法）
- ❌ 不修改输入文件
- ❌ 不伪造扩展名绕过格式检查
- ❌ 不创建 B 模块的假实现

## 关于 B 的三个入口

B 提供 `parse_file` / `parse_bytes` / `parse`。本适配器优先使用
`parse_file(path)`，因为内容寻址存储的文件路径**没有扩展名**
（形如 `storage/documents/cf/cfa318...ec6`），而 `parse_file` 会依据
文件内容嗅探格式，不依赖扩展名。

若 `parse_file` 不存在，回退到 `parse(path, **kwargs)`；
再回退到端口的 `parse(path, ext=...)`。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from app.core.logging import get_logger
from app.services.parsing_port import (
    ATOMIC_PARAGRAPH_KINDS,
    DocumentParserPort,
    ParsedDocument,
    ParsedParagraph,
    ParsedWarning,
    ParserInitializationError,
)

logger = get_logger(__name__)

#: 服务层支持的规范扩展名（不带点，小写）
SUPPORTED_EXTS: frozenset[str] = frozenset({"pdf", "docx", "md", "txt"})

#: 扩展名别名 → 规范名
_EXT_ALIASES: dict[str, str] = {
    "markdown": "md",
    "text": "txt",
    "word": "docx",
}

#: 上传大小上限（50 MB，与 `settings.MAX_UPLOAD_MB` 默认值一致）
DEFAULT_MAX_BYTES: int = 50 * 1024 * 1024


def normalize_ext(ext: str | None) -> str:
    """把扩展名规范化为不带点的小写形式。

    Args:
        ext: 原始扩展名，可带点（`.PDF`）、大写（`MD`）或别名（`markdown`）。

    Returns:
        规范扩展名（`pdf`/`docx`/`md`/`txt`）。

    Raises:
        ValueError: 扩展名不受支持。

    Examples:
        >>> normalize_ext(".PDF")
        'pdf'
        >>> normalize_ext("markdown")
        'md'
        >>> normalize_ext(None)
        Traceback (most recent call last):
        ValueError: ...
    """
    if not ext:
        msg = "扩展名为空，无法确定解析格式"
        raise ValueError(msg)
    cleaned = ext.strip().lower().lstrip(".")
    cleaned = _EXT_ALIASES.get(cleaned, cleaned)
    if cleaned not in SUPPORTED_EXTS:
        msg = f"不支持的扩展名: {ext!r}（支持 {sorted(SUPPORTED_EXTS)}）"
        raise ValueError(msg)
    return cleaned


@runtime_checkable
class BFileParser(Protocol):
    """队员 B 的解析器**可能**满足的接口（宽松探测）。

    ★ 这里只声明本适配器**实际会调用**的方法，且全部可选。
      目的是让适配器能安全探测 B 的多个入口，而不是强制 B 的类结构。
    """

    def parse_file(self, path: str | Path, **kwargs: Any) -> Any: ...


@dataclass(frozen=True)
class AdaptResult:
    """适配结果（含诊断信息）。

    Attributes:
        document: 转换后的端口文档。
        source_entry: 实际使用的 B 入口名（`parse_file` / `parse` / `port`）。
        dropped_warnings: 无法结构化、降级为文本的告警数量。
    """

    document: ParsedDocument
    source_entry: str
    dropped_warnings: int = 0


def _as_int(value: object) -> int | None:
    """尽力转成 int，失败返回 None（不抛异常，避免因元数据脏而整体失败）。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _as_str(value: object) -> str | None:
    """尽力转成 str，空串视为 None。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _get(obj: object, name: str, default: object = None) -> object:
    """从对象或字典取属性（兼容 dataclass 与 dict 两种 B 实现风格）。"""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _convert_warnings(raw: object) -> tuple[list[str], int]:
    """把 B 的 warnings 转成端口要求的 `list[str]`。

    ★ B 的 warnings 是 `ParsedWarning` 对象（含 code/message/page）。
      端口字段是 `list[str]`。这里做**有损但可追溯**的转换：
      保留 code 与 page 信息（拼进字符串），不丢弃。
      结构化信息本身仍可从 B 的原始对象获取（若需要，未来可扩展端口字段）。

    Returns:
        (文本列表, 无法解析的条目数)
    """
    if not raw:
        return [], 0

    texts: list[str] = []
    dropped = 0
    for item in raw:
        if isinstance(item, str):
            texts.append(item)
            continue
        code = _as_str(_get(item, "code"))
        message = _as_str(_get(item, "message"))
        page = _as_int(_get(item, "page"))
        if code is None and message is None:
            # 既不是字符串也不是结构化告警：尽量字符串化，但计数以便诊断
            text = str(item).strip()
            if text:
                texts.append(text)
            else:
                dropped += 1
            continue
        warning = ParsedWarning(
            code=code or "unknown",
            message=message or "",
            page=page,
        )
        texts.append(warning.to_text())
    return texts, dropped


def _convert_paragraph(raw: object) -> ParsedParagraph:
    """把 B 的单个段落转成端口段落（★ 保留全部原始字段）。"""
    text = _as_str(_get(raw, "text")) or ""
    kind = _as_str(_get(raw, "kind"))

    # page_no ← page（B 已是 1 基；0 或负数视为无效）
    page = _as_int(_get(raw, "page"))
    if page is not None and page < 1:
        page = None

    # is_atomic ← kind in ("code", "table")
    # ★ 若 B 已显式提供 is_atomic，优先采用（不覆盖 B 的判断）
    explicit_atomic = _get(raw, "is_atomic")
    if isinstance(explicit_atomic, bool):
        is_atomic = explicit_atomic
    else:
        is_atomic = kind in ATOMIC_PARAGRAPH_KINDS if kind else False

    extra = _get(raw, "extra")
    if not isinstance(extra, dict):
        extra = {}

    return ParsedParagraph(
        text=text,
        page_no=page,
        section_path=_as_str(_get(raw, "section")),
        para_index=_as_int(_get(raw, "para_index")) or 0,
        is_atomic=is_atomic,
        # ---- B 原始字段，原样保留 ----
        kind=kind,
        level=_as_int(_get(raw, "level")),
        line_start=_as_int(_get(raw, "line_start")),
        line_end=_as_int(_get(raw, "line_end")),
        char_offset_start=_as_int(_get(raw, "char_offset_start")),
        char_offset_end=_as_int(_get(raw, "char_offset_end")),
        table_index=_as_int(_get(raw, "table_index")),
        row_index=_as_int(_get(raw, "row_index")),
        cell_index=_as_int(_get(raw, "cell_index")),
        extra=dict(extra),
    )


def adapt_document(raw: object, *, parser_version: str = "unknown") -> AdaptResult:
    """把 B 的 `ParsedDocument` 转成端口 `ParsedDocument`。

    Args:
        raw: B 返回的文档对象（dataclass 或 dict 均可）。
        parser_version: 回退用的解析器版本（B 未提供时使用）。

    Returns:
        AdaptResult。

    Raises:
        ParserInitializationError: `raw` 结构无法识别（既无 paragraphs 也无 text）。
    """
    raw_paragraphs = _get(raw, "paragraphs")
    raw_text = _get(raw, "text")

    if raw_paragraphs is None and raw_text is None:
        raise ParserInitializationError(
            "解析器返回的结果缺少 paragraphs 与 text",
            details={"type": type(raw).__name__},
        )

    paragraphs = [_convert_paragraph(item) for item in (raw_paragraphs or [])]
    warnings, dropped = _convert_warnings(_get(raw, "warnings"))

    # page_count：优先 B 的显式值；否则从段落页码推断
    page_count = _as_int(_get(raw, "page_count"))
    if page_count is None:
        pages = [p.page_no for p in paragraphs if p.page_no is not None]
        page_count = max(pages) if pages else None

    text_value = raw_text if isinstance(raw_text, str) else None

    metadata = _get(raw, "metadata")
    if not isinstance(metadata, dict):
        metadata = {}

    document = ParsedDocument(
        paragraphs=paragraphs,
        page_count=page_count,
        parser_version=_as_str(_get(raw, "parser_version")) or parser_version,
        char_count=0,  # 下面统一计算
        warnings=warnings,
        # ---- B 原始字段 ----
        file_type=_as_str(_get(raw, "file_type")),
        file_name=_as_str(_get(raw, "file_name")),
        metadata=dict(metadata),
        status=_as_str(_get(raw, "status")),
        text=text_value,
    )

    # ★ char_count 口径：清洗后全文的 Python 字符数（不是字节数）。
    #   用 dataclasses.replace 保持 frozen 语义。
    from dataclasses import replace

    document = replace(document, char_count=len(document.full_text))

    return AdaptResult(document=document, source_entry="", dropped_warnings=dropped)


class BParserAdapter:
    """把队员 B 的解析器包装成服务层的 `DocumentParserPort`。

    ★ 这是**薄适配器**：只做字段映射与入口选择，不做任何解析。

    Attributes:
        _parser: B 的解析模块/实例（提供 `parse_bytes` / `parse_file` / `parse`）。
        _version: 版本标识（B 提供 `version` 时优先，否则用 fallback）。
        _entries: 允许使用的入口名（按优先级排序）。
    """

    def __init__(
        self,
        parser: object,
        *,
        fallback_version: str = "unknown",
        entries: tuple[str, ...] | None = None,
    ) -> None:
        if parser is None:
            raise ParserInitializationError("解析器实例为 None")
        self._parser = parser
        self._version = _as_str(_get(parser, "version")) or fallback_version
        #: 入口优先级：parse_bytes > parse_file > parse
        self._entries = entries or ("parse_bytes", "parse_file", "parse")

    @property
    def version(self) -> str:
        """解析器版本标识。"""
        return self._version

    def parse(
        self,
        source_path: Path,
        *,
        ext: str,
        file_name: str | None = None,
    ) -> ParsedDocument:
        """解析文件并转换为端口结构。

        Args:
            source_path: 文件绝对路径（只读，不会被修改）。
            ext: 规范扩展名（pdf/docx/md/txt）。
            file_name: 原始文件名（**必须**用于无扩展名的内容寻址路径）。
                ★ B 的 `parse_bytes(data, file_name)` 依赖它判定格式；
                  若缺失，则退化用 `source_path.name`（可能是 SHA，无扩展名）。

        Returns:
            ParsedDocument。

        Raises:
            ValueError: 扩展名不支持。
            ParserInitializationError: B 返回结构无法识别。
            ParserUnavailableError: B 的入口全部不可用。
        """
        normalized = normalize_ext(ext)
        result = self._invoke(source_path, normalized, file_name=file_name)

        adapted = adapt_document(result, parser_version=self._version)
        if adapted.dropped_warnings:
            logger.warning(
                "解析告警中有 %d 条无法结构化，已降级为文本（ext=%s）",
                adapted.dropped_warnings,
                normalized,
            )
        return adapted.document

    def _invoke(self, source_path: Path, ext: str, *, file_name: str | None = None) -> object:
        """按优先级调用 B 的入口。

        ★ 入口优先级（阶段六集成实测后调整）：

          1. **`parse_bytes(data, file_name)`** —— 最可靠。
             内容寻址存储的路径形如 `storage/documents/cf/cfa318...ec6`，
             **没有扩展名**；B 的 `parse_file` 用 `path.name` 推断格式，
             对这种路径会失败（`detect_file_type` 找不到扩展名）。
             因此**必须**用 `parse_bytes` 并显式传入原始文件名。

          2. `parse_file(path)` —— 仅当路径本身带正确扩展名时可用。

          3. `parse(path, **kwargs)` —— `parse_file` 的别名。

        Raises:
            ParserUnavailableError: 所有入口都不可用。
        """
        from app.services.parsing_port import ParserUnavailableError

        # 决定传给 B 的文件名：优先调用方提供的原始名，其次路径名。
        # ★ 内容寻址路径的 name 是 SHA（无扩展名），不能作为格式依据。
        effective_name = file_name or source_path.name
        if file_name is None and "." not in source_path.name:
            logger.warning(
                "解析无扩展名路径且未提供原始文件名，B 可能无法判定格式（path=%s）",
                source_path.name,
            )

        # ---- 入口 1：parse_bytes(data, file_name) —— 首选 ----
        if "parse_bytes" in self._entries:
            parse_bytes = getattr(self._parser, "parse_bytes", None)
            if callable(parse_bytes):
                logger.debug("使用 parse_bytes 入口解析 ext=%s name=%s", ext, effective_name)
                data = Path(source_path).read_bytes()
                # ★ B 的签名是位置参数 `(data, file_name, *, max_bytes)`，
                #   实测确认 file_name 是**位置参数**而非关键字参数。
                return parse_bytes(data, effective_name)

        # ---- 入口 2：parse_file(path) ----
        if "parse_file" in self._entries:
            parse_file = getattr(self._parser, "parse_file", None)
            if callable(parse_file):
                logger.debug("使用 parse_file 入口解析 ext=%s", ext)
                return parse_file(source_path)

        # ---- 入口 3：parse(path, ...) ----
        if "parse" in self._entries:
            parse = getattr(self._parser, "parse", None)
            if callable(parse):
                logger.debug("使用 parse 入口解析 ext=%s", ext)
                try:
                    return parse(source_path, ext=ext)
                except TypeError:
                    # B 的 parse 可能不接受 ext 关键字（**kwargs 形式）
                    return parse(source_path)

        # ---- 所有入口都不可用 ----
        raise ParserUnavailableError(
            "解析器未提供 parse_bytes / parse_file / parse 任一入口",
            details={
                "type": type(self._parser).__name__,
                "entries": list(self._entries),
            },
        )


def wrap(parser: object) -> DocumentParserPort:
    """把 B 的解析器包装为端口实例（工厂函数）。

    ★ 若传入对象已满足 `DocumentParserPort`，直接返回，避免双重包装。

    Raises:
        ParserInitializationError: 传入 None。
    """
    if parser is None:
        raise ParserInitializationError("解析器实例为 None")
    if isinstance(parser, DocumentParserPort):
        return parser
    return BParserAdapter(parser)


__all__ = [
    "DEFAULT_MAX_BYTES",
    "SUPPORTED_EXTS",
    "AdaptResult",
    "BParserAdapter",
    "adapt_document",
    "normalize_ext",
    "wrap",
]
