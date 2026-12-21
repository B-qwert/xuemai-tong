"""`courses` 表 —— 课程。

对应 `docs/architecture/03-database-design.md` §3.2。

业务规则：
- `semester_id` 必须存在（`ON DELETE RESTRICT`：学期下有课程时禁止删除学期）。
- `UNIQUE(semester_id, name)`：同一学期内课程名唯一。
- 删除课程时若有未删除文档 → 409（service 层检查）。
- `user_id` 为冗余列（与 semester 一致），便于直接过滤而无需 JOIN。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_LONG,
    LEN_NAME,
    LEN_SHORT,
    Base,
    iso_now_column,
    uuid_pk,
)

if TYPE_CHECKING:
    from app.models.document import Document
    from app.models.semester import Semester


class Course(Base):
    """课程（归属学期）。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（冗余列，P0 固定默认用户）。
        semester_id: 所属学期（`ON DELETE RESTRICT`）。
        name: 课程名。
        code: 课程代码（可选）。
        teacher: 任课教师（可选）。
        credit: 学分（> 0 且 ≤ 20）。
        sort_order: 显示顺序。
        description: 课程简介。
        created_at: 创建时间。
        updated_at: 更新时间。
    """

    __tablename__ = "courses"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    semester_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("semesters.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    code: Mapped[str | None] = mapped_column(String(LEN_SHORT), nullable=True)
    teacher: Mapped[str | None] = mapped_column(String(LEN_SHORT), nullable=True)
    credit: Mapped[float | None] = mapped_column(Float, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    description: Mapped[str | None] = mapped_column(String(LEN_LONG), nullable=True)
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    semester: Mapped[Semester] = relationship(back_populates="courses", lazy="raise")
    documents: Mapped[list[Document]] = relationship(
        back_populates="course",
        lazy="raise",
        cascade="save-update, merge",
    )

    __table_args__ = (
        UniqueConstraint("semester_id", "name", name="ux_courses_sem_name"),
        CheckConstraint(
            "credit IS NULL OR (credit > 0 AND credit <= 20)", name="ck_courses_credit"
        ),
        Index("ix_courses_user", "user_id"),
        Index("ix_courses_semester", "semester_id", "sort_order"),
    )


__all__ = ["Course"]
