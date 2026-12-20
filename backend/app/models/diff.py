"""`document_diffs` 表 —— 版本差异缓存（P1）。

对应 `docs/architecture/03-database-design.md` §3.16 与 §10.3。

★ 本阶段（阶段六）**只建表**，不实现差异算法与 API。
   P1 实现时基于清洗后的段落序列做 `difflib.SequenceMatcher`，
   并用 `RapidFuzz.partial_ratio` 处理轻微改写。
"""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import LEN_ID, Base, iso_now_column, uuid_pk


class DocumentDiff(Base):
    """版本差异缓存。

    Attributes:
        id: 主键（UUID v4）。
        document_id: 文档（`ON DELETE CASCADE`）。
        base_version_id: 基线版本（`ON DELETE CASCADE`）。
        target_version_id: 目标版本（`ON DELETE CASCADE`）。
        diff_json: 差异结构 JSON。
        summary: 变更摘要（LLM 或统计）。
        summary_method: `llm` / `statistics`。
        added_count: 新增段落数。
        removed_count: 删除段落数。
        modified_count: 修改段落数。
        created_at: 创建时间。
    """

    __tablename__ = "document_diffs"

    id: Mapped[str] = uuid_pk()
    document_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    base_version_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    target_version_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    diff_json: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    added_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    removed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    modified_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[str] = iso_now_column()

    __table_args__ = (
        UniqueConstraint("base_version_id", "target_version_id", name="ux_diff_pair"),
        CheckConstraint(
            "summary_method IS NULL OR summary_method IN ('llm', 'statistics')",
            name="ck_diff_summary_method",
        ),
        CheckConstraint("added_count >= 0", name="ck_diff_added"),
        CheckConstraint("removed_count >= 0", name="ck_diff_removed"),
        CheckConstraint("modified_count >= 0", name="ck_diff_modified"),
        Index("ix_diff_document", "document_id"),
    )


__all__ = ["DocumentDiff"]
