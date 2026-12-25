"""评估数据集的读取、Schema 校验与轻量工具。

本模块只使用 Python 标准库，不导入 chromadb、langgraph 等 AI 依赖。
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VALID_QUERY_TYPES: tuple[str, ...] = (
    "cross_semester",
    "multi_hop",
    "single_hop",
    "no_answer",
    "ambiguous",
)
VALID_SPLITS: tuple[str, ...] = ("tune", "test")
VALID_GRADES: tuple[int, ...] = (1, 2)
REQUIRED_QUERY_FIELDS: tuple[str, ...] = ("id", "query", "type", "split")
REQUIRED_QREL_FIELDS: tuple[str, ...] = (
    "query_id",
    "doc_id",
    "file_name",
    "para_index",
    "grade",
    "evidence_quote",
    "chunk_id",
    "status",
)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    """读取 JSONL，保留原始行顺序；空行忽略。"""
    records: list[dict[str, Any]] = []
    for line_no, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no} 不是合法 JSON: {exc}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_no} JSON 顶层必须是对象")  # noqa: TRY004
        records.append(value)
    return records


def write_jsonl(path: str | Path, records: Iterable[dict[str, Any]]) -> None:
    """写入 JSONL（UTF-8，非 ASCII 不转义）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(record, ensure_ascii=False, sort_keys=True) for record in records
    ]
    target.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def load_json(path: str | Path) -> dict[str, Any]:
    """读取 JSON 对象。"""
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} 顶层必须是 JSON 对象")  # noqa: TRY004
    return value


def load_dataset(
    dataset_dir: str | Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """读取一个数据集版本目录（queries/qrels/META）。"""
    root = Path(dataset_dir)
    return (
        read_jsonl(root / "queries.jsonl"),
        read_jsonl(root / "qrels.jsonl"),
        load_json(root / "META.json"),
    )


def _evidence_semesters(query: dict[str, Any], rows: list[dict[str, Any]]) -> set[str]:
    """从 qrels 或 queries.expected_evidence 读取证据的真实学期；不读问题自述。"""
    semesters: set[str] = set()
    if rows and all(
        isinstance(row.get("semester"), str) and row.get("semester") for row in rows
    ):
        semesters.update(row["semester"] for row in rows)
        return semesters
    expected = query.get("expected_evidence", [])
    if not isinstance(expected, list):
        return semesters
    expected_semesters = {
        row.get("semester")
        for row in expected
        if isinstance(row, dict)
        and isinstance(row.get("semester"), str)
        and row.get("semester")
    }
    # qrels 没有 semester 时，expected_evidence 是数据集的证据标注，
    # 允许用它做静态跨学期检查；真实学期仍应由 inventory 交叉核验。
    if expected_semesters:
        semesters.update(expected_semesters)
    return semesters


@dataclass
class DatasetReport:
    """数据集 Schema 校验结果。"""

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    type_counts: dict[str, int] = field(default_factory=dict)
    split_counts: dict[str, int] = field(default_factory=dict)
    type_split_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    qrel_count: int = 0
    query_count: int = 0
    duplicate_doc_pairs: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
            "query_count": self.query_count,
            "qrel_count": self.qrel_count,
            "type_counts": self.type_counts,
            "split_counts": self.split_counts,
            "type_split_counts": self.type_split_counts,
            "duplicate_doc_pairs": [list(pair) for pair in self.duplicate_doc_pairs],
        }


