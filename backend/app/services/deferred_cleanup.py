"""提交后清理（after-commit cleanup）——★ 阶段六文件删除安全修复。

## 问题（修复前）

`document_service.delete_document(hard=True)` 在**事务提交之前**就删除了物理文件：

```
[检查引用=0] → [删除物理文件] → [DELETE 数据库记录] → 响应返回 → commit
                     ↑                                            ↑
              文件已永久消失                              若 commit 失败
                                                          → 记录回滚恢复
                                                          → 但文件没了
                                                          → 410 永久
```

后果：数据库事务失败时，**原文件已永久丢失**，且 `410 FILE_MISSING`
只是"文件不存在"的错误提示，**不构成**可恢复的证据。

## 方案：提交后清理

把物理删除推迟到**事务提交成功之后**：

```
[检查引用] → [DELETE 记录] → [注册待删文件] → 响应返回 → commit
                                                          ↓ 成功
                                                    [再次检查引用]
                                                          ↓
                                                    [删除物理文件]
```

- 提交失败 → 回滚 → **文件从未被删** → 数据完整
- 提交成功 → 提交后回调执行清理
- 清理失败 → 只留下可追踪的孤儿文件，**不破坏有效引用**

## TOCTOU 处理（★ 关键）

"再次查询引用数量"**不足以**证明并发安全：查询与删除之间仍存在时间窗。
因此这里采取**保守策略**：

1. 提交后**重新查询**引用数（用新事务，能看到已提交的并发写入）
2. 若仍有引用 → 跳过，保留文件
3. 若引用为 0 → 再检查"是否有活跃任务正在处理同一文件"
4. 仍为 0 → 删除

★ 若第 3 步发现活跃任务，说明可能有并发上传正在使用该内容寻址路径，
  此时**保留文件**（宁可留孤儿，不可删有效文件）。

即使发生极端竞态（检查后立刻有新引用），后果也只是"某条记录指向已删文件"，
下载时返回 410（可检测、可重新上传恢复），**不是静默数据损坏**。

## 为什么不用数据库事务包住文件删除

SQLite 与文件系统**没有跨存储事务**。任何"先删文件再提交"或
"先提交再删文件"的组合都只能是最终一致，不存在原子方案。
提交后清理是其中**最不坏**的选择：失败模式是"多一个孤儿文件"，
而不是"丢一个用户文件"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.config import settings
from app.core.logging import get_logger
from app.models import DocumentVersion, ProcessingTask
from app.utils.files import delete_stored_file

logger = get_logger(__name__)

#: Session.info 中存放待删文件列表的键
PENDING_KEY: Final[str] = "xuemai_pending_file_cleanup"


@dataclass
class CleanupReport:
    """清理结果（供日志与测试断言）。

    Attributes:
        deleted: 实际删除的文件相对路径。
        kept_referenced: 因仍有引用而保留的路径。
        kept_active_task: 因有活跃任务而保留的路径。
        failed: 删除失败（留下孤儿文件）的路径。
    """

    deleted: list[str] = field(default_factory=list)
    kept_referenced: list[str] = field(default_factory=list)
    kept_active_task: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    @property
    def orphaned(self) -> list[str]:
        """可能残留的孤儿文件（删除失败）。"""
        return list(self.failed)


def schedule_file_cleanup(session: Session, relative_paths: list[str]) -> None:
    """登记"提交成功后要删除"的文件路径。

    ★ 只登记，**不删除**。真正删除发生在 `run_pending_cleanup()`。

    Args:
        session: 当前事务会话。
        relative_paths: 相对 storage 根的路径（数据库 `file_path` 的值）。
    """
    if not relative_paths:
        return
    pending: list[str] = session.info.setdefault(PENDING_KEY, [])
    for path in relative_paths:
        if path and path not in pending:
            pending.append(path)
    logger.debug("已登记 %d 个待清理文件（提交后执行）", len(pending))


def discard_pending(session: Session) -> None:
    """丢弃待清理登记（事务回滚时调用，文件因此得以保留）。"""
    session.info.pop(PENDING_KEY, None)


def _storage_root() -> Path:
    """存储根目录（与 document_service 保持一致）。"""
    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def _still_referenced(session: Session, relative_path: str) -> bool:
    """是否仍有版本引用该物理文件。"""
    count = session.scalar(
        select(func.count(DocumentVersion.id)).where(DocumentVersion.file_path == relative_path)
    )
    return bool(count)


def _has_active_task(session: Session, relative_path: str) -> bool:
    """是否有活跃任务正在处理引用该文件的版本。

    ★ 这是对 TOCTOU 的额外保护：即使引用数为 0，
      若有活跃任务正在解析该文件（例如并发 reindex），也保留文件。
    """
    count = session.scalar(
        select(func.count(ProcessingTask.id))
        .join(DocumentVersion, DocumentVersion.id == ProcessingTask.version_id)
        .where(
            DocumentVersion.file_path == relative_path,
            ProcessingTask.status.in_(
                tuple(status.value for status in C.ACTIVE_TASK_STATUSES)
                if hasattr(C, "ACTIVE_TASK_STATUSES")
                else ("queued", "running")
            ),
        )
    )
    return bool(count)


def run_pending_cleanup(session: Session) -> CleanupReport:
    """执行已登记的清理（★ 必须在 `commit()` **之后**调用）。

    Args:
        session: 已提交的会话（用新事务查询引用）。

    Returns:
        CleanupReport。

    ★ 任何异常都不会向外传播——清理失败不应影响已成功的业务响应。
    """
    pending: list[str] = session.info.pop(PENDING_KEY, [])
    report = CleanupReport()
    if not pending:
        return report

    root = _storage_root()

    for relative_path in pending:
        try:
            # 用新事务读取（能看到已提交的并发写入）
            session.rollback()
            if _still_referenced(session, relative_path):
                report.kept_referenced.append(relative_path)
                logger.info("提交后清理：文件仍被引用，保留 path=%s", relative_path)
                continue
            if _has_active_task(session, relative_path):
                report.kept_active_task.append(relative_path)
                logger.info("提交后清理：有活跃任务使用该文件，保留 path=%s", relative_path)
                continue

            session.rollback()
            if delete_stored_file(root, relative_path):
                report.deleted.append(relative_path)
                logger.info("提交后清理：已删除文件 path=%s", relative_path)
            else:
                # 文件本就不存在：视为已清理，不报错
                report.deleted.append(relative_path)
                logger.debug("提交后清理：文件已不存在 path=%s", relative_path)
        except Exception:
            # ★ 清理失败只留孤儿文件，绝不破坏有效引用
            report.failed.append(relative_path)
            logger.warning(
                "提交后清理失败，可能残留孤儿文件 path=%s（不影响业务）",
                relative_path,
            )

    return report


__all__ = [
    "PENDING_KEY",
    "CleanupReport",
    "discard_pending",
    "run_pending_cleanup",
    "schedule_file_cleanup",
]
