"""知识概念相关表 —— `concepts` / `concept_aliases` / `concept_occurrences`。

对应 `docs/architecture/03-database-design.md` §3.6 / §3.7 / §3.9。

★ 设计要点：
   - `concepts.normalized_name` **全局唯一**：保证同一概念不重复。
   - `concept_aliases.alias_normalized` **全局唯一**：一个别名只映射到一个概念，避免歧义。
   - `concept_occurrences` 是"概念 → 学期/课程/文档/页码"追溯的物理基础，
     也是 `trace_knowledge` 工具的主查询表（**冗余存 semester_id / course_id 加速**）。

★ 本阶段（阶段六）只建表与提供查询入口，**不实现**概念抽取与关系判定。
   阶段五的合成图谱数据**不得**写入本表冒充真实抽取结果。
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
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_MEDIUM,
    LEN_NAME,
    Base,
    enum_check,
    iso_now_column,
)

if TYPE_CHECKING:
    pass

#: 概念分类枚举（与 openapi `ConceptCategory` 一致）
CONCEPT_CATEGORIES: tuple[str, ...] = ("algorithm", "concept", "theorem", "tool", "other")
#: 别名合并方式枚举（03 §12）
MERGE_METHODS: tuple[str, ...] = ("exact", "fuzzy", "embedding", "embedding+llm", "manual")
#: 概念抽取方式枚举
EXTRACT_METHODS: tuple[str, ...] = ("llm", "keyword", "manual")


class Concept(Base):
    """知识概念（规范化知识点）。

    Attributes:
        id: 主键，格式 `cpt_<uuid16>`。
        user_id: 归属用户（不同用户的概念库完全隔离）。
        name: 规范名（展示用）。
        normalized_name: 规范化键（小写、去空格、去标点），**全局唯一**。
        category: 分类。
        description: 概念简述（由 LLM 生成，标注来源）。
        semester_span: 出现的不同学期数（冗余统计）。
        document_count: 出现的文档数（冗余统计）。
        occurrence_count: 出现次数（冗余统计）。
        importance: 重要性（0~1，出现频次 + 度数归一化）。
        created_at: 创建时间。
        updated_at: 更新时间。
    """

    __tablename__ = "concepts"

    id: Mapped[str] = mapped_column(String(LEN_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    semester_span: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    document_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    occurrence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    importance: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    aliases: Mapped[list[ConceptAlias]] = relationship(
        back_populates="concept", lazy="raise", cascade="save-update, merge"
    )

    __table_args__ = (
        UniqueConstraint("normalized_name", name="ux_concepts_normalized"),
        CheckConstraint(
            "category IS NULL OR category IN ('algorithm', 'concept', 'theorem', 'tool', 'other')",
            name="ck_concepts_category",
        ),
        CheckConstraint("importance >= 0 AND importance <= 1", name="ck_concepts_importance"),
        Index("ix_concepts_name", "name"),
        Index("ix_concepts_importance", "importance"),
        Index("ix_concepts_user", "user_id"),
    )


class ConceptAlias(Base):
    """概念别名（同义词映射）。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（冗余列，与 concept 一致）。
        concept_id: 所属概念（`ON DELETE CASCADE`）。
        alias: 别名原文。
        alias_normalized: 别名规范化键，**全局唯一**。
        similarity: 与规范名的相似度（合并时记录）。
        merge_method: 合并方式。
        created_at: 创建时间。
    """

    __tablename__ = "concept_aliases"

    id: Mapped[str] = mapped_column(String(LEN_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    concept_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    alias_normalized: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    similarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    merge_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[str] = iso_now_column()

    concept: Mapped[Concept] = relationship(back_populates="aliases", lazy="raise")

    __table_args__ = (
        UniqueConstraint("alias_normalized", name="ux_alias_normalized"),
        CheckConstraint(
            "merge_method IS NULL OR merge_method IN "
            "('exact', 'fuzzy', 'embedding', 'embedding+llm', 'manual')",
            name="ck_alias_merge_method",
        ),
        CheckConstraint(
            "similarity IS NULL OR (similarity >= 0 AND similarity <= 1)",
            name="ck_alias_similarity",
        ),
        Index("ix_alias_concept", "concept_id"),
    )


class ConceptOccurrence(Base):
    """概念出现记录（概念 → chunk）。

    ★ 冗余 `semester_id` / `course_id` / `version_id` 是为了让
      "这个概念在哪些学期出现过"成为单表查询，避免四层 JOIN。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（冗余列）。
        concept_id: 概念（`ON DELETE CASCADE`）。
        chunk_id: 出现的块（`ON DELETE CASCADE`）。
        version_id: 版本（冗余，`ON DELETE CASCADE`）。
        semester_id: 学期（冗余，`ON DELETE CASCADE`）。
        course_id: 课程（冗余，`ON DELETE CASCADE`）。
        occurrence_weight: 出现权重（标题命中 > 正文）；**与检索分数无关**。
        extract_method: 抽取方式。
        created_at: 创建时间。
    """

    __tablename__ = "concept_occurrences"

    id: Mapped[str] = mapped_column(String(LEN_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    concept_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False
    )
    chunk_id: Mapped[str] = mapped_column(
        String(LEN_MEDIUM), ForeignKey("chunks.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    semester_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    occurrence_weight: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default="1.0"
    )
    extract_method: Mapped[str] = mapped_column(
        String(20), nullable=False, default="llm", server_default="llm"
    )
    created_at: Mapped[str] = iso_now_column()

    __table_args__ = (
        UniqueConstraint("concept_id", "chunk_id", name="ux_occurrence"),
        enum_check("ck_occ_extract_method", "extract_method", EXTRACT_METHODS),
        Index("ix_occ_concept_sem", "concept_id", "semester_id"),
        Index("ix_occ_chunk", "chunk_id"),
        Index("ix_occ_semester", "semester_id"),
        Index("ix_occ_user", "user_id"),
    )


__all__ = [
    "CONCEPT_CATEGORIES",
    "EXTRACT_METHODS",
    "MERGE_METHODS",
    "Concept",
    "ConceptAlias",
    "ConceptOccurrence",
]
