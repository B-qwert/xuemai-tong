"""批次预算的 SQLite 原子持久化实现（★ 阶段五最终修复一）。

★ 背景
   阶段 5.5 的 `BatchBudget` 使用 JSON 文件落盘，存在三个真实缺陷：

   1. **跨进程不一致**：多个脚本同时运行时，各自读-改-写 JSON，
      后写者覆盖前者，计数丢失 → 可通过并行运行绕过额度。
   2. **失败静默放行**：`_persist()` 捕获 `OSError` 后 `pass`，
      写盘失败时计数只存在于内存，重启即重置。
   3. **状态损坏静默放行**：`_restore()` 遇到损坏 JSON 直接 `return`，
      计数归零，等同于重置批次。

★ 本模块的修复策略
   使用项目已有的 SQLite 技术（不引入 Redis 等额外服务）：

   - 单表 `budget_calls`，每次预留是一次 **INSERT**（追加审计记录）；
   - 通过 `BEGIN IMMEDIATE` 事务 + `COUNT(*)` 判定额度，
     保证**跨进程原子性**：并发进程不可能同时通过同一额度；
   - 状态读取失败、写入失败、schema 不符 → 抛 `BudgetStateError`，
     **拒绝继续付费调用**，而不是静默放行；
   - 计数持久化在文件中，进程重启不会重置。

★ 能力边界（如实说明）
   - SQLite 在**同一文件系统**上跨进程有效；网络文件系统（NFS/SMB）
     的锁语义不保证，本项目为单机场景，未针对网络盘验证。
   - 本模块只保证"计数不丢失、不超发"，**不**保证调用本身的幂等性。
   - 时间限制仍是协作式的，见 `budget.py` 说明。

★ 本模块不含任何密钥，不发起网络请求。
"""

from __future__ import annotations

import contextlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------


class BudgetStateError(RuntimeError):
    """预算状态不可用（损坏 / 读取失败 / 写入失败 / schema 不符）。

    ★ 语义：**必须拒绝继续付费调用**。
      这与 `BudgetExceededError`（额度正常耗尽）不同：
      前者是"状态不可信，不能冒险放行"，后者是"额度用完了"。
    """


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# ★ 状态库文件名（放在 backend/data/ 下，已被 .gitignore 排除）
DEFAULT_STATE_DB_NAME = ".api_budget.sqlite3"

SCHEMA_VERSION = 1

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS budget_calls (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id     TEXT    NOT NULL,
    seq          INTEGER NOT NULL,
    purpose      TEXT    NOT NULL DEFAULT '',
    reserved_at  TEXT    NOT NULL,
    success      INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    error        TEXT
)
"""

_CREATE_META = """
CREATE TABLE IF NOT EXISTS budget_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_budget_calls_batch
    ON budget_calls (batch_id, seq)
