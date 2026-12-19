"""BM25 与 RRF 的阶段 5.5 修复验证。

★ 对应人工源码审核问题：
   F-05 BM25 无匹配文档污染（原实现全量评分，零分文档进入 RRF）
   F-06 RRF 参数与融合边界

★ 全部为纯内存单元测试，不依赖 Ollama / 网络。
"""

from __future__ import annotations

import pytest
from app.rag.retrieval.bm25 import BM25Index, tokenize_zh
from app.rag.retrieval.rrf import DEFAULT_RRF_K, MAX_RRF_K, MIN_RRF_K, rrf_fuse

pytestmark = pytest.mark.unit


def build_index() -> BM25Index:
    """构造一个固定语料索引。"""
    idx = BM25Index()
    idx.build(
        [
            ("d1", "梯度下降是一种优化算法"),
            ("d2", "矩阵分解把矩阵表示为多个矩阵的乘积"),
            ("d3", "贝叶斯公式描述条件概率"),
            ("d4", "二叉搜索树支持对数时间查找"),
        ]
    )
    return idx


class TestBM25NoMatch:
    """★ 无匹配必须返回空列表（F-05 核心）。"""

    def test_no_token_overlap_returns_empty(self) -> None:
        """查询与所有文档无词元交集 → 空列表。"""
        idx = build_index()
        assert idx.search("量子纠缠") == []

    def test_no_match_does_not_return_zero_score_docs(self) -> None:
        """★ 无匹配时不得返回任何零分文档。

        ★ 注意：jieba 会把「的」等虚词切出来，可能与语料产生虚假交集。
          因此这里用**无虚词**的查询词，确保测试意图清晰。
        """
        idx = build_index()
        hits = idx.search("薛定谔猫态")
        assert hits == [], f"无匹配却返回了 {len(hits)} 条：{[h.doc_id for h in hits]}"

    def test_single_match(self) -> None:
        """只有一个文档匹配。"""
        idx = build_index()
        hits = idx.search("贝叶斯")
        assert len(hits) == 1
        assert hits[0].doc_id == "d3"

    def test_partial_match(self) -> None:
        """部分文档匹配，未匹配的不出现。"""
        idx = build_index()
        hits = idx.search("矩阵")
        ids = {h.doc_id for h in hits}
        assert ids == {"d2"}
        assert "d1" not in ids

    def test_multiple_matches(self) -> None:
        """多个文档匹配同一词元。"""
        idx = build_index()
        hits = idx.search("矩阵 概率")
        ids = {h.doc_id for h in hits}
        assert ids == {"d2", "d3"}

    def test_matching_doc_ids_helper(self) -> None:
        """辅助方法返回匹配集合。"""
        idx = build_index()
        assert idx.matching_doc_ids("梯度") == ["d1"]
        assert idx.matching_doc_ids("量子") == []


