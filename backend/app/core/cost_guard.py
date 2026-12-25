"""Pre-request conservative cost guard for stage-08 formal-model clients.

This is deliberately opt-in. Product/ordinary clients keep their existing
TaskBudget/ZeroBudget behaviour. A formal adapter batch can attach this guard
to ``DeepSeekClient(cost_guard=...)`` alongside an independent
``SqliteBatchBudget``: call-count quota stays in the existing atomic SQLite
batch budget, while this guard reserves a conservative CNY amount before every
HTTP request and records the actual usage when the provider returns it.
"""

from __future__ import annotations

import math
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.budget import (
    DEEPSEEK_INPUT_CNY_PER_M,
    DEEPSEEK_OUTPUT_CNY_PER_M,
    BudgetExceededError,
)
from app.core.budget_store import BudgetStateError


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class Stage08CostGuard:
    """Persistent, atomic, conservative pre-request reservation for one batch.

    The file is an ordinary SQLite database under the external run directory.
    A reservation uses a *budgeting assumption* (default 20,000 input tokens per
    call) and the call's max output tokens at the configured price constants.
    This is not a tokenizer, not an input-token hard cap and not a provider-side
    bill guarantee: a prompt that actually exceeds the assumption is not
    rejected by this guard *on token count alone*. Its actual usage can settle
    above the reservation (and above ``max_cost_cny``); subsequent reservations
    then fail closed. As an additional hard request-size gate, the guarded
    ``DeepSeekClient.chat`` path rejects a compact UTF-8 JSON request body over
    ``max_request_bytes`` before any reservation or HTTP. The default bound is
    ``max_input_tokens_per_call - 1024`` bytes, which leaves headroom for chat
    template/metadata and stops an unbounded prompt from relying only on the
    accounting assumption. This is a serialized-request byte ceiling, not a
    tokenizer-specific equality or a provider billing guarantee.
    Successful provider usage replaces that reservation with actual estimated
    cost; missing usage/failed-after-send calls keep the full reservation. A
    released reservation is only used when no HTTP request was attempted.
    """

    def __init__(
        self,
        *,
        state_file: str | Path,
        batch_id: str,
        max_cost_cny: float,
        max_input_tokens_per_call: int = 20_000,
        input_cny_per_million: float = DEEPSEEK_INPUT_CNY_PER_M,
        output_cny_per_million: float = DEEPSEEK_OUTPUT_CNY_PER_M,
        max_request_bytes: int | None = None,
    ) -> None:
        if not isinstance(batch_id, str) or not batch_id.strip():
            raise ValueError("batch_id must be non-empty")
        cost_limit = float(max_cost_cny)
        input_rate = float(input_cny_per_million)
        output_rate = float(output_cny_per_million)
        if not math.isfinite(cost_limit) or cost_limit <= 0:
            raise ValueError("max_cost_cny must be positive")
        if (
            isinstance(max_input_tokens_per_call, bool)
            or not isinstance(max_input_tokens_per_call, int)
            or max_input_tokens_per_call < 1
        ):
            raise ValueError("max_input_tokens_per_call must be positive")
        if (
            not math.isfinite(input_rate)
            or not math.isfinite(output_rate)
            or input_rate < 0
            or output_rate < 0
        ):
            raise ValueError("cost rates must be non-negative")
        if max_request_bytes is None:
            request_bytes_limit = max(1, max_input_tokens_per_call - 1024)
        elif (
            isinstance(max_request_bytes, bool)
            or not isinstance(max_request_bytes, int)
            or max_request_bytes < 1
        ):
            raise ValueError("max_request_bytes must be positive")
        else:
            request_bytes_limit = max_request_bytes
        self.state_file = Path(state_file)
        self.batch_id = batch_id
        self.max_cost_cny = cost_limit
        self.max_input_tokens_per_call = int(max_input_tokens_per_call)
        self.input_cny_per_million = input_rate
        self.output_cny_per_million = output_rate
        self.max_request_bytes = request_bytes_limit
        self._lock = threading.RLock()
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        try:
            connection = sqlite3.connect(str(self.state_file), timeout=30.0, isolation_level=None)
            connection.execute("PRAGMA busy_timeout = 30000")
            return connection
        except sqlite3.Error as exc:
            raise BudgetStateError("stage08 cost guard state unavailable") from exc

    def _initialize(self) -> None:
        try:
            with self._lock:
                con = self._connect()
                try:
                    con.execute(
                        """
                        CREATE TABLE IF NOT EXISTS stage08_cost_guard (
                            id TEXT PRIMARY KEY,
                            batch_id TEXT NOT NULL,
                            purpose TEXT NOT NULL,
                            state TEXT NOT NULL,
                            reserved_cny REAL NOT NULL,
                            settled_cny REAL,
                            reserved_input_tokens INTEGER NOT NULL,
                            max_output_tokens INTEGER NOT NULL,
                            input_tokens INTEGER,
                            output_tokens INTEGER,
                            model TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
                    con.execute(
                        "CREATE INDEX IF NOT EXISTS ix_stage08_cost_guard_batch "
                        "ON stage08_cost_guard(batch_id, state)"
                    )
                finally:
                    con.close()
        except sqlite3.Error as exc:
            raise BudgetStateError("stage08 cost guard state unavailable") from exc

    def reserve(
        self,
        *,
        purpose: str,
        max_tokens: int,
        model: str = "",
        request_size_bytes: int | None = None,
    ) -> str:
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 0:
            raise ValueError("max_tokens must be a non-negative integer")
        if request_size_bytes is not None and (
            isinstance(request_size_bytes, bool)
            or not isinstance(request_size_bytes, int)
            or request_size_bytes < 0
        ):
            raise ValueError("request_size_bytes must be a non-negative integer")
        if request_size_bytes is not None and request_size_bytes > self.max_request_bytes:
            raise BudgetExceededError(
                "stage08 cost guard rejected request: serialized request bytes exceed "
                f"conservative bound ({request_size_bytes} > {self.max_request_bytes})"
            )
        worst_case = (
            self.max_input_tokens_per_call / 1_000_000 * self.input_cny_per_million
            + max_tokens / 1_000_000 * self.output_cny_per_million
        )
        reservation_id = uuid4().hex
        now = _now_iso()
        try:
            with self._lock:
                con = self._connect()
                try:
                    con.execute("BEGIN IMMEDIATE")
                    used = con.execute(
                        "SELECT COALESCE(SUM(CASE WHEN state='reserved' THEN reserved_cny "
                        "ELSE COALESCE(settled_cny, 0) END), 0) "
                        "FROM stage08_cost_guard WHERE batch_id=? AND state IN ('reserved','settled')",
                        (self.batch_id,),
                    ).fetchone()[0]
                    if float(used) + worst_case > self.max_cost_cny + 1e-12:
                        con.execute("ROLLBACK")
                        raise BudgetExceededError(
                            "stage08 cost guard rejected request: conservative cost ceiling exceeded"
                        )
                    con.execute(
                        "INSERT INTO stage08_cost_guard "
                        "(id,batch_id,purpose,state,reserved_cny,reserved_input_tokens,max_output_tokens,model,created_at,updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            reservation_id,
                            self.batch_id,
                            purpose,
                            "reserved",
                            worst_case,
                            self.max_input_tokens_per_call,
                            max_tokens,
                            model,
                            now,
                            now,
                        ),
                    )
                    con.execute("COMMIT")
                    return reservation_id
                except sqlite3.Error as exc:
                    con.execute("ROLLBACK")
                    raise BudgetStateError("stage08 cost guard state unavailable") from exc
                finally:
                    con.close()
        except BudgetExceededError:
            raise

    def settle(
        self,
        reservation_id: str,
        *,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> bool:
        """Settle when provider usage is available; otherwise keep reservation."""
        if (
            isinstance(input_tokens, bool)
            or isinstance(output_tokens, bool)
            or not isinstance(input_tokens, int)
            or not isinstance(output_tokens, int)
            or input_tokens < 0
            or output_tokens < 0
        ):
            return False
        actual = (
            input_tokens / 1_000_000 * self.input_cny_per_million
            + output_tokens / 1_000_000 * self.output_cny_per_million
        )
        try:
            with self._lock:
                con = self._connect()
                try:
                    con.execute("BEGIN IMMEDIATE")
                    row = con.execute(
                        "SELECT state FROM stage08_cost_guard WHERE id=? AND batch_id=?",
                        (reservation_id, self.batch_id),
                    ).fetchone()
                    if row is None or row[0] != "reserved":
                        con.execute("ROLLBACK")
                        return False
                    con.execute(
                        "UPDATE stage08_cost_guard SET state='settled', settled_cny=?, "
                        "input_tokens=?, output_tokens=?, updated_at=? WHERE id=? AND batch_id=?",
                        (
                            actual,
                            input_tokens,
                            output_tokens,
                            _now_iso(),
                            reservation_id,
                            self.batch_id,
                        ),
                    )
                    con.execute("COMMIT")
                    return True
                except sqlite3.Error as exc:
                    con.execute("ROLLBACK")
                    raise BudgetStateError("stage08 cost guard state unavailable") from exc
                finally:
                    con.close()
        except sqlite3.Error as exc:
            raise BudgetStateError("stage08 cost guard state unavailable") from exc

    def release(self, reservation_id: str) -> bool:
        """Release only a reservation where no HTTP request was attempted."""
        try:
            with self._lock:
                con = self._connect()
                try:
                    con.execute("BEGIN IMMEDIATE")
                    changed = con.execute(
                        "UPDATE stage08_cost_guard SET state='released', settled_cny=0, "
                        "updated_at=? WHERE id=? AND batch_id=? AND state='reserved'",
                        (_now_iso(), reservation_id, self.batch_id),
                    ).rowcount
                    con.execute("COMMIT")
                    return bool(changed)
                except sqlite3.Error as exc:
                    con.execute("ROLLBACK")
                    raise BudgetStateError("stage08 cost guard state unavailable") from exc
                finally:
                    con.close()
        except sqlite3.Error as exc:
            raise BudgetStateError("stage08 cost guard state unavailable") from exc

    def summary(self) -> dict[str, Any]:
        try:
            with self._lock:
                con = self._connect()
                try:
                    row = con.execute(
                        "SELECT COALESCE(SUM(CASE WHEN state='reserved' THEN reserved_cny "
                        "ELSE COALESCE(settled_cny, 0) END), 0), "
                        "COALESCE(SUM(CASE WHEN state='settled' THEN 1 ELSE 0 END), 0), "
                        "COALESCE(SUM(CASE WHEN state='reserved' THEN 1 ELSE 0 END), 0), "
                        "COALESCE(SUM(CASE WHEN state='released' THEN 1 ELSE 0 END), 0) "
                        "FROM stage08_cost_guard WHERE batch_id=? AND state IN ('settled','reserved','released')",
                        (self.batch_id,),
                    ).fetchone()
                finally:
                    con.close()
        except sqlite3.Error as exc:
            raise BudgetStateError("stage08 cost guard state unavailable") from exc
        used = float(row[0])
        return {
            "batch_id": self.batch_id,
            "max_cost_cny": self.max_cost_cny,
            "max_request_bytes": self.max_request_bytes,
            "used_cny": used,
            "remaining_cny": max(0.0, self.max_cost_cny - used),
            "settled_count": int(row[1]),
            "reserved_count": int(row[2]),
            "released_count": int(row[3]),
            "currency": "CNY",
            "source": "conservative_cost_guard_v1",
        }


__all__ = ["Stage08CostGuard"]
