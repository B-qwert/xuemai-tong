"""健康检查路由。

路径与响应结构严格对齐 docs/contracts/openapi.yaml：
  GET /api/v1/health
"""

from __future__ import annotations

from app.schemas.health import HealthResponse
from app.services import health_service
from fastapi import APIRouter

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="健康检查",
    description=(
        "返回数据库、向量库、向量模型、LLM 四个组件的状态。"
        "任一异常时 `status` 为 `degraded`，HTTP 仍为 200。\n\n"
        "**注意**：本接口如实反映当前就绪度。阶段四尚未安装 AI 依赖、"
        "未初始化数据库表，因此 `vector_store` / `embedding_model` 为 degraded，"
        "未配置密钥时 `llm` 为 error。这是正确状态，不是故障。"
    ),
)
def get_health() -> HealthResponse:
    """执行健康检查。

    HTTP 状态码恒为 200（契约约定），就绪度由响应体 `status` 表达。
    """
    return health_service.build_health()