class TestBM25ZeroAndNegativeScores:
    """★ 真实匹配但分数为 0 或负的文档必须保留。"""

    def test_zero_score_match_is_kept(self) -> None:
        """★ 有效零分匹配不得被过滤。

        构造两篇都含同一词元的文档：df=2、N=2，
        IDF 项趋近 0，分数可能为 0，但**词元确实交集**，必须保留。
        """
        idx = BM25Index()
        idx.build([("a", "梯度下降"), ("b", "梯度上升")])
        hits = idx.search("梯度")
        assert len(hits) == 2, "两篇都含「梯度」，都必须返回"
        # 分数可以是 0 或负，不得因此被排除
        for h in hits:
            assert isinstance(h.score, float)

    def test_negative_score_match_is_kept(self) -> None:
        """★ 分数非正的匹配必须保留（不得用 score > 0 过滤）。

        ★ 实测说明：`rank_bm25` 的 BM25Okapi 使用 epsilon 平滑的 IDF，
          即便词元出现在全部文档中，IDF 也只是**趋近 0**而非必然为负。
          因此本测试断言的是"分数可以非正，但结果必须保留"，
          而不是"一定会出现负分"。
          真正可能出现负分的场景由 `has_negative_scores` 单独探测。
        """
        # 让某词元出现在超过半数文档中，制造负 IDF
        # ★ 语料刻意避免共用虚词，否则 jieba 会切出「的」「词」造成额外交集
        idx = BM25Index()
        idx.build(
            [
                ("a", "泛用 甲"),
                ("b", "泛用 乙"),
                ("c", "泛用 丙"),
                ("d", "泛用 丁"),
                ("e", "孤例"),
            ]
        )
        hits = idx.search("泛用")
        assert len(hits) == 4, "四篇都含「泛用」，都必须返回"
        # ★ 关键断言：低区分度词元的匹配结果**必须保留**，
        #   不得因为分数低（或为 0 / 负数）而被过滤掉。
        #   不断言分数符号，因为那取决于 rank_bm25 的平滑实现。
        assert all(isinstance(h.score, float) for h in hits)
        # 低区分度词元的分数应显著低于有区分度的词元
        rare_hits = idx.search("孤例")
        assert rare_hits, "「孤例」应能匹配到 e"
        assert rare_hits[0].score > hits[0].score, "低区分度词元的分数应低于高区分度词元"

    def test_zero_score_not_filtered(self) -> None:
        """★ 显式验证：分数恰好为 0 的匹配不会被过滤。"""
        idx = BM25Index()
        # 全部文档只含同一个词元 → IDF 趋近 0，分数极小甚至为 0
        idx.build([("a", "同词"), ("b", "同词")])
        hits = idx.search("同词")
        assert len(hits) == 2, "两篇都匹配，即使分数为 0 也必须返回"

    def test_has_negative_scores_detects(self) -> None:
        """负分检测方法可用。"""
        idx = BM25Index()
        idx.build([("a", "泛用 甲"), ("b", "泛用 乙"), ("c", "泛用 丙")])
        # 只断言返回布尔值，不断言具体结果（依赖实现细节）
        assert isinstance(idx.has_negative_scores("泛用"), bool)


class TestBM25Boundaries:
    """边界条件。"""

    def test_empty_query(self) -> None:
        """空查询返回空列表。"""
        idx = build_index()
        assert idx.search("") == []
        assert idx.search("   ") == []

    def test_empty_index(self) -> None:
        """空索引返回空列表。"""
        idx = BM25Index()
        idx.build([])
        assert idx.search("任意查询") == []
        assert idx.size == 0

    def test_index_with_all_empty_texts(self) -> None:
        """所有文档文本为空 → 索引不可用，返回空。"""
        idx = BM25Index()
        idx.build([("a", ""), ("b", "   ")])
        assert idx.search("任意") == []

    @pytest.mark.parametrize("top_k", [0, -1, -100])
    def test_invalid_top_k(self, top_k: int) -> None:
        """★ 非法 top_k 返回空列表（不静默纠正）。"""
        idx = build_index()
        assert idx.search("梯度", top_k=top_k) == []

    @pytest.mark.parametrize("top_k", [True, False, 1.5, "5", None])
    def test_non_int_top_k(self, top_k: object) -> None:
        """非整数 top_k 返回空列表。"""
        idx = build_index()
        assert idx.search("梯度", top_k=top_k) == []  # type: ignore[arg-type]

    def test_top_k_larger_than_corpus(self) -> None:
        """top_k 超过语料规模时返回全部匹配。"""
        idx = build_index()
        hits = idx.search("矩阵", top_k=100)
        assert len(hits) == 1

    def test_duplicate_doc_ids_in_corpus(self) -> None:
        """重复 ID 的语料：不崩溃，结果按 ID 确定性排序。"""
        idx = BM25Index()
        idx.build([("x", "梯度下降"), ("x", "梯度上升"), ("y", "矩阵")])
        hits = idx.search("梯度")
        assert len(hits) >= 1
        # 两次调用结果必须一致
        assert [h.doc_id for h in hits] == [h.doc_id for h in idx.search("梯度")]

    def test_deterministic_ordering(self) -> None:
        """★ 稳定排序：多次调用结果完全一致。"""
        idx = build_index()
        first = [(h.doc_id, round(h.score, 10)) for h in idx.search("矩阵 概率 梯度")]
        for _ in range(5):
            again = [(h.doc_id, round(h.score, 10)) for h in idx.search("矩阵 概率 梯度")]
            assert again == first

    def test_tie_broken_by_doc_id(self) -> None:
        """同分时按 doc_id 升序。"""
        idx = BM25Index()
        idx.build([("zz", "共同词"), ("aa", "共同词")])
        hits = idx.search("共同词")
        if len(hits) == 2 and hits[0].score == hits[1].score:
            assert hits[0].doc_id == "aa", "同分必须按 doc_id 升序"


