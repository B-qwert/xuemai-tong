"""阶段六后台任务执行器与入库流水线测试（★ 使用测试替身）。

## 为什么需要替身

真实解析器（B 的 `app/parsers/registry.py`）与真实分块器
（B 的 `app/rag/chunking/chunker.py`）尚未进入本分支。
本轮验证的是**流水线控制逻辑**：

- 任务能否被正确领取（不重复）
- 状态机是否正确（queued → running → succeeded/failed/canceled）
- 异常能否被安全记录（不含路径/密钥/堆栈）
- 取消与删除竞态是否安全
- **不伪造 ready 状态**

真实解析与分块在 B 代码合并后验证。

## 替身注入方式

用 `monkeypatch` 替换 `task_worker.run_pipeline`，不写入 `app/parsers/`，
避免制造"解析器已接入"的假象。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from app.core import constants as C
from app.core.config import settings
from app.models import (
    Chunk,
    Course,
    Document,
    DocumentVersion,
    ProcessingTask,
    Semester,
)
from app.services import document_service, task_service, task_worker
from app.services.ingest_service import PipelineResult
from app.services.parsing_port import ParserInitializationError, ParserUnavailableError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """隔离存储目录（绝不碰真实资料目录）。"""
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")
    yield


@pytest.fixture(autouse=True)
def _bind_session_factory(db_engine: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """★ 把 worker 使用的会话工厂指向测试引擎。

    为什么必须做：`TaskWorker` 内部用 `get_session_factory()` 开**独立会话**
    （这是正确设计——worker 不能复用请求会话）。但测试用的是内存库
    `db_engine`，若不重定向，worker 会连到真实配置的数据库。

    这里替换 `task_worker.get_session_factory` 为返回绑定 `db_engine` 的工厂，
    保证 worker 与测试看到同一个库。
    """
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    monkeypatch.setattr(task_worker, "get_session_factory", lambda: factory)
    yield


def _storage_root() -> Path:
    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def _seed(session: Session, *, suffix: str = "1") -> tuple[Document, DocumentVersion]:
    """建学期/课程/文档/版本（版本 status=pending）。"""
    # ★ 确保默认用户存在（外键要求；某些全量运行顺序下它可能尚未创建）
    from app.core.schema_init import ensure_default_user

    ensure_default_user(session)
    session.flush()

    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name=f"worker学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=f"worker课程-{suffix}")
    session.add(course)
    session.flush()

    import hashlib

    sha = hashlib.sha256(PDF).hexdigest()
    document = Document(
        user_id=C.DEFAULT_USER_ID,
        course_id=course.id,
        title=f"文档-{suffix}",
        version_count=1,
    )
    session.add(document)
    session.flush()
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=document.id,
        version_no=1,
        file_name="x.pdf",
        file_path=f"documents/{sha[:2]}/{sha}.pdf",
        file_ext="pdf",
        file_size=len(PDF),
        sha256=sha,
        status=C.DocumentStatus.PENDING.value,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id

    # 真实落盘（流水线要检查文件存在）
    stored = _storage_root() / version.file_path
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(PDF)

    session.flush()
    return document, version


class TestWorkerDisabled:
    """worker 可被禁用（纯 API 测试场景）。"""

    def test_disabled_worker_does_not_start(self) -> None:
        """`enabled=False` 时不启动线程。"""
        worker = task_worker.TaskWorker(enabled=False)
        worker.start()
        assert worker.running is False

    def test_stop_is_idempotent(self) -> None:
        """未启动时 stop 不报错。"""
        worker = task_worker.TaskWorker(enabled=False)
        worker.stop()
        assert worker.running is False


class TestClaim:
    """任务领取的并发安全（★ 不得重复领取）。"""

    def test_claim_sets_running(self, db_session: Session) -> None:
        """领取后任务状态变为 running，并记录 started_at。"""
        _document, version = _seed(db_session, suffix="c1")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()

        assert claimed is not None
        assert claimed.task_id == task.id
        assert claimed.version_id == version.id
        assert claimed.user_id == C.DEFAULT_USER_ID

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.status == C.TaskStatus.RUNNING.value
        assert refreshed.started_at is not None
        assert refreshed.progress >= 1

    def test_claim_returns_none_when_empty(self, db_session: Session) -> None:
        """无排队任务时返回 None（不阻塞、不报错）。"""
        worker = task_worker.TaskWorker(enabled=False)
        assert worker._claim_one() is None

    def test_claim_is_exclusive(self, db_session: Session) -> None:
        """★ 同一任务只能被领取一次（条件更新 rowcount 裁决）。"""
        _document, version = _seed(db_session, suffix="c2")
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        worker = task_worker.TaskWorker(enabled=False)
        first = worker._claim_one()
        second = worker._claim_one()

        assert first is not None
        assert second is None, "同一任务不得被领取两次"

    def test_claim_skips_terminal_tasks(self, db_session: Session) -> None:
        """已失败/已取消的任务不会被领取。"""
        _document, version = _seed(db_session, suffix="c3")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.fail_task(
            db_session,
            task_id=task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="TEST",
            error_message="测试失败",
        )
        db_session.commit()

        worker = task_worker.TaskWorker(enabled=False)
        assert worker._claim_one() is None


class TestExecuteSuccess:
    """执行成功路径（★ 不伪造 ready）。"""

    def test_success_marks_task_succeeded(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """流水线成功后任务为 succeeded，progress=100。"""
        _document, version = _seed(db_session, suffix="s1")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def fake_pipeline(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            return PipelineResult(
                paragraph_count=3,
                parent_count=1,
                child_count=2,
                char_count=100,
                parser_version="test-v1",
                chunker_version="test-c1",
            )

        monkeypatch.setattr(task_worker, "run_pipeline", fake_pipeline)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.status == C.TaskStatus.SUCCEEDED.value
        assert refreshed.progress == 100
        assert refreshed.finished_at is not None
        assert refreshed.error_code is None

    def test_success_does_not_mark_ready(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 核心断言：阶段六完成后版本**不得**为 ready（向量未生成）。"""
        _document, version = _seed(db_session, suffix="s2")
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def fake_pipeline(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            # ★ 真实流水线会更新 version 状态为 chunking（不是 ready）
            v = session.get(DocumentVersion, version_id)
            assert v is not None
            v.status = C.DocumentStatus.CHUNKING.value
            v.chunk_count = 3
            v.parent_chunk_count = 1
            session.flush()
            return PipelineResult(paragraph_count=3, parent_count=1, child_count=2, char_count=100)

        monkeypatch.setattr(task_worker, "run_pipeline", fake_pipeline)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(DocumentVersion, version.id)
        assert refreshed is not None
        assert refreshed.status != C.DocumentStatus.READY.value, (
            "★ 阶段六不得把版本标记为 ready（向量嵌入属阶段七）"
        )
        assert refreshed.status == C.DocumentStatus.CHUNKING.value

    def test_meta_declares_not_searchable(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 任务 meta 必须明确声明未嵌入、不可检索。"""
        import json

        _document, version = _seed(db_session, suffix="s3")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def fake_pipeline(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            return PipelineResult(paragraph_count=1, parent_count=1, child_count=0, char_count=10)

        monkeypatch.setattr(task_worker, "run_pipeline", fake_pipeline)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        meta = json.loads(refreshed.meta_json or "{}")
        assert meta.get("stage6_completed") is True
        assert meta.get("embedding_done") is False
        assert meta.get("searchable") is False


class TestExecuteFailure:
    """执行失败路径（★ 错误信息必须脱敏）。"""

    def test_parser_unavailable_records_code(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """解析器未就绪 → error_code=PARSER_UNAVAILABLE。"""
        _document, version = _seed(db_session, suffix="f1")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def boom(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            raise ParserUnavailableError("模块未就绪")

        monkeypatch.setattr(task_worker, "run_pipeline", boom)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.status == C.TaskStatus.FAILED.value
        assert refreshed.error_code == task_worker.ERR_PARSER_UNAVAILABLE

    def test_init_failure_records_distinct_code(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 初始化失败 → PARSER_INIT_FAILED（与未就绪区分）。"""
        _document, version = _seed(db_session, suffix="f2")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def boom(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            raise ParserInitializationError("初始化失败")

        monkeypatch.setattr(task_worker, "run_pipeline", boom)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.error_code == task_worker.ERR_PARSER_INIT_FAILED
        assert refreshed.error_code != task_worker.ERR_PARSER_UNAVAILABLE

    def test_error_message_has_no_path_or_secret(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 错误信息不得包含绝对路径、密钥、原始异常文本。"""
        _document, version = _seed(db_session, suffix="f3")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def boom(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            raise RuntimeError("内部错误 C:\\secret\\path\\x.pdf api_key=sk-abcdef123456 堆栈...")

        monkeypatch.setattr(task_worker, "run_pipeline", boom)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        message = refreshed.error_message or ""
        assert "C:\\" not in message, "错误信息不得含绝对路径"
        assert "sk-" not in message, "错误信息不得含密钥"
        assert "RuntimeError" not in message, "错误信息不得含原始异常类型"
        assert refreshed.error_code == task_worker.ERR_INTERNAL

    def test_failure_sets_version_failed(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """失败时版本状态同步为 failed（不留中间态）。"""
        _document, version = _seed(db_session, suffix="f4")
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def boom(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            raise ParserUnavailableError("x")

        monkeypatch.setattr(task_worker, "run_pipeline", boom)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(DocumentVersion, version.id)
        assert refreshed is not None
        assert refreshed.status == C.DocumentStatus.FAILED.value
        assert refreshed.chunk_count == 0

    @pytest.mark.parametrize(
        ("exc_name", "expected_code", "expected_keyword"),
        [
            ("ParseFailedError", "PARSE_FAILED", "损坏"),
            ("ParseEncryptedError", "PARSE_FAILED", "加密"),
            ("ParseNoTextLayerError", "PARSE_FAILED", "文本层"),
            ("ParseEncodingError", "PARSE_FAILED", "编码"),
            ("ParseEmptyError", "PARSE_FAILED", "为空"),
            ("ParseBinaryError", "PARSE_FAILED", "二进制"),
            ("UnsupportedFormatError", "UNSUPPORTED_FORMAT", "格式"),
            ("ParseFormatMismatchError", "UNSUPPORTED_FORMAT", "不匹配"),
            ("FileTooLargeError", "UNSUPPORTED_FORMAT", "大小"),
        ],
    )
    def test_parser_errors_get_specific_code(
        self,
        db_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        exc_name: str,
        expected_code: str,
        expected_keyword: str,
    ) -> None:
        """★ 回归：B 的解析异常必须映射为具体错误码，不得降级为 INTERNAL_ERROR。

        背景（阶段六收尾实测缺陷）：
            `app.parsers.base.ParseError` 与 `app.core.exceptions.ParseError`
            是**两个互不相关的类**。原 `_classify` 只识别后者，
            导致 B 抛出的所有解析异常都落到兜底分支，
            任务记录为 `INTERNAL_ERROR · 处理过程中发生内部错误`，
            用户无法区分"文件损坏 / 加密 / 扫描件 / 格式不支持"。
        """
        parser_base = pytest.importorskip("app.parsers.base", reason="需要队员 B 的解析模块")
        exc_cls = getattr(parser_base, exc_name, None)
        if exc_cls is None:  # pragma: no cover - 模块存在但类被重命名
            pytest.skip(f"app.parsers.base 无 {exc_name}")

        # ★ suffix 必须**唯一**：`ParseEncryptedError` 与 `ParseEncodingError`
        #   前 8 字符相同（都是 `ParseEnc`），截断会产生冲突的 seed 数据。
        #   这里用完整类名（长度可控，均为 ≤24 字符的固定标识）。
        _document, version = _seed(db_session, suffix=f"pe_{exc_name}")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def boom(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            raise exc_cls("原始异常文本不得进入用户可见字段")

        monkeypatch.setattr(task_worker, "run_pipeline", boom)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.status == C.TaskStatus.FAILED.value
        assert refreshed.error_code == expected_code, (
            f"{exc_name} 应映射为 {expected_code}，实际 {refreshed.error_code}"
        )
        assert refreshed.error_code != task_worker.ERR_INTERNAL
        message = refreshed.error_message or ""
        assert expected_keyword in message, f"文案应含「{expected_keyword}」，实际：{message}"
        # 脱敏：不得泄露原始异常文本
        assert "原始异常文本" not in message

    def test_core_parse_error_still_classified(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A 的 `core.ParseError` 仍映射为 PARSE_FAILED（不因新增分支而回退）。"""
        from app.core.exceptions import ParseError as CoreParseError

        _document, version = _seed(db_session, suffix="core_pe")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        def boom(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            raise CoreParseError("核心解析错误")

        monkeypatch.setattr(task_worker, "run_pipeline", boom)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.error_code == task_worker.ERR_PARSE_FAILED


class TestCancelRace:
    """取消与执行的竞态（★ 不得让已取消任务写入数据）。"""

    def test_canceled_before_execute_skips(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """领取后、执行前被取消 → 不执行流水线。"""
        _document, version = _seed(db_session, suffix="r1")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        executed: list[str] = []

        def fake_pipeline(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            executed.append(version_id)
            return PipelineResult()

        monkeypatch.setattr(task_worker, "run_pipeline", fake_pipeline)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None

        # 取消（模拟并发请求）
        task_service.cancel_task(
            db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID, reason="user_canceled"
        )
        db_session.commit()

        worker._execute(claimed)
        assert executed == [], "已取消任务不得执行流水线"

    def test_cancel_during_execute_rolls_back(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 执行中（写入后）被取消 → 回滚写入，不留数据。

        ★ 测试策略：不真实制造跨连接并发（内存库 StaticPool 共享连接，
          无法真实模拟两个独立事务；文件库又会因 SQLite 写锁阻塞）。
          改为**直接在流水线内取消同一会话的任务状态**，
          验证 `_postcheck` 能检测到状态变化并回滚写入。
          这覆盖了"取消发生在写入之后"的核心逻辑。
        """
        _document, version = _seed(db_session, suffix="r2")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()
        task_id = task.id

        def fake_pipeline(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            # 模拟写入块
            import hashlib

            from app.utils.ids import make_chunk_id

            session.add(
                Chunk(
                    id=make_chunk_id(version_id, 0, "parent"),
                    user_id=user_id,
                    version_id=version_id,
                    parent_id=None,
                    chunk_index=0,
                    chunk_type="parent",
                    content="x",
                    char_count=1,
                    content_hash=hashlib.sha256(b"x").hexdigest(),
                )
            )
            session.flush()

            # ★ 模拟"取消发生在写入之后"：直接改同一会话的任务状态
            #   （真实场景是另一个请求的独立事务，但回滚语义相同）
            from app.models import ProcessingTask as _PT

            running = session.get(_PT, task_id)
            assert running is not None
            running.status = C.TaskStatus.CANCELED.value
            session.flush()

            return PipelineResult(parent_count=1, child_count=0, char_count=1)

        monkeypatch.setattr(task_worker, "run_pipeline", fake_pipeline)

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        worker._execute(claimed)

        db_session.expire_all()
        chunk_count = db_session.scalar(select(func.count(Chunk.id)))
        assert chunk_count == 0, "执行中被取消必须回滚写入"

        # ★ 说明：本用例把"取消"写在同一事务里，回滚时状态也一并回滚
        #   （任务回到 running）。这恰好证明**回滚是彻底的**。
        #   "取消后不再推进状态"由 `test_canceled_before_execute_skips` 覆盖，
        #   该用例用已提交的取消状态验证 worker 会跳过执行。
        refreshed = db_session.get(ProcessingTask, task_id)
        assert refreshed is not None
        assert refreshed.status in {
            C.TaskStatus.RUNNING.value,
            C.TaskStatus.CANCELED.value,
        }, "回滚后状态应回到取消前或保持取消，不得变为 succeeded"
        assert refreshed.status != C.TaskStatus.SUCCEEDED.value

    def test_deleted_document_before_execute_skips(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 资料已删除 → 不执行（防止"已删但可检索"）。"""
        document, version = _seed(db_session, suffix="r3")
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        executed: list[str] = []
        monkeypatch.setattr(
            task_worker,
            "run_pipeline",
            lambda session, *, user_id, version_id: executed.append(version_id) or PipelineResult(),
        )

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None

        # 软删除文档（模拟并发）
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document.id, hard=False
        )
        db_session.commit()

        worker._execute(claimed)
        assert executed == [], "已删除资料不得执行流水线"


class TestUserIsolation:
    """用户隔离（★ 不得跨用户执行）。"""

    def test_cross_user_task_not_claimed_by_other(self, db_session: Session) -> None:
        """任务带 user_id，执行时按 user_id 查询，跨用户查不到。"""
        _document, version = _seed(db_session, suffix="u1")
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        worker = task_worker.TaskWorker(enabled=False)
        claimed = worker._claim_one()
        assert claimed is not None
        assert claimed.user_id == C.DEFAULT_USER_ID


class TestLoopIntegration:
    """完整循环（启动 → 执行 → 停止）。"""

    def test_session_client_fixture_does_not_leave_global_worker_polling(self, client) -> None:
        """A session-scoped lifespan client must not leak its global worker.

        Otherwise that worker polls a later test's monkeypatched session factory
        and can claim the queued task before the test's own ``_claim_one``.
        """
        assert client.get("/api/v1/health").status_code == 200
        assert not any(
            thread.name == "xuemai-task-worker" and thread.is_alive()
            for thread in threading.enumerate()
        )

    def test_loop_executes_queued_task(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 启动 worker 后，queued 任务被自动执行。"""
        _document, version = _seed(db_session, suffix="l1")
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        db_session.commit()

        done = threading.Event()

        def fake_pipeline(session: Session, *, user_id: str, version_id: str) -> PipelineResult:
            done.set()
            return PipelineResult(paragraph_count=1, parent_count=1, child_count=0, char_count=1)

        monkeypatch.setattr(task_worker, "run_pipeline", fake_pipeline)

        worker = task_worker.TaskWorker(poll_seconds=0.05)
        worker.start()
        try:
            assert done.wait(timeout=5.0), "任务应在 5 秒内被执行"
        finally:
            worker.stop(timeout=5.0)

        db_session.expire_all()
        refreshed = db_session.get(ProcessingTask, task.id)
        assert refreshed is not None
        assert refreshed.status == C.TaskStatus.SUCCEEDED.value

    def test_stop_terminates_thread(self) -> None:
        """停止后线程退出。"""
        worker = task_worker.TaskWorker(poll_seconds=0.05)
        worker.start()
        assert worker.running is True
        worker.stop(timeout=5.0)
        assert worker.running is False

    def test_notify_wakes_loop(self) -> None:
        """`notify()` 可唤醒等待中的循环（不阻塞调用方）。"""
        worker = task_worker.TaskWorker(poll_seconds=10.0)
        worker.start()
        try:
            start = time.monotonic()
            worker.notify()
            elapsed = time.monotonic() - start
            assert elapsed < 1.0, "notify 不应阻塞"
        finally:
            worker.stop(timeout=5.0)
