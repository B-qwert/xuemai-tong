"""实验专用基线（不修改生产分块器，不调用真实模型）。

- ``fixed_chunks_from_document``：固定字符窗口分块，只在 evaluation 中使用；
- ``rrf_fuse``：与其他实验共用的 RRF 排名融合，语义与生产代码保持一致
  （RRF 分数不是概率/置信度，不得展示为百分比）。
"""

from __future__ import annotations

from typing import Any

from .mapping import ChunkRecord


def fixed_chunks_from_document(
    document: dict[str, Any],
    *,
    chunk_size: int = 400,
    overlap: int = 80,
    version_prefix: str = "evalfixed",
) -> list[dict[str, Any]]:
    """基于已解析文本的固定窗口分块。

    Args:
        document: 盘点中的资料对象，含 ``file_id``、``text``、``paragraphs``。
        chunk_size: 每个固定窗口的字符数。
        overlap: 相邻窗口重叠字符数，必须满足 0 <= overlap < chunk_size。
        version_prefix: 实验专用 ID 前缀，避免冒充生产 chunk_id。

    Returns:
        子块字典列表；每个块都带 ``eval_only=True``。
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap 必须满足 0 <= overlap < chunk_size")
    text = str(document.get("text") or "")
    if not text:
        return []
    paragraphs = list(document.get("paragraphs") or [])
    file_id = str(document.get("file_id") or "")
    logical_doc_id = str(document.get("logical_doc_id") or "")
    chunks: list[dict[str, Any]] = []
    start = 0
    index = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        content = text[start:end]
        if content.strip():
            pages: list[int] = []
            paragraph_indices: list[int] = []
            for paragraph in paragraphs:
                para_start = paragraph.get("char_offset_start")
                para_end = paragraph.get("char_offset_end")
                if para_start is None or para_end is None:
                    continue
                if para_end <= start or para_start >= end:
                    continue
                if paragraph.get("page") is not None:
                    pages.append(int(paragraph["page"]))
                paragraph_indices.append(int(paragraph["para_index"]))
            chunks.append(
                {
                    **ChunkRecord(
                        chunk_id=f"{version_prefix}-{file_id}_{index:05d}_child",
                        chunk_type="child",
                        content=content,
                        file_id=file_id,
                        logical_doc_id=logical_doc_id,
                        page_start=min(pages) if pages else None,
                        page_end=max(pages) if pages else None,
                        para_start=min(paragraph_indices)
                        if paragraph_indices
                        else None,
                        para_end=max(paragraph_indices) if paragraph_indices else None,
                        char_offset_start=start,
                        char_offset_end=end,
                    ).__dict__,
                    "eval_only": True,
                    "chunk_config": {"chunk_size": chunk_size, "overlap": overlap},
                }
            )
            index += 1
        if end >= len(text):
            break
        next_start = end - overlap
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def rrf_fuse(
    ranked_lists: dict[str, list[str]],
    *,
    rrf_k: int = 60,
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """RRF：score(d)=Σ 1/(rrf_k + rank_i(d))，同一来源重复只计首次。

    ``rrf_k`` 合法范围 [1, 1000]；非法参数返回空列表（与生产 RRF 的降级语义一致）。
    """
    if (
        not isinstance(rrf_k, int)
        or isinstance(rrf_k, bool)
        or not (1 <= rrf_k <= 1000)
    ):
        return []
    if top_k is not None and (
        not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0
    ):
        return []
    scores: dict[str, float] = {}
    sources: dict[str, dict[str, int]] = {}
    for source, ids in ranked_lists.items():
        if not isinstance(ids, list):
            continue
        seen: set[str] = set()
        for rank, identifier in enumerate(ids, 1):
            if not isinstance(identifier, str) or not identifier or identifier in seen:
                continue
            seen.add(identifier)
            scores[identifier] = scores.get(identifier, 0.0) + 1.0 / (rrf_k + rank)
            sources.setdefault(identifier, {})[source] = rank
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    results = [
        {
            "doc_id": identifier,
            "rrf_score": score,
            "sources": sources.get(identifier, {}),
            "rank": rank,
        }
        for rank, (identifier, score) in enumerate(ordered, 1)
    ]
    if top_k is not None:
        return results[:top_k]
    return results
