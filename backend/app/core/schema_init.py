"""数据库初始化（幂等建表 + 默认用户引导 + 结构自检）。

设计依据：
- `docs/architecture/03-database-design.md` §4（SQLite 初始化配置）、
  §16.2（`users` 表 P0 只有一行）、§16.4.1（默认用户常量）
- `AGENTS.md` §2.1：MVP 使用 `create_all` + 手写迁移脚本，**禁止** Alembic

★ 幂等性：
   - `create_all` 本身幂等（已存在的表不会被重建）。
   - 默认用户使用 `INSERT ... ON CONFLICT DO NOTHING` 语义
     （SQLAlchemy 的 `sqlite_insert().on_conflict_do_nothing()`），
     并发启动多个进程也不会因唯一约束失败。
   - 初始化失败**必须抛异常**，不得静默继续（否则后续所有查询都会炸）。

★ 为什么不用 `checkfirst=True` 之外的手段：
   `create_all(checkfirst=True)` 会先反射现有表再决定建哪些，
   在 SQLite 上是可靠的。但**不会**补列——字段变更必须靠手写迁移脚本，
   本模块提供 `detect_schema_drift()` 主动报告缺列，避免静默漂移。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.database import get_engine, get_session_factory
from app.core.logging import get_logger
from app.models import EXPECTED_TABLES, Base, User
from app.utils.time import utc_now_iso

logger = get_logger(__name__)


@dataclass
class SchemaReport:
    """数据库结构自检报告。

    Attributes:
        existing_tables: 实际存在的表。
        missing_tables: 期望但缺失的表。
        missing_columns: 表 → 缺失列列表。
        extra_tables: 存在但不在期望集合中的表（如预算控制表）。
    """

    existing_tables: set[str] = field(default_factory=set)
    missing_tables: set[str] = field(default_factory=set)
    missing_columns: dict[str, list[str]] = field(default_factory=dict)
    extra_tables: set[str] = field(default_factory=set)

    @property
    def ok(self) -> bool:
        """结构是否完整（无缺表、无缺列）。"""
        return not self.missing_tables and not self.missing_columns


def create_all_tables(engine: Engine | None = None) -> None:
    """创建全部表（幂等）。

    Args:
        engine: 目标 Engine；None 时用全局 Engine。

    Raises:
        RuntimeError: 建表后表数量不足（说明模型注册不完整）。
    """
    target = engine or get_engine()
    Base.metadata.create_all(bind=target, checkfirst=True)

    actual = set(inspect(target).get_table_names())
    missing = EXPECTED_TABLES - actual
    if missing:
        msg = f"建表后仍缺少 {len(missing)} 张表: {sorted(missing)}"
        raise RuntimeError(msg)
    logger.info("数据库表已就绪：%d 张业务表", len(EXPECTED_TABLES))


def ensure_default_user(session: Session) -> User:
    """确保默认本地用户存在（幂等）。

    ★ 并发安全：使用 `INSERT ... ON CONFLICT (id) DO NOTHING`，
      多个进程同时初始化不会因主键冲突失败。

    Args:
        session: 数据库会话。

    Returns:
        默认用户对象（已持久化）。

    Raises:
        RuntimeError: 用户存在但 `is_active=0`（数据异常，必须人工介入）。
    """
    now = utc_now_iso()
    statement = (
        sqlite_insert(User)
        .values(
            id=C.DEFAULT_USER_ID,
            username=C.DEFAULT_USERNAME,
            password_hash=None,
            display_name=C.DEFAULT_DISPLAY_NAME,
            is_active=1,
            created_at=now,
            updated_at=now,
            last_login_at=None,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    session.execute(statement)
    session.flush()

    user = session.scalar(select(User).where(User.id == C.DEFAULT_USER_ID))
    if user is None:
        msg = "默认用户初始化失败：写入后仍查询不到该用户"
        raise RuntimeError(msg)
    if not user.is_active:
        msg = f"默认用户 {C.DEFAULT_USER_ID} 存在但 is_active=0，拒绝继续"
        raise RuntimeError(msg)
    return user


def detect_schema_drift(engine: Engine | None = None) -> SchemaReport:
    """对比实际表结构与期望结构（只读，不修改）。

    ★ 用途：健康检查与启动自检。字段变更后若不跑迁移，
      缺列会导致运行时 `OperationalError`，本函数让问题**提前暴露**。

    Args:
        engine: 目标 Engine；None 时用全局 Engine。

    Returns:
        SchemaReport。
    """
    target = engine or get_engine()
    inspector = inspect(target)
    actual_tables = set(inspector.get_table_names())

    report = SchemaReport(
        existing_tables=actual_tables,
        missing_tables=EXPECTED_TABLES - actual_tables,
        extra_tables=actual_tables - EXPECTED_TABLES,
    )

    for table_name in sorted(EXPECTED_TABLES & actual_tables):
        model_table = Base.metadata.tables.get(table_name)
        if model_table is None:  # pragma: no cover - 注册表与元数据不一致
            continue
        expected_columns = {column.name for column in model_table.columns}
        actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
        lacking = sorted(expected_columns - actual_columns)
        if lacking:
            report.missing_columns[table_name] = lacking

    return report


def initialize_database(engine: Engine | None = None) -> SchemaReport:
    """完整初始化：建表 → 插入默认用户 → 结构自检。

    Args:
        engine: 目标 Engine；None 时用全局 Engine。

    Returns:
        SchemaReport（`ok=True` 表示结构完整）。

    Raises:
        RuntimeError: 建表失败或默认用户异常。
    """
    target = engine or get_engine()
    create_all_tables(target)

    factory = get_session_factory() if engine is None else None
    if factory is None:
        from sqlalchemy.orm import sessionmaker

        factory = sessionmaker(bind=target, autoflush=False, expire_on_commit=True)

    session = factory()
    try:
        ensure_default_user(session)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()

    report = detect_schema_drift(target)
    if not report.ok:
        logger.warning(
            "数据库结构与期望不一致：缺表 %s，缺列 %s",
            sorted(report.missing_tables),
            report.missing_columns,
        )
    else:
        logger.info("数据库结构自检通过：%d 张表齐全", len(report.existing_tables))

    return report


def table_row_counts(engine: Engine | None = None) -> dict[str, int]:
    """统计各业务表行数（供统计接口与诊断使用）。

    Args:
        engine: 目标 Engine；None 时用全局 Engine。

    Returns:
        表名 → 行数；查询失败的表被跳过（不抛异常）。
    """
    target = engine or get_engine()
    counts: dict[str, int] = {}
    with target.connect() as connection:
        for table_name in sorted(EXPECTED_TABLES):
            try:
                value: Any = connection.execute(
                    text(f'SELECT COUNT(*) FROM "{table_name}"')
                ).scalar()
                counts[table_name] = int(value or 0)
            except Exception:
                continue
    return counts


__all__ = [
    "SchemaReport",
    "create_all_tables",
    "detect_schema_drift",
    "ensure_default_user",
    "initialize_database",
    "table_row_counts",
]
