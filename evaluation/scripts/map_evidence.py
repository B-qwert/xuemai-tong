"""把逻辑证据映射到阶段六参考 chunk 或队长真实运行时 chunk。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.dataset import load_dataset, read_jsonl
from xuemai_eval.inventory import load_inventory
from xuemai_eval.mapping import (
    load_runtime_map,
    map_evidence,
    mapping_summary,
    write_mapping_rows,
)


def _write_manual_csv(rows: list[dict], path: Path) -> None:
    manual_rows = [row for row in rows if row.get("manual_review_required")]
    fieldnames = [
        "evidence_key",
        "query_id",
        "source_doc_id",
        "file_id",
        "logical_doc_id",
        "para_index",
        "quote",
        "match_status",
        "matched_chunk_id",
        "candidate_chunk_ids",
        "unmatched_reason",
        "verification_scope",
        "runtime_verified",
        "issues",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in manual_rows:
            selected = {key: row.get(key) for key in fieldnames}
            selected["candidate_chunk_ids"] = ";".join(
                row.get("candidate_chunk_ids", [])
            )
            selected["issues"] = " | ".join(row.get("issues", []))
            writer.writerow(selected)


def main() -> int:
    parser = argparse.ArgumentParser(description="映射逻辑证据到实际 chunk_id")
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=EVALUATION_ROOT / "datasets" / "v1",
        help="包含 qrels.jsonl 的数据集目录",
    )
    parser.add_argument(
        "--evidence-file",
        type=Path,
        default=None,
        help="可选：直接指定证据 JSONL；默认读取 dataset-dir/qrels.jsonl",
    )
    parser.add_argument(
        "--inventory",
        type=Path,
        default=EVALUATION_ROOT / "reports" / "stage07-parser-inventory.json",
    )
    parser.add_argument(
        "--runtime-map",
        type=Path,
        default=None,
        help="队长运行时 chunk 映射 JSON；不提供则只验证阶段六参考分块",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=EVALUATION_ROOT / "reports",
    )
    parser.add_argument("--prefix", default="stage07", help="输出文件前缀")
    args = parser.parse_args()
    inventory = load_inventory(args.inventory)
    runtime_map = load_runtime_map(args.runtime_map) if args.runtime_map else None
    if args.evidence_file:
        evidence_rows = read_jsonl(args.evidence_file)
    else:
        _, evidence_rows, _ = load_dataset(args.dataset_dir)
    mapped_rows = map_evidence(inventory, evidence_rows, runtime_map=runtime_map)
    summary = mapping_summary(mapped_rows)
    if runtime_map is None:
        summary["scope_warning"] = (
            "只验证阶段六参考分块，不是正式运行时 chunk 映射或真实向量检索实验"
        )
    else:
        provenance = str(runtime_map.get("provenance") or "")
        summary["runtime_map_provenance"] = provenance
        if provenance == "real_runtime":
            summary["scope_warning"] = (
                "使用 provenance=real_runtime 的运行时映射；仍需确认其导出时点、"
                "git_sha 与当前检索索引一致"
            )
        else:
            summary["scope_warning"] = (
                f"provenance={provenance} 不是真实运行时映射；仅为结构验证，"
                "不得作为正式运行时就绪证据"
            )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_mapping_rows(
        mapped_rows, args.output_dir / f"{args.prefix}-evidence-map.jsonl"
    )
    (args.output_dir / f"{args.prefix}-evidence-map-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    _write_manual_csv(
        mapped_rows, args.output_dir / f"{args.prefix}-evidence-map-manual-review.csv"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
