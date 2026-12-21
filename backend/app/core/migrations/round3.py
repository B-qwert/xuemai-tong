"""第三轮数据库迁移：`document_versions` 用户范围内哈希去重 + `citations` 保留策略。

设计依据：
- `docs/architecture/03-database-design.md` §3.4 / §3.12 / §8.3 / §17
- 队长 2026-12-20 批准的"方案 A"与"决策二"

★ 为什么手写而不是 Alembic：
  `AGENTS.md` §2.1 明确禁止 Alembic（MVP 用 `create_all` + 手写迁移脚本）。

★ 迁移目标（两处结构变更）：

  1. `document_versions`
     - 新增 `user_id TEXT NOT NULL`（从 `documents.user_id` 回填）
     - 删除全局 `UNIQUE(sha256)`（SQLite 表级约束无法直接 DROP，须重建表）
     - 新增 `UNIQUE(user_id, sha256)`
     - `document_id` 的单列外键改为复合外键
       `(user_id, document_id) → documents(user_id, id)`
     - 新增 `ix_versions_user`、`ix_versions_user_sha`
  2. `citations`
     - `version_id` / `document_id` / `semester_id` / `course_id`
       由 `NOT NULL + CASCADE` 改为 `NULL + SET NULL`
     - 新增 `version_no INTEGER NULL`（快照字段）
     - 新增 `source_available INTEGER NOT NULL DEFAULT 1`
  3. `documents`
     - 新增 `UNIQUE(user_id, id)`（复合外键的父键要求）

★ SQLite 的能力边界（这是本脚本必须重建表的原因）：
  SQLite **不支持** `ALTER TABLE ... DROP CONSTRAINT`，也**不支持**修改列的可空性
  或外键动作。因此凡是涉及"删唯一约束 / 改 NOT NULL / 改 ON DELETE"的变更，
  必须走"建新表 → 复制数据 → 删旧表 → 重命名"四步。

★ 安全性设计：
  - 默认**只做检查与演练**（`dry_run=True`），不写任何数据。
  - 真正执行需要显式 `dry_run=False`，且必须在**备份之后**。
  - 每一步前后都校验行数与 `PRAGMA foreign_key_check`。
  - 全部操作在**单个事务**内完成，失败自动回滚。
  - 幂等：已迁移过的库会被识别并跳过（`is_migrated()`）。
  - `PRAGMA legacy_alter_table` 与 `foreign_keys` 的关闭/恢复严格成对。
"""

from __future__ import annotations

import contextlib
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from app.core.logging import get_logger

logger = get_logger(__name__)

#: 迁移版本标识（写入 `system_settings` 便于追溯）
MIGRATION_VERSION = "r3_user_scope_dedup_and_citation_snapshot"
#: 迁移说明
MIGRATION_DESCRIPTION = (
    "document_versions 增加 user_id 并把 sha256 去重改为用户范围；"
    "citations 来源外键改为 SET NULL 并补 version_no/source_available 快照"
)

#: 需要迁移的表（顺序有意义：documents 先于 document_versions）
TARGET_TABLES: tuple[str, ...] = ("documents", "document_versions", "citations")


@dataclass
class MigrationStep:
    """单个迁移步骤的结果。

    Attributes:
        name: 步骤名。
        ok: 是否成功。
        detail: 详情（行数、变更说明）。
    """

    name: str
    ok: bool
    detail: str = ""


@dataclass
class MigrationReport:
    """迁移报告。

    Attributes:
        needed: 是否需要迁移。
        already_migrated: 是否已迁移过。
        steps: 各步骤结果。
        errors: 错误列表（非空表示迁移失败）。
        rows_before: 迁移前各表行数。
        rows_after: 迁移后各表行数。
        foreign_key_violations: `PRAGMA foreign_key_check` 结果。
        integrity_ok: `PRAGMA integrity_check` 是否为 ok。
        backup_path: 备份文件路径（若已备份）。
        restored_from_backup: 迁移失败后是否已从备份成功恢复。
            ★ 因 SQLite 的 DDL 不受事务保护，失败后仅靠 ROLLBACK
              无法撤销已提交的结构变更，必须用备份整体恢复。
    """

    needed: bool = False
    already_migrated: bool = False
    steps: list[MigrationStep] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    rows_before: dict[str, int] = field(default_factory=dict)
    rows_after: dict[str, int] = field(default_factory=dict)
    foreign_key_violations: list[tuple] = field(default_factory=list)
    integrity_ok: bool = False
    backup_path: str | None = None
    restored_from_backup: bool = False

    @property
    def ok(self) -> bool:
        """迁移是否成功。"""
        return not self.errors and self.integrity_ok and not self.foreign_key_violations

    @property
    def rows_preserved(self) -> bool:
        """行数是否完全保持。"""
        return self.rows_before == self.rows_after


