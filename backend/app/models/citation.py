"""`citations` 表 —— 引用（回答的证据指针）。

对应 `docs/architecture/03-database-design.md` §3.12，以及：
- §9.8 历史引用快照与版本可追溯（★ 硬约束）
- §11 引用可追溯性保证

★ 快照冗余是**设计意图**，不是冗余错误：
   `document_title` / `semester_name` / `course_name` / `quote` 在引用创建时快照，
   即使原文被删除，历史引用仍可展示（标记 `is_valid=0`）。
   **禁止**因文档删除而让历史引用变成空白或报错。

★ `citation_index` 与答案文本中的 `[n]` 严格一一对应，由后端生成，模型无权指定。

★ 第三轮变更（2026-12-20，队长批准"决策二"）：来源外键从
   `ON DELETE CASCADE` 改为 **可空 + `ON DELETE SET NULL`**。

   原因：原设计把 `document_id`/`version_id` 设为 CASCADE，与 §8.3 / §9.8
   "物理删除保留引用快照"直接冲突——硬删除资料时引用会被数据库**静默删除**，
   历史回答的 `[n]` 全部失去依据，违反"引用是历史事实，不可回溯修改"。

   新策略（三层）：
   1. **外键层**：`document_id` / `version_id` / `course_id` / `semester_id`
      改为可空 `SET NULL`，删除来源时保留引用行，只把指针置空。
   2. **快照层**：`document_title` / `course_name` / `semester_name` / `quote`
      / `page_no` / `section_path` / `version_no` 等字段在创建时快照，
      指针失效后仍能完整展示"当时引用的是什么"。
   3. **状态层**：`is_valid=0` 表示证据已失效；`source_available` 字段
      显式记录"引用创建时来源是否可访问"，避免事后伪造可用状态。

   ★ 为什么 `message_id` 仍为 CASCADE：
     引用依附于回答消息。用户删除整个会话时，回答与其引用应一起删除
     （会话删除是用户主动放弃该段历史），这与"删除**资料**不删引用"是
     两个不同场景。设计 §8.3 也只在"文档/版本"维度要求保留引用。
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
    LEN_NAME,
    LEN_ULID_ID,
    Base,
    bool_check,
    bool_int_column,
    iso_now_column,
)

if TYPE_CHECKING:
    from app.models.chat import ChatMessage

#: 相关度定性分档（**不是** RRF 分数，禁止展示为百分比 —— INV-4）
RELEVANCE_LEVELS: tuple[str, ...] = ("high", "medium", "low")
#: 引用原文长度上限（与 §3.12 一致）
MAX_QUOTE_LENGTH = 500


class Citation(Base):
    """引用（回答中的 `[n]` 对应的证据）。

    Attributes:
        id: 主键，格式 `cit_<ulid>`。
        user_id: 归属用户（冗余列，便于"我的引用"统计）。
        message_id: 所属回答消息（`ON DELETE CASCADE`；删会话才删引用）。
        citation_index: 引用编号（1 起），对应答案中的 `[n]`。
        chunk_id: 来源块（`ON DELETE SET NULL`，块删了快照仍在）。
        version_id: 来源版本（`ON DELETE SET NULL`，第三轮由 CASCADE 改）。
        document_id: 来源文档（`ON DELETE SET NULL`，第三轮由 CASCADE 改）。
        semester_id: 学期（`ON DELETE SET NULL`，冗余）。
        course_id: 课程（`ON DELETE SET NULL`，冗余）。
        document_title: 文档标题快照。
        semester_name: 学期名快照。
        course_name: 课程名快照。
        version_no: 版本号快照（第三轮新增，设计 §9.8 要求）。
        page_no: 页码（PDF 有效）。
        section_path: 章节路径。
        quote: 引用原文（≤ 500 字符，用于高亮与校验）。
        char_offset_start: 块内起始偏移。
        char_offset_end: 块内结束偏移。
        relevance: 相关度定性分档（**不是**可信度）。
        is_valid: 证据是否仍有效（0/1）。
        source_available: 引用创建时来源是否可访问（0/1，第三轮新增）。
        created_at: 创建时间。
    """

    __tablename__ = "citations"

    id: Mapped[str] = mapped_column(String(LEN_ULID_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    message_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False
    )
    citation_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_id: Mapped[str | None] = mapped_column(
        String(LEN_MEDIUM), ForeignKey("chunks.id", ondelete="SET NULL"), nullable=True
    )
    # ★ 第三轮：来源指针全部改为可空 SET NULL（原为 NOT NULL CASCADE）。
    #   删除资料时保留引用行，只把指针置空，靠快照字段继续展示。
    version_id: Mapped[str | None] = mapped_column(
        String(LEN_ID), ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(LEN_ID), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    semester_id: Mapped[str | None] = mapped_column(
        String(LEN_ID), ForeignKey("semesters.id", ondelete="SET NULL"), nullable=True
    )
    course_id: Mapped[str | None] = mapped_column(
        String(LEN_ID), ForeignKey("courses.id", ondelete="SET NULL"), nullable=True
    )
    document_title: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    semester_name: Mapped[str | None] = mapped_column(String(LEN_NAME), nullable=True)
    course_name: Mapped[str | None] = mapped_column(String(LEN_NAME), nullable=True)
    # ★ 第三轮新增快照字段：版本号（设计 §9.8 明确要求，原实现缺失）
    version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ★ 第三轮新增：引用创建时来源是否可访问。
    #   用于区分"当时就不可用"与"后来被删除"，避免伪造来源可用状态。
    source_available: Mapped[int] = bool_int_column(default=True)
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(String(LEN_MEDIUM), nullable=True)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    char_offset_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_offset_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relevance: Mapped[str | None] = mapped_column(String(10), nullable=True)
    is_valid: Mapped[int] = bool_int_column(default=True)
    created_at: Mapped[str] = iso_now_column()

    message: Mapped[ChatMessage] = relationship(back_populates="citations", lazy="raise")

    __table_args__ = (
        UniqueConstraint("message_id", "citation_index", name="ux_citations_msg_idx"),
        CheckConstraint("citation_index >= 1", name="ck_citations_index"),
        CheckConstraint(
            "relevance IS NULL OR relevance IN ('high', 'medium', 'low')",
            name="ck_citations_relevance",
        ),
        bool_check("ck_citations_is_valid", "is_valid"),
        bool_check("ck_citations_source_available", "source_available"),
        Index("ix_citations_message", "message_id"),
        Index("ix_citations_document", "document_id"),
        Index("ix_citations_version", "version_id"),
        Index("ix_citations_user", "user_id"),
    )


__all__ = ["MAX_QUOTE_LENGTH", "RELEVANCE_LEVELS", "Citation"]
