"""阶段六入库流水线：文件校验 → 解析 → 清洗 → 父子分块 → 持久化。

## 严格边界（★ 必须遵守）

本模块**只**做解析与分块，**不做**向量嵌入、**不做**向量索引。
因此流水线成功后：

- 版本 `status` 保持 `chunking` 语义上的"已分块但未就绪"，
  **不得**标记为 `ready`
- **不得**伪造 `embedding` 成功、向量数量或检索结果
- 任务 `succeeded` 只表示"解析分块完成"，**不表示**"资料可检索"

正式向量嵌入与索引属阶段七。这一区分写入任务 `meta`：
`{"stage6_completed": true, "embedding_done": false, "searchable": false}`。

## 唯一分块实现

分块算法由队员 B 的 `app/rag/chunking/chunker.py` 提供，本模块**只调用**。
若该模块不存在，本模块**不会**自己实现一套算法，而是抛
`ParserUnavailableError`（501），明确表示"分块能力未就绪"。

★ 这符合项目决策："不得在没有 B 真实代码时复制实现另一套算法"。

## 与 B 的接口约定

本模块按以下优先级调用 B 的分块入口（全部可选，按存在性探测）：

1. `chunk_document(cleaned_doc, version_id=..., config=ChunkConfig())`
2. `chunk(paragraphs, *, version_id, ...)`

返回的块对象需提供：`chunk_index` / `chunk_type` / `content`（或 `text`），
以及可选的 `parent_local_index`（或 `parent_index`）。

## 用户隔离

所有查询与写入均带 `user_id`，不信任客户端传入的身份。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.config import settings
from app.core.logging import get_logger
from app.models import Chunk, Document, DocumentVersion
from app.services.parser_adapter import normalize_ext, wrap
from app.services.parsing_port import (
    ParsedDocument,
    ParsedParagraph,
    ParserInitializationError,
    ParserUnavailableError,
    get_parser_adapter,
)
from app.utils.files import resolve_storage_path
from app.utils.ids import make_chunk_id

logger = get_logger(__name__)

#: 分块模块路径（队员 B 负责）
CHUNKER_MODULE = "app.rag.chunking.chunker"

#: 阶段六完成后的版本状态（★ 不是 ready）
STAGE6_DONE_STATUS = C.DocumentStatus.CHUNKING.value


@dataclass
class ChunkSpec:
    """分块结果的规范化视图（服务层内部使用）。

    ★ 与 B 的块对象解耦：B 的字段名可能是 `content` 或 `text`、
      `parent_local_index` 或 `parent_index`，统一收敛到这里。

    Attributes:
        chunk_index: 版本内顺序号（0 起）。
        chunk_type: `parent` / `child`。
        content: 块文本。
        parent_local_index: 子块指向的父块在**同一列表**中的下标。
        page_start: 起始页（1 基）。
        page_end: 结束页。
        para_start: 起始段落序号。
        para_end: 结束段落序号。
        section_path: 章节路径。
        char_offset_start: 全文起始字符偏移。
        char_offset_end: 全文结束字符偏移。
    """

    chunk_index: int
    chunk_type: str
    content: str
    parent_local_index: int | None = None
    page_start: int | None = None
    page_end: int | None = None
    para_start: int | None = None
    para_end: int | None = None
    section_path: str | None = None
    char_offset_start: int | None = None
    char_offset_end: int | None = None


@dataclass
class PipelineResult:
    """流水线执行结果（供任务 meta 使用，★ 不含敏感信息）。

    Attributes:
        paragraph_count: 解析出的段落数。
        parent_count: 父块数。
        child_count: 子块数。
        char_count: 清洗后全文字符数。
        parser_version: 解析器版本。
        chunker_version: 分块器版本。
        warnings: 告警条数（只计数，不落库原文，避免占空间）。
        empty: 是否无有效文本。
    """

    paragraph_count: int = 0
    parent_count: int = 0
    child_count: int = 0
    char_count: int = 0
    parser_version: str = "unknown"
    chunker_version: str = "unknown"
    warnings: int = 0
    empty: bool = False

    def to_meta(self) -> dict[str, object]:
        """转成任务 meta（★ 明确标注未嵌入、不可检索）。"""
        return {
            "stage6_completed": True,
            "embedding_done": False,
            "searchable": False,
            "paragraph_count": self.paragraph_count,
            "parent_count": self.parent_count,
            "child_count": self.child_count,
            "char_count": self.char_count,
            "parser_version": self.parser_version,
            "chunker_version": self.chunker_version,
            "warning_count": self.warnings,
            "empty": self.empty,
        }


@dataclass
class _RawChunk:
    """B 返回的原始块（宽松持有，字段按需读取）。"""

    index: int
    chunk_type: str
    content: str
    parent_local_index: int | None = None
    page_start: int | None = None
    page_end: int | None = None
    para_start: int | None = None
    para_end: int | None = None
    section_path: str | None = None
    char_offset_start: int | None = None
    char_offset_end: int | None = None
    extra: dict[str, object] = field(default_factory=dict)


def _get(obj: object, name: str, default: object = None) -> object:
    """从对象或字典取属性。"""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _as_int(value: object) -> int | None:
    """尽力转 int。"""
    if value is None or isinstance(value, bool):
        return None if value is None else int(value)
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _as_str(value: object) -> str | None:
    """尽力转 str，空串为 None。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def chunker_available() -> bool:
    """分块模块是否可用（不执行导入副作用之外的逻辑）。"""
    import importlib.util

    try:
        return importlib.util.find_spec(CHUNKER_MODULE) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def _load_chunker() -> tuple[Any, str]:
    """加载 B 的分块模块。

    Returns:
        (模块, 版本标识)

    Raises:
        ParserUnavailableError: 模块不存在（B 尚未接入）。
        ParserInitializationError: 模块存在但导入失败。
    """
    if not chunker_available():
        raise ParserUnavailableError(
            "分块模块尚未就绪，无法完成入库流水线",
            details={"module": CHUNKER_MODULE},
        )
    try:
        import importlib

        module = importlib.import_module(CHUNKER_MODULE)
    except Exception as exc:
        logger.exception("分块模块存在但导入失败")
        raise ParserInitializationError(
            "分块模块导入失败",
            details={"module": CHUNKER_MODULE, "reason": "import_error"},
        ) from exc

    version = _as_str(_get(module, "CHUNKER_VERSION")) or "unknown"
    return module, version