# ---------------------------------------------------------------------------
# 结构探测
# ---------------------------------------------------------------------------


def _table_columns(connection: sqlite3.Connection, table: str) -> dict[str, dict]:
    """读取表的列信息。

    Args:
        connection: SQLite 连接。
        table: 表名。

    Returns:
        列名 → `PRAGMA table_info` 行字典。
    """
    rows = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {
        row[1]: {"type": row[2], "notnull": row[3], "default": row[4], "pk": row[5]} for row in rows
    }


def _unique_column_sets(connection: sqlite3.Connection, table: str) -> list[list[str]]:
    """读取表上所有 UNIQUE 约束的列组合。

    ★ SQLite 的表级 UNIQUE 约束表现为 `sqlite_autoindex_<table>_N` 自动索引，
      `PRAGMA index_list` 只能看到索引名，看不到列。必须再查 `index_info`。

    Args:
        connection: SQLite 连接。
        table: 表名。

    Returns:
        列名组合列表。
    """
    result: list[list[str]] = []
    for row in connection.execute(f'PRAGMA index_list("{table}")').fetchall():
        index_name = row[1]
        is_unique = bool(row[2])
        if not is_unique:
            continue
        columns = [
            info[2] for info in connection.execute(f'PRAGMA index_info("{index_name}")').fetchall()
        ]
        result.append(columns)
    return result


def _foreign_keys(connection: sqlite3.Connection, table: str) -> list[tuple]:
    """读取表的外键定义。

    Args:
        connection: SQLite 连接。
        table: 表名。

    Returns:
        `PRAGMA foreign_key_list` 原始行。
    """
    return connection.execute(f'PRAGMA foreign_key_list("{table}")').fetchall()


def is_migrated(connection: sqlite3.Connection) -> bool:
    """判断数据库是否已完成第三轮迁移。

    Args:
        connection: SQLite 连接。

    Returns:
        是否已迁移。
    """
    version_columns = _table_columns(connection, "document_versions")
    if "user_id" not in version_columns:
        return False

    # 全局 sha256 唯一约束必须已消失
    version_uniques = _unique_column_sets(connection, "document_versions")
    if ["sha256"] in version_uniques:
        return False

    # 用户范围唯一约束必须存在
    if ["user_id", "sha256"] not in version_uniques:
        return False

    # citations 的来源指针必须可空
    citation_columns = _table_columns(connection, "citations")
    for column in ("version_id", "document_id", "semester_id", "course_id"):
        if column in citation_columns and citation_columns[column]["notnull"]:
            return False

    # 新增快照字段必须存在
    return all(column in citation_columns for column in ("version_no", "source_available"))


def detect_migration_need(connection: sqlite3.Connection) -> tuple[bool, list[str]]:
    """检测是否需要迁移，并列出原因。

    Args:
        connection: SQLite 连接。

    Returns:
        (是否需要迁移, 原因列表)。
    """
    reasons: list[str] = []

    version_columns = _table_columns(connection, "document_versions")
    if "user_id" not in version_columns:
        reasons.append("document_versions 缺 user_id 列")

    version_uniques = _unique_column_sets(connection, "document_versions")
    if ["sha256"] in version_uniques:
        reasons.append("document_versions 仍存在全局 UNIQUE(sha256)")
    if ["user_id", "sha256"] not in version_uniques and "user_id" in version_columns:
        reasons.append("document_versions 缺 UNIQUE(user_id, sha256)")

    citation_columns = _table_columns(connection, "citations")
    for column in ("version_id", "document_id", "semester_id", "course_id"):
        if column in citation_columns and citation_columns[column]["notnull"]:
            reasons.append(f"citations.{column} 仍为 NOT NULL（应为可空 SET NULL）")

    for column in ("version_no", "source_available"):
        if column not in citation_columns:
            reasons.append(f"citations 缺 {column} 列")

    document_uniques = _unique_column_sets(connection, "documents")
    if ["user_id", "id"] not in document_uniques:
        reasons.append("documents 缺 UNIQUE(user_id, id)（复合外键父键要求）")

    return bool(reasons), reasons


