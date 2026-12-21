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
from app.services.parser_adapter import adapt_document, normalize_ext
from app.services.parsing_port import (
    ParsedDocument,
    ParsedParagraph,
    ParserInitializationError,
    ParserUnavailableError,
)
from app.utils.files import resolve_storage_path
from app.utils.ids import make_chunk_id

logger = get_logger(__name__)

#: 解析模块路径（队员 B 负责）
PARSER_MODULE = "app.parsers.registry"

#: 清洗模块路径（队员 B 负责）
CLEANER_MODULE = "app.parsers.cleaner"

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
    #: B 的原始块 ID（形如 `{version_id}_{index:05d}_{type}`）。
    #: ★ 阶段六集成新增：B 的 `Chunk` 自带确定性 `chunk_id`，
    #:   直接沿用可保证"同一 version 重复入库得到相同 ID"（幂等性）。
    chunk_id: str | None = None
    #: B 的父块 `chunk_id`（子块指向父块）；A 用它反查父块的 index。
    parent_id: str | None = None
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


def _module_exists(module_name: str) -> bool:
    """模块文件是否存在（不触发导入副作用）。

    ★ 与 `parsing_port._module_exists` 语义一致，但本模块内独立实现，
      避免跨模块依赖私有符号。
    """
    import importlib.util

    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def _original_file_name(version: object) -> str:
    """取版本的**原始文件名**，供解析器判定格式。

    ★ 为什么不能用 `file_path`：
      存储路径是内容寻址的 `documents/{sha[:2]}/{sha}.{ext}`，
      其 `name` 形如 `cfa3189e...ec6`（或带扩展名的 SHA），
      **不是用户上传时的真实文件名**。B 的 `detect_file_type` 依赖扩展名，
      用存储名会失败或误判。

    ★ 兜底顺序：
      1. `version.file_name`（上传时经 `sanitize_filename` 清洗的原始名）
      2. 用 `file_ext` 合成一个合法名字（保证至少能判定格式）
      3. `"unknown"`（交由 B 抛明确错误，不静默伪造）
    """
    name = _as_str(_get(version, "file_name"))
    if name:
        return name

    ext = _as_str(_get(version, "file_ext"))
    if ext:
        # 合成占位名：仅用于格式判定，不代表真实上传名。
        logger.warning("版本缺少原始文件名，使用扩展名合成占位名 ext=%s", ext)
        return f"unnamed.{ext}"

    logger.error("版本既无原始文件名也无扩展名，解析将失败")
    return "unknown"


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

    ★ 兼容三种返回形态（按实际 B 实现优先）：

      1. **`ChunkResult(parents=[...], children=[...])`** —— B 的真实形态。
         两个列表**分开存放**，父块在前、子块在后，需合并成一个列表，
         并让子块通过 `parent_id` 关联到父块。
      2. 含 `chunks` 属性的结果对象（旧假设）。
      3. 直接的块列表 / 元组。

    Raises:
        ParserInitializationError: 返回值结构无法识别。
    """
    # ---- 形态 1：B 的 ChunkResult(parents, children) ----
    parents = _get(raw_result, "parents")
    children = _get(raw_result, "children")
    if isinstance(parents, (list, tuple)) or isinstance(children, (list, tuple)):
        merged: list[object] = []
        merged.extend(parents if isinstance(parents, (list, tuple)) else [])
        merged.extend(children if isinstance(children, (list, tuple)) else [])
        return _build_raw_chunks(merged)

    # ---- 形态 2/3：chunks 字段 或 直接列表 ----
    items = raw_result
    if not isinstance(items, (list, tuple)):
        maybe = _get(raw_result, "chunks")
        if isinstance(maybe, (list, tuple)):
            items = maybe
        else:
            raise ParserInitializationError(
                "分块结果既非列表，也无 parents/children/chunks 字段",
                details={"type": type(raw_result).__name__},
            )

    return _build_raw_chunks(list(items))


def _build_raw_chunks(items: list[object]) -> list[_RawChunk]:
    """把块对象列表转成 `_RawChunk` 列表（纯字段映射）。"""
    chunks: list[_RawChunk] = []
    for position, item in enumerate(items):
        content = _as_str(_get(item, "content")) or _as_str(_get(item, "text")) or ""
        chunk_type = _as_str(_get(item, "chunk_type")) or "child"
        if chunk_type not in {"parent", "child"}:
            chunk_type = "child"

        index = _as_int(_get(item, "chunk_index"))
        if index is None:
            index = position

        # ★ B 的 Chunk 用 `chunk_id` + `parent_id`（父块的 chunk_id）；
        #   A 的 `_RawChunk` 用 `parent_local_index`（父块的 chunk_index）。
        #   这里优先读 B 的 `parent_id`，由持久化层按 chunk_id 反查 index。
        parent_local = _as_int(_get(item, "parent_local_index"))
        if parent_local is None:
            parent_local = _as_int(_get(item, "parent_index"))

        parent_id = _as_str(_get(item, "parent_id"))
        chunk_id = _as_str(_get(item, "chunk_id"))

        extra = _get(item, "extra")
        chunks.append(
            _RawChunk(
                index=index,
                chunk_type=chunk_type,
                content=content,
                parent_local_index=parent_local,
                parent_id=parent_id,
                chunk_id=chunk_id,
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


def _invoke_chunker(module: Any, document: Any, *, version_id: str) -> list[_RawChunk]:
    """按优先级调用 B 的分块入口。

    ★ `document` 必须是 **B 的原生** `ParsedDocument`：
      B 的 `chunk_document` 读 `paragraph.page` / `paragraph.section`，
      传入 A 的端口结构（`page_no`/`section_path`）会抛 `AttributeError`。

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


