"""回答/Agent 结果统计器（不调用任何模型或付费 API）。

输入是外部提供的逐题 JSON 记录（``answer``、``citations``、``refused``、
``ranked_chunk_ids`` 等）以及可选的人工答案要点审核记录。检索排名指标由
``metrics.evaluate_retrieval`` 复用；本模块不自动判断答案语义正确性。
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .dataset import load_dataset
from .metrics import evaluate_answer_points
from .runner import PROVENANCE_VALUES, run_retrieval_evaluation

ANSWER_RUN_SCHEMA_VERSION = "stage07-answer-run-v2"
AMBIGUOUS_HANDLING_PATHS = ("clarification", "algorithm_classification", "other")


def _answer_point_rate(status_counts: dict[str, int]) -> float | None:
    total = sum(status_counts.values())
    if not total:
        return None
    return (
        status_counts.get("covered", 0) + 0.5 * status_counts.get("partial", 0)
    ) / total


def evaluate_ambiguous_handling(
    queries: list[dict[str, Any]], judgments: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """Count path-aware human judgments for ambiguous questions separately.

    A clarification path legitimately needs no citations; classification paths
    must be supported by real evidence. This function never infers either
    property from text or a model's self-label: without real human judgments it
    reports ``status=not_provided`` and null rates. It does not alter the
    ordinary ranked metrics (ambiguous questions are excluded there).
    """
    ambiguous = [q for q in queries if str(q.get("type")) == "ambiguous"]
    if judgments is None:
        return {
            "status": "not_provided",
            "query_ids": [str(q["id"]) for q in ambiguous],
            "judgment_count": 0,
            "judged_count": 0,
            "pass_count": 0,
            "pass_rate": None,
            "human_review_coverage": None,
            "path_counts": dict.fromkeys(AMBIGUOUS_HANDLING_PATHS, 0),
            "classification_evidence_supported_count": 0,
            "classification_evidence_supported_rate": None,
            "per_query": [],
        }
    by_id = {str(q["id"]): q for q in queries}
    validated: dict[str, dict[str, Any]] = {}
    for index, judgment in enumerate(judgments):
        if not isinstance(judgment, dict):
            raise ValueError(f"歧义人工判定[{index}] 必须是对象")  # noqa: TRY004
        query_id = str(judgment.get("query_id") or "").strip()
        query = by_id.get(query_id)
        if query is None:
            raise ValueError(f"歧义人工判定[{index}] 引用了未知 query_id={query_id!r}")
        if str(query.get("type")) != "ambiguous":
            raise ValueError(
                f"歧义人工判定[{index}] 只能用于 ambiguous 题: {query_id!r}"
            )
        if query_id in validated:
            raise ValueError(f"歧义人工判定存在重复 query_id={query_id!r}")
        path = judgment.get("answer_path")
        if path not in AMBIGUOUS_HANDLING_PATHS:
            raise ValueError(
                f"歧义人工判定[{index}] 的 answer_path 必须是 {AMBIGUOUS_HANDLING_PATHS}: {query_id!r}"
            )
        passed = judgment.get("handling_pass")
        if not isinstance(passed, bool):
            raise ValueError(  # noqa: TRY004
                f"歧义人工判定[{index}] 的 handling_pass 必须是布尔值: {query_id!r}"
            )
        evidence_supported = judgment.get("evidence_supported")
        if evidence_supported is not None and not isinstance(evidence_supported, bool):
            raise ValueError(
                f"歧义人工判定[{index}] 的 evidence_supported 必须是布尔值或 null: {query_id!r}"
            )
        reviewer = str(judgment.get("reviewer") or "").strip()
        if not reviewer:
            raise ValueError(
                f"歧义人工判定[{index}] 缺少可追溯的 reviewer: {query_id!r}"
            )
        validated[query_id] = {
            "query_id": query_id,
            "answer_path": path,
            "handling_pass": passed,
            "evidence_supported": evidence_supported,
            "reviewer": reviewer,
            "note": str(judgment.get("note") or ""),
        }
    rows = [validated[qid] for qid in sorted(validated)]
    paths = dict.fromkeys(AMBIGUOUS_HANDLING_PATHS, 0)
    for row in rows:
        paths[row["answer_path"]] += 1
    classification = [
        row for row in rows if row["answer_path"] == "algorithm_classification"
    ]
    evidence_values = [
        row["evidence_supported"]
        for row in classification
        if isinstance(row.get("evidence_supported"), bool)
    ]
    supported_count = sum(1 for value in evidence_values if value)
    return {
        "status": "provided",
        "query_ids": [str(q["id"]) for q in ambiguous],
        "judgment_count": len(judgments),
        "judged_count": len(rows),
        "pass_count": sum(1 for row in rows if row["handling_pass"]),
        "pass_rate": (sum(1 for row in rows if row["handling_pass"]) / len(rows))
        if rows
        else None,
        "human_review_coverage": (len(rows) / len(ambiguous)) if ambiguous else None,
        "path_counts": paths,
        "classification_evidence_supported_count": supported_count,
        "classification_evidence_supported_rate": (
            supported_count / len(evidence_values) if evidence_values else None
        ),
        "per_query": rows,
    }


def run_answer_evaluation(
    dataset_dir: str | Path,
    *,
    results: list[dict[str, Any]] | None = None,
    results_source: str | None = None,
    provenance: str = "not_executed",
    model: str | None = None,
    params: dict[str, Any] | None = None,
    repo_root: str | Path | None = None,
    output_json: str | Path | None = None,
    output_csv: str | Path | None = None,
    judgments: list[dict[str, Any]] | None = None,
    no_answer_judgments: list[dict[str, Any]] | None = None,
    ambiguous_judgments: list[dict[str, Any]] | None = None,
    docs_manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    """统计外部回答结果；人工要点审核缺失时明确返回 not_provided。"""
    if provenance not in PROVENANCE_VALUES:
        raise ValueError(f"provenance 必须是 {PROVENANCE_VALUES} 之一")
    root = Path(dataset_dir)
    queries, _qrels, _meta = load_dataset(root)
    if docs_manifest_path is None:
        candidate = root.resolve().parents[1] / "docs_manifest.json"
        if candidate.is_file():
            docs_manifest_path = candidate

    base = run_retrieval_evaluation(
        root,
        results=results,
        results_source=results_source,
        provenance=provenance,
        model=model,
        params=params,
        repo_root=repo_root,
        docs_manifest_path=docs_manifest_path,
        no_answer_judgments=no_answer_judgments,
    )
    result_records = results
    if result_records is None:
        result_records = [
            {"query_id": str(query["id"]), "status": "not_executed"}
            for query in queries
        ]
    by_id = {str(record["query_id"]): record for record in result_records}
    overall = base["results"]["overall"]

    point_summary: dict[str, Any]
    point_by_query: dict[str, dict[str, int]] = {}
    if judgments is None:
        point_summary = {
            "status": "not_provided",
            "judgment_count": 0,
            "covered_rate": None,
        }
    else:
        point_summary = {
            "status": "provided",
            **evaluate_answer_points(queries, judgments),
        }
        point_by_query = {
            item["query_id"]: item["status_counts"]
            for item in point_summary["per_query"]
        }
    ambiguous_summary = evaluate_ambiguous_handling(queries, ambiguous_judgments)

    per_query: list[dict[str, Any]] = []
    for row in base["results"]["per_query"]:
        query_id = row["query_id"]
        record = by_id.get(query_id, {})
        counts = point_by_query.get(query_id, {})
        per_query.append(
            {
                **row,
                "answer_present": record.get("answer") is not None,
                "answer_points_covered_rate": _answer_point_rate(counts)
                if counts
                else None,
                "answer_points_status_counts": counts,
            }
        )

    answer_metrics = {
        "planned_count": overall.get("planned_count"),
        "attempted_count": overall.get("attempted_count"),
        "successful_count": overall.get("successful_count"),
        "success_rate": overall.get("success_rate"),
        "success_rate_denominator": overall.get("success_rate_denominator"),
        "successful_empty_count": overall.get("successful_empty_count"),
        "failed_count": overall.get("failed_count"),
        "not_executed_count": overall.get("not_executed_count"),
        "missing_count": overall.get("missing_count"),
        "citation_legal_rate": overall.get("citation_legal_rate"),
        "citation_count": overall.get("citation_count", 0),
        "no_answer_refusal_signal_rate": overall.get("no_answer_refusal_signal_rate"),
        "no_answer_refusal_signal_count": overall.get(
            "no_answer_refusal_signal_count", 0
        ),
        "no_answer_answered_on_unanswerable_count": overall.get(
            "no_answer_answered_on_unanswerable_count", 0
        ),
        "no_answer_correct_refusal_rate": overall.get("no_answer_correct_refusal_rate"),
        "no_answer_correct_refusal_count": overall.get(
            "no_answer_correct_refusal_count", 0
        ),
        "no_answer_human_reviewed_count": overall.get(
            "no_answer_human_reviewed_count", 0
        ),
        "no_answer_human_review_coverage": overall.get(
            "no_answer_human_review_coverage"
        ),
        "ambiguous_query_count": overall.get("ambiguous_query_count"),
        "ambiguous_judged_count": ambiguous_summary["judged_count"],
        "ambiguous_pass_rate": ambiguous_summary["pass_rate"],
        "ambiguous_human_review_coverage": ambiguous_summary["human_review_coverage"],
        "cross_semester_all_required_rate": overall.get(
            "cross_semester_all_required_rate"
        ),
        "cross_semester_mean_semester_coverage": overall.get(
            "cross_semester_mean_semester_coverage"
        ),
        "latency_ms": overall.get("latency_ms"),
        "llm_calls": overall.get("llm_calls", 0),
        "tool_calls": overall.get("tool_calls", 0),
        "tokens": overall.get("tokens", 0),
        "cost": overall.get("cost"),
    }
    run_info: dict[str, Any] = {
        "schema_version": ANSWER_RUN_SCHEMA_VERSION,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "run_status": base["run_status"],
        "provenance": provenance,
        "note": (
            "本工具不调用模型；仅统计数据提供的外部回答结果。"
            "引用合法率不等于事实正确率；无答案拒答信号不等于正确拒答；"
            "只有真实人工 no_answer_judgments 才产生正式正确拒答率。"
        ),
        "k": base["k"],
        "dataset_dir": str(root),
        "dataset_version": base["dataset_version"],
        "dataset_validation": base["dataset_validation"],
        "results_source": results_source,
        "results_file_sha256": base.get("results_file_sha256"),
        "model": model,
        "params": params or {},
        "git": base["git"],
        "query_count": len(queries),
        "result_count": len(result_records),
        "provided_result_status_counts": base["provided_result_status_counts"],
        "answer_metrics": answer_metrics,
        "retrieval_metrics": base["results"],
        "answer_points": point_summary,
        "ambiguous_handling": ambiguous_summary,
        "per_query": per_query,
    }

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
        fieldnames = list(per_query[0].keys()) if per_query else []
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in per_query:
                flat = dict(row)
                flat["answer_points_status_counts"] = json.dumps(
                    row["answer_points_status_counts"],
                    ensure_ascii=False,
                    sort_keys=True,
                )
                writer.writerow(flat)
    return run_info
