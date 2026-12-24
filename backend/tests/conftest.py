"""pytest 全局配置与共享 fixture。

★ 隔离原则（强制）：
   1. 所有测试使用**临时目录**与**临时数据库**，绝不触碰 `backend/data/`。
   2. 不调用真实 DeepSeek API（`DEEPSEEK_API_KEY` 强制置空）。
   3. 不依赖网络、Ollama、模型权重或 GPU。
   4. 每个测试函数获得独立的数据库与会话，测试之间无共享状态。

★ 为什么所有环境变量都在**模块导入时**设置（而不是在 fixture 里）：

   `app/core/config.py` 末尾有这样两行：

       @lru_cache(maxsize=1)
       def get_settings() -> Settings: ...
       settings = get_settings()        # ← 模块级冻结引用

   这带来一个**关键且危险**的后果：
   各业务模块写的是 `from app.core.config import settings`，
   它们绑定的是**那个特定对象**。之后即使调用 `get_settings.cache_clear()`，
   也只是让 `get_settings()` 下次返回**新对象**，
   而所有已导入模块手里的 `settings` 仍然指向**旧对象**——
   旧对象里存的是 `.env` 的真实路径与真实密钥。

   实测证据（本文件修复前）：
       导入 app 后 cache_clear() + 改环境变量：
           settings.SQLITE_PATH          → backend/data/xuemai.db   （旧，真实库！）
           get_settings().SQLITE_PATH    → 临时路径                  （新）
   也就是说，测试会**静默地写真实业务数据库**。

   唯一可靠的解法：在**任何 app 模块被导入之前**就把环境变量设好，
   让第一次 `Settings()` 构造时读到的就是临时路径。
   pytest 保证先导入 `conftest.py`、再收集测试模块，因此模块级赋值有效。

   为此这里用 `tempfile.mkdtemp()` 在模块导入时立即建临时根目录，
   并在 session 结束时清理。

★ 数据库 fixture 的分层：
   - `db_engine`：函数级内存 SQLite（含 18 张表 + 默认用户）
   - `db_session`：绑定该 engine 的会话
   - `api_client`：覆盖 `get_db` 依赖的 TestClient（不跑 lifespan，避免真实目录副作用）
   - `second_user`：用于数据隔离测试的第二个合成用户
"""

from __future__ import annotations

import atexit
import hashlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# ★ 必须在导入任何 `app.*` 模块之前执行
# ---------------------------------------------------------------------------

#: 模块级临时根目录（session 结束时删除）。
_SESSION_TMP = Path(tempfile.mkdtemp(prefix="xuemai-test-"))
atexit.register(shutil.rmtree, _SESSION_TMP, True)

#: 测试期间的环境变量（全部指向临时目录，Key 置空）。
_TEST_ENV: dict[str, str] = {
    "SQLITE_PATH": str(_SESSION_TMP / "test.db"),
    "CHROMA_PERSIST_DIR": str(_SESSION_TMP / "chroma"),
    "DOCUMENT_STORAGE_DIR": str(_SESSION_TMP / "storage" / "documents"),
    "MODEL_CACHE_DIR": str(_SESSION_TMP / "models"),
    "LOG_DIR": str(_SESSION_TMP / "logs"),
    "BUDGET_STATE_FILE": str(_SESSION_TMP / "budget.json"),
    "BUDGET_DB_PATH": str(_SESSION_TMP / "budget.db"),
    # ★ 置空后 pydantic-settings 读到空字符串，`has_deepseek_key` 为 False，
    #   任何真实请求都会被 `DeepSeekClient` 拒绝。
    "DEEPSEEK_API_KEY": "",
    "APP_ENV": "test",
}

_ORIGINAL_ENV: dict[str, str | None] = {key: os.environ.get(key) for key in _TEST_ENV}
os.environ.update(_TEST_ENV)


# ---------------------------------------------------------------------------
# ★ 真实数据库 / 资料目录的基线指纹（第三轮 · 任务五取证）
# ---------------------------------------------------------------------------
#
# 为什么在**模块导入时**采集：
#   这是整个测试会话中**最早**能执行用户代码的时机（早于任何测试模块导入、
#   早于任何 fixture）。只有在这里采集，"前后比对"才具有证明力。
#
# 为什么不能只看 `LastWriteTime`：
#   时间戳精度低、易被外部工具刷新，且同一秒内的写入可能看不出来。
#   哈希能证明**内容**未变，才是可核验的证据。


def _fingerprint_file(path: Path) -> dict[str, object]:
    """采集单个文件的四维指纹（存在性 / 哈希 / 大小 / mtime）。

    Args:
        path: 文件路径。

    Returns:
        指纹字典。
    """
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


