"""全局常量与枚举。

唯一真相源：
- 枚举取值严格对齐 `docs/contracts/openapi.yaml` 的 `components.schemas` 枚举
  与 `docs/architecture/03-database-design.md` §12 数据字典。
- 修改本文件前必须先改契约（AGENTS.md §5）。

★ 本模块只放常量，不 import 任何业务模块（`core/` 必须保持纯净）。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

# ---------------------------------------------------------------------------
# 默认本地用户（P0 单用户模式）
# ---------------------------------------------------------------------------

#: 本地默认用户固定 UUID（03 §16.4.1）。**不得**由客户端传入。
DEFAULT_USER_ID: Final[str] = "00000000-0000-4000-8000-000000000001"
DEFAULT_USERNAME: Final[str] = "local"
DEFAULT_DISPLAY_NAME: Final[str] = "本地用户"

# ---------------------------------------------------------------------------
# 分页
# ---------------------------------------------------------------------------

DEFAULT_PAGE: Final[int] = 1
DEFAULT_PAGE_SIZE: Final[int] = 20
MIN_PAGE_SIZE: Final[int] = 1
MAX_PAGE_SIZE: Final[int] = 100

# ---------------------------------------------------------------------------
# 上传限制
# ---------------------------------------------------------------------------

#: 单文件大小上限（MB）。默认 50，与 04 §2.1 / 07 §3.4.2 / openapi 一致。
DEFAULT_MAX_UPLOAD_MB: Final[int] = 50

#: 支持的扩展名（小写，不含点）。`.markdown` 归一为 `md`（04 §2.1）。
SUPPORTED_EXTENSIONS: Final[frozenset[str]] = frozenset({"pdf", "docx", "md", "txt"})

#: 扩展名别名 → 规范扩展名
EXTENSION_ALIASES: Final[dict[str, str]] = {"markdown": "md"}

#: 文件头魔数（用于 MIME 与实际格式校验，04 §2.1）
MAGIC_PDF: Final[bytes] = b"%PDF"
MAGIC_ZIP: Final[bytes] = b"PK\x03\x04"

#: 各扩展名对应的合法 MIME 类型（用于下载响应 Content-Type）
CONTENT_TYPES: Final[dict[str, str]] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}

# ---------------------------------------------------------------------------
# 任务重试上限
# ---------------------------------------------------------------------------

#: 启动自动重试的尝试次数上限（含首次尝试）。
#:
#: ★ 为什么必须有上限：
#:   启动恢复会把遗留的 `queued`/`running` 任务标记为 `failed`。
#:   若 `AUTO_RETRY_ON_STARTUP=true` 且解析器持续不可用，
#:   每次重启都会新建一个任务，而该任务又会被下次重启判定为中断——
#:   形成"重启 → 新建 → 再中断 → 再新建"的无限增长，即任务风暴。
#:   达到上限后**不再自动重试**，改为保留 `failed` 状态等待人工处理。
#:
#: 取值理由：3 次足以覆盖"临时故障"（如首次启动时模型尚未加载），
#: 又不会在持续故障下堆积任务。与 05 §10 的"LLM 重试 1 次"无关——
#: 那是单次调用内的重试，这里是跨进程重启的重试。
MAX_AUTO_RETRY_ATTEMPTS: Final[int] = 3


# ---------------------------------------------------------------------------
# 枚举（严格对齐契约）
# ---------------------------------------------------------------------------


class DocType(StrEnum):
    """`documents.doc_type`（openapi `DocType`）。"""

    SLIDE = "slide"
    NOTE = "note"
    PAPER = "paper"
    EXERCISE = "exercise"
    OTHER = "other"


class DocumentStatus(StrEnum):
    """`document_versions.status`（openapi `DocumentStatus`）。

    状态机：`pending → parsing → chunking → embedding → ready`，任意阶段可 → `failed`。
    """

    PENDING = "pending"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    READY = "ready"
    FAILED = "failed"


class TaskStatus(StrEnum):
    """`processing_tasks.status`（openapi `TaskStatus`）。"""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


class TaskType(StrEnum):
    """`processing_tasks.task_type`（openapi `TaskType`）。"""

    INGEST = "ingest"
    REINDEX = "reindex"
    CONCEPT_EXTRACT = "concept_extract"
    GRAPH_BUILD = "graph_build"


class TaskStage(StrEnum):
    """`processing_tasks.stage`（openapi `TaskStage`）。"""

    PARSE = "parse"
    CLEAN = "clean"
    CHUNK = "chunk"
    EMBED = "embed"
    PERSIST = "persist"


class ChunkType(StrEnum):
    """`chunks.chunk_type`（03 §12）。"""

    PARENT = "parent"
    CHILD = "child"


class ConceptCategory(StrEnum):
    """`concepts.category`（openapi `ConceptCategory`）。"""

    ALGORITHM = "algorithm"
    CONCEPT = "concept"
    THEOREM = "theorem"
    TOOL = "tool"
    OTHER = "other"


class RelationType(StrEnum):
    """概念间关系类型（**仅** 5 种入库；另外 3 种由结构表表达）。

    见 03 §3.8：`belongs_to_semester` / `belongs_to_course` / `appears_in`
    分别由 `courses.semester_id`、`documents.course_id`、`concept_occurrences` 表达。
    """

    RELATED_TO = "related_to"
    PREREQUISITE_OF = "prerequisite_of"
    APPLIED_IN = "applied_in"
    EVOLVES_TO = "evolves_to"
    PART_OF = "part_of"


class JudgeMethod(StrEnum):
    """`knowledge_relations.judge_method`（openapi `JudgeMethod`）。"""

    COOCCURRENCE = "cooccurrence"
    EMBEDDING = "embedding"
    LLM = "llm"
    RULE = "rule"
    MANUAL = "manual"


class MessageRole(StrEnum):
    """`chat_messages.role`（openapi `MessageRole`）。"""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class MessageStatus(StrEnum):
    """`chat_messages.status`（openapi `MessageStatus`）。"""

    STREAMING = "streaming"
    COMPLETED = "completed"
    FAILED = "failed"
    DEGRADED = "degraded"


class AgentRunStatus(StrEnum):
    """`agent_runs.status`（openapi `AgentRunStatus`）。"""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DEGRADED = "degraded"


class StepType(StrEnum):
    """`agent_steps.step_type`（openapi `StepType`）。"""

    NODE = "node"
    TOOL = "tool"
    LLM = "llm"
    RETRIEVAL = "retrieval"


class StepStatus(StrEnum):
    """`agent_steps.status`（openapi `StepStatus`）。"""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class RelationRelevance(StrEnum):
    """`citations.relevance`（openapi `CitationSummary.relevance`）。

    ★ 定性分档，**不是** RRF 分数，**不得**展示为百分比或"可信度"（INV-4）。
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