def _load_parser_module() -> Any:
    """加载队员 B 的真实解析模块。

    Raises:
        ParserUnavailableError: 模块不存在（B 未合入）。
        ParserInitializationError: 模块存在但导入失败。
    """
    import importlib

    if not _module_exists(PARSER_MODULE):
        raise ParserUnavailableError(
            "文档解析模块尚未就绪",
            details={"module": PARSER_MODULE},
        )
    try:
        return importlib.import_module(PARSER_MODULE)
    except Exception as exc:
        logger.exception("解析模块存在但导入失败")
        raise ParserInitializationError(
            "文档解析模块加载失败",
            details={"module": PARSER_MODULE, "reason": "import_error"},
        ) from exc


def _parse_native(
    module: Any,
    source_path: Path,
    *,
    ext: str,
    file_name: str,
) -> Any:
    """调用 B 的解析入口，返回 **B 的原生** `ParsedDocument`。

    ★ 为什么不用 A 的适配器：
      A 的 `BParserAdapter.parse()` 会立即把结果转成 A 的端口结构
      （`page` → `page_no`、`section` → `section_path`）。
      而 B 的 `clean_document` 和 `chunk_document` 读的是**原生字段名**
      （`paragraph.page` / `paragraph.section`），
      在中间插入适配会导致 `AttributeError`。
      因此解析→清洗→分块**全程使用 B 的原生结构**，最后再统一适配。

    ★ 入口优先级：`parse_bytes`（可显式传文件名，支持无扩展名路径）
      → `parse_file` → `parse`。

    Raises:
        ParserUnavailableError: 三个入口都不可用。
        ParserInitializationError: 入口调用抛非解析类异常。
    """
    # 入口 1：parse_bytes(data, file_name) —— 支持无扩展名内容寻址路径
    parse_bytes = getattr(module, "parse_bytes", None)
    if callable(parse_bytes):
        data = Path(source_path).read_bytes()
        # ★ B 的真实签名：`parse_bytes(data, file_name, *, max_bytes=...)`
        #   `file_name` 是**位置参数**，实测确认。
        return parse_bytes(data, file_name)

    # 入口 2：parse_file(path)
    parse_file = getattr(module, "parse_file", None)
    if callable(parse_file):
        return parse_file(source_path)

    # 入口 3：parse(path, **kwargs)
    parse = getattr(module, "parse", None)
    if callable(parse):
        return parse(source_path)

    raise ParserUnavailableError(
        "解析模块未提供 parse_bytes / parse_file / parse 任一入口",
        details={"module": PARSER_MODULE},
    )


def _parser_version(module: Any, native_doc: Any) -> str:
    """解析器版本标识（用于 reindex 判定）。"""
    version = _as_str(getattr(module, "PARSER_VERSION", None))
    if version:
        return version
    # B 的 ParsedDocument 没有 parser_version 字段，退化为模块名标识。
    file_type = _as_str(getattr(native_doc, "file_type", None)) or "unknown"
    return f"b-parser-{file_type}"


