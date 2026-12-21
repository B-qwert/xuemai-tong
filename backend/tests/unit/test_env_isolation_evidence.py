"""测试环境隔离最终复核（第三轮 · 任务五）。

★ 队长要求：不能用 `LastWriteTime` 单一证据，需补
   - 文件哈希
   - 文件大小
   - 目录清单
   - SQLite WAL/SHM 状态

★ 取证架构（为什么这样设计）：
  基线在 `conftest.py` **模块导入时**采集——那是整个测试会话中最早能执行
  用户代码的时刻（早于任何测试模块导入与 fixture）。基线存放在
  `conftest` 的模块级常量里，本文件只做**比对**，因此没有测试顺序依赖。

★ 比对维度（四维，不依赖单一时间戳）：
   1. 内容哈希（SHA-256）—— 证明内容未变，最可靠
   2. 字节大小
   3. mtime（辅助）
   4. WAL/SHM 存在性与大小
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.conftest import (
    REAL_DB_BASELINE,
    REAL_DB_PATH,
    REAL_DB_WAL_BASELINE,
    REAL_STORAGE_BASELINE,
    REAL_STORAGE_PATH,
)

pytestmark = pytest.mark.unit

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


def _current_file_fingerprint(path: Path) -> dict[str, object]:
    """当前文件指纹（与 conftest 基线同构）。"""
    if not path.exists():
        return {"exists": False, "sha256": None, "size": None, "mtime_ns": None}
    stat = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return {
        "exists": True,
        "sha256": digest.hexdigest(),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _current_wal_fingerprint(db_path: Path) -> dict[str, object]:
    """当前 WAL 状态（与 conftest 基线同构）。"""
    wal = db_path.with_name(db_path.name + "-wal")
    shm = db_path.with_name(db_path.name + "-shm")
    return {
        "wal_exists": wal.exists(),
        "wal_size": wal.stat().st_size if wal.exists() else 0,
        "shm_exists": shm.exists(),
        "shm_size": shm.stat().st_size if shm.exists() else 0,
    }


def _current_tree_fingerprint(root: Path) -> dict[str, tuple[int, str]]:
    """当前目录清单（与 conftest 基线同构）。"""
    manifest: dict[str, tuple[int, str]] = {}
    if not root.exists():
        return manifest
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)
        manifest[path.relative_to(root).as_posix()] = (path.stat().st_size, digest.hexdigest())
    return manifest


class TestConftestEnvironmentOrdering:
    """1. 静态审计：环境变量必须在导入 app 之前设置。"""

    def test_conftest_sets_env_before_app_import(self) -> None:
        """★ `conftest.py` 必须在 `from app...` 之前设置环境变量。

        ★ 为什么关键：`app/core/config.py` 末尾有 `settings = get_settings()`，
          模块导入即冻结配置。若先导入 `app` 再改环境变量，`cache_clear()`
          也换不回已导入模块手里的旧引用（第二轮 C.4 缺陷的根因）。
        """
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        lines = source.splitlines()

        env_set_index = None
        app_import_index = None
        for index, line in enumerate(lines):
            stripped = line.strip()
            if env_set_index is None and "os.environ.update" in stripped:
                env_set_index = index
            if app_import_index is None and (
                stripped.startswith("from app") or stripped.startswith("import app")
            ):
                app_import_index = index

        assert env_set_index is not None, "conftest.py 未设置环境变量"
        assert app_import_index is not None, "conftest.py 未导入 app"
        assert env_set_index < app_import_index, (
            f"环境变量设置（行 {env_set_index + 1}）必须在导入 app（行 {app_import_index + 1}）之前"
        )

    def test_conftest_uses_tempfile_not_real_data(self) -> None:
        """★ 测试数据库路径必须来自 `tempfile`，不是真实 `data/`。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        assert "tempfile.mkdtemp" in source

        # ★ 只检查**代码行**：文档字符串里的实测证据（如
        #   `settings.SQLITE_PATH → backend/data/xuemai.db`）是允许的，
        #   它正是用来解释"为什么必须这样写"的。
        in_docstring = False
        offenders: list[str] = []
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.count('"""') == 1:
                in_docstring = not in_docstring
                continue
            if in_docstring or stripped.startswith("#"):
                continue
            if "xuemai.db" in stripped and "REAL_DB_PATH" not in stripped:
                offenders.append(stripped)
        assert offenders == [], f"conftest 出现真实库路径: {offenders}"

    def test_settings_isolation_asserted(self) -> None:
        """★ 存在硬断言：配置必须指向临时目录，否则中止整个会话。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        assert "not sqlite_path.is_relative_to(real_data)" in source
        assert "cache_clear" in source  # 说明文字，解释为何不调用


class TestRealDatabaseUntouched:
    """2. 运行时取证：真实数据库未被测试修改。"""

    def test_real_db_hash_unchanged(self) -> None:
        """★ 真实数据库内容哈希与基线一致（核心证据）。"""
        if not REAL_DB_BASELINE["exists"]:
            pytest.skip("真实数据库不存在（CI 环境正常）")

        current = _current_file_fingerprint(REAL_DB_PATH)

        assert current["sha256"] == REAL_DB_BASELINE["sha256"], (
            "真实数据库内容被修改！\n"
            f"before: {REAL_DB_BASELINE['sha256']}\n"
            f"after:  {current['sha256']}"
        )

    def test_real_db_size_unchanged(self) -> None:
        """★ 真实数据库大小与基线一致。"""
        if not REAL_DB_BASELINE["exists"]:
            pytest.skip("真实数据库不存在")

        current = _current_file_fingerprint(REAL_DB_PATH)
        assert current["size"] == REAL_DB_BASELINE["size"]

    def test_real_db_wal_state_unchanged(self) -> None:
        """★ WAL/SHM 状态与基线一致。"""
        if not REAL_DB_BASELINE["exists"]:
            pytest.skip("真实数据库不存在")

        current = _current_wal_fingerprint(REAL_DB_PATH)
        assert current == REAL_DB_WAL_BASELINE, (
            f"WAL 状态变化！before={REAL_DB_WAL_BASELINE} after={current}"
        )

    def test_real_db_journal_mode_readable(self) -> None:
        """★ 真实库可只读打开，且日志模式可读（证明未被锁定/损坏）。"""
        if not REAL_DB_BASELINE["exists"]:
            pytest.skip("真实数据库不存在")

        connection = sqlite3.connect(f"file:{REAL_DB_PATH}?mode=ro", uri=True)
        try:
            row = connection.execute("PRAGMA journal_mode").fetchone()
            integrity = connection.execute("PRAGMA quick_check").fetchone()
        finally:
            connection.close()

        assert row is not None
        assert integrity is not None
        assert integrity[0] == "ok"

    def test_real_storage_manifest_unchanged(self) -> None:
        """★ 真实资料目录的文件清单（含哈希）与基线一致。"""
        if not REAL_STORAGE_PATH.exists():
            pytest.skip("真实 storage 目录不存在")

        current = _current_tree_fingerprint(REAL_STORAGE_PATH)

        added = sorted(set(current) - set(REAL_STORAGE_BASELINE))
        removed = sorted(set(REAL_STORAGE_BASELINE) - set(current))
        changed = sorted(
            name
            for name in set(current) & set(REAL_STORAGE_BASELINE)
            if current[name] != REAL_STORAGE_BASELINE[name]
        )

        assert not added, f"真实资料目录新增文件: {added}"
        assert not removed, f"真实资料目录文件消失: {removed}"
        assert not changed, f"真实资料目录文件内容变化: {changed}"

    def test_real_db_record_counts_unchanged(self) -> None:
        """★ 真实库各表行数与基线一致（补充证据：内容哈希之外的结构核对）。

        ★ 只在真实库存在时执行，且**只读**打开。
        """
        if not REAL_DB_BASELINE["exists"]:
            pytest.skip("真实数据库不存在")

        connection = sqlite3.connect(f"file:{REAL_DB_PATH}?mode=ro", uri=True)
        try:
            tables = [
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            counts = {
                table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                for table in tables
            }
        finally:
            connection.close()

        # ★ 本轮基线（2026-12-20 实测）：真实库仅有 1 条默认用户，
        #   业务表（semesters/courses/documents/document_versions/citations）全部 0 行。
        #   这里显式记录该基线，任何业务数据出现都会失败并提示可能有测试写库。
        assert counts.get("users") == 1, f"默认用户数异常: {counts.get('users')}"
        business_tables = (
            "semesters",
            "courses",
            "documents",
            "document_versions",
            "chunks",
            "citations",
            "chat_sessions",
            "chat_messages",
            "processing_tasks",
        )
        unexpected = {table: counts[table] for table in business_tables if counts.get(table)}
        assert unexpected == {}, f"真实库出现业务数据（可能被测试写入）: {unexpected}"


class TestTestDatabaseIsolation:
    """3. 测试数据库自身隔离。"""

    def test_db_session_uses_temp_path(self, db_session) -> None:
        """★ `db_session` 指向临时目录，不是真实库。"""
        from sqlalchemy import text

        database = db_session.execute(text("PRAGMA database_list")).fetchall()
        main_file = next((row[2] for row in database if row[1] == "main"), "")
        # ★ 内存库（`sqlite://` 或 `:memory:`）的 file 字段为空串——
        #   这是**最强**的隔离形式，直接通过。
        if not main_file:
            return
        assert "xuemai.db" not in main_file, f"测试用了真实库: {main_file}"

    def test_db_session_path_under_temp(self, db_session) -> None:
        """★ 测试库路径位于临时目录下（或为内存库）。"""
        from sqlalchemy import text

        database = db_session.execute(text("PRAGMA database_list")).fetchall()
        main_file = next((row[2] for row in database if row[1] == "main"), "")
        if not main_file:
            # 内存库（`file::memory:` 或空串）—— 天然隔离
            return
        temp_root = Path(tempfile.gettempdir()).resolve()
        resolved = Path(main_file).resolve()
        assert resolved.is_relative_to(temp_root), f"测试库不在临时目录: {main_file}"

    def test_storage_dir_isolated(self) -> None:
        """★ `DOCUMENT_STORAGE_DIR` 指向临时目录。"""
        from app.core.config import settings

        storage = Path(settings.DOCUMENT_STORAGE_DIR).resolve()
        real = REAL_STORAGE_PATH.resolve()
        assert storage != real, "测试使用了真实存储目录"
        assert not storage.is_relative_to(real), f"测试存储目录在真实目录内: {storage}"

    def test_sqlite_path_isolated(self) -> None:
        """★ `SQLITE_PATH` 指向临时目录。"""
        from app.core.config import settings

        sqlite_path = Path(str(settings.SQLITE_PATH)).resolve()
        real_data = (BACKEND_DIR / "data").resolve()
        assert not sqlite_path.is_relative_to(real_data)


class TestEvidenceCompleteness:
    """4. 取证维度完整性（队长要求：不能只用 mtime）。"""

    def test_fingerprint_has_four_dimensions(self) -> None:
        """★ 指纹包含 exists/sha256/size/mtime_ns 四个维度。"""
        if not REAL_DB_BASELINE["exists"]:
            pytest.skip("真实数据库不存在")

        assert set(REAL_DB_BASELINE) == {"exists", "sha256", "size", "mtime_ns"}
        assert len(str(REAL_DB_BASELINE["sha256"])) == 64

    def test_wal_fingerprint_has_four_dimensions(self) -> None:
        """★ WAL 状态包含 wal_exists/wal_size/shm_exists/shm_size。"""
        assert set(REAL_DB_WAL_BASELINE) == {
            "wal_exists",
            "wal_size",
            "shm_exists",
            "shm_size",
        }

    def test_storage_baseline_includes_hashes(self) -> None:
        """★ 目录清单包含每个文件的大小与哈希。"""
        for relative, (size, digest) in REAL_STORAGE_BASELINE.items():
            assert isinstance(size, int), f"{relative} 缺少大小"
            assert len(digest) == 64, f"{relative} 哈希格式异常"

    def test_baseline_uses_hash_not_mtime_only(self) -> None:
        """★ 明确：核心证据是哈希，mtime 只是辅助。"""
        import inspect

        import tests.conftest as conftest_module

        source = inspect.getsource(conftest_module._fingerprint_file)
        assert "hashlib.sha256" in source
        assert "read" in source

    def test_baseline_captured_at_import_time(self) -> None:
        """★ 基线在模块导入时采集（不是 fixture，避免顺序依赖）。"""
        import inspect

        import tests.conftest as conftest_module

        source = inspect.getsource(conftest_module)
        # 基线是模块级赋值，不在函数体内
        assert "REAL_DB_BASELINE: dict[str, object] = _fingerprint_file" in source
        assert "REAL_DB_WAL_BASELINE: dict[str, object] = _wal_fingerprint" in source
        assert "REAL_STORAGE_BASELINE: dict[str, tuple[int, str]] = _fingerprint_tree" in source


class TestProcessEnvironment:
    """5. 进程级隔离证据。"""

    def test_api_key_not_real(self) -> None:
        """★ 测试环境的 API Key 为空或假值（不发真实付费请求）。"""
        key = os.environ.get("DEEPSEEK_API_KEY", "")
        assert key in {"", "test-key", "sk-test", "fake"}, (
            f"测试环境使用了疑似真实 Key（长度 {len(key)}）"
        )

    def test_has_deepseek_key_false(self) -> None:
        """★ `settings.has_deepseek_key` 为 False（真实调用会被拒绝）。"""
        from app.core.config import settings

        assert settings.has_deepseek_key is False

    def test_app_env_is_test(self) -> None:
        """★ `APP_ENV=test`。"""
        from app.core.config import settings

        assert settings.APP_ENV == "test"
