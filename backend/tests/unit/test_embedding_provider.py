"""Embedding Provider 单元测试（不依赖真实 Ollama）。

★ 全部使用 Mock，默认 pytest 运行不接触外部服务。
★ 真实 Ollama 的集成测试见 tests/integration/test_ollama_integration.py。
"""

from __future__ import annotations

import math
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.rag.embedding.ollama_provider import (
    DEFAULT_QUERY_INSTRUCTION,
    EmbeddingResponseError,
    EmbeddingServiceError,
    OllamaEmbeddingProvider,
    build_query_text,
)


def _fake_embed_response(texts: list[str], dim: int = 8) -> dict[str, Any]:
    """构造假的 /api/embed 响应。"""
    return {
        "model": "qwen3-embedding:0.6b",
        "embeddings": [[0.1] * dim for _ in texts],
        "total_duration": 1000,
        "load_duration": 0,
        "prompt_eval_count": len(texts),
    }


class TestQueryInstruction:
    """查询指令封装。"""

    def test_build_with_default_instruction(self) -> None:
        """默认应拼接中文指令前缀。"""
        result = build_query_text("什么是梯度下降")
        assert result.startswith(DEFAULT_QUERY_INSTRUCTION)
        assert result.endswith("什么是梯度下降")

    def test_build_with_empty_instruction(self) -> None:
        """空指令时原样返回。"""
        assert build_query_text("问题", "") == "问题"

    def test_build_with_custom_instruction(self) -> None:
        """自定义指令生效。"""
        assert build_query_text("Q", "前缀：") == "前缀：Q"


class TestEmptyInput:
    """空输入处理。"""

    def test_empty_list_returns_empty_result(self) -> None:
        """空列表应返回空结果，不发请求。"""
        p = OllamaEmbeddingProvider()
        with patch.object(p, "_post_embed") as mock_post:
            result = p.embed_documents([])
        mock_post.assert_not_called()
        assert result.count == 0
        assert result.dim == 0

    def test_blank_texts_replaced(self) -> None:
        """空白文本应被替换为空格而非报错。"""
        p = OllamaEmbeddingProvider()

        def fake_post(inputs: list[str]) -> dict[str, Any]:
            # 确认没有空字符串传给服务
            assert all(t.strip() or t == " " for t in inputs)
            return _fake_embed_response(inputs)

        with patch.object(p, "_post_embed", side_effect=fake_post):
            result = p.embed_documents(["", "   ", "正常文本"])
        assert result.count == 3


