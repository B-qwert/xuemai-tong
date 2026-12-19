"""日志配置。

要求：
1. 统一格式，含时间、级别、模块、消息。
2. 支持控制台 + 文件双输出（文件可选）。
3. 自动脱敏：不得输出 API Key、Authorization 头。
4. 不依赖当前工作目录。
"""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from pathlib import Path

from app.core.config import settings

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# 需要脱敏的模式：sk- 开头的密钥、Bearer token
_SECRET_PATTERNS = [
    (re.compile(r"(sk-[A-Za-z0-9_\-]{8})[A-Za-z0-9_\-]+"), r"\1***REDACTED***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1***REDACTED***"),
    (re.compile(r'("?api[_-]?key"?\s*[:=]\s*"?)[^"\s,}]+', re.IGNORECASE), r"\1***REDACTED***"),
]


class SecretRedactingFilter(logging.Filter):
    """日志脱敏过滤器：替换消息中的密钥片段。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        redacted = message
        for pattern, replacement in _SECRET_PATTERNS:
            redacted = pattern.sub(replacement, redacted)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def setup_logging(log_dir: Path | None = None, *, to_file: bool = False) -> None:
    """初始化根日志配置。

    Args:
        log_dir: 日志目录，默认取配置中的 LOG_DIR。
        to_file: 是否同时写入文件。默认关闭，避免测试污染工作区。
    """
    level = getattr(logging, settings.LOG_LEVEL, logging.INFO)
    root = logging.getLogger()

    # 幂等：重复调用时先清空已有 handler
    for handler in list(root.handlers):
        root.removeHandler(handler)

    root.setLevel(level)
    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)
    redactor = SecretRedactingFilter()

    console = logging.StreamHandler(stream=sys.stdout)
    console.setFormatter(formatter)
    console.addFilter(redactor)
    root.addHandler(console)

    if to_file:
        target_dir = log_dir or settings.LOG_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            filename=target_dir / "backend.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redactor)
        root.addHandler(file_handler)

    # 降低第三方库噪声
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """获取模块级 logger。"""
    return logging.getLogger(name)
