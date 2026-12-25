"""评估执行器：读取数据集与外部检索结果，计算指标并导出报告。

本模块不会调用任何 LLM / 向量数据库 / 付费 API。检索结果必须由外部提供，
并显式声明 provenance（真实检索、合成测试夹具或外部提供）。
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .adapters import validate_result_record
from .dataset import (
    load_dataset,
    load_json,
    read_jsonl,
    validate_dataset,
)
from .metrics import EvaluationSummary, evaluate_retrieval

PROVENANCE_VALUES = (
    "not_executed",
    "real_retrieval",
    "synthetic_fixture",
    "external_unverified",
)


def _sha256_text(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_info(repo_root: str | Path) -> dict[str, Any]:
    """读取只读 Git 信息（不写仓库）。"""
    root = str(Path(repo_root).resolve())
    output: dict[str, Any] = {"git_sha": None, "git_branch": None}
    for key, args in (
        ("git_sha", ["rev-parse", "HEAD"]),
        ("git_branch", ["rev-parse", "--abbrev-ref", "HEAD"]),
    ):
        try:
            result = subprocess.run(
                ["git", "-C", root, *args],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and result.stdout.strip():
            output[key] = result.stdout.strip()
    return output


def load_results(path: str | Path) -> list[dict[str, Any]]:
    """读取外部评估结果：JSON 数组或 JSONL。"""
    source = Path(path)
    text = source.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if not stripped:
        return []
    if stripped.startswith("["):
        value = json.loads(text)
        if not isinstance(value, list):
            raise ValueError("结果 JSON 顶层必须是数组")
        return value
    return read_jsonl(source)


def _list_counts(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key))
        counts[value] = counts.get(value, 0) + 1
    return counts


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _metric_block(aggregate: dict[str, Any], level: str, metric: str) -> Any:
    block = aggregate.get(metric)
    if isinstance(block, dict):
        return block.get(level)
    return None


def _markdown_summary(summary: EvaluationSummary) -> str:
    lines: list[str] = []
    lines.append(f"# 检索评估结果（K={summary.k}）")
    lines.append("")
    lines.append(
        "> 本表只表示所提供检索结果的指标。若 provenance 不是 `real_retrieval`，"
    )
    lines.append("> 不得写成真实检索实验结果。无答案题不进入排名指标分母。")
    lines.append("")

    def group_rows(title: str, rows: list[tuple[str, dict[str, Any]]]) -> None:
        lines.append(title)
        lines.append("")
        lines.append(
            "| 组 | 计划 | 实际尝试 | 成功 | 成功率(成功/计划) | 成功但空结果 | 失败 | 未执行 | 缺失 |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for name, aggregate in rows:
            values = [
                name,
                aggregate["planned_count"],
                aggregate["attempted_count"],
                aggregate["successful_count"],
                _fmt(aggregate["success_rate"]),
                aggregate["successful_empty_count"],
                aggregate["failed_count"],
                aggregate["not_executed_count"],
                aggregate["missing_count"],
            ]
            lines.append("| " + " | ".join(str(value) for value in values) + " |")
        lines.append("")

    groups: list[tuple[str, dict[str, Any]]] = [("overall", summary.overall)]
    groups.extend(
        (f"type:{query_type}", aggregate)
        for query_type, aggregate in summary.by_type.items()
    )
    groups.extend(
        (f"split:{split}", aggregate) for split, aggregate in summary.by_split.items()
    )
    groups = [
        (name, aggregate) for name, aggregate in groups if aggregate["query_count"]
    ]
    group_rows("## 执行状态（分母为计划查询数）", groups)

    lines.append("## 主排名指标（仅成功执行且有有效 qrels）")
    lines.append("")
    lines.append(
        "| 组 | n(doc) | n(chunk) | Hit@K(doc) | Hit@K(chunk) | Recall@K(doc) | "
        "Recall@K(chunk) | Precision@K(doc) | Precision@K(chunk) | MRR@K(doc) | "
        "MRR@K(chunk) | nDCG@K(doc) | nDCG@K(chunk) |"
    )
    lines.append(
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    )
    for name, aggregate in groups:
        counts = aggregate["ranking_metric_counts"]["hit"]
        values = [
            name,
            counts["doc"],
            counts["chunk"],
            _fmt(_metric_block(aggregate, "doc", "hit")),
            _fmt(_metric_block(aggregate, "chunk", "hit")),
            _fmt(_metric_block(aggregate, "doc", "recall")),
            _fmt(_metric_block(aggregate, "chunk", "recall")),
            _fmt(_metric_block(aggregate, "doc", "precision")),
            _fmt(_metric_block(aggregate, "chunk", "precision")),
            _fmt(_metric_block(aggregate, "doc", "mrr")),
            _fmt(_metric_block(aggregate, "chunk", "mrr")),
            _fmt(_metric_block(aggregate, "doc", "ndcg")),
            _fmt(_metric_block(aggregate, "chunk", "ndcg")),
        ]
        lines.append("| " + " | ".join(str(value) for value in values) + " |")
    lines.append("")
    lines.append(
        "> 主排名指标不把失败/缺失/未执行当作 0；其数量见执行状态表。"
        "下表另行给出计划口径的零填补结果，避免排除失败题造成误导。"
    )
    lines.append("")

    lines.append("## 零填补排名（计划且有有效 qrels；未成功执行按 0 计入）")
    lines.append("")
    lines.append(
        "| 层级 | 计划分母 | 成功样本 | 补 0 样本 | Hit@K | Recall@K | "
        "Precision@K | MRR@K | nDCG@K |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for level in ("doc", "chunk"):
        zero = summary.overall["zero_filled_ranking"]
        values = [
            level,
            zero["denominator"][level],
            zero["successful_count"][level],
            zero["zero_filled_count"][level],
            _fmt(zero["hit"][level]),
            _fmt(zero["recall"][level]),
            _fmt(zero["precision"][level]),
            _fmt(zero["mrr"][level]),
            _fmt(zero["ndcg"][level]),
        ]
        lines.append("| " + " | ".join(str(value) for value in values) + " |")
    lines.append("")

    lines.append("## 补充指标")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    overall = summary.overall
    extra_rows = [
        ("必要证据覆盖率", _fmt(overall.get("necessary_recall"))),
        (
            "跨学期：全部必要学期覆盖比例",
            _fmt(overall.get("cross_semester_all_required_rate")),
        ),
        (
            "跨学期：平均学期覆盖率",
            _fmt(overall.get("cross_semester_mean_semester_coverage")),
        ),
        ("引用合法率（不等于事实正确率）", _fmt(overall.get("citation_legal_rate"))),
        ("引用数", overall.get("citation_count", 0)),
        (
            "无答案拒答信号率（辅助，不等于正确拒答）",
            _fmt(overall.get("no_answer_refusal_signal_rate")),
        ),
        ("无答案拒答信号样本数", overall.get("no_answer_refusal_signal_count", 0)),
        (
            "无答案题被回答数量（信号）",
            overall.get("no_answer_answered_on_unanswerable_count", 0),
        ),
        (
            "无答案正确拒答率（仅真实人工审核）",
            _fmt(overall.get("no_answer_correct_refusal_rate")),
        ),
        ("无答案人工审核样本数", overall.get("no_answer_human_reviewed_count", 0)),
        (
            "无答案人工审核覆盖率（/成功执行无答案题）",
            _fmt(overall.get("no_answer_human_review_coverage")),
        ),
        ("平均延迟(ms)", _fmt(overall["latency_ms"]["mean"])),
        ("P95延迟(ms)", _fmt(overall["latency_ms"]["p95"])),
        ("LLM调用次数", overall["llm_calls"]),
        ("工具调用次数", overall["tool_calls"]),
        ("Token消耗", overall["tokens"]),
        ("费用", _fmt(overall["cost"])),
        ("重复召回次数", overall["duplicate_recall_count"]),
        ("非法ID数量", overall["invalid_id_count"]),
    ]
    for label, value in extra_rows:
        lines.append(f"| {label} | {value} |")
    lines.append("")
    return "\n".join(lines)


def _csv_rows(per_query: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in per_query:
        doc = row.get("doc_metrics") or {}
        chunk = row.get("chunk_metrics") or {}
        cross = row.get("cross_semester") or {}
        rows.append(
            {
                "query_id": row["query_id"],
                "type": row["type"],
                "split": row["split"],
                "answerable": row["answerable"],
                "status": row["status"],
                "error": row.get("error") or "",
                "hit_doc": doc.get("hit"),
                "hit_chunk": chunk.get("hit"),
                "recall_doc": doc.get("recall"),
                "recall_chunk": chunk.get("recall"),
                "precision_doc": doc.get("precision"),
                "precision_chunk": chunk.get("precision"),
                "mrr_doc": doc.get("mrr"),
                "mrr_chunk": chunk.get("mrr"),
                "ndcg_doc": doc.get("ndcg"),
                "ndcg_chunk": chunk.get("ndcg"),
                "necessary_recall": row.get("necessary_recall"),
                "cross_semester_all_required": cross.get("all_required"),
                "cross_semester_coverage": cross.get("coverage"),
                "citation_legal_rate": row.get("citation_legal_rate"),
                "citation_count": row.get("citation_count"),
                "no_answer_refusal_signal": row.get("no_answer_refusal_signal"),
                "no_answer_correct_refusal": row.get("no_answer_correct_refusal"),
                "no_answer_reviewer": row.get("no_answer_reviewer"),
                "no_answer_review_note": row.get("no_answer_review_note"),
                "duplicate_recall": row.get("duplicate_recall"),
                "invalid_id_count": row.get("invalid_id_count"),
                "empty_result": row.get("empty_result"),
                "latency_ms": row.get("latency_ms"),
                "llm_calls": row.get("llm_calls"),
                "tool_calls": row.get("tool_calls"),
                "tokens": row.get("tokens"),
                "cost": row.get("cost"),
            }
        )
    return rows


def run_retrieval_evaluation(
    dataset_dir: str | Path,
    *,
    k: int = 10,
    results: list[dict[str, Any]] | None = None,
    results_source: str | None = None,
    provenance: str = "not_executed",
    model: str | None = None,
    params: dict[str, Any] | None = None,
    repo_root: str | Path | None = None,
    output_json: str | Path | None = None,
    output_csv: str | Path | None = None,
    output_markdown: str | Path | None = None,
    docs_manifest_path: str | Path | None = None,
    valid_chunk_ids: set[str] | None = None,
    no_answer_judgments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """执行评估并可选导出。未提供 results 时全部标记为 not_executed。"""
    if provenance not in PROVENANCE_VALUES:
        raise ValueError(f"provenance 必须是 {PROVENANCE_VALUES} 之一")
    root = Path(dataset_dir)
    queries, qrels, meta = load_dataset(root)
    docs_manifest = load_json(docs_manifest_path) if docs_manifest_path else None
    docs = None
    doc_to_logical: dict[str, str] = {}
    logical_semester: dict[str, str] = {}
    if docs_manifest:
        docs = {str(doc["file_id"]): doc for doc in docs_manifest.get("documents", [])}
        for doc in docs_manifest.get("documents", []):
            file_id = str(doc["file_id"])
            logical_id = str(doc["logical_doc_id"])
            doc_to_logical[file_id] = logical_id
            doc_to_logical[logical_id] = logical_id
            semester = doc.get("semester")
            if semester:
                logical_semester[file_id] = str(semester)
                logical_semester[logical_id] = str(semester)
    dataset_validation = validate_dataset(queries, qrels, docs=docs)
    if results is None:
        results = [
            {
                "query_id": str(query["id"]),
                "status": "not_executed",
                "error": "未提供检索结果",
            }
            for query in queries
        ]
        if provenance != "not_executed":
            raise ValueError("未提供 results 时 provenance 必须是 not_executed")
    known_ids = {str(query["id"]) for query in queries}
    result_ids = [str(row.get("query_id")) for row in results]
    extras = sorted(set(result_ids) - known_ids)
    if extras:
        raise ValueError(f"结果包含未知 query_id: {extras}")
    duplicates = sorted(
        {query_id for query_id in result_ids if result_ids.count(query_id) > 1}
    )
    if duplicates:
        raise ValueError(f"结果包含重复 query_id: {duplicates}")
    for result in results:
        validate_result_record(result)

    summary = evaluate_retrieval(
        queries,
        qrels,
        results,
        k=k,
        valid_chunk_ids=valid_chunk_ids,
        doc_to_logical=doc_to_logical or None,
        logical_semester=logical_semester or None,
        no_answer_judgments=no_answer_judgments,
    )
    run_info = {
        "schema_version": "stage07-run-record-v2",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "run_status": "not_executed"
        if provenance == "not_executed"
        else "results_provided",
        "provenance": provenance,
        "note": (
            "本文件未执行真实检索调用；结果来自外部提供。"
            if provenance != "not_executed"
            else "未提供任何检索结果，所有查询标记为 not_executed。"
        ),
        "k": k,
        "dataset_dir": str(root),
        "dataset_version": meta.get("version")
        or meta.get("dataset_version")
        or meta.get("status"),
        "dataset_meta": meta,
        "dataset_validation": dataset_validation.to_dict(),
        "results_source": results_source,
        "model": model,
        "params": params or {},
        "git": git_info(repo_root or Path.cwd()),
        "query_count": len(queries),
        "result_count": len(results),
        "provided_result_status_counts": _list_counts(results, "status"),
        "results": summary.to_dict(),
    }
    if results_source and Path(results_source).is_file():
        run_info["results_file_sha256"] = _sha256_text(Path(results_source))

    if output_json:
        target = Path(output_json)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(run_info, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    if output_csv:
        target = Path(output_csv)
        target.parent.mkdir(parents=True, exist_ok=True)
        rows = _csv_rows(summary.per_query)
        fieldnames = list(rows[0].keys()) if rows else []
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    if output_markdown:
        target = Path(output_markdown)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_markdown_summary(summary), encoding="utf-8")
    return run_info