class TestValidation:
    """响应校验。"""

    def test_nan_rejected(self) -> None:
        """含 NaN 的向量应被拒绝。"""
        p = OllamaEmbeddingProvider()
        bad = {"embeddings": [[0.1, float("nan"), 0.3]], "model": "qwen3-embedding:0.6b"}

        with (
            patch.object(p, "_post_embed", return_value=bad),
            pytest.raises(EmbeddingResponseError, match="NaN"),
        ):
            p.embed_documents(["x"])

    def test_infinity_rejected(self) -> None:
        """含 Infinity 的向量应被拒绝。"""
        p = OllamaEmbeddingProvider()
        bad = {"embeddings": [[0.1, float("inf")]], "model": "qwen3-embedding:0.6b"}

        with (
            patch.object(p, "_post_embed", return_value=bad),
            pytest.raises(EmbeddingResponseError, match="Infinity"),
        ):
            p.embed_documents(["x"])

    def test_empty_vector_rejected(self) -> None:
        """空向量应被拒绝。"""
        p = OllamaEmbeddingProvider()
        with (
            patch.object(
                p, "_post_embed", return_value={"embeddings": [[]], "model": "qwen3-embedding:0.6b"}
            ),
            pytest.raises(EmbeddingResponseError, match="为空"),
        ):
            p.embed_documents(["x"])

    def test_count_mismatch_rejected(self) -> None:
        """返回条数与输入不一致应被拒绝。"""
        p = OllamaEmbeddingProvider()
        with (
            patch.object(
                p,
                "_post_embed",
                return_value={"embeddings": [[0.1] * 4], "model": "qwen3-embedding:0.6b"},
            ),
            pytest.raises(EmbeddingResponseError, match="条数"),
        ):
            p.embed_documents(["a", "b"])

    def test_dimension_inconsistency_rejected(self) -> None:
        """批次内维度不一致应被拒绝。"""
        p = OllamaEmbeddingProvider()
        bad = {"embeddings": [[0.1] * 4, [0.2] * 5], "model": "qwen3-embedding:0.6b"}
        with (
            patch.object(p, "_post_embed", return_value=bad),
            pytest.raises(EmbeddingResponseError, match="维度不一致"),
        ):
            p.embed_documents(["a", "b"])

    def test_dimension_change_across_calls_rejected(self) -> None:
        """跨调用维度变化应被拒绝。"""
        p = OllamaEmbeddingProvider()
        with patch.object(p, "_post_embed", side_effect=lambda x: _fake_embed_response(x, dim=8)):
            p.embed_documents(["a"])

        with (
            patch.object(p, "_post_embed", side_effect=lambda x: _fake_embed_response(x, dim=16)),
            pytest.raises(EmbeddingResponseError, match="维度与首次调用不一致"),
        ):
            p.embed_documents(["b"])

    def test_missing_embeddings_field(self) -> None:
        """响应缺 embeddings 字段应被拒绝。"""
        p = OllamaEmbeddingProvider()
        with (
            patch.object(p, "_post_embed", return_value={"model": "qwen3-embedding:0.6b"}),
            pytest.raises(EmbeddingResponseError, match="embeddings"),
        ):
            p.embed_documents(["x"])


class TestHTTPErrors:
    """HTTP 层异常映射。"""

    def test_connect_error_maps_to_service_error(self) -> None:
        """连接失败 → EmbeddingServiceError。

        ★ 用 mock 模拟 ConnectError，不依赖真实网络环境
          （本机可能存在 HTTP 代理，直连 127.0.0.1:1 会被代理拦截返回 502）。
        """
        p = OllamaEmbeddingProvider()

        def raise_connect(*a: Any, **k: Any) -> None:
            raise httpx.ConnectError("connection refused")

        with (
            patch("httpx.Client.post", side_effect=raise_connect),
            pytest.raises(EmbeddingServiceError, match="无法连接"),
        ):
            p.embed_documents(["x"])

    def test_timeout_maps_to_service_error(self) -> None:
        """超时 → EmbeddingServiceError。"""
        p = OllamaEmbeddingProvider(timeout=0.001)

        def raise_timeout(*a: Any, **k: Any) -> None:
            raise httpx.TimeoutException("timeout")

        with (
            patch("httpx.Client.post", side_effect=raise_timeout),
            pytest.raises(EmbeddingServiceError, match="超时"),
        ):
            p.embed_documents(["x"])

    def test_non_200_maps_to_response_error(self) -> None:
        """非 200 → EmbeddingResponseError，且不含响应正文。"""
        p = OllamaEmbeddingProvider()

        class FakeResp:
            status_code = 500
            text = "secret internal error"

        with (
            patch("httpx.Client.post", return_value=FakeResp()),
            pytest.raises(EmbeddingResponseError, match="500") as ei,
        ):
            p.embed_documents(["x"])
        # ★ 错误信息不应含服务端正文
        assert "secret internal error" not in str(ei.value)


