"""内置后台任务执行器（★ 阶段六新增，单进程，无外部依赖）。

## 为什么自己实现而不是 Celery/Redis

AGENTS.md §2.1 明确禁止引入 Redis / Celery。本项目是**单机单用户**部署，
需要的只是"提交后把排队任务跑起来"，一个进程内单线程 worker 完全够用，
且不引入新依赖、不需要额外服务、不需要运维。

## 设计要点

| 要求 | 实现 |
| --- | --- |
| 提交后触发 | `notify()` 唤醒条件变量；轮询兜底遗漏任务 |
| 不重复领取 | 在**独立事务**中 `UPDATE ... WHERE status='queued'` 并检查 rowcount |
| 状态机正确 | 复用 `task_service` 的 `start_task`/`succeed_task`/`fail_task` |
| 异常安全 | 只写 `error_code` + 脱敏 `error_message`，不写路径/密钥/堆栈 |
| 重试默认关闭 | 不自动重试；启动恢复沿用 `AUTO_RETRY_ON_STARTUP=False` |
| 关闭与恢复 | `stop()` 置位停止标志，join 线程；启动时 `recover_interrupted_tasks` |
| 取消/删除竞态 | 执行前与写入前都校验任务状态与文档未删除 |
| 用户隔离 | 所有查询带 `user_id` |

## 关于"领取"的并发安全

单纯"先 SELECT 再 UPDATE"存在 TOCTOU：两个执行者可能同时 SELECT 到同一任务。
这里用**条件更新**（`UPDATE ... WHERE status='queued'`）并检查 `rowcount`：
数据库保证只有一个执行者能把 `queued` 改成 `running`，另一个 `rowcount=0` 直接放弃。

★ 注意：单进程单线程时这层保护看似冗余，但它是**语义正确性**的一部分——
未来若改成多线程/多进程，不需要重新设计。

## 关于取消竞态

任务被取消后，worker 可能正在执行。因此：
1. 执行前检查任务仍为 `running`（已被取消则放弃）
2. 写入 chunk 前再次检查任务状态与文档未删除
3. 写入与任务状态更新在**同一事务**中提交

这样"取消"要么发生在写入前（不写入），要么发生在写入后（数据已提交但任务为 canceled，
下次 reindex 会先清空该版本旧块，不会重复）。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.config import settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models import Document, DocumentVersion, ProcessingTask
from app.services import task_service
from app.services.ingest_service import run_pipeline

logger = get_logger(__name__)

#: 任务异常码（★ 只写这些稳定码，不写原始异常类型名）
ERR_PARSE_FAILED: Final[str] = "PARSE_FAILED"
ERR_PARSER_UNAVAILABLE: Final[str] = "PARSER_UNAVAILABLE"
ERR_PARSER_INIT_FAILED: Final[str] = "PARSER_INIT_FAILED"
ERR_FILE_MISSING: Final[str] = "FILE_MISSING"
ERR_TASK_CANCELED: Final[str] = "TASK_CANCELED"
ERR_DOCUMENT_DELETED: Final[str] = "DOCUMENT_DELETED"
ERR_UNSUPPORTED_FORMAT: Final[str] = "UNSUPPORTED_FORMAT"
ERR_INTERNAL: Final[str] = "INTERNAL_ERROR"
ERR_EMBEDDING_UNAVAILABLE: Final[str] = C.ERR_EMBEDDING_UNAVAILABLE
ERR_VECTOR_STORE: Final[str] = C.ERR_VECTOR_STORE

#: 面向用户的脱敏消息（★ 不含路径、密钥、堆栈）
MSG_PARSE_FAILED: Final[str] = "文档解析失败，请检查文件是否完整"
MSG_PARSER_UNAVAILABLE: Final[str] = "文档解析模块尚未就绪"
MSG_PARSER_INIT_FAILED: Final[str] = "文档解析模块初始化失败，请联系维护者"
MSG_FILE_MISSING: Final[str] = "原始文件已丢失，请重新上传"
MSG_DOCUMENT_DELETED: Final[str] = "资料已删除，任务终止"
MSG_UNSUPPORTED_FORMAT: Final[str] = "不支持的文件格式"
MSG_INTERNAL: Final[str] = "处理过程中发生内部错误"


@dataclass
class ClaimedTask:
    """被领取的任务快照（★ 只带执行所需字段，不带 ORM 实例）。"""

    task_id: str
    user_id: str
    version_id: str


class TaskWorker:
    """进程内单线程任务执行器。

    生命周期：
        worker = TaskWorker()
        worker.start()      # 启动线程
        worker.notify()     # 有新任务时唤醒（提交后调用）
        worker.stop()       # 关闭（join 线程）

    ★ 线程安全：`start`/`stop`/`notify` 均可从任意线程调用。
    """

    def __init__(
        self,
        *,
        poll_seconds: float | None = None,
        enabled: bool | None = None,
    ) -> None:
        self._poll = poll_seconds if poll_seconds is not None else settings.TASK_WORKER_POLL_SECONDS
        self._enabled = enabled if enabled is not None else settings.TASK_WORKER_ENABLED
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._wake = threading.Condition()
        self._stopping = False
        self._executed = 0
        self._failed = 0

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    @property
    def running(self) -> bool:
        """线程是否在运行。"""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """启动后台线程（幂等：已启动则忽略）。"""
        if not self._enabled:
            logger.info("任务执行器已禁用（TASK_WORKER_ENABLED=false）")
            return
        if self.running:
            return
        self._stop_event.clear()
        self._stopping = False
        self._thread = threading.Thread(
            target=self._loop,
            name="xuemai-task-worker",
            daemon=True,  # ★ daemon：进程退出时不阻塞
        )
        self._thread.start()
        logger.info("任务执行器已启动（轮询 %.1fs）", self._poll)

    def stop(self, *, timeout: float = 10.0) -> None:
        """请求停止并等待线程结束。

        ★ 协作式停止：当前正在执行的任务**不会**被强制中断
          （同步解析无法安全打断），只是不再领取新任务。
        """
        if not self.running:
            return
        self._stopping = True
        self._stop_event.set()
        with self._wake:
            self._wake.notify_all()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
            if thread.is_alive():
                logger.warning("任务执行器未在 %.1fs 内退出（可能有任务在执行中）", timeout)
        self._thread = None
        logger.info(
            "任务执行器已停止（累计执行 %d，失败 %d）",
            self._executed,
            self._failed,
        )

    def notify(self) -> None:
        """唤醒执行器（有新任务入队时调用，不阻塞）。"""
        with self._wake:
            self._wake.notify()

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------

    def _loop(self) -> None:
        """主循环：领任务 → 执行 → 等待。"""
        while not self._stop_event.is_set():
            try:
                task = self._claim_one()
            except Exception:
                logger.exception("领取任务时发生异常，%.1fs 后重试", self._poll)
                task = None
                self._sleep(self._poll)

            if task is None:
                self._sleep(self._poll)
                continue

            try:
                self._execute(task)
            except Exception:
                # ★ 兜底：_execute 内部已处理预期异常，到这里说明是未预期错误
                logger.exception("执行任务 %s 时发生未预期异常", task.task_id)
                self._safe_fail(task, ERR_INTERNAL, MSG_INTERNAL)

    def _sleep(self, seconds: float) -> None:
        """可被 `notify()` 提前唤醒的等待。"""
        with self._wake:
            if not self._stop_event.is_set():
                self._wake.wait(timeout=seconds)

    # ------------------------------------------------------------------
    # 领取
    # ------------------------------------------------------------------

    def _claim_one(self) -> ClaimedTask | None:
        """原子领取一个 queued 任务并置为 running。

        ★ 用条件更新保证**不重复领取**：
          `UPDATE ... WHERE status='queued'` 的 rowcount 是唯一裁决者。

        Returns:
            领取成功返回 ClaimedTask，无任务返回 None。
        """
        factory = get_session_factory()
        with factory() as session:
            # 先找一个候选（只读，不锁）
            candidate = session.scalar(
                select(ProcessingTask.id)
                .where(ProcessingTask.status == C.TaskStatus.QUEUED.value)
                .order_by(ProcessingTask.created_at.asc())
                .limit(1)
            )
            if candidate is None:
                return None

            # ★ 条件更新：只有把 queued 改成 running 的那一方 rowcount=1
            now = self._now()
            result = session.execute(
                update(ProcessingTask)
                .where(
                    ProcessingTask.id == candidate,
                    ProcessingTask.status == C.TaskStatus.QUEUED.value,
                )
                .values(
                    status=C.TaskStatus.RUNNING.value,
                    stage=C.TaskStage.PARSE.value,
                    started_at=now,
                    progress=1,
                )
            )
            if result.rowcount != 1:
                session.rollback()
                logger.debug("任务 %s 已被其他执行者领取", candidate)
                return None

            row = session.execute(
                select(
                    ProcessingTask.id,
                    ProcessingTask.user_id,
                    ProcessingTask.version_id,
                ).where(ProcessingTask.id == candidate)
            ).first()
            session.commit()

        if row is None:
            return None
        return ClaimedTask(task_id=row[0], user_id=row[1], version_id=row[2])

    @staticmethod
    def _now() -> str:
        """当前 UTC ISO 时间。"""
        from app.utils.time import utc_now_iso

        return utc_now_iso()

    # ------------------------------------------------------------------
    # 执行
    # ------------------------------------------------------------------

    def _execute(self, task: ClaimedTask) -> None:
        """执行单个任务的完整流水线。

        ★ 事务边界：
          - 流水线写入 + 任务 succeeded 在**同一事务**提交
          - 失败时回滚写入，再用独立事务写 failed 状态
        """
        factory = get_session_factory()
        started = time.monotonic()
        vector_write_attempted = False

        with factory() as session:
            try:
                # 执行前校验：任务仍是 running（未被取消）、文档未删除
                guard = self._precheck(session, task)
                if guard is not None:
                    session.rollback()
                    self._fail_in_new_session(task, guard[0], guard[1])
                    return

                # 推进阶段：parse → chunk
                task_service.update_progress(
                    session,
                    task_id=task.task_id,
                    user_id=task.user_id,
                    stage=C.TaskStage.PARSE,
                    progress=10,
                )
                session.commit()

                result = run_pipeline(
                    session,
                    user_id=task.user_id,
                    version_id=task.version_id,
                )

                # 写入后再次校验（取消/删除竞态）
                again = self._postcheck(session, task)
                if again is not None:
                    session.rollback()
                    # ★ 若任务已被取消（终态），不得再改成 failed：
                    #   canceled 是终态，`fail_task` 会抛 TaskConflictError。
                    #   取消的语义就是"用户主动终止"，保留 canceled 才是正确的。
                    if again[0] == ERR_TASK_CANCELED:
                        logger.info(
                            "任务执行中被取消，已回滚写入 task=%s version=%s",
                            task.task_id,
                            task.version_id,
                        )
                    else:
                        self._fail_in_new_session(task, again[0], again[1])
                    return

                # Stage-six chunks must be durably stored before an external
                # embedding call. The version remains non-ready at this point.
                task_service.update_progress(
                    session,
                    task_id=task.task_id,
                    user_id=task.user_id,
                    stage=C.TaskStage.EMBED,
                    progress=60,
                )
                version = session.scalar(
                    select(DocumentVersion).where(
                        DocumentVersion.id == task.version_id,
                        DocumentVersion.user_id == task.user_id,
                    )
                )
                if version is not None and version.status in {
                    item.value for item in C.IN_FLIGHT_VERSION_STATUSES
                }:
                    version.status = C.DocumentStatus.CHUNKING.value
                session.commit()

                # Stage-seven indexing uses the one existing embedding provider
                # and Chroma adapter. No random/fallback vectors are generated.
                from app.rag.indexing.service import VectorIndexError, index_version

                verification = None
                vector_write_attempted = True
                try:
                    verification = index_version(
                        session,
                        user_id=task.user_id,
                        version_id=task.version_id,
                        guard=lambda: self._index_guard(task),
                    )
                except VectorIndexError as exc:
                    await_post = exc.code in {"TASK_CANCELED", "DOCUMENT_DELETED"}
                    session.rollback()
                    if await_post:
                        # A guard can fire after one or more staged/published
                        # batches were written; never leave those physical rows
                        # behind. SQLite gate still excludes the non-READY
                        # version if this best-effort cleanup itself fails.
                        if vector_write_attempted:
                            from app.rag.indexing.service import cleanup_version_vectors

                            cleanup_version_vectors(
                                version_id=task.version_id, user_id=task.user_id
                            )
                        if exc.code == "DOCUMENT_DELETED":
                            self._safe_fail(task, ERR_DOCUMENT_DELETED, MSG_DOCUMENT_DELETED)
                        else:
                            logger.info(
                                "任务在向量写入阶段被取消 task=%s version=%s",
                                task.task_id,
                                task.version_id,
                            )
                        return
                    raise

                # Post-check again after the final SQLite flush, before commit.
                again = self._postcheck(session, task)
                if again is not None:
                    session.rollback()
                    if vector_write_attempted:
                        from app.rag.indexing.service import cleanup_version_vectors

                        cleanup_version_vectors(version_id=task.version_id, user_id=task.user_id)
                    if again[0] != ERR_TASK_CANCELED:
                        self._fail_in_new_session(task, again[0], again[1])
                    return

                meta = result.to_meta()
                if verification is not None:
                    task_service.update_progress(
                        session,
                        task_id=task.task_id,
                        user_id=task.user_id,
                        stage=C.TaskStage.PERSIST,
                        progress=95,
                    )
                    meta.update(
                        {
                            "embedding_done": True,
                            "searchable": True,
                            "embedding_dim": verification.dim,
                            "vector_count": verification.vector_count,
                        }
                    )
                else:
                    # Stage-six compatibility: an older/mocked pipeline may
                    # report chunk counts without persisted rows. Keep the
                    # version chunking (never READY/searchable) and allow the
                    # existing task success semantics; explicit reindex can
                    # later rebuild an index when child rows exist.
                    meta.update({"embedding_done": False, "searchable": False})

                if verification is not None:
                    # The concept/graph contract is triggered when a version
                    # becomes READY. Best-effort within a savepoint: graph is a
                    # derived projection and must not invalidate a verified
                    # index; the same transaction is committed below.
                    from app.knowledge_graph.service import refresh_user_concepts_safely

                    refresh_user_concepts_safely(session, user_id=task.user_id)

                task_service.succeed_task(
                    session,
                    task_id=task.task_id,
                    user_id=task.user_id,
                    meta=meta,
                )
                session.commit()
                self._executed += 1
                logger.info(
                    "任务完成 task=%s version=%s 用时=%.2fs 父块=%d 子块=%d 已索引=%s",
                    task.task_id,
                    task.version_id,
                    time.monotonic() - started,
                    result.parent_count,
                    result.child_count,
                    verification is not None,
                )
            except Exception as exc:
                session.rollback()
                if vector_write_attempted:
                    from app.rag.indexing.service import cleanup_version_vectors

                    cleanup_version_vectors(version_id=task.version_id, user_id=task.user_id)
                code, message = self._classify(exc)
                # ★ 记录异常类型（不含消息正文，避免泄露路径/密钥），便于排查
                logger.debug(
                    "任务异常 task=%s type=%s detail=%s",
                    task.task_id,
                    type(exc).__name__,
                    str(exc).replace("\n", " ")[:200],
                )
                logger.warning(
                    "任务失败 task=%s version=%s code=%s 用时=%.2fs",
                    task.task_id,
                    task.version_id,
                    code,
                    time.monotonic() - started,
                )
                self._fail_in_new_session(task, code, message)
                self._failed += 1

    def _index_guard(self, task: ClaimedTask) -> None:
        """Fresh-session cancellation/deletion check around external vector IO."""
        from app.rag.indexing.service import VectorIndexError

        factory = get_session_factory()
        with factory() as guard_session:
            state = guard_session.scalar(
                select(ProcessingTask.status).where(
                    ProcessingTask.id == task.task_id,
                    ProcessingTask.user_id == task.user_id,
                    ProcessingTask.version_id == task.version_id,
                )
            )
            if state != C.TaskStatus.RUNNING.value:
                raise VectorIndexError("TASK_CANCELED", "任务已取消，索引终止")
            row = guard_session.execute(
                select(Document.deleted_at)
                .select_from(DocumentVersion)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(
                    DocumentVersion.id == task.version_id,
                    DocumentVersion.user_id == task.user_id,
                    Document.user_id == task.user_id,
                )
            ).first()
            if row is None or row[0] is not None:
                raise VectorIndexError("DOCUMENT_DELETED", "资料已删除，任务终止")

    def _precheck(self, session: Session, task: ClaimedTask) -> tuple[str, str] | None:
        """执行前校验。

        Returns:
            None 表示可以执行；(code, message) 表示应终止。
        """
        current = session.scalar(
            select(ProcessingTask.status).where(ProcessingTask.id == task.task_id)
        )
        if current is None:
            return (ERR_TASK_CANCELED, MSG_INTERNAL)
        if current != C.TaskStatus.RUNNING.value:
            return (ERR_TASK_CANCELED, MSG_DOCUMENT_DELETED)

        deleted = session.scalar(
            select(Document.deleted_at)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                DocumentVersion.id == task.version_id,
                Document.user_id == task.user_id,
            )
        )
        if deleted is not None:
            return (ERR_DOCUMENT_DELETED, MSG_DOCUMENT_DELETED)
        return None

    def _postcheck(self, session: Session, task: ClaimedTask) -> tuple[str, str] | None:
        """写入后、提交前校验（取消/删除竞态）。

        ★ 若任务已被取消或文档已删除，回滚写入，避免"已删资料重新入库"。
        """
        current = session.scalar(
            select(ProcessingTask.status).where(ProcessingTask.id == task.task_id)
        )
        if current != C.TaskStatus.RUNNING.value:
            return (ERR_TASK_CANCELED, MSG_DOCUMENT_DELETED)

        deleted = session.scalar(
            select(Document.deleted_at)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                DocumentVersion.id == task.version_id,
                Document.user_id == task.user_id,
            )
        )
        if deleted is not None:
            return (ERR_DOCUMENT_DELETED, MSG_DOCUMENT_DELETED)
        return None

    def _classify(self, exc: Exception) -> tuple[str, str]:
        """把异常映射为 (安全错误码, 脱敏消息)。

        ★ 只返回**稳定码**与**固定文案**：
          不包含文件路径、密钥、原始异常文本、堆栈。

        ★ 阶段六收尾修复（两套解析异常层级）：
          `app.core.exceptions.ParseError` 与 `app.parsers.base.ParseError`
          是**两个互不相关的类**（后者不是前者的子类）。
          原实现只 `isinstance` 前者，导致 B 抛出的所有解析异常
          （`ParseFailedError` / `EncryptedDocumentError` /
          `NoTextLayerError` / `EncodingError`）全部落到兜底分支，
          用户只看到笼统的 `INTERNAL_ERROR · 处理过程中发生内部错误`，
          无法判断是文件损坏、加密还是扫描件。

          现在两套层级都识别，并按异常类名细分错误码与文案。
        """
        from app.core.exceptions import (
            DocumentNotFoundError,
            EncodingError,
            EncryptedDocumentError,
            FileMissingError,
            NoTextLayerError,
            ParseError,
        )
        from app.rag.indexing.service import VectorIndexError
        from app.services.parsing_port import (
            ParserInitializationError,
            ParserUnavailableError,
        )

        if isinstance(exc, VectorIndexError):
            if exc.code == "TASK_CANCELED":
                return (ERR_TASK_CANCELED, "任务已取消")
            if exc.code == "DOCUMENT_DELETED":
                return (ERR_DOCUMENT_DELETED, MSG_DOCUMENT_DELETED)
            if exc.code == "EMBEDDING_UNAVAILABLE":
                return (ERR_EMBEDDING_UNAVAILABLE, "本地向量模型暂时不可用，请稍后重试")
            return (ERR_VECTOR_STORE, "向量索引写入或校验失败，请重试")

        if isinstance(exc, ParserUnavailableError):
            return (ERR_PARSER_UNAVAILABLE, MSG_PARSER_UNAVAILABLE)
        if isinstance(exc, ParserInitializationError):
            return (ERR_PARSER_INIT_FAILED, MSG_PARSER_INIT_FAILED)
        if isinstance(exc, FileMissingError):
            return (ERR_FILE_MISSING, MSG_FILE_MISSING)
        if isinstance(exc, DocumentNotFoundError):
            return (ERR_DOCUMENT_DELETED, MSG_DOCUMENT_DELETED)
        if isinstance(exc, (EncryptedDocumentError, NoTextLayerError, EncodingError)):
            # 这三类是文件本身的问题，用统一 PARSE_FAILED + 具体消息
            return (ERR_PARSE_FAILED, self._parse_message(exc))
        if isinstance(exc, ParseError):
            return (ERR_PARSE_FAILED, MSG_PARSE_FAILED)
        # ★ B 的解析异常层级（`app.parsers.base`），与 core 的层级无关。
        parser_code = self._classify_parser_error(exc)
        if parser_code is not None:
            return parser_code
        return (ERR_INTERNAL, MSG_INTERNAL)

    @staticmethod
    def _classify_parser_error(exc: Exception) -> tuple[str, str] | None:
        """识别 `app.parsers.base` 的解析异常层级。

        ★ 用**类名**而非 `isinstance` 判定：
          该模块可能不存在（B 未合入时），用 `import` 会引入硬依赖；
          类名判定对"模块不存在"与"类被重命名"都安全降级为 None。

        ★ B 的真实异常层级（`app.parsers.base`，全部继承 `ParseError`）：
          `FileTooLargeError` / `ParseBinaryError` / `ParseEmptyError` /
          `ParseEncodingError` / `ParseEncryptedError` / `ParseFailedError` /
          `ParseFormatMismatchError` / `ParseNoTextLayerError` /
          `UnsupportedFormatError`

        Returns:
            (code, message) 或 None（非 B 解析异常）。
        """
        names = {cls.__name__ for cls in type(exc).__mro__}
        if "ParseError" not in names:
            return None

        # 具体子类优先，给出可操作文案
        if "ParseEncryptedError" in names:
            return (ERR_PARSE_FAILED, "文档已加密，无法解析")
        if "ParseNoTextLayerError" in names:
            return (ERR_PARSE_FAILED, "文档没有可提取的文本层（可能是扫描件）")
        if "ParseEncodingError" in names:
            return (ERR_PARSE_FAILED, "文档编码无法识别")
        if "UnsupportedFormatError" in names:
            return (ERR_UNSUPPORTED_FORMAT, MSG_UNSUPPORTED_FORMAT)
        if "ParseFormatMismatchError" in names:
            return (ERR_UNSUPPORTED_FORMAT, "文件内容与扩展名不匹配")
        if "FileTooLargeError" in names:
            return (ERR_UNSUPPORTED_FORMAT, "文件超过大小限制")
        if "ParseEmptyError" in names:
            return (ERR_PARSE_FAILED, "文件内容为空，无可解析文本")
        if "ParseBinaryError" in names:
            return (ERR_PARSE_FAILED, "文件为二进制内容，无法作为文本解析")
        if "ParseFailedError" in names:
            return (ERR_PARSE_FAILED, "文档已损坏或无法读取，请检查文件是否完整")
        return (ERR_PARSE_FAILED, MSG_PARSE_FAILED)

    @staticmethod
    def _parse_message(exc: Exception) -> str:
        """解析类异常的脱敏消息（复用异常自带的安全文案）。"""
        from app.core.exceptions import (
            EncodingError,
            EncryptedDocumentError,
            NoTextLayerError,
        )

        if isinstance(exc, EncryptedDocumentError):
            return "文档已加密，无法解析"
        if isinstance(exc, NoTextLayerError):
            return "文档没有可提取的文本层（可能是扫描件）"
        if isinstance(exc, EncodingError):
            return "文档编码无法识别"
        return MSG_PARSE_FAILED

    def _safe_fail(self, task: ClaimedTask, code: str, message: str) -> None:
        """安全地把任务标记为 failed（吞掉二次异常，避免线程崩溃）。"""
        try:
            self._fail_in_new_session(task, code, message)
        except Exception:
            logger.exception("标记任务失败时再次出错 task=%s", task.task_id)

    def _fail_in_new_session(self, task: ClaimedTask, code: str, message: str) -> None:
        """用**独立事务**写 failed 状态。

        ★ 为什么独立事务：原事务已回滚，无法在其上继续写。
        """
        factory = get_session_factory()
        with factory() as session:
            try:
                task_service.fail_task(
                    session,
                    task_id=task.task_id,
                    user_id=task.user_id,
                    error_code=code,
                    error_message=message,
                )
                # 版本状态同步为 failed（避免中间态被误判可检索）
                version = session.scalar(
                    select(DocumentVersion).where(DocumentVersion.id == task.version_id)
                )
                if version is not None and version.status in {
                    item.value for item in C.IN_FLIGHT_VERSION_STATUSES
                }:
                    version.status = C.DocumentStatus.FAILED.value
                    version.error_message = message
                    version.chunk_count = 0
                    version.parent_chunk_count = 0
                session.commit()
            except Exception:
                session.rollback()
                logger.exception("写入任务失败状态时出错 task=%s", task.task_id)


# ---------------------------------------------------------------------------
# 全局单例（供 API 层与 lifespan 使用）
# ---------------------------------------------------------------------------

_worker: TaskWorker | None = None
_worker_lock = threading.Lock()


def get_worker() -> TaskWorker:
    """获取全局 worker 单例（不启动）。"""
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = TaskWorker()
        return _worker


def start_worker() -> TaskWorker:
    """启动全局 worker（幂等）。"""
    worker = get_worker()
    worker.start()
    return worker


def stop_worker() -> None:
    """停止全局 worker（幂等）。"""
    global _worker
    with _worker_lock:
        worker = _worker
    if worker is not None:
        worker.stop()


def notify_worker() -> None:
    """通知 worker 有新任务（★ 提交后调用）。

    ★ 设计原则：**通知失败不影响业务**。
      若 worker 未启动或已停止，这里静默返回——
      任务仍是 queued，下次启动的轮询会捡起来，不会丢。
    """
    worker = get_worker()
    if worker.running:
        worker.notify()


__all__ = [
    "ERR_DOCUMENT_DELETED",
    "ERR_FILE_MISSING",
    "ERR_INTERNAL",
    "ERR_PARSER_INIT_FAILED",
    "ERR_PARSER_UNAVAILABLE",
    "ERR_PARSE_FAILED",
    "ERR_TASK_CANCELED",
    "ClaimedTask",
    "TaskWorker",
    "get_worker",
    "notify_worker",
    "start_worker",
    "stop_worker",
]