# ---------------------------------------------------------------------------
# 状态机（合法转换）
# ---------------------------------------------------------------------------

#: 处理任务合法状态转换：当前状态 → 允许的下一状态集合。
TASK_STATUS_TRANSITIONS: Final[dict[TaskStatus, frozenset[TaskStatus]]] = {
    TaskStatus.QUEUED: frozenset({TaskStatus.RUNNING, TaskStatus.CANCELED, TaskStatus.FAILED}),
    TaskStatus.RUNNING: frozenset({TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED}),
    # 终态不可再转换（重试会新建任务，而不是复用旧任务）
    TaskStatus.SUCCEEDED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELED: frozenset(),
}

#: 任务终态集合
TERMINAL_TASK_STATUSES: Final[frozenset[TaskStatus]] = frozenset(
    {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED}
)

#: 版本处理中状态集合（重启自检需清理）
IN_FLIGHT_VERSION_STATUSES: Final[frozenset[DocumentStatus]] = frozenset(
    {
        DocumentStatus.PENDING,
        DocumentStatus.PARSING,
        DocumentStatus.CHUNKING,
        DocumentStatus.EMBEDDING,
    }
)

#: 版本状态合法转换
DOCUMENT_STATUS_TRANSITIONS: Final[dict[DocumentStatus, frozenset[DocumentStatus]]] = {
    DocumentStatus.PENDING: frozenset(
        {DocumentStatus.PARSING, DocumentStatus.FAILED, DocumentStatus.READY}
    ),
    DocumentStatus.PARSING: frozenset({DocumentStatus.CHUNKING, DocumentStatus.FAILED}),
    DocumentStatus.CHUNKING: frozenset({DocumentStatus.EMBEDDING, DocumentStatus.FAILED}),
    DocumentStatus.EMBEDDING: frozenset({DocumentStatus.READY, DocumentStatus.FAILED}),
    # 重试：failed 可以回到 pending（新建任务后重跑）
    DocumentStatus.FAILED: frozenset({DocumentStatus.PENDING}),
    DocumentStatus.READY: frozenset(),
}

# ---------------------------------------------------------------------------
# 错误码（严格对齐 07 §1.5 与 openapi responses）
# ---------------------------------------------------------------------------

