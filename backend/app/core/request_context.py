"""请求上下文：request_id 的生成、传递与读取。

契约要求（07 §1.6）：
- 所有响应头包含 `X-Request-ID`（客户端提供则沿用）与 `X-Process-Time-Ms`。
- 错误体中的 `request_id` 与此一致，便于日志关联。

实现方式：`contextvars`，在中间件中设置，异常处理器与日志读取。
★ 不依赖全局可变状态，asyncio 并发安全。
"""

from __future__ import annotations

import re
import time
import uuid
from contextvars import ContextVar

from app.core.logging import get_logger

logger = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
PROCESS_TIME_HEADER = "X-Process-Time-Ms"

# 客户端提供的 request_id 只接受安全字符，且长度受限，避免日志注入
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")

_request_id_ctx: ContextVar[str | None] = ContextVar("xuemai_request_id", default=None)
_started_at_ctx: ContextVar[float | None] = ContextVar("xuemai_request_started", default=None)


def new_request_id() -> str:
    """生成服务端 request_id（`req_` + 32 位十六进制）。"""
    return f"req_{uuid.uuid4().hex}"


def sanitize_request_id(raw: str | None) -> str:
    """校验客户端提供的 request_id，非法时回退为服务端生成值。

    Args:
        raw: 客户端传入的 `X-Request-ID` 头。

    Returns:
        合法的 request_id。
    """
    if raw is None:
        return new_request_id()
    candidate = raw.strip()
    if not candidate or not _REQUEST_ID_PATTERN.match(candidate):
        return new_request_id()
    return candidate


def set_request_context(request_id: str) -> None:
    """在当前上下文写入 request_id 与起始时间。"""
    _request_id_ctx.set(request_id)
    _started_at_ctx.set(time.perf_counter())


def get_request_id() -> str:
    """读取当前 request_id；不在请求上下文时返回 `req_unknown`。"""
    return _request_id_ctx.get() or "req_unknown"


def get_elapsed_ms() -> int | None:
    """读取当前请求已耗时（毫秒）；不在请求上下文时返回 None。"""
    started = _started_at_ctx.get()
    if started is None:
        return None
    return int((time.perf_counter() - started) * 1000)


__all__ = [
    "PROCESS_TIME_HEADER",
    "REQUEST_ID_HEADER",
    "get_elapsed_ms",
    "get_request_id",
    "new_request_id",
    "sanitize_request_id",
    "set_request_context",
]
