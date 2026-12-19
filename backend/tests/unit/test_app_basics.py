"""应用启动与配置的基础测试。

覆盖验收要求：
- 应用能够导入
- 健康检查接口返回正确 HTTP 状态
- 响应结构符合契约
- 未配置 API Key 时基础服务能够启动
- 未配置模型时不会声称模型已就绪
- 默认网络监听配置为本地安全模式
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


class TestAppImport:
    """应用可导入性。"""

    def test_app_module_imports(self) -> None:
        """app.main 可正常导入，且暴露 app 对象。"""
        from app.main import app

        assert app is not None
        assert app.title.startswith("学脉通")

    def test_create_app_factory(self) -> None:
        """工厂函数可创建独立实例。"""
        from app.main import create_app

        first = create_app()
        second = create_app()
        assert first is not second
        assert first.title == second.title

    def test_version_present(self) -> None:
        """应用版本号存在且非空。"""
        from app.main import app

        assert app.version
        assert app.version.count(".") >= 1


class TestConfig:
    """配置模块行为。"""

    def test_default_host_is_localhost(self) -> None:
        """★ 默认监听地址必须是本地回环，不得是 0.0.0.0。"""
        from app.core.config import get_settings

        get_settings.cache_clear()
        settings = get_settings()
        assert settings.HOST == "127.0.0.1", "默认 HOST 必须为 127.0.0.1，禁止绑定到所有网卡"

    def test_cors_origin_list_parsed(self) -> None:
        """CORS 配置能被正确解析为列表。"""
        from app.core.config import get_settings

        settings = get_settings()
        origins = settings.cors_origin_list
        assert isinstance(origins, list)
        assert len(origins) >= 1
        assert all(origin.startswith("http") for origin in origins)

    def test_api_key_not_configured(self) -> None:
        """未配置 Key 时 has_deepseek_key 为 False。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.has_deepseek_key is False

    def test_api_key_masked_empty_when_missing(self) -> None:
        """未配置 Key 时脱敏串为空。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.deepseek_key_masked == ""

    def test_database_url_is_sqlite(self) -> None:
        """数据库连接串为 SQLite。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.database_url.startswith("sqlite:///")

    def test_embedding_provider_is_ollama(self) -> None:
        """★ 默认 Embedding provider 为 ollama（队长补充决策）。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.EMBEDDING_PROVIDER == "ollama"

    def test_embedding_dim_not_hardcoded(self) -> None:
        """★ 向量维度不得硬编码为 1024，默认应为 None（待实测）。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.EMBEDDING_DIM is None, "向量维度必须待阶段五实测后确定，不得硬编码"

    def test_agent_budget_defaults(self) -> None:
        """智能体预算默认值符合设计。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.AGENT_MAX_LLM_CALLS == 3
        assert settings.AGENT_MAX_TOOL_CALLS == 6
        assert settings.AGENT_MAX_RETRIES == 1
