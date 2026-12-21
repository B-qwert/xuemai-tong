"""提交后清理（after-commit cleanup）——★ 阶段六发布前安全策略调整。

## 历史演进

**第一版（已废弃）**：`delete_document(hard=True)` 在事务**提交前**删除物理文件。
若随后 commit 失败，记录回滚恢复但文件已永久消失 → 下载永久 410。

**第二版（已废弃）**：把删除推迟到提交成功之后，并在删除前"重新查询引用数"
与"检查活跃任务"。当时的结论是"已缓解 TOCTOU"。

**★ 当前版本（总协调最终决定）：禁止在线业务请求中执行物理 unlink。**

## 为什么第二版仍不安全（如实说明）

第二版的保护**不充分**，它只能缩小竞态窗口，不能消除：

1. **重新查询引用数之后、实际 unlink 之前，仍可能发生相同内容上传并建立新引用。**
   内容寻址（`documents/{sha[:2]}/{sha}.{ext}`）意味着并发上传同一份文件会
   直接命中**同一个物理路径**——新引用建立与 unlink 之间没有任何互斥。

2. **"取消/删除任务记录"不能证明已经运行的 worker 停止访问文件。**
   worker 可能在 `cancel_active_tasks()` 之后仍持有已打开的文件句柄，
   或已通过 `parse_bytes` 读取路径但尚未完成读取。数据库状态无法证明
   进程内的文件访问已经结束。

3. **SQLite 与文件系统没有跨存储事务。** 任何"检查 → 删除"序列都只能是
   最终一致，不存在原子方案。

因此，**只要没有覆盖"上传 → 引用建立 → 后台文件读取 → 物理删除"全过程的
可靠协调机制（跨进程锁 / 引用计数租约 / 延迟垃圾回收），在线 unlink
就存在删除仍被使用文件的风险。**

## 当前策略：只登记，不删除

阶段六优先保证**原始文件安全**。在线业务路径的行为：

```
[事务内] 逻辑删除/硬删除数据库记录 + 取消任务 + 保留引用快照
         ↓
[事务内] 把"本可删除"的路径登记到 CleanupReport（仅记录，不 unlink）
         ↓
[提交成功] 不做任何物理删除；被登记路径作为**可识别孤儿文件**保留
```

- ✅ 允许：数据库逻辑删除/硬删除记录、取消任务、保留引用快照
- ✅ 允许：保留可识别的孤儿物理文件、记录待后续安全清理的文件
- ❌ 禁止：在普通在线业务请求中执行无法证明安全的物理 unlink

## 孤儿文件如何真正清理

使用**离线**工具 `scripts/cleanup_orphans.py`（默认只报告，`--delete` 才删除，
且做四重校验：不在任何 `file_path` 中、位于受管存储根内、扩展名合法、逐条日志）。

★ **使用前提（必须遵守）**：
  - 后端服务**已停止**（无在线上传、无 worker 运行）；
  - 没有其他进程正在写该存储目录；
  - 已在维护窗口内，且**不要**在服务运行期间执行 `--delete`。

理由：离线工具同样无法与在线写入互斥。它安全的前提是"没有并发写入者"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.logging import get_logger
from app.models import DocumentVersion, ProcessingTask

logger = get_logger(__name__)

#: Session.info 中存放待删文件列表的键
PENDING_KEY: Final[str] = "xuemai_pending_file_cleanup"


@dataclass
class CleanupReport:
    """清理结果（供日志与测试断言）。

    Attributes:
        retained: **保留**的文件相对路径（阶段六当前策略：在线路径永不删除）。
            字段名刻意不叫 `deleted`，避免调用方误以为发生了物理删除。
        deleted: 实际删除的文件相对路径。
            ★ 阶段六当前策略下**恒为空**；保留该字段是为了让既有调用方
              与测试能区分"策略要求保留"与"删除失败"，也为将来引入
              安全的离线/延迟清理机制留出兼容位。
        kept_referenced: 因仍有引用而保留的路径。
        kept_active_task: 因有活跃任务而保留的路径。
        failed: 删除失败（留下孤儿文件）的路径。
            ★ 在线路径不再尝试删除，因此**恒为空**。
    """

    retained: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    kept_referenced: list[str] = field(default_factory=list)
    kept_active_task: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    @property
    def orphaned(self) -> list[str]:
        """需要后续安全清理的孤儿文件。

        ★ 阶段六：在线路径**有意保留**所有待清理文件，
          因此 `retained` 就是"可识别孤儿"清单。
          它们由离线工具 `scripts/cleanup_orphans.py` 在服务停止后清理。
        """
        return list(self.retained) + list(self.failed)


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
    """处理已登记的待清理路径（★ 必须在 `commit()` **之后**调用）。

    ★★ 阶段六发布前安全策略调整（总协调最终决定）★★

       **本函数不再删除任何物理文件。**

       原实现在此执行 `delete_stored_file()`，并在删除前"重新查询引用数"
       与"检查活跃任务"。该保护**不足以**证明安全：

         1. 重新查询引用数之后、实际 unlink 之前，相同内容的上传仍可能
            建立新引用（内容寻址 → 同一物理路径，无互斥）。
         2. 取消/删除任务记录不能证明已运行的 worker 停止访问文件。
         3. SQLite 与文件系统无跨存储事务。

       因此在线业务请求路径**不得**执行 unlink。当前策略：
         - 数据库记录照常删除（逻辑/硬删除）、任务照常取消、引用快照保留；
         - 物理文件**有意保留**，作为**可识别的孤儿文件**；
         - 通过 `CleanupReport.retained` / `orphaned` 记录，供后续安全清理。

       真正的清理由**离线**工具 `scripts/cleanup_orphans.py` 完成，
       其使用前提是**后端已停止、无并发写入**（见模块 docstring）。

    Args:
        session: 已提交的会话。

    Returns:
        CleanupReport。`deleted` 与 `failed` 恒为空，`retained` 为保留清单。

    ★ 任何异常都不会向外传播——清理失败不应影响已成功的业务响应。
    """
    pending: list[str] = session.info.pop(PENDING_KEY, [])
    report = CleanupReport()
    if not pending:
        return report

    # 用新事务读一次引用情况，**仅用于日志与报告**，不参与删除决策。
    for relative_path in pending:
        try:
            session.rollback()
            still_referenced = _still_referenced(session, relative_path)
            has_active = _has_active_task(session, relative_path)
        except Exception:  # pragma: no cover - 查询失败不影响保留决策
            still_referenced = False
            has_active = False

        if still_referenced:
            report.kept_referenced.append(relative_path)
        elif has_active:
            report.kept_active_task.append(relative_path)
        else:
            report.retained.append(relative_path)

        logger.info(
            "待清理文件已安全保留（在线路径不执行 unlink）path=%s "
            "仍有引用=%s 有活跃任务=%s；如需清理请在服务停止后运行 "
            "scripts/cleanup_orphans.py",
            relative_path,
            still_referenced,
            has_active,
        )

    return report


__all__ = [
    "PENDING_KEY",
    "CleanupReport",
    "discard_pending",
    "run_pending_cleanup",
    "schedule_file_cleanup",
]