ERR_VALIDATION: Final[str] = "VALIDATION_ERROR"
ERR_INVALID_QUERY: Final[str] = "INVALID_QUERY"
ERR_UNAUTHORIZED: Final[str] = "UNAUTHORIZED"
ERR_FORBIDDEN: Final[str] = "FORBIDDEN"
ERR_SEMESTER_NOT_FOUND: Final[str] = "SEMESTER_NOT_FOUND"
ERR_COURSE_NOT_FOUND: Final[str] = "COURSE_NOT_FOUND"
ERR_DOCUMENT_NOT_FOUND: Final[str] = "DOCUMENT_NOT_FOUND"
ERR_VERSION_NOT_FOUND: Final[str] = "VERSION_NOT_FOUND"
ERR_SESSION_NOT_FOUND: Final[str] = "SESSION_NOT_FOUND"
ERR_CITATION_NOT_FOUND: Final[str] = "CITATION_NOT_FOUND"
ERR_CONCEPT_NOT_FOUND: Final[str] = "CONCEPT_NOT_FOUND"
ERR_TASK_NOT_FOUND: Final[str] = "TASK_NOT_FOUND"
ERR_RUN_NOT_FOUND: Final[str] = "RUN_NOT_FOUND"
ERR_SEMESTER_NAME_EXISTS: Final[str] = "SEMESTER_NAME_EXISTS"
ERR_COURSE_NAME_EXISTS: Final[str] = "COURSE_NAME_EXISTS"
ERR_SEMESTER_HAS_COURSES: Final[str] = "SEMESTER_HAS_COURSES"
ERR_COURSE_HAS_DOCUMENTS: Final[str] = "COURSE_HAS_DOCUMENTS"
ERR_DUPLICATE_FILE: Final[str] = "DUPLICATE_FILE"
ERR_FILE_TOO_LARGE: Final[str] = "FILE_TOO_LARGE"
ERR_UNSUPPORTED_FORMAT: Final[str] = "UNSUPPORTED_FORMAT"
ERR_FILE_EMPTY: Final[str] = "FILE_EMPTY"
ERR_PARSE_ENCRYPTED: Final[str] = "PARSE_ENCRYPTED"
ERR_PARSE_NO_TEXT_LAYER: Final[str] = "PARSE_NO_TEXT_LAYER"
ERR_PARSE_ENCODING_ERROR: Final[str] = "PARSE_ENCODING_ERROR"
ERR_PARSE_FAILED: Final[str] = "PARSE_FAILED"
ERR_SINGLE_VERSION: Final[str] = "SINGLE_VERSION"
ERR_RATE_LIMITED: Final[str] = "RATE_LIMITED"
ERR_INTERNAL: Final[str] = "INTERNAL_ERROR"
ERR_LLM_UNAVAILABLE: Final[str] = "LLM_UNAVAILABLE"
ERR_EMBEDDING_UNAVAILABLE: Final[str] = "EMBEDDING_MODEL_UNAVAILABLE"
ERR_VECTOR_STORE: Final[str] = "VECTOR_STORE_ERROR"
ERR_FILE_MISSING: Final[str] = "FILE_MISSING"
ERR_TASK_CONFLICT: Final[str] = "TASK_CONFLICT"
ERR_TASK_NOT_RETRYABLE: Final[str] = "TASK_NOT_RETRYABLE"
ERR_NOT_IMPLEMENTED: Final[str] = "NOT_IMPLEMENTED"
#: 路由不存在（框架层 404，非业务资源不存在）。
#: ★ 与 `ERR_DOCUMENT_NOT_FOUND` 区分开：前者表示"该接口未实现/路径写错"，
#:   后者表示"资源确实不存在"。前端据此决定展示"功能尚未接入"还是"资源不存在"。
ERR_ENDPOINT_NOT_FOUND: Final[str] = "ENDPOINT_NOT_FOUND"

#: 2027-01 资料学习网页（study-sites）
ERR_STUDY_SITE_NOT_FOUND: Final[str] = "STUDY_SITE_NOT_FOUND"
ERR_STUDY_SITE_NOT_READY: Final[str] = "STUDY_SITE_NOT_READY"
ERR_STUDY_SITE_SOURCE_EMPTY: Final[str] = "STUDY_SITE_SOURCE_EMPTY"
ERR_STUDY_SITE_GENERATION_FAILED: Final[str] = "STUDY_SITE_GENERATION_FAILED"
ERR_STUDY_SITE_BUDGET_EXCEEDED: Final[str] = "STUDY_SITE_BUDGET_EXCEEDED"
ERR_STUDY_PACKAGE_INVALID: Final[str] = "STUDY_PACKAGE_INVALID"
ERR_STUDY_PACKAGE_UNSUPPORTED: Final[str] = "STUDY_PACKAGE_UNSUPPORTED"
ERR_STUDY_PACKAGE_UNSAFE: Final[str] = "STUDY_PACKAGE_UNSAFE"
ERR_STUDY_PACKAGE_TOO_LARGE: Final[str] = "STUDY_PACKAGE_TOO_LARGE"

__all__ = [
    "CONTENT_TYPES",
    "DEFAULT_DISPLAY_NAME",
    "DEFAULT_MAX_UPLOAD_MB",
    "DEFAULT_PAGE",
    "DEFAULT_PAGE_SIZE",
    "DEFAULT_USERNAME",
    "DEFAULT_USER_ID",
    "DOCUMENT_STATUS_TRANSITIONS",
    "EXTENSION_ALIASES",
    "IN_FLIGHT_VERSION_STATUSES",
    "MAGIC_PDF",
    "MAGIC_ZIP",
    "MAX_AUTO_RETRY_ATTEMPTS",
    "MAX_PAGE_SIZE",
    "MIN_PAGE_SIZE",
    "SUPPORTED_EXTENSIONS",
    "TASK_STATUS_TRANSITIONS",
    "TERMINAL_TASK_STATUSES",
    "AgentRunStatus",
    "ChunkType",
    "ConceptCategory",
    "DocType",
    "DocumentStatus",
    "JudgeMethod",
    "MessageRole",
    "MessageStatus",
    "RelationRelevance",
    "RelationType",
    "StepStatus",
    "StepType",
    "TaskStage",
    "TaskStatus",
    "TaskType",
]
