"""HTTP 中间件：request_id 注入与耗时统计。

契约要求（07 §1.6）：
- 所有响应头包含 `X-Request-ID`（客户端提供则沿用）。
- 所有响应头包含 `X-Process-Time-Ms`。

★ 实现方式：纯 ASGI 中间件（不用 `BaseHTTPMiddleware`）。
  原因：`BaseHTTPMiddleware` 会包装 response body 流，在 SSE（`/chat/stream`）场景下
  可能引入额外缓冲，破坏逐字流式效果。纯 ASGI 中间件只处理 header，不碰 body。
"""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import get_logger
from app.core.request_context import (
    PROCESS_TIME_HEADER,
    REQUEST_ID_HEADER,
    get_elapsed_ms,
    sanitize_request_id,
    set_request_context,
)

logger = get_logger(__name__)


class RequestContextMiddleware:
    """为每个 HTTP 请求设置 request_id 上下文并回写响应头。"""

    def __init__(self, app: ASGIApp) -> None:
        """保存下游应用。

        Args:
            app: 下游 ASGI 应用。
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """ASGI 入口。"""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        raw_request_id = headers.get(REQUEST_ID_HEADER.lower().encode("latin-1"))
        provided = raw_request_id.decode("latin-1") if raw_request_id else None
        request_id = sanitize_request_id(provided)
        set_request_context(request_id)

        async def _send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers[REQUEST_ID_HEADER] = request_id
                elapsed = get_elapsed_ms()
                if elapsed is not None:
                    response_headers[PROCESS_TIME_HEADER] = str(elapsed)
            await send(message)

        await self.app(scope, receive, _send_with_headers)


__all__ = ["RequestContextMiddleware"]