def _fingerprint_tree(root: Path) -> dict[str, tuple[int, str]]:
    """采集目录清单（相对路径 → (大小, 哈希)）。

    Args:
        root: 目录根。

    Returns:
        清单字典。
    """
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


def _wal_fingerprint(db_path: Path) -> dict[str, object]:
    """采集 SQLite WAL/SHM 状态。

    Args:
        db_path: 数据库路径。

    Returns:
        WAL 状态字典。
    """
    wal = db_path.with_name(db_path.name + "-wal")
    shm = db_path.with_name(db_path.name + "-shm")
    return {
        "wal_exists": wal.exists(),
        "wal_size": wal.stat().st_size if wal.exists() else 0,
        "shm_exists": shm.exists(),
        "shm_size": shm.stat().st_size if shm.exists() else 0,
    }


_BACKEND_DIR = Path(__file__).resolve().parent.parent

#: 真实数据库路径（只读取证用）
REAL_DB_PATH = _BACKEND_DIR / "data" / "xuemai.db"
#: 真实资料目录（只读取证用）
REAL_STORAGE_PATH = _BACKEND_DIR / "storage"

#: 测试会话开始时的真实库指纹
REAL_DB_BASELINE: dict[str, object] = _fingerprint_file(REAL_DB_PATH)
#: 测试会话开始时的 WAL 状态
REAL_DB_WAL_BASELINE: dict[str, object] = _wal_fingerprint(REAL_DB_PATH)
#: 测试会话开始时的真实资料目录清单
REAL_STORAGE_BASELINE: dict[str, tuple[int, str]] = _fingerprint_tree(REAL_STORAGE_PATH)


@pytest.fixture(scope="session", autouse=True)
def _isolate_env() -> Iterator[None]:
    """校验测试环境已隔离，并在结束时恢复环境变量。

    ★ 环境变量在**模块级**已设置好（见文件顶部说明），
      本 fixture 只做两件事：
        1. 断言隔离确实生效（配置指向临时目录、Key 为空）——
           若失败则立刻中止整个测试会话，避免污染真实数据；
        2. 会话结束时恢复原始环境变量。

    ★ 这里**不再**调用 `get_settings.cache_clear()`：
      各模块已绑定旧的 `settings` 对象，clear 只会让后续
      `get_settings()` 返回新对象，造成"两个配置同时存在"的更混乱状态。
      正确做法是让第一次构造就读到正确环境（已在模块级保证）。
    """
    from app.core.config import settings

    # -- 硬断言：隔离必须生效，否则立刻中止 --
    sqlite_path = Path(str(settings.SQLITE_PATH)).resolve()
    real_data = (Path(__file__).resolve().parent.parent / "data").resolve()
    assert not sqlite_path.is_relative_to(real_data), (
        f"测试配置指向真实数据目录: {sqlite_path}。"
        "这说明环境变量设置晚于 `app.core.config` 的导入，测试可能污染真实数据库。"
    )

    storage = Path(str(settings.DOCUMENT_STORAGE_DIR)).resolve()
    real_storage = (Path(__file__).resolve().parent.parent / "storage").resolve()
    assert not storage.is_relative_to(real_storage), f"测试存储指向真实目录: {storage}"

    assert settings.has_deepseek_key is False, "测试环境不应配置真实 DeepSeek Key"

    yield

    # -- 收尾：恢复原始环境变量 --
    for key, value in _ORIGINAL_ENV.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    """FastAPI 测试客户端（会执行 lifespan，使用临时目录）。"""
    from app.main import create_app
    from app.services.task_worker import stop_worker

    with TestClient(create_app()) as test_client:
        # Lifespan starts the process-global worker. A session-scoped client
        # would otherwise leave that thread polling while per-test worker
        # fixtures monkeypatch get_session_factory/db_engine; it could steal a
        # test's queued task between commit and _claim_one (CI flake observed
        # 2026-12-22). Tests needing a running worker own it explicitly.
        stop_worker()
        yield test_client


@pytest.fixture
def repo_root() -> Path:
    """项目根目录（backend 的上一级）。"""
    return Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------------------
