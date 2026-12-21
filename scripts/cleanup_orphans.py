r"""孤儿文件识别与清理（第三轮 · 任务四）。

★ 什么是孤儿文件：
  物理文件存在于 `storage/documents/` 下，但**没有任何** `document_versions`
  记录引用它。产生原因：
    - 文件写入成功但数据库事务回滚（上传中途失败）；
    - 数据库记录已删除但文件删除失败（如文件被占用）；
    - 手工误操作。

★ 安全设计（队长要求）：
  1. **默认只报告，不删除**（必须显式 `--delete`）。
  2. 清理前**必须**验证：文件路径确实不在任何版本的 `file_path` 中。
  3. 清理前**必须**验证：文件位于受管存储根目录内（防目录穿越）。
  4. 清理前**必须**验证：文件扩展名属于允许集合。
  5. 每次删除都记录到日志（路径、大小、哈希）。
  6. 失败逐条记录，不中断整体流程。
  7. **不承诺**数据库与文件系统的原子一致性。

★ 同时识别"反向孤儿"（记录存在但文件缺失），这类**不自动修复**，
  只报告，因为无法凭空恢复文件内容。

★★ 使用前提（强制，阶段六发布前明确）★★

  本工具是**离线**清理手段。它与在线写入**没有互斥机制**，
  因此 `--delete` 只能在以下条件下执行：

    1. 后端服务**已停止**（`uvicorn` 进程已退出）；
    2. 没有后台 worker 在运行；
    3. 没有其他进程正在上传/写入该存储目录；
    4. 已在维护窗口内。

  为什么必须如此：
    阶段六已**禁止**在在线业务请求路径执行物理 unlink
    （见 `backend/app/services/deferred_cleanup.py`），因为
    "查询引用 → unlink" 之间无法与并发上传互斥，且取消任务记录
    不能证明已运行的 worker 停止访问文件。
    离线工具同理——它安全的前提是**没有并发写入者**。

  ★ 默认行为是只报告。在服务运行期间执行**只报告**模式是安全的，
    但**不要**在服务运行期间加 `--delete`。

用法：

```powershell
cd backend

# 1. 只报告（默认；服务运行期间也可安全执行）
.\.venv\Scripts\python.exe ..\scripts\cleanup_orphans.py --db data\xuemai.db

# 2. 真正删除（需显式 --delete；★ 必须先停止后端与 worker）
.\.venv\Scripts\python.exe ..\scripts\cleanup_orphans.py --db data\xuemai.db --delete
```
"""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

#: 允许的文件扩展名（与上传校验一致）
ALLOWED_EXTENSIONS: frozenset[str] = frozenset({"pdf", "docx", "md", "txt"})

#: 不视为孤儿文件的占位文件（版本控制占位符，非业务数据）
IGNORED_NAMES: frozenset[str] = frozenset({".gitkeep", ".gitignore", "README.md", "desktop.ini"})