"""


# ---------------------------------------------------------------------------
# SQLite 原子预算
# ---------------------------------------------------------------------------


class SqliteBatchBudget:
    """基于 SQLite 的批次预算（跨进程原子计数）。

    ★ 与 `BatchBudget` 的区别：
       - 计数存储在同一 SQLite 文件中，**多进程共享**；
       - 预留操作在 `BEGIN IMMEDIATE` 事务内完成，**不可能超发**；
       - 任何状态异常都抛 `BudgetStateError`，**拒绝放行**。

    Attributes:
        batch_id: 批次标识。
        max_calls: 本批次允许的真实请求总数。
        state_file: SQLite 文件路径。
        require_persist: 为 True 时，任何持久化失败都抛异常（默认 True）。
    """

    def __init__(
        self,
        batch_id: str,
        max_calls: int,
        state_file: Path,
        *,
        require_persist: bool = True,
    ) -> None:
        """初始化并确保 schema 存在。

        Args:
            batch_id: 批次标识（非空）。
            max_calls: 允许的调用总数（正整数）。
            state_file: SQLite 文件路径。
            require_persist: 是否要求持久化必须成功（生产必须为 True）。

        Raises:
            ValueError: 参数非法。
            BudgetStateError: 无法初始化状态库。
        """
        if not isinstance(batch_id, str) or not batch_id.strip():
            msg = "batch_id 必须是非空字符串"
            raise ValueError(msg)
        if not isinstance(max_calls, int) or isinstance(max_calls, bool) or max_calls <= 0:
            msg = f"max_calls 必须是正整数，收到 {max_calls!r}"
            raise ValueError(msg)

        self.batch_id = batch_id
        self.max_calls = max_calls
        self.state_file = Path(state_file)
        self.require_persist = require_persist

        self._ensure_schema()

    # -- 连接与 schema ---------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """打开连接（每次操作独立连接，避免跨进程持有锁）。"""
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.state_file),
                timeout=10.0,
                isolation_level=None,  # 手动控制事务
            )
        except (sqlite3.Error, OSError) as exc:
            msg = f"无法打开预算状态库：{type(exc).__name__}"
            raise BudgetStateError(msg) from exc

        try:
            # ★ WAL 提升并发读写能力；失败不致命（部分文件系统不支持）
            with contextlib.suppress(sqlite3.Error):
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=10000")
            yield conn
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        """创建表并校验 schema 版本。

        ★ 并发安全：多个进程可能**同时**首次初始化同一个状态库。
          若采用"先 SELECT 判空再 INSERT"的写法，两个进程会同时看到空表，
          后者必然触发 `UNIQUE constraint failed: budget_meta.key`。
          因此改用 `INSERT OR IGNORE`（原子幂等），再统一读取校验。

        ★ 事务：整个初始化在 `BEGIN IMMEDIATE` 内完成，避免与并发的
          `reserve()` 交错导致的锁升级死锁。

        Raises:
            BudgetStateError: 建表失败或版本不符。
        """
        try:
            with self._connect() as conn:
                conn.execute(_CREATE_TABLE)
                conn.execute(_CREATE_META)
                conn.execute(_CREATE_INDEX)

                # ★ 幂等写入：已存在则忽略，不存在则插入，二者都是单条原子语句。
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO budget_meta (key, value) "
                        "VALUES ('schema_version', ?)",
                        (str(SCHEMA_VERSION),),
                    )
                    row = conn.execute(
                        "SELECT value FROM budget_meta WHERE key = 'schema_version'"
                    ).fetchone()
                    conn.execute("COMMIT")
                except BaseException:
                    with contextlib.suppress(sqlite3.Error):
                        conn.execute("ROLLBACK")
                    raise

                # 读取校验（无论本次是否由自己写入，都必须校验）
                if row is None:
                    msg = "预算状态库缺少 schema_version 记录"
                    raise BudgetStateError(msg)
                try:
                    found = int(row[0])
                except (TypeError, ValueError) as exc:
                    msg = "预算状态库 schema_version 不可解析"
                    raise BudgetStateError(msg) from exc
                if found != SCHEMA_VERSION:
                    msg = (
                        f"预算状态库 schema 版本不符（期望 {SCHEMA_VERSION}，"
                        f"实际 {found}），拒绝使用"
                    )
                    raise BudgetStateError(msg)
        except BudgetStateError:
            raise
        except (sqlite3.Error, OSError) as exc:
            msg = f"初始化预算状态库失败：{type(exc).__name__}"
            raise BudgetStateError(msg) from exc

    # -- 核心：原子预留 ---------------------------------------------------

    def reserve(self, *, purpose: str = "") -> int:
        """原子预留一次真实请求额度。

        ★ 跨进程安全：在 `BEGIN IMMEDIATE` 事务中先 `COUNT(*)` 再 `INSERT`，
          其他进程在此期间无法写入，因此**不可能超发**。

        Args:
            purpose: 用途说明（写入审计记录）。

        Returns:
            预留后的序号（1 起）。

        Raises:
            BudgetExceededError: 额度已耗尽。
            BudgetStateError: 状态库不可用（必须拒绝调用）。
        """
        from app.core.budget import BudgetExceededError  # 避免循环导入

        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT COUNT(*) FROM budget_calls WHERE batch_id = ?",
                        (self.batch_id,),
                    ).fetchone()
                    used = int(row[0]) if row else 0
                    if used >= self.max_calls:
                        conn.execute("ROLLBACK")
                        msg = (
                            f"批次 {self.batch_id} 预算已耗尽"
                            f"（{used}/{self.max_calls}），拒绝发起真实请求"
                        )
                        raise BudgetExceededError(msg)

                    seq = used + 1
                    conn.execute(
                        "INSERT INTO budget_calls "
                        "(batch_id, seq, purpose, reserved_at) VALUES (?, ?, ?, ?)",
                        (
                            self.batch_id,
                            seq,
                            purpose[:200],
                            time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        ),
                    )
                    conn.execute("COMMIT")
                    return seq
                except BaseException:
                    # 事务未提交则回滚；已 ROLLBACK 的情况忽略错误
                    with contextlib.suppress(sqlite3.Error):
                        conn.execute("ROLLBACK")
                    raise
        except (BudgetExceededError, BudgetStateError):
            raise
        except (sqlite3.Error, OSError) as exc:
            msg = f"预算预留失败（状态库异常）：{type(exc).__name__}，拒绝放行"
            raise BudgetStateError(msg) from exc

    def record_outcome(
        self,
        *,
        success: bool,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error: str | None = None,
    ) -> None:
        """补充最近一次预留的结果（★ 不回滚额度）。

        Args:
            success: 是否成功。
            input_tokens: 输入 token。
            output_tokens: 输出 token。
            error: 错误描述（**不得包含密钥**）。

        Raises:
            BudgetStateError: 写入失败（调用方应记录，但额度已消耗）。
        """
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT id FROM budget_calls WHERE batch_id = ? ORDER BY seq DESC LIMIT 1",
                        (self.batch_id,),
                    ).fetchone()
                    if row is None:
                        conn.execute("ROLLBACK")
                        return
                    conn.execute(
                        "UPDATE budget_calls SET success = ?, input_tokens = ?, "
                        "output_tokens = ?, error = ? WHERE id = ?",
                        (
                            1 if success else 0,
                            input_tokens,
                            output_tokens,
                            (error or "")[:200] or None,
                            row[0],
                        ),
                    )
                    conn.execute("COMMIT")
                except BaseException:
                    with contextlib.suppress(sqlite3.Error):
                        conn.execute("ROLLBACK")
                    raise
        except BudgetStateError:
            raise
        except (sqlite3.Error, OSError) as exc:
            msg = f"预算结果写入失败：{type(exc).__name__}"
            raise BudgetStateError(msg) from exc

    # -- 查询 ------------------------------------------------------------

    def used(self) -> int:
        """已用次数。

        Raises:
            BudgetStateError: 读取失败。
        """
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) FROM budget_calls WHERE batch_id = ?",
                    (self.batch_id,),
                ).fetchone()
                return int(row[0]) if row else 0
        except (sqlite3.Error, OSError) as exc:
            msg = f"预算状态读取失败：{type(exc).__name__}，无法确认剩余额度"
            raise BudgetStateError(msg) from exc

    def remaining(self) -> int:
        """剩余额度。"""
        return max(self.max_calls - self.used(), 0)

    def snapshot(self) -> dict[str, Any]:
        """预算快照（用于报告与测试断言）。

        Raises:
            BudgetStateError: 读取失败。
        """
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT seq, purpose, reserved_at, success, input_tokens, "
                    "output_tokens FROM budget_calls WHERE batch_id = ? ORDER BY seq",
                    (self.batch_id,),
                ).fetchall()
        except (sqlite3.Error, OSError) as exc:
            msg = f"预算快照读取失败：{type(exc).__name__}"
            raise BudgetStateError(msg) from exc

        used = len(rows)
        failed = sum(1 for r in rows if r[3] == 0)
        total_in = sum(r[4] or 0 for r in rows)
        total_out = sum(r[5] or 0 for r in rows)
        return {
            "backend": "sqlite",
            "batch_id": self.batch_id,
            "limit": self.max_calls,
            "used": used,
            "remaining": max(self.max_calls - used, 0),
            "failed_calls": failed,
            "input_tokens": total_in,
            "output_tokens": total_out,
            "records": [
                {
                    "seq": r[0],
                    "purpose": r[1],
                    "at": r[2],
                    "success": None if r[3] is None else bool(r[3]),
                    "input_tokens": r[4],
                    "output_tokens": r[5],
                }
                for r in rows
            ],
        }


# ---------------------------------------------------------------------------
# 统一入口：所有真实 DeepSeek 调用必须经过这里
# ---------------------------------------------------------------------------


def default_state_path() -> Path:
    """默认状态库路径（`backend/data/.api_budget.sqlite3`）。"""
    from app.core.config import BACKEND_DIR

    return BACKEND_DIR / "data" / DEFAULT_STATE_DB_NAME


def open_batch_budget(
    batch_id: str,
    max_calls: int,
    *,
    state_file: Path | None = None,
) -> SqliteBatchBudget:
    """打开（或创建）一个跨进程共享的批次预算。

    Args:
        batch_id: 批次标识。
        max_calls: 允许的调用总数。
        state_file: 状态库路径；None 用默认路径。

    Returns:
        预算对象。

    Raises:
        BudgetStateError: 状态库不可用。
        ValueError: 参数非法。
    """
    return SqliteBatchBudget(
        batch_id=batch_id,
        max_calls=max_calls,
        state_file=state_file or default_state_path(),
    )