def _extract_chunks(raw_result: object) -> list[_RawChunk]:
    """把 B 的分块返回值转成 `_RawChunk` 列表。

    ★ 兼容两种返回形态：
      - 直接返回块列表
      - 返回含 `chunks` 属性的结果对象

    Raises:
        ParserInitializationError: 返回值结构无法识别。
    """
    items = raw_result
    if not isinstance(items, (list, tuple)):
        maybe = _get(raw_result, "chunks")
        if isinstance(maybe, (list, tuple)):
            items = maybe
        else:
            raise ParserInitializationError(
                "分块结果不是列表，也未提供 chunks 字段",
                details={"type": type(raw_result).__name__},
            )

    chunks: list[_RawChunk] = []
    for position, item in enumerate(items):
        content = _as_str(_get(item, "content")) or _as_str(_get(item, "text")) or ""
        chunk_type = _as_str(_get(item, "chunk_type")) or "child"
        if chunk_type not in {"parent", "child"}:
            chunk_type = "child"

        index = _as_int(_get(item, "chunk_index"))
        if index is None:
            index = position

        parent_local = _as_int(_get(item, "parent_local_index"))
        if parent_local is None:
            parent_local = _as_int(_get(item, "parent_index"))

        extra = _get(item, "extra")
        chunks.append(
            _RawChunk(
                index=index,
                chunk_type=chunk_type,
                content=content,
                parent_local_index=parent_local,
                page_start=_as_int(_get(item, "page_start")),
                page_end=_as_int(_get(item, "page_end")),
                para_start=_as_int(_get(item, "para_start")),
                para_end=_as_int(_get(item, "para_end")),
                section_path=_as_str(_get(item, "section_path")),
                char_offset_start=_as_int(_get(item, "char_offset_start")),
                char_offset_end=_as_int(_get(item, "char_offset_end")),
                extra=dict(extra) if isinstance(extra, dict) else {},
            )
        )
    return chunks


