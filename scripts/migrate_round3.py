r"""第三轮数据库迁移命令行入口。

用法：

```powershell
cd backend

# 1. 演练（只检测，不写入任何数据）
.\.venv\Scripts\python.exe ..\scripts\migrate_round3.py --db data\xuemai.db --dry-run

# 2. 正式迁移（强制备份）
.\.venv\Scripts\python.exe ..\scripts\migrate_round3.py `
    --db data\xuemai.db --backup-dir data\backups
```

★ 安全设计：
  - 不传 `--execute` 时默认**演练**（只读检测）。
  - 正式执行必须显式 `--execute` **且**提供 `--backup-dir`。
  - 归属无法确定时停止，不猜测、不丢弃记录。
  - 单事务执行，失败自动回滚。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.migrations import round3  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """执行迁移并打印报告。

    Args:
        argv: 命令行参数（None 时取 sys.argv）。

    Returns:
        退出码（0 成功，1 失败，2 参数错误）。
    """
    parser = argparse.ArgumentParser(
        description="第三轮数据库迁移（document_versions 用户范围去重 + citations 快照保留）"
    )
    parser.add_argument("--db", required=True, help="数据库文件路径")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="真正执行迁移（不传则只演练检测，不写任何数据）",
    )
    parser.add_argument(
        "--backup-dir",
        default=None,
        help="备份目录（--execute 时必填，迁移前强制备份）",
    )
    args = parser.parse_args(argv)

    if args.execute and not args.backup_dir:
        print("错误：--execute 必须同时提供 --backup-dir（迁移前强制备份）")
        return 2

    db_path = Path(args.db)
    backup_dir = Path(args.backup_dir) if args.backup_dir else None

    report = round3.migrate(db_path, dry_run=not args.execute, backup_dir=backup_dir)

    print("=" * 64)
    print(f"迁移版本: {round3.MIGRATION_VERSION}")
    print(f"说明:     {round3.MIGRATION_DESCRIPTION}")
    print(f"数据库:   {db_path}")
    print(f"模式:     {'正式执行' if args.execute else '演练（只检测）'}")
    print("=" * 64)
    print(f"需要迁移: {report.needed}")
    print(f"已迁移过: {report.already_migrated}")
    if report.backup_path:
        print(f"备份文件: {report.backup_path}")
    if report.restored_from_backup:
        print("★ 迁移未成功，已从备份恢复数据库（数据库回到迁移前状态）")
    print()
    for step in report.steps:
        mark = "PASS" if step.ok else "FAIL"
        print(f"[{mark}] {step.name}: {step.detail}")
    print()
    print(f"迁移前行数: {report.rows_before}")
    print(f"迁移后行数: {report.rows_after}")
    print(f"行数保持:   {report.rows_preserved}")
    print(f"完整性检查: {report.integrity_ok}")
    print(f"外键违规:   {len(report.foreign_key_violations)}")
    if report.errors:
        print()
        print("错误:")
        for error in report.errors:
            print(f"  - {error}")
    print("=" * 64)
    print("结果: 迁移成功" if report.ok else "结果: 迁移未成功")

    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
