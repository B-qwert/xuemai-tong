"""运行时 qrels 转换：只接受已确认的运行时 chunk 映射。

输入：
1. 原始题目证据 qrels（chunk_id/version_id 为空或已与映射一致）；
2. ``map_evidence.py`` 输出的逐条证据映射 JSONL（v3，含 provenance）。

输出：
1. 新的 qrels 行（保留原始字段，只补充完整 version_id 与 chunk_id 等字段）；
2. 确定性的变更/拒绝报告。

本模块绝不猜测 ID，也不把 ``synthetic_fixture`` / ``external_unverified`` 自动
提升为真实运行时映射。默认只转换 provenance == ``real_runtime`` 且
``runtime_verified`` 的 matched 行；任何歧义、跨块、父块、手工复核未通过或
版本缺失都会进入拒绝列表并阻止正式转换。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .mapping import normalize_ws

RUNTIME_QRELS_REPORT_SCHEMA = "stage07-runtime-qrels-report-v1"
RUNTIME_QRELS_FIELDS = (
    "chunk_id",
    "version_id",
    "verification_scope",
    "runtime_map_provenance",
)


class RuntimeQrelsError(ValueError):
    """运行时 qrels 转换失败（输入不足、歧义或非真实运行时来源）。"""


@dataclass(frozen=True)
class RuntimeQrelsConversion:
    """转换结果及确定性报告。"""

    rows: list[dict[str, Any]]
    report: dict[str, Any]


def _key(
    query_id: str,
    doc_id: str,
    para_index: Any,
    grade: Any,
    quote: str,
) -> tuple[str, str, Any, Any, str]:
    return (query_id, doc_id, para_index, grade, normalize_ws(quote))


def _qrel_key(row: dict[str, Any]) -> tuple[str, str, Any, Any, str]:
    return _key(
        str(row.get("query_id") or ""),
        str(row.get("file_id") or row.get("doc_id") or ""),
        row.get("para_index"),
        row.get("grade"),
        str(row.get("evidence_quote") or row.get("quote") or ""),
    )


def _mapping_key(row: dict[str, Any]) -> tuple[str, str, Any, Any, str]:
    return _key(
        str(row.get("query_id") or ""),
        str(row.get("source_doc_id") or row.get("file_id") or ""),
        row.get("para_index"),
        row.get("grade"),
        str(row.get("quote") or row.get("evidence_quote") or ""),
    )


def _rejection_reasons(
    mapping_row: dict[str, Any],
    *,
    require_real_runtime: bool,
) -> list[str]:
    """返回不可进入正式运行时 qrels 的原因。"""
    reasons: list[str] = []
    provenance = str(mapping_row.get("runtime_map_provenance") or "")
    if require_real_runtime and provenance != "real_runtime":
        reasons.append(f"provenance 不是 real_runtime: {provenance!r}")
    if mapping_row.get("match_status") != "matched":
        reasons.append(f"映射状态不是 matched: {mapping_row.get('match_status')!r}")
    matched_id = str(mapping_row.get("matched_chunk_id") or "")
    if not matched_id:
        reasons.append("缺少 matched_chunk_id")
    matched_ids = mapping_row.get("matched_chunk_ids") or []
    if len(matched_ids) != 1 or str(matched_ids[0]) != matched_id:
        reasons.append(f"匹配不唯一或 matched_chunk_ids 不一致: {matched_ids!r}")
    if mapping_row.get("chunk_type") != "child":
        reasons.append(f"chunk_type 不是 child: {mapping_row.get('chunk_type')!r}")
    version_id = str(mapping_row.get("version_id") or "")
    if not version_id:
        reasons.append("缺少完整 version_id")
    if require_real_runtime and mapping_row.get("runtime_verified") is not True:
        reasons.append("runtime_verified 不是 true")
    allowed_scopes = (
        ("runtime",)
        if require_real_runtime
        else ("runtime", "runtime_synthetic", "runtime_external_unverified")
    )
    if mapping_row.get("verification_scope") not in allowed_scopes:
        reasons.append(
            f"verification_scope 不在允许范围 {allowed_scopes!r}: "
            f"{mapping_row.get('verification_scope')!r}"
        )
    if mapping_row.get("manual_review_required") is not False:
        reasons.append("manual_review_required 不是 false")
    return reasons


def convert_runtime_qrels(
    qrels: list[dict[str, Any]],
    mapping_rows: list[dict[str, Any]],
    *,
    require_real_runtime: bool = True,
) -> RuntimeQrelsConversion:
    """将原始 qrels 转换为运行时 qrels；任何不合规输入都拒绝而不猜测。"""
    if not qrels:
        raise RuntimeQrelsError("qrels 不能为空")
    if not mapping_rows:
        raise RuntimeQrelsError("运行时证据映射不能为空")
    provenances = {
        str(row.get("runtime_map_provenance") or "")
        for row in mapping_rows
        if row.get("runtime_map_provenance") is not None
    }
    if len(provenances) > 1:
        raise RuntimeQrelsError(
            f"映射行含多个 provenance，无法确定来源: {sorted(provenances)!r}"
        )
    if require_real_runtime and provenances != {"real_runtime"}:
        raise RuntimeQrelsError(
            "正式巡检 qrels 只接受 provenance=real_runtime 的运行时映射；"
            f"当前为 {sorted(provenances)!r}"
        )

    by_key: dict[tuple[str, str, Any, Any, str], list[dict[str, Any]]] = defaultdict(
        list
    )
    for mapping_row in mapping_rows:
        by_key[_mapping_key(mapping_row)].append(mapping_row)

    rows: list[dict[str, Any]] = []
    converted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_output_keys: set[tuple[str, str, Any, Any, str]] = set()
    for index, qrel in enumerate(qrels):
        key = _qrel_key(qrel)
        if key in seen_output_keys:
            rejected.append(
                {
                    "qrel_index": index,
                    "query_id": str(qrel.get("query_id") or ""),
                    "doc_id": str(qrel.get("doc_id") or ""),
                    "reason": "重复的 qrel（同 query/doc/para/quote）",
                }
            )
            continue
        seen_output_keys.add(key)
        candidates = by_key.get(key, [])
        if len(candidates) != 1:
            rejected.append(
                {
                    "qrel_index": index,
                    "query_id": str(qrel.get("query_id") or ""),
                    "doc_id": str(qrel.get("doc_id") or ""),
                    "reason": (
                        f"证据映射无唯一对应（找到 {len(candidates)} 条），"
                        "不得按索引或文本相似度猜测"
                    ),
                }
            )
            continue
        mapping_row = candidates[0]
        reasons = _rejection_reasons(
            mapping_row, require_real_runtime=require_real_runtime
        )
        if reasons:
            rejected.append(
                {
                    "qrel_index": index,
                    "query_id": str(qrel.get("query_id") or ""),
                    "doc_id": str(qrel.get("doc_id") or ""),
                    "reason": "; ".join(reasons),
                }
            )
            continue
        matched_id = str(mapping_row["matched_chunk_id"])
        version_id = str(mapping_row["version_id"])
        old_chunk_id = qrel.get("chunk_id")
        old_version_id = qrel.get("version_id")
        if old_chunk_id not in (None, "") and str(old_chunk_id) != matched_id:
            rejected.append(
                {
                    "qrel_index": index,
                    "query_id": str(qrel.get("query_id") or ""),
                    "doc_id": str(qrel.get("doc_id") or ""),
                    "reason": f"原 qrel chunk_id 与新映射不一致: {old_chunk_id!r} != {matched_id!r}",
                }
            )
            continue
        if old_version_id not in (None, "") and str(old_version_id) != version_id:
            rejected.append(
                {
                    "qrel_index": index,
                    "query_id": str(qrel.get("query_id") or ""),
                    "doc_id": str(qrel.get("doc_id") or ""),
                    "reason": (
                        f"原 qrel version_id 与新映射不一致: {old_version_id!r} != {version_id!r}"
                    ),
                }
            )
            continue
        output_row = dict(qrel)
        output_row.update(
            {
                "chunk_id": matched_id,
                "version_id": version_id,
                "verification_scope": mapping_row["verification_scope"],
                "runtime_map_provenance": mapping_row["runtime_map_provenance"],
            }
        )
        rows.append(output_row)
        converted.append(
            {
                "qrel_index": index,
                "query_id": str(qrel.get("query_id") or ""),
                "doc_id": str(qrel.get("doc_id") or ""),
                "old_chunk_id": old_chunk_id,
                "new_chunk_id": matched_id,
                "old_version_id": old_version_id,
                "new_version_id": version_id,
                "runtime_map_provenance": mapping_row["runtime_map_provenance"],
            }
        )

    report = {
        "schema_version": RUNTIME_QRELS_REPORT_SCHEMA,
        "runtime_map_provenance": (
            next(iter(provenances)) if len(provenances) == 1 else None
        ),
        "require_real_runtime": require_real_runtime,
        "input_qrel_count": len(qrels),
        "mapping_row_count": len(mapping_rows),
        "converted_count": len(rows),
        "rejected_count": len(rejected),
        "converted": converted,
        "rejected": rejected,
        "warnings": [],
    }
    if rejected:
        report["warnings"].append(
            "存在未转换的 qrels；不得把部分转换结果当作完整正式运行时 qrels"
        )
    if not require_real_runtime:
        report["warnings"].append(
            "允许了非 real_runtime 来源用于结构验证；这些结果不得标记为真实运行时映射"
        )
    return RuntimeQrelsConversion(rows=rows, report=report)
