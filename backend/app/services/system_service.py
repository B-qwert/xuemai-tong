"""系统统计与配置状态服务。

对应 `docs/architecture/07-api-contract.md` §3.1.2 / §3.1.3 与
`docs/contracts/openapi.yaml` 的 `SystemStats` / `SystemSettings`。

★ 安全红线：
   - `SystemSettings` **绝不**返回密钥明文，只返回 `configured` 与掩码末 4 位。
   - 掩码逻辑复用 `settings.deepseek_key_masked`（只读本地配置，不发起请求）。
   - 统计接口的**所有** COUNT 都带 `user_id` 条件（03 §16.6.1 U-22）。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models import (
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


def build_stats(session: Session, *, user_id: str) -> dict[str, object]:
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
            # ★ 向量数由 Chroma 提供；本阶段未接入向量流水线，如实返回 0
            "vector_count": 0,
        },
        "today": {
            # ★ LLM 调用统计依赖 agent_runs；本阶段未接入智能体业务流，如实返回 0
            "llm_calls": 0,
            "total_tokens": 0,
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