def _clean_native(document: Any) -> Any:
    """用 B 的清洗器处理 **B 的原生** 文档，返回原生文档。

    ★ 输入输出都是 B 的 `ParsedDocument`，**不经过 A 的端口结构**。

    ★ 异常分级（不静默吞真实故障）：
      | 情况 | 行为 |
      | --- | --- |
      | 清洗模块不存在 | 原样返回（清洗确实可选） |
      | 模块存在但导入失败 | 抛 `ParserInitializationError` |
      | 无 `clean_document` | 原样返回（接口可选） |
      | 执行抛异常 | 抛 `ParserInitializationError` |

    Raises:
        ParserInitializationError: 清洗模块存在但导入或执行失败。
    """
    import importlib

    if not _module_exists(CLEANER_MODULE):
        logger.debug("清洗模块 %s 不存在，跳过清洗", CLEANER_MODULE)
        return document

    try:
        module = importlib.import_module(CLEANER_MODULE)
    except Exception as exc:
        logger.exception("清洗模块存在但导入失败")
        raise ParserInitializationError(
            "文本清洗模块加载失败",
            details={"module": CLEANER_MODULE, "reason": "import_error"},
        ) from exc

    clean_document = getattr(module, "clean_document", None)
    if not callable(clean_document):
        return document

    try:
        cleaned = clean_document(document)
    except Exception as exc:
        logger.exception("清洗执行失败")
        raise ParserInitializationError(
            "文本清洗执行失败",
            details={"module": CLEANER_MODULE, "reason": "clean_error"},
        ) from exc

    # B 返回 `CleanedDocument(document=..., stats=..., paragraph_results=...)`
    inner = _get(cleaned, "document")
    if inner is not None and _get(inner, "paragraphs") is not None:
        return inner

    # 若 B 直接返回 ParsedDocument（未来变更），也接受
    if _get(cleaned, "paragraphs") is not None:
        return cleaned

    logger.warning("清洗结果结构无法识别，使用解析原始文档")
    return document


