"""FastAPI 全局异常处理器。

职责：把各类异常统一转换为契约规定的错误响应结构
（`{"error": {"code", "message", "details", "request_id"}}`，见 07 §1.2）。

★ 安全约定：
   - 未捕获异常一律转为 `INTERNAL_ERROR`，**不**把堆栈返回给客户端。
   - 日志记录异常类型与 request_id，**不**记录请求体中的敏感字段。
   - 校验错误只返回字段名与原因，不回显用户输入全文（避免日志/响应注入）。

★ 状态码映射：
   - `AppError` → 其自带 `http_status`
   - `RequestValidationError`（Pydantic 校验）→ **400 VALIDATION_ERROR**
     （契约明确要求 400，而 FastAPI 默认是 422，因此必须覆盖）
   - 其余 → 500 INTERNAL_ERROR
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import constants as C
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.core.request_context import get_request_id

logger = get_logger(__name__)


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """构造统一错误响应。"""
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": get_request_id(),
            }
        },
    )


def _summarize_validation_errors(errors: list[dict[str, Any]]) -> dict[str, Any]:
    """把 Pydantic 校验错误压缩为契约要求的 details 结构。

    契约示例（07 §1.2）：
        `"details": {"field": "end_date", "reason": "end_date 必须晚于或等于 start_date"}`

    ★ 只取第一个错误作为主因（前端一次修一个），并附带完整字段列表便于排查。
      不回显用户输入的原始值（`input` 字段可能含敏感内容）。
    """
    if not errors:
        return {}
    first = errors[0]
    location = [str(part) for part in first.get("loc", []) if part not in ("body", "query", "path")]
    field = ".".join(location) if location else "request"
    return {
        "field": field,
        "reason": str(first.get("msg", "参数不合法")),
        "reason_code": "request_validation_error",
        "fields": sorted(
            {
                ".".join(
                    str(part)
                    for part in err.get("loc", [])
                    if part not in ("body", "query", "path")
                )
                for err in errors
            }
            - {""}
        ),
    }


def register_exception_handlers(app: FastAPI) -> None:
    """把全部异常处理器挂载到应用。"""

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        """业务异常 → 契约错误结构。"""
        if exc.http_status >= 500:
            logger.error(
                "业务异常 %s (%s): %s",
                exc.code,
                exc.http_status,
                exc.message,
            )
        else:
            logger.info("业务异常 %s (%s): %s", exc.code, exc.http_status, exc.message)
        return _error_response(
            status_code=exc.http_status,
            code=exc.code,
            message=exc.message,
            details=exc.details or None,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Pydantic 校验失败 → **400**（契约要求，覆盖 FastAPI 默认 422）。"""
        details = _summarize_validation_errors(list(exc.errors()))
        logger.info("参数校验失败: %s", details.get("fields"))
        return _error_response(
            status_code=400,
            code=C.ERR_VALIDATION,
            message="请求参数校验失败",
            details=details or None,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        """框架层 HTTPException → 契约错误结构。

        ★ 保留原始状态码；错误码按状态码映射到契约枚举，
          避免出现契约外的 `code`。

        ★ 阶段六收尾修复（路由不存在 ≠ 资源不存在）：
          原实现把所有 404 一律映射为 `DOCUMENT_NOT_FOUND`，
          导致**路由不存在**（例如阶段七才实现的
          `GET /documents/{id}/citations`）也返回业务错误码。
          前端 `isCitationsEndpointUnavailable()` 依赖"裸 404 / 无业务信封"
          来判断"接口尚未接入"，因此永远无法命中，
          用户看到的是误导性的"引用记录加载失败 · DOCUMENT_NOT_FOUND"，
          而不是应有的"引用记录功能尚未接入"。

          现在：Starlette 在**路由匹配失败**时抛出的 404 没有 `detail`
          （或 detail 为默认的 "Not Found"），此类归为 `ENDPOINT_NOT_FOUND`；
          业务层显式抛出的 404（带自定义 detail）仍归为 `DOCUMENT_NOT_FOUND`。
        """
        is_route_missing = exc.status_code == 404 and (
            exc.detail in (None, "Not Found") or exc.detail == "Not Found"
        )
        mapping = {
            400: C.ERR_VALIDATION,
            401: C.ERR_UNAUTHORIZED,
            403: C.ERR_FORBIDDEN,
            404: C.ERR_DOCUMENT_NOT_FOUND,
            405: C.ERR_VALIDATION,
            409: C.ERR_TASK_CONFLICT,
            413: C.ERR_FILE_TOO_LARGE,
            415: C.ERR_UNSUPPORTED_FORMAT,
            429: C.ERR_RATE_LIMITED,
            503: C.ERR_VECTOR_STORE,
        }
        code = mapping.get(exc.status_code, C.ERR_INTERNAL)
        if is_route_missing:
            code = C.ERR_ENDPOINT_NOT_FOUND
        message = exc.detail if isinstance(exc.detail, str) else "请求无法处理"
        return _error_response(status_code=exc.status_code, code=code, message=message)

    @app.exception_handler(Exception)
    async def _handle_unexpected(_request: Request, exc: Exception) -> JSONResponse:
        """未捕获异常 → 500，且**不**泄露堆栈。"""
        logger.exception(
            "未捕获异常（request_id=%s）: %s",
            get_request_id(),
            type(exc).__name__,
        )
        return _error_response(
            status_code=500,
            code=C.ERR_INTERNAL,
            message="服务内部错误，请稍后重试",
        )


__all__ = ["register_exception_handlers"]