class TestOrderPreservation:
    """批量输入顺序一致性。"""

    def test_order_preserved(self) -> None:
        """输出向量顺序必须与输入严格一致。"""
        p = OllamaEmbeddingProvider()

        def fake_post(inputs: list[str]) -> dict[str, Any]:
            # 每个向量用输入文本长度作为首元素，便于识别
            return {
                "embeddings": [[float(len(t))] + [0.0] * 3 for t in inputs],
                "model": "qwen3-embedding:0.6b",
            }

        with patch.object(p, "_post_embed", side_effect=fake_post):
            result = p.embed_documents(["a", "bb", "ccc"])

        assert [v[0] for v in result.vectors] == [1.0, 2.0, 3.0]

    def test_batching_splits_correctly(self) -> None:
        """超过 batch_size 时应分批请求，且总顺序不变。"""
        p = OllamaEmbeddingProvider(batch_size=2)
        calls: list[int] = []

        def fake_post(inputs: list[str]) -> dict[str, Any]:
            calls.append(len(inputs))
            return {
                "embeddings": [[float(len(t))] + [0.0] * 3 for t in inputs],
                "model": "qwen3-embedding:0.6b",
            }

        with patch.object(p, "_post_embed", side_effect=fake_post):
            result = p.embed_documents(["a", "bb", "ccc", "dddd", "eeeee"])

        assert calls == [2, 2, 1]
        assert [v[0] for v in result.vectors] == [1.0, 2.0, 3.0, 4.0, 5.0]


class TestNormalizationDetection:
    """归一化检测。"""

    def test_normalized_detected(self) -> None:
        """L2 范数为 1 时应标记 normalized=True。"""
        p = OllamaEmbeddingProvider()
        v = 1.0 / math.sqrt(4)
        with patch.object(
            p,
            "_post_embed",
            return_value={"embeddings": [[v, v, v, v]], "model": "qwen3-embedding:0.6b"},
        ):
            result = p.embed_documents(["x"])
        assert result.normalized is True

    def test_unnormalized_detected(self) -> None:
        """范数明显不为 1 时应标记 normalized=False。"""
        p = OllamaEmbeddingProvider()
        with patch.object(
            p,
            "_post_embed",
            return_value={"embeddings": [[3.0, 4.0]], "model": "qwen3-embedding:0.6b"},
        ):
            result = p.embed_documents(["x"])
        assert result.normalized is False


class TestHealthCheck:
    """健康检查不得有副作用。"""

    def test_health_ok(self) -> None:
        """服务可达且模型存在 → ok。"""
        p = OllamaEmbeddingProvider()
        p._dim_cache = 1024  # 模拟已实测
        fake = {"models": [{"name": "qwen3-embedding:0.6b"}]}

        class FakeResp:
            status_code = 200

            def json(self) -> dict[str, Any]:
                return fake

        with patch("httpx.Client.get", return_value=FakeResp()):
            h = p.health()

        assert h["status"] == "ok"
        assert h["service_reachable"] is True
        assert h["model_present"] is True

    def test_health_model_missing(self) -> None:
        """模型不存在 → degraded + model_not_found。"""
        p = OllamaEmbeddingProvider()

        class FakeResp:
            status_code = 200

            def json(self) -> dict[str, Any]:
                return {"models": [{"name": "other:1b"}]}

        with patch("httpx.Client.get", return_value=FakeResp()):
            h = p.health()

        assert h["status"] == "degraded"
        assert h["error"] == "model_not_found"

    def test_health_unreachable(self) -> None:
        """服务不可达 → error（用 mock 模拟，避免代理干扰）。"""
        p = OllamaEmbeddingProvider()

        def raise_connect(*a: Any, **k: Any) -> None:
            raise httpx.ConnectError("connection refused")

        with patch("httpx.Client.get", side_effect=raise_connect):
            h = p.health()
        assert h["status"] == "error"
        assert h["service_reachable"] is False

    def test_health_does_not_infer(self) -> None:
        """健康检查不得触发 Embedding 推理（核心断言）。"""
        p = OllamaEmbeddingProvider()
        with (
            patch.object(p, "_post_embed") as mock_post,
            patch("httpx.Client.get", side_effect=Exception("unreachable")),
        ):
            p.health()
        mock_post.assert_not_called()


class TestLoggingPrivacy:
    """日志不得输出完整用户文本。"""

    def test_no_full_text_in_logs(self, caplog: pytest.LogCaptureFixture) -> None:
        """调用过程的日志不应包含完整输入文本。"""
        p = OllamaEmbeddingProvider()
        secret = "这是用户的私人笔记内容不应出现在日志中"
        with patch.object(p, "_post_embed", side_effect=lambda x: _fake_embed_response(x)):
            p.embed_documents([secret])

        assert secret not in caplog.text
