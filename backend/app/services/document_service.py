"""资料（文档）业务服务：上传、查询、更新、删除、下载、版本。

设计依据：
- `docs/architecture/07-api-contract.md` §3.4
- `docs/architecture/03-database-design.md` §3.3 / §3.4 / §7 / §8 / §9
- `docs/architecture/04-rag-design.md` §2.1 / §2.2

★ 用户隔离（U-03 / U-04 / U-05）：所有查询带 `user_id`；
  详情/更新/删除用 `WHERE id = ? AND user_id = ?`，不匹配一律 404。

★ 上传安全（07 §3.4.2 + 03 §7.3）：
   - 扩展名白名单 + 魔数校验 + 大小限制 + 非空校验
   - 存储名用 `{sha256}.{ext}`，**绝不用用户文件名拼路径**
   - 失败清理：任何一步失败都删除已落盘文件（内容寻址，安全）
   - 重复识别：`sha256` 全局唯一；命中时返回已有文档 + `duplicate=true`

★ 删除（03 §8.1 / §9.7）：
   - 默认**软删除**：`deleted_at` 置值 + 引用 `is_valid=0`，
     返回 204 **之前**完成，保证删除后立即不参与检索。
   - `hard=true` 时额外删除 chunks 与原始文件（谨慎；默认不删文件）。
   - **不做**危险级联：不删课程、不删引用记录（引用是历史事实，见 §9.8）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.config import settings
from app.core.exceptions import (
    DocumentNotFoundError,
    DuplicateFileError,
    ValidationFailedError,
    VersionNotFoundError,
)
from app.core.logging import get_logger
from app.models import (
    ChatMessage,
    ChatSession,
    Chunk,
    Citation,
    Course,
    Document,
    DocumentVersion,
    ProcessingTask,
    Semester,
)
from app.schemas.common import Page
from app.schemas.document import (
    ChunkOut,
    ChunkPage,
    DocumentDetail,
    DocumentListItem,
    DocumentUpdate,
    DocumentVersionSummary,
    UploadDocumentBrief,
    UploadResponse,
    VersionPage,
)
from app.services import course_service, task_service
from app.utils.files import (
    resolve_storage_path,
    sanitize_filename,
    save_upload,
)
from app.utils.time import utc_now_iso

logger = get_logger(__name__)

#: 文档列表允许的排序字段（白名单，防 SQL 注入）
SORTABLE_FIELDS: dict[str, str] = {
    "created_at": "created_at",
    "updated_at": "updated_at",
    "title": "title",
}
DEFAULT_SORT = "created_at:desc"

#: 文档标题长度上限（契约 `DocumentUpdate.title` maxLength 200）
MAX_TITLE_LENGTH = 200
#: 默认文档类型
DEFAULT_DOC_TYPE = "other"


@dataclass(frozen=True)
class UploadOutcome:
    """一次上传的完整结果（供路由决定 201 / 200）。"""

    response: UploadResponse
    duplicate: bool


def _storage_root() -> Path:
    """存储根目录（`DOCUMENT_STORAGE_DIR` 的父目录，见 03 §7.2）。"""
    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def _max_upload_bytes() -> int:
    """单文件大小上限（字节）。"""
    return C.DEFAULT_MAX_UPLOAD_MB * 1024 * 1024


# ---------------------------------------------------------------------------
# 版本摘要
# ---------------------------------------------------------------------------


def _version_summary(
    version: DocumentVersion,
    *,
    include_sha: bool = False,
    task_status: str | None = None,
) -> DocumentVersionSummary:
    """把 ORM 版本转换为响应模型。

    Args:
        version: 版本 ORM 对象。
        include_sha: 是否返回 sha256（仅创建响应需要）。
        task_status: **该版本自己**的处理任务状态；由调用方批量查询后传入。
            为 `None` 表示没有该版本的任务记录，前端应显示中性文案。
    """
    return DocumentVersionSummary(
        id=version.id,
        version_no=version.version_no,
        file_name=version.file_name,
        file_ext=version.file_ext,  # type: ignore[arg-type]
        file_size=version.file_size,
        sha256=version.sha256 if include_sha else None,
        status=version.status,  # type: ignore[arg-type]
        page_count=version.page_count,
        chunk_count=version.chunk_count,
        parent_chunk_count=version.parent_chunk_count,
        char_count=version.char_count,
        parser_version=version.parser_version,
        error_message=version.error_message,
        created_at=version.created_at,
        ready_at=version.ready_at,
        current_task_status=task_status,  # type: ignore[arg-type]
    )


def _task_status_by_version(
    session: Session, version_ids: list[str], *, user_id: str
) -> dict[str, str]:
    """批量查询每个版本**当前**处理任务的状态。

    ★ 为什么需要：`DocumentVersion.status` 只描述版本所处阶段，不区分
      "正在分块"与"分块已完成、等待阶段七建索引"。前端需要任务状态才能
      正确展示（见 `schemas/document.py` 的 `current_task_status`）。

    ★ 关键约束（总协调要求）：
      - **只使用该版本自己的任务**，不使用其他版本的历史成功任务。
      - 同一版本可能有多个历史任务；取**最新**的一个（按创建时间倒序）。
      - 批量查询（一次 SQL），避免列表页 N+1。

    Args:
        session: 数据库会话。
        version_ids: 版本 ID 列表。
        user_id: 当前用户 ID（★ 必须过滤，见 03 §16.6.1 用户隔离要求）。
            虽然 `version_ids` 已由上层（`_get_owned_document` 校验过的文档）
            限定，但**不依赖上层正确性**是本项目的强制约定：
            所有业务查询必须自带 `user_id` 过滤。

    Returns:
        `{version_id: task_status}`；没有任务的版本不出现在结果中。
    """
    if not version_ids:
        return {}
    rows = session.execute(
        select(ProcessingTask.version_id, ProcessingTask.status, ProcessingTask.created_at)
        .where(
            ProcessingTask.version_id.in_(version_ids),
            ProcessingTask.user_id == user_id,
        )
        .order_by(ProcessingTask.version_id, ProcessingTask.created_at.desc())
    ).all()
    result: dict[str, str] = {}
    for version_id, status, _created_at in rows:
        # 已按 created_at 倒序，每个版本第一次出现的即最新任务
        if version_id not in result:
            result[version_id] = status
    return result


def _document_list_item(
    document: Document,
    *,
    course_name: str | None = None,
    semester_id: str | None = None,
    semester_name: str | None = None,
    current_version: DocumentVersion | None = None,
    current_version_task_status: str | None = None,
    study_site: object | None = None,
) -> DocumentListItem:
    """把 ORM 文档转换为列表项。"""
    return DocumentListItem(
        id=document.id,
        course_id=document.course_id,
        course_name=course_name,
        semester_id=semester_id,
        semester_name=semester_name,
        title=document.title,
        doc_type=document.doc_type,  # type: ignore[arg-type]
        description=document.description,
        version_count=document.version_count,
        current_version=(
            _version_summary(current_version, task_status=current_version_task_status)
            if current_version is not None
            else None
        ),
        study_site=study_site,  # type: ignore[arg-type]
        deleted_at=document.deleted_at,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


def _context_for_courses(
    session: Session, course_ids: list[str]
) -> dict[str, tuple[str | None, str | None, str | None]]:
    """批量查询课程的 (course_name, semester_id, semester_name)。

    ★ 批量查询而非逐个 JOIN，避免 N+1。
    """
    if not course_ids:
        return {}
    rows = session.execute(
        select(Course.id, Course.name, Semester.id, Semester.name)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Course.id.in_(course_ids))
    ).all()
    return {
        course_id: (course_name, semester_id, semester_name)
        for course_id, course_name, semester_id, semester_name in rows
    }


def _current_versions(session: Session, version_ids: list[str]) -> dict[str, DocumentVersion]:
    """批量取当前版本对象。"""
    identifiers = [vid for vid in version_ids if vid]
    if not identifiers:
        return {}
    rows = session.scalars(select(DocumentVersion).where(DocumentVersion.id.in_(identifiers))).all()
    return {row.id: row for row in rows}


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------


def _get_owned_document(
    session: Session, *, user_id: str, document_id: str, include_deleted: bool = True
) -> Document:
    """按 ID + 用户取文档；不存在或不属于该用户 → 404。"""
    statement = select(Document).where(Document.id == document_id, Document.user_id == user_id)
    if not include_deleted:
        statement = statement.where(Document.deleted_at.is_(None))
    document = session.scalar(statement)
    if document is None:
        raise DocumentNotFoundError(details={"document_id": document_id})
    return document


def _apply_sort(statement: object, sort: str) -> object:
    """应用排序参数（格式 `field:asc|desc`，字段白名单）。"""
    from sqlalchemy import select as _select

    del _select
    field, _, direction = sort.partition(":")
    column_name = SORTABLE_FIELDS.get(field.strip().lower())
    if column_name is None:
        raise ValidationFailedError(
            "排序参数非法",
            details={
                "field": "sort",
                "reason": f"sort 必须是 {sorted(SORTABLE_FIELDS)} 之一，格式 field:asc|desc",
            },
        )
    order = direction.strip().lower()
    if order not in {"asc", "desc"}:
        raise ValidationFailedError(
            "排序方向非法",
            details={"field": "sort", "reason": "方向必须是 asc 或 desc"},
        )
    column = getattr(Document, column_name)
    return statement.order_by(column.desc() if order == "desc" else column.asc())


def list_documents(
    session: Session,
    *,
    user_id: str,
    page: int,
    page_size: int,
    semester_id: str | None = None,
    course_id: str | None = None,
    doc_type: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    include_deleted: bool = False,
    sort: str = DEFAULT_SORT,
) -> Page[DocumentListItem]:
    """文档分页列表。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        page: 页码。
        page_size: 每页条数。
        semester_id: 按学期过滤（经课程关联）。
        course_id: 按课程过滤。
        doc_type: 按文档类型过滤。
        status: 按**当前版本**状态过滤。
        keyword: 按标题模糊搜索。
        include_deleted: 是否包含已软删除的文档。
        sort: 排序，格式 `field:asc|desc`。

    Returns:
        文档分页响应。
    """
    filters = [Document.user_id == user_id]
    if not include_deleted:
        filters.append(Document.deleted_at.is_(None))
    if course_id:
        filters.append(Document.course_id == course_id)
    if semester_id:
        filters.append(
            Document.course_id.in_(
                select(Course.id).where(
                    Course.semester_id == semester_id, Course.user_id == user_id
                )
            )
        )
    if doc_type:
        filters.append(Document.doc_type == doc_type)
    if keyword:
        needle = f"%{keyword.strip()}%"
        if needle != "%%":
            filters.append(Document.title.like(needle, escape="\\"))
    if status:
        filters.append(
            Document.current_version_id.in_(
                select(DocumentVersion.id).where(DocumentVersion.status == status)
            )
        )

    total = session.scalar(select(func.count(Document.id)).where(*filters)) or 0

    statement = select(Document).where(*filters)
    statement = _apply_sort(statement, sort)  # type: ignore[assignment]
    rows = session.scalars(statement.offset((page - 1) * page_size).limit(page_size)).all()

    context = _context_for_courses(session, list({row.course_id for row in rows}))
    current = _current_versions(session, [row.current_version_id or "" for row in rows])
    # ★ 阶段六发布前：列表页也要能区分"正在分块"与"分块完成待建索引"
    task_map = _task_status_by_version(session, [v.id for v in current.values()], user_id=user_id)
    from app.services.study_site.service import study_sites_for_documents

    site_map = study_sites_for_documents(
        session, user_id=user_id, document_ids=[row.id for row in rows]
    )

    items = []
    for row in rows:
        course_name, sem_id, sem_name = context.get(row.course_id, (None, None, None))
        current_version = current.get(row.current_version_id or "")
        items.append(
            _document_list_item(
                row,
                course_name=course_name,
                semester_id=sem_id,
                semester_name=sem_name,
                current_version=current_version,
                current_version_task_status=(
                    task_map.get(current_version.id) if current_version is not None else None
                ),
                study_site=site_map.get(row.id),
            )
        )
    return Page.build(items, total=int(total), page=page, page_size=page_size)


def get_document(session: Session, *, user_id: str, document_id: str) -> DocumentDetail:
    """文档详情（含全部版本）。

    Raises:
        DocumentNotFoundError: 不存在、不属于当前用户，**或已被软删除**。

    ★ 阶段六集成修复：
      原实现调用 `_get_owned_document()` 时用了默认的 `include_deleted=True`，
      导致**软删除后的资料仍能通过 `GET /documents/{id}` 读取**。
      这与"软删除后不可见"的语义冲突（删除接口返回 204，但详情仍 200）。
      列表接口已正确过滤 `deleted_at`，详情接口必须保持一致。
    """
    document = _get_owned_document(
        session, user_id=user_id, document_id=document_id, include_deleted=False
    )
    course_name, semester_id, semester_name = _context_for_courses(
        session, [document.course_id]
    ).get(document.course_id, (None, None, None))

    versions = session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_no.desc())
    ).all()

    citation_count = (
        session.scalar(
            select(func.count(Citation.id)).where(
                Citation.document_id == document.id, Citation.user_id == user_id
            )
        )
        or 0
    )

    from app.models import ConceptOccurrence

    concept_count = (
        session.scalar(
            select(func.count(func.distinct(ConceptOccurrence.concept_id)))
            .join(DocumentVersion, DocumentVersion.id == ConceptOccurrence.version_id)
            .where(DocumentVersion.document_id == document.id)
        )
        or 0
    )

    current = next(
        (version for version in versions if version.id == document.current_version_id), None
    )
    # ★ 阶段六发布前：批量取"每个版本自己的"任务状态，供前端区分
    #   "正在分块"与"分块已完成、待建立索引"。
    _task_status_map = _task_status_by_version(session, [v.id for v in versions], user_id=user_id)
    from app.services.study_site.service import study_sites_for_documents

    site_map = study_sites_for_documents(session, user_id=user_id, document_ids=[document.id])
    base = _document_list_item(
        document,
        course_name=course_name,
        semester_id=semester_id,
        semester_name=semester_name,
        current_version=current,
        # ★ 阶段六发布前修复：`current_version` 也必须带上任务状态。
        #   否则详情页顶部状态会落到"待确认处理进度"兜底文案，
        #   而"版本记录"标签页里同一版本却显示"分块完成，待建立索引"——
        #   同一版本两处不一致，属真实 UI 缺陷。
        current_version_task_status=(
            _task_status_map.get(current.id) if current is not None else None
        ),
        study_site=site_map.get(document.id),
    )
    return DocumentDetail(
        **base.model_dump(),
        current_version_id=document.current_version_id,
        versions=[
            _version_summary(version, task_status=_task_status_map.get(version.id))
            for version in versions
        ],
        concept_count=int(concept_count),
        citation_count=int(citation_count),
    )


def list_versions(
    session: Session, *, user_id: str, document_id: str, page: int, page_size: int
) -> VersionPage:
    """版本分页列表（按 version_no 倒序）。

    ★ 已软删除的资料不返回版本（与详情/列表语义一致）。
    """
    document = _get_owned_document(
        session, user_id=user_id, document_id=document_id, include_deleted=False
    )
    total = (
        session.scalar(
            select(func.count(DocumentVersion.id)).where(DocumentVersion.document_id == document.id)
        )
        or 0
    )
    rows = session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_no.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    task_map = _task_status_by_version(session, [row.id for row in rows], user_id=user_id)
    return VersionPage.build(
        [_version_summary(row, task_status=task_map.get(row.id)) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def list_chunks(
    session: Session,
    *,
    user_id: str,
    document_id: str,
    page: int,
    page_size: int,
    version_id: str | None = None,
    chunk_type: str = "child",
) -> ChunkPage:
    """文本块分页列表。

    Raises:
        DocumentNotFoundError: 文档不存在、不属于当前用户，或已被软删除。
        VersionNotFoundError: 指定版本不属于该文档。
    """
    document = _get_owned_document(
        session, user_id=user_id, document_id=document_id, include_deleted=False
    )

    target_version_id = version_id or document.current_version_id
    if target_version_id is None:
        return ChunkPage.build([], total=0, page=page, page_size=page_size)

    version = session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == target_version_id,
            DocumentVersion.document_id == document.id,
        )
    )
    if version is None:
        raise VersionNotFoundError(
            details={"document_id": document.id, "version_id": target_version_id}
        )

    filters = [
        Chunk.version_id == version.id,
        Chunk.user_id == user_id,
        Chunk.chunk_type == chunk_type,
    ]
    total = session.scalar(select(func.count(Chunk.id)).where(*filters)) or 0
    rows = session.scalars(
        select(Chunk)
        .where(*filters)
        .order_by(Chunk.chunk_index.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        ChunkOut(
            id=row.id,
            chunk_index=row.chunk_index,
            chunk_type=row.chunk_type,  # type: ignore[arg-type]
            parent_id=row.parent_id,
            content=row.content,
            char_count=row.char_count,
            page_start=row.page_start,
            page_end=row.page_end,
            para_start=row.para_start,
            para_end=row.para_end,
            section_path=row.section_path,
        )
        for row in rows
    ]
    return ChunkPage.build(items, total=int(total), page=page, page_size=page_size)


# ---------------------------------------------------------------------------
# 上传
# ---------------------------------------------------------------------------


def _find_version_by_sha(
    session: Session, *, user_id: str, sha256: str
) -> tuple[DocumentVersion, Document] | None:
    """按哈希查找**当前用户**的已有版本及其文档。

    ★ 第三轮修复（D.1）：原实现不区分用户，导致用户 B 上传与用户 A
      相同内容的文件时，把 A 的 `document_id`/标题/`course_id` 返回给 B
      （跨用户信息泄露），且 B 的资料根本无法入库。

    ★ 为什么这里必须显式限定 `user_id`（而不是只靠唯一约束）：
      唯一约束只能阻止"同一用户写入两条同哈希版本"，**不能**阻止
      "查询命中他人记录"。查询侧的过滤是防泄露的唯一手段。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID（**必填，无默认值**，避免遗漏）。
        sha256: 文件内容哈希。

    Returns:
        (版本对象, 文档对象)；未命中返回 None。
    """
    row = session.execute(
        select(DocumentVersion, Document)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            DocumentVersion.sha256 == sha256,
            # ★ 双重限定：版本与文档都必须属于当前用户。
            #   复合外键已保证两者一致，这里仍同时写，避免依赖单一条件。
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
        )
    ).first()
    if row is None:
        return None
    return row[0], row[1]


def _duplicate_response(
    session: Session, *, version: DocumentVersion, document: Document
) -> UploadResponse:
    """构造重复文件的响应（200，`duplicate=true`，`task=null`）。"""
    return UploadResponse(
        document=UploadDocumentBrief(
            id=document.id,
            title=document.title,
            course_id=document.course_id,
            doc_type=document.doc_type,  # type: ignore[arg-type]
            version_count=document.version_count,
        ),
        version=_version_summary(version, include_sha=True),
        task=None,
        duplicate=True,
        message="该文件已存在于文档库中",
    )


def upload_document(
    session: Session,
    *,
    user_id: str,
    stream: BinaryIO,
    filename: str | None,
    declared_size: int | None,
    course_id: str,
    title: str | None = None,
    doc_type: str = DEFAULT_DOC_TYPE,
    description: str | None = None,
) -> UploadOutcome:
    """上传单个文件并创建逻辑文档 + 首个版本 + 处理任务。

    ★ 事务边界（03 §9.3 事务1）：document + version + task 在同一次提交中创建。
      文件落盘在提交**之前**完成；若提交失败，文件已存在（内容寻址，无害）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        stream: 上传文件流。
        filename: 原始文件名。
        declared_size: 客户端声明的大小。
        course_id: 所属课程（必须属于当前用户）。
        title: 文档标题（默认取文件名去扩展名）。
        doc_type: 文档类型。
        description: 描述。

    Returns:
        UploadOutcome（新文件 201 / 重复文件 200）。

    Raises:
        CourseNotFoundError: 课程不存在或不属于当前用户。
        UnsupportedFormatError: 格式不支持（415）。
        FileTooLargeError: 文件超限（413）。
        EmptyFileError: 空文件（400）。
    """
    if not course_service.course_exists(session, user_id=user_id, course_id=course_id):
        from app.core.exceptions import CourseNotFoundError

        raise CourseNotFoundError(details={"course_id": course_id})

    stored = save_upload(
        stream=stream,
        filename=filename,
        storage_root=_storage_root(),
        max_bytes=_max_upload_bytes(),
        declared_size=declared_size,
    )

    existing = _find_version_by_sha(session, user_id=user_id, sha256=stored.sha256)
    if existing is not None:
        version, document = existing
        # ★ 重复文件不新建文档；返回已有（同一用户内跨课程也判重）
        logger.info("上传命中重复文件 sha256=%s document=%s", stored.sha256[:12], document.id)
        return UploadOutcome(
            response=_duplicate_response(session, version=version, document=document),
            duplicate=True,
        )

    resolved_title = (title or Path(stored.original_name).stem).strip()
    if not resolved_title:
        resolved_title = stored.original_name
    if len(resolved_title) > MAX_TITLE_LENGTH:
        resolved_title = resolved_title[:MAX_TITLE_LENGTH]

    now = utc_now_iso()
    document = Document(
        user_id=user_id,
        course_id=course_id,
        title=resolved_title,
        doc_type=doc_type,
        version_count=1,
        description=description,
        created_at=now,
        updated_at=now,
    )
    session.add(document)
    session.flush()

    version = DocumentVersion(
        # ★ 第三轮：必须显式传 user_id（复合外键要求与 document.user_id 一致）
        user_id=user_id,
        document_id=document.id,
        version_no=1,
        file_name=stored.original_name,
        file_path=stored.relative_path,
        file_ext=stored.ext,
        file_size=stored.size,
        sha256=stored.sha256,
        status=C.DocumentStatus.PENDING.value,
        created_at=now,
    )
    session.add(version)
    try:
        # ★ 并发兜底（第三轮）：两个请求同时上传同一用户的同一内容时，
        #   两者的 `_find_version_by_sha` 都可能未命中，随后同时插入版本。
        #   `ux_versions_user_sha` 唯一约束会让**后者失败**——这是正确行为
        #   （数据库是并发安全的最终防线）。
        #   这里用 SAVEPOINT 捕获该错误，转为"重复上传"的正常响应，
        #   而不是把 500 抛给用户。
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        # ★ 恢复查询**必须限定 user_id**：否则可能查到他人记录并泄露元数据。
        fallback = _find_version_by_sha(session, user_id=user_id, sha256=stored.sha256)
        if fallback is None:
            # 不是哈希冲突（可能是其他约束），按原样抛出，不掩盖真实错误
            raise
        # 回滚整个上传（连 document 一起撤销），返回已存在的记录
        session.rollback()
        existing_version, existing_document = fallback
        logger.info(
            "并发重复上传已收敛 sha256=%s document=%s",
            stored.sha256[:12],
            existing_document.id,
        )
        return UploadOutcome(
            response=_duplicate_response(
                session, version=existing_version, document=existing_document
            ),
            duplicate=True,
        )

    document.current_version_id = version.id
    session.flush()

    task = task_service.enqueue_ingest_task(
        session,
        user_id=user_id,
        version_id=version.id,
        task_type=C.TaskType.INGEST,
    )

    response = UploadResponse(
        document=UploadDocumentBrief(
            id=document.id,
            title=document.title,
            course_id=document.course_id,
            doc_type=document.doc_type,  # type: ignore[arg-type]
            version_count=document.version_count,
        ),
        version=_version_summary(version, include_sha=True),
        task=task_service.to_brief(task),
        duplicate=False,
    )
    logger.info(
        "文档已上传 document=%s version=%s size=%d task=%s",
        document.id,
        version.id,
        stored.size,
        task.id,
    )
    return UploadOutcome(response=response, duplicate=False)


def upload_version(
    session: Session,
    *,
    user_id: str,
    document_id: str,
    stream: BinaryIO,
    filename: str | None,
    declared_size: int | None,
) -> UploadResponse:
    """为已有文档上传新版本。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        document_id: 文档 ID（必须属于当前用户）。
        stream: 上传文件流。
        filename: 原始文件名。
        declared_size: 客户端声明的大小。

    Returns:
        上传响应（201）。

    Raises:
        DocumentNotFoundError: 文档不存在、不属于当前用户，或已被软删除。
        DuplicateFileError: 哈希与已有版本相同（409）。
        UnsupportedFormatError / FileTooLargeError / EmptyFileError: 见上传校验。

    ★ 已软删除的资料不允许再追加新版本（否则"删除"形同虚设）。
    """
    document = _get_owned_document(
        session, user_id=user_id, document_id=document_id, include_deleted=False
    )

    stored = save_upload(
        stream=stream,
        filename=filename,
        storage_root=_storage_root(),
        max_bytes=_max_upload_bytes(),
        declared_size=declared_size,
    )

    existing = _find_version_by_sha(session, user_id=user_id, sha256=stored.sha256)
    if existing is not None:
        version, existing_document = existing
        # ★ 只暴露**当前用户自己**的 document_id/version_id（查询已限定用户，
        #   因此这里返回的一定是用户自己的记录，不构成跨用户泄露）。
        raise DuplicateFileError(
            details={
                "existing_document_id": existing_document.id,
                "existing_version_id": version.id,
            }
        )

    max_no = (
        session.scalar(
            select(func.max(DocumentVersion.version_no)).where(
                DocumentVersion.document_id == document.id
            )
        )
        or 0
    )
    now = utc_now_iso()
    version = DocumentVersion(
        # ★ 第三轮：显式归属，与 document.user_id 保持一致（复合外键强制）
        user_id=user_id,
        document_id=document.id,
        version_no=int(max_no) + 1,
        file_name=stored.original_name,
        file_path=stored.relative_path,
        file_ext=stored.ext,
        file_size=stored.size,
        sha256=stored.sha256,
        status=C.DocumentStatus.PENDING.value,
        created_at=now,
    )
    session.add(version)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        # ★ 并发兜底：同一用户同时给自己的文档上传相同内容 → 后者冲突。
        #   转为 409（与串行的重复判定语义一致），不抛 500。
        fallback = _find_version_by_sha(session, user_id=user_id, sha256=stored.sha256)
        if fallback is None:
            raise
        session.rollback()
        conflict_version, conflict_document = fallback
        raise DuplicateFileError(
            details={
                "existing_document_id": conflict_document.id,
                "existing_version_id": conflict_version.id,
            }
        ) from None

    document.version_count = int(max_no) + 1
    document.updated_at = now
    # ★ 阶段六收尾修复：上传新版本后必须推进"当前版本"指针。
    #
    #   原实现只更新了 `version_count` 与 `updated_at`，**没有**更新
    #   `document.current_version_id`，导致：
    #     1. 资料详情永远显示 v1 为"当前版本"，新上传的 v2/v3 不可见为当前版本；
    #     2. `reindex_document` 在未显式指定 version_id 时取
    #        `document.current_version_id`，会**重建旧版本**而不是最新版本。
    #   首次上传（`upload_document`）本就设置了该字段，新版本上传却遗漏，
    #   属于同一语义的两处实现不一致。
    document.current_version_id = version.id
    session.flush()

    task = task_service.enqueue_ingest_task(
        session,
        user_id=user_id,
        version_id=version.id,
        task_type=C.TaskType.INGEST,
    )

    logger.info(
        "文档新版本已上传 document=%s version=%s version_no=%d",
        document.id,
        version.id,
        version.version_no,
    )
    return UploadResponse(
        document=UploadDocumentBrief(
            id=document.id,
            title=document.title,
            course_id=document.course_id,
            doc_type=document.doc_type,  # type: ignore[arg-type]
            version_count=document.version_count,
        ),
        version=_version_summary(version, include_sha=True),
        task=task_service.to_brief(task),
        duplicate=False,
    )


# ---------------------------------------------------------------------------
# 更新 / 删除
# ---------------------------------------------------------------------------


def update_document(
    session: Session, *, user_id: str, document_id: str, payload: DocumentUpdate
) -> DocumentListItem:
    """部分更新文档元数据。

    Raises:
        DocumentNotFoundError: 不存在、不属于当前用户，或已被软删除。

    ★ 已软删除的资料不允许再改元数据（否则会出现"已删除但仍在被编辑"）。
    """
    document = _get_owned_document(
        session, user_id=user_id, document_id=document_id, include_deleted=False
    )
    provided = payload.model_fields_set

    if "title" in provided and payload.title is not None:
        document.title = payload.title
    if "doc_type" in provided and payload.doc_type is not None:
        document.doc_type = payload.doc_type.value
    if "description" in provided:
        document.description = payload.description

    document.updated_at = utc_now_iso()
    session.flush()

    course_name, semester_id, semester_name = _context_for_courses(
        session, [document.course_id]
    ).get(document.course_id, (None, None, None))
    current = _current_versions(session, [document.current_version_id or ""]).get(
        document.current_version_id or ""
    )
    return _document_list_item(
        document,
        course_name=course_name,
        semester_id=semester_id,
        semester_name=semester_name,
        current_version=current,
    )


def delete_document(
    session: Session, *, user_id: str, document_id: str, hard: bool = False
) -> None:
    """删除文档（默认软删除）。

    ★ 时序（03 §9.7）：以下动作在 HTTP 响应**之前**同步完成——
      1. `documents.deleted_at` 置值（检索侧立即排除）
      2. 关联 `citations.is_valid = 0`（历史引用标记失效，但保留快照）
      3. 取消该文档下所有未完成任务（避免重启后被错误恢复为可检索）
    `hard=true` 时额外删除 chunks 与原始文件。

    ★ 不删除引用记录：引用是历史事实，不可回溯修改（03 §9.8 / §9.9）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        document_id: 文档 ID。
        hard: 是否物理删除文件与文本块。

    Raises:
        DocumentNotFoundError: 不存在或不属于当前用户。
    """
    document = _get_owned_document(session, user_id=user_id, document_id=document_id)
    now = utc_now_iso()

    if document.deleted_at is None:
        document.deleted_at = now
    document.updated_at = now

    session.execute(
        Citation.__table__.update().where(Citation.document_id == document.id).values(is_valid=0)
    )

    version_ids = list(
        session.scalars(
            select(DocumentVersion.id).where(DocumentVersion.document_id == document.id)
        ).all()
    )

    # 取消未完成任务：否则重启自检可能把这些任务"恢复"为可检索状态
    task_service.cancel_active_tasks(
        session, user_id=user_id, version_ids=version_ids, reason="document_deleted"
    )
    # Graph/occurrence rows are derived from eligible READY chunks. Remove them
    # in the same transaction (best effort) so a deleted document does not stay
    # visible in real graph/timeline views. No historical citation snapshot is
    # touched. The savepoint keeps helper failures from aborting deletion.
    session.flush()
    from app.knowledge_graph.service import refresh_user_concepts_safely

    refresh_user_concepts_safely(session, user_id=user_id)

    if hard:
        # 待提交后清理的物理文件（★ 只登记，不在事务内删除）
        pending_paths: list[str] = []

        session.execute(Chunk.__table__.delete().where(Chunk.version_id.in_(version_ids)))
        session.execute(
            ProcessingTask.__table__.delete().where(ProcessingTask.version_id.in_(version_ids))
        )

        # ★ 第三轮修复（决策二 + 文件生命周期）：
        #   1. **不删除 citations**。设计 §8.3 明确"文档物理删除 → citations 保留（快照）"，
        #      原实现却执行 `DELETE FROM citations WHERE document_id = ?`，
        #      把历史回答的 [n] 依据全部抹掉，违反 §9.8 硬约束。
        #      改为：外键 `ON DELETE SET NULL` 自动把指针置空，
        #      我们只需先把 `is_valid` 置 0（上面已做）。
        #   2. 删除物理文件前**必须检查是否还有其他版本引用同一文件**。
        #      内容寻址意味着不同用户/不同资料可能有相同 `sha256`；
        #      原实现无条件删除，会误删他人仍在使用的文件（跨用户数据破坏）。
        #
        # ★ 阶段六发布前安全策略（总协调最终决定）：**在线路径不删除物理文件**。
        #
        #   演进：
        #     第一版：事务提交**前**删文件 → commit 失败则文件永久丢失（不可接受）。
        #     第二版：提交后清理 + 重新查引用 + 查活跃任务 → 当时认为"缓解 TOCTOU"。
        #     ★ 当前：第二版仍**不安全**，因为
        #       (1) 重新查引用之后、实际 unlink 之前，相同内容上传仍可能建立新引用
        #           （内容寻址 → 同一物理路径，无互斥）；
        #       (2) 取消/删除任务记录不能证明已运行的 worker 停止访问文件；
        #       (3) SQLite 与文件系统无跨存储事务。
        #
        #   因此：数据库记录照常删除（硬删除）、任务照常取消、引用快照保留，
        #   但物理文件**有意保留**为可识别孤儿，由离线工具
        #   `scripts/cleanup_orphans.py` 在**服务停止后**清理。
        #   这里只把路径登记给 `deferred_cleanup`，由它记录到 CleanupReport。
        #   提交失败 → 登记被丢弃 → 文件从未被删 → 数据完整。
        for version in session.scalars(
            select(DocumentVersion).where(DocumentVersion.document_id == document.id)
        ).all():
            still_referenced = session.scalar(
                select(func.count(DocumentVersion.id)).where(
                    DocumentVersion.file_path == version.file_path,
                    # 排除本次要删除的版本自身
                    DocumentVersion.id.not_in(version_ids),
                )
            )
            if still_referenced:
                logger.info(
                    "保留物理文件（仍被 %d 个其他版本引用）version=%s",
                    int(still_referenced),
                    version.id,
                )
                continue
            # ★ 只登记，不删除（删除推迟到提交成功后）
            pending_paths.append(version.file_path)

        if pending_paths:
            from app.services.deferred_cleanup import schedule_file_cleanup

            schedule_file_cleanup(session, pending_paths)
            logger.info(
                "已登记 %d 个文件待提交后清理 document=%s",
                len(pending_paths),
                document_id,
            )
        session.execute(
            Citation.__table__.update()
            .where(Citation.document_id == document.id)
            .values(is_valid=0, document_id=None, version_id=None, chunk_id=None)
        )
        session.execute(
            DocumentVersion.__table__.delete().where(DocumentVersion.document_id == document.id)
        )
        session.execute(Document.__table__.delete().where(Document.id == document.id))
        # SQLite is already the search gate. Physical vector cleanup is best-effort
        # and also scheduled after commit so a failed deletion cannot erase an
        # index that SQLite still considers valid.
        for vid in version_ids:
            _schedule_vector_cleanup(session, version_id=vid, user_id=user_id)
        logger.info("文档已硬删除（引用快照保留）document=%s", document_id)
        return

    session.flush()
    for vid in version_ids:
        _schedule_vector_cleanup(session, version_id=vid, user_id=user_id)
    logger.info("文档已软删除 document=%s", document_id)


def _schedule_vector_cleanup(session: Session, *, version_id: str, user_id: str) -> None:
    """Register after-commit best-effort removal; never block a data deletion."""
    pending = session.info.setdefault("xuemai_pending_vector_cleanup", [])
    if (version_id, user_id) not in pending:
        pending.append((version_id, user_id))


def flush_vector_cleanup(session: Session) -> None:
    """Called after commit; if it fails, eligibility is still enforced by SQLite."""
    from app.rag.indexing.service import delete_version_vectors

    for version_id, user_id in session.info.pop("xuemai_pending_vector_cleanup", []):
        delete_version_vectors(version_id=version_id, user_id=user_id)


def _discard_vector_cleanup(session: Session) -> None:
    session.info.pop("xuemai_pending_vector_cleanup", None)


# ---------------------------------------------------------------------------
# 文件访问
# ---------------------------------------------------------------------------


def resolve_version_file(
    session: Session,
    *,
    user_id: str,
    document_id: str,
    version_id: str,
    include_deleted: bool = False,
) -> tuple[DocumentVersion, Path]:
    """解析待下载文件的绝对路径（含归属与路径穿越校验）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        document_id: 文档 ID。
        version_id: 版本 ID。
        include_deleted: 是否允许访问已软删除的资料。
            ★ 默认 **False**（第三轮收紧）。设计文档未授权"软删除后仍可普通下载"：
              §9.7 要求删除后立即禁止参与检索，§8.3 的删除影响矩阵把
              "可下载"与"引用快照可展示"区分开——引用靠 `quote`/`document_title`
              等快照字段展示，**不需要**再打开原始文件。
              因此普通下载接口对已删资料返回 404，仅管理/恢复路径可显式放开。

    Returns:
        (版本对象, 绝对路径)。

    Raises:
        DocumentNotFoundError: 文档不存在、不属于当前用户或已删除。
        VersionNotFoundError: 版本不属于该文档。
        FileMissingError: 数据库有记录但文件缺失（410）。
    """
    from app.core.exceptions import FileMissingError

    document = _get_owned_document(
        session,
        user_id=user_id,
        document_id=document_id,
        include_deleted=include_deleted,
    )
    version = session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document.id,
            # ★ 版本归属也必须校验（复合外键已保证一致，这里再显式限定一次）
            DocumentVersion.user_id == user_id,
        )
    )
    if version is None:
        raise VersionNotFoundError(details={"document_id": document.id, "version_id": version_id})

    path = resolve_storage_path(_storage_root(), version.file_path)
    if not path.exists() or not path.is_file():
        raise FileMissingError(
            "原始文件已丢失，无法预览或下载",
            details={"version_id": version.id},
        )
    return version, path


def download_filename(version: DocumentVersion) -> str:
    """下载响应的文件名（已清洗，避免响应头注入）。"""
    return sanitize_filename(version.file_name)


def content_type_for(version: DocumentVersion) -> str:
    """按扩展名返回 Content-Type。"""
    return C.CONTENT_TYPES.get(version.file_ext, "application/octet-stream")


# ---------------------------------------------------------------------------
# 重新索引
# ---------------------------------------------------------------------------


def reindex_document(
    session: Session, *, user_id: str, document_id: str, version_id: str | None = None
):
    """为文档的某个版本重新入队处理任务（202）。

    Raises:
        DocumentNotFoundError: 文档不存在或不属于当前用户。
        VersionNotFoundError: 指定版本不属于该文档。
        TaskConflictError: 该版本已有进行中的任务（409）。
    """
    # ★ 已软删除的资料不得重新索引：
    #   否则会把已删除内容重新送进解析/切分流水线，产生"已删但可检索"的状态
    #   （违反 03 §9.7 "删除后立即排除"）。这里用 include_deleted=False，
    #   已删除资料统一表现为 404（不泄露它曾经存在）。
    document = _get_owned_document(
        session, user_id=user_id, document_id=document_id, include_deleted=False
    )
    target_id = version_id or document.current_version_id
    if target_id is None:
        raise VersionNotFoundError(details={"document_id": document.id, "version_id": None})

    version = session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == target_id,
            DocumentVersion.document_id == document.id,
        )
    )
    if version is None:
        raise VersionNotFoundError(details={"document_id": document.id, "version_id": target_id})

    task = task_service.enqueue_ingest_task(
        session,
        user_id=user_id,
        version_id=version.id,
        task_type=C.TaskType.REINDEX,
    )
    return task_service.to_brief(task), version.id


def serialize_meta(meta: dict[str, object] | None) -> str | None:
    """把任务 meta 字典序列化为 JSON 字符串（安全，不含敏感信息）。"""
    if not meta:
        return None
    return json.dumps(meta, ensure_ascii=False, sort_keys=True)


# 保留导入：会话与消息在后续统计与引用校验中使用
_ = (ChatMessage, ChatSession, or_)

__all__ = [
    "DEFAULT_SORT",
    "MAX_TITLE_LENGTH",
    "SORTABLE_FIELDS",
    "UploadOutcome",
    "content_type_for",
    "delete_document",
    "download_filename",
    "get_document",
    "list_chunks",
    "list_documents",
    "list_versions",
    "reindex_document",
    "resolve_version_file",
    "serialize_meta",
    "update_document",
    "upload_document",
    "upload_version",
]