class TestBM25Tokenizer:
    """分词行为（回归确认）。"""

    def test_empty(self) -> None:
        """空文本返回空列表。"""
        assert tokenize_zh("") == []
        assert tokenize_zh("   ") == []

    def test_chinese_split(self) -> None:
        """中文被切分。"""
        tokens = tokenize_zh("梯度下降")
        assert len(tokens) >= 1
        assert all(isinstance(t, str) for t in tokens)

    def test_lowercase_normalization(self) -> None:
        """英文转小写。"""
        assert tokenize_zh("HELLO") == ["hello"]


class TestRRFNoMatchDegradation:
    """★ 无匹配时 RRF 正确降级为向量检索（F-05 联动）。"""

    def test_bm25_empty_rrf_uses_vector_only(self) -> None:
        """BM25 返回空列表时，融合结果等于向量排名。"""
        idx = build_index()
        vector_ranked = ["d1", "d2", "d3", "d4"]
        bm25_ranked = [h.doc_id for h in idx.search("量子纠缠")]  # 空

        assert bm25_ranked == []
        fused = rrf_fuse({"vector": vector_ranked, "bm25": bm25_ranked}, k=60, top_k=10)
        assert [r.doc_id for r in fused] == vector_ranked

    def test_vector_order_preserved_when_bm25_empty(self) -> None:
        """★ 降级后顺序与纯向量完全一致。"""
        vector_ranked = ["a", "b", "c"]
        fused = rrf_fuse({"vector": vector_ranked, "bm25": []}, k=60)
        assert [r.doc_id for r in fused] == vector_ranked
        # 每个文档只来自 vector
        assert all(set(r.sources) == {"vector"} for r in fused)

    def test_both_empty(self) -> None:
        """两路都空 → 空结果。"""
        assert rrf_fuse({"vector": [], "bm25": []}) == []


