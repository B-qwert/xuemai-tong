"""学习包 ZIP 的构建、导出与安全导入校验。

ZIP 结构（schema_version=1）：

    manifest.json   清单：格式/流水线版本、源文件哈希、标题、生成时间、文件清单与校验值
    site.json       结构化讲解、题目/解答、来源锚点（不含原始密钥/对话/路径）
    index.html      自包含离线页面（校验但不信任导入包的 HTML，导入时由固定模板重建）
    assets/...      页面引用的位图（PNG/JPEG/GIF/WebP）

导入校验顺序：ZIP 魔数与总大小 → 条目路径/类型/加密/大小 → manifest 版本与 schema →
文件清单/哈希 → site.json 结构与来源一致性 → assets 类型/引用一致性 → 固定模板可渲染。
任何一步失败都在写库之前拒绝，不产生半成品页面，也不调用模型。
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any

from pydantic import ValidationError

from app.core.config import settings
from app.schemas.study_site import (
    StudyPackageManifest,
    StudySiteContent,
)
from app.services.study_site.errors import (
    StudyPackageError,
    StudyPackageTooLargeError,
    StudyPackageUnsafeError,
    StudyPackageUnsupportedError,
    StudySiteGenerationError,
)
from app.services.study_site.source import sniff_image
from app.services.study_site.template import render_site_html

PACKAGE_SCHEMA_VERSION = 1
PACKAGE_TYPE = "xuemai-study-package"
_MAGIC_ZIP = b"PK\x03\x04"
_EMPTY_ZIP = b"PK\x05\x06"
_ASSET_RE = re.compile(r"^assets/[a-z0-9][a-z0-9-]{0,60}\.(png|jpg|jpeg|gif|webp)$")
_ALLOWED_FIXED = {"manifest.json", "site.json", "index.html"}
_ALLOWED_METHODS = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
_MAX_MEMBERS = 200
_MAX_MANIFEST_BYTES = 1024 * 1024
_MAX_SITE_JSON_BYTES = 16 * 1024 * 1024
_MAX_HTML_BYTES = 32 * 1024 * 1024
_FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_MEDIA_EXT = {
    "image/png": {"png"},
    "image/jpeg": {"jpg", "jpeg"},
    "image/gif": {"gif"},
    "image/webp": {"webp"},
}


@dataclass(frozen=True)
class ValidatedPackage:
    """通过完整校验的学习包内容。"""

    content: StudySiteContent
    assets: dict[str, bytes]
    manifest: dict[str, Any]


def supported_pipeline_versions() -> set[str]:
    """当前与本期基线支持的流水线版本。"""
    return {settings.STUDY_SITE_PIPELINE_VERSION, "study-site-v1"}


def _json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def referenced_asset_paths(content: StudySiteContent) -> list[str]:
    """页面引用的全部图片资源路径（已按 schema 保证不重复）。"""
    paths = [
        image.asset_path
        for section in content.sections
        for block in section.blocks
        for image in block.images
    ]
    return sorted(set(paths))


def _manifest_files(files: dict[str, bytes]) -> list[dict[str, Any]]:
    return [
        {
            "path": name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }
        for name, data in files.items()
    ]


def render_and_manifest(
    content: StudySiteContent, assets: dict[str, bytes]
) -> tuple[bytes, dict[str, Any]]:
    """渲染 HTML 并构建 manifest + 文件内容（供导出与测试使用）。"""
    referenced = referenced_asset_paths(content)
    missing = [path for path in referenced if path not in assets]
    if missing:
        raise StudySiteGenerationError("学习网页引用的图片资源缺失，无法导出学习包")
    selected_assets = {path: assets[path] for path in referenced}
    html_bytes = render_site_html(content, selected_assets).encode("utf-8")
    site_bytes = _json_bytes(content.model_dump(mode="json"))
    files: dict[str, bytes] = {
        "site.json": site_bytes,
        "index.html": html_bytes,
        **selected_assets,
    }
    manifest: dict[str, Any] = {
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "package_type": PACKAGE_TYPE,
        "pipeline_version": content.meta.pipeline_version,
        "source_sha256": content.meta.source_sha256,
        "source_type": content.meta.source_type,
        "generated_at": content.meta.generated_at,
        "title": content.title,
        "files": _manifest_files(files),
    }
    return html_bytes, manifest


def build_package_zip(content: StudySiteContent, assets: dict[str, bytes]) -> bytes:
    """构建可复现的学习包 ZIP（固定条目顺序与时间戳，校验值来自 manifest）。"""
    html_bytes, manifest = render_and_manifest(content, assets)
    referenced = referenced_asset_paths(content)
    site_bytes = _json_bytes(content.model_dump(mode="json"))
    manifest_bytes = _json_bytes(manifest)
    entries: list[tuple[str, bytes]] = [
        ("manifest.json", manifest_bytes),
        ("site.json", site_bytes),
        ("index.html", html_bytes),
        *((path, assets[path]) for path in referenced),
    ]
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=_FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o600 & 0xFFFF) << 16
            info.create_system = 3
            zf.writestr(info, data)
    return buffer.getvalue()


def safe_export_filename(title: str) -> str:
    """生成安全的下载文件名（保留中文，去除路径分隔符/控制字符/引号并限长）。"""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', " ", title or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "学习网页"
    if len(cleaned) > 80:
        cleaned = cleaned[:80].rstrip(" .")
    return f"{cleaned}-学习包.zip"


def _safe_member_name(name: str) -> bool:
    if not name or "\x00" in name or "\\" in name:
        return False
    if name.startswith("/") or name.startswith("./") or "//" in name:
        return False
    if re.match(r"^[A-Za-z]:", name):
        return False
    parts = PurePosixPath(name).parts
    return not any(part in {"..", "."} for part in parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def validate_package_zip(raw: bytes) -> ValidatedPackage:
    """完整校验学习包 ZIP；失败时抛带中文提示的业务异常（不写库、不调用模型）。"""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) == 0:
        raise StudyPackageError("学习包是空文件，请重新导出后再导入")
    raw = bytes(raw)
    max_zip_bytes = int(settings.STUDY_SITE_MAX_ZIP_MB) * 1024 * 1024
    if len(raw) > max_zip_bytes:
        raise StudyPackageTooLargeError(
            f"学习包大小为 {len(raw) / 1024 / 1024:.1f} MB，超过上限 "
            f"{settings.STUDY_SITE_MAX_ZIP_MB} MB，已拒绝导入"
        )
    if not (raw.startswith(_MAGIC_ZIP) or raw.startswith(_EMPTY_ZIP)):
        raise StudyPackageError(
            "不是有效的 ZIP 学习包（文件扩展名应为 .zip，且由“导出学习包 ZIP”生成）"
        )
    if raw.startswith(_EMPTY_ZIP):
        raise StudyPackageError("学习包为空 ZIP，缺少 manifest.json、site.json 与 index.html")

    try:
        with zipfile.ZipFile(BytesIO(raw)) as zf:
            infos = zf.infolist()
            if not infos:
                raise StudyPackageError(
                    "学习包为空 ZIP，缺少 manifest.json、site.json 与 index.html"
                )
            if len(infos) > _MAX_MEMBERS:
                raise StudyPackageUnsafeError(
                    f"学习包条目数（{len(infos)}）超过上限 {_MAX_MEMBERS}，已拒绝导入"
                )
            file_infos: list[zipfile.ZipInfo] = []
            seen: set[str] = set()
            total_declared = 0
            for info in infos:
                name = info.filename
                if not _safe_member_name(name):
                    raise StudyPackageUnsafeError(
                        f"学习包包含不安全的文件路径（{name[:80]}），可能是路径穿越，已拒绝导入"
                    )
                if info.flag_bits & 0x1:
                    raise StudyPackageUnsafeError(f"学习包包含加密条目（{name}），已拒绝导入")
                if _is_symlink(info):
                    raise StudyPackageUnsafeError(f"学习包包含符号链接（{name}），已拒绝导入")
                if info.is_dir():
                    if name != "assets/":
                        raise StudyPackageUnsafeError(
                            f"学习包包含不支持的目录条目（{name}），已拒绝导入"
                        )
                    continue
                if name in seen:
                    raise StudyPackageUnsafeError(f"学习包包含重复条目（{name}），已拒绝导入")
                seen.add(name)
                if name not in _ALLOWED_FIXED and not _ASSET_RE.fullmatch(name):
                    raise StudyPackageUnsafeError(
                        f"学习包包含不允许的文件（{name[:80]}）；只接受 manifest.json、"
                        "site.json、index.html 与 assets/ 下的图片"
                    )
                if info.compress_type not in _ALLOWED_METHODS:
                    raise StudyPackageUnsafeError(f"学习包条目使用了不支持的压缩方式（{name}）")
                limit = _limit_for(name)
                if info.file_size > limit:
                    raise StudyPackageTooLargeError(
                        f"学习包条目 {name} 大小为 {info.file_size} 字节，超过上限 {limit} 字节"
                    )
                total_declared += max(0, info.file_size)
                max_total = (
                    int(settings.STUDY_SITE_MAX_TOTAL_ASSET_BYTES)
                    + _MAX_MANIFEST_BYTES
                    + _MAX_SITE_JSON_BYTES
                    + _MAX_HTML_BYTES
                )
                if total_declared > max_total:
                    raise StudyPackageTooLargeError("学习包解压后的总大小超过上限，已拒绝导入")
                file_infos.append(info)
            if "manifest.json" not in seen:
                raise StudyPackageError("学习包缺少 manifest.json，无法确认格式版本与文件完整性")
            if "site.json" not in seen or "index.html" not in seen:
                raise StudyPackageError("学习包缺少 site.json 或 index.html，不是完整的学习包")

            files: dict[str, bytes] = {}
            for info in file_infos:
                try:
                    data = zf.read(info)
                except (zipfile.BadZipFile, RuntimeError, OSError, ValueError, zlib.error) as exc:
                    raise StudyPackageError(
                        f"学习包已损坏（解压 {info.filename} 失败），请重新导出后再导入"
                    ) from exc
                if len(data) != info.file_size:
                    raise StudyPackageError(f"学习包条目 {info.filename} 的大小与目录记录不一致")
                files[info.filename] = data
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError) as exc:
        raise StudyPackageError("学习包已损坏或不是有效 ZIP，请重新导出后再导入") from exc

    manifest = _parse_manifest(files["manifest.json"])
    _verify_manifest_files(manifest, files)
    content = _parse_site_content(files["site.json"])
    _verify_consistency(content, manifest)
    assets = _verify_assets(content, manifest, files)
    # 校验通过后由固定模板尝试渲染；导入包的 index.html 仅核对校验值，不作为可信页面使用。
    try:
        render_site_html(content, assets)
    except StudySiteGenerationError as exc:
        raise StudyPackageError(f"学习包页面无法用固定模板渲染：{exc.message}") from exc
    return ValidatedPackage(content=content, assets=assets, manifest=manifest)


def _limit_for(name: str) -> int:
    if name == "manifest.json":
        return _MAX_MANIFEST_BYTES
    if name == "site.json":
        return _MAX_SITE_JSON_BYTES
    if name == "index.html":
        return _MAX_HTML_BYTES
    return int(settings.STUDY_SITE_MAX_ASSET_BYTES)


def _parse_manifest(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise StudyPackageError("manifest.json 不是合法的 UTF-8 JSON，学习包无效") from exc
    if not isinstance(data, dict):
        raise StudyPackageError("manifest.json 必须是 JSON 对象，学习包无效")
    if data.get("package_type") != PACKAGE_TYPE:
        raise StudyPackageError("manifest.json 的 package_type 不是学脉通学习包，已拒绝导入")
    schema_version = data.get("schema_version")
    if schema_version is None:
        raise StudyPackageError("manifest.json 缺少 schema_version，学习包无效")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool):
        raise StudyPackageError("manifest.json 的 schema_version 不是整数，学习包无效")
    if schema_version != PACKAGE_SCHEMA_VERSION:
        raise StudyPackageUnsupportedError(
            f"学习包格式版本 {schema_version} 不受支持（当前支持 {PACKAGE_SCHEMA_VERSION}）"
        )
    pipeline_version = data.get("pipeline_version")
    if not isinstance(pipeline_version, str) or not pipeline_version.strip():
        raise StudyPackageError("manifest.json 缺少 pipeline_version，学习包无效")
    if pipeline_version not in supported_pipeline_versions():
        raise StudyPackageUnsupportedError(
            f"学习包流水线版本“{pipeline_version[:50]}”不受支持，请升级学脉通或重新导出"
        )
    source_type = data.get("source_type")
    if source_type == "video":
        raise StudyPackageUnsupportedError("本期只支持文档学习包，视频学习包暂不支持")
    if source_type != "document":
        raise StudyPackageUnsupportedError("学习包的 source_type 不受支持，已拒绝导入")
    try:
        validated = StudyPackageManifest.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", [])) or "顶层结构"
        raise StudyPackageError(f"manifest.json 结构不合法（{loc}），学习包无效") from exc
    _verify_manifest_paths(validated)
    return validated.model_dump(mode="json")


def _verify_manifest_paths(manifest: StudyPackageManifest) -> None:
    paths: set[str] = set()
    for entry in manifest.files:
        path = entry.path
        if not _safe_member_name(path) or (
            path not in _ALLOWED_FIXED and not _ASSET_RE.fullmatch(path)
        ):
            raise StudyPackageUnsafeError(
                f"manifest.json 包含不安全的文件路径或被禁止的文件（{path[:80]}），已拒绝导入"
            )
        if path in {"manifest.json"}:
            raise StudyPackageError("manifest.json 不应把自身列入 files 清单")
        if path in paths:
            raise StudyPackageError(f"manifest.json 文件清单中存在重复路径（{path}）")
        paths.add(path)
    if "site.json" not in paths or "index.html" not in paths:
        raise StudyPackageError("manifest.json 的文件清单必须同时包含 site.json 与 index.html")


def _verify_manifest_files(manifest: dict[str, Any], files: dict[str, bytes]) -> None:
    listed = {entry["path"]: entry for entry in manifest["files"]}
    actual_names = set(files) - {"manifest.json"}
    if set(listed) != actual_names:
        missing = sorted(set(listed) - actual_names)
        extra = sorted(actual_names - set(listed))
        detail = []
        if missing:
            detail.append("缺少 " + "、".join(missing[:3]))
        if extra:
            detail.append("多出 " + "、".join(extra[:3]))
        raise StudyPackageError("manifest 文件清单与实际内容不一致（" + "；".join(detail) + "）")
    for path, entry in listed.items():
        data = files[path]
        if len(data) != entry["bytes"]:
            raise StudyPackageError(f"学习包校验失败：{path} 的大小与 manifest 不一致")
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry["sha256"]:
            raise StudyPackageError(f"学习包校验失败：{path} 的 SHA-256 与 manifest 不一致")


def _parse_site_content(raw: bytes) -> StudySiteContent:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise StudyPackageError("site.json 不是合法的 UTF-8 JSON，学习包无效") from exc
    if not isinstance(data, dict):
        raise StudyPackageError("site.json 必须是 JSON 对象，学习包无效")
    if "format_version" not in data:
        raise StudyPackageError("site.json 缺少 format_version，学习包无效")
    if data.get("format_version") != 1:
        raise StudyPackageUnsupportedError("site.json 的 format_version 不受支持")
    try:
        return StudySiteContent.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", [])) or "顶层结构"
        raise StudyPackageError(f"site.json 结构不合法（{loc}），学习包已拒绝") from exc


def _verify_consistency(content: StudySiteContent, manifest: dict[str, Any]) -> None:
    if content.meta.source_sha256 != manifest["source_sha256"]:
        raise StudyPackageError("site.json 与 manifest.json 的 source_sha256 不一致")
    if content.meta.pipeline_version != manifest["pipeline_version"]:
        raise StudyPackageError("site.json 与 manifest.json 的 pipeline_version 不一致")
    if content.meta.source_type != manifest["source_type"]:
        raise StudyPackageError("site.json 与 manifest.json 的 source_type 不一致")
    if content.meta.generated_at != manifest["generated_at"]:
        raise StudyPackageError("site.json 与 manifest.json 的生成时间不一致")
    if content.title != manifest["title"]:
        raise StudyPackageError("site.json 与 manifest.json 的标题不一致")
    if content.meta.source_type != "document":
        raise StudyPackageUnsupportedError("本期只支持文档学习包，视频学习包暂不支持")


def _verify_assets(
    content: StudySiteContent, manifest: dict[str, Any], files: dict[str, bytes]
) -> dict[str, bytes]:
    asset_names = set(files) - _ALLOWED_FIXED
    referenced = set(referenced_asset_paths(content))
    if asset_names != referenced:
        raise StudyPackageError("学习包的 assets/ 与 site.json 引用的图片不一致，已拒绝导入")
    max_total = int(settings.STUDY_SITE_MAX_TOTAL_ASSET_BYTES)
    total = 0
    assets: dict[str, bytes] = {}
    for path in sorted(referenced):
        data = files[path]
        media_type = sniff_image(data)
        if media_type is None:
            raise StudyPackageError(f"图片 {path} 不是受支持的位图（仅 PNG/JPEG/GIF/WebP）")
        suffix = PurePosixPath(path).suffix.lower().lstrip(".")
        if suffix not in _MEDIA_EXT.get(media_type, set()):
            raise StudyPackageError(f"图片 {path} 的扩展名与实际内容类型不一致")
        if len(data) > int(settings.STUDY_SITE_MAX_ASSET_BYTES):
            raise StudyPackageTooLargeError(f"图片 {path} 超过单张大小上限")
        total += len(data)
        if total > max_total:
            raise StudyPackageTooLargeError("学习包图片资源总大小超过上限，已拒绝导入")
        assets[path] = data
    return assets


__all__ = [
    "PACKAGE_SCHEMA_VERSION",
    "PACKAGE_TYPE",
    "ValidatedPackage",
    "build_package_zip",
    "referenced_asset_paths",
    "render_and_manifest",
    "safe_export_filename",
    "supported_pipeline_versions",
    "validate_package_zip",
]
