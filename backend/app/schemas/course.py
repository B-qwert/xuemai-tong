"""课程相关 Pydantic 模型。

严格对齐 `docs/contracts/openapi.yaml`：
- `Course` / `CourseCreate` / `CourseUpdate` / `CoursePage`

★ 校验规则（与契约及 07 §3.3 一致）：
   - `name`: 1~100 字符，同学期内唯一
   - `code`: ≤ 50
   - `teacher`: ≤ 50
   - `credit`: > 0 且 ≤ 20
   - `sort_order`: 整数，默认 0
   - `description`: ≤ 1000

★ `CourseUpdate` **不含** `semester_id`：契约明确"不支持跨学期移动"。
"""

from __future__ import annotations

from pydantic import Field, field_validator

from app.schemas.common import ApiModel, Page


class CourseBase(ApiModel):
    """课程公共字段。"""

    name: str = Field(min_length=1, max_length=100, description="课程名")
    code: str | None = Field(default=None, max_length=50, description="课程代码")
    teacher: str | None = Field(default=None, max_length=50, description="任课教师")
    credit: float | None = Field(default=None, gt=0, le=20, description="学分")
    sort_order: int = Field(default=0, description="显示顺序")
    description: str | None = Field(default=None, max_length=1000, description="课程简介")

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """去掉首尾空白并拒绝纯空白。"""
        text = value.strip()
        if not text:
            raise ValueError("name 不能为空")
        return text

    @field_validator("code", "teacher")
    @classmethod
    def _normalize_optional_text(cls, value: str | None) -> str | None:
        """空字符串归一为 None（契约中"无"用 null 表示）。"""
        if value is None:
            return None
        text = value.strip()
        return text or None


class CourseCreate(CourseBase):
    """创建课程请求体（契约 `CourseCreate`）。"""

    semester_id: str = Field(min_length=1, description="所属学期 ID")


class CourseUpdate(ApiModel):
    """更新课程请求体（契约 `CourseUpdate`，全部字段可选）。

    ★ **不含** `semester_id`：不支持跨学期移动。
    """

    name: str | None = Field(default=None, min_length=1, max_length=100)
    code: str | None = Field(default=None, max_length=50)
    teacher: str | None = Field(default=None, max_length=50)
    credit: float | None = Field(default=None, gt=0, le=20)
    sort_order: int | None = None
    description: str | None = Field(default=None, max_length=1000)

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


class CourseOut(ApiModel):
    """课程响应对象（契约 `Course`）。"""

    id: str
    semester_id: str
    semester_name: str | None = None
    name: str
    code: str | None = None
    teacher: str | None = None
    credit: float | None = None
    sort_order: int = 0
    description: str | None = None
    document_count: int = 0
    concept_count: int = 0
    created_at: str
    updated_at: str


class CoursePage(Page[CourseOut]):
    """课程分页响应（契约 `CoursePage`）。"""


__all__ = ["CourseCreate", "CourseOut", "CoursePage", "CourseUpdate"]
