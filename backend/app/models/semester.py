"""`semesters` 表 —— 学期。

对应 `docs/architecture/03-database-design.md` §3.1。

业务规则：
- `end_date >= start_date`（**应用层**校验；数据库不建跨列 CHECK，
  因为 SQLite 对 NULL 的比较语义容易让约束"静默通过"）。
- 删除学期时若有课程 → 409（service 层检查，`ON DELETE RESTRICT` 兜底）。
- `UNIQUE(user_id, name)`：P0 等价于全局唯一；P1 支持不同用户同名。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_NAME,
    LEN_NOTE,
    Base,
    date_text_column,
    iso_now_column,
    uuid_pk,
)

if TYPE_CHECKING:
    from app.models.course import Course


class Semester(Base):
    """学期（时间维度容器）。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（P0 固定默认用户；**所有查询必须带此过滤**）。
        name: 显示名，如"2024-2025学年第一学期"。
        academic_year: 学年，如"2024-2025"。
        term_no: 学期序号：1 上 / 2 下 / 3 短学期。
        start_date: 开始日期 `YYYY-MM-DD`。
        end_date: 结束日期 `YYYY-MM-DD`。
        note: 备注。
        created_at: 创建时间。
        updated_at: 更新时间。
    """

    __tablename__ = "semesters"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(9), nullable=False)
    term_no: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[str | None] = date_text_column()
    end_date: Mapped[str | None] = date_text_column()
    note: Mapped[str | None] = mapped_column(String(LEN_NOTE), nullable=True)
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    # 关系：显式 lazy，禁止隐式 N+1（03 §4）
    courses: Mapped[list[Course]] = relationship(
        back_populates="semester",
        lazy="raise",
        cascade="save-update, merge",
    )

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="ux_semesters_user_name"),
        CheckConstraint("term_no IN (1, 2, 3)", name="ck_semesters_term_no"),
        Index("ix_semesters_user", "user_id"),
        Index("ix_semesters_start", "start_date"),
    )


__all__ = ["Semester"]
