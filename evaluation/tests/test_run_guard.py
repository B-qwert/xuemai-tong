"""Stage 08 B-side query intent journal tests (offline, no calls)."""

from __future__ import annotations

from pathlib import Path

import pytest
from xuemai_eval.run_guard import (
    JOURNAL_SCHEMA_VERSION,
    IntentJournalError,
    QueryIntentJournal,
    RunDirectoryLock,
    RunDirectoryLockError,
    journal_summary,
)


def _journal(
    tmp_path: Path, *, run_id: str = "run-1", fingerprint: str = "fp-1"
) -> QueryIntentJournal:
    return QueryIntentJournal(
        tmp_path / "query_intent_journal.sqlite3",
        run_id=run_id,
        plan_fingerprint=fingerprint,
    )


def test_claim_finish_and_reopen_preserves_state(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.claim("vector", "q005")
    assert journal.state_of("vector", "q005") == "in_flight"
    assert [entry.query_id for entry in journal.quarantined()] == ["q005"]
    journal.finish(
        "vector",
        "q005",
        state="completed",
        record_status="ok",
        detail="raw fsynced",
    )
    assert journal.state_of("vector", "q005") == "completed"
    assert journal.quarantined() == []

    reopened = _journal(tmp_path)
    entry = reopened.entries()[0]
    assert entry.state == "completed"
    assert entry.record_status == "ok"
    assert entry.finished_at is not None
    summary = journal_summary(reopened)
    assert summary["schema_version"] == JOURNAL_SCHEMA_VERSION
    assert summary["state_counts"] == {"completed": 1}
    assert summary["quarantined"] == []


def test_run_directory_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    path = tmp_path / "run_lock.sqlite3"
    first = RunDirectoryLock(path)
    first.acquire()
    second = RunDirectoryLock(path)
    with pytest.raises(RunDirectoryLockError, match="拒绝启动"):
        second.acquire()
    # 持锁期间不能重入；释放后同一路径可再次获取，也不依赖手工删锁文件。
    with pytest.raises(RunDirectoryLockError, match="拒绝启动"):
        RunDirectoryLock(path).acquire()
    first.release()
    second.acquire()
    with pytest.raises(RunDirectoryLockError, match="拒绝启动"):
        RunDirectoryLock(path).acquire()
    second.release()
    with RunDirectoryLock(path) as third:
        assert third._conn is not None
    with RunDirectoryLock(path) as fourth:
        assert fourth._conn is not None


def test_claim_rejects_duplicate_and_finish_requires_in_flight(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    with pytest.raises(IntentJournalError):
        journal.finish("g", "q1", state="completed", record_status="ok")
    journal.claim("g", "q1")
    with pytest.raises(IntentJournalError):
        journal.claim("g", "q1")
    with pytest.raises(IntentJournalError):
        journal.finish("g", "q1", state="completed", record_status="ok")
        journal.finish("g", "q1", state="completed", record_status="ok")
    with pytest.raises(IntentJournalError):
        journal.finish("g", "q1", state="bogus", record_status="ok")


def test_identity_mismatch_is_rejected(tmp_path: Path) -> None:
    _journal(tmp_path, run_id="run-1", fingerprint="fp-1")
    with pytest.raises(IntentJournalError):
        _journal(tmp_path, run_id="run-2", fingerprint="fp-1")
    with pytest.raises(IntentJournalError):
        _journal(tmp_path, run_id="run-1", fingerprint="fp-2")


def test_raw_record_without_journal_is_backfilled_and_unknown_is_quarantined(
    tmp_path: Path,
) -> None:
    journal = _journal(tmp_path)
    records = {
        ("g", "q-ok"): {"status": "ok"},
        ("g", "q-unknown"): {"status": "unknown"},
    }
    journal.reconcile_with_records(records, allow_retry_missing_completed=False)
    assert journal.state_of("g", "q-ok") == "completed"
    assert journal.state_of("g", "q-unknown") == "uncertain"


def test_interrupted_in_flight_with_or_without_raw_is_not_auto_retried(
    tmp_path: Path,
) -> None:
    journal = _journal(tmp_path)
    journal.claim("g", "with-raw")
    journal.claim("g", "without-raw")
    journal.claim("g", "uncertain-already")
    journal.finish("g", "uncertain-already", state="uncertain", record_status="unknown")
    journal.reconcile_with_records(
        {("g", "with-raw"): {"status": "ok"}},
        allow_retry_missing_completed=False,
    )
    assert journal.state_of("g", "with-raw") == "completed"
    assert journal.state_of("g", "without-raw") == "uncertain"
    assert journal.state_of("g", "uncertain-already") == "uncertain"
    assert {entry.query_id for entry in journal.quarantined()} == {
        "without-raw",
        "uncertain-already",
    }
    # Neither uncertain entry can be claimed again automatically.
    with pytest.raises(IntentJournalError):
        journal.claim("g", "without-raw")
    with pytest.raises(IntentJournalError):
        journal.claim("g", "uncertain-already")


def test_missing_raw_for_completed_record_is_uncertain_in_real_mode(
    tmp_path: Path,
) -> None:
    journal = _journal(tmp_path)
    journal.claim("g", "q1")
    journal.finish("g", "q1", state="completed", record_status="ok")
    journal.reconcile_with_records({}, allow_retry_missing_completed=False)
    assert journal.state_of("g", "q1") == "uncertain"

    other = tmp_path / "synthetic"
    other.mkdir()
    synthetic_journal = _journal(other)
    synthetic_journal.claim("g", "q1")
    synthetic_journal.finish("g", "q1", state="completed", record_status="ok")
    synthetic_journal.reconcile_with_records({}, allow_retry_missing_completed=True)
    assert synthetic_journal.state_of("g", "q1") is None


def test_failed_known_without_raw_becomes_uncertain_but_raw_failed_known_is_completed(
    tmp_path: Path,
) -> None:
    journal = _journal(tmp_path)
    journal.claim("g", "no-raw")
    journal.finish("g", "no-raw", state="failed_known", record_status="failed")
    journal.claim("g", "with-raw")
    journal.reconcile_with_records(
        {("g", "with-raw"): {"status": "failed"}},
        allow_retry_missing_completed=False,
    )
    assert journal.state_of("g", "no-raw") == "uncertain"
    assert journal.state_of("g", "with-raw") == "completed"
