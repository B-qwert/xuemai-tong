"""健康检查响应模型。

严格对齐 docs/contracts/openapi.yaml 的 HealthResponse / ComponentStatus。
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class ComponentState(StrEnum):
    """组件状态枚举（与契约 enum 一致）。"""

    OK = "ok"
    DEGRADED = "degraded"
    ERROR = "error"


class OverallState(StrEnum):
    """整体状态枚举（契约只允许 ok / degraded）。"""

    OK = "ok"
    DEGRADED = "degraded"


class ComponentStatus(BaseModel):
    """单个组件状态基类。"""

    status: ComponentState
    latency_ms: int | None = None


class DatabaseStatus(ComponentStatus):
    """数据库组件状态。"""

    status: ComponentState = ComponentState.ERROR
    # 附加诊断信息（契约未禁止额外字段，但保持最小）
    tables: int | None = Field(default=None, description="已创建的表数量")
    initialized: bool = Field(default=False, description="表结构是否已创建")


class VectorStoreStatus(ComponentStatus):
    """向量库组件状态。"""

    status: ComponentState = ComponentState.DEGRADED
    count: int | None = Field(default=None, description="向量总数")


class EmbeddingModelStatus(ComponentStatus):
    """向量模型组件状态。"""

    status: ComponentState = ComponentState.DEGRADED
    device: str | None = Field(default=None, description="cuda / cpu / None(未加载)")
    model: str | None = Field(default=None, description="模型标识")
    dim: int | None = Field(default=None, description="向量维度（待实测确认）")
    provider: str | None = Field(default=None, description="embedding 提供方")


class LLMStatus(ComponentStatus):
    """LLM 组件状态。"""

    status: ComponentState = ComponentState.ERROR
    configured: bool = Field(default=False, description="是否已配置 API Key")
    error: str | None = Field(default=None, description="错误描述，不含密钥内容")


class HealthComponents(BaseModel):
    """四组件状态集合。"""

    database: DatabaseStatus
    vector_store: VectorStoreStatus
    embedding_model: EmbeddingModelStatus
    llm: LLMStatus


class HealthResponse(BaseModel):
    """健康检查响应。"""

    status: OverallState
    version: str
    timestamp: datetime
    components: HealthComponents

    @classmethod
    def build(
        cls,
        *,
        version: str,
        components: HealthComponents,
    ) -> HealthResponse:
        """根据组件状态推导整体状态。

        规则：任一组件不是 ok → 整体 degraded。
        """
        all_ok = all(
            c.status == ComponentState.OK
            for c in (
                components.database,
                components.vector_store,
                components.embedding_model,
                components.llm,
            )
        )
        return cls(
            status=OverallState.OK if all_ok else OverallState.DEGRADED,
            version=version,
            timestamp=datetime.now(UTC),
            components=components,
        )
