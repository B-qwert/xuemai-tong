"""P0 chat, session, citation, graph and agent trajectory contract models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.core.constants import DocType
from app.schemas.common import ApiModel


class ChatRequest(ApiModel):
    session_id: str | None = None
    question: str = Field(min_length=1, max_length=1000)
    semester_ids: list[str] | None = None
    course_ids: list[str] | None = None
    doc_types: list[DocType] | None = None
    stream: bool = True
    include_history: bool = False
    version_ids: list[str] | None = Field(default=None, validate_default=True)

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question 不能为空")
        return value

    @field_validator("semester_ids", "course_ids")
    @classmethod
    def _unique_scope(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(not item or len(item) > 200 for item in value):
            raise ValueError("范围过滤 ID 无效")
        return list(dict.fromkeys(value))

    @field_validator("version_ids")
    @classmethod
    def _unique_version_ids(cls, value: list[str] | None, info: ValidationInfo) -> list[str] | None:
        if value is None:
            if bool(info.data.get("include_history", False)):
                raise ValueError("include_history=true 时必须提供非空 version_ids")
            return None
        if any(not item.strip() or item != item.strip() or len(item) > 200 for item in value):
            raise ValueError("历史版本 ID 无效")
        normalized = list(dict.fromkeys(value))
        if bool(info.data.get("include_history", False)):
            if not normalized:
                raise ValueError("include_history=true 时必须提供非空 version_ids")
            return normalized
        if normalized:
            raise ValueError("include_history=false 时不得提供非空 version_ids")
        return None


class SessionCreate(ApiModel):
    title: str = Field(default="新会话", max_length=200)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title 不能为空")
        return value


class SessionUpdate(ApiModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def _clean_update_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title 不能为空")
        return value


PdfLocationPrecision = Literal[
    "exact_page",
    "page_range",
    "ambiguous",
    "chunk_start_fallback",
    "snapshot_only",
    "unavailable",
    "not_applicable",
]


class PdfHighlightSegment(ApiModel):
    """Normalized exact quote text for one PDF page.

    The frontend maps this text to real PDF.js TextLayer nodes. It is not a
    rectangle/coordinate claim; the UI computes boxes from actual text items.
    """

    page_no: int
    text: str


class CitationSummary(ApiModel):
    citation_index: int
    citation_id: str
    document_title: str
    semester_name: str | None = None
    course_name: str | None = None
    page_no: int | None = None
    page_end: int | None = None
    location_precision: PdfLocationPrecision = "unavailable"
    location_reason: str | None = None
    highlight_complete: bool = False
    section_path: str | None = None
    quote: str
    relevance: Literal["high", "medium", "low"] | None = None
    chunk_id: str | None = None
    document_id: str | None = None
    version_id: str | None = None
    is_current: bool | None = None
    is_valid: bool = True
    file_available: bool = False
    semantic_support: Literal["not_checked"] = "not_checked"


class CitationDocument(ApiModel):
    id: str
    title: str
    doc_type: DocType


class CitationVersion(ApiModel):
    id: str
    version_no: int
    file_ext: str
    is_current: bool | None = None


class CitationEntity(ApiModel):
    id: str
    name: str


class CitationDetail(ApiModel):
    id: str
    message_id: str
    citation_index: int
    chunk_id: str | None = None
    document: CitationDocument | None = None
    version: CitationVersion | None = None
    semester: CitationEntity | None = None
    course: CitationEntity | None = None
    page_no: int | None = None
    page_end: int | None = None
    location_precision: PdfLocationPrecision = "unavailable"
    location_reason: str | None = None
    highlight_complete: bool = False
    highlight_segments: list[PdfHighlightSegment] = Field(default_factory=list)
    section_path: str | None = None
    quote: str
    char_offset_start: int | None = None
    char_offset_end: int | None = None
    relevance: Literal["high", "medium", "low"] | None = None
    is_valid: bool
    file_available: bool
    file_url: str | None = None
    document_title: str | None = Field(
        default=None, description="不可变历史引用来源标题快照；来源删除后仍可展示"
    )
    semantic_support: Literal["not_checked"] = "not_checked"
    created_at: str


class ChatMessage(ApiModel):
    id: str
    role: Literal["user", "assistant", "system"]
    content: str
    status: Literal["streaming", "completed", "failed", "degraded"]
    agent_run_id: str | None = None
    token_count: int | None = None
    latency_ms: int | None = None
    created_at: str
    citation_status: Literal["none", "valid", "invalid", "mixed"] | None = None
    semantic_support: Literal["not_checked"] | None = None
    evidence_supported: bool | None = None
    invalid_citations: list[str] = Field(default_factory=list)
    degraded_reason: str | None = None
    citations: list[CitationSummary] = Field(default_factory=list)


class HistoryScopeEcho(ApiModel):
    """Backend-validated per-run version scope; this is not model-authored input."""

    include_history: bool
    version_ids: list[str] = Field(default_factory=list)


class RequestFiltersEcho(ApiModel):
    """Normalized request filters; empty arrays mean unrestricted."""

    semester_ids: list[str] = Field(default_factory=list)
    course_ids: list[str] = Field(default_factory=list)
    doc_types: list[DocType] = Field(default_factory=list)


class AgentStep(ApiModel):
    step_index: int
    step_type: Literal["node", "tool", "llm", "retrieval"]
    node_name: str | None = None
    node_label: str | None = None
    tool_name: str | None = None
    tool_label: str | None = None
    input_json: dict[str, object] | None = None
    output_summary: str | None = None
    status: Literal["running", "succeeded", "failed", "skipped"]
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    summary: str | None = None
    error_message: str | None = None


class AgentRun(ApiModel):
    id: str
    session_id: str
    user_message_id: str | None = None
    assistant_message_id: str | None = None
    intent: Literal["search", "trace", "compare", "locate", "apply", "chat"] | None = None
    status: Literal["running", "succeeded", "failed", "degraded"]
    tool_call_count: int = 0
    retry_count: int = 0
    llm_call_count: int = 0
    total_tokens: int = 0
    total_latency_ms: int | None = None
    degraded_reason: str | None = None
    created_at: str
    finished_at: str | None = None
    steps: list[AgentStep] = Field(default_factory=list)
    scope: HistoryScopeEcho | None = None
    requested_scope: HistoryScopeEcho | None = None
    requested_filters: RequestFiltersEcho | None = None
    retrieved_version_ids: list[str] | None = None


class ChatResponse(ApiModel):
    run_id: str
    session_id: str
    user_message: ChatMessage
    assistant_message: ChatMessage
    citations: list[CitationDetail]
    agent_run: AgentRun
    steps: list[AgentStep]
    scope: HistoryScopeEcho | None = None


class SessionSummary(ApiModel):
    id: str
    title: str
    message_count: int
    created_at: str
    updated_at: str


class SessionDetail(SessionSummary):
    messages: list[ChatMessage] = Field(default_factory=list)


class SessionListResponse(ApiModel):
    items: list[SessionSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


class SessionMessageListResponse(ApiModel):
    items: list[ChatMessage]
    total: int
    page: int
    page_size: int
    total_pages: int


class DocumentCitationItem(ApiModel):
    citation_id: str
    message_id: str
    session_id: str
    citation_index: int
    quote: str
    page_no: int | None = None
    is_valid: bool
    version_id: str | None = None
    is_current: bool | None = None
    created_at: str


class DocumentCitationPage(ApiModel):
    items: list[DocumentCitationItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class SSEMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")


class SSEError(BaseModel):
    model_config = ConfigDict(extra="allow")
    code: str
    message: str
    recoverable: bool = False


class SSEEvent(BaseModel):
    event: Literal[
        "agent_start",
        "plan_ready",
        "tool_start",
        "tool_result",
        "retrieval_result",
        "citation",
        "graph_update",
        "answer_delta",
        "error",
        "done",
    ]
    data: dict[str, object]


class ConceptOccurrence(ApiModel):
    chunk_id: str
    page: int | None = None
    section: str | None = None
    quote: str
    quote_kind: Literal["sentence", "section", "chunk_prefix"] = "chunk_prefix"


class ConceptModel(ApiModel):
    id: str
    name: str
    normalized_name: str
    category: str | None = None
    description: str | None = None
    semester_span: int = 0
    document_count: int = 0
    occurrence_count: int = 0
    importance: float = 0.0
    aliases: list[str] = Field(default_factory=list)


class ConceptDetail(ConceptModel):
    semesters: list[dict[str, str]] = Field(default_factory=list)
    occurrences: list[ConceptOccurrence] = Field(default_factory=list)
    related_concepts: list[dict[str, object]] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None


class ConceptListResponse(ApiModel):
    items: list[ConceptModel]
    total: int
    page: int
    page_size: int
    total_pages: int


class ConceptRelationEvidence(ApiModel):
    chunk_id: str | None = None
    document_id: str | None = None
    version_id: str | None = None
    version_no: int | None = None
    document_title: str | None = None
    semester_id: str | None = None
    semester_name: str | None = None
    course_id: str | None = None
    course_name: str | None = None
    page_no: int | None = None
    section_path: str | None = None
    quote: str
    citation_index: int | None = None
    is_valid: bool = True
    file_available: bool | None = None
    semantic_support: Literal["not_checked"] = "not_checked"


class ConceptPeer(ApiModel):
    id: str
    name: str


class RelationDetail(ApiModel):
    id: str
    source: ConceptPeer
    target: ConceptPeer
    relation_type: str
    confidence: float | None = None
    judge_method: str
    cross_semester: bool = False
    cross_course: bool = False
    evidence: ConceptRelationEvidence | None = None
    evidence_snapshot_available: bool = True
    created_at: str | None = None
    verification_status: Literal["semantic_verified", "legacy_unverified", "not_applicable"] = (
        "not_applicable"
    )


class GraphNodeData(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    label: str
    type: Literal["semester", "course", "document", "concept"]
    color: str
    size: float


class GraphEdgeData(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    source: str
    target: str
    type: str
    confidence: float | None = None
    line_style: Literal["solid", "dashed", "dotted"] = "dashed"


class GraphElement(BaseModel):
    data: dict[str, object]


class GraphElements(BaseModel):
    nodes: list[GraphElement] = Field(default_factory=list)
    edges: list[GraphElement] = Field(default_factory=list)


class GraphMeta(BaseModel):
    model_config = ConfigDict(extra="allow")
    root_type: Literal["semester", "course", "concept", "document", "overview"]
    root_id: str | None = None
    depth: int
    node_count: int
    edge_count: int
    truncated: bool
    generated_at: str


class GraphResponse(BaseModel):
    elements: GraphElements
    meta: GraphMeta
