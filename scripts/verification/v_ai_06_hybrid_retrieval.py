"""V-AI-06：中文混合检索对比实验。

对比三种检索方式：
1. 纯向量检索（Ollama Embedding + Cosine）
2. 纯 BM25（jieba + rank-bm25）
3. RRF 混合（两者融合）

★ 本实验是小规模技术验证（15 文档 / 12 问题），
   **不能**用于证明某算法在所有场景下更优。
"""

from __future__ import annotations

import json
import math
import statistics
import time
from pathlib import Path
from typing import Any

from app.rag.embedding import get_embedding_provider
from app.rag.retrieval.bm25 import BM25Index, tokenize_zh
from app.rag.retrieval.rrf import rrf_fuse


def cos_sim(a: list[float], b: list[float]) -> float:
    """余弦相似度。"""
    return sum(x * y for x, y in zip(a, b))


def metrics_for(ranked: list[str], expected: list[str], k: int = 5) -> dict[str, float]:
    """计算 Hit@K、Recall@K、MRR。

    Args:
        ranked: 实际排序结果（doc_id 列表）。
        expected: 预期相关文档。
        k: 截断位置。

    Returns:
        指标字典。
    """
    topk = ranked[:k]
    hits = [d for d in expected if d in topk]
    hit_at_k = 1.0 if hits else 0.0
    recall_at_k = len(hits) / len(expected) if expected else 0.0

    mrr = 0.0
    for i, doc_id in enumerate(ranked, start=1):
        if doc_id in expected:
            mrr = 1.0 / i
            break

    return {"hit@k": hit_at_k, "recall@k": recall_at_k, "mrr": mrr}


