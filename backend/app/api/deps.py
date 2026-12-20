"""FastAPI 依赖注入。

设计依据 `docs/architecture/09-project-structure.md` §3.1（`api/deps.py`）。

★ 依赖链：
   `get_db`（core.database）→ `get_current_user`（core.security）→ 路由参数

★ 分页参数在这里统一校验（`page >= 1`、`1 <= page_size <= 100`），
   避免每个路由重复写。契约见 07 §1.4。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.database import get_db
from app.core.security import CurrentUser, resolve_current_user


def get_current_user(db: Annotated[Session, Depends(get_db)]) -> CurrentUser:
    """当前用户依赖（P0 恒返回默认本地用户）。

    ★ **禁止**把 `user_id` 做成路由参数。客户端传入的身份一律不可信。
    """
    return resolve_current_user(db)


@dataclass(frozen=True)
class PageParams:
    """分页参数（已校验）。

    Attributes:
        page: 页码（从 1 开始）。
        page_size: 每页条数（1~100）。
    """

    page: int
    page_size: int

    @property
    def offset(self) -> int:
        """SQL OFFSET。"""
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        """SQL LIMIT。"""
        return self.page_size


def get_page_params(
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = C.DEFAULT_PAGE,
    page_size: Annotated[
        int,
        Query(
            ge=C.MIN_PAGE_SIZE,
            le=C.MAX_PAGE_SIZE,
            description=f"每页条数，{C.MIN_PAGE_SIZE}~{C.MAX_PAGE_SIZE}",
        ),
    ] = C.DEFAULT_PAGE_SIZE,
) -> PageParams:
    """分页参数依赖。"""
    return PageParams(page=page, page_size=page_size)


# 便于路由使用的类型别名
DbSession = Annotated[Session, Depends(get_db)]
CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
Pagination = Annotated[PageParams, Depends(get_page_params)]


__all__ = [
    "CurrentUserDep",
    "DbSession",
    "PageParams",
    "Pagination",
    "get_current_user",
    "get_page_params",
]