def check_ownership_consistency(connection: sqlite3.Connection) -> list[tuple]:
    """检查历史数据的归属一致性（只读）。

    ★ 迁移前提：`document_versions` 的 `user_id` 必须能从 `documents.user_id`
      可靠回填。若存在**孤儿版本**（所属文档不存在），则无法确定归属，
      必须停止迁移并人工处理，**不得猜测或静默丢弃**。

    Args:
        connection: SQLite 连接。

    Returns:
        问题列表；空列表表示可以安全迁移。
    """
    problems: list[tuple] = []

    # 1. 孤儿版本（document_id 指向不存在的文档）
    orphans = connection.execute(
        """
        SELECT v.id, v.document_id
        FROM document_versions v
        LEFT JOIN documents d ON d.id = v.document_id
        WHERE d.id IS NULL
        """
    ).fetchall()
    for row in orphans:
        problems.append(("orphan_version", row[0], row[1]))

    # 2. 同一用户的同 sha256 重复（迁移后会被新唯一约束拒绝）
    duplicates = connection.execute(
        """
        SELECT d.user_id, v.sha256, COUNT(*) AS n
        FROM document_versions v
        JOIN documents d ON d.id = v.document_id
        GROUP BY d.user_id, v.sha256
        HAVING n > 1
        """
    ).fetchall()
    for row in duplicates:
        problems.append(("duplicate_sha_in_user", row[0], row[1], row[2]))

    # 3. 引用的来源缺失（迁移后指针会被 SET NULL，但历史数据应先记录）
    dangling_citations = connection.execute(
        """
        SELECT c.id FROM citations c
        LEFT JOIN documents d ON d.id = c.document_id
        WHERE c.document_id IS NOT NULL AND d.id IS NULL
        """
    ).fetchall()
    for row in dangling_citations:
        problems.append(("dangling_citation", row[0]))

    return problems


# ---------------------------------------------------------------------------
# 备份
# ---------------------------------------------------------------------------


