"""API v1 路由汇总。"""

from __future__ import annotations

from app.api.v1 import health
from fastapi import APIRouter

api_router = APIRouter()
api_router.include_router(health.router)

__all__ = ["api_router"]
