"""Internal fixed-RAG adapter for member B's batch answer experiments.

This adapter is deliberately internal (no HTTP endpoint). It performs one
fixed real retrieval, one controlled DeepSeekClient call, and backend citation
validation. It has no planner or tool loop. The caller injects a
``DeepSeekClient`` and budgets; without one the client defaults to ZeroBudget
and refuses the call before any HTTP request.
"""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import Field, ValidationInfo, field_validator
from sqlalchemy.orm import Session

from app.agent.answer_prompt import (
    FINAL_ANSWER_MAX_TOKENS,
    FINAL_ANSWER_PROMPT_TEMPLATE_ID,
    build_answer_messages,
    qualitative_relevance,
    render_evidence_snapshot,
)
from app.core import constants as C
from app.core.budget import (
    BudgetExceededError,
    CallNotAuthorizedError,
    TaskBudget,
    TaskTimeoutError,
    UpstreamCallError,
)
from app.core.budget_store import BudgetStateError
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.llm.deepseek_client import DeepSeekClient
from app.rag.citation.service import (
    citation_version_is_current,
    finalize_answer,
    live_evidence,
)
from app.rag.embedding import EmbeddingProvider
from app.rag.indexing.store import ChromaVectorStore
from app.rag.retrieval.history_scope import (
    HistoryScope,
    HistoryScopeError,
    ensure_owned_scope_ids,
    resolve_history_scope,
)
from app.rag.retrieval.hybrid import RetrievalError, RetrievalResult, retrieve
from app.schemas.common import ApiModel
from app.services import document_service

logger = get_logger(__name__)

FixedRagStatus = Literal["succeeded", "degraded", "failed"]
FixedRagErrorKind = Literal[
    "not_authorized",
    "budget_exceeded",
    "budget_unavailable",
    "task_timeout",
    "retrieval_unavailable",
    "upstream_error",
    "invalid_model_response",
    "empty_model_answer",
    "model_output_truncated",
    "no_evidence",
    "citation_validation_failed",
    "citation_source_invalidated",
    "unexpected_error",
]