def validate_dataset(
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    *,
    docs: dict[str, dict[str, Any]] | None = None,
) -> DatasetReport:
    """校验评估数据集的结构、引用和隔离约束。

    这里只做结构与静态约束检查；原文引文是否存在由 mapping 模块通过实际解析结果校验。
    ``docs`` 可选，键为 file_id/doc_id。
    """
    report = DatasetReport(query_count=len(queries), qrel_count=len(qrels))
    ids: list[str] = []
    query_by_id: dict[str, dict[str, Any]] = {}
    for query in queries:
        missing = [field for field in REQUIRED_QUERY_FIELDS if not query.get(field)]
        if missing:
            report.errors.append(f"query 缺少字段 {missing}: {query.get('id')!r}")
            continue
        query_id = str(query["id"])
        ids.append(query_id)
        query_by_id[query_id] = query
        query_type = query.get("type")
        if query_type not in VALID_QUERY_TYPES:
            report.errors.append(f"{query_id}: 非法 type={query_type!r}")
        if query.get("split") not in VALID_SPLITS:
            report.errors.append(f"{query_id}: 非法 split={query.get('split')!r}")
        for list_field in (
            "relevant_doc_ids",
            "relevant_chunk_ids",
            "expected_evidence",
        ):
            if list_field in query and not isinstance(query[list_field], list):
                report.errors.append(f"{query_id}: {list_field} 必须是数组")

    duplicate_ids = [query_id for query_id, count in Counter(ids).items() if count > 1]
    if duplicate_ids:
        report.errors.append(f"query id 不唯一: {duplicate_ids}")
    if query_by_id and len(query_by_id) != len(queries):
        report.errors.append("query id 缺失或重复导致无法唯一索引")

    report.type_counts = dict(Counter(str(query.get("type")) for query in queries))
    report.split_counts = dict(Counter(str(query.get("split")) for query in queries))
    type_split: dict[str, dict[str, int]] = {}
    for query in queries:
        query_type = str(query.get("type"))
        split = str(query.get("split"))
        type_split.setdefault(query_type, {})
        type_split[query_type][split] = type_split[query_type].get(split, 0) + 1
    report.type_split_counts = type_split

    qrels_by_query: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_qrel: set[tuple[Any, ...]] = set()
    for index, row in enumerate(qrels):
        missing = [field for field in REQUIRED_QREL_FIELDS if field not in row]
        if missing:
            report.errors.append(f"qrel[{index}] 缺少字段 {missing}")
            continue
        query_id = str(row["query_id"])
        if query_id not in query_by_id:
            report.errors.append(f"qrel[{index}] 引用了不存在的 query_id={query_id!r}")
            continue
        qrels_by_query[query_id].append(row)
        if row.get("grade") not in VALID_GRADES:
            report.errors.append(
                f"qrel[{index}] {query_id}: 非法 grade={row.get('grade')!r}"
            )
        key = (
            query_id,
            row.get("doc_id"),
            row.get("para_index"),
            row.get("evidence_quote"),
        )
        if key in seen_qrel:
            report.warnings.append(f"重复 qrel 行（同 query/doc/para/quote）: {key}")
        seen_qrel.add(key)
        if docs is not None:
            doc = docs.get(str(row["doc_id"]))
            if doc is None:
                report.errors.append(
                    f"{query_id}: qrel 引用未知 doc_id={row['doc_id']!r}"
                )
            elif doc.get("file_name") and doc.get("file_name") != row.get("file_name"):
                report.errors.append(
                    f"{query_id}: qrel file_name 与清单不一致: {row['doc_id']} "
                    f"{row.get('file_name')!r} != {doc.get('file_name')!r}"
                )

    for query_id, query in query_by_id.items():
        rows = qrels_by_query.get(query_id, [])
        if query.get("type") == "no_answer":
            if rows:
                report.errors.append(f"{query_id}: no_answer 题不应有 qrel 证据")
            if query.get("expected_evidence"):
                report.errors.append(
                    f"{query_id}: no_answer 题不应有 expected_evidence"
                )
            if query.get("relevant_doc_ids"):
                report.errors.append(f"{query_id}: no_answer 题不应有 relevant_doc_ids")
        if query.get("type") in ("cross_semester", "multi_hop") and not rows:
            report.errors.append(f"{query_id}: {query.get('type')} 题至少应有 1 条证据")
        if query.get("type") == "cross_semester":
            semesters = _evidence_semesters(query, rows)
            if len(semesters) < 2:
                report.warnings.append(
                    f"{query_id}: cross_semester 但证据只覆盖 {len(semesters)} 个真实学期 "
                    f"({sorted(semesters)})，不能仅凭问题自述认定为跨学期"
                )

        expected = query.get("expected_evidence", [])
        if isinstance(expected, list) and expected:
            expected_keys = [
                (item.get("doc_id"), item.get("para_index"), item.get("grade"))
                for item in expected
                if isinstance(item, dict)
            ]
            actual_keys = [
                (row.get("doc_id"), row.get("para_index"), row.get("grade"))
                for row in rows
            ]
            if Counter(expected_keys) != Counter(actual_keys):
                report.warnings.append(
                    f"{query_id}: expected_evidence 与 qrels 的 "
                    "(doc_id, para_index, grade) 多重集不一致"
                )

    if docs is not None:
        for file_id, doc in sorted(docs.items()):
            duplicate_of = doc.get("duplicate_of")
            if duplicate_of and str(duplicate_of) != file_id:
                report.duplicate_doc_pairs.append((file_id, str(duplicate_of)))

    return report


def find_query(queries: list[dict[str, Any]], query_id: str) -> dict[str, Any]:
    """按 id 查找 query。"""
    for query in queries:
        if query.get("id") == query_id:
            return query
    raise KeyError(query_id)


def qrels_by_query(qrels: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按 query_id 分组 qrels。"""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in qrels:
        grouped[str(row.get("query_id"))].append(row)
    return dict(grouped)
