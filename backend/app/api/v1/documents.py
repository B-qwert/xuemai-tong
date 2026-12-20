"""资料（文档）管理路由。

严格对齐 `docs/contracts/openapi.yaml` 的 `/api/v1/documents*`：
- `GET    /documents`                              列表
- `POST   /documents/upload`                       上传（201 新建 / 200 重复）
- `GET    /documents/{id}`                         详情
- `PATCH  /documents/{id}`                         更新元数据
- `DELETE /documents/{id}`                         删除（204；`hard=true` 物理删除）
- `GET    /documents/{id}/versions`                版本列表
- `POST   /documents/{id}/versions`                上传新版本（201）
- `GET    /documents/{id}/versions/{vid}/file`     下载/预览（支持 Range）
- `GET    /documents/{id}/chunks`                  文本块列表
- `POST   /documents/{id}/reindex`                 重新索引（202）

★ 上传安全要点见 `services/document_service.py` 与 `utils/files.py` 的模块注释。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from app.api.deps import CurrentUserDep, DbSession, Pagination
from app.core.constants import DocType, DocumentStatus
from app.schemas.document import (
    ChunkPage,
    DocumentDetail,
    DocumentListItem,
    DocumentPage,
    DocumentUpdate,
    ReindexRequest,
    ReindexResponse,
    UploadResponse,
    VersionPage,
)
from app.services import document_service
from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status
from fastapi.responses import FileResponse

router = APIRouter(prefix="/documents", tags=["documents"])

#: 下载响应的缓存策略：文件内容寻址（哈希命名），可长期缓存但需允许 Range
FILE_CACHE_CONTROL = "private, max-age=3600"


@router.get(
    "",
    response_model=DocumentPage,
    summary="文档列表",
    description="按 `sort`（默认 created_at:desc）分页返回当前用户的文档。",
)
def list_documents(
    db: DbSession,
    user: CurrentUserDep,
    pagination: Pagination,
    semester_id: Annotated[str | None, Query(description="按学期过滤")] = None,
    course_id: Annotated[str | None, Query(description="按课程过滤")] = None,
    doc_type: Annotated[DocType | None, Query(description="按文档类型过滤")] = None,
    doc_status: Annotated[
        DocumentStatus | None,
        Query(alias="status", description="按当前版本状态过滤"),
    ] = None,
    keyword: Annotated[str | None, Query(description="按标题模糊搜索")] = None,
    include_deleted: Annotated[bool, Query(description="是否包含已删除")] = False,
    sort: Annotated[
        str, Query(description="排序，格式 field:asc|desc")
    ] = document_service.DEFAULT_SORT,
) -> DocumentPage:
    """文档分页列表。"""
    page = document_service.list_documents(
        db,
        user_id=user.id,
        page=pagination.page,
        page_size=pagination.page_size,
        semester_id=semester_id,
        course_id=course_id,
        doc_type=doc_type.value if doc_type else None,
        status=doc_status.value if doc_status else None,
        keyword=keyword,
        include_deleted=include_deleted,
        sort=sort,
    )
    return DocumentPage.model_validate(page.model_dump())


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="上传文档",
    description=(
        "上传单个文件并创建逻辑文档与首个版本，随后异步执行解析、切分、向量化。\n\n"
        "- 新文件：返回 **201**，`task` 非空，`duplicate=false`。\n"
        "- 哈希已存在：返回 **200**，返回已有文档，`task=null`，`duplicate=true`。"
    ),
    responses={
        200: {"description": "文件已存在（哈希去重）"},
        400: {"description": "参数校验失败或空文件"},
        404: {"description": "课程不存在"},
        413: {"description": "文件超过大小限制"},
        415: {"description": "不支持的文件格式"},
    },
)
def upload_document(
    db: DbSession,
    user: CurrentUserDep,
    response: Response,
    file: Annotated[UploadFile, File(description="支持 .pdf/.docx/.md/.txt，≤ 50 MB")],
    course_id: Annotated[str, Form(description="所属课程 ID")],
    title: Annotated[str | None, Form(max_length=200, description="文档标题")] = None,
    doc_type: Annotated[DocType, Form(description="文档类型")] = DocType.OTHER,
    description: Annotated[str | None, Form(max_length=1000, description="描述")] = None,
) -> UploadResponse:
    """上传文档（新文件 201 / 重复 200）。"""
    declared = getattr(file, "size", None)
    outcome = document_service.upload_document(
        db,
        user_id=user.id,
        stream=file.file,
        filename=file.filename,
        declared_size=declared,
        course_id=course_id,
        title=title,
        doc_type=doc_type.value,
        description=description,
    )
    if outcome.duplicate:
        response.status_code = status.HTTP_200_OK
    return outcome.response


@router.get(
    "/{document_id}",
    response_model=DocumentDetail,
    summary="文档详情（含版本列表）",
    responses={404: {"description": "文档不存在"}},
)
def get_document(db: DbSession, user: CurrentUserDep, document_id: str) -> DocumentDetail:
    """文档详情。"""
    return document_service.get_document(db, user_id=user.id, document_id=document_id)


@router.patch(
    "/{document_id}",
    response_model=DocumentListItem,
    summary="更新文档元数据",
    responses={400: {"description": "参数校验失败"}, 404: {"description": "文档不存在"}},
)
def update_document(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    payload: DocumentUpdate,
) -> DocumentListItem:
    """更新文档元数据（title / doc_type / description）。"""
    return document_service.update_document(
        db, user_id=user.id, document_id=document_id, payload=payload
    )


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除文档",
    description=(
        "默认软删除（`deleted_at` 置值、引用标记失效、取消未完成任务）。"
        "`hard=true` 时额外删除原始文件、文本块与版本记录。\n\n"
        "**注意**：引用记录不会被删除（历史答案的可核验性是核心价值）。"
    ),
    responses={404: {"description": "文档不存在"}},
)
def delete_document(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    hard: Annotated[bool, Query(description="是否物理删除（含文件）")] = False,
) -> Response:
    """删除文档。"""
    document_service.delete_document(db, user_id=user.id, document_id=document_id, hard=hard)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{document_id}/versions",
    response_model=VersionPage,
    summary="版本列表",
    responses={404: {"description": "文档不存在"}},
)
def list_versions(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    pagination: Pagination,
) -> VersionPage:
    """版本分页列表。"""
    return document_service.list_versions(
        db,
        user_id=user.id,
        document_id=document_id,
        page=pagination.page,
        page_size=pagination.page_size,
    )


@router.post(
    "/{document_id}/versions",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="上传新版本",
    responses={
        404: {"description": "文档不存在"},
        409: {"description": "文件内容已存在"},
        413: {"description": "文件超过大小限制"},
        415: {"description": "不支持的文件格式"},
    },
)
def upload_version(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    file: Annotated[UploadFile, File(description="新版本文件")],
) -> UploadResponse:
    """上传新版本（version_no 递增）。"""
    declared = getattr(file, "size", None)
    return document_service.upload_version(
        db,
        user_id=user.id,
        document_id=document_id,
        stream=file.file,
        filename=file.filename,
        declared_size=declared,
    )


@router.get(
    "/{document_id}/versions/{version_id}/file",
    summary="下载/预览原始文件",
    description=(
        "支持 HTTP Range 请求（供 PDF.js 分片加载）。\n\n"
        "文件按内容哈希存储，响应 `Content-Disposition` 使用清洗后的原始文件名。"
    ),
    response_class=FileResponse,
    responses={
        200: {"description": "文件内容"},
        404: {"description": "版本不存在"},
        410: {"description": "数据库有记录但原始文件缺失"},
    },
)
def download_file(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    version_id: str,
) -> FileResponse:
    """返回原始文件（支持 Range）。"""
    version, path = document_service.resolve_version_file(
        db, user_id=user.id, document_id=document_id, version_id=version_id
    )
    filename = document_service.download_filename(version)
    return FileResponse(
        path=Path(path),
        media_type=document_service.content_type_for(version),
        filename=filename,
        content_disposition_type="inline",
        headers={"Cache-Control": FILE_CACHE_CONTROL},
    )


@router.get(
    "/{document_id}/chunks",
    response_model=ChunkPage,
    summary="查看文本块",
    responses={404: {"description": "文档或版本不存在"}},
)
def list_chunks(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    pagination: Pagination,
    version_id: Annotated[str | None, Query(description="指定版本，默认当前版本")] = None,
    chunk_type: Annotated[str, Query(pattern="^(parent|child)$")] = "child",
) -> ChunkPage:
    """文本块分页列表。"""
    return document_service.list_chunks(
        db,
        user_id=user.id,
        document_id=document_id,
        page=pagination.page,
        page_size=pagination.page_size,
        version_id=version_id,
        chunk_type=chunk_type,
    )


@router.post(
    "/{document_id}/reindex",
    response_model=ReindexResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="重新索引",
    description="删除该版本已有的文本块与向量后重新解析入库，保证幂等。",
    responses={
        404: {"description": "文档或版本不存在"},
        409: {"description": "该版本已有进行中的任务"},
    },
)
def reindex_document(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    payload: ReindexRequest | None = None,
) -> ReindexResponse:
    """重新索引（入队 202）。"""
    version_id = payload.version_id if payload else None
    brief, target_version_id = document_service.reindex_document(
        db, user_id=user.id, document_id=document_id, version_id=version_id
    )
    return ReindexResponse(task=brief, version_id=target_version_id)


__all__ = ["router"]
