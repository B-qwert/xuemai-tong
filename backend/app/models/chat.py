"""`chat_sessions` 与 `chat_messages` 表 —— 会话与消息。

对应 `docs/architecture/03-database-design.md` §3.10 / §3.11。

★ 用户隔离（03 §16.3）：
   - `chat_sessions` 直接带 `user_id`。
   - `chat_messages` **不带** `user_id`，通过 `session_id` JOIN 推导
     （消息表数据量最大，避免冗余列膨胀）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_MEDIUM,
    LEN_NAME,
    Base,
    enum_check,
    iso_now_column,
    uuid_pk,
)

if TYPE_CHECKING:
    from app.models.citation import Citation

#: 消息角色枚举（与 openapi `MessageRole` 一致）
MESSAGE_ROLES: tuple[str, ...] = ("user", "assistant", "system")
#: 消息状态枚举（与 openapi `MessageStatus` 一致）
MESSAGE_STATUSES: tuple[str, ...] = ("streaming", "completed", "failed", "degraded")


class ChatSession(Base):
    """问答会话。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（**所有查询必须带此过滤**）。
        title: 会话标题（首问前 20 字）。
        message_count: 消息数（冗余计数）。
        created_at: 创建时间。
        updated_at: 最后活跃时间。
    """

    __tablename__ = "chat_sessions"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(
        String(LEN_NAME), nullable=False, default="新会话", server_default="新会话"
    )
    message_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="session",
        lazy="raise",
        cascade="save-update, merge",
        order_by="ChatMessage.created_at",
    )

    __table_args__ = (
        CheckConstraint("message_count >= 0", name="ck_sessions_message_count"),
        Index("ix_sessions_updated", "updated_at"),
        Index("ix_sessions_user", "user_id", "updated_at"),
    )


class ChatMessage(Base):
    """会话内消息。

    Attributes:
        id: 主键（UUID v4）。
        session_id: 所属会话（`ON DELETE CASCADE`）。
        role: 角色。
        content: 消息文本。
        status: 状态（`streaming`/`completed`/`failed`/`degraded`）。
        agent_run_id: 关联执行记录（`ON DELETE SET NULL`）。
        token_count: token 数。
        latency_ms: 生成耗时。
        created_at: 创建时间。
    """

    __tablename__ = "chat_messages"

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="completed", server_default="completed"
    )
    agent_run_id: Mapped[str | None] = mapped_column(
        String(LEN_MEDIUM), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = iso_now_column()

    session: Mapped[ChatSession] = relationship(back_populates="messages", lazy="raise")
    citations: Mapped[list[Citation]] = relationship(
        back_populates="message",
        lazy="raise",
        cascade="save-update, merge",
        order_by="Citation.citation_index",
    )

    __table_args__ = (
        enum_check("ck_messages_role", "role", MESSAGE_ROLES),
        enum_check("ck_messages_status", "status", MESSAGE_STATUSES),
        Index("ix_messages_session", "session_id", "created_at"),
        Index("ix_messages_run", "agent_run_id"),
    )


__all__ = ["MESSAGE_ROLES", "MESSAGE_STATUSES", "ChatMessage", "ChatSession"]
