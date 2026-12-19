"""健康检查接口测试。

验证点：
1. HTTP 200
2. 响应结构符合 OpenAPI 契约（字段名、枚举值）
3. 未配置 Key → llm.configured = false, llm.status = error
4. 未装 chromadb → vector_store.status = degraded
5. 未验证模型 → embedding_model.status = degraded，不谎报 ok
6. 整体 status = degraded（因为组件未全部就绪）
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.services import health_service
from fastapi.testclient import TestClient

pytestmark = pytest.mark.api

HEALTH_PATH = "/api/v1/health"

REQUIRED_TOP_KEYS = {"status", "version", "timestamp", "components"}
REQUIRED_COMPONENTS = {"database", "vector_store", "embedding_model", "llm"}
VALID_COMPONENT_STATES = {"ok", "degraded", "error"}


class TestHealthEndpoint:
    """健康检查接口。"""

    def test_returns_200(self, client: TestClient) -> None:
        """契约约定：即使降级，HTTP 仍为 200。"""
        response = client.get(HEALTH_PATH)
        assert response.status_code == 200

    def test_top_level_structure(self, client: TestClient) -> None:
        """顶层字段与契约一致。"""
        payload = client.get(HEALTH_PATH).json()
        assert set(payload.keys()) == REQUIRED_TOP_KEYS

    def test_status_is_valid_enum(self, client: TestClient) -> None:
        """整体状态只能是 ok 或 degraded（契约 enum）。"""
        payload = client.get(HEALTH_PATH).json()
        assert payload["status"] in {"ok", "degraded"}

    def test_version_matches_app(self, client: TestClient) -> None:
        """version 字段与应用版本一致。"""
        from app.core.config import get_settings

        payload = client.get(HEALTH_PATH).json()
        assert payload["version"] == get_settings().APP_VERSION

    def test_timestamp_is_iso8601(self, client: TestClient) -> None:
        """timestamp 可被解析为时间。"""
        from datetime import datetime

        payload = client.get(HEALTH_PATH).json()
        parsed = datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))
        assert parsed.year >= 2026

    def test_all_four_components_present(self, client: TestClient) -> None:
        """四组件齐全。"""
        payload = client.get(HEALTH_PATH).json()
        assert set(payload["components"].keys()) == REQUIRED_COMPONENTS

    def test_each_component_has_valid_status(self, client: TestClient) -> None:
        """每个组件的 status 都是合法枚举值。"""
        components = client.get(HEALTH_PATH).json()["components"]
        for name, component in components.items():
            assert "status" in component, f"{name} 缺少 status 字段"
            assert component["status"] in VALID_COMPONENT_STATES, (
                f"{name}.status={component['status']} 不是合法值"
            )


class TestHealthHonesty:
    """★ 健康检查必须如实反映状态，不得谎报就绪。"""

    def test_llm_not_configured_reported(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """未配置 API Key 时，llm.configured 必须为 false 且 status=error。

        ★ 阶段五：本机 backend/.env 可能配置了真实 Key，
          因此测试必须显式模拟"未配置"状态，不能依赖环境。
        """
        monkeypatch.setattr(
            type(health_service.settings),
            "has_deepseek_key",
            property(lambda self: False),
        )
        llm = client.get(HEALTH_PATH).json()["components"]["llm"]
        assert llm["configured"] is False
        assert llm["status"] == "error"
        assert llm.get("error"), "未配置 Key 时必须给出 error 描述"

    def test_llm_error_does_not_leak_key(self, client: TestClient) -> None:
        """★ error 描述中不得包含密钥内容。"""
        llm = client.get(HEALTH_PATH).json()["components"]["llm"]
        error_text = (llm.get("error") or "").lower()
        assert "sk-" not in error_text
        assert "bearer" not in error_text

    def test_vector_store_not_ready(self, client: TestClient) -> None:
        """阶段四未安装 chromadb，vector_store 不得报告 ok。"""
        vs = client.get(HEALTH_PATH).json()["components"]["vector_store"]
        assert vs["status"] in {"degraded", "error"}
        assert vs["status"] != "ok", "未安装向量库时不得声称 ok"

    def test_embedding_status_reflects_verification(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """★ 阶段五：Embedding 状态必须与"是否有真实验证记录"一致。

        - 无验证记录 → degraded，且 dim 必须为 null（不得硬编码）
        - 有验证记录 → ok，且 dim 等于记录中的实测值
        """
        from app.services import health_service

        # 场景 A：无验证记录（模拟阶段四状态）
        monkeypatch.setattr(health_service, "EMBEDDING_VERIFY_FILE", tmp_path / "nonexistent.json")
        emb = client.get(HEALTH_PATH).json()["components"]["embedding_model"]
        # 若本机 Ollama 可达，状态为 degraded；不可达则为 error —— 都不是 ok
        assert emb["status"] != "ok", "无验证记录时不得声称 ok"
        assert emb["dim"] is None, "未实测时 dim 必须为 null，不得硬编码"

        # 场景 B：有验证记录
        vf = tmp_path / "verified.json"
        vf.write_text(
            json.dumps({"dim": 1024, "device": "cuda", "verified_at": "2026-12-19"}),
            encoding="utf-8",
        )
        monkeypatch.setattr(health_service, "EMBEDDING_VERIFY_FILE", vf)
        emb2 = client.get(HEALTH_PATH).json()["components"]["embedding_model"]
        # 若 Ollama 不可达则仍为 error；可达且模型存在才为 ok
        if emb2["status"] == "ok":
            assert emb2["dim"] == 1024
            assert emb2["verified"] is True

    def test_overall_status_degraded_in_stage4(self, client: TestClient) -> None:
        """阶段四整体状态必须是 degraded（组件未全部就绪）。"""
        payload = client.get(HEALTH_PATH).json()
        assert payload["status"] == "degraded", (
            "阶段四尚未安装 AI 依赖、未配置 Key，整体状态不得为 ok"
        )

    def test_database_reachable(self, client: TestClient) -> None:
        """SQLite 应可连接（表未创建是正常的）。"""
        db = client.get(HEALTH_PATH).json()["components"]["database"]
        assert db["status"] == "ok", f"SQLite 应可连接，实际: {db}"
        assert db["latency_ms"] is not None


class TestRootAndDocs:
    """根路径与文档入口。"""

    def test_root_returns_identity(self, client: TestClient) -> None:
        """根路径返回项目标识与入口。"""
        response = client.get("/")
        assert response.status_code == 200
        payload = response.json()
        assert payload["name"].startswith("学脉通")
        assert "health" in payload

    def test_openapi_schema_available(self, client: TestClient) -> None:
        """/openapi.json 可访问，且包含健康检查路径。"""
        response = client.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()
        assert HEALTH_PATH in schema["paths"]

    def test_docs_page_available(self, client: TestClient) -> None:
        """/docs 可访问。"""
        response = client.get("/docs")
        assert response.status_code == 200