def _invoke_chunker(module: Any, document: ParsedDocument, *, version_id: str) -> list[_RawChunk]:
    """按优先级调用 B 的分块入口。

    Raises:
        ParserUnavailableError: 无可用入口。
    """
    # 入口 1：chunk_document(cleaned_doc, version_id=..., config=...)
    chunk_document = getattr(module, "chunk_document", None)
    if callable(chunk_document):
        config_factory = getattr(module, "ChunkConfig", None)
        kwargs: dict[str, object] = {"version_id": version_id}
        if callable(config_factory):
            try:
                kwargs["config"] = config_factory(
                    parent_size=settings.PARENT_CHUNK_SIZE,
                    child_size=settings.CHUNK_SIZE,
                    child_overlap=settings.CHUNK_OVERLAP,
                )
            except TypeError:
                # B 的 ChunkConfig 字段名可能不同：不传 config，用 B 的默认值
                logger.debug("ChunkConfig 构造失败，使用 B 的默认配置")
        return _extract_chunks(chunk_document(document, **kwargs))

    # 入口 2：chunk(paragraphs, *, version_id, ...)
    chunk = getattr(module, "chunk", None)
    if callable(chunk):
        return _extract_chunks(
            chunk(
                document.paragraphs,
                version_id=version_id,
                parent_size=settings.PARENT_CHUNK_SIZE,
                child_size=settings.CHUNK_SIZE,
                child_overlap=settings.CHUNK_OVERLAP,
            )
        )

    raise ParserUnavailableError(
        "分块模块未提供 chunk_document 或 chunk 入口",
        details={"module": CHUNKER_MODULE},
    )


def _clean(document: ParsedDocument) -> ParsedDocument:
    """调用 B 的清洗（若可用），否则原样返回。

    ★ 清洗是可选的：B 的 `clean_document` 不存在时，说明解析结果已足够干净，
      直接用解析结果，不伪造清洗步骤。

    Returns:
        清洗后的文档（可能与输入相同）。
    """
    try:
        import importlib

        module = importlib.import_module("app.parsers.cleaner")
    except (ImportError, AttributeError):
        logger.debug("清洗模块不可用，使用解析原始结果")
        return document
    except Exception:
        logger.exception("清洗模块存在但导入失败，降级为使用解析原始结果")
        return document

    clean_document = getattr(module, "clean_document", None)
    if not callable(clean_document):
        return document

    try:
        cleaned = clean_document(document)
    except Exception:
        logger.exception("清洗执行失败，降级为使用解析原始结果")
        return document

    # B 的清洗结果可能包一层：{document, stats, paragraph_results}
    inner = _get(cleaned, "document")
    if inner is not None and _get(inner, "paragraphs") is not None:
        from app.services.parser_adapter import adapt_document

        return adapt_document(inner).document
    return document


def _compute_offsets(document: ParsedDocument) -> list[ParsedParagraph]:
    """确保每个段落有可用的全文字符偏移（缺失时按拼接顺序补算）。

    ★ 用途：`chunks.char_offset_start/end` 需要全文偏移做引用高亮。
      B 的 `char_offset_*` 是**段内**偏移（见项目决策），不能直接当全文偏移用。
      这里按 `full_text` 的拼接口径（段落间单个换行）重新计算。

    若 B 已提供全文偏移（`extra["char_offset_scope"] == "document"`），则保留。
    """
    computed: list[ParsedParagraph] = []
    cursor = 0
    from dataclasses import replace

    for paragraph in document.paragraphs:
        scope = paragraph.extra.get("char_offset_scope") if paragraph.extra else None
        if scope == "document" and paragraph.char_offset_start is not None:
            computed.append(paragraph)
            cursor += len(paragraph.text) + 1
            continue
        start = cursor
        end = start + len(paragraph.text)
        computed.append(
            replace(paragraph, char_offset_start=start, char_offset_end=end),
        )
        cursor = end + 1  # 段落间单个换行
    return computed


