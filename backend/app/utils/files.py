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
from pathlib import Path, PurePosixPath, PureWindowsPath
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
#: NUL 字节（非法路径字符）
_NUL = "\x00"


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


def _reject_path(reason: str) -> ValidationFailedError:
    """构造统一的路径拒绝异常（错误码稳定，便于测试与前端处理）。"""
    return ValidationFailedError("文件路径非法", details={"reason": reason})


def validate_storage_relative_path(relative_path: str) -> None:
    r"""校验一个"存储相对路径"是否安全（**平台无关**）。

    ★ 为什么需要这个函数（阶段六跨平台修复的核心）：
      原实现直接用 `Path(root) / relative_path` 再 `resolve()`，
      依赖**当前操作系统**的路径语义：

        - Windows：`C:\evil.pdf` 被判为绝对路径 → `root / ...` 直接丢弃 `root`
          → 逃出根目录 → 拒绝 ✅
        - Linux：`C:\evil.pdf` 只是一个**普通文件名**（含冒号和反斜杠）
          → 规范化后仍在根内 → **不拒绝** ❌

      结果是同一个输入在不同平台得到不同的安全判定，CI（Linux）与
      本地（Windows）行为不一致。本函数改用 `PureWindowsPath` 与
      `PurePosixPath` **同时**校验，让规则与宿主操作系统无关。

    ★ 校验顺序（先拒危险特征，再做规范化）：
      1. 类型与空值
      2. NUL 字符（截断攻击）
      3. Windows 盘符（含 `C:` 绝对与 `Z:` 相对两种）
      4. Windows 根相对 / UNC / 设备路径（`root` 非空，或扩展长度/设备命名空间前缀）
      5. POSIX 绝对路径
      6. 规范化后是否逃出根（`..` 穿越）

    ★ 为什么不能只靠 `PureWindowsPath.is_absolute()`：
      `PureWindowsPath("Z:relative.pdf").is_absolute()` 是 **False**
      （有 drive 无 root，属"盘符相对路径"，可逃到当前盘任意位置）；
      `PureWindowsPath(r"\\?\C:\x").is_absolute()` 也可能是 False。
      因此必须显式检查 `drive` / `root` 与设备前缀。

    Args:
        relative_path: 数据库中的存储相对路径（如 `documents/ab/xxx.pdf`）。

    Raises:
        ValidationFailedError: 路径非法。
    """
    if not isinstance(relative_path, str) or not relative_path:
        raise _reject_path("empty_path")

    # ---- 1. NUL 字符：底层 C API 会在此截断，可能绕过后续所有检查 ----
    if _NUL in relative_path:
        raise _reject_path("nul_byte")

    # ---- 2. Windows 设备路径前缀（`\\?\` 扩展长度、`\\.\` 设备命名空间）----
    #   ★ 必须先于其它判断：`\\?\C:\x` 的 drive 解析结果不可靠。
    if relative_path.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
        raise _reject_path("windows_device_path")

    win = PureWindowsPath(relative_path)

    # ---- 3. 任何盘符都拒绝 ----
    #   覆盖 `C:\x`（绝对）、`C:/x`（正斜杠绝对）、`Z:relative.pdf`（盘符相对）。
    #   盘符相对路径虽 is_absolute()==False，但会解析到"当前盘"的任意位置。
    if win.drive:
        raise _reject_path("windows_drive")

    # ---- 4. Windows 根相对路径（`\evil.pdf`、`/evil.pdf`）与 UNC ----
    #   UNC（`\\server\share\x`）的 drive 是 `\\server\share`，已被第 3 步拒绝；
    #   此处兜住"只有 root 没有 drive"的根相对路径。
    if win.root:
        raise _reject_path("windows_root_relative")

    # ---- 5. POSIX 绝对路径（`/etc/passwd`）----
    #   ★ 与第 4 步重叠但语义不同：第 4 步用 Windows 语义，这里用 POSIX 语义。
    #     两者都判，确保在任一平台上都拒绝。
    if PurePosixPath(relative_path).is_absolute():
        raise _reject_path("posix_absolute")

    # ---- 6. 规范化后不得逃出根（`..` 穿越）----
    #   ★ 用 POSIX 语义规范化：存储相对路径的**规范分隔符是 `/`**
    #     （见 `storage_relative_path`），不受宿主平台影响。
    #   ★ 反斜杠构造的穿越（`a\..\..\x`）已由第 3/4 步拦截（win.root 非空时拒绝），
    #     但纯反斜杠相对形式（如 `a\..\b`）在 Windows 上等价于 `a/../b`，
    #     因此这里把反斜杠统一视为分隔符后再规范化。
    normalized_input = relative_path.replace("\\", "/")
    parts: list[str] = []
    for segment in PurePosixPath(normalized_input).parts:
        if segment in ("", "."):
            continue
        if segment == "..":
            if not parts:
                # 试图上溯到根之上
                raise _reject_path("path_traversal")
            parts.pop()
            continue
        parts.append(segment)
    if not parts:
        raise _reject_path("empty_path")


def resolve_storage_path(storage_root: Path, relative_path: str) -> Path:
    """把数据库中的相对路径解析为绝对路径，并做路径穿越校验。

    ★ 必须校验：数据库内容也可能被污染（如人工改库、迁移脚本错误）。
      只要最终路径逃出 `storage_root`，一律拒绝。

    ★ 跨平台一致性（阶段六修复）：
      先调用 `validate_storage_relative_path` 做**平台无关**的字符级校验，
      再用宿主平台的 `Path` 做物理解析与根目录包含性复核（含符号链接）。
      两层缺一不可：
        - 字符级校验保证"同一输入在任何平台都得到同一判定"
        - 物理校验保证"即使字符级校验漏判，也不会真的读写根外文件"

    Args:
        storage_root: 存储根目录（如 `backend/storage`）。
        relative_path: 数据库中的相对路径。

    Returns:
        绝对路径（已 `resolve()`，符号链接已展开）。

    Raises:
        ValidationFailedError: 路径非法或逃出根目录。
    """
    validate_storage_relative_path(relative_path)

    root = Path(storage_root).resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise _reject_path("path_traversal") from exc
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
    "validate_storage_relative_path",
]
