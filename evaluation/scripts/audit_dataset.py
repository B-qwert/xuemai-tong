"""生成 40 题逐题审核表（CSV + JSON 汇总）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.audit import audit_dataset, load_audit_notes, write_audit_csv
from xuemai_eval.dataset import load_dataset
from xuemai_eval.inventory import load_inventory


def main() -> int:
    parser = argparse.ArgumentParser(description="审核评估数据集并生成逐题表")
    parser.add_argument(
        "--dataset-dir", type=Path, default=EVALUATION_ROOT / "datasets" / "v1"
    )
    parser.add_argument(
        "--inventory",
        type=Path,
        default=EVALUATION_ROOT / "reports" / "stage07-parser-inventory.json",
    )
    parser.add_argument(
        "--notes",
        type=Path,
        default=EVALUATION_ROOT / "audit" / "stage07-query-review-notes.json",
    )
    parser.add_argument("--output-dir", type=Path, default=EVALUATION_ROOT / "reports")
    parser.add_argument("--prefix", default="stage07-query-audit")
    args = parser.parse_args()

    queries, qrels, meta = load_dataset(args.dataset_dir)
    inventory = load_inventory(args.inventory)
    notes = load_audit_notes(args.notes)
    result = audit_dataset(queries, qrels, inventory, notes)
    summary = {
        "dataset_version": meta.get("version"),
        "validation": result["validation"],
        "query_count": result["query_count"],
        "qrel_count": result["qrel_count"],
        "priority_counts": {},
        "pending_human_review_count": sum(
            1
            for row in result["rows"]
            if row["review_status"] == "pending_human_review"
        ),
    }
    for row in result["rows"]:
        priority = str(row["review_priority"])
        summary["priority_counts"][priority] = (
            summary["priority_counts"].get(priority, 0) + 1
        )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_audit_csv(result["rows"], args.output_dir / f"{args.prefix}.csv")
    (args.output_dir / f"{args.prefix}.json").write_text(
        json.dumps(
            {"summary": summary, "rows": result["rows"]},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
