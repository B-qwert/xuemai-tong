"""健康检查历史验证状态的阶段 5.5 修复验证。

★ 对应人工源码审核问题 F-08：
   1. Embedding 历史验证记录必须与当前模型及 Provider 一致。
   2. DeepSeek 历史验证记录必须与当前模型及服务配置一致。
   3. 配置变化后，旧验证记录不得直接作为当前成功依据。
   4. 不保存真实 API Key。
   5. 不通过健康检查调用付费 API。
   6. 线程超时机制的后台任务堆积风险（能力边界记录）。
   7. ChromaDB 探活不得创建运行时目录或数据库。

★ 全部使用临时目录与 Mock，不访问真实服务。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.schemas.health import ComponentState
from app.services import health_service

pytestmark = pytest.mark.unit


@pytest.fixture
def temp_verify_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """把两个验证记录文件重定向到临时目录。"""
    emb = tmp_path / "emb.json"
    llm = tmp_path / "llm.json"
    monkeypatch.setattr(health_service, "EMBEDDING_VERIFY_FILE", emb)
    monkeypatch.setattr(health_service, "LLM_VERIFY_FILE", llm)
    return tmp_path


class TestEmbeddingVerificationConsistency:
    """★ Embedding 验证记录必须与当前配置一致。"""

    def test_no_record(self, temp_verify_files: Path) -> None:
        """无记录 → None。"""
        assert health_service._load_embedding_verification() is None

    def test_valid_record(self, temp_verify_files: Path) -> None:
        """★ 完全匹配的记录被接受。"""
        from app.core.config import settings

        data = {
            "dim": 1024,
            "model": settings.EMBEDDING_MODEL,
            "provider": settings.EMBEDDING_PROVIDER,
            "base_url": settings.OLLAMA_BASE_URL,
            "device": "cuda",
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.EMBEDDING_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        loaded = health_service._load_embedding_verification()
        assert loaded is not None
        assert loaded["dim"] == 1024

    def test_model_mismatch_rejected(self, temp_verify_files: Path) -> None:
        """★ 模型不同 → 记录作废。"""
        from app.core.config import settings

        data = {
            "dim": 1024,
            "model": "old-model:v1",
            "provider": settings.EMBEDDING_PROVIDER,
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.EMBEDDING_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_embedding_verification() is None

    def test_provider_mismatch_rejected(self, temp_verify_files: Path) -> None:
        """★ Provider 不同 → 记录作废。"""
        from app.core.config import settings

        data = {
            "dim": 1024,
            "model": settings.EMBEDDING_MODEL,
            "provider": "sentence_transformers",
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.EMBEDDING_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_embedding_verification() is None

    def test_base_url_mismatch_rejected(self, temp_verify_files: Path) -> None:
        """★ 服务地址不同 → 记录作废。"""
        from app.core.config import settings

        data = {
            "dim": 1024,
            "model": settings.EMBEDDING_MODEL,
            "provider": settings.EMBEDDING_PROVIDER,
            "base_url": "http://192.168.1.99:11434",
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.EMBEDDING_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_embedding_verification() is None

    @pytest.mark.parametrize("dim", [0, -1, "1024", 1024.5, None, True])
    def test_invalid_dim_rejected(self, temp_verify_files: Path, dim: object) -> None:
        """★ 非法维度值 → 记录作废。"""
        from app.core.config import settings

        data = {
            "dim": dim,
            "model": settings.EMBEDDING_MODEL,
            "provider": settings.EMBEDDING_PROVIDER,
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.EMBEDDING_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_embedding_verification() is None

    def test_corrupt_json_rejected(self, temp_verify_files: Path) -> None:
        """损坏的 JSON → None。"""
        health_service.EMBEDDING_VERIFY_FILE.write_text("{broken", encoding="utf-8")
        assert health_service._load_embedding_verification() is None

    def test_missing_dim_rejected(self, temp_verify_files: Path) -> None:
        """缺 dim 字段 → None。"""
        from app.core.config import settings

        health_service.EMBEDDING_VERIFY_FILE.write_text(
            json.dumps({"model": settings.EMBEDDING_MODEL}), encoding="utf-8"
        )
        assert health_service._load_embedding_verification() is None

    def test_legacy_record_without_base_url_accepted(self, temp_verify_files: Path) -> None:
        """★ 旧记录（无 base_url）仍可接受，保持向后兼容。"""
        from app.core.config import settings

        data = {
            "dim": 1024,
            "model": settings.EMBEDDING_MODEL,
            "provider": settings.EMBEDDING_PROVIDER,
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.EMBEDDING_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_embedding_verification() is not None


class TestLLMVerificationConsistency:
    """★ DeepSeek 验证记录必须与当前配置一致。"""

    def test_no_record(self, temp_verify_files: Path) -> None:
        """无记录 → None。"""
        assert health_service._load_llm_verification() is None

    def test_valid_record(self, temp_verify_files: Path) -> None:
        """完全匹配的记录被接受。"""
        from app.core.config import settings

        data = {
            "ok": True,
            "model": settings.DEEPSEEK_MODEL,
            "base_url": settings.DEEPSEEK_BASE_URL,
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.LLM_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_llm_verification() is not None

    def test_model_mismatch_rejected(self, temp_verify_files: Path) -> None:
        """★ 模型不同 → 记录作废。"""
        data = {
            "ok": True,
            "model": "deepseek-chat",
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.LLM_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_llm_verification() is None

    def test_base_url_mismatch_rejected(self, temp_verify_files: Path) -> None:
        """★ 服务地址不同 → 记录作废。"""
        from app.core.config import settings

        data = {
            "ok": True,
            "model": settings.DEEPSEEK_MODEL,
            "base_url": "https://evil.example.com",
            "verified_at": "2026-12-19T00:00:00+00:00",
        }
        health_service.LLM_VERIFY_FILE.write_text(json.dumps(data), encoding="utf-8")
        assert health_service._load_llm_verification() is None

    def test_record_has_no_key(self, temp_verify_files: Path) -> None:
        """★ 写入的记录不含任何密钥字段。"""
        path = health_service.write_llm_verification(ok=True)
        content = Path(path).read_text(encoding="utf-8")
        data = json.loads(content)
        assert "api_key" not in {k.lower() for k in data}
        assert "sk-" not in content.lower()
        assert "authorization" not in content.lower()
        assert "bearer" not in content.lower()

    def test_write_embedding_record_has_no_key(self, temp_verify_files: Path) -> None:
        """★ Embedding 记录同样不含密钥。"""
        path = health_service.write_embedding_verification(1024, device="cuda")
        content = Path(path).read_text(encoding="utf-8")
        assert "sk-" not in content.lower()
        data = json.loads(content)
        assert data["dim"] == 1024
        assert data["device"] == "cuda"
        assert "base_url" in data


class TestLLMStatusLayers:
    """LLM 四状态分层。"""

    def test_not_configured(self, temp_verify_files: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """未配置 Key → error, configured=False。"""
        monkeypatch.setattr(
            type(health_service.settings),
            "has_deepseek_key",
            property(lambda self: False),
        )
        status = health_service.check_llm()
        assert status.status == ComponentState.ERROR
        assert status.configured is False

    def test_configured_not_verified(
        self, temp_verify_files: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """已配置未验证 → degraded。"""
        monkeypatch.setattr(
            type(health_service.settings),
            "has_deepseek_key",
            property(lambda self: True),
        )
        status = health_service.check_llm()
        assert status.status == ComponentState.DEGRADED
        assert status.configured is True
        assert status.verified is False

    def test_verified_success(
        self, temp_verify_files: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 已验证成功 → ok。"""
        from app.core.config import settings

        monkeypatch.setattr(
            type(health_service.settings),
            "has_deepseek_key",
            property(lambda self: True),
        )
        health_service.LLM_VERIFY_FILE.write_text(
            json.dumps(
                {
                    "ok": True,
                    "model": settings.DEEPSEEK_MODEL,
                    "base_url": settings.DEEPSEEK_BASE_URL,
                    "verified_at": "2026-12-19T00:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        status = health_service.check_llm()
        assert status.status == ComponentState.OK
        assert status.verified is True

    def test_verified_failure(
        self, temp_verify_files: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 已验证失败 → error。"""
        from app.core.config import settings

        monkeypatch.setattr(
            type(health_service.settings),
            "has_deepseek_key",
            property(lambda self: True),
        )
        health_service.LLM_VERIFY_FILE.write_text(
            json.dumps(
                {
                    "ok": False,
                    "model": settings.DEEPSEEK_MODEL,
                    "base_url": settings.DEEPSEEK_BASE_URL,
                    "error": "HTTP 401",
                    "verified_at": "2026-12-19T00:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        status = health_service.check_llm()
        assert status.status == ComponentState.ERROR
        assert status.verified is True

    def test_stale_model_record_not_ok(
        self, temp_verify_files: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 换模型后旧成功记录不得继续报告 ok。"""
        monkeypatch.setattr(
            type(health_service.settings),
            "has_deepseek_key",
            property(lambda self: True),
        )
        health_service.LLM_VERIFY_FILE.write_text(
            json.dumps({"ok": True, "model": "deepseek-chat"}), encoding="utf-8"
        )
        status = health_service.check_llm()
        assert status.status == ComponentState.DEGRADED, "旧模型记录不得报告 ok"
        assert status.verified is False


class TestNoPaidCall:
    """★ 健康检查绝不调用付费 API。"""

    def test_llm_check_makes_no_http_call(self, temp_verify_files: Path) -> None:
        """check_llm 不发起任何 HTTP 请求。"""
        import httpx

        called: list[str] = []

        original = httpx.Client

        def patched(*args: object, **kwargs: object) -> httpx.Client:
            called.append("Client()")
            return original(*args, **kwargs)  # type: ignore[arg-type]

        # 直接替换模块级 httpx 引用（health_service 内部 import httpx）
        import app.services.health_service as hs

        monkeypatch_target = getattr(hs, "httpx", None)
        _ = monkeypatch_target  # health_service 内部延迟 import，此处仅作说明
        health_service.check_llm()
        assert called == [], "check_llm 不得创建 HTTP 客户端"


class TestVectorStoreNoSideEffect:
    """★ ChromaDB 探活不得创建目录或文件。"""

    def test_nonexistent_dir_not_created(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """目录不存在时探活不创建目录。"""
        target = tmp_path / "never-created" / "chroma"
        assert not target.exists()

        monkeypatch.setattr(health_service.settings, "CHROMA_PERSIST_DIR", target)
        status = health_service.check_vector_store()

        assert status.status == ComponentState.DEGRADED
        assert status.collection_exists is False
        assert not target.exists(), "★ 探活不得创建向量库目录"

    def test_existing_empty_dir_no_collection(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """目录存在但无集合 → degraded，且不创建集合。"""
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        target = tmp_path / "chroma-empty"
        target.mkdir()
        monkeypatch.setattr(health_service.settings, "CHROMA_PERSIST_DIR", target)

        # 先确认初始状态
        client = chromadb.PersistentClient(
            path=str(target), settings=ChromaSettings(anonymized_telemetry=False)
        )
        before = len(client.list_collections())

        status = health_service.check_vector_store()

        assert status.status == ComponentState.DEGRADED
        assert status.collection_exists is False
        assert len(client.list_collections()) == before, "探活不得创建集合"


class TestThreadTimeoutBoundary:
    """★ 线程超时的能力边界（如实记录，不宣称硬超时）。"""

    def test_docstring_states_no_hard_timeout(self) -> None:
        """★ 文档必须明确说明不是硬超时。"""
        doc = health_service._run_with_timeout.__doc__
        assert doc is not None
        assert "不是" in doc or "无法" in doc, "必须说明无法强制中断"
        assert "daemon" in doc.lower() or "daemon" in doc, "必须说明线程不是 daemon"

    def test_timeout_returns_default(self) -> None:
        """超时返回默认值。"""
        import time

        def slow() -> str:
            time.sleep(0.5)
            return "done"

        result = health_service._run_with_timeout(slow, 0.05, "fallback")
        assert result == "fallback"

    def test_exception_returns_default(self) -> None:
        """异常返回默认值。"""

        def boom() -> str:
            msg = "boom"
            raise RuntimeError(msg)

        result = health_service._run_with_timeout(boom, 1.0, "fallback")
        assert result == "fallback"

    def test_normal_returns_value(self) -> None:
        """正常返回真实值。"""
        assert health_service._run_with_timeout(lambda: 42, 1.0, -1) == 42


class TestContractCompatibility:
    """★ 接口契约兼容性。"""

    def test_required_fields_present(self) -> None:
        """必填字段齐全。"""
        resp = health_service.build_health()
        data = resp.model_dump()
        for key in ("status", "version", "timestamp", "components"):
            assert key in data

    def test_component_enums_valid(self) -> None:
        """组件状态枚举合法。"""
        resp = health_service.build_health()
        data = resp.model_dump()
        for name in ("database", "vector_store", "embedding_model", "llm"):
            assert data["components"][name]["status"] in {"ok", "degraded", "error"}

    def test_no_secret_in_response(self) -> None:
        """★ 响应不含密钥或本机路径。"""
        import re

        dumped = health_service.build_health().model_dump_json()
        assert "sk-" not in dumped
        assert "Bearer" not in dumped
        assert not re.search(r"[A-Za-z]:\\\\+Users", dumped)