class FixedRagRequest(ApiModel):
    """Input accepted by the internal fixed-RAG adapter (no planner fields)."""

    question: str = Field(min_length=1, max_length=1000)
    semester_ids: list[str] | None = None
    course_ids: list[str] | None = None
    doc_types: list[C.DocType] | None = None
    include_history: bool = False
    version_ids: list[str] | None = Field(default=None, validate_default=True)
    top_n: int = Field(default=10, ge=1, le=20)
    mode: Literal["vector", "bm25", "hybrid"] = "hybrid"
    rrf_k: int = Field(default=60, ge=1, le=1000)

    @field_validator("question")
    @classmethod
    def _clean_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question 不能为空")
        return value

    @field_validator("semester_ids", "course_ids")
    @classmethod
    def _unique_ids(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(not item or len(item) > 200 for item in value):
            raise ValueError("范围过滤 ID 无效")
        return list(dict.fromkeys(value))

    @field_validator("version_ids")
    @classmethod
    def _history_version_ids(
        cls, value: list[str] | None, info: ValidationInfo
    ) -> list[str] | None:
        include = bool(info.data.get("include_history", False))
        if value is None:
            if include:
                raise ValueError("include_history=true 时必须提供非空 version_ids")
            return None
        if any(not item.strip() or item != item.strip() or len(item) > 200 for item in value):
            raise ValueError("历史版本 ID 无效")
        normalized = list(dict.fromkeys(value))
        if include:
            if not normalized:
                raise ValueError("include_history=true 时必须提供非空 version_ids")
            return normalized
        if normalized:
            raise ValueError("include_history=false 时不得提供非空 version_ids")
        return None


class FixedRagScope(ApiModel):
    include_history: bool
    mode: Literal["current_only", "explicit_history"]
    version_ids: list[str] = Field(default_factory=list)


class FixedRagEvidence(ApiModel):
    evidence_id: str
    chunk_id: str
    parent_id: str | None = None
    document_id: str
    version_id: str
    version_no: int
    document_title: str
    doc_type: str
    semester_id: str
    semester_name: str
    course_id: str
    course_name: str
    page_no: int | None = None
    section_path: str | None = None
    content: str
    context: str | None = None
    rrf_score: float
    hit_sources: list[str] = Field(default_factory=list)
    vector_rank: int | None = None
    bm25_rank: int | None = None
    cosine_similarity: float | None = None
    cosine_distance: float | None = None
    bm25_score: float | None = None
    allow_historical: bool = False
    relevance: Literal["high", "medium", "low"] | None = None


class FixedRagCitation(ApiModel):
    citation_index: int = Field(ge=1)
    evidence_id: str
    chunk_id: str
    document_id: str
    version_id: str
    version_no: int
    document_title: str
    doc_type: str
    semester_id: str | None = None
    semester_name: str | None = None
    course_id: str | None = None
    course_name: str | None = None
    page_no: int | None = None
    section_path: str | None = None
    quote: str
    char_offset_start: int = 0
    char_offset_end: int
    relevance: Literal["high", "medium", "low"] | None = None
    is_valid: bool = True
    file_available: bool
    is_current: bool | None = None
    semantic_support: Literal["not_checked"] = "not_checked"


class FixedRagRetrievalInfo(ApiModel):
    mode: str
    top_n: int
    rrf_k: int
    eligible_children: int = 0
    timing_ms: dict[str, int] = Field(default_factory=dict)
    filters: dict[str, Any] = Field(default_factory=dict)


class FixedRagResult(ApiModel):
    """JSON-serializable result; statuses align with AgentRun terminals."""

    schema_version: Literal["stage08-fixed-rag-v1"] = "stage08-fixed-rag-v1"
    status: FixedRagStatus
    answer: str | None = None
    refused: bool = False
    query: str
    scope: FixedRagScope
    search_results: list[FixedRagEvidence] = Field(default_factory=list)
    citations: list[FixedRagCitation] = Field(default_factory=list)
    invalid_citations: list[str] = Field(default_factory=list)
    citation_status: Literal["none", "valid", "invalid", "mixed"] = "none"
    evidence_supported: bool = False
    semantic_support: Literal["not_checked"] = "not_checked"
    degraded_reason: str | None = None
    error_kind: FixedRagErrorKind | None = None
    error_code: str | None = None
    error_message: str | None = None
    error_recoverable: bool = False
    retrieval: FixedRagRetrievalInfo
    latency_ms: int = 0
    retrieval_latency_ms: int = 0
    llm_latency_ms: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    retry_count: int = 0
    http_request_count: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    live_evidence_count: int = 0
    retrieved_version_ids: list[str] = Field(default_factory=list)
    evidence_context_chars: int = 0
    final_prompt_chars: int = 0
    model: str = settings.DEEPSEEK_MODEL
    actual_model: str | None = None
    prompt_template_id: str = FINAL_ANSWER_PROMPT_TEMPLATE_ID
    temperature: float = 0.0
    max_tokens: int = FINAL_ANSWER_MAX_TOKENS
    finish_reason: str | None = None
    cost: None = None
    cost_status: Literal["unavailable"] = "unavailable"


def _scope_out(scope: HistoryScope) -> FixedRagScope:
    return FixedRagScope(
        include_history=scope.include_history,
        mode=scope.mode,  # type: ignore[arg-type]
        version_ids=list(scope.version_ids) if scope.include_history else [],
    )


def _task_used(client: DeepSeekClient) -> int | None:
    llm = getattr(getattr(client, "budget", None), "llm", None)
    used = getattr(llm, "used", None)
    return used if isinstance(used, int) else None


def _batch_used(client: DeepSeekClient) -> int | None:
    batch = getattr(client, "batch_budget", None)
    used = getattr(batch, "used", None)
    if callable(used):
        try:
            used = used()
        except BudgetStateError:
            return None
    if isinstance(used, int):
        return used
    return None


def _usage_int(usage: dict[str, Any], key: str) -> int | None:
    value = usage.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _evidence_from_hit(hit: RetrievalResult, *, index: int, scope: HistoryScope) -> dict[str, Any]:
    data = hit.citation_evidence | {
        "evidence_id": f"E{index}",
        "rrf_score": hit.rrf_score,
        "vector_rank": hit.vector_rank,
        "bm25_rank": hit.bm25_rank,
        "hit_sources": list(hit.hit_sources),
        "cosine_similarity": hit.cosine_similarity,
        "cosine_distance": hit.cosine_distance,
        "bm25_score": hit.bm25_score,
        "context": hit.context,
        "parent_id": hit.parent_id,
        "allow_historical": scope.include_history,
    }
    data["relevance"] = qualitative_relevance(data.get("cosine_similarity"))
    return data


def _evidence_out(data: dict[str, Any]) -> FixedRagEvidence:
    return FixedRagEvidence(
        evidence_id=data["evidence_id"],
        chunk_id=data["chunk_id"],
        parent_id=data.get("parent_id"),
        document_id=data["document_id"],
        version_id=data["version_id"],
        version_no=data["version_no"],
        document_title=data["document_title"],
        doc_type=str(data["doc_type"]),
        semester_id=data["semester_id"],
        semester_name=data["semester_name"],
        course_id=data["course_id"],
        course_name=data["course_name"],
        page_no=data.get("page_no"),
        section_path=data.get("section_path"),
        content=data["content"],
        context=data.get("context"),
        rrf_score=float(data["rrf_score"]),
        hit_sources=list(data.get("hit_sources", [])),
        vector_rank=data.get("vector_rank"),
        bm25_rank=data.get("bm25_rank"),
        cosine_similarity=data.get("cosine_similarity"),
        cosine_distance=data.get("cosine_distance"),
        bm25_score=data.get("bm25_score"),
        allow_historical=bool(data.get("allow_historical")),
        relevance=qualitative_relevance(data.get("cosine_similarity")),
    )


def _citation_from_evidence(
    session: Session,
    *,
    user_id: str,
    evidence: dict[str, Any],
    citation_index: int,
) -> FixedRagCitation | None:
    """Build a citation from already-live backend evidence; never persist it."""
    required = ("evidence_id", "chunk_id", "document_id", "version_id", "content")
    if any(not isinstance(evidence.get(key), str) or not evidence.get(key) for key in required):
        return None
    document_id = evidence["document_id"]
    version_id = evidence["version_id"]
    file_available = False
    try:
        document_service.resolve_version_file(
            session,
            user_id=user_id,
            document_id=document_id,
            version_id=version_id,
        )
        file_available = True
    except Exception:
        file_available = False
    quote = evidence["content"][:500]
    if not quote.strip():
        return None
    return FixedRagCitation(
        citation_index=citation_index,
        evidence_id=evidence["evidence_id"],
        chunk_id=evidence["chunk_id"],
        document_id=document_id,
        version_id=version_id,
        version_no=int(evidence["version_no"]),
        document_title=str(evidence.get("document_title") or ""),
        doc_type=str(evidence.get("doc_type") or ""),
        semester_id=evidence.get("semester_id"),
        semester_name=evidence.get("semester_name"),
        course_id=evidence.get("course_id"),
        course_name=evidence.get("course_name"),
        page_no=evidence.get("page_no") if evidence.get("doc_type") == "pdf" else None,
        section_path=evidence.get("section_path"),
        quote=quote,
        char_offset_start=0,
        char_offset_end=len(quote),
        relevance=evidence.get("relevance"),
        is_valid=True,
        file_available=file_available,
        is_current=citation_version_is_current(
            session,
            user_id=user_id,
            document_id=document_id,
            version_id=version_id,
        ),
        semantic_support="not_checked",
    )


def run_fixed_rag(
    session: Session,
    *,
    user_id: str,
    request: FixedRagRequest,
    client: DeepSeekClient | None = None,
    budget: TaskBudget | None = None,
    batch_budget: Any | None = None,
    transport: Any | None = None,
    provider: EmbeddingProvider | None = None,
    store: ChromaVectorStore | None = None,
) -> FixedRagResult:
    """Run fixed retrieve-then-answer once under the supplied controlled client.

    Input scope failures raise ``AppError`` before any model call. Operational
    failures (retrieval, budget/authorization, upstream model, truncation, etc.)
    return a typed result with ``status='failed'`` and counts/latency where
    available. ``client=None`` builds a DeepSeekClient with ZeroBudget unless an
    explicit TaskBudget/batch budget is supplied. Passing both a client and
    budget arguments is rejected to avoid double counting.
    """
    if client is not None and any(item is not None for item in (budget, batch_budget, transport)):
        raise ValueError("传入 client 时不得再传 budget/batch_budget/transport，避免重复计费")
    if client is not None and not isinstance(client, DeepSeekClient):
        raise TypeError("固定 RAG 仅接受 app.llm.deepseek_client.DeepSeekClient")
    if client is None:
        client = DeepSeekClient(
            budget=budget,
            batch_budget=batch_budget,
            transport=transport,
        )

    started = time.perf_counter()
    task_before = _task_used(client)
    batch_before = _batch_used(client)
    http_before = client.http_request_count

    from app.models import Course, Semester

    try:
        ensure_owned_scope_ids(session, user_id=user_id, ids=request.semester_ids, model=Semester)
        ensure_owned_scope_ids(session, user_id=user_id, ids=request.course_ids, model=Course)
        scope = resolve_history_scope(
            session,
            user_id=user_id,
            include_history=request.include_history,
            version_ids=request.version_ids,
            semester_ids=request.semester_ids,
            course_ids=request.course_ids,
            doc_types=[item.value for item in request.doc_types] if request.doc_types else None,
            verify_index=True,
            store=store,
        )
    except HistoryScopeError as exc:
        raise AppError(
            exc.message,
            code=exc.code,
            http_status=exc.http_status,
            details={
                "field": "version_ids" if exc.reason.startswith("version_") else "scope",
                "reason": exc.reason,
            },
        ) from exc
    scope_out = _scope_out(scope)
    scope_echo = scope.echo()

    retrieval_started = time.perf_counter()
    request_mode = request.mode
    try:
        hits, info = retrieve(
            session,
            user_id=user_id,
            query=request.question,
            semester_ids=request.semester_ids,
            course_ids=request.course_ids,
            doc_types=[item.value for item in request.doc_types] if request.doc_types else None,
            mode=request_mode,
            top_n=request.top_n,
            rrf_k=request.rrf_k,
            version_ids=list(scope.version_ids) if scope.include_history else None,
            include_history=scope.include_history,
            provider=provider,
            store=store,
        )
    except RetrievalError as exc:
        retrieval_ms = int((time.perf_counter() - retrieval_started) * 1000)
        return FixedRagResult(
            status="failed",
            query=request.question,
            scope=scope_out,
            error_kind="retrieval_unavailable",
            error_code=exc.code,
            error_message="资料检索暂不可用，未生成回答。",
            error_recoverable=True,
            degraded_reason="retrieval_unavailable",
            retrieval=FixedRagRetrievalInfo(
                mode=request_mode,
                top_n=request.top_n,
                rrf_k=request.rrf_k,
                filters=scope_echo,
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
            retrieval_latency_ms=retrieval_ms,
            llm_calls=0,
            tool_calls=0,
        )
    except Exception:
        logger.exception("fixed RAG retrieval failed unexpectedly")
        return FixedRagResult(
            status="failed",
            query=request.question,
            scope=scope_out,
            error_kind="retrieval_unavailable",
            error_code=C.ERR_EMBEDDING_UNAVAILABLE,
            error_message="资料检索暂不可用，未生成回答。",
            error_recoverable=True,
            degraded_reason="retrieval_unavailable",
            retrieval=FixedRagRetrievalInfo(
                mode=request_mode,
                top_n=request.top_n,
                rrf_k=request.rrf_k,
                filters=scope_echo,
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
            retrieval_latency_ms=int((time.perf_counter() - retrieval_started) * 1000),
        )
    retrieval_ms = int((time.perf_counter() - retrieval_started) * 1000)
    timing_ms = info.get("timing", {}) if isinstance(info, dict) else {}
    filters = info.get("filters", {}) if isinstance(info, dict) else {}
    if not isinstance(filters, dict):
        filters = {}
    retrieval_info = FixedRagRetrievalInfo(
        mode=str(info.get("mode", request_mode)) if isinstance(info, dict) else request_mode,
        top_n=request.top_n,
        rrf_k=request.rrf_k,
        eligible_children=int(info.get("eligible_children", 0) or 0)
        if isinstance(info, dict)
        else 0,
        timing_ms={str(k): int(v) for k, v in timing_ms.items() if isinstance(v, int)},
        filters=filters | {"scope": scope_echo},
    )
    sources = [
        _evidence_from_hit(hit, index=index, scope=scope) for index, hit in enumerate(hits, start=1)
    ]
    search_results = [_evidence_out(source) for source in sources]
    retrieved_version_ids = list(dict.fromkeys(item.version_id for item in search_results))

    if not sources:
        refusal = (
            "当前资料不足以回答该问题。可尝试调整关键词或检索范围，或先上传并等待相关资料完成索引。"
        )
        return FixedRagResult(
            status="degraded",
            answer=refusal,
            refused=True,
            query=request.question,
            scope=scope_out,
            search_results=[],
            citation_status="none",
            evidence_supported=False,
            degraded_reason="insufficient_evidence",
            error_kind="no_evidence",
            error_code="NO_EVIDENCE",
            error_message=None,
            error_recoverable=False,
            retrieval=retrieval_info,
            latency_ms=int((time.perf_counter() - started) * 1000),
            retrieval_latency_ms=retrieval_ms,
            llm_calls=0,
            tool_calls=0,
            live_evidence_count=0,
            retrieved_version_ids=[],
        )

    messages = build_answer_messages(request.question, sources)
    evidence_context_chars = len(render_evidence_snapshot(sources))
    final_prompt_chars = sum(len(str(item.get("content", ""))) for item in messages)
    llm_started = time.perf_counter()
    data: dict[str, Any] | None = None
    actual_model: str | None = None
    failure: tuple[FixedRagErrorKind, str, str, bool] | None = None
    finish_reason: str | None = None
    try:
        chat_result = client.chat(
            "fixed_rag_answer",
            messages,
            tools=None,
            max_tokens=FINAL_ANSWER_MAX_TOKENS,
            thinking=False,
            temperature=0.0,
            timeout=settings.DEEPSEEK_TIMEOUT,
        )
        data = chat_result.data if isinstance(chat_result.data, dict) else None
        if isinstance(data, dict):
            model_name = data.get("model")
            if isinstance(model_name, str) and model_name.strip():
                actual_model = model_name
    except CallNotAuthorizedError:
        failure = (
            "not_authorized",
            "CALL_NOT_AUTHORIZED",
            "当前未授权真实模型调用，未发起请求。",
            False,
        )
    except BudgetExceededError:
        failure = (
            "budget_exceeded",
            "BUDGET_EXCEEDED",
            "模型调用预算已耗尽，未发起真实请求。",
            True,
        )
    except BudgetStateError:
        failure = (
            "budget_unavailable",
            "BUDGET_STATE_ERROR",
            "预算状态暂不可用，已拒绝真实调用。",
            False,
        )
    except TaskTimeoutError:
        failure = (
            "task_timeout",
            "TASK_TIMEOUT",
            "任务已达到协作式时间上限，未继续生成可信回答。",
            True,
        )
    except UpstreamCallError:
        failure = (
            "upstream_error",
            C.ERR_LLM_UNAVAILABLE,
            "上游模型调用失败，未生成可信回答。",
            True,
        )
    except Exception:
        logger.exception("fixed RAG model call failed unexpectedly")
        failure = (
            "unexpected_error",
            C.ERR_INTERNAL,
            "固定 RAG 执行异常，未生成可信回答。",
            False,
        )
    llm_ms = int((time.perf_counter() - llm_started) * 1000)

    task_after = _task_used(client)
    batch_after = _batch_used(client)
    task_delta = (
        max(0, task_after - task_before)
        if task_after is not None and task_before is not None
        else None
    )
    batch_delta = (
        max(0, batch_after - batch_before)
        if batch_after is not None and batch_before is not None
        else None
    )
    llm_calls = task_delta if task_delta is not None else (batch_delta or 0)
    http_requests = max(0, client.http_request_count - http_before)

    usage: dict[str, Any] = {}
    content: str | None = None
    if failure is None:
        choices = data.get("choices") if isinstance(data, dict) else None
        first_choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(first_choice, dict):
            failure = (
                "invalid_model_response",
                "INVALID_MODEL_RESPONSE",
                "模型返回格式无效，未生成可信回答。",
                True,
            )
        else:
            finish_reason = (
                first_choice.get("finish_reason")
                if isinstance(first_choice.get("finish_reason"), str)
                else None
            )
            message_obj = first_choice.get("message")
            if isinstance(message_obj, dict) and isinstance(message_obj.get("content"), str):
                content = message_obj["content"]
            raw_usage = data.get("usage") if isinstance(data, dict) else None
            usage = raw_usage if isinstance(raw_usage, dict) else {}
            if finish_reason == "length":
                content = None
                failure = (
                    "model_output_truncated",
                    "MODEL_OUTPUT_TRUNCATED",
                    "模型输出达到长度上限，未生成完整可信回答。",
                    True,
                )
            elif content is None or not content.strip():
                content = None
                failure = (
                    "empty_model_answer",
                    "EMPTY_MODEL_ANSWER",
                    "模型返回空回答，未生成可信回答。",
                    False,
                )

    prompt_tokens = _usage_int(usage, "prompt_tokens")
    completion_tokens = _usage_int(usage, "completion_tokens")
    total_tokens = _usage_int(usage, "total_tokens")
    if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
        total_tokens = prompt_tokens + completion_tokens

    common_counts = {
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "retrieval_latency_ms": retrieval_ms,
        "llm_latency_ms": llm_ms,
        "llm_calls": llm_calls,
        "tool_calls": 0,
        "retry_count": 0,
        "http_request_count": http_requests,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "finish_reason": finish_reason,
        "retrieved_version_ids": retrieved_version_ids,
        "evidence_context_chars": evidence_context_chars,
        "final_prompt_chars": final_prompt_chars,
        "actual_model": actual_model,
    }
    if failure is not None:
        kind, code, message, recoverable = failure
        return FixedRagResult(
            status="failed",
            answer=None,
            refused=False,
            query=request.question,
            scope=scope_out,
            search_results=search_results,
            citation_status="none",
            evidence_supported=False,
            degraded_reason=kind,
            error_kind=kind,
            error_code=code,
            error_message=message,
            error_recoverable=recoverable,
            retrieval=retrieval_info,
            live_evidence_count=len(sources),
            **common_counts,
        )

    assert content is not None
    # Match the Agent's final authority check after the external model call.
    session.rollback()
    live_sources = live_evidence(session, user_id=user_id, evidence=sources)
    if not live_sources:
        return FixedRagResult(
            status="degraded",
            answer="检索到的资料在回答生成前已失效或被移除，未基于过期证据生成回答。请重新提问。",
            refused=True,
            query=request.question,
            scope=scope_out,
            search_results=search_results,
            citation_status="none",
            evidence_supported=False,
            degraded_reason="citation_source_invalidated",
            error_kind="citation_source_invalidated",
            error_code="CITATION_SOURCE_INVALIDATED",
            error_message=None,
            retrieval=retrieval_info,
            live_evidence_count=0,
            **common_counts,
        )

    outcome = finalize_answer(content, evidence=live_sources)
    live_by_label = {item["evidence_id"]: item for item in live_sources}
    citations: list[FixedRagCitation] = []
    for index in outcome["valid_indices"]:
        source = live_by_label.get(f"E{index}")
        if source is None:
            continue
        citation = _citation_from_evidence(
            session,
            user_id=user_id,
            evidence=source,
            citation_index=index,
        )
        if citation is not None:
            citations.append(citation)
    degraded_reason = outcome["degraded_reason"]
    is_degraded = degraded_reason is not None or outcome["message_status"] != "completed"
    return FixedRagResult(
        status="degraded" if is_degraded else "succeeded",
        answer=outcome["answer"],
        refused=not outcome["answer"].strip(),
        query=request.question,
        scope=scope_out,
        search_results=search_results,
        citations=citations,
        invalid_citations=[f"E{index}" for index in outcome["invalid_indices"]],
        citation_status=outcome["citation_status"],
        evidence_supported=bool(outcome["evidence_supported"]),
        semantic_support="not_checked",
        degraded_reason=degraded_reason,
        error_kind="citation_validation_failed" if is_degraded else None,
        error_code=degraded_reason.upper() if is_degraded and degraded_reason else None,
        error_message=outcome["error"] if is_degraded else None,
        error_recoverable=is_degraded,
        retrieval=retrieval_info,
        live_evidence_count=len(live_sources),
        **common_counts,
    )


__all__ = [
    "FixedRagCitation",
    "FixedRagEvidence",
    "FixedRagRequest",
    "FixedRagResult",
    "FixedRagRetrievalInfo",
    "FixedRagScope",
    "run_fixed_rag",
]
