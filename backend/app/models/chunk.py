"""`chunks` 表 —— 文本块（父/子两级）。

对应 `docs/architecture/03-database-design.md` §3.5 与 §6。

★ 硬约束：
   - `chunk_id` 由 `make_chunk_id(version_id, chunk_index, chunk_type)` **确定性生成**，
     重复入库必须得到相同 ID（§6.4）。
   - 父块 `chunk_type='parent'`，`parent_id=NULL`，**不参与**向量检索。
   - 子块 `chunk_type='child'`，`parent_id` 必填，参与向量与 BM25 检索。
   - `UNIQUE(version_id, chunk_index)` 保证版本内顺序号唯一。

★ 阶段六变更（2026-12-20）：`id` 使用**完整 version_id**（不再截断 8 位）。
  格式 `{完整version_id}_{chunk_index:05d}_{chunk_type}`，长度 49 字符，
  列上限 `LEN_MEDIUM = 200` 有充足余量。原因见 `app/utils/ids.py:make_chunk_id`。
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
    LEN_HASH,
    LEN_ID,
    LEN_MEDIUM,
    Base,
    enum_check,
    iso_now_column,
)

if TYPE_CHECKING:
    from app.models.document import DocumentVersion

#: 块粒度枚举
CHUNK_TYPES: tuple[str, ...] = ("parent", "child")


class Chunk(Base):
    """文本块（检索单元）。

    Attributes:
        id: 主键，格式 `{完整version_id}_{chunk_index:05d}_{chunk_type}`（阶段六起不再截断）。
        user_id: 归属用户（**冗余列，检索必需**，避免检索后大量 JOIN）。
        version_id: 所属版本（`ON DELETE CASCADE`）。
        parent_id: 父块 ID（父块自身为 None；子块必填）。
        chunk_index: 版本内顺序号（0 起，唯一）。
        chunk_type: `parent` / `child`。
        content: 块文本。
        char_count: 字符数。
        page_start: 起始页码（1 起，PDF 有效）。
        page_end: 结束页码。
        para_start: 起始段落序号（0 起）。
        para_end: 结束段落序号。
        section_path: 章节路径，如"第3章 > 3.2 树"。
        content_hash: 内容哈希（近重复检测）。
        char_offset_start: 在清洗后全文中的字符偏移。
        char_offset_end: 结束偏移。
        created_at: 创建时间。
    """

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(LEN_MEDIUM), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    version_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[str | None] = mapped_column(
        String(LEN_MEDIUM), ForeignKey("chunks.id", ondelete="CASCADE"), nullable=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default="child", server_default="child"
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    para_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    para_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(String(LEN_MEDIUM), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(LEN_HASH), nullable=False)
    char_offset_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_offset_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = iso_now_column()

    version: Mapped[DocumentVersion] = relationship(back_populates="chunks", lazy="raise")
    parent: Mapped[Chunk | None] = relationship(
        remote_side=[id], lazy="raise", back_populates="children"
    )
    children: Mapped[list[Chunk]] = relationship(
        lazy="raise", back_populates="parent", cascade="save-update, merge"
    )

    __table_args__ = (
        UniqueConstraint("version_id", "chunk_index", name="ux_chunks_version_index"),
        enum_check("ck_chunks_chunk_type", "chunk_type", CHUNK_TYPES),
        CheckConstraint("chunk_index >= 0", name="ck_chunks_index"),
        CheckConstraint("char_count >= 0", name="ck_chunks_char_count"),
        # 父块 parent_id 必须为 NULL，子块必须非 NULL（与 03 §3.5 业务规则一致）
        CheckConstraint(
            "(chunk_type = 'parent' AND parent_id IS NULL) "
            "OR (chunk_type = 'child' AND parent_id IS NOT NULL)",
            name="ck_chunks_parent_consistency",
        ),
        Index("ix_chunks_parent", "parent_id"),
        Index("ix_chunks_version_type", "version_id", "chunk_type"),
        Index("ix_chunks_hash", "content_hash"),
        Index("ix_chunks_user", "user_id"),
    )


__all__ = ["CHUNK_TYPES", "Chunk"]
