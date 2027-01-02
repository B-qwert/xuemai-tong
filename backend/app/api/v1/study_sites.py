"""资料学习网页（study-sites）API：生成/缓存、页面、导出 ZIP 与导入 ZIP。"""

from __future__ import annotations

from typing import Annotated, Any
from urllib.parse import quote

from app.api.deps import CurrentUserDep, DbSession
from app.core.config import settings
from app.schemas.study_site import (
    StudySiteGenerateRequest,
    StudySiteImportResponse,
    StudySiteResponse,
    StudySiteSummary,
)
from app.services import chat_service
from app.services.study_site import service as study_site_service
from app.services.study_site.errors import StudyPackageError, StudyPackageTooLargeError
from app.services.study_site.template import PAGE_CSP
from fastapi import APIRouter, File, Form, Response, UploadFile
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["study-sites"])


def _client() -> Any | None:
    """真实调用复用现有付费授权门禁（env + Key + 持久化 SQLite 批次预算）。

    测试边界可覆盖该函数注入受预算约束的 MockTransport 客户端，绝不发起真实调用。
    """
    return chat_service.paid_client_if_authorized_else_none()


def _generate_response(outcome: study_site_service.GeneratedOutcome) -> StudySiteResponse:
    return StudySiteResponse(
        site=study_site_service.summarize_site(outcome.site, strict=True),
        cache_hit=outcome.cache_hit,
        llm_calls=outcome.llm_calls,
        message=outcome.message,
    )


@router.post(
    "/documents/{document_id}/study-site",
    response_model=StudySiteResponse,
    summary="生成或复用学习网页",
)
def generate_study_site(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    payload: StudySiteGenerateRequest | None = None,
) -> StudySiteResponse:
    """按源文件哈希 + 流水线版本缓存；默认 force=False，只有显式 force 才重新调用模型。"""
    outcome = study_site_service.generate_for_document(
        db,
        user_id=user.id,
        document_id=document_id,
        client=_client(),
        force=bool(payload.force) if payload else False,
    )
    return _generate_response(outcome)


@router.get(
    "/documents/{document_id}/study-site",
    response_model=StudySiteSummary,
    summary="获取资料当前的学习网页摘要",
)
def get_document_study_site(
    db: DbSession, user: CurrentUserDep, document_id: str
) -> StudySiteSummary:
    return study_site_service.get_document_site_summary(
        db, user_id=user.id, document_id=document_id
    )


@router.post(
    "/study-sites/import",
    response_model=StudySiteImportResponse,
    status_code=201,
    summary="导入学习包 ZIP（0 次模型调用）",
)
def import_study_site_package(
    db: DbSession,
    user: CurrentUserDep,
    response: Response,
    file: Annotated[UploadFile, File(description="由“导出学习包 ZIP”生成的学习包（.zip）")],
    course_id: Annotated[str, Form(description="导入学习网页资料记录归入的课程 ID")],
) -> StudySiteImportResponse:
    """完整校验后幂等导入；不调用任何模型。"""
    filename = (file.filename or "").strip()
    if filename and not filename.lower().endswith(".zip"):
        raise StudyPackageError("请选择 .zip 格式的学习包（ZIP 文件）")
    max_bytes = int(settings.STUDY_SITE_MAX_ZIP_MB) * 1024 * 1024
    raw = file.file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise StudyPackageTooLargeError(
            f"学习包超过大小上限 {settings.STUDY_SITE_MAX_ZIP_MB} MB，已拒绝导入"
        )
    outcome = study_site_service.import_package(db, user_id=user.id, course_id=course_id, raw=raw)
    response.status_code = 200 if outcome.duplicate else 201
    return StudySiteImportResponse(
        site=study_site_service.summarize_site(outcome.site, strict=True),
        duplicate=outcome.duplicate,
        cache_hit=outcome.cache_hit,
        llm_calls=outcome.llm_calls,
        message=outcome.message,
    )


@router.get(
    "/study-sites/{site_id}",
    response_model=StudySiteSummary,
    summary="获取学习网页摘要",
)
def get_study_site(db: DbSession, user: CurrentUserDep, site_id: str) -> StudySiteSummary:
    return study_site_service.get_site_summary(db, user_id=user.id, site_id=site_id)


@router.post(
    "/study-sites/{site_id}/regenerate",
    response_model=StudySiteResponse,
    summary="显式重新生成已有学习网页",
)
def regenerate_study_site(db: DbSession, user: CurrentUserDep, site_id: str) -> StudySiteResponse:
    """只有用户明确要求时才绕过缓存；失败保留上一版；导入占位资料返回 409。"""
    outcome = study_site_service.regenerate_site(
        db, user_id=user.id, site_id=site_id, client=_client()
    )
    return _generate_response(outcome)


@router.get(
    "/study-sites/{site_id}/page",
    response_class=HTMLResponse,
    summary="打开自包含学习网页",
)
def get_study_site_page(db: DbSession, user: CurrentUserDep, site_id: str) -> HTMLResponse:
    html = study_site_service.get_site_page(db, user_id=user.id, site_id=site_id)
    return HTMLResponse(
        content=html,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": PAGE_CSP,
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/study-sites/{site_id}/export",
    summary="导出学习包 ZIP",
    responses={200: {"content": {"application/zip": {}}, "description": "学习包 ZIP"}},
)
def export_study_site(db: DbSession, user: CurrentUserDep, site_id: str) -> Response:
    zip_bytes, filename = study_site_service.export_site_package(
        db, user_id=user.id, site_id=site_id
    )
    encoded = quote(filename, safe="")
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"study-site-package.zip\"; filename*=UTF-8''{encoded}"
            ),
            "Content-Length": str(len(zip_bytes)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


__all__ = ["router"]
