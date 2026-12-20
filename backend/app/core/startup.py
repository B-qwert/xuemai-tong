"""应用启动自检与关闭清理。

对应 `docs/architecture/03-database-design.md` §9.6（重启恢复）。

★ 顺序很重要：
   1. 建表 + 默认用户（必须最先，否则后续查询全炸）
   2. 结构自检（缺列要提前暴露）
   3. 重启恢复（把僵尸任务标记 failed 并清理残留）
   4. 清理上传临时目录

★ 失败策略：
   - 数据库初始化失败 → **抛异常阻止启动**（带着坏库运行只会产生更多脏数据）
   - 重启恢复失败 → 记录 ERROR 但**不阻止启动**（用户至少还能看已有数据）
   - 临时目录清理失败 → 记录 WARNING，不影响启动
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import settings
from app.core.database import get_engine, session_scope
from app.core.logging import get_logger
from app.core.schema_init import SchemaReport, initialize_database
from app.services import task_service
from app.utils.files import cleanup_temp_dir

logger = get_logger(__name__)


@dataclass(frozen=True)
class StartupReport:
    """启动自检结果（供日志与测试断言）。

    Attributes:
        schema: 数据库结构自检报告。
        interrupted_tasks: 被标记为中断的任务数。
        retried_tasks: 自动重试的任务数。
        cleaned_temp_files: 清理的上传临时文件数。
        recovery_enabled: 是否执行了重启恢复。
    """

    schema: SchemaReport
    interrupted_tasks: int = 0
    retried_tasks: int = 0
    cleaned_temp_files: int = 0
    recovery_enabled: bool = False


def _storage_root():
    """存储根目录（`DOCUMENT_STORAGE_DIR` 的父目录）。"""
    from pathlib import Path

    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def run_startup_checks() -> StartupReport:
    """执行全部启动自检。

    Returns:
        StartupReport。

    Raises:
        RuntimeError: 数据库初始化失败（阻止启动）。
    """
    engine = get_engine()
    report = initialize_database(engine)

    interrupted = 0
    retried = 0
    recovery_enabled = False

    if settings.STARTUP_RECOVERY_ENABLED:
        recovery_enabled = True
        try:
            with session_scope() as session:
                outcome = task_service.recover_interrupted_tasks(
                    session, auto_retry=settings.AUTO_RETRY_ON_STARTUP
                )
                interrupted = outcome.interrupted_tasks
                retried = outcome.retried_tasks
        except Exception:
            logger.exception("启动恢复失败：残留任务未清理，需人工检查")
    else:
        logger.info("STARTUP_RECOVERY_ENABLED=false，跳过中断任务恢复")

    cleaned = 0
    try:
        cleaned = cleanup_temp_dir(_storage_root())
        if cleaned:
            logger.info("已清理 %d 个残留上传临时文件", cleaned)
    except OSError:
        logger.warning("上传临时目录清理失败（不影响启动）")

    return StartupReport(
        schema=report,
        interrupted_tasks=interrupted,
        retried_tasks=retried,
        cleaned_temp_files=cleaned,
        recovery_enabled=recovery_enabled,
    )


__all__ = ["StartupReport", "run_startup_checks"]
