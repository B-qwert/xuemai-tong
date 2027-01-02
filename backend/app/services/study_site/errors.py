"""学习网页相关的业务异常（统一继承 AppError，使用契约错误码与中文提示）。"""

from __future__ import annotations

from app.core import constants as C
from app.core.exceptions import (
    AppError,
    ConflictError,
    NotFoundError,
    ParseError,
    ServiceUnavailableError,
)


class StudySiteNotFoundError(NotFoundError):
    """学习网页不存在、不属于当前用户，或其资料已删除。"""

    code = C.ERR_STUDY_SITE_NOT_FOUND
    default_message = "学习网页不存在或已不可用"


class StudySiteNotReadyError(ConflictError):
    """当前资料尚无 ready 版本（或导入资料没有原始文档可重生成）。"""

    code = C.ERR_STUDY_SITE_NOT_READY
    default_message = "当前资料尚未解析就绪，暂时不能生成学习网页"


class StudySiteSourceEmptyError(ParseError):
    """无法从源文件中提取到有效文字（含扫描件）。"""

    code = C.ERR_STUDY_SITE_SOURCE_EMPTY
    default_message = "未检测到可提取的文字（可能是扫描件），本期不支持 OCR，无法生成学习网页"


class StudySiteGenerationError(AppError):
    """模型调用或生成结果校验失败（不产生半成品页面）。"""

    code = C.ERR_STUDY_SITE_GENERATION_FAILED
    http_status = 502
    default_message = "学习网页生成失败，请稍后重试"


class StudySiteBudgetExceededError(AppError):
    """本次生成允许的模型预算已耗尽。"""

    code = C.ERR_STUDY_SITE_BUDGET_EXCEEDED
    http_status = 429
    default_message = "学习网页生成的模型调用预算不足，未生成新页面"


class StudySiteUnavailableError(ServiceUnavailableError):
    """未配置 DeepSeek Key 或未开启真实调用授权门禁。"""

    code = C.ERR_LLM_UNAVAILABLE
    default_message = (
        "真实模型调用未授权或未配置 DeepSeek Key，无法生成学习网页；"
        "请配置 DEEPSEEK_API_KEY 并设置 XUEMAI_ALLOW_PAID_VERIFICATION=1 后重启服务"
    )


class StudyPackageError(AppError):
    """学习包无效（损坏、非 ZIP、缺少 manifest、哈希/schema 不符）。"""

    code = C.ERR_STUDY_PACKAGE_INVALID
    http_status = 422
    default_message = "学习包无效，请确认文件完整且来自“导出学习包 ZIP”"


class StudyPackageUnsupportedError(StudyPackageError):
    """未知的学习包/流水线版本，或本期不支持的视频包。"""

    code = C.ERR_STUDY_PACKAGE_UNSUPPORTED
    default_message = "该学习包版本不受支持"


class StudyPackageUnsafeError(StudyPackageError):
    """路径穿越、符号链接、加密条目或不允许的文件。"""

    code = C.ERR_STUDY_PACKAGE_UNSAFE
    default_message = "学习包包含不安全或不支持的文件，已拒绝导入"


class StudyPackageTooLargeError(AppError):
    """学习包或其中条目超过大小上限。"""

    code = C.ERR_STUDY_PACKAGE_TOO_LARGE
    http_status = 413
    default_message = "学习包超过大小上限，已拒绝导入"


__all__ = [
    "StudyPackageError",
    "StudyPackageTooLargeError",
    "StudyPackageUnsafeError",
    "StudyPackageUnsupportedError",
    "StudySiteBudgetExceededError",
    "StudySiteGenerationError",
    "StudySiteNotFoundError",
    "StudySiteNotReadyError",
    "StudySiteSourceEmptyError",
    "StudySiteUnavailableError",
]
