"""Reciprocal Rank Fusion（RRF）融合。

★ 设计要点：
- 只基于**排名**融合，不使用原始分数（避免混合不同量纲）。
- 保留每个文档的命中来源（vector / bm25），便于解释与调试。
- 确定性排序：分数相同时按 doc_id 升序。
- 支持单路降级（只有一路有结果时正常工作）。

公式：`score(d) = Σ_i 1 / (k + rank_i(d))`
其中 `k` 为平滑常数，默认 60（设计文档确定的初始值，待后续调优）。

★ 分数语义（★ 必须遵守）：
  `rrf_score` 是**排名倒数之和**，其数值大小依赖于 `k`、参与融合的
  检索路数与各路的候选数量。
  **它不是概率，不是置信度，不得展示为百分比**（INV-4）。
  只有"同一批查询内相对大小"有意义，跨查询、跨配置的绝对值不可比较。

★ 阶段 5.5 修复 F-06：
  - 对 `k` 与 `top_k` 做显式边界校验，非法值不再静默产生异常结果。
  - 明确记录"标准 RRF"定位；自适应加权 RRF 为后续候选方案，
    需在独立调优集与测试集上验证，本模块**不**实现。
"""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_RRF_K = 60

# ★ 参数合法范围
MIN_RRF_K = 1
MAX_RRF_K = 1000


@dataclass
class RRFResult:
    """RRF 融合后的单条结果。

    Attributes:
        doc_id: 文档标识。
        rrf_score: RRF 融合分（**不是概率，不是置信度**）。
        sources: 命中来源，如 `{"vector": 1, "bm25": 3}`（值为原始排名）。
        rank: 融合后排名（从 1 开始）。
    """

    doc_id: str
    rrf_score: float
    sources: dict[str, int] = field(default_factory=dict)
    rank: int = 0


def rrf_fuse(
    ranked_lists: dict[str, list[str]],
    *,
    k: int = DEFAULT_RRF_K,
    top_k: int | None = None,
) -> list[RRFResult]:
    """融合多路排名列表。

    Args:
        ranked_lists: `{来源名: [doc_id, ...]}`，每个列表**按相关性降序**。
        k: RRF 平滑常数，默认 60，合法范围 [1, 1000]。
        top_k: 返回条数上限；None 表示全部，正整数。

    Returns:
        按 rrf_score 降序的结果列表。

    Examples:
        >>> rrf_fuse({"a": ["d1", "d2"], "b": ["d2"]}, k=60)
        [RRFResult(doc_id='d2', ...), RRFResult(doc_id='d1', ...)]

    ★ 注意：
        - 同一来源内重复的 doc_id 只计第一次出现的排名。
        - 空列表或空字典返回空结果。
        - `rrf_score` **不得**展示为百分比或"可信度"。
        - 非法 `k` 或 `top_k` 返回空列表（不抛异常，便于调用方降级）。
    """
    # ★ 参数边界校验
    if not isinstance(k, int) or isinstance(k, bool) or not (MIN_RRF_K <= k <= MAX_RRF_K):
        return []
    if top_k is not None and (not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0):
        return []

    if not ranked_lists:
        return []

    scores: dict[str, float] = {}
    sources: dict[str, dict[str, int]] = {}

    for source_name, doc_ids in ranked_lists.items():
        if not isinstance(doc_ids, list):
            continue
        seen: set[str] = set()
        for position, doc_id in enumerate(doc_ids, start=1):
            if not isinstance(doc_id, str) or not doc_id:
                continue
            if doc_id in seen:
                # 同一来源内重复只计首次
                continue
            seen.add(doc_id)
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + position)
            sources.setdefault(doc_id, {})[source_name] = position

    # 确定性排序：分数降序，同分按 doc_id 升序
    ordered = sorted(scores.items(), key=lambda x: (-x[1], x[0]))

    results: list[RRFResult] = []
    for rank, (doc_id, score) in enumerate(ordered, start=1):
        results.append(
            RRFResult(
                doc_id=doc_id,
                rrf_score=score,
                sources=sources.get(doc_id, {}),
                rank=rank,
            )
        )

    if top_k is not None:
        return results[:top_k]
    return results
