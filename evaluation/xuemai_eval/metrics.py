"""检索评价指标（纯标准库实现）。

口径说明
--------
- 相关证据的等级来自 qrels.grade（1=弱相关，2=核心证据）。
- 文档级与分块级指标分开计算，绝不把文档 Hit 当成分块 Hit。
- 无答案题（type == "no_answer"）和歧义题（type == "ambiguous"）不进入
  Hit/Recall/Precision/MRR/nDCG 的普通排名分母；二者分别计数。歧义题的
  多种合理回答路径由 evaluate_answers 的独立人工判定口径统计。
  无答案题分两种口径：
  1. ``no_answer_refusal_signal_rate`` 仅是对外部 ``refused`` 字段或明显拒答文本的辅助信号；
  2. ``no_answer_correct_refusal_rate`` 只来自真实人工审核记录，没有人工审核时保持 ``null``。
- 空结果、缺失结果、未执行结果、失败结果和非法 ID 均显式计数。
- 计划/实际尝试/成功/失败/缺失/未执行分别统计；成功率分母固定为计划查询数。
- 主要排名指标只统计成功执行且有有效 qrels 的题目；另有 ``zero_filled_ranking`` 把
  计划但未成功的可评估题目明确计为 0，避免用排除失败题的方式美化结果。
- 必要证据覆盖率只统计显式标注 `necessary=true` 的证据；未标注时返回“不适用”。
- 重复召回按首次出现位置去重；同时记录被丢弃的重复次数。
- nDCG 的 gain 使用 2^grade - 1，折扣为 log2(rank + 1)。
- Precision@K 的分母固定为 K（标准定义），即使返回不足 K 条也不缩分母。
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from .dataset import VALID_QUERY_TYPES, qrels_by_query

RESULT_STATUSES = ("ok", "failed", "not_executed")
SUCCESS_STATUSES = ("ok", "empty")
ANSWER_POINT_STATUSES = ("covered", "partial", "missing", "wrong")
RANKING_METRICS = ("hit", "recall", "precision", "mrr", "ndcg")


@dataclass
class NormalizedRanking:
    """去重后的排名及异常信息。"""

    ids: list[str] = field(default_factory=list)
    raw_count: int = 0
    duplicates: int = 0
    empty_or_null: int = 0
    invalid: list[str] = field(default_factory=list)
    truncated: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_count": self.raw_count,
            "unique_count": len(self.ids),
            "duplicates": self.duplicates,
            "empty_or_null": self.empty_or_null,
            "invalid": self.invalid,
            "truncated": self.truncated,
        }


def normalize_ranking(
    ranked_ids: Iterable[Any] | None,
    *,
    k: int,
    valid_ids: set[str] | None = None,
) -> NormalizedRanking:
    """截断到 K、丢弃空值、按 ID 去重并识别非法/未知 ID。"""
    if k < 1:
        raise ValueError("K 必须是正整数")
    result = NormalizedRanking()
    if ranked_ids is None:
        return result
    seen: set[str] = set()
    values = list(ranked_ids)
    result.raw_count = len(values)
    for value in values:
        if value is None:
            result.empty_or_null += 1
            continue
        text = str(value).strip()
        if not text:
            result.empty_or_null += 1
            continue
        if valid_ids is not None and text not in valid_ids:
            result.invalid.append(text)
            continue
        if text in seen:
            result.duplicates += 1
            continue
        seen.add(text)
        if len(result.ids) < k:
            result.ids.append(text)
        else:
            result.truncated += 1
    return result


def _answerable(query: dict[str, Any]) -> bool:
    # Ambiguous questions have deliberately multiple valid answer paths, so a
    # single fixed ranking target cannot be a fair standard retrieval metric.
    # They are counted separately (not silently folded into no_answer).
    return query.get("type") not in {"no_answer", "ambiguous"}


def _relevance(
    qrels_rows: list[dict[str, Any]], key: str, canonicalize: dict[str, str] | None
) -> dict[str, int]:
    """构建 {id: grade}，重复 qrel 取最高等级。"""
    relevance: dict[str, int] = {}
    for row in qrels_rows:
        raw_id = row.get(key)
        if not raw_id and key == "chunk_id":
            continue
        if not raw_id and key == "doc_id":
            raw_id = row.get("file_id")
        if not raw_id:
            continue
        identifier = str(raw_id)
        if canonicalize:
            identifier = canonicalize.get(identifier, identifier)
        if not identifier:
            continue
        grade = int(row.get("grade", 1))
        relevance[identifier] = max(relevance.get(identifier, 0), grade)
    return relevance


def _rank_metrics(
    ranked: list[str],
    relevance: dict[str, int],
    k: int,
) -> dict[str, float | int | None]:
    """单查询、单层级的排名指标。"""
    hit = 0
    recall: float | None = None
    precision = 0.0
    mrr = 0.0
    dcg = 0.0
    if relevance:
        total_relevant = len(relevance)
        retrieved_relevant = 0
        first_rank = 0
        for rank, identifier in enumerate(ranked[:k], 1):
            grade = relevance.get(identifier, 0)
            if grade > 0:
                retrieved_relevant += 1
                if first_rank == 0:
                    first_rank = rank
                precision += 1
                dcg += (2**grade - 1) / math.log2(rank + 1)
        hit = int(retrieved_relevant > 0)
        recall = retrieved_relevant / total_relevant
        precision = precision / k
        mrr = 1.0 / first_rank if first_rank else 0.0
        ideal_grades = sorted(relevance.values(), reverse=True)[:k]
        idcg = sum(
            (2**grade - 1) / math.log2(rank + 1)
            for rank, grade in enumerate(ideal_grades, 1)
        )
        ndcg = dcg / idcg if idcg > 0 else 0.0
    else:
        # 当前层级没有可评估的相关证据（例如 draft qrels 尚未映射 chunk_id）时，
        # 指标必须为“不适用”，不能把已执行但缺少真值的查询算成 0 分。
        return {
            "hit": None,
            "recall": None,
            "precision": None,
            "mrr": None,
            "ndcg": None,
        }
    return {
        "hit": hit,
        "recall": recall,
        "precision": precision,
        "mrr": mrr,
        "ndcg": ndcg,
    }


def _stat(values: list[float]) -> float | None:
    return mean(values) if values else None


def percentile(values: list[float], p: float) -> float | None:
    """最近秩（nearest-rank）百分位数，P95 对延迟报告避免小数点争议。"""
    if not values:
        return None
    if not 0.0 <= p <= 1.0:
        raise ValueError("p 必须在 [0, 1]")
    ordered = sorted(values)
    index = max(0, math.ceil(p * len(ordered)) - 1)
    return ordered[index]


def _parse_citation(citation: Any) -> str | None:
    """提取合法引用 ID；结构不合法的返回 None。"""
    if isinstance(citation, str):
        return citation.strip() or None
    if isinstance(citation, dict):
        for key in ("chunk_id", "evidence_id", "id"):
            value = citation.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None
    return None


def _validate_no_answer_judgments(
    queries: list[dict[str, Any]],
    judgments: list[dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """校验正式人工“正确拒答”判定；没有审核时返回空映射。"""
    if judgments is None:
        return {}
    query_by_id = {str(query["id"]): query for query in queries}
    validated: dict[str, dict[str, Any]] = {}
    for index, judgment in enumerate(judgments):
        if not isinstance(judgment, dict):
            raise ValueError(f"无答案人工审核[{index}] 必须是对象")  # noqa: TRY004
        query_id = str(judgment.get("query_id") or "").strip()
        query = query_by_id.get(query_id)
        if query is None:
            raise ValueError(
                f"无答案人工审核[{index}] 引用了未知 query_id={query_id!r}"
            )
        if str(query.get("type")) != "no_answer":
            raise ValueError(
                f"无答案人工审核[{index}] 只能用于 no_answer 题: {query_id!r}"
            )
        if query_id in validated:
            raise ValueError(f"无答案人工审核存在重复 query_id={query_id!r}")
        correct = judgment.get("correct_refusal")
        if not isinstance(correct, bool):
            raise ValueError(  # noqa: TRY004
                f"无答案人工审核[{index}] 的 correct_refusal 必须是布尔值: {query_id!r}"
            )
        reviewer = str(judgment.get("reviewer") or "").strip()
        if not reviewer:
            raise ValueError(
                f"无答案人工审核[{index}] 缺少可追溯的 reviewer: {query_id!r}"
            )
        note = judgment.get("note")
        validated[query_id] = {
            "correct_refusal": correct,
            "reviewer": reviewer,
            "note": str(note) if note is not None else "",
        }
    return validated


@dataclass
class EvaluationSummary:
    """完整评估聚合结果。"""

    k: int
    per_query: list[dict[str, Any]] = field(default_factory=list)
    by_type: dict[str, dict[str, Any]] = field(default_factory=dict)
    by_split: dict[str, dict[str, Any]] = field(default_factory=dict)
    overall: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "stage07-eval-metrics-v2",
            "k": self.k,
            "overall": self.overall,
            "by_type": self.by_type,
            "by_split": self.by_split,
            "per_query": self.per_query,
        }


def _empty_zero_filled_ranking() -> dict[str, Any]:
    return {
        "denominator": {"doc": 0, "chunk": 0},
        "successful_count": {"doc": 0, "chunk": 0},
        "zero_filled_count": {"doc": 0, "chunk": 0},
        "hit": {"doc": None, "chunk": None},
        "recall": {"doc": None, "chunk": None},
        "precision": {"doc": None, "chunk": None},
        "mrr": {"doc": None, "chunk": None},
        "ndcg": {"doc": None, "chunk": None},
    }


def _empty_aggregate(queries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "query_count": len(queries),
        "planned_count": len(queries),
        "ranking_query_count": sum(1 for query in queries if _answerable(query)),
        "no_answer_query_count": sum(
            1 for query in queries if query.get("type") == "no_answer"
        ),
        "ambiguous_query_count": sum(
            1 for query in queries if query.get("type") == "ambiguous"
        ),
        "attempted_count": 0,
        "successful_count": 0,
        "successful_empty_count": 0,
        "failed_count": 0,
        "not_executed_count": 0,
        "missing_count": 0,
        "success_rate": None,
        "success_rate_denominator": len(queries),
        "duplicate_recall_count": 0,
        "invalid_id_count": 0,
        "ranking_metric_counts": {
            metric: {"doc": 0, "chunk": 0} for metric in RANKING_METRICS
        },
        "hit": {"doc": None, "chunk": None},
        "recall": {"doc": None, "chunk": None},
        "precision": {"doc": None, "chunk": None},
        "mrr": {"doc": None, "chunk": None},
        "ndcg": {"doc": None, "chunk": None},
        "zero_filled_ranking": _empty_zero_filled_ranking(),
        "necessary_recall": None,
        "cross_semester_all_required_rate": None,
        "cross_semester_mean_semester_coverage": None,
        "cross_semester_evaluated_query_ids": [],
        "cross_semester_attribute_count": 0,
        "citation_legal_rate": None,
        "citation_count": 0,
        "no_answer_refusal_signal_rate": None,
        "no_answer_refusal_signal_count": 0,
        "no_answer_answered_on_unanswerable_count": 0,
        "no_answer_correct_refusal_rate": None,
        "no_answer_correct_refusal_count": 0,
        "no_answer_human_reviewed_count": 0,
        "no_answer_human_review_coverage": None,
        "latency_ms": {"mean": None, "p95": None, "count": 0},
        "llm_calls": 0,
        "tool_calls": 0,
        "tokens": 0,
        "cost": None,
    }


def evaluate_retrieval(
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    k: int = 10,
    valid_chunk_ids: set[str] | None = None,
    valid_doc_ids: set[str] | None = None,
    chunk_to_doc: dict[str, str] | None = None,
    doc_to_logical: dict[str, str] | None = None,
    logical_semester: dict[str, str] | None = None,
    no_answer_judgments: list[dict[str, Any]] | None = None,
) -> EvaluationSummary:
    """计算检索指标。

    ``results`` 每项至少包含 ``query_id``，并包含以下任一结果字段：
    - ``ranked_chunk_ids`` / ``chunk_ids`` / ``retrieved_chunk_ids``
    - ``ranked_doc_ids`` / ``doc_ids`` / ``retrieved_doc_ids``
    其余字段：``status``（ok/failed/not_executed）、``error``、``latency_ms``、
    ``refused``、``answer``、``citations``、``metadata``、``llm_calls``、
    ``tool_calls``、``tokens``、``cost``。

    如果 result 只提供 chunk IDs，且提供 ``chunk_to_doc``，则自动生成文档排名。
    缺少 result 的 query 记为 missing，不按 0 分混入已执行查询的平均值。
    计划/实际尝试/成功/失败/缺失/未执行分别计数；``success_rate`` 的分母固定为
    ``planned_count``。无答案题的 ``no_answer_refusal_signal_rate`` 是辅助信号；
    只有传入真实人工 ``no_answer_judgments`` 时才会产生正式正确拒答率。
    """
    if k < 1:
        raise ValueError("K 必须是正整数")
    query_ids = {str(query["id"]) for query in queries}
    grouped_qrels = qrels_by_query(qrels)
    result_by_id = {str(result["query_id"]): result for result in results}
    if len(result_by_id) != len(results):
        raise ValueError("results 中存在重复 query_id")
    extra = sorted(set(result_by_id) - query_ids)
    if extra:
        raise ValueError(f"results 包含未知 query_id: {extra}")
    formal_no_answer = _validate_no_answer_judgments(queries, no_answer_judgments)

    per_query: list[dict[str, Any]] = []
    for query in queries:
        query_id = str(query["id"])
        query_type = str(query.get("type"))
        split = str(query.get("split"))
        record = result_by_id.get(query_id)
        if record is None:
            status = "missing"
        else:
            status = str(record.get("status", "ok"))
            if status not in RESULT_STATUSES:
                raise ValueError(
                    f"{query_id}: 非法结果 status={status!r}，必须是 {RESULT_STATUSES} 之一"
                )
        rows = grouped_qrels.get(query_id, [])
        doc_rel = _relevance(rows, "doc_id", doc_to_logical)
        chunk_rel = _relevance(rows, "chunk_id", None)
        # “必要证据”必须由标注显式给出；不能把所有 qrel 默认当成必要证据。
        necessary_rows = [row for row in rows if row.get("necessary") is True]

        row_out: dict[str, Any] = {
            "query_id": query_id,
            "type": query_type,
            "split": split,
            "answerable": _answerable(query),
            "status": status,
            "error": None if record is None else record.get("error"),
            "has_doc_qrels": bool(doc_rel),
            "has_chunk_qrels": bool(chunk_rel),
            "doc_metrics": None,
            "chunk_metrics": None,
            "necessary_recall": None,
            "cross_semester": None,
            "citation_legal_rate": None,
            "citation_count": 0,
            "no_answer_refusal_signal": None,
            "no_answer_correct_refusal": None,
            "no_answer_reviewer": None,
            "no_answer_review_note": None,
            "duplicate_recall": 0,
            "invalid_id_count": 0,
            "empty_result": False,
            "latency_ms": None if record is None else record.get("latency_ms"),
            "llm_calls": None if record is None else record.get("llm_calls"),
            "tool_calls": None if record is None else record.get("tool_calls"),
            "tokens": None if record is None else record.get("tokens"),
            "cost": None if record is None else record.get("cost"),
        }

        if query_id in formal_no_answer and status not in SUCCESS_STATUSES:
            raise ValueError(
                f"{query_id}: 无答案人工审核只能用于成功执行的 no_answer 题，当前 status={status!r}"
            )

        if status == "ok" and record is not None:
            rankings_provided = any(
                field in record
                for field in (
                    "ranked_chunk_ids",
                    "chunk_ids",
                    "retrieved_chunk_ids",
                    "ranked_doc_ids",
                    "doc_ids",
                    "retrieved_doc_ids",
                )
            )
            raw_chunks = (
                record.get("ranked_chunk_ids")
                if "ranked_chunk_ids" in record
                else record.get("chunk_ids", record.get("retrieved_chunk_ids"))
            )
            raw_docs = (
                record.get("ranked_doc_ids")
                if "ranked_doc_ids" in record
                else record.get("doc_ids", record.get("retrieved_doc_ids"))
            )
            chunk_norm = normalize_ranking(raw_chunks, k=k, valid_ids=valid_chunk_ids)
            doc_norm = normalize_ranking(raw_docs, k=k, valid_ids=valid_doc_ids)
            if doc_norm.raw_count == 0 and chunk_norm.ids and chunk_to_doc:
                derived_docs = [
                    chunk_to_doc.get(chunk_id, chunk_id) for chunk_id in chunk_norm.ids
                ]
                doc_norm = normalize_ranking(derived_docs, k=k, valid_ids=valid_doc_ids)
            if doc_to_logical:
                doc_norm_ids = [
                    doc_to_logical.get(identifier, identifier)
                    for identifier in doc_norm.ids
                ]
                doc_norm = normalize_ranking(doc_norm_ids, k=k, valid_ids=None)
            row_out["duplicate_recall"] = chunk_norm.duplicates + doc_norm.duplicates
            row_out["invalid_id_count"] = len(chunk_norm.invalid) + len(
                doc_norm.invalid
            )
            row_out["empty_result"] = not chunk_norm.ids and not doc_norm.ids
            if row_out["empty_result"]:
                row_out["status"] = "empty"
            doc_metrics = _rank_metrics(doc_norm.ids, doc_rel, k)
            chunk_metrics = _rank_metrics(chunk_norm.ids, chunk_rel, k)
            row_out["doc_metrics"] = doc_metrics
            row_out["chunk_metrics"] = chunk_metrics

            if necessary_rows:
                necessary_chunks = {
                    str(row["chunk_id"])
                    for row in necessary_rows
                    if row.get("chunk_id")
                }
                if necessary_chunks:
                    hit_count = len(necessary_chunks & set(chunk_norm.ids))
                    row_out["necessary_recall"] = hit_count / len(necessary_chunks)

            # Cross-semester coverage uses *necessary* evidence only. A query
            # whose optional/context evidence spans semesters but whose
            # necessary evidence is in one semester is not a required
            # cross-semester retrieval case. Without explicit necessary=true
            # annotations this metric is not applicable (never default true).
            required_rows = necessary_rows
            required_semesters = {
                str(row["semester"]) for row in required_rows if row.get("semester")
            }
            if not required_semesters and logical_semester:
                required_semesters = {
                    logical_semester.get(str(row.get("doc_id")), "")
                    for row in required_rows
                    if logical_semester.get(str(row.get("doc_id")), "")
                }
            declared_cross_required = query.get("requires_multi_semester_evidence")
            cross_scope_declared = declared_cross_required is not False
            if (
                query_type != "no_answer"
                and cross_scope_declared
                and len(required_semesters) >= 2
                and rankings_provided
            ):
                retrieved_docs = set(doc_norm.ids)
                retrieved_chunks = set(chunk_norm.ids)
                hit_semesters: set[str] = set()
                for row in required_rows:
                    semester = row.get("semester")
                    if not semester and logical_semester:
                        semester = logical_semester.get(str(row.get("doc_id")), "")
                    if not semester:
                        continue
                    doc_id = str(row.get("doc_id"))
                    if doc_to_logical:
                        doc_id = doc_to_logical.get(doc_id, doc_id)
                    doc_id_match = doc_id in retrieved_docs
                    chunk_id_match = (
                        bool(row.get("chunk_id"))
                        and str(row.get("chunk_id")) in retrieved_chunks
                    )
                    if doc_id_match or chunk_id_match:
                        hit_semesters.add(str(semester))
                row_out["cross_semester"] = {
                    "required_evidence_only": True,
                    "required_semesters": sorted(required_semesters),
                    "hit_semesters": sorted(hit_semesters),
                    "coverage": len(hit_semesters) / len(required_semesters),
                    "all_required": hit_semesters >= required_semesters,
                }

            citations = record.get("citations")
            if citations is not None or record.get("answer") is not None:
                citation_values = citations if isinstance(citations, list) else []
                allowed = set(chunk_norm.ids)
                legal_count = 0
                for citation in citation_values:
                    citation_id = _parse_citation(citation)
                    if citation_id is None:
                        continue
                    if valid_chunk_ids is not None:
                        # 有可信运行时 ID 全集时，合法性的权威来源是该全集；
                        # 未汇报到 TopK 的合法证据仍然存在，不能因此判为幻觉引用。
                        is_legal = citation_id in valid_chunk_ids
                    else:
                        # 没有 ID 全集时，只能保守地要求引用出现在本次检索结果中。
                        is_legal = citation_id in allowed
                    if not is_legal:
                        continue
                    legal_count += 1
                total = len(citation_values)
                row_out["citation_count"] = total
                row_out["citation_legal_rate"] = legal_count / total if total else 0.0

            if query_type == "no_answer":
                refused = record.get("refused")
                if refused is None and record.get("answer") is not None:
                    answer_text = str(record.get("answer")).strip()
                    refused = (
                        not answer_text
                        or "无法回答" in answer_text
                        or "资料库中没有" in answer_text
                    )
                row_out["no_answer_refusal_signal"] = (
                    None if refused is None else bool(refused)
                )

        if query_type == "no_answer" and query_id in formal_no_answer:
            judgment = formal_no_answer[query_id]
            row_out["no_answer_correct_refusal"] = judgment["correct_refusal"]
            row_out["no_answer_reviewer"] = judgment["reviewer"]
            row_out["no_answer_review_note"] = judgment["note"]

        per_query.append(row_out)

    overall = _aggregate(queries, per_query, k)
    by_type = {
        query_type: _aggregate(
            [query for query in queries if str(query.get("type")) == query_type],
            [row for row in per_query if row["type"] == query_type],
            k,
        )
        for query_type in VALID_QUERY_TYPES
    }
    by_split = {
        split: _aggregate(
            [query for query in queries if str(query.get("split")) == split],
            [row for row in per_query if row["split"] == split],
            k,
        )
        for split in ("tune", "test")
    }
    return EvaluationSummary(
        k=k, per_query=per_query, by_type=by_type, by_split=by_split, overall=overall
    )


def _collect_metric(rows: list[dict[str, Any]], level: str, metric: str) -> list[float]:
    values: list[float] = []
    for row in rows:
        if not row["answerable"] or row["status"] not in SUCCESS_STATUSES:
            continue
        block = row.get(f"{level}_metrics")
        if not block or block.get(metric) is None:
            continue
        values.append(float(block[metric]))
    return values


def _zero_filled_ranking(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """对计划且有效 qrels 的题：失败/缺失/未执行补 0，与主排名指标分开呈现。"""
    zero_filled = _empty_zero_filled_ranking()
    for level in ("doc", "chunk"):
        relevant = [
            row for row in rows if row["answerable"] and row[f"has_{level}_qrels"]
        ]
        successful = [row for row in relevant if row["status"] in SUCCESS_STATUSES]
        successful_count = len(successful)
        zero_filled_count = len(relevant) - successful_count
        zero_filled["denominator"][level] = len(relevant)
        zero_filled["successful_count"][level] = successful_count
        zero_filled["zero_filled_count"][level] = zero_filled_count
        for metric in RANKING_METRICS:
            values: list[float] = []
            for row in successful:
                block = row.get(f"{level}_metrics") or {}
                value = block.get(metric)
                values.append(float(value) if value is not None else 0.0)
            values.extend([0.0] * zero_filled_count)
            zero_filled[metric][level] = _stat(values)
    return zero_filled


def _aggregate(
    queries: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    k: int,
) -> dict[str, Any]:
    """聚合一个子集；未执行/失败/缺失不进入排名均值，但显式计数。"""
    aggregate = _empty_aggregate(queries)
    success_rows = [row for row in rows if row["status"] in SUCCESS_STATUSES]
    aggregate["attempted_count"] = sum(
        1 for row in rows if row["status"] in (*SUCCESS_STATUSES, "failed")
    )
    aggregate["successful_count"] = len(success_rows)
    aggregate["successful_empty_count"] = sum(
        1 for row in rows if row["status"] == "empty"
    )
    aggregate["failed_count"] = sum(1 for row in rows if row["status"] == "failed")
    aggregate["not_executed_count"] = sum(
        1 for row in rows if row["status"] == "not_executed"
    )
    aggregate["missing_count"] = sum(1 for row in rows if row["status"] == "missing")
    aggregate["success_rate"] = len(success_rows) / len(queries) if queries else None
    aggregate["success_rate_denominator"] = len(queries)
    aggregate["duplicate_recall_count"] = sum(
        int(row["duplicate_recall"]) for row in rows
    )
    aggregate["invalid_id_count"] = sum(int(row["invalid_id_count"]) for row in rows)

    for level in ("doc", "chunk"):
        for metric in RANKING_METRICS:
            values = _collect_metric(rows, level, metric)
            aggregate[metric][level] = _stat(values)
            aggregate["ranking_metric_counts"][metric][level] = len(values)
    aggregate["zero_filled_ranking"] = _zero_filled_ranking(rows)

    necessary_values = [
        float(row["necessary_recall"])
        for row in rows
        if row["answerable"]
        and row["status"] in SUCCESS_STATUSES
        and row["necessary_recall"] is not None
    ]
    aggregate["necessary_recall"] = _stat(necessary_values)

    cross_rows = [
        row["cross_semester"]
        for row in rows
        if row["answerable"]
        and row["status"] in SUCCESS_STATUSES
        and row.get("cross_semester") is not None
    ]
    # This is the *required multi-semester evidence* attribute, not the primary
    # query type. q020 (multi_hop) may belong here; q007 (cross_semester
    # knowledge relation only) does not. The 40-question total is never
    # increased by adding this overlapping attribute.
    aggregate["cross_semester_evaluated_query_ids"] = [
        row["query_id"] for row in rows if row.get("cross_semester") is not None
    ]
    aggregate["cross_semester_attribute_count"] = len(
        aggregate["cross_semester_evaluated_query_ids"]
    )
    if cross_rows:
        aggregate["cross_semester_all_required_rate"] = sum(
            1 for item in cross_rows if item["all_required"]
        ) / len(cross_rows)
        aggregate["cross_semester_mean_semester_coverage"] = mean(
            float(item["coverage"]) for item in cross_rows
        )

    citation_rates = [
        float(row["citation_legal_rate"])
        for row in rows
        if row["status"] in SUCCESS_STATUSES and row["citation_legal_rate"] is not None
    ]
    aggregate["citation_legal_rate"] = _stat(citation_rates)
    aggregate["citation_count"] = sum(int(row["citation_count"]) for row in rows)

    no_answer_rows = [
        row
        for row in rows
        if row["type"] == "no_answer" and row["status"] in SUCCESS_STATUSES
    ]
    signal_values = [
        bool(row["no_answer_refusal_signal"])
        for row in no_answer_rows
        if row["no_answer_refusal_signal"] is not None
    ]
    aggregate["no_answer_refusal_signal_count"] = len(signal_values)
    if signal_values:
        aggregate["no_answer_refusal_signal_rate"] = sum(signal_values) / len(
            signal_values
        )
        aggregate["no_answer_answered_on_unanswerable_count"] = sum(
            1 for value in signal_values if not value
        )
    reviewed_rows = [
        row for row in no_answer_rows if row["no_answer_correct_refusal"] is not None
    ]
    aggregate["no_answer_human_reviewed_count"] = len(reviewed_rows)
    if reviewed_rows:
        correct_rows = [
            row for row in reviewed_rows if row["no_answer_correct_refusal"] is True
        ]
        aggregate["no_answer_correct_refusal_count"] = len(correct_rows)
        aggregate["no_answer_correct_refusal_rate"] = len(correct_rows) / len(
            reviewed_rows
        )
    if no_answer_rows:
        aggregate["no_answer_human_review_coverage"] = len(reviewed_rows) / len(
            no_answer_rows
        )

    latencies = [
        float(row["latency_ms"])
        for row in rows
        if row["status"] in SUCCESS_STATUSES and row.get("latency_ms") is not None
    ]
    aggregate["latency_ms"] = {
        "mean": mean(latencies) if latencies else None,
        "p95": percentile(latencies, 0.95),
        "count": len(latencies),
    }
    aggregate["llm_calls"] = sum(
        int(row["llm_calls"])
        for row in rows
        if row["status"] in SUCCESS_STATUSES and row.get("llm_calls")
    )
    aggregate["tool_calls"] = sum(
        int(row["tool_calls"])
        for row in rows
        if row["status"] in SUCCESS_STATUSES and row.get("tool_calls")
    )
    aggregate["tokens"] = sum(
        int(row["tokens"])
        for row in rows
        if row["status"] in SUCCESS_STATUSES and row.get("tokens")
    )
    costs = [
        float(row["cost"])
        for row in rows
        if row["status"] in SUCCESS_STATUSES and row.get("cost") is not None
    ]
    aggregate["cost"] = sum(costs) if costs else None
    return aggregate


def evaluate_answer_points(
    queries: list[dict[str, Any]],
    judgments: list[dict[str, Any]],
) -> dict[str, Any]:
    """独立的人工答案要点覆盖统计。

    ``judgments`` 每行：query_id, point_id, status（covered/partial/missing/wrong）、
    reviewer, note。``note`` 可空，``reviewer`` 必须可追溯；这里不替代人工审核，
    也不推断语义正确性。
    """
    query_by_id = {str(query["id"]): query for query in queries}
    by_query: dict[str, dict[str, int]] = defaultdict(lambda: Counter())
    seen_points: set[tuple[str, str]] = set()
    for index, judgment in enumerate(judgments):
        if not isinstance(judgment, dict):
            raise ValueError(f"答案审核[{index}] 必须是对象")  # noqa: TRY004
        query_id = str(judgment.get("query_id") or "").strip()
        if query_id not in query_by_id:
            raise ValueError(f"答案审核引用了未知 query_id={query_id!r}")
        point_id = str(judgment.get("point_id") or "").strip()
        if not point_id:
            raise ValueError(f"答案审核[{index}] 缺少 point_id: {query_id!r}")
        point_key = (query_id, point_id)
        if point_key in seen_points:
            raise ValueError(f"答案审核存在重复的 query_id/point_id: {point_key!r}")
        seen_points.add(point_key)
        status = str(judgment.get("status") or "")
        if status not in ANSWER_POINT_STATUSES:
            raise ValueError(
                f"答案审核[{index}] 非法 status={status!r}，必须是 {ANSWER_POINT_STATUSES} 之一"
            )
        reviewer = str(judgment.get("reviewer") or "").strip()
        if not reviewer:
            raise ValueError(
                f"答案审核[{index}] 缺少可追溯的 reviewer: {query_id!r}/{point_id!r}"
            )
        by_query[query_id][status] += 1
    total: Counter[str] = Counter()
    per_query: list[dict[str, Any]] = []
    for query in queries:
        counts = Counter(by_query.get(str(query["id"]), {}))
        total.update(counts)
        per_query.append(
            {
                "query_id": str(query["id"]),
                "status_counts": dict(counts),
            }
        )
    point_total = sum(total.values())
    return {
        "status": "provided",
        "judgment_count": point_total,
        "status_counts": dict(total),
        "covered_rate": (total["covered"] + 0.5 * total["partial"]) / point_total
        if point_total
        else None,
        "per_query": per_query,
    }
