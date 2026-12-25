"""B 侧独立预算预检与逐题持久化意图日志（纯标准库，可离线单测）。

该模块不调用任何模型、不发起 HTTP、不修改 A 的后端代码。它负责补齐
A Adapter 契约之外仍由成员 B 承担的两件事：

* 独立批次预算 / 授权记录的逐题保守预检（真正的 HTTP 前原子扣减仍由
  A 的统一 ``SqliteBatchBudget`` + ``Stage08CostGuard`` + ``DeepSeekClient`` 执行）；
* per-query intent journal：在调用 Adapter 之前记录 ``in_flight``，结果落盘后
  再标记完成；进程在启动后、调用中、写盘前崩溃时，恢复不得自动重放可能已扣费
  的调用，而是将未知任务隔离为 ``unknown`` 状态。

SQLite 文件位于本次 run 的 output_dir 内，属于运行证据，不属于冻结数据。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

JOURNAL_SCHEMA_VERSION = "stage08-query-intent-journal-v1"


class IntentJournalError(RuntimeError):
    """意图日志不可用、身份不一致或状态转换非法。"""


class RunDirectoryLockError(RuntimeError):
    """同一输出目录已有活动运行或并发启动。"""


class RunDirectoryLock:
    """持有 output_dir 内的 SQLite 写事务作为单实例/并发运行锁。

    事务在 ``release`` 时回滚、连接关闭时由 SQLite 自动释放；进程崩溃时
    OS/SQLite 也会释放锁，不留下需人工删除的陈旧锁文件。锁数据库只作
    运行期并发保护，不属于实验证据或预算状态。
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None

    def acquire(self) -> None:
        if self._conn is not None:
            raise RunDirectoryLockError("本进程已持有该运行目录锁")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=0.0, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout=0")
            conn.execute("CREATE TABLE IF NOT EXISTS run_lock_owner (lock_id INTEGER)")
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            conn.close()
            raise RunDirectoryLockError(
                f"同一 output_dir 已有活动/并发运行，拒绝启动: {self.path.name} ({exc})"
            ) from exc
        self._conn = conn

    def release(self) -> None:
        conn = self._conn
        self._conn = None
        if conn is None:
            return
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()

    def __del__(self) -> None:
        # execute_formal_plan 当前以 acquire() 持有至函数返回；CPython 在
        # 局部引用离开作用域时确定性地调用这里并释放 SQLite 写锁。
        self.release()


@dataclass(frozen=True)
class IntentEntry:
    group_id: str
    query_id: str
    state: str
    record_status: str | None
    started_at: str
    finished_at: str | None
    detail: str | None


def _now() -> str:
    return datetime.now(UTC).isoformat()


