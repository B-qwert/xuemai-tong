"""`study_sites` 表 —— 资料学习网页与生成缓存（2027-01）。

对应 `docs/architecture/03-database-design.md` §3.19。

- 一个用户、同一原文件 SHA-256 与流水线版本只保留一份结果（`ux_study_sites_source_version`）。
- `document_id` 关联一条资料记录：原资料，或“导入学习网页”占位资料（无版本、无 chunks）。
- 结构化内容保存在 `site_json`，已验证的图片保存在 `assets_json`；
  HTML 始终由固定模板在读取/导出时渲染，不把模型输出当作可执行模板。
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    LEN_HASH,
    LEN_ID,
    LEN_MEDIUM,
    LEN_SHORT,
    Base,
    enum_check,
    iso_now_column,
    uuid_pk,
)

STUDY_SITE_ORIGINS: tuple[str, ...] = ("generated", "imported")
STUDY_SITE_SOURCE_TYPES: tuple[str, ...] = ("document", "video")


class StudySite(Base):
    """学习网页、结构化内容与缓存索引。"""

    __tablename__ = "study_sites"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    source_sha256: Mapped[str] = mapped_column(String(LEN_HASH), nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(LEN_SHORT), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(LEN_HASH), nullable=False)
    title: Mapped[str] = mapped_column(String(LEN_MEDIUM), nullable=False)
    origin: Mapped[str] = mapped_column(
        String(20), nullable=False, default="generated", server_default="generated"
    )
    source_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="document", server_default="document"
    )
    site_json: Mapped[str] = mapped_column(Text, nullable=False)
    assets_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]", server_default="[]"
    )
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "source_sha256", "pipeline_version", name="ux_study_sites_source_version"
        ),
        UniqueConstraint("document_id", name="ux_study_sites_document"),
        enum_check("ck_study_sites_origin", "origin", STUDY_SITE_ORIGINS),
        enum_check("ck_study_sites_source_type", "source_type", STUDY_SITE_SOURCE_TYPES),
        CheckConstraint("length(source_sha256) = 64", name="ck_study_sites_source_sha"),
        Index("ix_study_sites_user", "user_id"),
        Index("ix_study_sites_cache", "cache_key"),
    )


__all__ = ["STUDY_SITE_ORIGINS", "STUDY_SITE_SOURCE_TYPES", "StudySite"]
