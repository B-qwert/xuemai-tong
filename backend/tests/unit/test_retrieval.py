"""BM25 与 RRF 单元测试（不依赖外部服务）。"""

from __future__ import annotations

import pytest
from app.rag.retrieval.bm25 import BM25Hit, BM25Index, tokenize_zh
from app.rag.retrieval.rrf import DEFAULT_RRF_K, RRFResult, rrf_fuse


class TestTokenizer:
    """jieba 中文分词。"""

    @pytest.mark.parametrize(
        ("text", "expected_parts"),
        [
            ("梯度下降", ["梯度", "下降"]),
            ("矩阵分解", ["矩阵", "分解"]),
            ("贝叶斯公式", ["贝叶斯", "公式"]),
        ],
    )
    def test_chinese_terms(self, text: str, expected_parts: list[str]) -> None:
        """常见术语应被正确切分。"""
        tokens = tokenize_zh(text)
        assert tokens == expected_parts

    def test_mixed_chinese_english(self) -> None:
        """中英混合应保留英文小写。"""
        tokens = tokenize_zh("SQL 查询")
        assert "sql" in tokens
        assert "查询" in tokens

    @pytest.mark.parametrize("text", ["", "   ", "！！！", "\n\t"])
    def test_empty_and_punctuation(self, text: str) -> None:
        """空文本与纯标点应返回空列表。"""
        assert tokenize_zh(text) == []

    def test_numbers_kept(self) -> None:
        """数字应保留。"""
        assert "123" in tokenize_zh("123 456")


class TestBM25Index:
    """BM25 索引与检索。"""

    @pytest.fixture
    def index(self) -> BM25Index:
        """构建测试索引。"""
        idx = BM25Index()
        idx.build(
            [
                ("d1", "梯度下降是一种优化算法"),
                ("d2", "矩阵分解用于降维"),
                ("d3", "贝叶斯公式描述条件概率"),
            ]
        )
        return idx

    def test_build_size(self, index: BM25Index) -> None:
        """索引大小正确。"""
        assert index.size == 3

    def test_search_returns_hits(self, index: BM25Index) -> None:
        """检索返回命中列表。

        ★ 阶段 5.5 修复：只有**与查询有词元交集**的文档才返回。
          语料中「梯度下降」只出现在 d1，因此只应有 1 条命中。
          （旧实现会对全部文档评分并返回 2 条，含无关文档，属缺陷。）
        """
        hits = index.search("梯度下降", top_k=2)
        assert len(hits) == 1, "只有 d1 与查询有词元交集"
        assert all(isinstance(h, BM25Hit) for h in hits)
        assert hits[0].doc_id == "d1"

    def test_rank_starts_at_one(self, index: BM25Index) -> None:
        """排名从 1 开始且连续。"""
        hits = index.search("梯度", top_k=3)
        assert [h.rank for h in hits] == list(range(1, len(hits) + 1))

    def test_empty_query_returns_empty(self, index: BM25Index) -> None:
        """空查询返回空列表。"""
        assert index.search("") == []
        assert index.search("   ") == []

    def test_no_match_returns_empty(self, index: BM25Index) -> None:
        """★ 无匹配返回空列表。

        ★ 阶段 5.5 修复：旧实现在无词元交集时仍返回零分文档，
          会污染 RRF 融合。现在必须返回空列表。
        """
        hits = index.search("量子纠缠", top_k=3)
        assert hits == [], f"无匹配必须返回空列表，实际 {[h.doc_id for h in hits]}"

    def test_deterministic_order(self, index: BM25Index) -> None:
        """相同查询多次执行结果一致。"""
        a = [(h.doc_id, h.score) for h in index.search("梯度", top_k=3)]
        b = [(h.doc_id, h.score) for h in index.search("梯度", top_k=3)]
        assert a == b

    def test_empty_corpus(self) -> None:
        """空语料检索返回空列表，不崩溃。"""
        idx = BM25Index()
        idx.build([])
        assert idx.search("任意") == []

    def test_negative_score_documented(self) -> None:
        """★ 验证 BM25 可能出现负分（不是断言一定出现，而是断言不崩溃且保留）。

        rank_bm25 的 BM25Okapi 在词频低于平均时会产生负 IDF。
        本测试用高频词构造场景，验证负分**不被过滤**。
        """
        idx = BM25Index()
        # 让"常见"出现在所有文档中 → 其 IDF 可能为负
        idx.build(
            [
                ("a", "常见 词 独特甲"),
                ("b", "常见 词 独特乙"),
                ("c", "常见 词 独特丙"),
            ]
        )
        hits = idx.search("常见", top_k=3)
        # 无论正负，都必须返回 3 条（不得因负分被过滤）
        assert len(hits) == 3
        # 分数可以为负，这是正常行为
        scores = [h.score for h in hits]
        assert all(isinstance(s, float) for s in scores)

    def test_has_negative_scores_api(self) -> None:
        """has_negative_scores 辅助方法可用。"""
        idx = BM25Index()
        idx.build([("a", "文本"), ("b", "文本")])
        # 不崩溃即可，返回值类型为 bool
        assert isinstance(idx.has_negative_scores("文本"), bool)