# 数据库 fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def db_engine(tmp_path: Path) -> Iterator[object]:
    """函数级 SQLite Engine（已建表 + 已插入默认用户）。

    ★★ 阶段六收尾修复：从"内存库 + StaticPool"改为"临时**文件**库" ★★

       **原实现的问题**（这是偶发测试失败的真正根因）：

       `build_engine("sqlite://")` 会为内存库选用 `StaticPool`，
       即**所有 Session 共用同一个底层 sqlite3 连接**
       （目的是让内存库的表结构在多次连接间存活）。

       但 SQLite 的事务是**连接级**的。`StaticPool` 下单连接被两个 Session
       共用，会出现：

           s1 写入未提交 → s2 写入 → s2.commit()
           → s2 的 commit 把 s1 的未提交数据**一并提交**

       实测证据（本轮 `_tmp_probe_pool.py`）：
           两个 Session 底层连接相同 = True
           s1 写入未提交，s2 写入并 commit 后，最终行数 2 → 3
           （s2 的 commit 连带提交了 s1 的数据）

       后果：测试的"提交/回滚边界"失效，`TaskWorker` 用
       `get_session_factory()` 开的**独立会话**可能读到半提交状态，
       表现为**随机某个**依赖 `_claim_one()` 的测试失败。
       实测 5~6 轮全量运行中出现过 3 个**不同**测试各失败一次
       （`test_success_marks_task_succeeded` /
       `test_claim_skips_terminal_tasks` /
       `test_loop_executes_queued_task`），符合"非确定性"特征。

       **修复**：改用 `tmp_path` 下的临时**文件**库。
       - 表结构天然在连接间存活（不再需要 StaticPool）
       - 每个 Session 从连接池取**独立连接**，事务边界互不干扰
       - 仍是函数级隔离（每个测试一个新文件），且位于临时目录
    """
    from app.core.database import build_engine
    from app.core.schema_init import initialize_database

    db_file = tmp_path / "test.db"
    engine = build_engine(f"sqlite:///{db_file}")
    initialize_database(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(db_engine: object) -> Iterator[object]:
    """绑定 `db_engine` 的会话（测试结束回滚未提交的改动）。"""
    from sqlalchemy.orm import Session

    session = Session(bind=db_engine)  # type: ignore[arg-type]
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@dataclass(frozen=True)
class SyntheticUser:
    """合成测试用户。

    Attributes:
        id: 用户 ID。
        username: 登录名。
    """

    id: str
    username: str


#: 第二个合成用户的固定 ID（用于隔离测试；与默认用户不同）
SECOND_USER_ID = "11111111-1111-4111-8111-111111111111"
SECOND_USERNAME = "synthetic-second"


@pytest.fixture
def second_user(db_session: object) -> SyntheticUser:
    """创建第二个合成用户（用于数据隔离测试）。"""
    from app.models import User
    from app.utils.time import utc_now_iso

    now = utc_now_iso()
    user = User(
        id=SECOND_USER_ID,
        username=SECOND_USERNAME,
        password_hash=None,
        display_name="第二用户",
        is_active=1,
        created_at=now,
        updated_at=now,
    )
    db_session.add(user)  # type: ignore[attr-defined]
    db_session.flush()  # type: ignore[attr-defined]
    return SyntheticUser(id=SECOND_USER_ID, username=SECOND_USERNAME)


@pytest.fixture
def api_client(db_engine: object, tmp_path: Path) -> Iterator[TestClient]:
    """覆盖数据库依赖的 TestClient（不执行 lifespan）。

    ★ 不进入 `with` 上下文 → 不触发 lifespan → 不会触碰真实存储目录。
    ★ 覆盖 `get_db` 同时覆盖了 `get_current_user`（它依赖 `get_db`）。

    Yields:
        TestClient。
    """
    from app.core.database import get_db
    from app.main import create_app
    from sqlalchemy.orm import Session

    application = create_app()

    def _override_get_db() -> Iterator[Session]:
        """★ 必须与真实 `get_db` 行为一致，否则测试与生产语义漂移。

        阶段六新增：提交成功后执行"提交后清理"（文件删除）与 worker 通知。
        若这里漏掉，测试会看到"提交后文件仍在"，而生产会删除——
        这种偏差会让测试失去防护价值。
        """
        from app.core.database import _discard_after_commit_cleanup, _run_after_commit_cleanup

        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            yield session
            session.commit()
            _run_after_commit_cleanup(session)
        except BaseException:
            session.rollback()
            _discard_after_commit_cleanup(session)
            raise
        finally:
            session.close()

    application.dependency_overrides[get_db] = _override_get_db

    # 把存储目录指向临时目录（上传测试会真实写文件）
    from app.core.config import settings

    original_storage = settings.DOCUMENT_STORAGE_DIR
    settings.DOCUMENT_STORAGE_DIR = tmp_path / "storage" / "documents"
    try:
        yield TestClient(application)
    finally:
        settings.DOCUMENT_STORAGE_DIR = original_storage
        application.dependency_overrides.clear()