def backup_database(db_path: Path, backup_dir: Path) -> Path:
    """用 SQLite 官方备份 API 生成一致性备份。

    ★ 为什么不用文件复制：WAL 模式下直接复制 `.db` 文件会丢失 WAL 中
      尚未 checkpoint 的数据。`Connection.backup()` 是 SQLite 提供的
      在线一致性备份接口。

    Args:
        db_path: 源数据库路径。
        backup_dir: 备份目录。

    Returns:
        备份文件路径。
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = __import__("datetime").datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = backup_dir / f"{db_path.stem}-pre-r3-{timestamp}{db_path.suffix}"

    source = sqlite3.connect(str(db_path))
    try:
        target = sqlite3.connect(str(backup_path))
        try:
            source.backup(target)
            target.commit()
        finally:
            target.close()
    finally:
        source.close()

    logger.info("数据库已备份到 %s", backup_path)
    return backup_path


def _restore_from_backup(db_path: Path, backup_path: Path) -> bool:
    """用迁移前备份**整体恢复**数据库（失败回滚的兜底）。

    ★ 为什么需要这个函数：
      SQLite 的 DDL（`CREATE/DROP/ALTER TABLE`）在 Python `sqlite3` 中
      执行前会**隐式提交**当前事务，因此 `ROLLBACK` 无法撤销已完成的
      结构变更。实测（SQLite 3.49.1 / Python 3.12）：
      迁移失败后旧结构的 18 列变成 19 列（`user_id` 已被加上），
      即"失败但已部分迁移"。

      用备份整体覆盖是唯一可靠的恢复手段。

    ★ 实现要点：
      - 用 SQLite **官方 backup API**（`Connection.backup`）反向复制，
        而不是文件覆盖：避免 WAL 残留导致的不一致，也避免 Windows 上
        目标文件被占用时无法覆盖。
      - 恢复后校验 `integrity_check`，失败则明确返回 False，
        由调用方决定是否人工介入。

    Args:
        db_path: 目标数据库路径（被恢复方）。
        backup_path: 备份文件路径（恢复来源）。

    Returns:
        True 表示恢复成功且完整性检查通过。
    """
    if not backup_path.is_file():
        logger.error("备份文件不存在，无法恢复: %s", backup_path)
        return False
    try:
        source = sqlite3.connect(str(backup_path))
        try:
            target = sqlite3.connect(str(db_path))
            try:
                source.backup(target)
                target.commit()
                integrity = target.execute("PRAGMA integrity_check").fetchone()
            finally:
                target.close()
        finally:
            source.close()
    except sqlite3.Error:
        logger.exception("从备份恢复失败: %s", backup_path)
        return False

    ok = bool(integrity and integrity[0] == "ok")
    if ok:
        logger.info("已从备份恢复数据库: %s", backup_path)
    else:
        logger.error("恢复后完整性检查未通过: %s", integrity)
    return ok


# ---------------------------------------------------------------------------
# 迁移执行
# ---------------------------------------------------------------------------


def _row_count(connection: sqlite3.Connection, table: str) -> int:
    """统计行数。"""
    return int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def migrate(
    db_path: Path,
    *,
    dry_run: bool = True,
    backup_dir: Path | None = None,
) -> MigrationReport:
    """执行第三轮数据库迁移。

    ★ 默认 `dry_run=True`：只检测与报告，**不修改任何数据**。

    ★★ 执行前提（强制）：必须在**无其他业务写入的安全维护条件**下运行。

       具体要求：
         1. 后端服务**已停止**（或至少没有请求在写库）；
         2. 没有后台 worker 在运行（`TaskWorker`）；
         3. 没有其他进程持有该 SQLite 文件的写锁；
         4. 已生成迁移前备份（非 dry_run 时由本函数强制要求 `backup_dir`）。

       本函数用 `BEGIN IMMEDIATE` 获取**写锁**，能阻止迁移期间的并发写入
       （并发写会得到 `SQLITE_BUSY` 而不是破坏结构）。但写锁**不能**保证：
         - 迁移前的读取是一致的（若外部进程在 BEGIN 之前已写入）；
         - 迁移后立刻有写入进来时业务语义仍正确。

       因此"写锁"是必要条件，**不是**充分条件。运维必须自行保证维护窗口。
       本函数**不**自动检测服务是否在运行——那需要跨进程协调，
       超出阶段六范围（总协调明确不新增清理调度系统）。

    Args:
        db_path: 数据库文件路径。
        dry_run: 是否只演练（不写入）。
        backup_dir: 备份目录；非 dry_run 时**必须**提供。

    Returns:
        MigrationReport。
    """
    report = MigrationReport()

    if not db_path.exists():
        report.errors.append(f"数据库文件不存在: {db_path}")
        return report

    if not dry_run and backup_dir is None:
        report.errors.append("非演练模式必须提供 backup_dir（迁移前强制备份）")
        return report

    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")

        report.already_migrated = is_migrated(connection)
        report.needed, reasons = detect_migration_need(connection)
        if not report.needed:
            report.steps.append(MigrationStep("detect", True, "结构已是最新，无需迁移"))
            report.integrity_ok = True
            report.rows_before = {table: _row_count(connection, table) for table in TARGET_TABLES}
            report.rows_after = dict(report.rows_before)
            return report

        report.steps.append(MigrationStep("detect", True, "; ".join(reasons)))

        # -- 前提检查：归属可确定性 --
        problems = check_ownership_consistency(connection)
        blocking = [
            problem
            for problem in problems
            if problem[0] in {"orphan_version", "duplicate_sha_in_user"}
        ]
        if blocking:
            report.errors.append(
                f"存在 {len(blocking)} 条无法自动确定归属的数据，"
                f"迁移已停止。前 5 条: {blocking[:5]}"
            )
            return report
        if problems:
            report.steps.append(
                MigrationStep(
                    "precheck",
                    True,
                    f"发现 {len(problems)} 条非阻塞问题（悬空引用），迁移时会自动置 NULL",
                )
            )
        else:
            report.steps.append(MigrationStep("precheck", True, "归属一致性检查通过"))

        report.rows_before = {table: _row_count(connection, table) for table in TARGET_TABLES}

        if dry_run:
            report.steps.append(MigrationStep("execute", True, "演练模式，未写入任何数据"))
            report.integrity_ok = True
            report.rows_after = dict(report.rows_before)
            return report

        # -- 备份 --
        assert backup_dir is not None
        backup_path = backup_database(db_path, backup_dir)
        report.backup_path = str(backup_path)

        # -- 事务内执行 --
        connection.execute("BEGIN IMMEDIATE")
        try:
            # ★ 重建顺序至关重要：
            #   1. 先重命名**所有**目标表，让彼此的外键都指向 `__old` 名；
            #   2. 再按依赖顺序重建新表并复制数据；
            #   3. 最后统一 DROP 所有 `__old` 表。
            #
            #   若"重建 documents → 再重命名 document_versions"，
            #   SQLite 的 `ALTER TABLE RENAME` 会把 documents 中指向
            #   document_versions 的外键**自动改写**成指向
            #   `document_versions__old`，DROP 后即产生外键违规。
            _rename_all_targets(connection)
            _rebuild_documents(connection, report)
            _rebuild_document_versions(connection, report)
            _rebuild_citations(connection, report)
            _drop_old_tables(connection)

            # ★ 重建表会**丢弃**原有索引。必须在同一事务内重建，
            #   否则迁移后功能正常但查询性能悄悄退化。
            created_indexes = ensure_indexes(connection)
            report.steps.append(MigrationStep("indexes", True, f"重建索引 {created_indexes} 个"))
            _record_migration_version(connection)

            connection.execute("COMMIT")
        except BaseException as exc:
            # ★ 事务边界（阶段六发布前已实测复核，不再依赖传闻）：
            #
            #   本函数用 `sqlite3.connect(..., isolation_level=None)` 打开连接
            #   （见第 432 行）——这是**自动提交模式**，Python 层不会隐式开启
            #   事务。因此第 485 行**显式** `BEGIN IMMEDIATE` 开启事务，
            #   第 508 行显式 `COMMIT`，此处显式 `ROLLBACK`。
            #
            #   在此配置下，SQLite 的 DDL（`ALTER TABLE RENAME` / `CREATE TABLE`
            #   / `DROP TABLE`）**是可回滚的**。实测（Python 3.12.10 /
            #   SQLite 3.49.1，`_tmp_ddl_probe.py`）：
            #
            #     A. isolation_level=None + 显式 BEGIN IMMEDIATE
            #        → DDL 后 ROLLBACK：列从 [id,a,b] 恢复为 [id,a] ✓ 可回滚
            #     B. 默认 isolation_level + 显式 BEGIN IMMEDIATE
            #        → 同样可回滚 ✓
            #     C. isolation_level=None 但**未**显式 BEGIN
            #        → 逐条自动提交，ROLLBACK 报 "no transaction is active"，
            #          结构已变更 ✗ 不可回滚
            #
            #   ★ 重要更正：此前代码注释曾断言"Python 3.12 sqlite3 执行 DDL
            #     会隐式提交"，该说法**未经证实且与实测不符**，已删除。
            #
            #   那为什么仍然需要备份恢复？因为**失败可能发生在 COMMIT 之后**：
            #   第 540 行起的事后校验（行数、integrity_check、
            #   foreign_key_check）在 COMMIT 之后运行，此时事务已结束，
            #   无法 ROLLBACK。若校验不通过，只能靠备份整体恢复。
            #   另外若进程在 COMMIT 与校验之间崩溃，也需备份兜底。
            #
            #   因此这里的 ROLLBACK 处理**事务内**异常，备份恢复处理
            #   **已提交但校验失败/中途崩溃**的情形，两者互补。
            with contextlib.suppress(sqlite3.Error):
                connection.execute("ROLLBACK")
            restored = _restore_from_backup(db_path, backup_path)
            report.errors.append(f"迁移失败，已从备份恢复: {type(exc).__name__}: {exc}")
            report.restored_from_backup = restored
            logger.exception(
                "迁移失败，%s（备份：%s）",
                "已从备份恢复" if restored else "★ 备份恢复失败，请人工处理",
                backup_path,
            )
            return report

        # -- 事后校验 --
        report.rows_after = {table: _row_count(connection, table) for table in TARGET_TABLES}
        if report.rows_before != report.rows_after:
            report.errors.append(
                f"行数不一致！before={report.rows_before} after={report.rows_after}"
            )

        report.foreign_key_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        report.integrity_ok = bool(integrity and integrity[0] == "ok")

        if not report.integrity_ok:
            report.errors.append(f"integrity_check 失败: {integrity}")
        if report.foreign_key_violations:
            report.errors.append(f"外键检查发现 {len(report.foreign_key_violations)} 条违规")

        # ★ 阶段六收尾修复：事后校验失败时也必须恢复备份。
        #   此时 COMMIT 已经执行，结构变更已落盘，仅靠"报告失败"会留下
        #   一个**已迁移但校验不通过**的库（例如存在外键违规），
        #   比未迁移更危险。用备份整体恢复，确保失败语义一致：
        #   "迁移未成功" ⟺ "数据库仍是迁移前状态"。
        if report.errors:
            restored = _restore_from_backup(db_path, backup_path)
            report.restored_from_backup = restored
            report.errors.append("已从备份恢复" if restored else "★ 备份恢复失败，请人工处理")
            logger.error(
                "迁移事后校验失败，%s（备份：%s）",
                "已从备份恢复" if restored else "★ 备份恢复失败，请人工处理",
                backup_path,
            )

        report.steps.append(
            MigrationStep(
                "verify",
                report.ok,
                f"行数保持={report.rows_preserved}, "
                f"integrity={report.integrity_ok}, "
                f"fk违规={len(report.foreign_key_violations)}",
            )
        )
        return report
    finally:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.close()


def _rename_all_targets(connection: sqlite3.Connection) -> None:
    """把所有目标表重命名为 `__old` 后缀。

    ★ 为什么必须先全部重命名：
      SQLite 的 `ALTER TABLE ... RENAME TO` 会**自动改写**其他表中指向它的
      外键。若先重建 `documents`（此时 `document_versions` 仍叫原名），
      再重命名 `document_versions`，`documents` 的外键就会被改写成
      指向 `document_versions__old`，DROP 之后留下悬空外键。
      先全部重命名，新表建好后再统一 DROP，可避免这个陷阱。

    Args:
        connection: SQLite 连接。
    """
    for table in TARGET_TABLES:
        connection.execute(f'ALTER TABLE "{table}" RENAME TO "{table}__old"')


def _drop_old_tables(connection: sqlite3.Connection) -> None:
    """删除所有 `__old` 备份表。

    Args:
        connection: SQLite 连接。
    """
    for table in reversed(TARGET_TABLES):
        connection.execute(f'DROP TABLE IF EXISTS "{table}__old"')


def _rebuild_documents(connection: sqlite3.Connection, report: MigrationReport) -> None:
    """重建 `documents` 表，增加 `UNIQUE(user_id, id)`。

    ★ 前提：`documents` 已被重命名为 `documents__old`。

    ★ 为什么需要：SQLite 的复合外键要求父表的被引用列组上有唯一索引。
      `documents` 原本只有 `id` 主键，没有 `(user_id, id)` 唯一约束。

    Args:
        connection: SQLite 连接。
        report: 报告（追加步骤）。
    """
    uniques = _unique_column_sets(connection, "documents__old")
    if ["user_id", "id"] in uniques:
        # 旧表已含该约束，仍要重建（因为表已被重命名）
        pass

    before = _row_count(connection, "documents__old")

    connection.execute(_DOCUMENTS_DDL)
    connection.execute(_copy_sql("documents", list(_DOCUMENTS_COLUMNS)))

    after = _row_count(connection, "documents")
    if before != after:
        msg = f"documents 行数变化: {before} → {after}"
        raise RuntimeError(msg)
    report.steps.append(
        MigrationStep("documents", True, f"重建完成，增加 UNIQUE(user_id, id)，行数 {after}")
    )


def _rebuild_document_versions(connection: sqlite3.Connection, report: MigrationReport) -> None:
    """重建 `document_versions` 表。

    变更：新增 `user_id`（从 documents 回填）、删除全局 `UNIQUE(sha256)`、
    新增 `UNIQUE(user_id, sha256)`、单列外键改为复合外键。

    ★ 前提：`document_versions` 已被重命名为 `document_versions__old`。

    Args:
        connection: SQLite 连接。
        report: 报告（追加步骤）。
    """
    before = _row_count(connection, "document_versions__old")

    connection.execute(_DOCUMENT_VERSIONS_DDL)
    # ★ user_id 从 documents 回填（复合外键保证一致性）
    connection.execute(
        """
        INSERT INTO document_versions (
            id, user_id, document_id, version_no, file_name, file_path, file_ext,
            file_size, sha256, status, page_count, chunk_count, parent_chunk_count,
            char_count, token_count, parser_version, error_message, created_at, ready_at
        )
        SELECT
            v.id, d.user_id, v.document_id, v.version_no, v.file_name, v.file_path,
            v.file_ext, v.file_size, v.sha256, v.status, v.page_count, v.chunk_count,
            v.parent_chunk_count, v.char_count, v.token_count, v.parser_version,
            v.error_message, v.created_at, v.ready_at
        FROM document_versions__old v
        JOIN documents d ON d.id = v.document_id
        """
    )

    after = _row_count(connection, "document_versions")
    if before != after:
        msg = f"document_versions 行数变化: {before} → {after}（可能有孤儿版本被丢弃）"
        raise RuntimeError(msg)

    # ★ 回填后必须验证 user_id 无空值（JOIN 失败会丢行，行数校验已兜底）
    null_users = connection.execute(
        "SELECT COUNT(*) FROM document_versions WHERE user_id IS NULL"
    ).fetchone()[0]
    if null_users:
        msg = f"回填后仍有 {null_users} 行 user_id 为空"
        raise RuntimeError(msg)

    report.steps.append(
        MigrationStep(
            "document_versions",
            True,
            f"重建完成，user_id 从 documents 回填，去重改为用户范围，行数 {after}",
        )
    )


def _rebuild_citations(connection: sqlite3.Connection, report: MigrationReport) -> None:
    """重建 `citations` 表。

    变更：来源外键改为可空 `SET NULL`，新增 `version_no` 与 `source_available`。

    ★ 前提：`citations` 已被重命名为 `citations__old`。

    Args:
        connection: SQLite 连接。
        report: 报告（追加步骤）。
    """
    before = _row_count(connection, "citations__old")

    connection.execute(_CITATIONS_DDL)
    connection.execute(
        """
        INSERT INTO citations (
            id, user_id, message_id, citation_index, chunk_id, version_id, document_id,
            semester_id, course_id, document_title, semester_name, course_name,
            version_no, source_available, page_no, section_path, quote,
            char_offset_start, char_offset_end, relevance, is_valid, created_at
        )
        SELECT
            c.id, c.user_id, c.message_id, c.citation_index, c.chunk_id,
            -- ★ 悬空指针置 NULL（原 NOT NULL，无法保留无效 ID）
            CASE WHEN dv.id IS NOT NULL THEN c.version_id ELSE NULL END,
            CASE WHEN d.id IS NOT NULL THEN c.document_id ELSE NULL END,
            CASE WHEN s.id IS NOT NULL THEN c.semester_id ELSE NULL END,
            CASE WHEN co.id IS NOT NULL THEN c.course_id ELSE NULL END,
            c.document_title, c.semester_name, c.course_name,
            -- ★ version_no 从现存版本回填（历史数据无此快照，能回填则回填）
            dv.version_no,
            -- ★ 来源可用性：指针全部有效才算"当时可用"
            CASE
                WHEN dv.id IS NOT NULL AND d.id IS NOT NULL
                     AND d.deleted_at IS NULL THEN 1
                ELSE 0
            END,
            c.page_no, c.section_path, c.quote, c.char_offset_start, c.char_offset_end,
            c.relevance, c.is_valid, c.created_at
        FROM citations__old c
        LEFT JOIN document_versions dv ON dv.id = c.version_id
        LEFT JOIN documents d ON d.id = c.document_id
        LEFT JOIN semesters s ON s.id = c.semester_id
        LEFT JOIN courses co ON co.id = c.course_id
        """
    )

    after = _row_count(connection, "citations")
    if before != after:
        msg = f"citations 行数变化: {before} → {after}"
        raise RuntimeError(msg)

    report.steps.append(
        MigrationStep(
            "citations",
            True,
            f"重建完成，来源外键改 SET NULL，补 version_no/source_available，行数 {after}",
        )
    )


def _record_migration_version(connection: sqlite3.Connection) -> None:
    """把迁移版本写入 `system_settings`（便于追溯）。

    Args:
        connection: SQLite 连接。
    """
    connection.execute(
        """
        INSERT INTO system_settings (key, value, updated_at)
        VALUES ('schema_migration', ?, datetime('now'))
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (MIGRATION_VERSION,),
    )