class TestRRFBoundaries:
    """RRF 参数与融合边界（F-06）。"""

    def test_default_k(self) -> None:
        """默认 k 为 60。"""
        assert DEFAULT_RRF_K == 60

    @pytest.mark.parametrize("k", [0, -1, -60, MAX_RRF_K + 1, 100000])
    def test_invalid_k_returns_empty(self, k: int) -> None:
        """★ 非法 k 返回空列表。"""
        assert rrf_fuse({"a": ["d1"]}, k=k) == []

    @pytest.mark.parametrize("k", [True, 1.5, "60", None])
    def test_non_int_k_returns_empty(self, k: object) -> None:
        """非整数 k 返回空列表。"""
        assert rrf_fuse({"a": ["d1"]}, k=k) == []  # type: ignore[arg-type]

    @pytest.mark.parametrize("k", [MIN_RRF_K, 1, 60, MAX_RRF_K])
    def test_valid_k_range(self, k: int) -> None:
        """合法 k 正常工作。"""
        assert len(rrf_fuse({"a": ["d1"]}, k=k)) == 1

    @pytest.mark.parametrize("top_k", [0, -1, -10])
    def test_invalid_top_k_returns_empty(self, top_k: int) -> None:
        """★ 非法 top_k 返回空列表。"""
        assert rrf_fuse({"a": ["d1", "d2"]}, top_k=top_k) == []

    def test_top_k_none_returns_all(self) -> None:
        """top_k=None 返回全部。"""
        res = rrf_fuse({"a": ["d1", "d2", "d3"]}, top_k=None)
        assert len(res) == 3

    def test_empty_ranked_lists(self) -> None:
        """空字典返回空列表。"""
        assert rrf_fuse({}) == []

    def test_single_source(self) -> None:
        """单路检索正常工作。"""
        res = rrf_fuse({"vector": ["a", "b", "c"]})
        assert [r.doc_id for r in res] == ["a", "b", "c"]
        assert res[0].rrf_score > res[1].rrf_score > res[2].rrf_score

    def test_duplicate_ids_within_source(self) -> None:
        """★ 同一来源内重复 ID 只计首次排名。"""
        res = rrf_fuse({"a": ["d1", "d1", "d2"]})
        d1 = next(r for r in res if r.doc_id == "d1")
        assert d1.sources["a"] == 1, "重复 ID 应只计首次出现的排名"
        # d2 的排名是 3（按原始位置）
        d2 = next(r for r in res if r.doc_id == "d2")
        assert d2.sources["a"] == 3

    def test_sources_recorded(self) -> None:
        """★ 不同来源的命中记录完整。"""
        res = rrf_fuse({"vector": ["a", "b"], "bm25": ["b", "a"]}, k=60)
        by_id = {r.doc_id: r for r in res}
        assert by_id["a"].sources == {"vector": 1, "bm25": 2}
        assert by_id["b"].sources == {"vector": 2, "bm25": 1}

    def test_deterministic_ordering(self) -> None:
        """★ 确定性排序：同分按 doc_id 升序。"""
        # 构造两个文档分数完全相同的情况
        res = rrf_fuse({"a": ["z", "y"]}, k=60)
        assert [r.doc_id for r in res] == ["z", "y"]

        res2 = rrf_fuse({"a": ["z"], "b": ["y"]}, k=60)
        # z 与 y 分数相同，应按 doc_id 升序 → y 在前
        assert [r.doc_id for r in res2] == ["y", "z"]

    def test_repeated_calls_identical(self) -> None:
        """多次调用结果完全一致。"""
        data = {"vector": ["a", "b", "c"], "bm25": ["c", "b", "a"]}
        first = [(r.doc_id, round(r.rrf_score, 12)) for r in rrf_fuse(data, k=60)]
        for _ in range(5):
            assert [(r.doc_id, round(r.rrf_score, 12)) for r in rrf_fuse(data, k=60)] == first

    def test_rank_field_sequential(self) -> None:
        """rank 从 1 开始连续。"""
        res = rrf_fuse({"a": ["d1", "d2", "d3"]})
        assert [r.rank for r in res] == [1, 2, 3]

    def test_non_list_source_skipped(self) -> None:
        """来源值不是列表时跳过，不崩溃。"""
        res = rrf_fuse({"a": ["d1"], "bad": "not-a-list"})  # type: ignore[dict-item]
        assert [r.doc_id for r in res] == ["d1"]

    def test_non_string_ids_skipped(self) -> None:
        """非字符串 ID 被跳过。"""
        res = rrf_fuse({"a": ["d1", None, 123, ""]})  # type: ignore[list-item]
        assert [r.doc_id for r in res] == ["d1"]

    def test_score_is_not_probability(self) -> None:
        """★ RRF 分数不是概率：总和不为 1，且可大于 1。"""
        res = rrf_fuse({"a": ["d1", "d2"], "b": ["d1", "d2"]}, k=1)
        total = sum(r.rrf_score for r in res)
        # k=1 时每个文档得分 1/2 + 1/2 = 1.0，两个文档总和为 2
        assert total > 1.0, "RRF 分数不是概率分布，总和不应等于 1"

    def test_docstring_declares_not_confidence(self) -> None:
        """★ 模块文档必须声明分数不是置信度（INV-4）。"""
        import app.rag.retrieval.rrf as mod

        assert mod.__doc__ is not None
        assert "不是概率" in mod.__doc__ or "不得" in mod.__doc__