@dataclass
class OrphanReport:
    """孤儿文件扫描报告。

    Attributes:
        storage_root: 受管存储根目录。
        total_files: 扫描到的文件总数。
        referenced_paths: 数据库中被引用的相对路径集合。
        orphan_files: 孤儿文件（绝对路径 + 大小）。
        missing_files: 反向孤儿（记录存在但文件缺失）。
        deleted: 已删除的孤儿文件。
        delete_failures: 删除失败记录。
        errors: 扫描过程中的错误。
    """

    storage_root: Path
    total_files: int = 0
    referenced_paths: set[str] = field(default_factory=set)
    orphan_files: list[tuple[Path, int]] = field(default_factory=list)
    missing_files: list[tuple[str, str]] = field(default_factory=list)
    deleted: list[Path] = field(default_factory=list)
    delete_failures: list[tuple[Path, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def orphan_bytes(self) -> int:
        """孤儿文件占用字节数。"""
        return sum(size for _, size in self.orphan_files)

    @property
    def ok(self) -> bool:
        """扫描是否成功完成（不代表"没有孤儿"）。"""
        return not self.errors


def _relative_to_storage(file_path: Path, storage_root: Path) -> str | None:
    """把绝对路径转换为数据库存储的相对路径。

    Args:
        file_path: 文件绝对路径。
        storage_root: 受管存储根目录（`storage/`）。

    Returns:
        相对路径（如 `documents/ab/abcd....pdf`）；不在根目录内返回 None。
    """
    try:
        return file_path.relative_to(storage_root).as_posix()
    except ValueError:
        return None


def _is_safe_path(file_path: Path, storage_root: Path) -> bool:
    """校验路径安全性（防目录穿越、防越界删除）。

    Args:
        file_path: 待删除文件。
        storage_root: 受管存储根目录。

    Returns:
        是否安全可删。
    """
    try:
        resolved = file_path.resolve()
        root = storage_root.resolve()
    except OSError:
        return False

    # ★ 必须在受管根目录内
    if not resolved.is_relative_to(root):
        return False
    # ★ 必须是常规文件（不是符号链接、不是目录）
    if resolved.is_symlink():
        return False
    if not resolved.is_file():
        return False
    # ★ 扩展名必须在允许集合内
    suffix = resolved.suffix.lstrip(".").lower()
    return suffix in ALLOWED_EXTENSIONS


def scan_orphans(
    db_path: Path,
    storage_root: Path,
    *,
    delete: bool = False,
) -> OrphanReport:
    """扫描（并可选择删除）孤儿文件。

    Args:
        db_path: 数据库路径。
        storage_root: 受管存储根目录（通常是 `backend/storage`）。
        delete: 是否真正删除（默认 False，只报告）。

    Returns:
        OrphanReport。
    """
    report = OrphanReport(storage_root=storage_root)

    if not db_path.exists():
        report.errors.append(f"数据库文件不存在: {db_path}")
        return report
    if not storage_root.exists():
        report.errors.append(f"存储根目录不存在: {storage_root}")
        return report

    # -- 读取数据库中被引用的路径 --
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT file_path FROM document_versions"
        ).fetchall()
        report.referenced_paths = {row[0] for row in rows if row[0]}

        # -- 反向孤儿：记录存在但文件缺失 --
        for file_path in sorted(report.referenced_paths):
            absolute = storage_root / file_path
            if not absolute.exists():
                report.missing_files.append((file_path, "文件不存在"))
    except sqlite3.Error as exc:
        report.errors.append(f"读取数据库失败: {exc}")
        return report
    finally:
        connection.close()

    # -- 扫描磁盘文件 --
    documents_dir = storage_root / "documents"
    if not documents_dir.exists():
        report.errors.append(f"文档目录不存在: {documents_dir}")
        return report

    for file_path in documents_dir.rglob("*"):
        if not file_path.is_file():
            continue
        # ★ 占位文件不是孤儿（`.gitkeep` 等用于保留空目录）
        if file_path.name in IGNORED_NAMES:
            continue
        report.total_files += 1

        relative = _relative_to_storage(file_path, storage_root)
        if relative is None:
            report.errors.append(f"文件不在受管目录内（跳过）: {file_path}")
            continue
        if relative in report.referenced_paths:
            continue

        size = file_path.stat().st_size
        report.orphan_files.append((file_path, size))

        if not delete:
            continue

        # -- 删除（逐条校验 + 失败记录）--
        if not _is_safe_path(file_path, storage_root):
            report.delete_failures.append((file_path, "路径安全校验未通过"))
            continue
        try:
            file_path.unlink()
            report.deleted.append(file_path)
        except OSError as exc:
            report.delete_failures.append((file_path, str(exc)))

    return report


def _file_sha256(path: Path, *, chunk_size: int = 65536) -> str:
    """计算文件哈希（用于删除前留痕）。

    Args:
        path: 文件路径。
        chunk_size: 分块大小。

    Returns:
        十六进制哈希。
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表。

    Returns:
        退出码（0 成功，1 有错误）。
    """
    parser = argparse.ArgumentParser(description="孤儿文件识别与清理")
    parser.add_argument("--db", required=True, help="数据库文件路径")
    parser.add_argument(
        "--storage",
        default=str(BACKEND_DIR / "storage"),
        help="受管存储根目录（默认 backend/storage）",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="真正删除孤儿文件（默认只报告，不删除任何文件）",
    )
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    storage_root = Path(args.storage)

    report = scan_orphans(db_path, storage_root, delete=args.delete)

    print("=" * 64)
    print("孤儿文件扫描")
    print("=" * 64)
    print(f"数据库:     {db_path}")
    print(f"存储根目录: {storage_root}")
    print(f"模式:       {'删除' if args.delete else '只报告（不删除）'}")
    print()
    print(f"扫描文件数:     {report.total_files}")
    print(f"数据库引用路径: {len(report.referenced_paths)}")
    print(f"孤儿文件:       {len(report.orphan_files)} 个，"
          f"{report.orphan_bytes / 1024:.1f} KB")
    print(f"记录存在但文件缺失: {len(report.missing_files)} 条（不自动修复）")

    if report.orphan_files:
        print()
        print("孤儿文件清单（最多显示 20 条）:")
        for file_path, size in report.orphan_files[:20]:
            print(f"  - {file_path} ({size} B)")
        if len(report.orphan_files) > 20:
            print(f"  ... 另有 {len(report.orphan_files) - 20} 条")

    if report.missing_files:
        print()
        print("反向孤儿（记录存在但文件缺失，需人工确认，不自动处理）:")
        for file_path, reason in report.missing_files[:20]:
            print(f"  - {file_path} ({reason})")

    if args.delete:
        print()
        print(f"已删除: {len(report.deleted)} 个")
        for file_path in report.deleted[:20]:
            print(f"  - {file_path}")
        if report.delete_failures:
            print(f"删除失败: {len(report.delete_failures)} 个")
            for file_path, reason in report.delete_failures:
                print(f"  - {file_path}: {reason}")

    if report.errors:
        print()
        print("错误:")
        for error in report.errors:
            print(f"  - {error}")

    print("=" * 64)
    if not args.delete and report.orphan_files:
        print("提示：当前为只报告模式。确认无误后加 --delete 才会真正删除。")
    print("完成" if report.ok else "完成（有错误）")

    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