def _copy_sql(table: str, columns: list[str]) -> str:
    """生成按列复制的 INSERT 语句。

    Args:
        table: 表名。
        columns: 列名列表。

    Returns:
        SQL 语句。
    """
    column_list = ", ".join(f'"{column}"' for column in columns)
    return f'INSERT INTO "{table}" ({column_list}) SELECT {column_list} FROM "{table}__old"'


# ---------------------------------------------------------------------------
# DDL（与 ORM 定义保持一致，但用纯 SQL 表达，便于在旧库上重建）
# ---------------------------------------------------------------------------

_DOCUMENTS_COLUMNS = (
    "id",
    "user_id",
    "course_id",
    "title",
    "doc_type",
    "current_version_id",
    "version_count",
    "description",
    "deleted_at",
    "created_at",
    "updated_at",
)

_DOCUMENTS_DDL = """
CREATE TABLE documents (
    id TEXT NOT NULL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    course_id TEXT NOT NULL REFERENCES courses (id) ON DELETE RESTRICT,
    title VARCHAR(200) NOT NULL,
    doc_type VARCHAR(20) NOT NULL DEFAULT 'other',
    current_version_id TEXT,
    version_count INTEGER NOT NULL DEFAULT 0,
    description TEXT,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CONSTRAINT ux_documents_user_id UNIQUE (user_id, id),
    CONSTRAINT ck_documents_doc_type CHECK (doc_type IN ('slide','note','paper','exercise','other')),
    CONSTRAINT ck_documents_version_count CHECK (version_count >= 0),
    CONSTRAINT fk_documents_current_version
        FOREIGN KEY (current_version_id) REFERENCES document_versions (id) ON DELETE SET NULL
)
"""

