"""阶段 5.5：BM25 修复后重新验证检索实验。

★ 目的：确认 BM25 "无匹配返回空列表" 修复对三路检索指标的影响。

★ 严格约束（对应任务书第 14 节）：
   - 使用阶段五**原有合成语料与预先确定的测试问题**（直接 import，不复制）
   - 只调用本地 Ollama，**不调用 DeepSeek**
   - **不覆盖**原有 `stage05-retrieval-extended.json`
   - 新结果保存到独立文件 `stage55-retrieval-after-bm25-fix.json`
   - 不修改测试问题及预期相关文档

★ 指标：Hit@K、Recall@K、MRR，区分"完整检索耗时"与"RRF 融合计算耗时"。
"""

from __future__ import annotations

import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from app.rag.embedding import get_embedding_provider  # noqa: E402
from app.rag.retrieval.bm25 import BM25Index  # noqa: E402
from app.rag.retrieval.rrf import rrf_fuse  # noqa: E402

SCRIPT_DIR = Path(__file__).resolve().parent


def load_stage5_data() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从阶段五脚本导入原始语料与问题（不复制，确保完全一致）。

    Returns:
        `(DOCS, QUERIES)`。
    """
    spec = importlib.util.spec_from_file_location(
        "stage5_retrieval", SCRIPT_DIR / "v_ai_06b_hard_retrieval.py"
    )
    if spec is None or spec.loader is None:
        msg = "无法加载阶段五检索脚本"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DOCS, mod.QUERIES


def cos_sim(a: list[float], b: list[float]) -> float:
    """余弦相似度（向量已归一化，等价于点积）。"""
    return sum(x * y for x, y in zip(a, b, strict=True))


def metrics(ranked: list[str], expected: list[str], k: int = 5) -> dict[str, float]:
    """计算 Hit@K / Recall@K / MRR。"""
    top = ranked[:k]
    hits = [d for d in top if d in expected]
    mrr = 0.0
    for i, d in enumerate(top, start=1):
        if d in expected:
            mrr = 1.0 / i
            break
    return {
        "hit@5": 1.0 if hits else 0.0,
        "recall@5": len(hits) / len(expected) if expected else 0.0,
        "mrr": mrr,
    }


def main() -> int:  # noqa: C901, PLR0915
    """执行复验。"""
    print("=" * 74)
    print("阶段 5.5：BM25 修复后检索实验复验")
    print("=" * 74)

    docs, queries = load_stage5_data()
    ids = [d["id"] for d in docs]
    texts = [d["text"] for d in docs]

    print(f"\n语料: {len(docs)} 条（与阶段五完全一致）")
    print(f"问题: {len(queries)} 条（与阶段五完全一致）")
    print("★ 未修改任何问题或预期答案")

    provider = get_embedding_provider()
    print("\n构建索引...")
    t0 = time.perf_counter()
    doc_embs = provider.embed_documents(texts)
    vec_build_ms = (time.perf_counter() - t0) * 1000
    bm25 = BM25Index()
    bm25.build(list(zip(ids, texts, strict=True)))
    print(f"  向量: {doc_embs.count} 条, {vec_build_ms:.0f} ms, dim={doc_embs.dim}")
    print(f"  BM25: {bm25.size} 条")

    rows: list[dict[str, Any]] = []
    neg_queries: list[str] = []
    empty_bm25_queries: list[str] = []
    times: dict[str, list[float]] = {
        "vec": [],
        "bm25": [],
        "rrf": [],
        "rrf_fuse": [],
        "rrf_total": [],
    }

    for q in queries:
        qid, qtext, exp = q["id"], q["q"], q["exp"]

        # --- 纯向量 ---
        t0 = time.perf_counter()
        qv = provider.embed_query(qtext)
        vs = [(ids[i], cos_sim(qv, doc_embs.vectors[i])) for i in range(len(ids))]
        vs.sort(key=lambda x: (-x[1], x[0]))
        vec_ranked = [d for d, _ in vs]
        times["vec"].append((time.perf_counter() - t0) * 1000)

        # --- 纯 BM25 ---
        t0 = time.perf_counter()
        bh = bm25.search(qtext, top_k=len(ids))
        bm25_ranked = [h.doc_id for h in bh]
        times["bm25"].append((time.perf_counter() - t0) * 1000)
        if any(h.score < 0 for h in bh):
            neg_queries.append(qid)
        if not bm25_ranked:
            empty_bm25_queries.append(qid)

        # --- RRF 融合（分离融合计算耗时）---
        t0 = time.perf_counter()
        fused = rrf_fuse({"vector": vec_ranked, "bm25": bm25_ranked}, k=60, top_k=len(ids))
        fuse_ms = (time.perf_counter() - t0) * 1000
        times["rrf_fuse"].append(fuse_ms)
        rrf_ranked = [r.doc_id for r in fused]
        # RRF 总耗时 = 三路检索耗时之和（向量查询 + BM25 + 融合）
        rrf_total = times["vec"][-1] + times["bm25"][-1] + fuse_ms
        times["rrf_total"].append(rrf_total)
        times["rrf"].append(rrf_total)

        rows.append(
            {
                "qid": qid,
                "query": qtext,
                "type": q["type"],
                "expected": exp,
                "vec_top5": vec_ranked[:5],
                "bm25_top5": bm25_ranked[:5],
                "bm25_count": len(bm25_ranked),
                "rrf_top5": rrf_ranked[:5],
                "vec": metrics(vec_ranked, exp),
                "bm25": metrics(bm25_ranked, exp),
                "rrf": metrics(rrf_ranked, exp),
            }
        )

    # ---------- 逐问题 ----------
    print(
        f"\n{'QID':<5} {'类型':<5} {'预期':<6} {'向量':<7} {'BM25':<7} {'RRF':<7} "
        f"{'V':<3}{'B':<3}{'R':<3} {'B#':<4}"
    )
    print("-" * 70)
    for r in rows:
        v1 = r["vec_top5"][0] if r["vec_top5"] else "-"
        b1 = r["bm25_top5"][0] if r["bm25_top5"] else "-"
        r1 = r["rrf_top5"][0] if r["rrf_top5"] else "-"
        e = r["expected"][0]
        print(
            f"{r['qid']:<5} {r['type']:<5} {e:<6} {v1:<7} {b1:<7} {r1:<7} "
            f"{'✓' if v1 == e else '✗':<3}{'✓' if b1 == e else '✗':<3}"
            f"{'✓' if r1 == e else '✗':<3} {r['bm25_count']:<4}"
        )

    # ---------- 汇总 ----------
    print(f"\n{'方法':<12} {'Hit@5':<9} {'Recall@5':<11} {'MRR':<9} {'耗时(ms)':<10}")
    print("-" * 55)
    summary: dict[str, dict[str, float]] = {}
    for m, label in [("vec", "纯向量"), ("bm25", "纯BM25"), ("rrf", "RRF混合")]:
        h = statistics.mean(r[m]["hit@5"] for r in rows)
        rc = statistics.mean(r[m]["recall@5"] for r in rows)
        mr = statistics.mean(r[m]["mrr"] for r in rows)
        at = statistics.mean(times[m])
        summary[m] = {"hit@5": h, "recall@5": rc, "mrr": mr, "avg_ms": at}
        print(f"{label:<12} {h:<9.3f} {rc:<11.3f} {mr:<9.3f} {at:<10.1f}")

    # ---------- 耗时细分 ----------
    print("\n耗时细分（RRF 相关）:")
    print(f"  向量检索（含 query 编码）: {statistics.mean(times['vec']):.1f} ms")
    print(f"  BM25 检索               : {statistics.mean(times['bm25']):.2f} ms")
    print(f"  RRF 融合计算（纯）       : {statistics.mean(times['rrf_fuse']):.3f} ms")
    print(f"  RRF 完整链路（三路之和） : {statistics.mean(times['rrf_total']):.1f} ms")
    print("  ★ 说明：RRF 融合本身极快（微秒级），主要耗时在向量编码")

    # ---------- 按类型 ----------
    print("\n按问题类型分组（Hit@5）:")
    types = sorted({r["type"] for r in rows})
    print(f"{'类型':<6} {'数量':<5} {'向量':<8} {'BM25':<8} {'RRF':<8}")
    print("-" * 40)
    by_type: dict[str, dict[str, Any]] = {}
    for t in types:
        sub = [r for r in rows if r["type"] == t]
        v = statistics.mean(r["vec"]["hit@5"] for r in sub)
        b = statistics.mean(r["bm25"]["hit@5"] for r in sub)
        rr = statistics.mean(r["rrf"]["hit@5"] for r in sub)
        by_type[t] = {"n": len(sub), "vec": v, "bm25": b, "rrf": rr}
        print(f"{t:<6} {len(sub):<5} {v:<8.3f} {b:<8.3f} {rr:<8.3f}")

    # ---------- BM25 诊断 ----------
    print(f"\nBM25 负分: {'观察到 ' + str(neg_queries) if neg_queries else '未观察到'}")
    print(
        f"BM25 无匹配（返回空列表）: "
        f"{empty_bm25_queries if empty_bm25_queries else '无'}"
    )
    if empty_bm25_queries:
        print("  ★ 这些查询在修复前会返回零分文档并污染 RRF，现在正确降级为纯向量")

    # ---------- 失败案例 ----------
    print("\n失败案例（至少一种方法未命中）:")
    fails = [
        r
        for r in rows
        if r["vec"]["hit@5"] == 0 or r["bm25"]["hit@5"] == 0 or r["rrf"]["hit@5"] == 0
    ]
    if not fails:
        print("  无（全部方法均命中）")
    for r in fails:
        print(f"\n  {r['qid']} [{r['type']}] {r['query']}")
        print(f"    预期 {r['expected']}")
        print(f"    向量 {r['vec_top5']}  hit={r['vec']['hit@5']}")
        print(f"    BM25 {r['bm25_top5']}  hit={r['bm25']['hit@5']} (共 {r['bm25_count']} 条)")
        print(f"    RRF  {r['rrf_top5']}  hit={r['rrf']['hit@5']}")

    # ---------- 与阶段五对比 ----------
    print("\n与阶段五结果对比:")
    prev_path = BACKEND.parent / "evaluation" / "results" / "stage05-retrieval-extended.json"
    comparison: dict[str, Any] = {}
    if prev_path.exists():
        prev = json.loads(prev_path.read_text(encoding="utf-8"))
        print(f"  {'方法':<12} {'阶段五':<10} {'阶段5.5':<10} {'变化':<10}")
        print("  " + "-" * 46)
        for m, label in [("vec", "纯向量"), ("bm25", "纯BM25"), ("rrf", "RRF混合")]:
            before = prev["summary"][m]["hit@5"]
            after = summary[m]["hit@5"]
            delta = after - before
            arrow = "↑" if delta > 1e-9 else ("↓" if delta < -1e-9 else "=")
            print(f"  {label:<12} {before:<10.3f} {after:<10.3f} {arrow} {abs(delta):.3f}")
            comparison[m] = {"before": before, "after": after, "delta": delta}
    else:
        print("  ⚠️ 未找到阶段五结果文件，跳过对比")

    # ---------- 保存（独立文件，不覆盖）----------
    out = BACKEND.parent / "evaluation" / "results"
    out.mkdir(parents=True, exist_ok=True)
    f = out / "stage55-retrieval-after-bm25-fix.json"
    if f.exists():
        print(f"\n⚠️ 目标文件已存在，将覆盖阶段 5.5 的**新**结果（不影响阶段五原文件）: {f}")
    f.write_text(
        json.dumps(
            {
                "meta": {
                    "date": "2026-12-19",
                    "stage": "5.5",
                    "purpose": "BM25 无匹配过滤修复后的检索复验",
                    "corpus_size": len(docs),
                    "query_count": len(queries),
                    "embedding_model": provider.model_name,
                    "embedding_dim": doc_embs.dim,
                    "rrf_k": 60,
                    "bm25_fix": "search() 现在只返回与查询有词元交集的文档；无匹配返回空列表",
                    "note": (
                        "语料与问题直接 import 自阶段五脚本，未做任何修改。"
                        "本文件为独立结果，不覆盖 stage05-retrieval-extended.json。"
                    ),
                    "no_deepseek_called": True,
                },
                "summary": summary,
                "timing": {
                    "vec_ms": statistics.mean(times["vec"]),
                    "bm25_ms": statistics.mean(times["bm25"]),
                    "rrf_fuse_ms": statistics.mean(times["rrf_fuse"]),
                    "rrf_total_ms": statistics.mean(times["rrf_total"]),
                },
                "by_type": by_type,
                "negative_bm25_queries": neg_queries,
                "empty_bm25_queries": empty_bm25_queries,
                "comparison_with_stage5": comparison,
                "per_query": rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    print(f"\n结果已保存（独立文件）: {f}")
    print(f"阶段五原文件保持未修改: {prev_path}")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