def _persist_chunks(
    session: Session,
    *,
    user_id: str,
    version: DocumentVersion,
    chunks: list[_RawChunk],
) -> tuple[int, int]:
    """把分块结果写入 `chunks` 表（先清空该版本旧块，保证幂等）。

    ★ 幂等性：同一版本重复执行会得到相同的 chunk_id（纯函数生成），
      因此先删后插不会产生重复行。

    Args:
        session: 数据库会话。
        user_id: 归属用户（写入冗余列，检索必需）。
        version: 目标版本。
        chunks: 分块结果。

    Returns:
        (父块数, 子块数)

    Raises:
        ParserInitializationError: 子块找不到对应父块（B 返回结构异常）。
    """
    import hashlib

    # 先清空该版本旧块（重建索引场景）
    session.execute(Chunk.__table__.delete().where(Chunk.version_id == version.id))
    session.flush()

    # 第一遍：写入父块，记录 local_index → chunk_id 映射
    parent_ids: dict[int, str] = {}
    parent_count = 0
    child_count = 0
    pending_children: list[_RawChunk] = []

    for position, raw in enumerate(chunks):
        if raw.chunk_type != "parent":
            pending_children.append(raw)
            continue
        chunk_id = make_chunk_id(version.id, raw.chunk_index, "parent")
        session.add(
            Chunk(
                id=chunk_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=None,
                chunk_index=raw.chunk_index,
                chunk_type="parent",
                content=raw.content,
                char_count=len(raw.content),
                page_start=raw.page_start,
                page_end=raw.page_end,
                para_start=raw.para_start,
                para_end=raw.para_end,
                section_path=raw.section_path,
                content_hash=hashlib.sha256(raw.content.encode("utf-8")).hexdigest(),
                char_offset_start=raw.char_offset_start,
                char_offset_end=raw.char_offset_end,
            )
        )
        parent_ids[position] = chunk_id
        if raw.index not in parent_ids:
            parent_ids[raw.index] = chunk_id
        parent_count += 1

    session.flush()

    # 第二遍：写入子块，解析 parent_id
    for raw in pending_children:
        parent_id: str | None = None
        if raw.parent_local_index is not None:
            parent_id = parent_ids.get(raw.parent_local_index)
        if parent_id is None:
            # 没有父块引用：退化为"父块自持"——把子块也存为 parent 类型
            # 这样不会违反 ck_chunks_parent_consistency（child 必须非 NULL）
            logger.warning(
                "子块缺少可解析的父块引用，降级为独立块 index=%s version=%s",
                raw.chunk_index,
                version.id,
            )
            chunk_id = make_chunk_id(version.id, raw.chunk_index, "parent")
            session.add(
                Chunk(
                    id=chunk_id,
                    user_id=user_id,
                    version_id=version.id,
                    parent_id=None,
                    chunk_index=raw.chunk_index,
                    chunk_type="parent",
                    content=raw.content,
                    char_count=len(raw.content),
                    page_start=raw.page_start,
                    page_end=raw.page_end,
                    para_start=raw.para_start,
                    para_end=raw.para_end,
                    section_path=raw.section_path,
                    content_hash=hashlib.sha256(raw.content.encode("utf-8")).hexdigest(),
                    char_offset_start=raw.char_offset_start,
                    char_offset_end=raw.char_offset_end,
                )
            )
            parent_count += 1
            continue

        chunk_id = make_chunk_id(version.id, raw.chunk_index, "child")
        session.add(
            Chunk(
                id=chunk_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=raw.chunk_index,
                chunk_type="child",
                content=raw.content,
                char_count=len(raw.content),
                page_start=raw.page_start,
                page_end=raw.page_end,
                para_start=raw.para_start,
                para_end=raw.para_end,
                section_path=raw.section_path,
                content_hash=hashlib.sha256(raw.content.encode("utf-8")).hexdigest(),
                char_offset_start=raw.char_offset_start,
                char_offset_end=raw.char_offset_end,
            )
        )
        child_count += 1

    session.flush()
    return parent_count, child_count


