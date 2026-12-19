"""BM25 中文检索封装。

★ 关键事实（阶段五实测 2026-12-19，阶段 5.5 修订）：

1. **无匹配必须返回空列表**（阶段 5.5 修复 F-05）。
   原实现直接对全部文档评分排序取 Top-K，即使查询词元与文档词元
   完全没有交集也会返回零分文档，污染 RRF 融合。
   现在先按**词元交集**筛选候选，无交集返回空列表。

2. **零分不等于无匹配**。
   真实命中的文档，其 BM25 分数可能恰好为 0（例如所有文档都含该词元时，
   IDF 项趋近 0）。这类文档**必须保留**。

3. **负分的产生原因（原描述不准确，已修正）**。
   旧注释称"词频低于平均时产生负分"，这不准确。
   `rank_bm25` 的 BM25Okapi 使用带 epsilon 平滑的 IDF：

       idf(t) = ln((N - df + 0.5) / (df + 0.5) + eps)

   当某词元出现在**超过半数文档**中（df > N/2）时，分子小于分母，
   IDF 变为**负值**，进而使该词元对总分的贡献为负。
   因此负分反映的是"该词元区分度极低"，与单个文档的词频高低无直接关系。

4. **不得**用 `score > 0` 判断结果有效性，也**不得**把分数当概率或置信度。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import jieba
from rank_bm25 import BM25Okapi

# 中文标点与常见无意义字符
_PUNCT_PATTERN = re.compile(r"[\s\u3000-\u303f\uff00-\uffef!-/:-@\[-`{-~]+")


def tokenize_zh(text: str) -> list[str]:
    """中文分词（jieba 精确模式 + 小写归一）。

    Args:
        text: 原始文本。

    Returns:
        词元列表。空文本返回空列表。

    Examples:
        >>> tokenize_zh("梯度下降")  # doctest: +SKIP
        ['梯度', '下降']
    """
    if not text or not text.strip():
        return []
    cleaned = _PUNCT_PATTERN.sub(" ", text)
    tokens = [t.strip().lower() for t in jieba.lcut(cleaned)]
    return [t for t in tokens if t]


@dataclass(frozen=True)
class BM25Hit:
    """BM25 单条命中。

    Attributes:
        doc_id: 文档标识。
        score: BM25 原始分数（**可能为负，也可能为 0**）。
        rank: 排名（从 1 开始）。
    """

    doc_id: str
    score: float
    rank: int


class BM25Index:
    """基于 rank-bm25 的中文索引。

    ★ 分数语义：BM25 分数是**相对排序信号**，不是概率、不是置信度。
      同一查询下分数越高越相关；不同查询之间的分数**不可直接比较**。
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        """初始化。

        Args:
            k1: 词频饱和参数。
            b: 长度归一化参数。
        """
        self.k1 = k1
        self.b = b
        self._ids: list[str] = []
        self._tokens: list[list[str]] = []
        self._bm25: BM25Okapi | None = None

    def build(self, docs: list[tuple[str, str]]) -> None:
        """构建索引。

        Args:
            docs: `(doc_id, text)` 列表。
        """
        self._ids = [d[0] for d in docs]
        self._tokens = [tokenize_zh(d[1]) for d in docs]
        # rank_bm25 要求 corpus 非空；空语料时保持 _bm25 为 None
        if self._tokens and any(self._tokens):
            self._bm25 = BM25Okapi(self._tokens, k1=self.k1, b=self.b)
        else:
            self._bm25 = None

    @property
    def size(self) -> int:
        """文档数。"""
        return len(self._ids)

    def search(self, query: str, top_k: int = 10) -> list[BM25Hit]:
        """检索。

        Args:
            query: 查询文本。
            top_k: 返回条数（必须为正整数；非法值返回空列表）。

        Returns:
            按分数降序的命中列表。

            **空查询、空索引、无词元交集、非法 top_k 时返回空列表。**

        ★ 注意：返回值可能含**负分**，调用方**不得**过滤掉负分结果。
        ★ 阶段 5.5 修复 F-05：候选文档由**词元交集**确定，而非全量评分。
        """
        if self._bm25 is None or not self._ids:
            return []

        # ★ top_k 边界：非正整数直接返回空（不做静默纠正）
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0:
            return []

        q_tokens = tokenize_zh(query)
        if not q_tokens:
            return []

        # ★ 关键修复：只用**与查询有词元交集**的文档作为候选。
        #   无交集的文档即便被 BM25 打分为 0，也属于"未匹配"，必须排除，
        #   否则会进入 RRF 并污染融合结果。
        q_set = set(q_tokens)
        candidates = [idx for idx, doc_tokens in enumerate(self._tokens) if q_set & set(doc_tokens)]
        if not candidates:
            return []

        scores = self._bm25.get_scores(q_tokens)
        # 稳定排序：分数降序，分数相同按 doc_id 升序（保证确定性）
        # ★ 只对候选文档排序；真实命中但分数为 0 或负分的文档**保留**
        indexed = [(idx, float(scores[idx])) for idx in candidates]
        indexed.sort(key=lambda x: (-x[1], self._ids[x[0]]))

        hits: list[BM25Hit] = []
        for rank, (idx, score) in enumerate(indexed[:top_k], start=1):
            hits.append(BM25Hit(doc_id=self._ids[idx], score=score, rank=rank))
        return hits

    def has_negative_scores(self, query: str) -> bool:
        """判断某查询是否会产生负分（用于验证与文档）。

        Args:
            query: 查询文本。

        Returns:
            是否存在负分结果。
        """
        if self._bm25 is None:
            return False
        q_tokens = tokenize_zh(query)
        if not q_tokens:
            return False
        scores = self._bm25.get_scores(q_tokens)
        return any(s < 0 for s in scores)

    def matching_doc_ids(self, query: str) -> list[str]:
        """返回与查询有词元交集的文档 ID（不含排序，供测试与调试）。

        Args:
            query: 查询文本。

        Returns:
            匹配的文档 ID 列表（按索引顺序）。
        """
        if self._bm25 is None or not self._ids:
            return []
        q_tokens = tokenize_zh(query)
        if not q_tokens:
            return []
        q_set = set(q_tokens)
        return [
            self._ids[i] for i, doc_tokens in enumerate(self._tokens) if q_set & set(doc_tokens)
        ]
