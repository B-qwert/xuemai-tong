"""系统统计与配置状态服务。

对应 `docs/architecture/07-api-contract.md` §3.1.2 / §3.1.3 与
`docs/contracts/openapi.yaml` 的 `SystemStats` / `SystemSettings`。

★ 安全红线：
   - `SystemSettings` **绝不**返回密钥明文，只返回 `configured` 与掩码末 4 位。
   - 掩码逻辑复用 `settings.deepseek_key_masked`（只读本地配置，不发起请求）。
   - 统计接口的**所有** COUNT 都带 `user_id` 条件（03 §16.6.1 U-22）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import (
    AgentRun,
    ChatMessage,
    ChatSession,
    Chunk,
    Concept,
    Course,
    Document,
    DocumentVersion,
    KnowledgeRelation,
    Semester,
)

logger = get_logger(__name__)


def build_stats(
    session: Session, *, user_id: str, vector_store: Any | None = None
) -> dict[str, object]:
    """组装统计概览（所有计数均限定当前用户）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。

    Returns:
        与契约 `SystemStats` 结构一致的字典。
    """

    def _count(model: type, *conditions: object) -> int:
        statement = select(func.count()).select_from(model)
        for condition in conditions:
            statement = statement.where(condition)
        return int(session.scalar(statement) or 0)

    semesters = _count(Semester, Semester.user_id == user_id)
    courses = _count(Course, Course.user_id == user_id)
    documents = _count(Document, Document.user_id == user_id, Document.deleted_at.is_(None))
    versions = _count(
        DocumentVersion,
        DocumentVersion.document_id.in_(select(Document.id).where(Document.user_id == user_id)),
    )
    chunks = _count(Chunk, Chunk.user_id == user_id)
    concepts = _count(Concept, Concept.user_id == user_id)
    relations = _count(KnowledgeRelation, KnowledgeRelation.user_id == user_id)
    sessions = _count(ChatSession, ChatSession.user_id == user_id)
    messages = _count(
        ChatMessage,
        ChatMessage.session_id.in_(select(ChatSession.id).where(ChatSession.user_id == user_id)),
    )

    searchable_chunks = _count(
        Chunk,
        Chunk.user_id == user_id,
        Chunk.chunk_type == "child",
        Chunk.parent_id.is_not(None),
        Chunk.version_id.in_(
            select(DocumentVersion.id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Course, Course.id == Document.course_id)
            .join(Semester, Semester.id == Course.semester_id)
            .where(
                DocumentVersion.user_id == user_id,
                Document.user_id == user_id,
                Course.user_id == user_id,
                Semester.user_id == user_id,
                Document.deleted_at.is_(None),
                DocumentVersion.status == "ready",
                DocumentVersion.chunk_count > 0,
                Document.current_version_id == DocumentVersion.id,
            )
        ),
    )

    documents_bytes = (
        session.scalar(
            select(func.coalesce(func.sum(DocumentVersion.file_size), 0)).where(
                DocumentVersion.document_id.in_(
                    select(Document.id).where(Document.user_id == user_id)
                )
            )
        )
        or 0
    )

    vector_count: int | None
    vector_status = "available"
    try:
        from app.rag.indexing.store import get_vector_store

        store = vector_store or get_vector_store()
        vector_count = int(store.count_records(where={"user_id": user_id}))
    except Exception:
        # Never report an invented zero when the physical store cannot be read.
        logger.warning("系统统计：当前用户向量物理记录数不可用")
        vector_count = None
        vector_status = "unavailable"

    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    next_day = today + timedelta(days=1)
    start_iso = today.strftime("%Y-%m-%dT%H:%M:%SZ")
    end_iso = next_day.strftime("%Y-%m-%dT%H:%M:%SZ")
    today_runs = (
        select(AgentRun.user_id, AgentRun.llm_call_count, AgentRun.total_tokens).where(
            AgentRun.user_id == user_id,
            AgentRun.created_at >= start_iso,
            AgentRun.created_at < end_iso,
        )
    ).subquery()
    recorded_calls = int(
        session.scalar(select(func.coalesce(func.sum(today_runs.c.llm_call_count), 0))) or 0
    )
    recorded_tokens = int(
        session.scalar(select(func.coalesce(func.sum(today_runs.c.total_tokens), 0))) or 0
    )

    return {
        "semesters": semesters,
        "courses": courses,
        "documents": documents,
        "document_versions": versions,
        "chunks": chunks,
        "concepts": concepts,
        "relations": relations,
        "sessions": sessions,
        "messages": messages,
        "storage": {
            "documents_bytes": int(documents_bytes),
            # Physical records in Chroma filtered by trusted user metadata.
            # "searchable_chunk_count" is the SQLite READY/current gate count.
            "vector_count": vector_count,
            "vector_records": vector_count,
            "vector_count_status": vector_status,
            "searchable_chunk_count": searchable_chunks,
        },
        "today": {
            # Recorded attempts include failed/retried/test-double runs, so this
            # is NOT a real-billing count. Paid count has no trustworthy per-user
            # ledger yet and is explicitly unavailable (null), never fabricated 0.
            "llm_calls": recorded_calls,
            "recorded_llm_calls": recorded_calls,
            "total_tokens": recorded_tokens,
            "actual_paid_calls": None,
            "actual_paid_calls_status": "unavailable",
            "actual_paid_calls_reason": "尚无按用户隔离的真实付费调用审计账本；AgentRun 包含离线/失败记录。",
        },
    }


def build_settings() -> dict[str, object]:
    """组装配置状态（**脱敏**，不含任何密钥明文）。

    Returns:
        与契约 `SystemSettings` 结构一致的字典。
    """
    return {
        "app_env": settings.APP_ENV
        if settings.APP_ENV in {"development", "production"}
        else "development",
        "deepseek": {
            "configured": settings.has_deepseek_key,
            "key_masked": settings.deepseek_key_masked,
            "base_url": settings.DEEPSEEK_BASE_URL,
            "model": settings.DEEPSEEK_MODEL,
            "timeout_seconds": float(settings.DEEPSEEK_TIMEOUT),
            "max_retries": settings.DEEPSEEK_MAX_RETRIES,
        },
        "embedding": {
            "model": settings.EMBEDDING_MODEL,
            "device": "cuda" if _embedding_device_is_cuda() else "cpu",
            "batch_size": settings.EMBEDDING_BATCH_SIZE,
            "dim": settings.EMBEDDING_DIM or 0,
        },
        "retrieval": {
            "top_k_vector": settings.TOP_K_VECTOR,
            "top_k_bm25": settings.TOP_K_BM25,
            "top_n": settings.TOP_N,
            "rrf_k": settings.RRF_K,
        },
        "agent": {
            "max_tool_calls": settings.AGENT_MAX_TOOL_CALLS,
            "max_retries": settings.AGENT_MAX_RETRIES,
            "toolcall_mode": "auto",
        },
        "limits": {
            "max_upload_mb": _max_upload_mb(),
            "daily_call_limit": settings.DEEPSEEK_DAILY_CALL_LIMIT,
        },
    }


def _max_upload_mb() -> int:
    """上传大小上限（MB）。"""
    from app.core import constants as C

    return C.DEFAULT_MAX_UPLOAD_MB


def _embedding_device_is_cuda() -> bool:
    """判断 Embedding 推理设备是否为 GPU。

    ★ 只读阶段五写入的验证记录，**不加载模型、不执行推理**。
      记录不存在时如实返回 CPU（不做乐观假设）。
    """
    from app.services import health_service

    record = health_service._load_embedding_verification()
    if not record:
        return False
    return str(record.get("device", "")).lower().startswith("cuda")


__all__ = ["build_settings", "build_stats"]
