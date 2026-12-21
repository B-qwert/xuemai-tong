"""系统路由：统计概览与配置状态。

严格对齐 `docs/contracts/openapi.yaml`：
- `GET /api/v1/system/stats`    统计概览
- `GET /api/v1/system/settings` 配置状态（脱敏，**只读**）

★ 本模块**不提供**任何修改密钥的接口（契约明确只读）。
"""

from __future__ import annotations

from typing import Any

from app.api.deps import CurrentUserDep, DbSession
from app.services import system_service
from fastapi import APIRouter

router = APIRouter(prefix="/system", tags=["system"])


@router.get(
    "/stats",
    summary="统计概览",
    description="返回当前用户的学期/课程/文档/块/概念/会话等计数。所有计数均按用户过滤。",
)
def get_system_stats(db: DbSession, user: CurrentUserDep) -> dict[str, Any]:
    """统计概览。"""
    return system_service.build_stats(db, user_id=user.id)


@router.get(
    "/settings",
    summary="获取配置状态（脱敏）",
    description=(
        "返回当前生效的配置。**不返回任何密钥明文**，仅返回 `deepseek.configured` "
        "与 `deepseek.key_masked`。本接口只读，不支持通过 API 修改密钥。"
    ),
)
def get_system_settings() -> dict[str, Any]:
    """配置状态（脱敏）。"""
    return system_service.build_settings()


__all__ = ["router"]
