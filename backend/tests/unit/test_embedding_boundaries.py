"""Embedding Provider 边界检查的阶段 5.5 修复验证。

★ 对应人工源码审核问题 F-07：
   - 批大小必须为合法正整数
   - 超时必须为合法正数
   - 返回向量数量与输入一致
   - 所有批次维度一致
   - 向量元素为有限数值
   - 零范数向量处理
   - 归一化状态判断基于全部向量（而非仅第一条）
   - 模型标签与实际配置一致
   - 空输入处理
   - 不泄露用户文本或密钥

★ 全部使用 MockTransport，不访问真实 Ollama。
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.rag.embedding.ollama_provider import (
    DEFAULT_QUERY_INSTRUCTION,
    EmbeddingResponseError,
    EmbeddingServiceError,
    OllamaEmbeddingProvider,
    build_query_text,
)

pytestmark = pytest.mark.unit


def provider(**kw: Any) -> OllamaEmbeddingProvider:
    """构造 Provider（默认参数）。"""
    return OllamaEmbeddingProvider(**kw)


def install_transport(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[int]:
    """安装 MockTransport 并返回调用计数列表。"""
    calls: list[int] = []

    def wrapper(request: httpx.Request) -> httpx.Response:
        calls.append(len(calls))
        return handler(request)

    original = httpx.Client

    def patched(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(wrapper)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched)
    return calls


def embed_response(
    vectors: list[list[float]], model: str = "qwen3-embedding:0.6b"
) -> dict[str, Any]:
    """构造 /api/embed 响应。"""
    return {"model": model, "embeddings": vectors}


class TestConstructorValidation:
    """★ 构造参数校验（F-07 核心）。"""

    @pytest.mark.parametrize("batch_size", [0, -1, -100])
    def test_invalid_batch_size(self, batch_size: int) -> None:
        """批大小必须为正整数。"""
        with pytest.raises(ValueError, match="batch_size"):
            provider(batch_size=batch_size)

    @pytest.mark.parametrize("batch_size", [1.5, "16", None, True])
    def test_non_int_batch_size(self, batch_size: object) -> None:
        """批大小必须是整数类型。"""
        with pytest.raises(ValueError, match="batch_size"):
            provider(batch_size=batch_size)  # type: ignore[arg-type]

    @pytest.mark.parametrize("timeout", [0, -1, -0.5])
    def test_invalid_timeout(self, timeout: float) -> None:
        """超时必须为正数。"""
        with pytest.raises(ValueError, match="timeout"):
            provider(timeout=timeout)

    @pytest.mark.parametrize("timeout", ["60", None, True])
    def test_non_numeric_timeout(self, timeout: object) -> None:
        """超时必须是数值。"""
        with pytest.raises(ValueError, match="timeout"):
            provider(timeout=timeout)  # type: ignore[arg-type]

    def test_empty_base_url(self) -> None:
        """服务地址不能为空。"""
        with pytest.raises(ValueError, match="base_url"):
            provider(base_url="   ")

    def test_empty_model(self) -> None:
        """模型名不能为空。"""
        with pytest.raises(ValueError, match="model"):
            provider(model="")

    def test_valid_construction(self) -> None:
        """合法参数可正常构造。"""
        p = provider(batch_size=8, timeout=30.0)
        assert p.batch_size == 8
        assert p.timeout == 30.0
        assert p.dim is None


class TestEmptyInput:
    """空输入处理。"""

    def test_empty_list_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 空列表直接返回空结果，不发请求。"""
        calls = install_transport(monkeypatch, lambda r: httpx.Response(200, json={}))
        result = provider().embed_documents([])
        assert result.count == 0
        assert result.dim == 0
        assert result.vectors == []
        assert calls == [], "空输入不得发起 HTTP 请求"

    def test_empty_query_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 空查询被拒绝。"""
        install_transport(monkeypatch, lambda r: httpx.Response(200, json={}))
        with pytest.raises(ValueError, match="查询不能为空"):
            provider().embed_query("")

    def test_whitespace_query_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """空白查询被拒绝。"""
        install_transport(monkeypatch, lambda r: httpx.Response(200, json={}))
        with pytest.raises(ValueError, match="查询不能为空"):
            provider().embed_query("   ")

    def test_blank_text_replaced_with_space(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """空白文本被替换为单空格后仍会请求。"""

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            n = len(body["input"])
            return httpx.Response(200, json=embed_response([[1.0, 0.0] for _ in range(n)]))

        install_transport(monkeypatch, handler)
        result = provider().embed_documents(["", "   ", "正常文本"])
        assert result.count == 3


class TestCountConsistency:
    """★ 返回向量数量与输入一致。"""

    def test_count_mismatch_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """返回条数少于输入 → 报错。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json=embed_response([[1.0, 0.0]])),
        )
        with pytest.raises(EmbeddingResponseError, match="条数"):
            provider().embed_documents(["文本一", "文本二"])

    def test_count_more_than_input_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """返回条数多于输入 → 报错。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(
                200, json=embed_response([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
            ),
        )
        with pytest.raises(EmbeddingResponseError, match="条数"):
            provider().embed_documents(["文本一"])

    def test_exact_count_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """条数一致时正常。"""

        def handler(request: httpx.Request) -> httpx.Response:
            n = len(json.loads(request.content)["input"])
            return httpx.Response(200, json=embed_response([[1.0, 0.0] for _ in range(n)]))

        install_transport(monkeypatch, handler)
        assert provider().embed_documents(["a", "b", "c"]).count == 3


class TestDimensionConsistency:
    """★ 所有批次维度一致。"""

    def test_batch_internal_inconsistency(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """同一批次内维度不一致 → 报错。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json=embed_response([[1.0, 0.0], [1.0, 0.0, 0.0]])),
        )
        with pytest.raises(EmbeddingResponseError, match="维度不一致"):
            provider().embed_documents(["a", "b"])

    def test_cross_batch_inconsistency(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 不同批次维度不一致 → 报错（由 dim 缓存保证）。"""
        state = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            n = len(json.loads(request.content)["input"])
            state["n"] += 1
            dim = 2 if state["n"] == 1 else 3
            return httpx.Response(200, json=embed_response([[1.0] * dim for _ in range(n)]))

        install_transport(monkeypatch, handler)
        with pytest.raises(EmbeddingResponseError, match="维度与首次调用不一致"):
            provider(batch_size=1).embed_documents(["a", "b"])


class TestFiniteValues:
    """★ 向量元素必须为有限数值。"""

    def test_nan_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """NaN 被拒绝。"""
        # ★ JSON 标准不允许 NaN，因此用原始字节构造响应
        body = b'{"model": "qwen3-embedding:0.6b", "embeddings": [[NaN, 1.0]]}'
        install_transport(monkeypatch, lambda r: httpx.Response(200, content=body))
        with pytest.raises(EmbeddingResponseError, match="NaN"):
            provider().embed_documents(["x"])

    def test_infinity_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Infinity 被拒绝。"""
        body = b'{"model": "qwen3-embedding:0.6b", "embeddings": [[Infinity, 1.0]]}'
        install_transport(monkeypatch, lambda r: httpx.Response(200, content=body))
        with pytest.raises(EmbeddingResponseError, match="Infinity"):
            provider().embed_documents(["x"])

    def test_empty_vector_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """空向量被拒绝。"""
        install_transport(monkeypatch, lambda r: httpx.Response(200, json=embed_response([[]])))
        with pytest.raises(EmbeddingResponseError, match="为空"):
            provider().embed_documents(["x"])


class TestNormalizationDetection:
    """★ 归一化判断基于全部向量。"""

    def test_all_normalized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """全部向量范数为 1 → normalized=True。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json=embed_response([[1.0, 0.0], [0.0, 1.0]])),
        )
        assert provider().embed_documents(["a", "b"]).normalized is True

    def test_one_not_normalized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 只要有一条未归一化，整体即为 False（旧实现只看第一条）。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(
                200,
                json=embed_response([[1.0, 0.0], [3.0, 4.0]]),  # 第二条范数为 5
            ),
        )
        assert provider().embed_documents(["a", "b"]).normalized is False

    def test_first_normalized_second_not(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 第一条归一化、第二条未归一化 → 整体 False。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json=embed_response([[0.0, 1.0], [10.0, 0.0]])),
        )
        assert provider().embed_documents(["a", "b"]).normalized is False

    def test_zero_norm_vector(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 零范数向量不被当作已归一化。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json=embed_response([[0.0, 0.0], [1.0, 0.0]])),
        )
        result = provider().embed_documents(["a", "b"])
        assert result.normalized is False, "零范数向量（范数 0）不等于归一化"

    def test_zero_norm_does_not_crash(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """零范数向量不导致除零异常。"""
        install_transport(
            monkeypatch, lambda r: httpx.Response(200, json=embed_response([[0.0, 0.0]]))
        )
        result = provider().embed_documents(["a"])
        assert result.count == 1


class TestModelLabelConsistency:
    """★ 模型标签与配置一致。"""

    def test_model_mismatch_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """服务端返回不同模型 → 报错。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(
                200, json=embed_response([[1.0, 0.0]], model="some-other-model")
            ),
        )
        with pytest.raises(EmbeddingResponseError, match="模型"):
            provider().embed_documents(["x"])

    def test_model_match_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """模型一致时正常。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(
                200, json=embed_response([[1.0, 0.0]], model="qwen3-embedding:0.6b")
            ),
        )
        assert provider().embed_documents(["x"]).count == 1

    def test_missing_model_field_tolerated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """响应缺 model 字段时使用配置值（向后兼容）。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json={"embeddings": [[1.0, 0.0]]}),
        )
        result = provider().embed_documents(["x"])
        assert result.model == "qwen3-embedding:0.6b"


