"""资料学习网页的业务编排：生成、缓存、页面、导出、导入与幂等。

关键边界：
- 同一用户 + 原文件内容 SHA-256 + 流水线版本 只保留一份结果；再次生成/打开命中缓存 0 次模型调用。
- 只有显式 force=true / regenerate 才重新调用模型；失败时不写入或更新任何行，旧页面保持不变。
- 完整学习包导入永远不调用模型；先完整校验，再在同一事务中创建“导入学习网页”占位资料与页面。
- 所有查询都带当前用户过滤；占位资料没有版本与 chunks，不进入检索/问答/图谱。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.budget import TaskBudget
from app.core.config import settings
from app.core.exceptions import (
    CourseNotFoundError,
    DocumentNotFoundError,
    FileMissingError,
)
from app.models import Course, Document, DocumentVersion, StudySite
from app.schemas.study_site import (
    StudySiteContent,
    StudySiteSummary,
)
from app.services.study_site.errors import (
    StudySiteGenerationError,
    StudySiteNotFoundError,
    StudySiteNotReadyError,
    StudySiteSourceEmptyError,
    StudySiteUnavailableError,
)
from app.services.study_site.generator import generate_study_content
from app.services.study_site.package import (
    build_package_zip,
    referenced_asset_paths,
    safe_export_filename,
    validate_package_zip,
)
from app.services.study_site.source import load_source_bundle, sniff_image
from app.services.study_site.template import render_site_html
from app.utils.files import resolve_storage_path
from app.utils.ids import new_uuid
from app.utils.time import utc_now_iso

logger = logging.getLogger(__name__)

IMPORTED_DOC_DESCRIPTION = "导入的学习网页（仅学习页面，不参与原文检索）"

_lock_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


@dataclass(frozen=True)
class GeneratedOutcome:
    """生成/复用结果。"""

    site: StudySite
    cache_hit: bool
    llm_calls: int
    message: str


@dataclass(frozen=True)
class ImportedOutcome:
    """学习包导入结果（llm_calls 恒为 0）。"""

    site: StudySite
    duplicate: bool
    cache_hit: bool
    llm_calls: int
    message: str


def cache_key_for(source_sha256: str, pipeline_version: str) -> str:
    """缓存键：原文件 SHA-256 + 流水线/提示词/模板版本。"""
    return hashlib.sha256(f"{source_sha256}|{pipeline_version}".encode()).hexdigest()


@contextmanager
def _key_lock(key: str) -> Iterator[None]:
    """同一缓存键的生成/导入在本进程内串行化，避免双击并发重复扣费。"""
    with _lock_guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        yield


def _storage_root() -> Path:
    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def _encode_assets(assets: dict[str, bytes]) -> str:
    """把已验证图片编码为可持久化的 JSON（含路径/媒体类型/SHA-256/base64）。"""
    rows: list[dict[str, Any]] = []
    for path in sorted(assets):
        data = assets[path]
        media_type = sniff_image(data)
        if media_type is None:
            raise StudySiteGenerationError("学习网页包含不受支持的图片格式，无法保存")
        rows.append(
            {
                "path": path,
                "media_type": media_type,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
                "data_b64": base64.b64encode(data).decode("ascii"),
            }
        )
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def _decode_assets(assets_json: str) -> dict[str, bytes]:
    """解码并校验 assets_json；损坏时拒绝展示/导出，不伪造页面。"""
    try:
        rows = json.loads(assets_json or "[]")
    except ValueError as exc:
        raise StudySiteGenerationError(
            "本地学习网页图片缓存损坏，请重新生成或重新导入学习包"
        ) from exc
    if not isinstance(rows, list):
        raise StudySiteGenerationError("本地学习网页图片缓存损坏，请重新生成或重新导入学习包")
    assets: dict[str, bytes] = {}
    try:
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("invalid row")
            path = row.get("path")
            if not isinstance(path, str) or path in assets:
                raise ValueError("invalid path")
            path_obj = Path(path)
            if path_obj.is_absolute() or ".." in path_obj.parts or path.startswith("/"):
                raise ValueError("unsafe path")
            data = base64.b64decode(str(row.get("data_b64") or ""), validate=True)
            if sniff_image(data) is None:
                raise ValueError("invalid image")
            if hashlib.sha256(data).hexdigest() != row.get("sha256"):
                raise ValueError("checksum mismatch")
            assets[path] = data
    except (ValueError, binascii.Error, TypeError) as exc:
        raise StudySiteGenerationError(
            "本地学习网页图片缓存损坏，请重新生成或重新导入学习包"
        ) from exc
    return assets


def _load_content(row: StudySite) -> StudySiteContent:
    try:
        return StudySiteContent.model_validate_json(row.site_json)
    except (ValidationError, ValueError) as exc:
        raise StudySiteGenerationError(
            "本地学习网页内容缓存损坏，请重新生成或重新导入学习包"
        ) from exc


def _load_payload(row: StudySite) -> tuple[StudySiteContent, dict[str, bytes]]:
    content = _load_content(row)
    assets = _decode_assets(row.assets_json)
    if set(referenced_asset_paths(content)) != set(assets):
        raise StudySiteGenerationError("本地学习网页图片缓存不完整，请重新生成或重新导入学习包")
    return content, assets


def _summary_from_content(row: StudySite, content: StudySiteContent) -> StudySiteSummary:
    return StudySiteSummary(
        id=row.id,
        document_id=row.document_id,
        title=row.title,
        origin=row.origin,  # type: ignore[arg-type]
        source_type=row.source_type,  # type: ignore[arg-type]
        pipeline_version=row.pipeline_version,
        source_sha256=row.source_sha256,
        generated_at=content.meta.generated_at,
        section_count=len(content.sections),
        knowledge_count=content.knowledge_count(),
        question_count=content.question_count(),
        asset_count=len(referenced_asset_paths(content)),
        llm_calls=content.meta.llm_calls,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def summarize_site(row: StudySite, *, strict: bool = True) -> StudySiteSummary:
    """把 ORM 行转为摘要；列表展示可用 strict=False 做安全降级。"""
    try:
        content = _load_content(row)
    except StudySiteGenerationError:
        if strict:
            raise
        return StudySiteSummary(
            id=row.id,
            document_id=row.document_id,
            title=row.title,
            origin=row.origin,  # type: ignore[arg-type]
            source_type=row.source_type,  # type: ignore[arg-type]
            pipeline_version=row.pipeline_version,
            source_sha256=row.source_sha256,
            generated_at=row.created_at,
            section_count=0,
            knowledge_count=0,
            question_count=0,
            asset_count=0,
            llm_calls=0,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
    return _summary_from_content(row, content)


def study_sites_for_documents(
    session: Session, *, user_id: str, document_ids: list[str]
) -> dict[str, StudySiteSummary]:
    """批量查询资料列表/详情要挂出的学习网页摘要（只读、不调用模型）。"""
    ids = [doc_id for doc_id in document_ids if doc_id]
    if not ids:
        return {}
    rows = session.scalars(
        select(StudySite).where(StudySite.user_id == user_id, StudySite.document_id.in_(ids))
    ).all()
    return {row.document_id: summarize_site(row, strict=False) for row in rows}


def _get_owned_document(
    session: Session, *, user_id: str, document_id: str, include_deleted: bool = False
) -> Document:
    statement = select(Document).where(Document.id == document_id, Document.user_id == user_id)
    if not include_deleted:
        statement = statement.where(Document.deleted_at.is_(None))
    document = session.scalar(statement)
    if document is None:
        raise DocumentNotFoundError(details={"document_id": document_id})
    return document


def _get_owned_site(session: Session, *, user_id: str, site_id: str) -> tuple[StudySite, Document]:
    row = session.execute(
        select(StudySite, Document)
        .join(Document, Document.id == StudySite.document_id)
        .where(
            StudySite.id == site_id,
            StudySite.user_id == user_id,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
    ).first()
    if row is None:
        raise StudySiteNotFoundError(details={"site_id": site_id})
    return row[0], row[1]


def _site_for_document(session: Session, *, user_id: str, document_id: str) -> StudySite | None:
    return session.scalar(
        select(StudySite).where(StudySite.user_id == user_id, StudySite.document_id == document_id)
    )


def _site_for_source(
    session: Session, *, user_id: str, source_sha256: str, pipeline_version: str
) -> StudySite | None:
    return session.scalar(
        select(StudySite).where(
            StudySite.user_id == user_id,
            StudySite.source_sha256 == source_sha256,
            StudySite.pipeline_version == pipeline_version,
        )
    )


def _ready_version(session: Session, *, user_id: str, document: Document) -> DocumentVersion:
    """取资料当前版本并确认 ready；区分资料不存在(404)、未就绪(409)、疑似扫描件(422)。"""
    version = None
    if document.current_version_id:
        version = session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.id == document.current_version_id,
                DocumentVersion.document_id == document.id,
                DocumentVersion.user_id == user_id,
            )
        )
    if version is None:
        raise StudySiteNotReadyError(
            "该资料没有可用的当前版本，暂时不能生成学习网页；导入的学习网页没有原始文档，无法重新生成"
        )
    if version.status != "ready":
        error_text = (version.error_message or "").lower()
        scan_like = any(
            token in error_text for token in ("扫描", "无文本层", "no_text_layer", "ocr", "无文字")
        )
        if scan_like:
            raise StudySiteSourceEmptyError(
                "原资料解析时未检测到可提取的文字（可能是扫描件），本期不支持 OCR，无法生成学习网页",
                details={"reason": "PARSE_NO_TEXT_LAYER"},
            )
        raise StudySiteNotReadyError(
            "当前资料尚未解析就绪，暂时不能生成学习网页；请等待解析完成后再试",
            details={"document_id": document.id, "version_status": version.status},
        )
    return version


def _read_source(version: DocumentVersion) -> tuple[bytes, str]:
    path = resolve_storage_path(_storage_root(), version.file_path)
    if not path.is_file():
        raise FileMissingError(
            "原始文件已丢失，无法生成学习网页", details={"version_id": version.id}
        )
    data = path.read_bytes()
    if not data:
        raise StudySiteSourceEmptyError("原始文件为空，无法生成学习网页")
    return data, hashlib.sha256(data).hexdigest()


def _remove_placeholder(session: Session, document: Document) -> None:
    """导入占位资料被原始文档取代时软删除（不删除任何版本/引用）。"""
    if document.version_count == 0 and document.deleted_at is None:
        document.deleted_at = utc_now_iso()
        document.updated_at = utc_now_iso()


def _cache_is_usable(row: StudySite, *, content: StudySiteContent | None = None) -> bool:
    try:
        loaded, assets = _load_payload(row)
    except StudySiteGenerationError:
        return False
    if content is not None and loaded != content:
        return False
    _ = assets
    return True


def _payload_json(content: StudySiteContent, assets: dict[str, bytes]) -> tuple[str, str]:
    return (
        json.dumps(content.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")),
        _encode_assets(assets),
    )


def _apply_content_to_site(
    row: StudySite,
    *,
    document_id: str,
    content: StudySiteContent,
    assets: dict[str, bytes],
    origin: str,
    now: str,
) -> None:
    site_json, assets_json = _payload_json(content, assets)
    row.document_id = document_id
    row.source_sha256 = content.meta.source_sha256
    row.pipeline_version = content.meta.pipeline_version
    row.cache_key = cache_key_for(content.meta.source_sha256, content.meta.pipeline_version)
    row.title = content.title[:200]
    row.origin = origin
    row.source_type = content.meta.source_type
    row.site_json = site_json
    row.assets_json = assets_json
    row.updated_at = now


def _generate_for_document_locked(
    session: Session,
    *,
    user_id: str,
    document_id: str,
    client: Any,
    force: bool,
) -> GeneratedOutcome:
    """持锁执行：读取源文件 → 缓存判断 → 模型生成 → 校验渲染 → 原子更新。"""
    session.expire_all()
    document = _get_owned_document(session, user_id=user_id, document_id=document_id)
    version = _ready_version(session, user_id=user_id, document=document)
    data, source_sha256 = _read_source(version)
    pipeline_version = settings.STUDY_SITE_PIPELINE_VERSION
    key = cache_key_for(source_sha256, pipeline_version)
    existing = _site_for_document(session, user_id=user_id, document_id=document.id)
    cached_other = _site_for_source(
        session, user_id=user_id, source_sha256=source_sha256, pipeline_version=pipeline_version
    )

    # 先处理“导入包已存在于本机，后来上传原文档再生成”的托管缓存：直接改挂到原资料，0 次模型调用。
    if cached_other is not None and cached_other.document_id != document.id and existing is None:
        old_document = session.get(Document, cached_other.document_id)
        if old_document is not None and (
            old_document.version_count == 0 or old_document.deleted_at
        ):
            _remove_placeholder(session, old_document)
            cached_other.document_id = document.id
            cached_other.updated_at = utc_now_iso()
            session.commit()
            session.refresh(cached_other)
            existing = cached_other
        else:
            raise StudySiteGenerationError(
                "相同内容的生成缓存当前关联另一份仍在使用的资料，无法自动复用；请在该资料中打开学习网页"
            )

    if (
        existing is not None
        and not force
        and existing.source_sha256 == source_sha256
        and existing.pipeline_version == pipeline_version
        and existing.cache_key == key
        and _cache_is_usable(existing)
    ):
        return GeneratedOutcome(
            site=existing,
            cache_hit=True,
            llm_calls=0,
            message="已复用本机缓存中的学习网页（0 次模型调用）",
        )

    if client is None:
        raise StudySiteUnavailableError()

    bundle = load_source_bundle(
        data=data,
        file_ext=version.file_ext,
        file_name=version.file_name,
        document_title=document.title,
    )
    budget = TaskBudget(
        max_llm_calls=max(1, int(settings.STUDY_SITE_MAX_LLM_CALLS) + 1),
        max_seconds=float(settings.STUDY_SITE_MAX_SECONDS),
    )
    content_obj, llm_calls = generate_study_content(
        bundle,
        client=client,
        budget=budget,
        source_sha256=source_sha256,
        pipeline_version=pipeline_version,
    )
    referenced = referenced_asset_paths(content_obj)
    source_images = {image.asset_path: image.data for image in bundle.images}
    missing = [path for path in referenced if path not in source_images]
    if missing:
        raise StudySiteGenerationError("生成内容引用了未提取的图片，学习网页未生成")
    assets = {path: source_images[path] for path in referenced}
    # 渲染校验必须在写库之前：模板/资源/数据任何异常都不产生半成品页面。
    try:
        render_site_html(content_obj, assets)
    except StudySiteGenerationError:
        raise
    except Exception as exc:  # 模板内部意外错误不向用户泄漏堆栈
        logger.warning("学习网页模板渲染失败：%s", type(exc).__name__)
        raise StudySiteGenerationError("学习网页模板渲染失败，学习网页未生成") from exc

    now = utc_now_iso()
    try:
        if existing is not None:
            _apply_content_to_site(
                existing,
                document_id=document.id,
                content=content_obj,
                assets=assets,
                origin="generated",
                now=now,
            )
            site = existing
        elif cached_other is not None:
            # 行存在但旧缓存不可用（如旧版本/损坏），整页重生成后原地更新。
            _apply_content_to_site(
                cached_other,
                document_id=document.id,
                content=content_obj,
                assets=assets,
                origin="generated",
                now=now,
            )
            site = cached_other
        else:
            site = StudySite(
                id=new_uuid(),
                user_id=user_id,
                document_id=document.id,
                source_sha256=source_sha256,
                pipeline_version=pipeline_version,
                cache_key=key,
                title=content_obj.title,
                origin="generated",
                source_type="document",
                site_json="{}",
                assets_json="[]",
                created_at=now,
                updated_at=now,
            )
            _apply_content_to_site(
                site,
                document_id=document.id,
                content=content_obj,
                assets=assets,
                origin="generated",
                now=now,
            )
            session.add(site)
        session.commit()
        session.refresh(site)
    except IntegrityError as exc:
        session.rollback()
        raise StudySiteGenerationError("保存学习网页时发生缓存冲突，请重试") from exc
    except Exception:
        session.rollback()
        raise
    return GeneratedOutcome(
        site=site,
        cache_hit=False,
        llm_calls=llm_calls,
        message=f"学习网页已生成（{llm_calls} 次模型调用）；请自行核对原文",
    )


def generate_for_document(
    session: Session,
    *,
    user_id: str,
    document_id: str,
    client: Any,
    force: bool = False,
) -> GeneratedOutcome:
    """为资料当前 ready 版本生成学习网页；默认命中缓存 0 次模型调用。"""
    document = _get_owned_document(session, user_id=user_id, document_id=document_id)
    version = _ready_version(session, user_id=user_id, document=document)
    lock_key = f"study:{user_id}:{version.sha256}:{settings.STUDY_SITE_PIPELINE_VERSION}"
    with _key_lock(lock_key):
        return _generate_for_document_locked(
            session,
            user_id=user_id,
            document_id=document_id,
            client=client,
            force=force,
        )


def regenerate_site(
    session: Session, *, user_id: str, site_id: str, client: Any
) -> GeneratedOutcome:
    """显式重新生成：只对仍有 ready 原始文档的资料有效；失败保留旧页面。"""
    _row, document = _get_owned_site(session, user_id=user_id, site_id=site_id)
    if document.version_count == 0 or not document.current_version_id:
        raise StudySiteNotReadyError(
            "该学习网页来自导入包，资料库中没有原始文档，无法重新生成；"
            "请先上传原始文档，再在对应资料上生成学习网页"
        )
    _ready_version(session, user_id=user_id, document=document)
    return generate_for_document(
        session, user_id=user_id, document_id=document.id, client=client, force=True
    )


def get_document_site_summary(
    session: Session, *, user_id: str, document_id: str
) -> StudySiteSummary:
    document = _get_owned_document(session, user_id=user_id, document_id=document_id)
    row = _site_for_document(session, user_id=user_id, document_id=document.id)
    if row is None:
        raise StudySiteNotFoundError("该资料还没有学习网页，请先生成或导入学习包")
    return summarize_site(row, strict=True)


def get_site_summary(session: Session, *, user_id: str, site_id: str) -> StudySiteSummary:
    row, _document = _get_owned_site(session, user_id=user_id, site_id=site_id)
    return summarize_site(row, strict=True)


def get_site_page(session: Session, *, user_id: str, site_id: str) -> str:
    """服务端固定模板渲染的自包含 HTML（不调用模型、不写库）。"""
    row, _document = _get_owned_site(session, user_id=user_id, site_id=site_id)
    content, assets = _load_payload(row)
    return render_site_html(content, assets)


def export_site_package(session: Session, *, user_id: str, site_id: str) -> tuple[bytes, str]:
    """导出学习包 ZIP 与安全下载文件名（不调用模型、不写库）。"""
    row, _document = _get_owned_site(session, user_id=user_id, site_id=site_id)
    content, assets = _load_payload(row)
    zip_bytes = build_package_zip(content, assets)
    return zip_bytes, safe_export_filename(content.title)


def _create_imported_placeholder(
    session: Session, *, user_id: str, course_id: str, content: StudySiteContent
) -> Document:
    now = utc_now_iso()
    document = Document(
        id=new_uuid(),
        user_id=user_id,
        course_id=course_id,
        title=content.title[:100],
        doc_type="other",
        current_version_id=None,
        version_count=0,
        description=IMPORTED_DOC_DESCRIPTION,
        created_at=now,
        updated_at=now,
    )
    session.add(document)
    session.flush()
    return document


def import_package(
    session: Session,
    *,
    user_id: str,
    course_id: str,
    raw: bytes,
) -> ImportedOutcome:
    """导入完整学习包：完整校验 → 幂等/创占位资料 → 保存页面。全程不调用模型。"""
    course = session.scalar(select(Course).where(Course.id == course_id, Course.user_id == user_id))
    if course is None:
        raise CourseNotFoundError(details={"course_id": course_id})
    validated = validate_package_zip(raw)  # 先完整校验，任何失败都不写库
    content = validated.content
    assets = validated.assets
    source_sha256 = content.meta.source_sha256
    pipeline_version = content.meta.pipeline_version
    key = cache_key_for(source_sha256, pipeline_version)
    source_json, assets_json = _payload_json(content, assets)

    with _key_lock(f"import:{user_id}:{source_sha256}:{pipeline_version}"):
        session.expire_all()
        existing = _site_for_source(
            session, user_id=user_id, source_sha256=source_sha256, pipeline_version=pipeline_version
        )
        if existing is not None:
            old_document = session.get(Document, existing.document_id)
            if old_document is not None and old_document.deleted_at is None:
                return ImportedOutcome(
                    site=existing,
                    duplicate=True,
                    cache_hit=True,
                    llm_calls=0,
                    message="相同学习包已在资料库中，已复用已有学习网页（0 次模型调用，未重复创建）",
                )
            # 旧资料已删除时：创建新的占位资料并把缓存改挂过去（不恢复已删除的原资料）。
            placeholder = _create_imported_placeholder(
                session, user_id=user_id, course_id=course_id, content=content
            )
            existing.document_id = placeholder.id
            existing.title = content.title[:200]
            existing.origin = "imported"
            existing.site_json = source_json
            existing.assets_json = assets_json
            existing.cache_key = key
            existing.updated_at = utc_now_iso()
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise StudySiteGenerationError("保存导入的学习网页时发生冲突，请重试") from exc
            session.refresh(existing)
            return ImportedOutcome(
                site=existing,
                duplicate=False,
                cache_hit=False,
                llm_calls=0,
                message="学习包已导入（0 次模型调用，旧资料已删除，已新建导入学习网页资料）",
            )

        now = utc_now_iso()
        try:
            placeholder = _create_imported_placeholder(
                session, user_id=user_id, course_id=course_id, content=content
            )
            site = StudySite(
                id=new_uuid(),
                user_id=user_id,
                document_id=placeholder.id,
                source_sha256=source_sha256,
                pipeline_version=pipeline_version,
                cache_key=key,
                title=content.title[:200],
                origin="imported",
                source_type="document",
                site_json=source_json,
                assets_json=assets_json,
                created_at=now,
                updated_at=now,
            )
            session.add(site)
            session.commit()
            session.refresh(site)
        except IntegrityError as exc:
            session.rollback()
            raise StudySiteGenerationError("保存导入的学习网页时发生冲突，请重试") from exc
        except Exception:
            session.rollback()
            raise
        return ImportedOutcome(
            site=site,
            duplicate=False,
            cache_hit=False,
            llm_calls=0,
            message="学习包已导入：已在所选课程下创建“导入学习网页”资料记录（0 次模型调用）",
        )


__all__ = [
    "IMPORTED_DOC_DESCRIPTION",
    "GeneratedOutcome",
    "ImportedOutcome",
    "cache_key_for",
    "export_site_package",
    "generate_for_document",
    "get_document_site_summary",
    "get_site_page",
    "get_site_summary",
    "import_package",
    "regenerate_site",
    "study_sites_for_documents",
    "summarize_site",
]
