"""评估数据集逐题审核工具（只依赖标准库与盘点 JSON）。"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .dataset import validate_dataset
from .mapping import normalize_ws

AUTO_COLUMNS = [
    "query_id",
    "type",
    "split",
    "query",
    "qrel_count",
    "evidence_semesters",
    "evidence_doc_ids",
    "duplicate_para_groups",
    "quote_not_found_count",
    "para_mismatch_count",
    "page_mismatch_count",
    "fabricated_chunk_id_count",
    "auto_warnings",
    "ai_review_findings",
    "recommended_action",
    "review_priority",
    "human_decision",
    "review_status",
]


def _doc_semesters(
    rows: list[dict[str, Any]], docs: dict[str, dict[str, Any]]
) -> list[str]:
    semesters = {
        str(docs.get(str(row.get("doc_id")), {}).get("semester"))
        for row in rows
        if docs.get(str(row.get("doc_id")), {}).get("semester")
    }
    return sorted(semesters)


def _find_paragraph(doc: dict[str, Any], para_index: Any) -> dict[str, Any] | None:
    for paragraph in doc.get("paragraphs", []):
        if paragraph.get("para_index") == para_index:
            return paragraph
    return None


def _probe_terms(
    query_notes: dict[str, Any], inventory_docs: list[dict[str, Any]]
) -> list[str]:
    hits: list[str] = []
    for term in query_notes.get("no_answer_probe_terms", []):
        normalized = normalize_ws(str(term)).lower()
        found = False
        for doc in inventory_docs:
            for paragraph in doc.get("paragraphs", []):
                if normalized in normalize_ws(str(paragraph.get("text", ""))).lower():
                    found = True
                    break
            if found:
                break
        hits.append(f"{term}={'hits' if found else 'no_hits'}")
    return hits


def audit_dataset(
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    inventory: dict[str, Any],
    notes: dict[str, Any],
) -> dict[str, Any]:
    """生成逐题审核行与汇总；notes 是本轮 AI 审核发现，需人工决策后再改数据集。"""
    docs = {str(doc["file_id"]): doc for doc in inventory.get("documents", [])}
    validation = validate_dataset(queries, qrels, docs=docs)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in qrels:
        grouped[str(row.get("query_id"))].append(row)

    warnings_by_query: dict[str, list[str]] = defaultdict(list)
    for warning in validation.warnings:
        prefix = warning.split(":", 1)[0]
        warnings_by_query[prefix].append(warning)

    rows: list[dict[str, Any]] = []
    for query in queries:
        query_id = str(query.get("id"))
        evidence_rows = grouped.get(query_id, [])
        doc_ids = sorted({str(row.get("doc_id")) for row in evidence_rows})
        semesters = _doc_semesters(evidence_rows, docs)

        duplicate_groups: Counter[tuple[str, Any]] = Counter()
        quote_not_found = 0
        para_mismatch = 0
        page_mismatch = 0
        fabricated_chunk_ids = 0
        evidence_issues: list[str] = []
        for row in evidence_rows:
            doc_id = str(row.get("doc_id"))
            doc = docs.get(doc_id)
            if doc is None:
                evidence_issues.append(f"未知 doc_id={doc_id}")
                continue
            paragraph = _find_paragraph(doc, row.get("para_index"))
            quote = normalize_ws(str(row.get("evidence_quote", "")))
            if paragraph is None:
                quote_not_found += 1
                para_mismatch += 1
                evidence_issues.append(f"{doc_id} p{row.get('para_index')} 不存在")
                paragraph = None
            elif quote and quote not in normalize_ws(str(paragraph.get("text", ""))):
                quote_not_found += 1
                evidence_issues.append(
                    f"{doc_id} p{row.get('para_index')} quote 未在段落中精确出现"
                )
            if (
                row.get("page") is not None
                and paragraph is not None
                and paragraph.get("page") is not None
                and row.get("page") != paragraph.get("page")
            ):
                page_mismatch += 1
                evidence_issues.append(
                    f"{doc_id} p{row.get('para_index')} page 标注 "
                    f"{row.get('page')} != {paragraph.get('page')}"
                )
            duplicate_groups[(doc_id, row.get("para_index"))] += 1
            if row.get("chunk_id") is not None:
                # 当前 draft 数据集应尚未填写 chunk_id；非空可能是伪造或尚未核验。
                fabricated_chunk_ids += 1
                evidence_issues.append(
                    f"{doc_id} p{row.get('para_index')} 数据集预填 chunk_id={row.get('chunk_id')!r}，draft 阶段不应可信"
                )

        duplicate_summary = [
            f"{doc_id}:p{para}={count}条"
            for (doc_id, para), count in sorted(duplicate_groups.items())
            if count > 1
        ]
        if duplicate_summary:
            evidence_issues.append("同段落重复证据: " + "; ".join(duplicate_summary))

        auto_warnings = list(warnings_by_query.get(query_id, []))
        if len(semesters) >= 2 and query.get("type") != "cross_semester":
            auto_warnings.append(
                f"evidence spans {len(semesters)} semesters {semesters} "
                f"but type={query.get('type')}"
            )
        if query.get("type") == "cross_semester" and len(semesters) < 2:
            auto_warnings.append(
                f"cross_semester 但证据学期={semesters}，需补跨学期证据或改类"
            )
        if query.get("type") == "no_answer":
            probe = _probe_terms(
                notes.get(query_id, {}), inventory.get("documents", [])
            )
            if probe:
                auto_warnings.append("no_answer 关键词探针: " + "; ".join(probe))

        note = notes.get(query_id, {})
        findings = list(note.get("ai_review_findings", []))
        findings.extend(evidence_issues)
        rows.append(
            {
                "query_id": query_id,
                "type": query.get("type"),
                "split": query.get("split"),
                "query": query.get("query"),
                "qrel_count": len(evidence_rows),
                "evidence_semesters": ";".join(semesters),
                "evidence_doc_ids": ";".join(doc_ids),
                "duplicate_para_groups": "; ".join(duplicate_summary),
                "quote_not_found_count": quote_not_found,
                "para_mismatch_count": para_mismatch,
                "page_mismatch_count": page_mismatch,
                "fabricated_chunk_id_count": fabricated_chunk_ids,
                "auto_warnings": "; ".join(auto_warnings),
                "ai_review_findings": "; ".join(findings),
                "recommended_action": note.get("recommended_action", "人工复核"),
                "review_priority": note.get("review_priority", "medium"),
                "human_decision": "",
                "review_status": "pending_human_review",
            }
        )

    return {
        "validation": validation.to_dict(),
        "query_count": len(queries),
        "qrel_count": len(qrels),
        "rows": rows,
    }


def write_audit_csv(rows: list[dict[str, Any]], path: str | Path) -> None:
    """写逐题审核 CSV；human_decision 留空供成员B与队长填写。"""
    import csv

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=AUTO_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in AUTO_COLUMNS})


def load_audit_notes(path: str | Path) -> dict[str, Any]:
    """读取 AI 审核备注 JSON。"""
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("审核备注顶层必须是 JSON 对象")  # noqa: TRY004
    return value