class TestHTTPFailures:
    """HTTP 失败分类。"""

    def test_timeout_is_service_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """超时归类为服务错误。"""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.TimeoutException("timeout")

        install_transport(monkeypatch, handler)
        with pytest.raises(EmbeddingServiceError, match="超时"):
            provider().embed_documents(["x"])

    def test_connect_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """连接失败归类为服务错误。"""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        install_transport(monkeypatch, handler)
        with pytest.raises(EmbeddingServiceError, match="无法连接"):
            provider().embed_documents(["x"])

    def test_http_status_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """非 200 归类为响应错误。"""
        install_transport(monkeypatch, lambda r: httpx.Response(500))
        with pytest.raises(EmbeddingResponseError, match="状态码"):
            provider().embed_documents(["x"])

    def test_invalid_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """非法 JSON 归类为响应错误。"""
        install_transport(monkeypatch, lambda r: httpx.Response(200, content=b"not json"))
        with pytest.raises(EmbeddingResponseError, match="JSON"):
            provider().embed_documents(["x"])

    def test_missing_embeddings_field(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """缺 embeddings 字段报错。"""
        install_transport(monkeypatch, lambda r: httpx.Response(200, json={"model": "x"}))
        with pytest.raises(EmbeddingResponseError, match="embeddings"):
            provider().embed_documents(["x"])

    def test_embeddings_not_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """embeddings 不是列表报错。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json={"embeddings": "not-a-list"}),
        )
        with pytest.raises(EmbeddingResponseError, match="不是列表"):
            provider().embed_documents(["x"])


class TestQueryInstruction:
    """查询指令封装。"""

    def test_instruction_prepended(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 查询自动拼接指令前缀。"""
        captured: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            captured.extend(body["input"])
            return httpx.Response(200, json=embed_response([[1.0, 0.0]]))

        install_transport(monkeypatch, handler)
        provider().embed_query("什么是梯度")
        assert captured
        assert DEFAULT_QUERY_INSTRUCTION in captured[0]
        assert "什么是梯度" in captured[0]

    def test_empty_instruction_returns_query(self) -> None:
        """空指令原样返回。"""
        assert build_query_text("查询", "") == "查询"

    def test_document_not_prepended(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 文档侧不加指令前缀。"""
        captured: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            captured.extend(body["input"])
            n = len(body["input"])
            return httpx.Response(200, json=embed_response([[1.0, 0.0] for _ in range(n)]))

        install_transport(monkeypatch, handler)
        provider().embed_documents(["文档内容"])
        assert captured == ["文档内容"]


class TestPrivacy:
    """★ 不泄露用户文本或密钥。"""

    def test_error_message_no_user_text(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """错误信息不含用户输入文本。"""
        secret_text = "这是我的私密课程笔记内容"

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text=f"server saw: {secret_text}")

        install_transport(monkeypatch, handler)
        with pytest.raises(EmbeddingResponseError) as ei:
            provider().embed_documents([secret_text])
        assert secret_text not in str(ei.value)

    def test_no_authorization_header(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 请求不携带任何 Authorization 头。"""
        seen: list[dict[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(dict(request.headers))
            return httpx.Response(200, json=embed_response([[1.0, 0.0]]))

        install_transport(monkeypatch, handler)
        provider().embed_documents(["x"])
        assert seen
        assert "authorization" not in {k.lower() for k in seen[0]}

    def test_health_does_not_leak(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """健康检查结果不含敏感信息。"""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"models": [{"name": "qwen3-embedding:0.6b"}]})

        install_transport(monkeypatch, handler)
        status = provider().health()
        dumped = json.dumps(status)
        assert "sk-" not in dumped
        assert "Bearer" not in dumped


class TestHealth:
    """健康检查行为（回归确认）。"""

    def test_service_unreachable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """服务不可达 → error。"""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        install_transport(monkeypatch, handler)
        status = provider().health()
        assert status["status"] == "error"
        assert status["service_reachable"] is False

    def test_model_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """模型不存在 → degraded。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json={"models": [{"name": "other:latest"}]}),
        )
        status = provider().health()
        assert status["status"] == "degraded"
        assert status["model_present"] is False

    def test_model_present_not_verified(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """模型存在但未推理 → degraded。"""
        install_transport(
            monkeypatch,
            lambda r: httpx.Response(200, json={"models": [{"name": "qwen3-embedding:0.6b"}]}),
        )
        status = provider().health()
        assert status["status"] == "degraded"
        assert status["model_present"] is True
        assert status["note"] == "model_present_but_not_verified"