def main() -> None:  # noqa: C901, PLR0915
    """执行对比实验。"""
    print("=" * 72)
    print("V-AI-06 中文混合检索对比实验")
    print("=" * 72)

    corpus = json.loads(
        Path("../evaluation/fixtures/synthetic-corpus.json").read_text(encoding="utf-8")
    )
    docs = corpus["documents"]
    queries = corpus["queries"]
    doc_ids = [d["doc_id"] for d in docs]
    doc_texts = [d["text"] for d in docs]

    print(f"\n语料: {len(docs)} 条文档 / {len(queries)} 条测试问题")
    print(f"课程: {sorted({d['course'] for d in docs})}")

    # ---------- 1. jieba 分词验证 ----------
    print("\n" + "-" * 72)
    print("[1] jieba 中文分词")
    print("-" * 72)
    terms = [
        "梯度下降",
        "矩阵分解",
        "关系数据库",
        "二叉搜索树",
        "贝叶斯公式",
        "向量空间",
        "RAG 检索",
        "SQL 查询",
        "Transformer 模型",
    ]
    for t in terms:
        print(f"  {t:20s} -> {tokenize_zh(t)}")

    print("\n  边界情况:")
    for t in ["", "   ", "！！！", "123 456", "a"]:
        print(f"  {t!r:12s} -> {tokenize_zh(t)}")

    # ---------- 2. 构建向量索引 ----------
    print("\n" + "-" * 72)
    print("[2] 构建向量索引（Ollama）")
    print("-" * 72)
    provider = get_embedding_provider()
    t0 = time.perf_counter()
    doc_embs = provider.embed_documents(doc_texts)
    build_vec_ms = (time.perf_counter() - t0) * 1000
    print(f"  ✅ {doc_embs.count} 条向量，维度 {doc_embs.dim}，耗时 {build_vec_ms:.0f} ms")

    # ---------- 3. 构建 BM25 索引 ----------
    print("\n" + "-" * 72)
    print("[3] 构建 BM25 索引")
    print("-" * 72)
    t0 = time.perf_counter()
    bm25 = BM25Index()
    bm25.build(list(zip(doc_ids, doc_texts, strict=True)))
    build_bm25_ms = (time.perf_counter() - t0) * 1000
    print(f"  ✅ {bm25.size} 条文档，耗时 {build_bm25_ms:.0f} ms")

    # ---------- 4. 三路检索对比 ----------
    print("\n" + "-" * 72)
    print("[4] 三路检索对比（K=5）")
    print("-" * 72)

    rows: list[dict[str, Any]] = []
    vec_times: list[float] = []
    bm25_times: list[float] = []
    rrf_times: list[float] = []
    negative_score_queries: list[str] = []

    for q in queries:
        qid, qtext, expected = q["qid"], q["query"], q["expected"]

        # 纯向量
        t0 = time.perf_counter()
        qv = provider.embed_query(qtext)
        vec_scores = [(doc_ids[i], cos_sim(qv, doc_embs.vectors[i])) for i in range(len(doc_ids))]
        vec_scores.sort(key=lambda x: (-x[1], x[0]))
        vec_ranked = [d for d, _ in vec_scores]
        vec_times.append((time.perf_counter() - t0) * 1000)

        # 纯 BM25
        t0 = time.perf_counter()
        bm25_hits = bm25.search(qtext, top_k=len(doc_ids))
        bm25_ranked = [h.doc_id for h in bm25_hits]
        bm25_times.append((time.perf_counter() - t0) * 1000)
        if any(h.score < 0 for h in bm25_hits):
            negative_score_queries.append(qid)

        # RRF
        t0 = time.perf_counter()
        fused = rrf_fuse(
            {"vector": vec_ranked, "bm25": bm25_ranked},
            k=60,
            top_k=len(doc_ids),
        )
        rrf_ranked = [r.doc_id for r in fused]
        rrf_times.append((time.perf_counter() - t0) * 1000)

        rows.append(
            {
                "qid": qid,
                "query": qtext,
                "expected": expected,
                "vec_top5": vec_ranked[:5],
                "bm25_top5": bm25_ranked[:5],
                "rrf_top5": rrf_ranked[:5],
                "vec": metrics_for(vec_ranked, expected),
                "bm25": metrics_for(bm25_ranked, expected),
                "rrf": metrics_for(rrf_ranked, expected),
            }
        )

    # ---------- 5. 汇总指标 ----------
    print("\n  逐问题结果:")
    print(f"  {'QID':<5} {'预期':<8} {'向量Top1':<9} {'BM25Top1':<9} {'RRFTop1':<9} {'V':<3} {'B':<3} {'R':<3}")
    print("  " + "-" * 62)
    for r in rows:
        v1 = r["vec_top5"][0] if r["vec_top5"] else "-"
        b1 = r["bm25_top5"][0] if r["bm25_top5"] else "-"
        r1 = r["rrf_top5"][0] if r["rrf_top5"] else "-"
        exp = r["expected"][0]
        vm = "✓" if v1 == exp else "✗"
        bm = "✓" if b1 == exp else "✗"
        rm = "✓" if r1 == exp else "✗"
        print(f"  {r['qid']:<5} {exp:<8} {v1:<9} {b1:<9} {r1:<9} {vm:<3} {bm:<3} {rm:<3}")

    print("\n  汇总指标:")
    print(f"  {'方法':<10} {'Hit@5':<10} {'Recall@5':<12} {'MRR':<10} {'平均耗时(ms)':<12}")
    print("  " + "-" * 56)
    for method, label in [("vec", "纯向量"), ("bm25", "纯BM25"), ("rrf", "RRF混合")]:
        hit = statistics.mean(r[method]["hit@k"] for r in rows)
        rec = statistics.mean(r[method]["recall@k"] for r in rows)
        mrr = statistics.mean(r[method]["mrr"] for r in rows)
        times = {"vec": vec_times, "bm25": bm25_times, "rrf": rrf_times}[method]
        avg_t = statistics.mean(times)
        print(f"  {label:<10} {hit:<10.3f} {rec:<12.3f} {mrr:<10.3f} {avg_t:<12.1f}")

    # ---------- 6. 负分观察 ----------
    print("\n" + "-" * 72)
    print("[5] BM25 负分观察")
    print("-" * 72)
    if negative_score_queries:
        print(f"  ⚠️ 产生负分的查询: {negative_score_queries}")
        print("  ★ 负分是 BM25Okapi 的正常结果（IDF 项），不是错误")
        print("  ★ 不得用 score > 0 过滤，也不得把分数当概率")
        # 展示一个具体例子
        sample_q = negative_score_queries[0]
        sample = next(q for q in queries if q["qid"] == sample_q)
        hits = bm25.search(sample["query"], top_k=5)
        print(f"\n  示例（{sample_q}: {sample['query']}）:")
        for h in hits:
            print(f"    排名{h.rank}: {h.doc_id}  score={h.score:+.4f}")
    else:
        print("  本次实验未观察到负分（不代表负分不会出现）")
        # 主动构造负分场景
        print("\n  主动验证负分可能性（构造低词频查询）:")
        for test_q in ["量子纠缠", "拓扑绝缘体", "文艺复兴"]:
            hits = bm25.search(test_q, top_k=3)
            if hits:
                print(f"    {test_q}: " + ", ".join(f"{h.doc_id}={h.score:+.3f}" for h in hits))

    # ---------- 7. 错误案例分析 ----------
    print("\n" + "-" * 72)
    print("[6] 失败案例")
    print("-" * 72)
    failures = 0
    for r in rows:
        if r["rrf"]["hit@k"] == 0 or r["vec"]["hit@k"] == 0 or r["bm25"]["hit@k"] == 0:
            failures += 1
            print(f"\n  {r['qid']}: {r['query']}")
            print(f"    预期: {r['expected']}")
            print(f"    向量Top5: {r['vec_top5']}")
            print(f"    BM25Top5: {r['bm25_top5']}")
            print(f"    RRFTop5 : {r['rrf_top5']}")
    if failures == 0:
        print("  三种方法在全部问题上均命中预期文档（小样本，不代表泛化能力）")

    # ---------- 8. 保存结果 ----------
    out = Path("../evaluation/results")
    out.mkdir(parents=True, exist_ok=True)
    result_file = out / "stage05-retrieval-comparison.json"
    payload = {
        "meta": {
            "date": "2026-12-19",
            "corpus_size": len(docs),
            "query_count": len(queries),
            "embedding_model": provider.model_name,
            "embedding_dim": doc_embs.dim,
            "rrf_k": 60,
            "k_for_metrics": 5,
            "note": "小规模技术验证，非最终算法对比实验",
        },
        "summary": {
            m: {
                "hit@5": statistics.mean(r[m]["hit@k"] for r in rows),
                "recall@5": statistics.mean(r[m]["recall@k"] for r in rows),
                "mrr": statistics.mean(r[m]["mrr"] for r in rows),
                "avg_latency_ms": statistics.mean(
                    {"vec": vec_times, "bm25": bm25_times, "rrf": rrf_times}[m]
                ),
            }
            for m in ["vec", "bm25", "rrf"]
        },
        "negative_bm25_queries": negative_score_queries,
        "per_query": rows,
    }
    result_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    print(f"\n  结果已保存: {result_file}")

    print("\n" + "=" * 72)
    print("混合检索实验完成")
    print("=" * 72)


if __name__ == "__main__":
    main()
