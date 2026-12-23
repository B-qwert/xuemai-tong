"""健康检查单元测试（对应 H-01 ~ H-06）。

★ 本文件**不依赖外部服务**：
   - 不连接真实 Ollama（用 monkeypatch 模拟）
   - 不调用真实 DeepSeek（只读配置文件）
   - 不创建真实 ChromaDB 集合（用临时目录 + 只读探测）
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from app.schemas.health import ComponentState
from app.services import health_service


@pytest.fixture(autouse=True)
def _restore_global_settings() -> object:
    """★ 恢复全局配置，避免测试间相互污染。

    本文件多个用例直接给 `health_service.settings` 的 `SQLITE_PATH` /
    `CHROMA_PERSIST_DIR` 赋临时路径（pydantic 模型允许属性赋值）。
    若不还原，后续依赖 lifespan 的测试会指向已删除的临时库
    （`unable to open database file`），或误读到本文件建出的向量集合。
    """
    original_db = health_service.settings.SQLITE_PATH
    original_chroma = health_service.settings.CHROMA_PERSIST_DIR
    try:
        yield
    finally:
        health_service.settings.SQLITE_PATH = original_db
        health_service.settings.CHROMA_PERSIST_DIR = original_chroma


class TestDatabaseHealth:
    """H-01：SQLite 初始化状态判定。"""

    def test_missing_tables_reports_not_initialized(self, tmp_path: Path) -> None:
        """空数据库应 initialized=False，并列出缺失表。"""
        db = tmp_path / "empty.db"
        health_service.settings.SQLITE_PATH = db

        status = health_service.check_database()

        assert status.status == ComponentState.OK  # 连接可用
        assert status.initialized is False
        assert status.tables == 0
        assert status.expected_tables == len(health_service.REQUIRED_TABLES)
        assert len(status.missing_tables) == len(health_service.REQUIRED_TABLES)

    def test_missing_columns_detected(self, tmp_path: Path) -> None:
        """表存在但缺关键列时，initialized 仍应为 False。"""
        from sqlalchemy import create_engine, text

        db = tmp_path / "partial.db"
        engine = create_engine(f"sqlite:///{db}")
        with engine.connect() as conn:
            # 只建 users 表，且故意缺少 created_at 列
            conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
            conn.commit()
        engine.dispose()

        health_service.settings.SQLITE_PATH = db
        status = health_service.check_database()

        assert status.status == ComponentState.OK
        assert status.initialized is False
        # users 表存在但缺列，所以不在 missing_tables 中
        assert "users" not in status.missing_tables
        assert len(status.missing_tables) == len(health_service.REQUIRED_TABLES) - 1

    def test_all_tables_present_reports_initialized(self, tmp_path: Path) -> None:
        """必要表及列齐全时，initialized=True。"""
        from sqlalchemy import create_engine, text

        db = tmp_path / "full.db"
        engine = create_engine(f"sqlite:///{db}")
        with engine.connect() as conn:
            for table, cols in health_service.REQUIRED_TABLES.items():
                cols_sql = ", ".join(f"{c} TEXT" for c in sorted(cols))
                conn.execute(text(f"CREATE TABLE {table} ({cols_sql})"))
            conn.commit()
        engine.dispose()

        health_service.settings.SQLITE_PATH = db
        status = health_service.check_database()

        assert status.status == ComponentState.OK
        assert status.initialized is True
        assert status.missing_tables == []

    def test_unreachable_path_reports_error(self, tmp_path: Path) -> None:
        """不可用路径应 status=error。"""
        # 指向一个目录而非文件，SQLite 无法打开
        bad = tmp_path / "a_directory"
        bad.mkdir()
        health_service.settings.SQLITE_PATH = bad

        status = health_service.check_database()

        assert status.status == ComponentState.ERROR
        assert status.initialized is False


class TestVectorStoreHealth:
    """H-02：ChromaDB 只读探活，不得有写入副作用。"""

    def test_probe_does_not_create_collection(self, tmp_path: Path) -> None:
        """探活前后集合数量必须不变（核心断言）。"""
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        persist = tmp_path / "chroma"
        persist.mkdir()
        original = health_service.settings.CHROMA_PERSIST_DIR

        # ★ ChromaDB 不允许同路径用不同 settings 建两个实例，
        #   因此测试端与服务端必须使用完全一致的 settings。
        common = ChromaSettings(anonymized_telemetry=False)

        # 探活前：集合数为 0
        health_service.settings.CHROMA_PERSIST_DIR = persist
        try:
            client_before = chromadb.PersistentClient(path=str(persist), settings=common)
            before = len(client_before.list_collections())
            status = health_service.check_vector_store()
            # 探活后：集合数仍为 0（★ 关键断言）
            client_after = chromadb.PersistentClient(path=str(persist), settings=common)
            after = len(client_after.list_collections())
        finally:
            health_service.settings.CHROMA_PERSIST_DIR = original

        assert before == after == 0
        assert status.collection_exists is False
        assert status.status == ComponentState.DEGRADED

    def test_existing_collection_reported(self, tmp_path: Path) -> None:
        """已存在的集合应被正确计数。"""
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        persist = tmp_path / "chroma2"
        persist.mkdir()
        client = chromadb.PersistentClient(
            path=str(persist), settings=ChromaSettings(anonymized_telemetry=False)
        )
        col = client.create_collection(
            name=health_service.settings.CHROMA_COLLECTION,
            metadata={"hnsw:space": "cosine"},
            embedding_function=None,
        )
        col.add(ids=["a"], embeddings=[[0.1, 0.2, 0.3]], documents=["x"])

        original = health_service.settings.CHROMA_PERSIST_DIR
        health_service.settings.CHROMA_PERSIST_DIR = persist
        try:
            status = health_service.check_vector_store()
        finally:
            health_service.settings.CHROMA_PERSIST_DIR = original

        assert status.status == ComponentState.OK
        assert status.count == 1
        assert status.collection_exists is True


class TestEmbeddingHealth:
    """H-03 / H-04：Ollama 状态分层与 dim 只在实测后填值。"""

    def test_service_unreachable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """服务不可达 → error。"""
        monkeypatch.setattr(
            health_service,
            "_run_with_timeout",
            lambda *a, **k: {"reachable": False, "ok": False, "reason": "x"},
        )
        status = health_service.check_embedding_model()

        assert status.status == ComponentState.ERROR
        assert status.service_reachable is False
        assert status.dim is None

    def test_model_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """服务可达但模型不存在 → degraded + model_present=False。"""
        monkeypatch.setattr(
            health_service,
            "_run_with_timeout",
            lambda *a, **k: {
                "reachable": True,
                "ok": True,
                "model_present": False,
                "available": ["other:1b"],
            },
        )
        status = health_service.check_embedding_model()

        assert status.status == ComponentState.DEGRADED
        assert status.service_reachable is True
        assert status.model_present is False
        assert status.dim is None
        assert status.error == "model_not_found"

    def test_model_present_but_not_verified(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """模型存在但无验证记录 → degraded + dim=None（H-04 关键断言）。"""
        monkeypatch.setattr(
            health_service,
            "_run_with_timeout",
            lambda *a, **k: {
                "reachable": True,
                "ok": True,
                "model_present": True,
                "available": [health_service.settings.EMBEDDING_MODEL],
            },
        )
        monkeypatch.setattr(health_service, "EMBEDDING_VERIFY_FILE", tmp_path / "nonexistent.json")
        status = health_service.check_embedding_model()

        assert status.status == ComponentState.DEGRADED
        assert status.model_present is True
        assert status.verified is False
        # ★ dim 只在实测后填值
        assert status.dim is None

    def test_verified_reports_dim(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """有验证记录时 → ok + 实测 dim。"""
        monkeypatch.setattr(
            health_service,
            "_run_with_timeout",
            lambda *a, **k: {
                "reachable": True,
                "ok": True,
                "model_present": True,
                "available": [health_service.settings.EMBEDDING_MODEL],
            },
        )
        vf = tmp_path / "verified.json"
        vf.write_text(
            json.dumps(
                {
                    "dim": 1024,
                    "device": "cuda",
                    "verified_at": "2026-12-19",
                    # ★ 阶段 5.5：记录必须与当前配置一致，否则视为未验证
                    "model": health_service.settings.EMBEDDING_MODEL,
                    "provider": health_service.settings.EMBEDDING_PROVIDER,
                    "base_url": health_service.settings.OLLAMA_BASE_URL,
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(health_service, "EMBEDDING_VERIFY_FILE", vf)

        status = health_service.check_embedding_model()

        assert status.status == ComponentState.OK
        assert status.dim == 1024
        assert status.verified is True
        assert status.device == "cuda"


class TestLLMHealth:
    """H-05：DeepSeek 四种状态。"""

    def test_not_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """未配置 Key → error + configured=False。"""
        monkeypatch.setattr(
            type(health_service.settings), "has_deepseek_key", property(lambda self: False)
        )
        status = health_service.check_llm()

        assert status.status == ComponentState.ERROR
        assert status.configured is False
        assert status.verified is False

    def test_configured_never_verified(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """已配置但从未验证 → degraded。"""
        monkeypatch.setattr(
            type(health_service.settings), "has_deepseek_key", property(lambda self: True)
        )
        monkeypatch.setattr(health_service, "LLM_VERIFY_FILE", tmp_path / "nonexistent.json")
        status = health_service.check_llm()

        assert status.status == ComponentState.DEGRADED
        assert status.configured is True
        assert status.verified is False

    def test_verified_success(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """验证成功记录 → ok。"""
        monkeypatch.setattr(
            type(health_service.settings), "has_deepseek_key", property(lambda self: True)
        )
        vf = tmp_path / "ok.json"
        vf.write_text(
            json.dumps({"ok": True, "model": "deepseek-flash", "verified_at": "2026-12-19"}),
            encoding="utf-8",
        )
        monkeypatch.setattr(health_service, "LLM_VERIFY_FILE", vf)

        status = health_service.check_llm()

        assert status.status == ComponentState.OK
        assert status.verified is True
        assert status.last_verified_at == "2026-12-19"

    def test_verified_failure(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """验证失败记录 → error，且错误信息不含密钥。"""
        monkeypatch.setattr(
            type(health_service.settings), "has_deepseek_key", property(lambda self: True)
        )
        vf = tmp_path / "fail.json"
        vf.write_text(
            json.dumps(
                {
                    "ok": False,
                    "error": "http_401",
                    "verified_at": "2026-12-19",
                    # ★ 阶段 5.5：记录必须与当前配置一致，否则视为未验证
                    "model": health_service.settings.DEEPSEEK_MODEL,
                    "base_url": health_service.settings.DEEPSEEK_BASE_URL,
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(health_service, "LLM_VERIFY_FILE", vf)

        status = health_service.check_llm()

        assert status.status == ComponentState.ERROR
        assert status.verified is True
        assert status.error == "http_401"
        # ★ 错误信息不得含密钥形态
        assert "sk-" not in (status.error or "")


class TestHealthTimeout:
    """H-06：单组件阻塞不得拖垮整体。"""

    def test_slow_component_does_not_block(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """人为制造慢组件，整体仍应在合理时间内返回。"""
        import time

        def slow_probe(func, timeout, default):
            # 模拟超时：直接返回 default，模拟"超时被截断"
            return default

        monkeypatch.setattr(health_service, "_run_with_timeout", slow_probe)

        start = time.perf_counter()
        resp = health_service.build_health()
        elapsed = time.perf_counter() - start

        assert resp is not None
        assert elapsed < 15.0  # 远小于无限等待

    def test_run_with_timeout_returns_default(self) -> None:
        """超时机制本身应返回 default 而不抛异常。"""
        import time

        def very_slow() -> str:
            time.sleep(5)
            return "done"

        result = health_service._run_with_timeout(very_slow, 0.1, "fallback")
        assert result == "fallback"

    def test_run_with_timeout_normal(self) -> None:
        """正常执行应返回真实结果。"""
        result = health_service._run_with_timeout(lambda: "ok", 1.0, "fallback")
        assert result == "ok"


class TestNoSensitiveLeak:
    """健康检查响应不得泄露敏感信息。"""

    def test_response_has_no_secret(self) -> None:
        """序列化后的响应不得包含密钥形态字符串。"""
        resp = health_service.build_health()
        dumped = resp.model_dump_json()

        assert "sk-" not in dumped
        # ★ 不得含本机绝对路径（用通用模式检测，避免测试文件自身写入本机路径）
        assert not re.search(r"[A-Za-z]:\\\\+Users", dumped), "响应含用户主目录路径"
        assert not re.search(r"[A-Za-z]:\\\\+[A-Za-z0-9_\-]+\\\\+", dumped), "响应含绝对路径"

    def test_response_contract_fields(self) -> None:
        """响应必须含契约要求的字段。"""
        resp = health_service.build_health()
        dumped = resp.model_dump()

        assert "status" in dumped
        assert "version" in dumped
        assert "timestamp" in dumped
        assert "components" in dumped
        for name in ["database", "vector_store", "embedding_model", "llm"]:
            assert name in dumped["components"]
            assert "status" in dumped["components"][name]
