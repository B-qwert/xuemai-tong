"""`users` 表 —— 用户（P0 单用户，P1 多用户预留）。

对应 `docs/architecture/03-database-design.md` §3.18 与 §16.2。

★ P0 行为：
   - 表必须存在（避免 P1 时对 18 张表做大规模迁移）。
   - 只插入一行固定默认用户（`00000000-0000-4000-8000-000000000001`）。
   - `password_hash` 为 NULL；**禁止**存明文；**禁止**通过任何 API 暴露该字段。
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    LEN_ID,
    LEN_NAME,
    Base,
    bool_int_column,
    iso_now_column,
    iso_nullable_column,
)


class User(Base):
    """用户。

    Attributes:
        id: 主键（UUID v4；P0 为固定默认用户 ID）。
        username: 登录名（3~32 字符，唯一；P0 固定 `local`）。
        password_hash: Argon2id 哈希（P0 为 None；**绝不**对外暴露）。
        display_name: 显示名。
        is_active: 是否启用（0/1）。
        created_at: 创建时间（UTC ISO）。
        updated_at: 更新时间（UTC ISO）。
        last_login_at: 最后登录时间（P0 为 None）。
    """

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(LEN_ID), primary_key=True)
    username: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(LEN_NAME), nullable=True)
    is_active: Mapped[int] = bool_int_column(default=True)
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)
    last_login_at: Mapped[str | None] = iso_nullable_column()

    __table_args__ = (
        CheckConstraint("length(username) BETWEEN 3 AND 32", name="ck_users_username_len"),
        CheckConstraint("is_active IN (0, 1)", name="ck_users_is_active"),
        Index("ux_users_username", "username", unique=True),
    )

    def __repr__(self) -> str:
        """不打印 username 之外的信息（避免密码哈希进日志）。"""
        return f"<User {self.id!r} username={self.username!r}>"

    @property
    def is_active_bool(self) -> bool:
        """`is_active` 的布尔视图。"""
        return bool(self.is_active)


__all__ = ["User"]
