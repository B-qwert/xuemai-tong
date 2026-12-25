"""回答/Agent 评估命令（纯标准库，不调用任何模型/付费 API）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.adapters import load_result_records
from xuemai_eval.answers import run_answer_evaluation

PROVENANCES = (
    "not_executed",
    "real_retrieval",
    "synthetic_fixture",
    "external_unverified",
)


def _load_json_records(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if stripped.startswith("["):
        value = json.loads(text)
        if not isinstance(value, list):
            raise ValueError("JSON 顶层必须是数组")
        return value
    records: list[dict] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} JSON 顶层必须是对象")  # noqa: TRY004
        records.append(value)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(
        description="统计外部回答/Agent 结果并导出 JSON/CSV"
    )
    parser.add_argument(
        "--dataset-dir", type=Path, default=EVALUATION_ROOT / "datasets" / "v1"
    )
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument(
        "--results", type=Path, default=None, help="外部回答结果 JSONL/JSON"
    )
    parser.add_argument("--provenance", choices=PROVENANCES, default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--params", default=None, help="JSON 对象字符串")
    parser.add_argument(
        "--judgments",
        type=Path,
        default=None,
        help="人工答案要点审核 JSONL/JSON：query_id, point_id, status, reviewer, note",
    )
    parser.add_argument(
        "--no-answer-judgments",
        type=Path,
        default=None,
        help=(
            "人工无答案正确拒答审核 JSONL/JSON：query_id, correct_refusal, reviewer, note"
        ),
    )
    parser.add_argument(
        "--ambiguous-judgments",
        type=Path,
        default=None,
        help=(
            "人工歧义题处理审核 JSONL/JSON：query_id, answer_path"
            "(clarification/algorithm_classification/other), handling_pass,"
            " evidence_supported(bool|null), reviewer, note"
        ),
    )
    parser.add_argument("--output-dir", type=Path, default=EVALUATION_ROOT / "reports")
    parser.add_argument("--prefix", default="stage07-answer")
    parser.add_argument(
        "--docs-manifest", type=Path, default=EVALUATION_ROOT / "docs_manifest.json"
    )
    parser.add_argument(
        "--repo-root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    args = parser.parse_args()

    results = None
    if args.results:
        if args.provenance is None:
            parser.error("提供 --results 时必须用 --provenance 声明结果来源")
        results = load_result_records(args.results)
    elif args.provenance not in (None, "not_executed"):
        parser.error("未提供 --results 时 provenance 只能是 not_executed")
    else:
        args.provenance = "not_executed"
    params = json.loads(args.params) if args.params else {}
    if not isinstance(params, dict):
        parser.error("--params 必须是 JSON 对象")
    judgments = _load_json_records(args.judgments) if args.judgments else None
    no_answer_judgments = (
        _load_json_records(args.no_answer_judgments)
        if args.no_answer_judgments
        else None
    )
    ambiguous_judgments = (
        _load_json_records(args.ambiguous_judgments)
        if args.ambiguous_judgments
        else None
    )

    run_info = run_answer_evaluation(
        args.dataset_dir,
        results=results,
        results_source=str(args.results) if args.results else None,
        provenance=args.provenance,
        model=args.model,
        params=params,
        repo_root=args.repo_root,
        output_json=args.output_dir / f"{args.prefix}-run.json",
        output_csv=args.output_dir / f"{args.prefix}-per-query.csv",
        judgments=judgments,
        no_answer_judgments=no_answer_judgments,
        ambiguous_judgments=ambiguous_judgments,
        docs_manifest_path=args.docs_manifest,
    )
    print(
        json.dumps(
            {
                key: run_info[key]
                for key in (
                    "run_status",
                    "provenance",
                    "answer_metrics",
                    "answer_points",
                    "ambiguous_handling",
                )
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
