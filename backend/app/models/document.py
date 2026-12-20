"""`documents` 与 `document_versions` 表 —— 逻辑文档与文件版本。

对应 `docs/architecture/03-database-design.md` §3.3 / §3.4，以及：
- §7 原始文件存储路径规则（内容寻址 `{sha256[:2]}/{sha256}.{ext}`）
- §9.4 只有 `ready` 版本参与检索（★ 硬约束 INV-3）
- §9.7 删除后立即禁止参与检索
- §9.8 历史引用快照（`citations` 冗余字段，不依赖本表 JOIN）
- §10 版本链与当前版本

★ 循环外键说明：
   `documents.current_version_id → document_versions.id` 与
   `document_versions.document_id → documents.id` 构成循环引用。
   为让 `create_all` 与 `DROP` 正常工作，前者使用 `use_alter=True`
   （建表后用 ALTER TABLE 追加外键）。已实测：SQLite 下建表、插入、
   更新 `current_version_id` 均正常。

★ 第三轮变更（2026-12-20，队长批准"方案 A"）：`document_versions` 增加
   `user_id` 列，去重约束从全局 `UNIQUE(sha256)` 改为
   **用户范围内** `UNIQUE(user_id, sha256)`。

   原因：全局唯一会让"用户 B 上传与用户 A 相同内容的文件"命中 A 的记录，
   从而把 A 的 `document_id`/标题/`course_id` 返回给 B（跨用户信息泄露），
   同时 B 的资料根本无法入库。

   一致性保证（两层）：
   1. **数据库层**：复合外键
      `(user_id, document_id) → documents(user_id, id)`，
      保证版本归属与文档归属**在库级别**一致，无法通过任何应用层缺陷绕过。
      为此 `documents` 增加 `UNIQUE(user_id, id)`（SQLite 复合外键要求父键
      有唯一索引）。
   2. **应用层**：创建版本时显式传入 `user_id`，并在去重查询中限定用户。

   ★ 为什么不用"只加 user_id 列 + 应用层校验"：
     应用层校验在并发或代码遗漏时会失效；复合外键是数据库强制约束，
     是唯一能防住"版本挂到他人文档下"的可靠手段。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_HASH,
    LEN_ID,
    LEN_LONG,
    LEN_MEDIUM,
    LEN_NAME,
    LEN_NOTE,
    LEN_SHORT,
    Base,
    enum_check,
    iso_now_column,
    iso_nullable_column,
    uuid_pk,
)

if TYPE_CHECKING:
    from app.models.chunk import Chunk
    from app.models.course import Course
    from app.models.task import ProcessingTask

#: 文档类型枚举（与 openapi `DocType` 一致）
DOC_TYPES: tuple[str, ...] = ("slide", "note", "paper", "exercise", "other")
#: 版本处理状态枚举（与 openapi `DocumentStatus` 一致）
VERSION_STATUSES: tuple[str, ...] = (
    "pending",
    "parsing",
    "chunking",
    "embedding",
    "ready",
    "failed",
)
#: 支持的扩展名（与 openapi `DocumentVersionSummary.file_ext` 一致）
FILE_EXTS: tuple[str, ...] = ("pdf", "docx", "md", "txt")


class Document(Base):
    """逻辑文档（可含多版本）。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（冗余列，P0 固定默认用户）。
        course_id: 所属课程（`ON DELETE RESTRICT`）。
        title: 文档标题（默认取文件名去扩展名）。
        doc_type: 文档类型。
        current_version_id: 当前版本（冗余加速；`ON DELETE SET NULL`）。
        version_count: 版本数（冗余计数）。
        description: 描述。
        deleted_at: 软删除时间；NULL 表示未删除。
        created_at: 创建时间。
        updated_at: 更新时间。
    """

    __tablename__ = "documents"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    course_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(LEN_NAME), nullable=False)
    doc_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="other", server_default="other"
    )
    current_version_id: Mapped[str | None] = mapped_column(
        String(LEN_ID),
        ForeignKey(
            "document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_documents_current_version",
        ),
        nullable=True,
    )
    version_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    description: Mapped[str | None] = mapped_column(String(LEN_LONG), nullable=True)
    deleted_at: Mapped[str | None] = iso_nullable_column()
    created_at: Mapped[str] = iso_now_column()
    updated_at: Mapped[str] = iso_now_column(onupdate=True)

    course: Mapped[Course] = relationship(back_populates="documents", lazy="raise")
    versions: Mapped[list[DocumentVersion]] = relationship(
        back_populates="document",
        lazy="raise",
        cascade="save-update, merge",
        foreign_keys="DocumentVersion.document_id",
        primaryjoin=(
            "and_(DocumentVersion.user_id == Document.user_id, "
            "DocumentVersion.document_id == Document.id)"
        ),
    )
    current_version: Mapped[DocumentVersion | None] = relationship(
        lazy="raise",
        foreign_keys=[current_version_id],
        post_update=True,
    )

    __table_args__ = (
        # ★ 复合唯一键 `(user_id, id)`：SQLite 的复合外键要求父表被引用列组
        #   上有唯一索引，否则建表时报 "foreign key mismatch"。
        #   `id` 本身已是主键，加上 `user_id` 不改变唯一性，只是让复合外键可用。
        UniqueConstraint("user_id", "id", name="ux_documents_user_id"),
        enum_check("ck_documents_doc_type", "doc_type", DOC_TYPES),
        CheckConstraint("version_count >= 0", name="ck_documents_version_count"),
        Index("ix_documents_course", "course_id", "deleted_at"),
        Index("ix_documents_type", "doc_type"),
        Index("ix_documents_deleted", "deleted_at"),
        Index("ix_documents_title", "title"),
        Index("ix_documents_user", "user_id"),
    )

    @property
    def is_deleted(self) -> bool:
        """是否已软删除。"""
        return self.deleted_at is not None


class DocumentVersion(Base):
    """文档版本（具体文件快照）。

    Attributes:
        id: 主键（UUID v4）。
        user_id: 归属用户（★ 第三轮新增，去重作用域与归属校验必需）。
        document_id: 所属逻辑文档（复合外键 `(user_id, document_id)`）。
        version_no: 版本号（同文档内从 1 递增，唯一）。
        file_name: 原始文件名（仅展示，**不参与路径拼接**）。
        file_path: 相对路径 `documents/{sha256[:2]}/{sha256}.{ext}`。
        file_ext: 扩展名（pdf/docx/md/txt）。
        file_size: 字节数（> 0）。
        sha256: 文件内容哈希（**用户内唯一**，去重依据）。
        status: 处理状态（INV-3：只有 ready 参与检索）。
        page_count: PDF 页数 / DOCX 段落估算。
        chunk_count: 子块数量。
        parent_chunk_count: 父块数量。
        char_count: 清洗后总字符数。
        token_count: 估算 token 数。
        parser_version: 解析器版本，如 `pdf-pypdf-v1`。
        error_message: 失败原因（**脱敏，不含路径**）。
        created_at: 创建时间。
        ready_at: 就绪时间。
    """

    __tablename__ = "document_versions"

    id: Mapped[str] = uuid_pk()
    # ★ 第三轮新增：去重作用域 + 归属校验。NOT NULL，无默认值——
    #   强制每个创建点显式传入，避免"忘了传就变成默认用户"的静默错误。
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(String(LEN_ID), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    file_name: Mapped[str] = mapped_column(String(LEN_MEDIUM), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(10), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    # ★ 注意：这里**不能**写 `unique=True`。全局唯一会让跨用户同内容无法入库，
    #   并导致把他人 document_id 返回给上传者（第三轮 D.1 缺陷）。
    #   唯一性由 `ux_versions_user_sha (user_id, sha256)` 保证。
    sha256: Mapped[str] = mapped_column(String(LEN_HASH), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    parent_chunk_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    char_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(LEN_SHORT), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(LEN_NOTE), nullable=True)
    created_at: Mapped[str] = iso_now_column()
    ready_at: Mapped[str | None] = iso_nullable_column()

    document: Mapped[Document] = relationship(
        back_populates="versions",
        lazy="raise",
        foreign_keys=[user_id, document_id],
        primaryjoin=(
            "and_(DocumentVersion.user_id == Document.user_id, "
            "DocumentVersion.document_id == Document.id)"
        ),
    )
    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="version",
        lazy="raise",
        cascade="save-update, merge",
    )
    tasks: Mapped[list[ProcessingTask]] = relationship(
        back_populates="version",
        lazy="raise",
        cascade="save-update, merge",
    )

    __table_args__ = (
        # ★ 复合外键：版本归属必须与文档归属一致（数据库强制，非应用层约定）。
        #   ON DELETE CASCADE 与原来的单列外键语义保持一致。
        ForeignKeyConstraint(
            ["user_id", "document_id"],
            ["documents.user_id", "documents.id"],
            ondelete="CASCADE",
            name="fk_versions_document_owner",
        ),
        UniqueConstraint("document_id", "version_no", name="ux_versions_doc_no"),
        # ★ 去重作用域改为**用户内**（原为全局 `UNIQUE(sha256)`）
        UniqueConstraint("user_id", "sha256", name="ux_versions_user_sha"),
        enum_check("ck_versions_file_ext", "file_ext", FILE_EXTS),
        enum_check("ck_versions_status", "status", VERSION_STATUSES),
        CheckConstraint("file_size > 0", name="ck_versions_file_size"),
        CheckConstraint("version_no >= 1", name="ck_versions_version_no"),
        CheckConstraint("chunk_count >= 0", name="ck_versions_chunk_count"),
        CheckConstraint("parent_chunk_count >= 0", name="ck_versions_parent_chunk_count"),
        Index("ix_versions_status", "status"),
        Index("ix_versions_document", "document_id"),
        Index("ix_versions_user", "user_id"),
        Index("ix_versions_user_sha", "user_id", "sha256"),
    )

    @property
    def is_ready(self) -> bool:
        """是否处于 ready 状态（唯一允许参与检索的状态）。"""
        return self.status == "ready"


__all__ = ["DOC_TYPES", "FILE_EXTS", "VERSION_STATUSES", "Document", "DocumentVersion"]
