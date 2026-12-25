"""三组 P0 + 一组 P1 对照实验的协议定义、实验专用参考函数与状态清单。

本模块只准备协议与统计口径，不调用任何模型、Embedding 服务或向量库，
也不修改生产分块算法。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .dataset import load_dataset

EXPERIMENT_PROTOCOLS: dict[str, dict[str, Any]] = {
    "exp1_vector_hybrid": {
        "id": "exp1_vector_hybrid",
        "priority": "P0",
        "title": "向量检索与混合检索",
        "status": "prepared_not_executed",
        "research_question": "在相同资料、查询、qrels 和 TopK 下，Vector、BM25、Vector+BM25+RRF 的检索质量与延迟如何？",
        "systems": ["vector", "bm25", "vector_bm25_rrf"],
        "controlled": [
            "语料版本",
            "问题集与划分",
            "证据标准",
            "TopK",
            "chunk 类型",
            "过滤条件",
            "评测脚本",
        ],
        "independent_variable": "检索系统/融合策略",
        "top_k": "预先注册；三系统必须一致",
        "metrics": [
            "Hit@K(doc)",
            "Hit@K(chunk)",
            "Recall@K(doc)",
            "Recall@K(chunk)",
            "MRR@K(doc)",
            "MRR@K(chunk)",
            "Precision@K(doc)",
            "Precision@K(chunk)",
            "nDCG@K(doc/chunk)",
            "必要证据覆盖率",
            "跨学期学期覆盖率",
            "平均/P95 延迟",
            "无效 ID/重复召回/空结果/失败数",
        ],
        "inputs": {
            "retrieval_results": "stage07-retrieval-result-v1 JSONL/JSON",
            "required_fields": [
                "query_id",
                "status",
                "ranked_chunk_ids",
                "ranked_doc_ids（可选，缺失时由 chunk→doc 映射）",
                "latency_ms",
            ],
            "qrels": "人工审核后的数据版本；当前 v1 为 draft",
        },
        "outputs": [
            "run.json：模型、参数、Git SHA、数据集版本、逐题结果",
            "summary.csv：逐题指标",
            "summary.md：总体/类别/划分统计",
        ],
        "stop_conditions": [
            "未取得队长真实向量检索接口和运行时 chunk 映射前，不执行真实 Vector 实验",
            "测试集不用于调参",
            "不把未执行结果写成已执行",
        ],
    },
    "exp2_rag_vs_agent_rag": {
        "id": "exp2_rag_vs_agent_rag",
        "priority": "P0",
        "title": "普通 RAG 与 Agent RAG",
        "status": "prepared_not_executed",
        "research_question": "在相同模型、资料范围、回答要求与预算下，具有动态工具调用的 Agent RAG 与固定流程 RAG 在答案覆盖、引用、拒答与成本上如何？",
        "systems": ["fixed_rag", "agent_rag"],
        "controlled": [
            "LLM 模型与版本",
            "temperature/top_p 等生成参数",
            "资料版本与范围",
            "问题集",
            "系统提示与不可信文档分隔约束",
            "最大工具/LLM/重试预算",
            "TopK 与引用规则",
        ],
        "independent_variable": "检索流程固定 vs 动态工具调用",
        "budget_note": "预算必须事先写入配置；阶段五默认 TaskBudget 上限为 LLM≤3、工具≤6、重试≤1、时长≤90s，本实验是否调整须单独记录。",
        "metrics": [
            "人工答案要点覆盖率（covered/partial/missing/wrong）",
            "引用合法率（仅结构/来源合法，不等同于事实正确率）",
            "无答案题正确拒答率",
            "跨学期必要学期覆盖率",
            "工具调用次数",
            "LLM 调用次数",
            "平均/P95 延迟",
            "Token 消耗与实际费用",
            "未执行/失败/截断数",
        ],
        "inputs": {
            "run_records": "每系统每条查询的答案、引用、工具调用、延迟、token、费用、状态",
            "manual_answer_judgments": "独立人工审核的 query_id/point_id/status",
        },
        "outputs": [
            "run.json 与各系统汇总",
            "人工要点覆盖表",
            "成本与延迟表",
        ],
        "stop_conditions": [
            "本轮不调用真实 LLM，不产生真实费用",
            "没有独立人工答案审核时不得报告事实正确率",
            "不得把引用合法率等同于事实正确率",
        ],
    },
    "exp3_retrieval_vs_cross_semester_trace": {
        "id": "exp3_retrieval_vs_cross_semester_trace",
        "priority": "P0",
        "title": "普通检索与跨学期知识追溯",
        "status": "prepared_not_executed",
        "research_question": "在跨学期问题子集上，跨学期证据组织与追溯能力是否优于普通知识检索？不得预先假定优越。",
        "systems": ["plain_retrieval", "cross_semester_trace"],
        "subset": (
            "type == cross_semester（v1：13题，调参11/测试2）；q013 仅有单学期证据、"
            "q012 题面与证据关联待人工审核，报告真实学期覆盖，不因结果删题"
        ),
        "controlled": ["模型", "资料范围", "TopK", "回答要求", "预算", "评测标准"],
        "independent_variable": "是否进行跨学期证据组织/追溯",
        "metrics": [
            "必要学期覆盖（全部/平均）",
            "相关课程定位",
            "真实证据找到",
            "时间线排序正确",
            "错误宣称前置关系（数量/比例）",
            "答案要点覆盖",
            "来源完整性",
        ],
        "inputs": {
            "per_system_records": "检索证据、时间线、宣称的前置关系及引用",
            "manual_judgments": "按查询逐项人工判定；前置关系只能依据真实证据",
        },
        "outputs": ["逐题对照表", "按系统汇总", "错误前置关系清单"],
        "stop_conditions": [
            "无答案/追溯失败场景不得强行指定证据",
            "跨学期认定必须有不同真实学期的相关证据",
            "不得虚构前置关系或时间线",
        ],
    },
    "exp4_fixed_vs_parent_child_chunking": {
        "id": "exp4_fixed_vs_parent_child_chunking",
        "priority": "P1",
        "title": "固定分块与父子分块",
        "status": "prepared_not_executed",
        "research_question": "在相同原始资料、问题和其他检索参数下，固定分块基线与父子分块对检索与答案的影响如何？",
        "systems": ["fixed_chunk_baseline", "parent_child_production"],
        "prerequisite": "仅在前三组实验协议、输入输出与统计工具准备完成后开展",
        "controlled": [
            "原始资料版本",
            "问题集",
            "Embedding/检索方式",
            "TopK",
            "模型与预算",
            "同一边界/清洗规则（除分块外）",
        ],
        "independent_variable": "分块方式",
        "fixed_baseline": "仅在 evaluation 范围内实现，固定字符窗口；不修改生产 chunker",
        "metrics": [
            "Hit/Recall/MRR/Precision/nDCG",
            "必要证据覆盖率",
            "上下文长度与 token 成本",
            "延迟",
            "跨学期学期覆盖率",
        ],
        "inputs": {
            "inventory_or_runtime_chunks": "固定基线由 evaluation 生成；生产组使用正式父/子分块",
        },
        "outputs": ["两个分块配置的检索结果", "上下文/成本对比"],
        "stop_conditions": [
            "不得修改正式生产分块算法",
            "不得声称固定分块或父子分块在本轮已实测优越",
        ],
    },
}


def experiment_status(dataset_dir: str | Path) -> dict[str, Any]:
    """输出四组实验准备状态与当前数据集子集统计。"""
    queries, qrels, meta = load_dataset(dataset_dir)
    by_type: dict[str, dict[str, int]] = {}
    for query in queries:
        query_type = str(query.get("type"))
        split = str(query.get("split"))
        by_type.setdefault(query_type, {})
        by_type[query_type][split] = by_type[query_type].get(split, 0) + 1
    return {
        "schema_version": "stage07-experiment-status-v1",
        "generated_from_dataset": str(Path(dataset_dir)),
        "dataset_version": meta.get("version")
        or meta.get("dataset_version")
        or meta.get("status"),
        "dataset_query_count": len(queries),
        "dataset_qrel_count": len(qrels),
        "type_split_counts": by_type,
        "experiments": {
            key: {
                "priority": value["priority"],
                "title": value["title"],
                "status": value["status"],
                "systems": value["systems"],
                "metrics": value["metrics"],
            }
            for key, value in EXPERIMENT_PROTOCOLS.items()
        },
        "note": "三组P0与一组P1均只完成协议与工具准备；没有调用真实向量检索、真实LLM或付费API。",
    }


def write_experiment_status(
    dataset_dir: str | Path, output_path: str | Path
) -> dict[str, Any]:
    """写入实验状态 JSON。"""
    status = experiment_status(dataset_dir)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return status