def _compute_offsets(document: ParsedDocument) -> list[ParsedParagraph]:
    """确保每个段落有可用的全文字符偏移（缺失时按拼接顺序补算）。

    ★ 用途：`chunks.char_offset_start/end` 需要全文偏移做引用高亮。
      B 的 `char_offset_*` 是**段内**偏移（见项目决策），不能直接当全文偏移用。

    ★ 阶段六集成修复（坐标系必须与 `full_text` 一致）：
      B 的 `ParsedDocument.text` 用 **`"\\n\\n"`（两个换行）** 拼接段落：

          @property
          def text(self) -> str:
              return "\\n\\n".join(p.text for p in self.paragraphs)

      原实现按 **单个换行（+1）** 累加，导致：
        - 每多一个段落，偏移就比真实位置**少 1 个字符**
        - 第 N 段的位置误差 = N-1 字符
        - 引用高亮会指向错误的原文位置（越靠后偏得越多）

      因此这里必须用 `\\n\\n`（+2）累加，与 `full_text` 完全一致。

    若 B 已提供全文偏移（`extra["char_offset_scope"] == "document"`），则保留。
    """
    computed: list[ParsedParagraph] = []
    cursor = 0
    from dataclasses import replace

    # ★ 与 B 的 ParsedDocument.text 保持一致：段落间两个换行。
    separator_len = 2

    for paragraph in document.paragraphs:
        scope = paragraph.extra.get("char_offset_scope") if paragraph.extra else None
        if scope == "document" and paragraph.char_offset_start is not None:
            computed.append(paragraph)
            cursor += len(paragraph.text) + separator_len
            continue
        start = cursor
        end = start + len(paragraph.text)
        computed.append(
            replace(paragraph, char_offset_start=start, char_offset_end=end),
        )
        cursor = end + separator_len  # 段落间两个换行（与 B 的 text 一致）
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
    # ★ 阶段六集成新增：B 的子块用 `parent_id`（父块的 chunk_id）关联，
    #   而非 A 旧假设的 `parent_local_index`。建立 chunk_id → chunk_id 映射以便反查。
    parent_by_chunk_id: dict[str, str] = {}
    parent_count = 0
    child_count = 0
    pending_children: list[_RawChunk] = []

    for position, raw in enumerate(chunks):
        if raw.chunk_type != "parent":
            pending_children.append(raw)
            continue
        # ★ 优先沿用 B 生成的确定性 chunk_id（保证跨重复入库一致）；
        #   缺失时才本地生成（两者算法一致：`{version_id}_{index:05d}_{type}`）。
        chunk_id = raw.chunk_id or make_chunk_id(version.id, raw.index, "parent")
        session.add(
            Chunk(
                id=chunk_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=None,
                chunk_index=raw.index,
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
        if raw.chunk_id:
            parent_by_chunk_id[raw.chunk_id] = chunk_id
        parent_count += 1

    session.flush()

    # 第二遍：写入子块，解析 parent_id
    for raw in pending_children:
        parent_id: str | None = None
        # ★ 路径 1（B 的真实形态）：`parent_id` 直接就是父块的 chunk_id
        if raw.parent_id is not None:
            parent_id = parent_by_chunk_id.get(raw.parent_id) or (
                raw.parent_id if raw.parent_id in parent_by_chunk_id.values() else None
            )
        # ★ 路径 2（旧假设）：用父块的局部 index 反查
        if parent_id is None and raw.parent_local_index is not None:
            parent_id = parent_ids.get(raw.parent_local_index)
        if parent_id is None:
            # 没有父块引用：退化为"父块自持"——把子块也存为 parent 类型
            # 这样不会违反 ck_chunks_parent_consistency（child 必须非 NULL）
            logger.warning(
                "子块缺少可解析的父块引用，降级为独立块 index=%s version=%s",
                raw.index,
                version.id,
            )
            chunk_id = make_chunk_id(version.id, raw.index, "parent")
            session.add(
                Chunk(
                    id=chunk_id,
                    user_id=user_id,
                    version_id=version.id,
                    parent_id=None,
                    chunk_index=raw.index,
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

        chunk_id = make_chunk_id(version.id, raw.index, "child")
        session.add(
            Chunk(
                id=chunk_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=raw.index,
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

    # 2) 解析 + 3) 清洗 + 4) 分块
    #
    # ★ 阶段六集成修复（关键：**不能**在 B 的原生结构之间插入 A 的规范化结构）
    #
    #   原实现流程：
    #     B.parse_bytes → **A.adapt_document（字段改名 page→page_no）** → B.clean_document
    #   这会在 B 的两个原生环节之间插入一次字段重命名，导致：
    #     `AttributeError: 'ParsedParagraph' object has no attribute 'page'`
    #   （B 的 cleaner 读 `paragraph.page`，而 A 的端口结构只有 `page_no`）
    #
    #   正确流程：
    #     B.parse_bytes → B.clean_document → B.chunk_document
    #   即**全程使用 B 的原生结构**，A 只在**最后持久化时**做一次适配。
    #   这样 B 的字段命名在其内部保持一致，A 的规范化只作用于最终落库。
    file_name = _original_file_name(version)
    parser_module = _load_parser_module()
    native_doc = _parse_native(parser_module, source_path, ext=ext, file_name=file_name)
    parser_version = _parser_version(parser_module, native_doc)

    # 3) 清洗（B 原生结构进出）
    native_doc = _clean_native(native_doc)

    # 适配为端口结构（此后使用 A 的规范字段）
    parsed = adapt_document(native_doc, parser_version=parser_version).document
    cleaned_paragraphs = _compute_offsets(parsed)
    from dataclasses import replace as _replace

    cleaned = _replace(parsed, paragraphs=cleaned_paragraphs)

    if cleaned.is_empty:
        from app.core.exceptions import NoTextLayerError

        raise NoTextLayerError(
            "文档未解析出可索引文本（可能是扫描件或空文件）",
            details={"version_id": version.id, "ext": ext},
        )

    # 4) 分块（唯一实现来自 B，**输入必须是 B 的原生结构**）
    #   ★ B 的 `chunk_document` 读 `paragraph.page` / `paragraph.section`，
    #     传入 A 的端口结构（`page_no`/`section_path`）会同样失败。
    chunker_module, chunker_version = _load_chunker()
    raw_chunks = _invoke_chunker(chunker_module, native_doc, version_id=version.id)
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
