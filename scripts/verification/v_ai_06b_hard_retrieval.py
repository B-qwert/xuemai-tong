"""V-AI-06 补充实验：构造有区分度的检索场景。

★ 背景：15 文档 / 12 问题的初版实验中，三种方法全部 100% 命中，
   无法区分优劣。原因是语料过小且每个问题都有强词汇信号。

★ 本补充实验通过以下方式提升难度：
   1. 扩充到 40 条文档，含大量**字面相似但语义不同**的干扰项。
   2. 加入**同义改写**问题（查询用词与文档用词不重叠）。
   3. 加入**口语化**问题（需语义理解）。
   4. 加入**术语缩写**问题（如「SVD」对应「奇异值分解」）。

★ 这不是为了"制造 RRF 更优"的结论，而是为了得到**真实可区分的观测**。
   如果结果仍然相同，如实记录"本规模下无法区分"。
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any

from app.rag.embedding import get_embedding_provider
from app.rag.retrieval.bm25 import BM25Index, tokenize_zh
from app.rag.retrieval.rrf import rrf_fuse

# ---------------------------------------------------------------------------
# 扩充语料：40 条，含干扰项
# ---------------------------------------------------------------------------
DOCS: list[dict[str, str]] = [
    # --- 高等数学 ---
    {"id": "M01", "course": "高等数学", "text": "导数描述函数在某一点的瞬时变化率，几何上等于切线斜率。"},
    {"id": "M02", "course": "高等数学", "text": "偏导数对某一个自变量求导，保持其他变量不变。"},
    {"id": "M03", "course": "高等数学", "text": "梯度是由各偏导数组成的向量，方向为函数值增长最快的方向。"},
    {"id": "M04", "course": "高等数学", "text": "极限描述自变量趋近某值时函数值的趋势，是连续性的基础。"},
    {"id": "M05", "course": "高等数学", "text": "定积分可以理解为曲边梯形的面积，是微积分基本定理的核心。"},
    {"id": "M06", "course": "高等数学", "text": "泰勒展开用多项式逼近函数，在展开点附近误差较小。"},
    # --- 线性代数 ---
    {"id": "L01", "course": "线性代数", "text": "向量是有序数值序列，可表示方向与大小。"},
    {"id": "L02", "course": "线性代数", "text": "矩阵分解把矩阵表示为若干矩阵的乘积，常见形式有特征值分解与奇异值分解。"},
    {"id": "L03", "course": "线性代数", "text": "若矩阵乘以非零向量等于该向量乘以一个标量，该标量为特征值。"},
    {"id": "L04", "course": "线性代数", "text": "矩阵的秩是行向量组的极大线性无关组所含向量的个数。"},
    {"id": "L05", "course": "线性代数", "text": "正交矩阵的转置等于其逆矩阵，保持向量长度不变。"},
    {"id": "L06", "course": "线性代数", "text": "奇异值分解适用于任意矩阵，把矩阵分解为三个矩阵的乘积。"},
    # --- 概率论 ---
    {"id": "P01", "course": "概率论", "text": "贝叶斯公式由条件概率推导，用于根据先验更新后验概率。"},
    {"id": "P02", "course": "概率论", "text": "期望反映随机变量的平均水平，是加权平均的推广。"},
    {"id": "P03", "course": "概率论", "text": "方差衡量随机变量取值的离散程度，标准差是方差的算术平方根。"},
    {"id": "P04", "course": "概率论", "text": "大数定律说明样本均值依概率收敛于总体期望。"},
    {"id": "P05", "course": "概率论", "text": "中心极限定理指出独立同分布随机变量之和近似服从正态分布。"},
    # --- 数据结构 ---
    {"id": "S01", "course": "数据结构", "text": "二叉搜索树左子树节点小于根，右子树节点大于根，平衡时查找为对数复杂度。"},
    {"id": "S02", "course": "数据结构", "text": "哈希表通过哈希函数映射键到桶位置，冲突可用链地址法处理。"},
    {"id": "S03", "course": "数据结构", "text": "平衡二叉树通过旋转维持左右子树高度差不超过一，保证对数查找。"},
    {"id": "S04", "course": "数据结构", "text": "堆是一种完全二叉树，常用于实现优先队列。"},
    {"id": "S05", "course": "数据结构", "text": "图的深度优先遍历使用栈，广度优先遍历使用队列。"},
    # --- 数据库 ---
    {"id": "B01", "course": "数据库", "text": "关系数据库以二维表组织数据，用SQL做查询与更新。"},
    {"id": "B02", "course": "数据库", "text": "索引通过B+树等结构加速查询，减少全表扫描。"},
    {"id": "B03", "course": "数据库", "text": "事务具有原子性、一致性、隔离性与持久性四个特性。"},
    {"id": "B04", "course": "数据库", "text": "范式化通过分解表减少冗余，但可能增加连接开销。"},
    {"id": "B05", "course": "数据库", "text": "连接查询把多张表按关联条件组合，常见有内连接与外连接。"},
    # --- 机器学习 ---
    {"id": "A01", "course": "机器学习", "text": "梯度下降沿损失函数梯度反方向迭代更新参数，学习率控制步长。"},
    {"id": "A02", "course": "机器学习", "text": "过拟合指模型在训练集好但测试集差，正则化通过参数惩罚抑制。"},
    {"id": "A03", "course": "机器学习", "text": "Transformer用自注意力建模序列任意位置依赖，便于并行。"},
    {"id": "A04", "course": "机器学习", "text": "支持向量机寻找最大间隔超平面进行分类。"},
    {"id": "A05", "course": "机器学习", "text": "决策树按特征分裂样本，容易过拟合需剪枝。"},
    {"id": "A06", "course": "机器学习", "text": "随机森林通过集成多棵决策树降低方差。"},
    {"id": "A07", "course": "机器学习", "text": "主成分分析通过正交变换把数据投影到方差最大的方向实现降维。"},
    {"id": "A08", "course": "机器学习", "text": "交叉验证把数据分折轮流验证，评估模型泛化能力。"},
    {"id": "A09", "course": "机器学习", "text": "梯度消失指深层网络中梯度逐层衰减，导致浅层参数难以更新。"},
    {"id": "A10", "course": "机器学习", "text": "批归一化在每层对激活值做标准化，加速训练并稳定收敛。"},
    # --- 干扰项：字面相似但语义不同 ---
    {"id": "X01", "course": "机器学习", "text": "梯子下降是一种施工安全检查流程，与优化算法无关。"},
    {"id": "X02", "course": "数据库", "text": "矩阵式组织架构是企业管理结构，不是数学概念。"},
    {"id": "X03", "course": "高等数学", "text": "导数在经济学中可表示边际成本，与物理中的速度对应。"},
    {"id": "X04", "course": "数据结构", "text": "哈希算法在密码学中用于校验完整性，与哈希表冲突处理不同。"},
]

# ---------------------------------------------------------------------------
# 扩充问题：含同义改写、口语化、缩写
# ---------------------------------------------------------------------------
QUERIES: list[dict[str, Any]] = [
    # --- 直接匹配（基线）---
    {"id": "N01", "q": "梯度下降怎么更新参数", "exp": ["A01"], "type": "直接"},
    {"id": "N02", "q": "贝叶斯公式是什么", "exp": ["P01"], "type": "直接"},
    {"id": "N03", "q": "二叉搜索树的查找复杂度", "exp": ["S01"], "type": "直接"},
    # --- 同义改写：查询词与文档词几乎不重叠 ---
    {"id": "N04", "q": "怎么衡量随机变量取值的分散程度", "exp": ["P03"], "type": "同义"},
    {"id": "N05", "q": "数据太多维度怎么压缩", "exp": ["A07"], "type": "同义"},
    {"id": "N06", "q": "训练集表现好考试却不行", "exp": ["A02"], "type": "口语"},
    {"id": "N07", "q": "数据库查得慢有什么办法", "exp": ["B02"], "type": "口语"},
    {"id": "N08", "q": "怎么把一个大表格拆成三个小表格相乘", "exp": ["L02"], "type": "绕述"},
    # --- 术语缩写 ---
    {"id": "N09", "q": "SVD 是什么", "exp": ["L06"], "type": "缩写"},
    {"id": "N10", "q": "PCA 降维原理", "exp": ["A07"], "type": "缩写"},
    # --- 干扰项测试：字面像但语义不同 ---
    {"id": "N11", "q": "梯子下降的施工规范", "exp": ["X01"], "type": "干扰"},
    {"id": "N12", "q": "矩阵式管理架构", "exp": ["X02"], "type": "干扰"},
    # --- 需要语义区分近义概念 ---
    {"id": "N13", "q": "为什么深网络浅层参数不更新", "exp": ["A09"], "type": "语义"},
    {"id": "N14", "q": "怎么让训练收敛更稳定", "exp": ["A10"], "type": "语义"},
    {"id": "N15", "q": "多个模型组合起来降低波动", "exp": ["A06"], "type": "语义"},
]


def cos_sim(a: list[float], b: list[float]) -> float:
    """余弦相似度。"""
    return sum(x * y for x, y in zip(a, b))


def metrics(ranked: list[str], expected: list[str], k: int = 5) -> dict[str, float]:
    """计算指标。"""
    topk = ranked[:k]
    hits = [d for d in expected if d in topk]
    mrr = 0.0
    for i, d in enumerate(ranked, start=1):
        if d in expected:
            mrr = 1.0 / i
            break
    return {
        "hit@5": 1.0 if hits else 0.0,
        "recall@5": len(hits) / len(expected) if expected else 0.0,
        "mrr": mrr,
    }


def main() -> None:  # noqa: C901, PLR0915
    """执行扩充对比实验。"""
    print("=" * 74)
    print("V-AI-06 补充实验：有区分度的检索对比（40 文档 / 15 问题）")
    print("=" * 74)

    ids = [d["id"] for d in DOCS]
    texts = [d["text"] for d in DOCS]
    print(f"\n语料: {len(DOCS)} 条（含 4 条字面干扰项）")
    print(f"问题: {len(QUERIES)} 条（直接/同义/口语/缩写/干扰/语义）")

    provider = get_embedding_provider()
    print("\n构建索引...")
    t0 = time.perf_counter()
    doc_embs = provider.embed_documents(texts)
    vec_ms = (time.perf_counter() - t0) * 1000
    bm25 = BM25Index()
    bm25.build(list(zip(ids, texts, strict=True)))
    print(f"  向量索引: {doc_embs.count} 条, {vec_ms:.0f} ms")
    print(f"  BM25 索引: {bm25.size} 条")

    rows: list[dict[str, Any]] = []
    neg_queries: list[str] = []
    times = {"vec": [], "bm25": [], "rrf": []}

    for q in QUERIES:
        qid, qtext, exp = q["id"], q["q"], q["exp"]

        t0 = time.perf_counter()
        qv = provider.embed_query(qtext)
        vs = [(ids[i], cos_sim(qv, doc_embs.vectors[i])) for i in range(len(ids))]
        vs.sort(key=lambda x: (-x[1], x[0]))
        vec_ranked = [d for d, _ in vs]
        times["vec"].append((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        bh = bm25.search(qtext, top_k=len(ids))
        bm25_ranked = [h.doc_id for h in bh]
        times["bm25"].append((time.perf_counter() - t0) * 1000)
        if any(h.score < 0 for h in bh):
            neg_queries.append(qid)

        t0 = time.perf_counter()
        fused = rrf_fuse({"vector": vec_ranked, "bm25": bm25_ranked}, k=60, top_k=len(ids))
        rrf_ranked = [r.doc_id for r in fused]
        times["rrf"].append((time.perf_counter() - t0) * 1000)

        rows.append(
            {
                "qid": qid,
                "query": qtext,
                "type": q["type"],
                "expected": exp,
                "vec_top5": vec_ranked[:5],
                "bm25_top5": bm25_ranked[:5],
                "rrf_top5": rrf_ranked[:5],
                "vec": metrics(vec_ranked, exp),
                "bm25": metrics(bm25_ranked, exp),
                "rrf": metrics(rrf_ranked, exp),
            }
        )

    # 逐问题
    print(f"\n{'QID':<5} {'类型':<5} {'预期':<6} {'向量':<7} {'BM25':<7} {'RRF':<7} {'V':<3}{'B':<3}{'R':<3}")
    print("-" * 62)
    for r in rows:
        v1 = r["vec_top5"][0] if r["vec_top5"] else "-"
        b1 = r["bm25_top5"][0] if r["bm25_top5"] else "-"
        r1 = r["rrf_top5"][0] if r["rrf_top5"] else "-"
        e = r["expected"][0]
        print(
            f"{r['qid']:<5} {r['type']:<5} {e:<6} {v1:<7} {b1:<7} {r1:<7} "
            f"{'✓' if v1 == e else '✗':<3}{'✓' if b1 == e else '✗':<3}{'✓' if r1 == e else '✗':<3}"
        )

    # 汇总
    print(f"\n{'方法':<10} {'Hit@5':<9} {'Recall@5':<11} {'MRR':<9} {'耗时(ms)':<10}")
    print("-" * 52)
    summary = {}
    for m, label in [("vec", "纯向量"), ("bm25", "纯BM25"), ("rrf", "RRF混合")]:
        h = statistics.mean(r[m]["hit@5"] for r in rows)
        rc = statistics.mean(r[m]["recall@5"] for r in rows)
        mr = statistics.mean(r[m]["mrr"] for r in rows)
        at = statistics.mean(times[m])
        summary[m] = {"hit@5": h, "recall@5": rc, "mrr": mr, "avg_ms": at}
        print(f"{label:<10} {h:<9.3f} {rc:<11.3f} {mr:<9.3f} {at:<10.1f}")

    # 按类型分组
    print("\n按问题类型分组（Hit@5）:")
    types = sorted({r["type"] for r in rows})
    print(f"{'类型':<6} {'数量':<5} {'向量':<8} {'BM25':<8} {'RRF':<8}")
    print("-" * 40)
    by_type = {}
    for t in types:
        sub = [r for r in rows if r["type"] == t]
        v = statistics.mean(r["vec"]["hit@5"] for r in sub)
        b = statistics.mean(r["bm25"]["hit@5"] for r in sub)
        rr = statistics.mean(r["rrf"]["hit@5"] for r in sub)
        by_type[t] = {"n": len(sub), "vec": v, "bm25": b, "rrf": rr}
        print(f"{t:<6} {len(sub):<5} {v:<8.3f} {b:<8.3f} {rr:<8.3f}")

    # 负分
    print(f"\nBM25 负分: {'观察到 ' + str(neg_queries) if neg_queries else '未观察到'}")

    # 失败案例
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
        print(f"    BM25 {r['bm25_top5']}  hit={r['bm25']['hit@5']}")
        print(f"    RRF  {r['rrf_top5']}  hit={r['rrf']['hit@5']}")

    # 保存
    out = Path("../evaluation/results")
    out.mkdir(parents=True, exist_ok=True)
    f = out / "stage05-retrieval-extended.json"
    f.write_text(
        json.dumps(
            {
                "meta": {
                    "date": "2026-12-19",
                    "corpus_size": len(DOCS),
                    "query_count": len(QUERIES),
                    "embedding_model": provider.model_name,
                    "embedding_dim": doc_embs.dim,
                    "rrf_k": 60,
                    "note": "扩充版：含字面干扰项与同义改写问题，用于区分算法差异",
                },
                "summary": summary,
                "by_type": by_type,
                "negative_bm25_queries": neg_queries,
                "per_query": rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    print(f"\n结果已保存: {f}")
    print("=" * 74)


if __name__ == "__main__":
    main()
