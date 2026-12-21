"""通用 Pydantic 模型：分页信封、错误响应、枚举。

严格对齐 `docs/contracts/openapi.yaml` 的 `components.schemas`：
- `ErrorResponse`
- `PageMeta`
- 各类分页 `*Page`（`allOf: [PageMeta, {items}]`）

★ 契约中分页信封是**扁平**的（`{items, total, page, page_size, total_pages}`），
   不是 `{data: {...}}` 嵌套结构。本文件按契约实现。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core import constants as C


class ApiModel(BaseModel):
    """所有 API 模型的基类。

    ★ `from_attributes=True` 允许直接从 ORM 对象构造（`model_validate(obj)`）。
    """

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ErrorDetail(ApiModel):
    """错误详情（契约 `ErrorResponse.error`）。"""

    code: str = Field(description="稳定错误码，见 07-api-contract.md §1.5")
    message: str = Field(description="面向用户的错误描述（已脱敏，不含密钥与路径）")
    details: dict[str, Any] | None = None
    request_id: str


class ErrorResponse(ApiModel):
    """统一错误响应。"""

    error: ErrorDetail


class PageMeta(ApiModel):
    """分页元信息（契约 `PageMeta`）。"""

    total: int
    page: int
    page_size: int
    total_pages: int


class Page[ItemT](ApiModel):
    """通用分页信封。

    Attributes:
        items: 当前页数据。
        total: 总条数。
        page: 当前页码（1 起）。
        page_size: 每页条数。
        total_pages: 总页数。
    """

    items: list[ItemT]
    total: int
    page: int
    page_size: int
    total_pages: int

    @classmethod
    def build(
        cls,
        items: list[ItemT],
        *,
        total: int,
        page: int,
        page_size: int,
    ) -> Page[ItemT]:
        """按总数与分页参数构造信封。

        Args:
            items: 当前页数据。
            total: 总条数。
            page: 当前页码。
            page_size: 每页条数。

        Returns:
            分页信封。
        """
        total_pages = (total + page_size - 1) // page_size if page_size > 0 else 0
        return cls(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )


class EmptyPage(Page[Any]):
    """空分页（用于暂未实现的列表接口，明确返回空而不是伪造数据）。"""

    @classmethod
    def empty(
        cls, *, page: int = C.DEFAULT_PAGE, page_size: int = C.DEFAULT_PAGE_SIZE
    ) -> EmptyPage:
        """构造空分页。"""
        return cls(items=[], total=0, page=page, page_size=page_size, total_pages=0)


__all__ = [
    "ApiModel",
    "EmptyPage",
    "ErrorDetail",
    "ErrorResponse",
    "Page",
    "PageMeta",
]
