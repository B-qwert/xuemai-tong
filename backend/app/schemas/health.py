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
    # ★ 阶段五 H-01 新增（可选，向后兼容）
    expected_tables: int | None = Field(default=None, description="必要表数量（判定基准）")
    missing_tables: list[str] = Field(default_factory=list, description="缺失的必要表名")


class VectorStoreStatus(ComponentStatus):
    """向量库组件状态。"""

    status: ComponentState = ComponentState.DEGRADED
    count: int | None = Field(default=None, description="向量总数")
    # ★ 阶段五 H-02 新增（可选）
    collection_exists: bool | None = Field(
        default=None, description="业务集合是否已创建（只读探测，不创建）"
    )


class EmbeddingModelStatus(ComponentStatus):
    """向量模型组件状态。"""

    status: ComponentState = ComponentState.DEGRADED
    device: str | None = Field(default=None, description="cuda / cpu / None(未加载)")
    model: str | None = Field(default=None, description="模型标识")
    dim: int | None = Field(default=None, description="向量维度（待实测确认）")
    provider: str | None = Field(default=None, description="embedding 提供方")
    # ★ 阶段五 H-03 / H-04 新增（可选）
    service_reachable: bool | None = Field(default=None, description="Ollama 服务是否可达")
    model_present: bool | None = Field(default=None, description="目标模型是否存在于本地")
    verified: bool | None = Field(default=None, description="是否已通过真实推理验证（非仅探活）")
    verified_at: str | None = Field(default=None, description="最近验证时间")
    error: str | None = Field(default=None, description="错误标识，不含敏感内容")
    note: str | None = Field(default=None, description="状态补充说明")


class LLMStatus(ComponentStatus):
    """LLM 组件状态。"""

    status: ComponentState = ComponentState.ERROR
    configured: bool = Field(default=False, description="是否已配置 API Key")
    error: str | None = Field(default=None, description="错误描述，不含密钥内容")
    # ★ 阶段五 H-05 新增（可选）
    verified: bool | None = Field(default=None, description="是否已通过真实调用验证")
    model: str | None = Field(default=None, description="使用的模型标识")
    last_verified_at: str | None = Field(default=None, description="最近验证时间")
    note: str | None = Field(default=None, description="状态补充说明")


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
