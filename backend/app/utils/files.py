"""安全文件存储工具。

设计依据 `docs/architecture/03-database-design.md` §7（原始文件存储路径规则）
与 `docs/architecture/04-rag-design.md` §2.1（文件校验）。

★ 安全红线（任何一条都不能省）：
   1. **绝不**用用户提供的原始文件名拼接存储路径。
      存储名一律为 `{sha256}.{ext}`（内容寻址）。
   2. 扩展名白名单：`pdf` / `docx` / `md` / `txt`（`.markdown` 归一为 `md`）。
   3. **魔数校验**：PDF 必须 `%PDF`，DOCX 必须 `PK\\x03\\x04`（ZIP）。
      仅看扩展名会被 `evil.exe` 改名成 `evil.pdf` 绕过。
   4. **路径穿越防护**：解析后的绝对路径必须仍在存储根目录之内
      （`Path.is_relative_to` 校验），拒绝 `../`、绝对路径、Windows 盘符。
   5. **流式写入**：分块读写，不把整文件读进内存（50 MB 上限下仍要流式）。
   6. **失败清理**：任何一步失败都删除已写入的临时文件。

★ 路径布局（03 §7.1）：
   `storage/documents/{sha256[:2]}/{sha256}.{ext}`
   DB 存**相对路径** `documents/{sha256[:2]}/{sha256}.{ext}`
   （相对 `DOCUMENT_STORAGE_DIR` 的父目录，便于整体迁移）。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core import constants as C
from app.core.exceptions import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFormatError,
    ValidationFailedError,
)
from app.core.logging import get_logger

logger = get_logger(__name__)

#: 流式读写的块大小（8 KB，与 04 §2.2 一致）
CHUNK_SIZE_BYTES = 8192
#: 文件名长度上限（避免超长文件名导致存储/展示问题）
MAX_FILENAME_LENGTH = 255


@dataclass(frozen=True)
class StoredFile:
    """一次安全落盘的结果。

    Attributes:
        relative_path: 相对存储根目录父级的路径（写入数据库的值）。
        absolute_path: 绝对路径（运行时由根目录拼接）。
        sha256: 文件内容 SHA-256（十六进制小写）。
        size: 字节数。
        ext: 规范扩展名（pdf/docx/md/txt）。
        original_name: 原始文件名（仅用于展示，**不参与路径拼接**）。
    """

    relative_path: str
    absolute_path: Path
    sha256: str
    size: int
    ext: str
    original_name: str


def normalize_extension(filename: str | None) -> str:
    """从文件名提取并规范化扩展名。

    Args:
        filename: 用户提供的原始文件名（可能含路径分隔符）。

    Returns:
        规范扩展名（pdf/docx/md/txt）。

    Raises:
        UnsupportedFormatError: 扩展名缺失或不在白名单。
    """
    if not filename:
        raise UnsupportedFormatError("缺少文件名，无法判断文件格式", details={"received_ext": None})
    # ★ 只取最后一段，防止 "a/b.pdf" 或 "..\\x.pdf" 干扰扩展名判断
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not basename:
        raise UnsupportedFormatError(
            "文件名不合法，无法判断文件格式", details={"received_ext": None}
        )
    _, dot, raw_ext = basename.rpartition(".")
    if not dot or not raw_ext:
        raise UnsupportedFormatError(
            "文件缺少扩展名，仅支持 pdf、docx、md、txt 格式",
            details={"received_ext": None},
        )
    ext = raw_ext.lower().strip()
    ext = C.EXTENSION_ALIASES.get(ext, ext)
    if ext not in C.SUPPORTED_EXTENSIONS:
        raise UnsupportedFormatError(
            "仅支持 pdf、docx、md、txt 格式", details={"received_ext": ext}
        )
    return ext


def sanitize_filename(filename: str | None) -> str:
    """清洗原始文件名（仅用于展示与下载响应头）。

    ★ 该函数**不用于**拼接存储路径。存储路径一律用内容哈希。

    Args:
        filename: 用户提供的原始文件名。

    Returns:
        安全的展示用文件名（去掉目录部分、控制字符、超长截断）。
    """
    if not filename:
        return "未命名文件"
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    # 去掉控制字符与路径相关危险字符
    cleaned = "".join(
        ch for ch in basename if ch.isprintable() and ch not in {"\x00", "/", "\\", ":"}
    ).strip()
    # Windows 保留名（CON/PRN/AUX/NUL/COM1...）加前缀避免创建异常
    stem = cleaned.split(".", 1)[0].upper()
    reserved = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)}
    reserved |= {f"LPT{i}" for i in range(1, 10)}
    if stem in reserved:
        cleaned = f"_{cleaned}"
    # ★ Windows 不允许文件名以点或空格结尾（会被静默截断，
    #   导致下载时的文件名与实际保存名不一致）。去掉尾部点与空格，
    #   但保留扩展名本身（`a.pdf` 不受影响）。
    cleaned = cleaned.rstrip(". ")
    if not cleaned:
        cleaned = "未命名文件"
    if len(cleaned) > MAX_FILENAME_LENGTH:
        suffix = ""
        if "." in cleaned:
            suffix = "." + cleaned.rsplit(".", 1)[-1]
        cleaned = cleaned[: MAX_FILENAME_LENGTH - len(suffix)] + suffix
    return cleaned


def validate_magic(ext: str, head: bytes) -> None:
    """校验文件头魔数与扩展名一致。

    Args:
        ext: 规范扩展名。
        head: 文件前若干字节（建议 ≥ 8 字节）。

    Raises:
        UnsupportedFormatError: 魔数与扩展名不符。
    """
    if ext == "pdf":
        if not head.startswith(C.MAGIC_PDF):
            raise UnsupportedFormatError(
                "文件内容不是有效的 PDF（缺少 %PDF 标识）",
                details={"received_ext": ext, "reason": "magic_mismatch"},
            )
    elif ext == "docx" and not head.startswith(C.MAGIC_ZIP):
        # DOCX 本质是 ZIP 容器（OOXML）
        raise UnsupportedFormatError(
            "文件内容不是有效的 DOCX（缺少 ZIP 容器标识）",
            details={"received_ext": ext, "reason": "magic_mismatch"},
        )
    # md / txt 为纯文本，无稳定魔数，不做魔数校验（编码在解析阶段校验）


def storage_relative_path(sha256: str, ext: str) -> str:
    """生成数据库存储的相对路径。

    Args:
        sha256: 文件内容哈希（64 位十六进制）。
        ext: 规范扩展名。

    Returns:
        `documents/{sha256[:2]}/{sha256}.{ext}`。
    """
    if len(sha256) != 64:
        msg = f"sha256 长度必须为 64，收到 {len(sha256)}"
        raise ValueError(msg)
    return f"documents/{sha256[:2]}/{sha256}.{ext}"


def resolve_storage_path(storage_root: Path, relative_path: str) -> Path:
    """把数据库中的相对路径解析为绝对路径，并做路径穿越校验。

    ★ 必须校验：数据库内容也可能被污染（如人工改库、迁移脚本错误）。
      只要最终路径逃出 `storage_root`，一律拒绝。

    Args:
        storage_root: 存储根目录（如 `backend/storage`）。
        relative_path: 数据库中的相对路径。

    Returns:
        绝对路径。

    Raises:
        ValidationFailedError: 路径非法或逃出根目录。
    """
    root = Path(storage_root).resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValidationFailedError("文件路径非法", details={"reason": "path_traversal"}) from exc
    return candidate


def sha256_of_stream(stream: BinaryIO, *, chunk_size: int = CHUNK_SIZE_BYTES) -> tuple[str, int]:
    """流式计算 SHA-256 与字节数（不把整文件读进内存）。

    Args:
        stream: 可读二进制流（调用方负责 seek(0)）。
        chunk_size: 每次读取字节数。

    Returns:
        (sha256 十六进制, 字节数)。
    """
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        digest.update(chunk)
    return digest.hexdigest(), total


def save_upload(
    *,
    stream: BinaryIO,
    filename: str | None,
    storage_root: Path,
    max_bytes: int,
    declared_size: int | None = None,
) -> StoredFile:
    """安全落盘一个上传文件。

    流程（任一步失败都清理临时文件）：
    1. 校验扩展名 → 2. 预检声明大小 → 3. 流式写入临时文件（同时算哈希并限流）
    → 4. 校验非空与魔数 → 5. 原子移动到内容寻址路径。

    Args:
        stream: 上传文件的可读二进制流。
        filename: 用户提供的原始文件名（仅用于展示与扩展名判断）。
        storage_root: 存储根目录（如 `backend/storage`）。
        max_bytes: 单文件大小上限（字节）。
        declared_size: 客户端声明的大小（可选，用于提前拒绝超大文件）。

    Returns:
        StoredFile。

    Raises:
        UnsupportedFormatError: 扩展名非法或魔数不符。
        FileTooLargeError: 超过大小上限。
        EmptyFileError: 空文件。
    """
    ext = normalize_extension(filename)

    if declared_size is not None and declared_size > max_bytes:
        raise FileTooLargeError(
            f"文件大小超过限制（最大 {max_bytes // (1024 * 1024)} MB）",
            details={
                "max_mb": max_bytes // (1024 * 1024),
                "received_mb": round(declared_size / (1024 * 1024), 2),
            },
        )

    root = Path(storage_root).resolve()
    temp_dir = root / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    temp_path = temp_dir / f"upload-{uuid.uuid4().hex}.part"
    digest = hashlib.sha256()
    total = 0
    head = b""

    try:
        with temp_path.open("wb") as handle:
            while True:
                chunk = stream.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise FileTooLargeError(
                        f"文件大小超过限制（最大 {max_bytes // (1024 * 1024)} MB）",
                        details={
                            "max_mb": max_bytes // (1024 * 1024),
                            "received_mb": round(total / (1024 * 1024), 2),
                        },
                    )
                if len(head) < 8:
                    head += chunk[: 8 - len(head)]
                digest.update(chunk)
                handle.write(chunk)

        if total == 0:
            raise EmptyFileError("文件内容为空")

        validate_magic(ext, head)

        sha256 = digest.hexdigest()
        relative_path = storage_relative_path(sha256, ext)
        final_path = root / relative_path
        final_path.parent.mkdir(parents=True, exist_ok=True)

        if final_path.exists():
            # 内容寻址：同哈希文件已存在，无需重复写入（天然去重）
            temp_path.unlink(missing_ok=True)
            logger.debug("内容寻址命中已有文件，跳过写入: %s", relative_path)
        else:
            # ★ 同目录内的 replace 是原子操作，避免出现半写文件
            temp_path.replace(final_path)

        return StoredFile(
            relative_path=relative_path,
            absolute_path=final_path,
            sha256=sha256,
            size=total,
            ext=ext,
            original_name=sanitize_filename(filename),
        )
    except BaseException:
        # ★ 失败清理：无论何种异常都删除临时文件
        temp_path.unlink(missing_ok=True)
        raise


def delete_stored_file(storage_root: Path, relative_path: str) -> bool:
    """删除一个已存储文件（幂等）。

    Args:
        storage_root: 存储根目录。
        relative_path: 数据库中的相对路径。

    Returns:
        是否实际删除了文件（文件本就不存在时为 False）。

    Raises:
        ValidationFailedError: 路径逃出根目录。
    """
    path = resolve_storage_path(storage_root, relative_path)
    if not path.exists():
        return False
    path.unlink()
    # 清理空的散列子目录（失败无害）
    try:
        parent = path.parent
        if parent != Path(storage_root).resolve() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass
    return True


def cleanup_temp_dir(storage_root: Path) -> int:
    """清理 `storage/temp/` 下的残留上传临时文件。

    Args:
        storage_root: 存储根目录。

    Returns:
        清理的文件数量。
    """
    temp_dir = Path(storage_root).resolve() / "temp"
    if not temp_dir.exists():
        return 0
    removed = 0
    for entry in temp_dir.glob("*.part"):
        try:
            entry.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """原子写入字节（先写临时文件再 `os.replace`）。

    Args:
        path: 目标路径。
        data: 内容。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as file_handle:
            file_handle.write(data)
        temp_path.replace(path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def free_space_bytes(path: Path) -> int:
    """查询路径所在卷的可用空间（字节）。"""
    target = Path(path)
    while not target.exists() and target != target.parent:
        target = target.parent
    return shutil.disk_usage(target).free


__all__ = [
    "CHUNK_SIZE_BYTES",
    "MAX_FILENAME_LENGTH",
    "StoredFile",
    "atomic_write_bytes",
    "cleanup_temp_dir",
    "delete_stored_file",
    "free_space_bytes",
    "normalize_extension",
    "resolve_storage_path",
    "sanitize_filename",
    "save_upload",
    "sha256_of_stream",
    "storage_relative_path",
    "validate_magic",
]
