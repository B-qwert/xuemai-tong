"""Ollama Embedding 集成测试（★ 需要本地 Ollama 服务）。

★ 默认**跳过**，只有显式设置环境变量才运行：
   $env:XUEMAI_TEST_OLLAMA = "1"
   uv run pytest tests/integration -m integration

★ 这类测试不计入 CI，因为它们依赖本地服务与 GPU。

阶段五实测结果（2026-12-19）：
- 模型: qwen3-embedding:0.6b
- 维度: 1024
- 归一化: 是（L2 范数 ≈ 1.0）
- 推理设备: GPU（ollama ps 显示 100% GPU）
"""

from __future__ import annotations

import math
import os

import pytest
from app.rag.embedding import get_embedding_provider

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("XUEMAI_TEST_OLLAMA") != "1",
        reason="需要本地 Ollama 服务；设置 XUEMAI_TEST_OLLAMA=1 启用",
    ),
]


@pytest.fixture(scope="module")
def provider():
    """获取真实 Provider。"""
    return get_embedding_provider()


class TestRealEmbedding:
    """真实模型调用。"""

    def test_service_reachable(self, provider) -> None:
        """服务应可达且模型存在。"""
        h = provider.health()
        assert h["service_reachable"] is True
        assert h["model_present"] is True, f"模型 {h['model']} 不存在"

    def test_single_document(self, provider) -> None:
        """单条文档编码。"""
        r = provider.embed_documents(["梯度下降是一种优化算法"])
        assert r.count == 1
        assert r.dim > 0
        assert len(r.vectors[0]) == r.dim

    def test_batch_consistency(self, provider) -> None:
        """批量编码维度一致。"""
        texts = ["梯度下降", "矩阵分解", "贝叶斯公式", "二叉搜索树"]
        r = provider.embed_documents(texts)
        assert r.count == 4
        assert all(len(v) == r.dim for v in r.vectors)

    def test_dimension_is_stable(self, provider) -> None:
        """不同输入维度保持一致。"""
        r1 = provider.embed_documents(["短文本"])
        r2 = provider.embed_documents(["这是一段明显更长的文本，用于验证维度是否稳定"])
        assert r1.dim == r2.dim

    def test_normalized(self, provider) -> None:
        """输出应已 L2 归一化。"""
        r = provider.embed_documents(["验证归一化"])
        norm = math.sqrt(sum(v * v for v in r.vectors[0]))
        assert abs(norm - 1.0) < 1e-3
        assert r.normalized is True

    def test_no_nan_or_inf(self, provider) -> None:
        """向量不得含 NaN / Infinity。"""
        r = provider.embed_documents(["数值合法性检查"])
        for v in r.vectors[0]:
            assert not math.isnan(v)
            assert not math.isinf(v)

    def test_query_encoding(self, provider) -> None:
        """查询编码返回单向量。"""
        qv = provider.embed_query("什么是梯度下降")
        assert len(qv) == provider.dim or len(qv) > 0

    def test_semantic_similarity(self, provider) -> None:
        """语义相近的文本相似度应高于不相关文本。"""
        docs = provider.embed_documents(
            [
                "梯度下降沿负梯度方向迭代更新参数",
                "矩阵分解把矩阵表示为多个矩阵的乘积",
                "明清小说的艺术特色与叙事结构",
            ]
        )
        qv = provider.embed_query("梯度下降优化算法")

        def cos(a: list[float], b: list[float]) -> float:
            return sum(x * y for x, y in zip(a, b, strict=True))

        sim_related = cos(qv, docs.vectors[0])
        sim_unrelated = cos(qv, docs.vectors[2])
        assert sim_related > sim_unrelated, (
            f"相关文本相似度 {sim_related:.4f} 应高于不相关 {sim_unrelated:.4f}"
        )

    def test_order_preserved_in_batch(self, provider) -> None:
        """批量编码顺序与输入一致（用已知相关文本验证）。"""
        texts = [
            "梯度下降是一种优化算法",
            "贝叶斯公式描述条件概率",
            "二叉搜索树支持对数查找",
        ]
        r = provider.embed_documents(texts)
        qv = provider.embed_query("梯度下降")

        def cos(a: list[float], b: list[float]) -> float:
            return sum(x * y for x, y in zip(a, b, strict=True))

        sims = [cos(qv, v) for v in r.vectors]
        # 第一个文本应与查询最相关
        assert sims.index(max(sims)) == 0


class TestRealPerformance:
    """真实性能观测（不断言绝对阈值，只记录）。"""

    @pytest.mark.parametrize("n", [1, 4, 8])
    def test_batch_latency(self, provider, n: int) -> None:
        """批量编码应在合理时间内完成。"""
        import time

        texts = [f"性能测试文本编号 {i}" for i in range(n)]
        # 预热
        provider.embed_documents(["预热"])

        t0 = time.perf_counter()
        r = provider.embed_documents(texts)
        elapsed = (time.perf_counter() - t0) * 1000

        assert r.count == n
        # 宽松上限：单批不超过 10 秒（GPU 推理实测约 200-400ms）
        assert elapsed < 10_000, f"n={n} 耗时 {elapsed:.0f}ms 超出预期"