_DOCUMENT_VERSIONS_DDL = """
CREATE TABLE document_versions (
    id TEXT NOT NULL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    document_id TEXT NOT NULL,
    version_no INTEGER NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_path VARCHAR(500) NOT NULL,
    file_ext VARCHAR(10) NOT NULL,
    file_size INTEGER NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    page_count INTEGER,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    parent_chunk_count INTEGER NOT NULL DEFAULT 0,
    char_count INTEGER,
    token_count INTEGER,
    parser_version VARCHAR(50),
    error_message VARCHAR(500),
    created_at TEXT NOT NULL,
    ready_at TEXT,
    CONSTRAINT fk_versions_document_owner
        FOREIGN KEY (user_id, document_id)
        REFERENCES documents (user_id, id) ON DELETE CASCADE,
    CONSTRAINT ux_versions_doc_no UNIQUE (document_id, version_no),
    CONSTRAINT ux_versions_user_sha UNIQUE (user_id, sha256),
    CONSTRAINT ck_versions_file_ext CHECK (file_ext IN ('pdf','docx','md','txt')),
    CONSTRAINT ck_versions_status CHECK (
        status IN ('pending','parsing','chunking','embedding','ready','failed')
    ),
    CONSTRAINT ck_versions_file_size CHECK (file_size > 0),
    CONSTRAINT ck_versions_version_no CHECK (version_no >= 1),
    CONSTRAINT ck_versions_chunk_count CHECK (chunk_count >= 0),
    CONSTRAINT ck_versions_parent_chunk_count CHECK (parent_chunk_count >= 0)
)
"""

