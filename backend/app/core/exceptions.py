"""业务异常与统一错误结构。

设计依据：
- `docs/architecture/10-development-standards.md` §8.5：业务异常统一继承 `AppError`，
  携带 `code` / `http_status` / `details`；全局异常处理器转换为统一错误结构。
- `docs/architecture/07-api-contract.md` §1.2 / §1.5：错误体形如
  `{"error": {"code", "message", "details", "request_id"}}`。

★ 能力边界（如实说明）：
   - `message` 面向用户，必须已脱敏：**不得**包含文件系统路径、密钥、SQL 片段。
   - `details` 只放可用于前端展示与排障的**非敏感**结构化字段（如 ID、计数）。
   - 未捕获异常一律转为 `INTERNAL_ERROR`，**不**把堆栈返回给客户端。
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from app.core import constants as C


class AppError(Exception):
    """所有业务异常的基类。

    Attributes:
        code: 稳定错误码（见 07 §1.5），前端据此分支处理。
        message: 面向用户的错误描述（已脱敏）。
        http_status: 对应 HTTP 状态码。
        details: 结构化补充信息（非敏感）。
    """

    code: str = C.ERR_INTERNAL
    http_status: int = HTTPStatus.INTERNAL_SERVER_ERROR
    default_message: str = "服务内部错误，请稍后重试"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        code: str | None = None,
        http_status: int | None = None,
    ) -> None:
        """构造异常。

        Args:
            message: 覆盖默认用户可见文案。
            details: 结构化补充信息。
            code: 覆盖类级错误码（少用，仅在同异常类承载多码时）。
            http_status: 覆盖类级 HTTP 状态码。
        """
        self.message = message or self.default_message
        self.details: dict[str, Any] = details or {}
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        super().__init__(self.message)

    def to_payload(self, request_id: str) -> dict[str, Any]:
        """转换为契约规定的错误响应体。"""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details or None,
                "request_id": request_id,
            }
        }


# ---------------------------------------------------------------------------
# 400 / 422 参数类
# ---------------------------------------------------------------------------


class ValidationFailedError(AppError):
    """请求参数校验失败（`400 VALIDATION_ERROR`）。"""

    code = C.ERR_VALIDATION
    http_status = HTTPStatus.BAD_REQUEST
    default_message = "请求参数校验失败"


class InvalidQueryError(AppError):
    """查询参数非法（`400 INVALID_QUERY`），如日期区间倒置。"""

    code = C.ERR_INVALID_QUERY
    http_status = HTTPStatus.BAD_REQUEST
    default_message = "查询参数非法"


# ---------------------------------------------------------------------------
# 404 资源不存在
# ---------------------------------------------------------------------------


class NotFoundError(AppError):
    """资源不存在基类。

    ★ 安全约定（03 §16.6）：跨用户访问**一律返回 404**，不返回 403，
      避免泄露资源存在性。
    """

    http_status = HTTPStatus.NOT_FOUND
    default_message = "资源不存在"


class SemesterNotFoundError(NotFoundError):
    """学期不存在。"""

    code = C.ERR_SEMESTER_NOT_FOUND
    default_message = "学期不存在"


class CourseNotFoundError(NotFoundError):
    """课程不存在。"""

    code = C.ERR_COURSE_NOT_FOUND
    default_message = "课程不存在"


class DocumentNotFoundError(NotFoundError):
    """文档不存在（含已删除、非本用户）。"""

    code = C.ERR_DOCUMENT_NOT_FOUND
    default_message = "文档不存在"


class VersionNotFoundError(NotFoundError):
    """文档版本不存在。"""

    code = C.ERR_VERSION_NOT_FOUND
    default_message = "版本不存在"


class TaskNotFoundError(NotFoundError):
    """处理任务不存在。"""

    code = C.ERR_TASK_NOT_FOUND
    default_message = "任务不存在"


class FileMissingError(AppError):
    """数据库有记录但原始文件缺失（`410 FILE_MISSING`）。"""

    code = C.ERR_FILE_MISSING
    http_status = HTTPStatus.GONE
    default_message = "原始文件已丢失，无法预览或下载"


# ---------------------------------------------------------------------------
# 409 冲突
# ---------------------------------------------------------------------------


class ConflictError(AppError):
    """资源冲突基类。"""

    http_status = HTTPStatus.CONFLICT
    default_message = "资源冲突"


class SemesterNameExistsError(ConflictError):
    """学期名称已存在。"""

    code = C.ERR_SEMESTER_NAME_EXISTS
    default_message = "同学年下已存在同名学期"


class CourseNameExistsError(ConflictError):
    """同学期下课程名重复。"""

    code = C.ERR_COURSE_NAME_EXISTS
    default_message = "该学期下已存在同名课程"


class SemesterHasCoursesError(ConflictError):
    """学期下仍有课程，无法删除。"""

    code = C.ERR_SEMESTER_HAS_COURSES
    default_message = "该学期下仍有课程，请先删除课程"


class CourseHasDocumentsError(ConflictError):
    """课程下仍有未删除文档，无法删除。"""

    code = C.ERR_COURSE_HAS_DOCUMENTS
    default_message = "该课程下仍有文档，请先删除文档"


class DuplicateFileError(ConflictError):
    """文件内容已存在（哈希命中）。"""

    code = C.ERR_DUPLICATE_FILE
    default_message = "该文件内容已存在于文档库中"


class TaskConflictError(ConflictError):
    """任务状态冲突（如已有进行中的任务、非法状态转换）。"""

    code = C.ERR_TASK_CONFLICT
    default_message = "任务状态冲突，操作被拒绝"


# ---------------------------------------------------------------------------
# 413 / 415 上传限制
# ---------------------------------------------------------------------------


class FileTooLargeError(AppError):
    """文件超过大小限制。"""

    code = C.ERR_FILE_TOO_LARGE
    http_status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    default_message = "文件大小超过限制"


class UnsupportedFormatError(AppError):
    """不支持的文件格式。"""

    code = C.ERR_UNSUPPORTED_FORMAT
    http_status = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    default_message = "仅支持 pdf、docx、md、txt 格式"


class EmptyFileError(AppError):
    """空文件（`400 FILE_EMPTY`）。"""

    code = C.ERR_FILE_EMPTY
    http_status = HTTPStatus.BAD_REQUEST
    default_message = "文件内容为空"


# ---------------------------------------------------------------------------
# 422 解析类
# ---------------------------------------------------------------------------


class ParseError(AppError):
    """文档解析失败基类。"""

    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    default_message = "文档解析失败"


class EncryptedDocumentError(ParseError):
    """PDF 已加密。"""

    code = C.ERR_PARSE_ENCRYPTED
    default_message = "该 PDF 已加密，无法解析"


class NoTextLayerError(ParseError):
    """PDF 无文本层（疑似扫描件）。"""

    code = C.ERR_PARSE_NO_TEXT_LAYER
    default_message = "该 PDF 无文本层，疑似扫描件（暂不支持 OCR）"


class EncodingError(ParseError):
    """文本编码无法识别。"""

    code = C.ERR_PARSE_ENCODING_ERROR
    default_message = "文本编码无法识别"


# ---------------------------------------------------------------------------
# 503 依赖不可用
# ---------------------------------------------------------------------------


class ServiceUnavailableError(AppError):
    """依赖服务不可用基类。"""

    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    default_message = "依赖服务暂时不可用"


class EmbeddingUnavailableError(ServiceUnavailableError):
    """本地向量模型未就绪。"""

    code = C.ERR_EMBEDDING_UNAVAILABLE
    default_message = "本地向量模型尚未加载完成，请稍后重试"


class VectorStoreError(ServiceUnavailableError):
    """向量库异常。"""

    code = C.ERR_VECTOR_STORE
    default_message = "向量库暂时不可用"


class NotImplementedFeatureError(AppError):
    """功能尚未实现（阶段六占位，返回 501 而不是假装成功）。

    ★ 使用场景：接口已进契约但本轮不实现时，**明确返回未实现**，
      不得返回伪造数据。
    """

    code = C.ERR_NOT_IMPLEMENTED
    http_status = HTTPStatus.NOT_IMPLEMENTED
    default_message = "该功能尚未实现"


__all__ = [
    "AppError",
    "ConflictError",
    "CourseHasDocumentsError",
    "CourseNameExistsError",
    "CourseNotFoundError",
    "DocumentNotFoundError",
    "DuplicateFileError",
    "EmbeddingUnavailableError",
    "EmptyFileError",
    "EncodingError",
    "EncryptedDocumentError",
    "FileMissingError",
    "FileTooLargeError",
    "InvalidQueryError",
    "NoTextLayerError",
    "NotFoundError",
    "NotImplementedFeatureError",
    "ParseError",
    "SemesterHasCoursesError",
    "SemesterNameExistsError",
    "SemesterNotFoundError",
    "ServiceUnavailableError",
    "TaskConflictError",
    "TaskNotFoundError",
    "UnsupportedFormatError",
    "ValidationFailedError",
    "VectorStoreError",
    "VersionNotFoundError",
]