class TestRRF:
    """Reciprocal Rank Fusion。"""

    def test_basic_fusion(self) -> None:
        """两路融合，共同命中的文档应排前。"""
        result = rrf_fuse({"a": ["d1", "d2"], "b": ["d2", "d1"]}, k=60)
        assert {r.doc_id for r in result} == {"d1", "d2"}
        # 两路排名和为 1+2=3，分数相同 → 按 doc_id 升序
        assert [r.doc_id for r in result] == ["d1", "d2"]

    def test_score_formula(self) -> None:
        """分数应等于 Σ 1/(k+rank)。"""
        result = rrf_fuse({"a": ["x"]}, k=60)
        assert result[0].rrf_score == pytest.approx(1.0 / 61)

    def test_dual_source_higher_score(self) -> None:
        """同时被两路命中的文档分数更高。"""
        result = rrf_fuse(
            {"vector": ["a", "b"], "bm25": ["b", "a"]},
            k=60,
        )
        by_id = {r.doc_id: r.rrf_score for r in result}
        single = rrf_fuse({"vector": ["c"]}, k=60)[0].rrf_score
        assert by_id["a"] > single
        assert by_id["b"] > single

    def test_sources_recorded(self) -> None:
        """应记录每个文档的命中来源与排名。"""
        result = rrf_fuse({"vector": ["a"], "bm25": ["a"]}, k=60)
        assert result[0].sources == {"vector": 1, "bm25": 1}

    def test_missing_in_one_list(self) -> None:
        """只在一路出现的文档也应被保留。"""
        result = rrf_fuse({"vector": ["a"], "bm25": ["b"]}, k=60)
        assert {r.doc_id for r in result} == {"a", "b"}

    def test_duplicate_in_same_list_counted_once(self) -> None:
        """同一来源内重复的 doc_id 只计首次排名。"""
        result = rrf_fuse({"a": ["x", "x", "x"]}, k=60)
        assert len(result) == 1
        assert result[0].rrf_score == pytest.approx(1.0 / 61)

    def test_empty_inputs(self) -> None:
        """空输入返回空结果。"""
        assert rrf_fuse({}) == []
        assert rrf_fuse({"a": []}) == []

    def test_single_source_degradation(self) -> None:
        """单路检索应正常工作（降级场景）。"""
        result = rrf_fuse({"vector": ["a", "b", "c"]}, k=60)
        assert [r.doc_id for r in result] == ["a", "b", "c"]
        assert all(r.sources == {"vector": r.rank} for r in result)

    def test_top_k_truncation(self) -> None:
        """top_k 截断生效。"""
        result = rrf_fuse({"a": ["1", "2", "3", "4"]}, k=60, top_k=2)
        assert len(result) == 2

    def test_deterministic(self) -> None:
        """确定性：相同输入多次执行结果一致。"""
        lists = {"a": ["x", "y", "z"], "b": ["z", "y", "x"]}
        r1 = [(r.doc_id, r.rrf_score) for r in rrf_fuse(lists, k=60)]
        r2 = [(r.doc_id, r.rrf_score) for r in rrf_fuse(lists, k=60)]
        assert r1 == r2

    def test_default_k(self) -> None:
        """默认 k 为 60。"""
        assert DEFAULT_RRF_K == 60

    def test_result_is_dataclass(self) -> None:
        """返回类型为 RRFResult。"""
        result = rrf_fuse({"a": ["x"]}, k=60)
        assert isinstance(result[0], RRFResult)

    def test_does_not_mix_raw_scores(self) -> None:
        """★ RRF 只使用排名，不使用原始分数（输入只有 doc_id 列表）。"""
        # 即使两路列表长度悬殊，分数也只取决于排名
        r = rrf_fuse({"short": ["x"], "long": ["y", "z", "x"]}, k=60)
        by_id = {i.doc_id: i.rrf_score for i in r}
        # x 在 short 排 1，在 long 排 3 → 1/61 + 1/63
        assert by_id["x"] == pytest.approx(1 / 61 + 1 / 63)
        # y 只在 long 排 1 → 1/61
        assert by_id["y"] == pytest.approx(1 / 61)
