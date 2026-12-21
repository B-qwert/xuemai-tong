"""学期相关 Pydantic 模型。

严格对齐 `docs/contracts/openapi.yaml`：
- `Semester` / `SemesterCreate` / `SemesterUpdate` / `SemesterPage`

★ 校验规则（与契约及 07 §3.2 一致）：
   - `name`: 1~100 字符
   - `academic_year`: `^\\d{4}-\\d{4}$`
   - `term_no`: 1 / 2 / 3
   - `start_date` / `end_date`: `YYYY-MM-DD`
   - `end_date >= start_date`（跨字段校验，返回 400 VALIDATION_ERROR）
   - `note`: ≤ 500 字符

★ `SemesterUpdate` 的语义：**部分更新**（PATCH）。
   - 未提供的字段不修改（用 `model_fields_set` 判断，而不是判断是否为 None）。
   - 显式传 `null` 与不传的区别：契约中 `note`/`start_date`/`end_date` 可为 null，
     因此显式传 null 表示"清空"。
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import Field, field_validator, model_validator

from app.core.exceptions import ValidationFailedError
from app.schemas.common import ApiModel, Page

#: 学年格式 `YYYY-YYYY`
ACADEMIC_YEAR_PATTERN = re.compile(r"^\d{4}-\d{4}$")


def _validate_date_order(start: str | None, end: str | None) -> None:
    """校验 `end_date >= start_date`。

    Args:
        start: 开始日期字符串（`YYYY-MM-DD`）。
        end: 结束日期字符串（`YYYY-MM-DD`）。

    Raises:
        ValidationFailedError: 日期区间倒置。
    """
    if start is None or end is None:
        return
    if end < start:
        raise ValidationFailedError(
            "end_date 必须晚于或等于 start_date",
            details={"field": "end_date", "reason": "end_date 必须晚于或等于 start_date"},
        )


class SemesterBase(ApiModel):
    """学期公共字段。"""

    name: str = Field(min_length=1, max_length=100, description="显示名")
    academic_year: str = Field(description="学年，格式 YYYY-YYYY")
    term_no: int = Field(description="学期序号：1 上 / 2 下 / 3 短学期")
    start_date: date | None = Field(default=None, description="开始日期")
    end_date: date | None = Field(default=None, description="结束日期")
    note: str | None = Field(default=None, max_length=500, description="备注")

    @field_validator("academic_year")
    @classmethod
    def _check_academic_year(cls, value: str) -> str:
        """校验学年格式。"""
        text = value.strip()
        if not ACADEMIC_YEAR_PATTERN.match(text):
            raise ValueError("academic_year 必须形如 2024-2025")
        start_year, end_year = (int(part) for part in text.split("-"))
        if end_year != start_year + 1:
            raise ValueError("academic_year 的结束年份必须比开始年份大 1")
        return text

    @field_validator("term_no")
    @classmethod
    def _check_term_no(cls, value: int) -> int:
        """校验学期序号。"""
        if value not in (1, 2, 3):
            raise ValueError("term_no 必须是 1、2 或 3")
        return value

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """去掉首尾空白并拒绝纯空白。"""
        text = value.strip()
        if not text:
            raise ValueError("name 不能为空")
        return text


class SemesterCreate(SemesterBase):
    """创建学期请求体（契约 `SemesterCreate`）。"""

    @model_validator(mode="after")
    def _check_range(self) -> SemesterCreate:
        """跨字段校验日期区间。"""
        _validate_date_order(
            self.start_date.isoformat() if self.start_date else None,
            self.end_date.isoformat() if self.end_date else None,
        )
        return self


class SemesterUpdate(ApiModel):
    """更新学期请求体（契约 `SemesterUpdate`，全部字段可选）。

    ★ 只更新请求体中**显式出现**的字段（`model_fields_set`）。
    """

    name: str | None = Field(default=None, min_length=1, max_length=100)
    start_date: date | None = None
    end_date: date | None = None
    note: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        """去掉首尾空白并拒绝纯空白。"""
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("name 不能为空")
        return text


class SemesterOut(ApiModel):
    """学期响应对象（契约 `Semester`）。"""

    id: str
    name: str
    academic_year: str
    term_no: int
    start_date: date | None = None
    end_date: date | None = None
    note: str | None = None
    course_count: int = 0
    document_count: int = 0
    created_at: str
    updated_at: str


class SemesterPage(Page[SemesterOut]):
    """学期分页响应（契约 `SemesterPage`）。"""


__all__ = [
    "ACADEMIC_YEAR_PATTERN",
    "SemesterCreate",
    "SemesterOut",
    "SemesterPage",
    "SemesterUpdate",
]
