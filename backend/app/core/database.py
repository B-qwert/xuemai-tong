"""SQLAlchemy 2 数据库基础设施。

设计依据 `docs/architecture/03-database-design.md`：
- §4 SQLite 初始化配置（WAL / foreign_keys / synchronous / busy_timeout / cache_size）
- §4 SQLAlchemy 2.0 声明式模型约定
- §9.6 启动自检（残留任务恢复）
- §16 多用户预留（`users` 表 + 各表 `user_id`）

★ 关键设计决策（均有实际验证，见 docs/ai-records/stage-06-leader-backend-summary.md）：

1. **外键必须逐连接开启**。SQLite 的 `PRAGMA foreign_keys` 是**连接级**开关，
   默认 OFF。仅在 engine 上执行一次是不够的——连接池里每个新连接都要开。
   因此通过 `connect` 事件为每条 DBAPI 连接设置。

2. **WAL 需要能力探测**。WAL 依赖文件系统共享内存与锁语义。网络盘（SMB/NFS）
   或部分只读介质上 `PRAGMA journal_mode=WAL` 会失败或返回其他模式。
   本模块**执行后读回实际模式**，不假设设置成功；失败时降级为 `delete` 并记 WARNING。

3. **不使用 `expire_on_commit=False`**。请求结束后 session 关闭，若对象仍被
   序列化会读到过期数据。本模块保持 SQLAlchemy 默认（提交后过期），
   需要返回的对象在 service 层显式 `refresh` 或重新查询。

4. **测试隔离**：`create_engine_for_url()` 允许测试传入临时文件或 `sqlite://` 内存库，
   不触碰 `settings.SQLITE_PATH`。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# SQLite PRAGMA 基线（03 §4）
# ---------------------------------------------------------------------------

#: 期望的 journal_mode。WAL 提升并发读性能，但需能力探测。
WAL_MODE = "WAL"
#: WAL 不可用时的回退模式（SQLite 默认）
FALLBACK_JOURNAL_MODE = "DELETE"
#: 忙等超时（毫秒）。5 s 与 03 §4 一致。
BUSY_TIMEOUT_MS = 5000
#: 页缓存大小（负数表示 KiB），约 20 MB
CACHE_SIZE_KIB = -20000
#: 同步级别
SYNCHRONOUS = "NORMAL"

# 是否已对当前 engine 记录过 journal_mode 探测结果（避免重复刷日志）
_probed_engines: set[int] = set()


def _apply_sqlite_pragmas(engine: Engine) -> None:
    """为每条新建 DBAPI 连接设置 SQLite PRAGMA。

    ★ 必须逐连接设置：`foreign_keys` 是连接级开关，默认 OFF。
      若只在初始化时设置一次，连接池中其他连接仍处于外键关闭状态，
      外键约束将形同虚设（会导致跨用户错误关联无法被数据库拦截）。
    """

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection: Any, _connection_record: Any) -> None:
        # 只对 SQLite 生效（本函数仅在 SQLite URL 下被调用）
        if not isinstance(dbapi_connection, sqlite3.Connection):
            return
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            cursor.execute(f"PRAGMA synchronous = {SYNCHRONOUS}")
            cursor.execute(f"PRAGMA cache_size = {CACHE_SIZE_KIB}")
        finally:
            cursor.close()

    @event.listens_for(engine, "connect")
    def _on_connect_wal(dbapi_connection: Any, _connection_record: Any) -> None:
        """尝试开启 WAL，并读回实际模式。

        ★ 能力边界：`journal_mode` 是**数据库文件级**设置（持久化在文件头），
          但只能在连接上设置。若文件系统不支持共享内存（网络盘），
          SQLite 会返回非 WAL 的模式而不报错——因此必须**读回校验**。

        ★ 内存库（`sqlite://`）的 journal_mode 只能是 MEMORY，这是正常行为，
          不产生告警（测试大量使用内存库，否则日志会被刷满）。
        """
        if not isinstance(dbapi_connection, sqlite3.Connection):
            return
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f"PRAGMA journal_mode = {WAL_MODE}")
            row = cursor.fetchone()
            actual = (row[0] if row else "").upper()
            if actual != WAL_MODE and actual != "MEMORY":
                logger.warning(
                    "SQLite 无法启用 WAL（实际 journal_mode=%s），已降级运行。"
                    "并发写性能会下降，功能不受影响。",
                    actual or "unknown",
                )
        except sqlite3.Error as exc:  # pragma: no cover - 依赖具体文件系统
            logger.warning("设置 journal_mode 失败（%s），使用 SQLite 默认模式", type(exc).__name__)
        finally:
            cursor.close()


def build_engine(url: str, *, echo: bool | None = None) -> Engine:
    """按 URL 创建 SQLAlchemy Engine（SQLite 专用配置）。

    Args:
        url: SQLAlchemy 连接串。支持 `sqlite:///abs/path.db` 与 `sqlite://`（内存）。
        echo: 是否打印 SQL；None 时取 `settings.DEBUG`。

    Returns:
        已挂载 PRAGMA 事件的 Engine。

    Raises:
        ValueError: URL 不是 SQLite。
    """
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite"):
        msg = f"本项目仅支持 SQLite，收到 drivername={parsed.drivername!r}"
        raise ValueError(msg)

    is_memory = parsed.database in (None, "", ":memory:")
    connect_args: dict[str, Any] = {
        # FastAPI 的依赖注入可能在不同线程使用同一连接，SQLAlchemy 需要此开关
        "check_same_thread": False,
        # 避免连接被永久占用（秒）；与 busy_timeout 配合
        "timeout": BUSY_TIMEOUT_MS / 1000,
    }

    engine = create_engine(
        url,
        echo=settings.DEBUG if echo is None else echo,
        future=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )

    if is_memory:
        # ★ 内存库必须用 StaticPool：否则每个连接各自一个空库，
        #   建表与查询会落在不同连接上，测试随机失败。
        from sqlalchemy.pool import StaticPool

        engine = create_engine(
            url,
            echo=settings.DEBUG if echo is None else echo,
            future=True,
            connect_args=connect_args,
            poolclass=StaticPool,
        )

    _apply_sqlite_pragmas(engine)
    return engine


def ensure_parent_dir(url: str) -> None:
    """确保 SQLite 文件所在目录存在（幂等）。"""
    parsed = make_url(url)
    if not parsed.database or parsed.database == ":memory:":
        return
    path = Path(parsed.database)
    if not path.is_absolute():
        return
    path.parent.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# 全局 engine / session factory（应用运行时）
# ---------------------------------------------------------------------------

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """获取全局 Engine（懒创建，幂等）。"""
    global _engine
    if _engine is None:
        url = settings.database_url
        ensure_parent_dir(url)
        _engine = build_engine(url)
        logger.info("SQLite Engine 已创建: %s", _safe_url(url))
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """获取全局 Session 工厂（懒创建，幂等）。"""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=True,
            class_=Session,
        )
    return _session_factory


def _safe_url(url: str) -> str:
    """返回可安全写入日志的 URL（不含凭据）。

    SQLite 本地路径不是敏感信息，但统一走白名单拼接，避免未来换库时泄露密码。
    """
    parsed = make_url(url)
    return f"{parsed.drivername}://{parsed.database or ':memory:'}"


def reset_engine() -> None:
    """释放并重置全局 Engine / Session 工厂（测试与配置变更时使用）。"""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    _probed_engines.clear()


@contextmanager
def session_scope() -> Iterator[Session]:
    """非请求上下文（脚本 / 启动自检 / 后台任务）的事务会话。

    语义：
    - 正常退出 → `commit()`
    - 任意异常 → `rollback()` 后重新抛出
    - 始终 `close()`

    ★ 不要用 `with Session() as s` 代替：那不会自动提交，容易漏 commit。

    ★ 阶段六：提交成功后会执行**提交后文件清理**（见 `deferred_cleanup`）。
    """
    session = get_session_factory()()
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


def _run_after_commit_cleanup(session: Session) -> None:
    """执行提交后动作（★ 绝不抛异常，避免影响已成功的业务）。

    顺序很重要：
      1. 先做文件清理（可能删文件）
      2. 再通知 worker（可能有新任务）

    ★ 为什么在这里通知 worker 而不是在路由里：
      路由返回时事务**尚未提交**（`get_db` 在 yield 之后才 commit）。
      若在路由里通知，worker 可能读不到刚插入的任务（未提交不可见），
      或者读到后在路由 commit 失败时执行了本不该存在的任务。
      在 commit 之后通知是唯一正确的时机。
    """
    from app.core.logging import get_logger

    # 1. 提交后文件清理
    from app.services.deferred_cleanup import run_pending_cleanup

    try:
        run_pending_cleanup(session)
    except Exception:  # pragma: no cover - 防御性兜底
        get_logger(__name__).exception("提交后清理执行失败（不影响业务）")
    # Vector cleanup is best-effort after the SQLite commit. Eligibility never
    # relies on this succeeding (SQLite is checked on every retrieval).
    from app.services.document_service import flush_vector_cleanup

    try:
        flush_vector_cleanup(session)
    except Exception:  # pragma: no cover
        get_logger(__name__).exception("提交后向量清理执行失败（不影响业务）")

    # 2. 唤醒任务执行器（任务仍是 queued 时也能被轮询捡起，通知失败不影响正确性）
    from app.services.task_worker import notify_worker

    try:
        notify_worker()
    except Exception:  # pragma: no cover - 防御性兜底
        get_logger(__name__).exception("唤醒任务执行器失败（任务仍为 queued）")


def _discard_after_commit_cleanup(session: Session) -> None:
    """回滚时丢弃待清理登记（文件因此保留）。"""
    import contextlib

    from app.services.deferred_cleanup import discard_pending
    from app.services.document_service import _discard_vector_cleanup

    with contextlib.suppress(Exception):
        discard_pending(session)
    with contextlib.suppress(Exception):
        _discard_vector_cleanup(session)


def get_db() -> Iterator[Session]:
    """FastAPI 请求级数据库会话依赖。

    ★ 事务边界（与 03 §9.3 一致）：
      - 路由正常返回 → 提交
      - 抛出任何异常（含 `AppError`）→ 回滚
      - 无论成败 → 关闭

    业务代码不应自行 `commit()`；需要中间提交（如长事务分段）时用
    `session_scope()` 或显式 `session.commit()` 并自行承担回滚语义。

    ★ 阶段六文件删除安全：提交**成功后**才执行登记的物理文件清理。
      提交失败 → 回滚 → 文件从未被删（数据完整）。
      详见 `app/services/deferred_cleanup.py`。
    """
    session = get_session_factory()()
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


__all__ = [
    "BUSY_TIMEOUT_MS",
    "FALLBACK_JOURNAL_MODE",
    "WAL_MODE",
    "build_engine",
    "ensure_parent_dir",
    "get_db",
    "get_engine",
    "get_session_factory",
    "reset_engine",
    "session_scope",
]
