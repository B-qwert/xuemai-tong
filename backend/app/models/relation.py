"""`knowledge_relations` 表 —— 概念间关系。

对应 `docs/architecture/03-database-design.md` §3.8。

★ 核心约束（INV-2）：
   `prerequisite_of` 的 `evidence_chunk_id` **不得为 NULL**，
   且 `judge_method` 必须为 `llm` 或 `manual`。
   本文件在数据库层用 CHECK 约束强制，service 层再做一次显式校验。

★ 本表**只存 5 种概念间关系**：
   `related_to` / `prerequisite_of` / `applied_in` / `evolves_to` / `part_of`。
   另外 3 种（`belongs_to_semester` / `belongs_to_course` / `appears_in`）
   由外键与 `concept_occurrences` 表达，**不得**写入本表。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_MEDIUM,
    Base,
    bool_check,
    bool_int_column,
    enum_check,
    iso_now_column,
)

if TYPE_CHECKING:
    from app.models.concept import Concept

#: 概念间关系类型（仅这 5 种入本表）
RELATION_TYPES: tuple[str, ...] = (
    "related_to",
    "prerequisite_of",
    "applied_in",
    "evolves_to",
    "part_of",
)
#: 判定方法枚举
JUDGE_METHODS: tuple[str, ...] = ("cooccurrence", "embedding", "llm", "rule", "manual")
#: `prerequisite_of` 允许的判定方法（必须有真实证据来源）
PREREQUISITE_JUDGE_METHODS: tuple[str, ...] = ("llm", "manual")


class KnowledgeRelation(Base):
    """知识关系（概念 ↔ 概念）。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户。
        source_concept_id: 源概念（`ON DELETE CASCADE`）。
        target_concept_id: 目标概念（`ON DELETE CASCADE`）。
        relation_type: 关系类型（5 种之一）。
        confidence: 置信度（0~1）。
        evidence_chunk_id: 支撑证据块（`prerequisite_of` 必填）。
        evidence_quote: 证据原文摘录（≤ 300 字符）。
        judge_method: 判定方法。
        cross_semester: 是否跨学期（0/1）。
        cross_course: 是否跨课程（0/1）。
        created_at: 创建时间。
    """

    __tablename__ = "knowledge_relations"

    id: Mapped[str] = mapped_column(String(LEN_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    source_concept_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False
    )
    target_concept_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False
    )
    relation_type: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_chunk_id: Mapped[str | None] = mapped_column(
        String(LEN_MEDIUM), ForeignKey("chunks.id", ondelete="SET NULL"), nullable=True
    )
    evidence_quote: Mapped[str | None] = mapped_column(String(300), nullable=True)
    judge_method: Mapped[str] = mapped_column(String(20), nullable=False)
    cross_semester: Mapped[int] = bool_int_column(default=False)
    cross_course: Mapped[int] = bool_int_column(default=False)
    created_at: Mapped[str] = iso_now_column()

    source_concept: Mapped[Concept] = relationship(lazy="raise", foreign_keys=[source_concept_id])
    target_concept: Mapped[Concept] = relationship(lazy="raise", foreign_keys=[target_concept_id])

    __table_args__ = (
        UniqueConstraint(
            "source_concept_id",
            "target_concept_id",
            "relation_type",
            name="ux_relations_triple",
        ),
        enum_check("ck_relations_type", "relation_type", RELATION_TYPES),
        enum_check("ck_relations_judge_method", "judge_method", JUDGE_METHODS),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_relations_confidence"),
        CheckConstraint("source_concept_id != target_concept_id", name="ck_relations_no_self_loop"),
        # ★ INV-2：prerequisite_of 必须有证据且判定方法为 llm/manual
        CheckConstraint(
            "relation_type != 'prerequisite_of' OR "
            "(evidence_chunk_id IS NOT NULL AND judge_method IN ('llm', 'manual'))",
            name="ck_relations_prerequisite_evidence",
        ),
        bool_check("ck_relations_cross_semester", "cross_semester"),
        bool_check("ck_relations_cross_course", "cross_course"),
        Index("ix_relations_source", "source_concept_id", "relation_type"),
        Index("ix_relations_target", "target_concept_id", "relation_type"),
        Index("ix_relations_cross", "cross_semester", "relation_type"),
        Index("ix_relations_user", "user_id"),
    )


#: 证据摘录长度上限（与 §3.8 一致）
MAX_EVIDENCE_QUOTE = 300

__all__ = [
    "JUDGE_METHODS",
    "MAX_EVIDENCE_QUOTE",
    "PREREQUISITE_JUDGE_METHODS",
    "RELATION_TYPES",
    "KnowledgeRelation",
]