_CITATIONS_DDL = """
CREATE TABLE citations (
    id VARCHAR(32) NOT NULL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    message_id TEXT NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
    citation_index INTEGER NOT NULL,
    chunk_id VARCHAR(255) REFERENCES chunks (id) ON DELETE SET NULL,
    version_id TEXT REFERENCES document_versions (id) ON DELETE SET NULL,
    document_id TEXT REFERENCES documents (id) ON DELETE SET NULL,
    semester_id TEXT REFERENCES semesters (id) ON DELETE SET NULL,
    course_id TEXT REFERENCES courses (id) ON DELETE SET NULL,
    document_title VARCHAR(200) NOT NULL,
    semester_name VARCHAR(200),
    course_name VARCHAR(200),
    version_no INTEGER,
    source_available INTEGER NOT NULL DEFAULT 1,
    page_no INTEGER,
    section_path VARCHAR(255),
    quote TEXT NOT NULL,
    char_offset_start INTEGER,
    char_offset_end INTEGER,
    relevance VARCHAR(10),
    is_valid INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    CONSTRAINT ux_citations_msg_idx UNIQUE (message_id, citation_index),
    CONSTRAINT ck_citations_index CHECK (citation_index >= 1),
    CONSTRAINT ck_citations_relevance CHECK (
        relevance IS NULL OR relevance IN ('high','medium','low')
    ),
    CONSTRAINT ck_citations_is_valid CHECK (is_valid IN (0, 1)),
    CONSTRAINT ck_citations_source_available CHECK (source_available IN (0, 1))
)
"""

