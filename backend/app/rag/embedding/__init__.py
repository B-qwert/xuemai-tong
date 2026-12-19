"""Embedding 模块导出与工厂。

业务代码应通过 `get_embedding_provider()` 获取实例，不直接构造具体实现。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.rag.embedding.ollama_provider import (
    DEFAULT_QUERY_INSTRUCTION,
    EmbeddingProvider,
    EmbeddingResponseError,
    EmbeddingResult,
    EmbeddingServiceError,
    OllamaEmbeddingProvider,
    build_query_text,
)

if TYPE_CHECKING:
    from app.core.config import Settings

__all__ = [
    "DEFAULT_QUERY_INSTRUCTION",
    "EmbeddingProvider",
    "EmbeddingResponseError",
    "EmbeddingResult",
    "EmbeddingServiceError",
    "OllamaEmbeddingProvider",
    "build_query_text",
    "get_embedding_provider",
]


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """按配置构造 Embedding Provider。

    ★ 阶段五只实现 Ollama。`embedding-local`（Sentence Transformers）
    仅保留设计，未实现，未安装依赖。

    Args:
        settings: 应用配置；为 None 时使用全局 settings。

    Returns:
        EmbeddingProvider 实例。

    Raises:
        ValueError: 配置了未实现的 provider。
    """
    if settings is None:
        from app.core.config import settings as global_settings

        settings = global_settings

    provider_name = settings.EMBEDDING_PROVIDER.lower()

    if provider_name == "ollama":
        return OllamaEmbeddingProvider(
            base_url=settings.OLLAMA_BASE_URL,
            model=settings.EMBEDDING_MODEL,
            timeout=settings.EMBEDDING_TIMEOUT,
            batch_size=settings.EMBEDDING_BATCH_SIZE,
        )

    msg = (
        f"未实现的 Embedding provider: {provider_name!r}。"
        f"阶段五仅支持 'ollama'；本地备用方案（sentence-transformers）"
        f"需安装 embedding-local 依赖组后单独实现。"
    )
    raise ValueError(msg)
