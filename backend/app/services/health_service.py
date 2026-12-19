"""健康检查服务。

核心原则（★ 必须如实反映状态）：
1. 未初始化数据库 → database.status = error，而不是 ok。
2. 未安装 ChromaDB → vector_store.status = degraded，而不是 ok。
3. 未验证 Embedding → embedding_model.status = degraded，不谎报 ok。
4. 未配置 API Key → llm.status = error，configured = false。
5. "服务存活"与"AI 系统就绪"必须区分：整体 status 反映真实就绪度。

本阶段（阶段四）只做工程骨架，因此除 database 外的组件
基本都是 degraded/error —— 这是**正确的诚实状态**，不是缺陷。
"""

from __future__ import annotations

import time
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.schemas.health import (
    ComponentState,
    DatabaseStatus,
    EmbeddingModelStatus,
    HealthComponents,
    HealthResponse,
    LLMStatus,
    VectorStoreStatus,
)

logger = get_logger(__name__)


def _timed(func):
    """执行并返回 (结果, 耗时毫秒)。"""
    start = time.perf_counter()
    result = func()
    elapsed = int((time.perf_counter() - start) * 1000)
    return result, elapsed


def check_database() -> DatabaseStatus:
    """检查 SQLite 数据库状态。

    阶段四只验证：文件路径可解析、能否建立连接、表是否已创建。
    未创建表 → initialized=False，status 仍为 ok（连接可用）
    但如果连接失败 → status = error。
    """
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.exc import SQLAlchemyError

    def _probe() -> tuple[bool, int, str | None]:
        db_path: Path = settings.SQLITE_PATH
        # 确保父目录存在（不创建数据库文件本身）
        db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                tables = inspect(conn).get_table_names()
            return True, len(tables), None
        finally:
            engine.dispose()

    try:
        (ok, table_count, _err), elapsed = _timed(_probe)
    except SQLAlchemyError as exc:
        logger.warning("数据库健康检查失败: %s", exc)
        return DatabaseStatus(
            status=ComponentState.ERROR,
            initialized=False,
            tables=None,
        )
    except OSError as exc:
        logger.warning("数据库路径不可用: %s", exc)
        return DatabaseStatus(status=ComponentState.ERROR, initialized=False)

    if not ok:
        return DatabaseStatus(
            status=ComponentState.ERROR,
            latency_ms=elapsed,
            initialized=False,
            tables=None,
        )

    # 阶段四：18 张表尚未创建，initialized=False 是预期状态
    return DatabaseStatus(
        status=ComponentState.OK,
        latency_ms=elapsed,
        tables=table_count,
        initialized=table_count >= 18,
    )


def check_vector_store() -> VectorStoreStatus:
    """检查向量库状态。

    阶段四未安装 chromadb → 如实返回 degraded，count=None。
    """
    try:
        import chromadb  # noqa: F401
    except ImportError:
        return VectorStoreStatus(
            status=ComponentState.DEGRADED,
            count=None,
        )

    def _count() -> int:
        import chromadb

        client = chromadb.PersistentClient(path=str(settings.CHROMA_PERSIST_DIR))
        collection = client.get_or_create_collection(settings.CHROMA_COLLECTION)
        return int(collection.count())

    try:
        count, elapsed = _timed(_count)
    except Exception as exc:
        logger.warning("向量库检查失败: %s", exc)
        return VectorStoreStatus(status=ComponentState.ERROR, count=None)

    return VectorStoreStatus(status=ComponentState.OK, latency_ms=elapsed, count=count)


def check_embedding_model() -> EmbeddingModelStatus:
    """检查 Embedding 模型状态。

    阶段四**不执行实际推理**，也不连接 Ollama 做探活（避免无谓调用）。
    如实返回 degraded：模型已由队长部署，但项目侧尚未验证调用能力。
    """
    provider = settings.EMBEDDING_PROVIDER
    return EmbeddingModelStatus(
        status=ComponentState.DEGRADED,
        device=None,
        model=settings.EMBEDDING_MODEL,
        dim=settings.EMBEDDING_DIM,
        provider=provider,
    )


def check_llm() -> LLMStatus:
    """检查 LLM 配置状态。

    ★ 只检查"是否配置了 Key"，**不发起真实 API 调用**（避免产生费用）。
    """
    if not settings.has_deepseek_key:
        return LLMStatus(
            status=ComponentState.ERROR,
            configured=False,
            error="DEEPSEEK_API_KEY not set",
        )

    # 已配置 Key：阶段四不验证连通性，标记 degraded（未验证）
    return LLMStatus(
        status=ComponentState.DEGRADED,
        configured=True,
        error=None,
    )


def build_health() -> HealthResponse:
    """组装完整健康检查响应。"""
    components = HealthComponents(
        database=check_database(),
        vector_store=check_vector_store(),
        embedding_model=check_embedding_model(),
        llm=check_llm(),
    )
    return HealthResponse.build(version=settings.APP_VERSION, components=components)