def run_pipeline(
    session: Session,
    *,
    user_id: str,
    version_id: str,
) -> PipelineResult:
    """执行阶段六流水线（解析 → 清洗 → 分块 → 持久化）。

    ★ 不执行向量嵌入，不标记 ready。

    Args:
        session: 数据库会话。
        user_id: 归属用户（用于隔离校验）。
        version_id: 目标版本。

    Returns:
        PipelineResult。

    Raises:
        ParserUnavailableError: 解析器或分块器未就绪（501）。
        ParserInitializationError: 解析器/分块器初始化失败（500）。
        ParseError 子类: 文件本身的问题（加密/无文本层/编码）。
        FileMissingError: 物理文件不存在（410）。
        DocumentNotFoundError: 版本/文档不存在或不属于该用户（404）。
    """
    from app.core.exceptions import DocumentNotFoundError, FileMissingError

    row = session.execute(
        select(DocumentVersion, Document)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            DocumentVersion.id == version_id,
            Document.user_id == user_id,
        )
    ).first()
    if row is None:
        raise DocumentNotFoundError(details={"version_id": version_id})

    version, document = row

    # 已软删除的资料不得重新入库（否则"已删但可检索"）
    if document.deleted_at is not None:
        raise DocumentNotFoundError(
            details={"version_id": version_id, "reason": "document_deleted"}
        )

    # 1) 文件校验
    # ★ 与 `document_service._storage_root()` 保持一致：取 DOCUMENT_STORAGE_DIR 的父目录，
    #   因为数据库里存的 `file_path` 是相对 storage 根（含 `documents/` 前缀）。
    storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
    source_path = resolve_storage_path(storage_root, version.file_path)
    if not source_path.is_file():
        raise FileMissingError(
            "原始文件已丢失，无法重新处理",
            details={"version_id": version.id, "file_ext": version.file_ext},
        )

    ext = normalize_ext(version.file_ext)

    # 2) 解析
    adapter = wrap(get_parser_adapter())
    parsed = adapter.parse(source_path, ext=ext)
    parser_version = getattr(adapter, "version", "unknown")

    # 3) 清洗（可选）
    cleaned = _clean(parsed)
    cleaned_paragraphs = _compute_offsets(cleaned)
    from dataclasses import replace as _replace

    cleaned = _replace(cleaned, paragraphs=cleaned_paragraphs)

    if cleaned.is_empty:
        from app.core.exceptions import NoTextLayerError

        raise NoTextLayerError(
            "文档未解析出可索引文本（可能是扫描件或空文件）",
            details={"version_id": version.id, "ext": ext},
        )

    # 4) 分块（唯一实现来自 B）
    chunker_module, chunker_version = _load_chunker()
    raw_chunks = _invoke_chunker(chunker_module, cleaned, version_id=version.id)
    if not raw_chunks:
        raise ParserInitializationError(
            "分块结果为空，无法完成入库",
            details={"version_id": version.id, "module": CHUNKER_MODULE},
        )

    # 5) 持久化
    parent_count, child_count = _persist_chunks(
        session, user_id=user_id, version=version, chunks=raw_chunks
    )

    # 6) 更新版本统计（★ 状态不设为 ready）
    version.parser_version = parser_version
    version.page_count = cleaned.page_count
    version.char_count = cleaned.char_count
    version.chunk_count = parent_count + child_count
    version.parent_chunk_count = parent_count
    version.error_message = None
    if version.status in {item.value for item in C.IN_FLIGHT_VERSION_STATUSES}:
        version.status = STAGE6_DONE_STATUS
    session.flush()

    result = PipelineResult(
        paragraph_count=len(cleaned.paragraphs),
        parent_count=parent_count,
        child_count=child_count,
        char_count=cleaned.char_count,
        parser_version=parser_version,
        chunker_version=chunker_version,
        warnings=len(cleaned.warnings),
        empty=cleaned.is_empty,
    )
    logger.info(
        "阶段六流水线完成 version=%s 段落=%d 父块=%d 子块=%d 字符=%d（未嵌入，不可检索）",
        version.id,
        result.paragraph_count,
        result.parent_count,
        result.child_count,
        result.char_count,
    )
    return result


__all__ = [
    "CHUNKER_MODULE",
    "STAGE6_DONE_STATUS",
    "PipelineResult",
    "chunker_available",
    "run_pipeline",
]