class QueryIntentJournal:
    """SQLite 逐题意图日志；写入在 BEGIN IMMEDIATE 事务内原子提交。"""

    def __init__(
        self,
        path: str | Path,
        *,
        run_id: str,
        plan_fingerprint: str,
    ) -> None:
        if not run_id or not plan_fingerprint:
            raise IntentJournalError(
                "intent journal 需要非空 run_id 与 plan_fingerprint"
            )
        self.path = Path(path)
        self.run_id = str(run_id)
        self.plan_fingerprint = str(plan_fingerprint)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS intents (
                        group_id TEXT NOT NULL,
                        query_id TEXT NOT NULL,
                        state TEXT NOT NULL CHECK (state IN
                            ('in_flight','completed','failed_known','uncertain')),
                        record_status TEXT,
                        started_at TEXT NOT NULL,
                        finished_at TEXT,
                        detail TEXT,
                        PRIMARY KEY (group_id, query_id)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS journal_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                for key, value in {
                    "schema_version": JOURNAL_SCHEMA_VERSION,
                    "run_id": self.run_id,
                    "plan_fingerprint": self.plan_fingerprint,
                }.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO journal_meta (key, value) VALUES (?, ?)",
                        (key, value),
                    )
                meta = dict(
                    conn.execute("SELECT key, value FROM journal_meta").fetchall()
                )
                if (
                    meta.get("schema_version") != JOURNAL_SCHEMA_VERSION
                    or meta.get("run_id") != self.run_id
                    or meta.get("plan_fingerprint") != self.plan_fingerprint
                ):
                    raise IntentJournalError(
                        "intent journal 的 run_id/plan_fingerprint/schema 不一致"
                    )
        except sqlite3.Error as exc:
            raise IntentJournalError(f"intent journal SQLite 不可用: {exc}") from exc

    # -- low level ---------------------------------------------------------
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=10000")
            # sqlite3.Connection's context manager commits on normal exit and
            # rolls back on exception; the outer finally always closes the file
            # handle (important on Windows where open handles block renames).
            with conn:
                yield conn
        finally:
            conn.close()

    def entries(self) -> list[IntentEntry]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT group_id, query_id, state, record_status, started_at, "
                "finished_at, detail FROM intents ORDER BY group_id, query_id"
            ).fetchall()
        return [
            IntentEntry(
                group_id=row["group_id"],
                query_id=row["query_id"],
                state=row["state"],
                record_status=row["record_status"],
                started_at=row["started_at"],
                finished_at=row["finished_at"],
                detail=row["detail"],
            )
            for row in rows
        ]

    def state_of(self, group_id: str, query_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state FROM intents WHERE group_id = ? AND query_id = ?",
                (group_id, query_id),
            ).fetchone()
        return str(row["state"]) if row else None

    def quarantined(self) -> list[IntentEntry]:
        return [
            entry
            for entry in self.entries()
            if entry.state in {"in_flight", "uncertain"}
        ]

    # -- transitions -------------------------------------------------------
    def reconcile_with_records(
        self,
        records_by_key: dict[tuple[str, str], dict[str, Any]],
        *,
        allow_retry_missing_completed: bool,
    ) -> None:
        """Align journal with durable raw JSONL receipts.

        * raw record exists and journal absent -> completed/uncertain by record status;
        * raw record exists and in_flight/failed_known -> completed;
        * raw missing and completed -> synthetic may retry; real is quarantined unknown;
        * raw missing and in_flight -> uncertain (previous crash may have paid);
        * raw missing and uncertain -> stays uncertain.
        """
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                rows = {
                    (row["group_id"], row["query_id"]): row
                    for row in conn.execute("SELECT * FROM intents").fetchall()
                }
                for (group_id, query_id), row in rows.items():
                    key = (group_id, query_id)
                    record = records_by_key.get(key)
                    state = str(row["state"])
                    if record is not None:
                        record_status = str(record.get("status") or "") or None
                        if state == "completed":
                            continue
                        if record_status == "unknown":
                            if state != "uncertain":
                                conn.execute(
                                    "UPDATE intents SET state='uncertain', record_status='unknown', "
                                    "finished_at=COALESCE(finished_at, ?), "
                                    "detail='raw record is unknown/paid-status-unknown' "
                                    "WHERE group_id=? AND query_id=?",
                                    (_now(), group_id, query_id),
                                )
                        else:
                            conn.execute(
                                "UPDATE intents SET state='completed', record_status=COALESCE(record_status, ?), "
                                "finished_at=COALESCE(finished_at, ?), detail=COALESCE(detail, 'reconciled from raw') "
                                "WHERE group_id=? AND query_id=?",
                                (record_status, _now(), group_id, query_id),
                            )
                    else:
                        if state == "completed":
                            if allow_retry_missing_completed:
                                conn.execute(
                                    "DELETE FROM intents WHERE group_id=? AND query_id=?",
                                    (group_id, query_id),
                                )
                            else:
                                conn.execute(
                                    "UPDATE intents SET state='uncertain', "
                                    "detail='journal completed but raw record missing; paid status unknown' "
                                    "WHERE group_id=? AND query_id=?",
                                    (group_id, query_id),
                                )
                        elif state in {"in_flight", "failed_known"}:
                            conn.execute(
                                "UPDATE intents SET state='uncertain', "
                                "detail='previous run stopped before durable raw receipt; paid status unknown' "
                                "WHERE group_id=? AND query_id=?",
                                (group_id, query_id),
                            )
                for (group_id, query_id), record in records_by_key.items():
                    if (group_id, query_id) in rows:
                        continue
                    record_status = str(record.get("status") or "") or None
                    state = "uncertain" if record_status == "unknown" else "completed"
                    conn.execute(
                        "INSERT INTO intents(group_id, query_id, state, record_status, "
                        "started_at, finished_at, detail) VALUES (?,?,?,?,?,?,?)",
                        (
                            group_id,
                            query_id,
                            state,
                            record_status,
                            _now(),
                            _now(),
                            "backfilled from existing raw record",
                        ),
                    )
        except sqlite3.Error as exc:
            raise IntentJournalError(f"intent journal 对账失败: {exc}") from exc

    def claim(self, group_id: str, query_id: str) -> None:
        """Atomically mark a query as in-flight before invoking the adapter."""
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT state FROM intents WHERE group_id=? AND query_id=?",
                    (group_id, query_id),
                ).fetchone()
                if row is not None:
                    state = str(row["state"])
                    raise IntentJournalError(
                        f"任务 {group_id}/{query_id} 已存在意图状态 {state!r}，拒绝重复执行"
                    )
                conn.execute(
                    "INSERT INTO intents(group_id, query_id, state, record_status, started_at, "
                    "finished_at, detail) VALUES (?,?,?,?,?,?,?)",
                    (
                        group_id,
                        query_id,
                        "in_flight",
                        None,
                        _now(),
                        None,
                        "claimed immediately before adapter.execute",
                    ),
                )
        except sqlite3.Error as exc:
            raise IntentJournalError(f"intent journal claim 失败: {exc}") from exc

    def finish(
        self,
        group_id: str,
        query_id: str,
        *,
        state: str,
        record_status: str | None,
        detail: str | None = None,
    ) -> None:
        """Mark terminal state only after the raw JSONL record was fsync'ed."""
        if state not in {"completed", "failed_known", "uncertain"}:
            raise IntentJournalError(f"非法终态: {state!r}")
        try:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT state FROM intents WHERE group_id=? AND query_id=?",
                    (group_id, query_id),
                ).fetchone()
                if row is None or str(row["state"]) != "in_flight":
                    raise IntentJournalError(
                        f"任务 {group_id}/{query_id} 不在 in_flight 状态，不能结束"
                    )
                conn.execute(
                    "UPDATE intents SET state=?, record_status=?, finished_at=?, detail=? "
                    "WHERE group_id=? AND query_id=?",
                    (state, record_status, _now(), detail, group_id, query_id),
                )
        except sqlite3.Error as exc:
            raise IntentJournalError(f"intent journal finish 失败: {exc}") from exc


def journal_summary(journal: QueryIntentJournal) -> dict[str, Any]:
    entries = journal.entries()
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry.state] = counts.get(entry.state, 0) + 1
    return {
        "schema_version": JOURNAL_SCHEMA_VERSION,
        "path": str(journal.path),
        "run_id": journal.run_id,
        "plan_fingerprint": journal.plan_fingerprint,
        "state_counts": counts,
        "quarantined": [
            {
                "group_id": entry.group_id,
                "query_id": entry.query_id,
                "state": entry.state,
                "record_status": entry.record_status,
                "started_at": entry.started_at,
                "finished_at": entry.finished_at,
                "detail": entry.detail,
            }
            for entry in entries
            if entry.state in {"in_flight", "uncertain"}
        ],
    }


def write_journal_summary(path: Path, journal: QueryIntentJournal) -> dict[str, Any]:
    summary = journal_summary(journal)
    path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return summary
