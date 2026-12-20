"""时间工具：统一 UTC ISO 8601 字符串。

设计约定（见 docs/architecture/03-database-design.md §3 通用约定）：
- 所有 `*_at` 字段为 TEXT，存 UTC ISO 8601 字符串，**带 `Z` 后缀**。
- 数据库层不做时区转换，由本模块统一产出。

★ 不使用已废弃的 `datetime.utcnow()`（Python 3.12 起产生 DeprecationWarning，
   且返回 naive datetime，容易误当本地时间处理）。
"""

from __future__ import annotations

from datetime import UTC, datetime

# 数据库 `*_at` 列长度上限（ISO 8601 带 Z 共 20 字符，留余量）
TIMESTAMP_MAX_LENGTH = 32


def utc_now() -> datetime:
    """当前 UTC 时间（aware datetime）。"""
    return datetime.now(UTC)


def to_iso_z(moment: datetime) -> str:
    """把 datetime 转为 `YYYY-MM-DDTHH:MM:SSZ` 形式。

    Args:
        moment: 任意 datetime。naive 值按 UTC 解释（不猜测本地时区）。

    Returns:
        秒级精度、带 `Z` 后缀的 UTC ISO 字符串。
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def utc_now_iso() -> str:
    """当前 UTC 时间的 ISO 字符串（带 `Z`）。"""
    return to_iso_z(utc_now())


def parse_iso(value: str) -> datetime:
    """解析 ISO 8601 字符串为 aware datetime。

    兼容 `Z` 后缀与 `+00:00` 两种写法。

    Args:
        value: ISO 8601 字符串。

    Returns:
        aware datetime（UTC）。

    Raises:
        ValueError: 字符串不符合 ISO 8601。
    """
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


__all__ = ["TIMESTAMP_MAX_LENGTH", "parse_iso", "to_iso_z", "utc_now", "utc_now_iso"]
