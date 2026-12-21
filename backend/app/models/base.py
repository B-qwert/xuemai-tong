"""ORM 基类与通用列/约束约定。

设计依据 `docs/architecture/03-database-design.md` §3 通用约定与 §4：

| 项 | 约定 |
| --- | --- |
| 主键 | `TEXT PRIMARY KEY`，UUID v4 字符串（36 字符） |
| 时间 | `TEXT`，UTC ISO 8601 带 `Z` |
| 布尔 | `INTEGER` 0/1 |
| 关系 | 显式 `lazy=`（禁止隐式 N+1） |

★ 为什么时间用 TEXT 而不是 DATETIME：
   SQLite 没有原生日期类型；TEXT + ISO 8601 保证字典序等于时间序，
   且跨工具（sqlite3 CLI、Chroma metadata）可读。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import DeclarativeBase, mapped_column

from app.utils.ids import new_uuid
from app.utils.time import TIMESTAMP_MAX_LENGTH, utc_now_iso

# 常用列长度（集中定义，避免各处魔法数字）
LEN_ID = 36  # UUID v4
LEN_ISO = TIMESTAMP_MAX_LENGTH  # ISO 8601 时间
LEN_NAME = 100  # 学期名 / 课程名 / 文档标题上限
LEN_SHORT = 50  # 课程代码 / 教师
LEN_MEDIUM = 200  # 文件名 / 标题
LEN_NOTE = 500  # 备注
LEN_LONG = 1000  # 描述
LEN_HASH = 64  # sha256 十六进制
LEN_ULID_ID = 40  # 前缀 + ULID 的余量


class Base(DeclarativeBase):
    """所有 ORM 模型的声明式基类。"""

    def to_dict(self) -> dict[str, Any]:
        """把模型实例转为字典（仅列字段，不含关系）。"""
        return {column.name: getattr(self, column.name) for column in self.__table__.columns}

    def __repr__(self) -> str:
        """调试表示：只显示主键，避免日志里打印长文本。"""
        identifier = getattr(self, "id", None) or getattr(self, "key", None)
        return f"<{type(self).__name__} {identifier!r}>"


def uuid_pk() -> Any:
    """UUID v4 主键列（`TEXT(36)`）。"""
    return mapped_column(String(LEN_ID), primary_key=True, default=new_uuid)


def iso_now_column(*, onupdate: bool = False) -> Any:
    """UTC ISO 8601 时间列（默认当前时间）。

    Args:
        onupdate: 是否在 UPDATE 时自动刷新。

    Returns:
        映射列。
    """
    return mapped_column(
        String(LEN_ISO),
        nullable=False,
        default=utc_now_iso,
        onupdate=utc_now_iso if onupdate else None,
    )


def iso_nullable_column() -> Any:
    """可空 ISO 时间列。"""
    return mapped_column(String(LEN_ISO), nullable=True)


def bool_int_column(*, default: bool = False) -> Any:
    """布尔列（SQLite 用 INTEGER 0/1），带 CHECK 约束由调用方补充。"""
    return mapped_column(
        Integer,
        nullable=False,
        default=1 if default else 0,
        server_default="1" if default else "0",
    )


def bool_check(name: str, column: str) -> CheckConstraint:
    """生成 `CHECK(col IN (0,1))` 约束。"""
    return CheckConstraint(f"{column} IN (0, 1)", name=name)


def enum_check(name: str, column: str, values: tuple[str, ...]) -> CheckConstraint:
    """生成枚举 `CHECK(col IN (...))` 约束。

    Args:
        name: 约束名。
        column: 列名。
        values: 允许的取值。

    Returns:
        CheckConstraint。
    """
    joined = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({joined})", name=name)


def date_text_column() -> Any:
    """日期列（`TEXT(10)`，`YYYY-MM-DD`）。"""
    return mapped_column(String(10), nullable=True)


def format_date(value: date | str | None) -> str | None:
    """把 date 或字符串规范为 `YYYY-MM-DD`。"""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    return value


__all__ = [
    "LEN_HASH",
    "LEN_ID",
    "LEN_ISO",
    "LEN_LONG",
    "LEN_MEDIUM",
    "LEN_NAME",
    "LEN_NOTE",
    "LEN_SHORT",
    "LEN_ULID_ID",
    "Base",
    "bool_check",
    "bool_int_column",
    "date_text_column",
    "enum_check",
    "format_date",
    "iso_now_column",
    "iso_nullable_column",
    "uuid_pk",
]