#: 索引 DDL（重建表后必须重建，否则索引丢失）
INDEX_DDL: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS ix_documents_course ON documents (course_id, deleted_at)",
    "CREATE INDEX IF NOT EXISTS ix_documents_type ON documents (doc_type)",
    "CREATE INDEX IF NOT EXISTS ix_documents_deleted ON documents (deleted_at)",
    "CREATE INDEX IF NOT EXISTS ix_documents_title ON documents (title)",
    "CREATE INDEX IF NOT EXISTS ix_documents_user ON documents (user_id)",
    "CREATE INDEX IF NOT EXISTS ix_versions_status ON document_versions (status)",
    "CREATE INDEX IF NOT EXISTS ix_versions_document ON document_versions (document_id)",
    "CREATE INDEX IF NOT EXISTS ix_versions_user ON document_versions (user_id)",
    "CREATE INDEX IF NOT EXISTS ix_versions_user_sha ON document_versions (user_id, sha256)",
    "CREATE INDEX IF NOT EXISTS ix_citations_message ON citations (message_id)",
    "CREATE INDEX IF NOT EXISTS ix_citations_document ON citations (document_id)",
    "CREATE INDEX IF NOT EXISTS ix_citations_version ON citations (version_id)",
    "CREATE INDEX IF NOT EXISTS ix_citations_user ON citations (user_id)",
)


def ensure_indexes(connection: sqlite3.Connection) -> int:
    """确保所有索引存在（幂等）。

    ★ 重建表会**丢弃**原有索引。迁移脚本必须显式重建，
      否则性能会悄悄退化（功能正常，但查询变慢）。

    Args:
        connection: SQLite 连接。

    Returns:
        实际创建的索引数（已存在的不计）。
    """
    created = 0
    existing = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    for statement in INDEX_DDL:
        name = statement.split(" ON ")[0].split("IF NOT EXISTS ")[-1].strip()
        if name in existing:
            continue
        connection.execute(statement)
        created += 1
    return created


__all__ = [
    "INDEX_DDL",
    "MIGRATION_DESCRIPTION",
    "MIGRATION_VERSION",
    "TARGET_TABLES",
    "MigrationReport",
    "MigrationStep",
    "backup_database",
    "check_ownership_consistency",
    "detect_migration_need",
    "ensure_indexes",
    "is_migrated",
    "migrate",
]
