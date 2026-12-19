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
        "**注意**：本接口如实反映当前就绪度，不谎报。\n\n"
        "- `database`：可连接为 ok；`initialized` 依据必要表及关键列是否齐全\n"
        "- `vector_store`：只读探活，不创建集合；集合不存在时为 degraded\n"
        "- `embedding_model`：区分服务不可达 / 模型缺失 / 已实测出向量\n"
        "- `llm`：区分未配置 / 已配置未验证 / 已验证成功 / 已验证失败\n\n"
        "本接口**不会**调用付费 API，也不会执行 Embedding 推理。"
    ),
)
def get_health() -> HealthResponse:
    """执行健康检查。

    HTTP 状态码恒为 200（契约约定），就绪度由响应体 `status` 表达。
    """
    return health_service.build_health()
