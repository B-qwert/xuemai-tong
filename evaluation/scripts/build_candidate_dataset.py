"""从 v1-draft 生成待人工审核的 v1-candidate。

候选版只做“证据补全/合并/纠错”和两处随证据同步的答案要点修订；
不修改题型、调参/测试划分，也不修改 v1 原文件。候选版在人工审核前不得
用于正式实验或对外宣称已定稿。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.dataset import load_dataset, write_jsonl

# (query_id, doc_id, para_index) -> 删除；用于纠正无效片段或合并同段重复证据。
REMOVALS: set[tuple[str, str, int]] = {
    ("q009", "D02", 7),
    ("q019", "D04", 1),
    ("q019", "D04", 7),
    ("q017", "D05", 5),
    ("q033", "D04", 7),
}

# (query_id, doc_id, para_index) -> 使用阶段六解析出的完整段落作为 quote。
FULL_PARAGRAPHS: set[tuple[str, str, int]] = {
    ("q008", "D01", 13),
    ("q010", "D07", 13),
    ("q015", "D08", 7),
    ("q028", "D06", 13),
    ("q014", "D06", 13),
}

# (query_id, doc_id, para_index, grade) -> 新增证据；quote 使用完整段落。
ADDITIONS: list[tuple[str, str, int, int]] = [
    ("q004", "D02", 14, 2),
    ("q006", "D02", 12, 2),
    ("q006", "D02", 13, 2),
    ("q006", "D02", 14, 2),
    ("q008", "D02", 12, 2),
    ("q009", "D02", 9, 2),
    ("q009", "D02", 10, 2),
    ("q013", "D01", 7, 2),
    ("q013", "D01", 9, 2),
    ("q014", "D07", 13, 2),
    ("q014", "D07", 15, 2),
    ("q017", "D05", 5, 2),
    ("q019", "D04", 7, 2),
    ("q021", "D01", 12, 2),
    ("q021", "D01", 13, 2),
    ("q021", "D01", 14, 2),
    ("q033", "D04", 7, 2),
    ("q040", "D02", 13, 2),
]

# 与新增证据同步的答案要点修订；不改问题文本，不改题型或 split。
ANSWER_POINT_REVISIONS: dict[str, dict[int, str]] = {
    "q006": {
        1: "数据结构第3章具体讲常见内部排序、排序算法复杂度、顺序查找、二分查找与哈希查找的复杂度",
    },
    "q009": {
        0: "二叉搜索树左子树关键字均小于根、右子树均大于根，平衡时查找/插入/删除平均 O(log n)，退化时 O(n)",
    },
}

CHANGE_NOTES: dict[str, dict[str, Any]] = {
    "q004": {
        "reason": "答案要点含二分查找 O(log n)，补齐 D02 p14。",
        "priority": "medium",
    },
    "q006": {
        "reason": "原证据只有第3章标题；补 p12-p14 覆盖排序、查找与复杂度，并细化答案要点。",
        "priority": "high",
    },
    "q008": {
        "reason": "补齐快排复杂度证据 D02 p12；D01 p13 扩为完整段落。",
        "priority": "medium",
    },
    "q009": {
        "reason": "原 p7 是普通二叉树定义而非 BST 特性；补 p9/p10，删 p7，并同步答案要点。",
        "priority": "high",
    },
    "q010": {
        "reason": "D07 p13 只引第一句；扩为完整段落以包含 B+ 树结构和范围查询原因。",
        "priority": "medium",
    },
    "q013": {
        "reason": "原证据仅 2025-2026-1；补 D01 p7/p9 才能支撑跨学期。",
        "priority": "high",
    },
    "q014": {
        "reason": "D06 p13 扩为完整段落；补 D07 p13/p15 覆盖 B+ 树和查询优化器。",
        "priority": "high",
    },
    "q015": {
        "reason": "D08 p7 原 quote 只是标题片段；扩为完整段落。",
        "priority": "medium",
    },
    "q017": {
        "reason": "D05 p5 是同一张表；students/courses 两条合并为一条完整表格证据。",
        "priority": "medium",
    },
    "q019": {
        "reason": "删除无答案支撑的 p1；p7 三个表格片段合并为一条完整表格证据。",
        "priority": "high",
    },
    "q021": {
        "reason": "问题问第3页全部内容；补 D01 p12-p14 覆盖冒泡、复杂度与衔接。",
        "priority": "high",
    },
    "q028": {
        "reason": "D06 p13 quote 扩为完整段落，覆盖索引利弊。",
        "priority": "medium",
    },
    "q033": {
        "reason": "D04 p7 两个单元格片段合并为一条完整表格证据。",
        "priority": "high",
    },
    "q040": {
        "reason": "补 D02 p13（归并/堆排序）以支持答案要点中的多种排序情况。",
        "priority": "high",
    },
}


def _paragraph(doc: dict[str, Any], para_index: int) -> dict[str, Any]:
    paragraphs = doc.get("paragraphs", [])
    if para_index < 0 or para_index >= len(paragraphs):
        raise ValueError(f"{doc.get('file_id')} 不存在 paragraph {para_index}")
    paragraph = paragraphs[para_index]
    if int(paragraph.get("para_index", -1)) != para_index:
        raise ValueError(f"{doc.get('file_id')} paragraph 索引不一致: {para_index}")
    return paragraph


def _qrel(
    doc: dict[str, Any], query_id: str, para_index: int, grade: int
) -> dict[str, Any]:
    paragraph = _paragraph(doc, para_index)
    return {
        "query_id": query_id,
        "doc_id": doc["file_id"],
        "file_name": doc["file_name"],
        "para_index": para_index,
        "grade": grade,
        "evidence_quote": paragraph["text"],
        "chunk_id": None,
        "status": "draft_pending_human_annotation",
    }


def _expected_evidence(
    doc: dict[str, Any], para_index: int, grade: int
) -> dict[str, Any]:
    paragraph = _paragraph(doc, para_index)
    return {
        "doc_id": doc["file_id"],
        "file_name": doc["file_name"],
        "course": doc["course"],
        "semester": doc["semester"],
        "para_index": para_index,
        "page": paragraph.get("page"),
        "section": paragraph.get("section"),
        "quote": paragraph["text"],
        "grade": grade,
    }


def build_candidate(
    repo_root: Path, dataset_dir: Path, output_dir: Path
) -> dict[str, Any]:
    queries, qrels, meta = load_dataset(dataset_dir)
    inventory = json.loads(
        (
            repo_root / "evaluation" / "reports" / "stage07-parser-inventory.json"
        ).read_text(encoding="utf-8")
    )
    docs = {str(doc["file_id"]): doc for doc in inventory["documents"]}

    new_qrels: list[dict[str, Any]] = []
    existing_keys: set[tuple[str, str, int]] = set()
    for row in qrels:
        key = (str(row["query_id"]), str(row["doc_id"]), int(row["para_index"]))
        if key in REMOVALS:
            continue
        if key in FULL_PARAGRAPHS:
            row = dict(row)
            row["evidence_quote"] = _paragraph(docs[key[1]], key[2])["text"]
        new_qrels.append(row)
        existing_keys.add(key)

    for query_id, doc_id, para_index, grade in ADDITIONS:
        key = (query_id, doc_id, para_index)
        if key in existing_keys:
            raise ValueError(f"新增证据与已有证据重复: {key}")
        new_qrels.append(_qrel(docs[doc_id], query_id, para_index, grade))
        existing_keys.add(key)

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in new_qrels:
        grouped[str(row["query_id"])].append(row)

    new_queries: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    for query in queries:
        query_id = str(query["id"])
        revised = dict(query)
        rows = grouped.get(query_id, [])
        revised["expected_evidence"] = [
            _expected_evidence(
                docs[str(row["doc_id"])],
                int(row["para_index"]),
                int(row["grade"]),
            )
            for row in rows
        ]
        revised["relevant_doc_ids"] = sorted(
            {str(row["doc_id"]) for row in rows if row.get("doc_id")}
        )
        if query_id in ANSWER_POINT_REVISIONS:
            points = list(revised.get("expected_answer_points", []))
            for index, value in ANSWER_POINT_REVISIONS[query_id].items():
                points[index] = value
            revised["expected_answer_points"] = points
        new_queries.append(revised)
        if query_id in CHANGE_NOTES:
            changes.append(
                {
                    "query_id": query_id,
                    **CHANGE_NOTES[query_id],
                    "qrel_before": len(
                        [row for row in qrels if row["query_id"] == query_id]
                    ),
                    "qrel_after": len(rows),
                }
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_dir / "queries.jsonl", new_queries)
    write_jsonl(output_dir / "qrels.jsonl", new_qrels)
    (output_dir / "candidate_changes.json").write_text(
        json.dumps(
            {
                "schema_version": "stage07-candidate-changes-v1",
                "generated_on": date.today().isoformat(),
                "source_dataset": meta.get("version"),
                "candidate_version": "v1-candidate",
                "human_review_required": True,
                "changes": changes,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    candidate_meta = dict(meta)
    candidate_meta.update(
        {
            "version": "v1-candidate",
            "status": "candidate_pending_human_review",
            "derived_from": meta.get("version"),
            "human_review_required": True,
            "generated_on": date.today().isoformat(),
            "changes_file": "candidate_changes.json",
            "qrel_count": len(new_qrels),
            "note": "候选证据修订；未获人工审核前不得当作正式数据集或用于调参刷分。",
        }
    )
    (output_dir / "META.json").write_text(
        json.dumps(candidate_meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "source": meta.get("version"),
        "candidate": "v1-candidate",
        "query_count": len(new_queries),
        "qrel_count": len(new_qrels),
        "changed_query_count": len(changes),
        "changed_query_ids": [item["query_id"] for item in changes],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 v1-candidate 候选评估数据集")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=EVALUATION_ROOT / "datasets" / "v1",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=EVALUATION_ROOT / "datasets" / "v1-candidate",
    )
    args = parser.parse_args()
    summary = build_candidate(args.repo_root, args.dataset_dir, args.output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
