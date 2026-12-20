"""`agent_runs` 与 `agent_steps` 表 —— 智能体执行记录与步骤。

对应 `docs/architecture/03-database-design.md` §3.13 / §3.14，以及
`docs/architecture/05-agent-design.md` §4.6.2（降级原因枚举）。

★ 能力边界（必须如实保留）：
   - `agent_steps.output_summary` 只存**摘要**（如"召回 8 条片段"），
     **不存**模型隐藏推理、**不存**完整 prompt。
   - `input_json` 必须脱敏（query 截断至 200 字符）。
   - 本阶段只建表与查询入口，不实现 LangGraph 正式工作流。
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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_MEDIUM,
    LEN_NOTE,
    LEN_ULID_ID,
    Base,
    enum_check,
    iso_now_column,
    iso_nullable_column,
)

if TYPE_CHECKING:
    pass

#: 执行状态枚举（与 openapi `AgentRunStatus` 一致）
RUN_STATUSES: tuple[str, ...] = ("running", "succeeded", "failed", "degraded")
#: 意图枚举（与 openapi `AgentIntent` 一致）
AGENT_INTENTS: tuple[str, ...] = ("search", "trace", "compare", "locate", "apply", "chat")
#: 降级原因枚举（与 03 §12 / 05 §4.6.2 一致）
DEGRADED_REASONS: tuple[str, ...] = (
    "llm_timeout",
    "llm_unavailable",
    "no_api_key",
    "budget_exceeded",
    "tool_failed",
    "tool_budget_exceeded",
    "timeout",
    "insufficient_evidence",
    "none",
)
#: 步骤类型枚举（与 openapi `StepType` 一致）
STEP_TYPES: tuple[str, ...] = ("node", "tool", "llm", "retrieval")
#: 步骤状态枚举（与 openapi `StepStatus` 一致）
STEP_STATUSES: tuple[str, ...] = ("running", "succeeded", "failed", "skipped")


class AgentRun(Base):
    """智能体执行记录（一次问答）。

    Attributes:
        id: 主键，格式 `run_<ulid>`。
        user_id: 归属用户。
        session_id: 会话（`ON DELETE CASCADE`）。
        user_message_id: 触发消息（`ON DELETE SET NULL`）。
        assistant_message_id: 产出消息（`ON DELETE SET NULL`）。
        intent: 识别出的意图。
        plan_json: 规划结果 JSON。
        status: 执行状态。
        tool_call_count: 工具调用次数。
        retry_count: 证据不足重试次数。
        llm_call_count: LLM 调用次数。
        total_tokens: 总 token。
        total_latency_ms: 总耗时。
        degraded_reason: 降级原因。
        created_at: 创建时间。
        finished_at: 结束时间。
    """

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(LEN_ULID_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    user_message_id: Mapped[str | None] = mapped_column(
        String(LEN_ID), ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True
    )
    assistant_message_id: Mapped[str | None] = mapped_column(
        String(LEN_ID), ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True
    )
    intent: Mapped[str | None] = mapped_column(String(20), nullable=True)
    plan_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running", server_default="running"
    )
    tool_call_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    llm_call_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    degraded_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[str] = iso_now_column()
    finished_at: Mapped[str | None] = iso_nullable_column()

    steps: Mapped[list[AgentStep]] = relationship(
        back_populates="run",
        lazy="raise",
        cascade="save-update, merge",
        order_by="AgentStep.step_index",
    )

    __table_args__ = (
        enum_check("ck_runs_status", "status", RUN_STATUSES),
        CheckConstraint(
            "intent IS NULL OR intent IN ('search', 'trace', 'compare', 'locate', 'apply', 'chat')",
            name="ck_runs_intent",
        ),
        CheckConstraint(
            "degraded_reason IS NULL OR degraded_reason IN "
            "('llm_timeout', 'llm_unavailable', 'no_api_key', 'budget_exceeded', "
            "'tool_failed', 'tool_budget_exceeded', 'timeout', "
            "'insufficient_evidence', 'none')",
            name="ck_runs_degraded_reason",
        ),
        CheckConstraint("tool_call_count >= 0", name="ck_runs_tool_calls"),
        CheckConstraint("llm_call_count >= 0", name="ck_runs_llm_calls"),
        Index("ix_runs_session", "session_id", "created_at"),
        Index("ix_runs_status", "status"),
        Index("ix_runs_user", "user_id"),
    )


class AgentStep(Base):
    """执行步骤（节点/工具调用明细）。

    Attributes:
        id: 主键（UUID v4）。
        run_id: 所属执行（`ON DELETE CASCADE`）。
        step_index: 步骤序号（0 起，同执行内唯一）。
        step_type: 步骤类型。
        node_name: LangGraph 节点名。
        tool_name: 工具名。
        input_json: 输入参数（**已脱敏**）。
        output_summary: 输出摘要（**不含全文，不含隐藏推理**）。
        status: 状态。
        latency_ms: 耗时。
        prompt_tokens: 提示 token 数。
        completion_tokens: 生成 token 数。
        error_message: 错误（脱敏）。
        created_at: 创建时间。
    """

    __tablename__ = "agent_steps"

    id: Mapped[str] = mapped_column(String(LEN_ID), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(LEN_ULID_ID), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(20), nullable=False)
    node_name: Mapped[str | None] = mapped_column(String(LEN_MEDIUM), nullable=True)
    tool_name: Mapped[str | None] = mapped_column(String(LEN_MEDIUM), nullable=True)
    input_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_summary: Mapped[str | None] = mapped_column(String(LEN_NOTE), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running", server_default="running"
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(LEN_NOTE), nullable=True)
    created_at: Mapped[str] = iso_now_column()

    run: Mapped[AgentRun] = relationship(back_populates="steps", lazy="raise")

    __table_args__ = (
        UniqueConstraint("run_id", "step_index", name="ux_steps_run_index"),
        enum_check("ck_steps_step_type", "step_type", STEP_TYPES),
        enum_check("ck_steps_status", "status", STEP_STATUSES),
        CheckConstraint("step_index >= 0", name="ck_steps_index"),
        Index("ix_steps_run", "run_id", "step_index"),
        Index("ix_steps_tool", "tool_name"),
    )


__all__ = [
    "AGENT_INTENTS",
    "DEGRADED_REASONS",
    "RUN_STATUSES",
    "STEP_STATUSES",
    "STEP_TYPES",
    "AgentRun",
    "AgentStep",
]
