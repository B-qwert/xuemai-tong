"""`system_settings` 表 —— 系统设置（键值配置）。

对应 `docs/architecture/03-database-design.md` §3.17。

★ **禁止存储**：API Key、密码、任何凭据。仅存 UI 偏好（默认页面、图谱布局等）。
   密钥只从环境变量读取，且不落库（AGENTS.md §9.1）。
"""

from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import LEN_MEDIUM, Base, iso_now_column


class SystemSetting(Base):
    """系统设置键值对。

    Attributes:
        key: 配置键（主键）。
        value: 配置值（JSON 或字符串）。
        updated_at: 更新时间。
    """

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(LEN_MEDIUM), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    def __repr__(self) -> str:
        """不打印 value（可能较长）。"""
        return f"<SystemSetting {self.key!r}>"


__all__ = ["SystemSetting"]
