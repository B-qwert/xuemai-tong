"""阶段八正式实验批量执行器 CLI（成员B P0任务一）。

用法示例（只离线测试，不触发真实付费调用）::

    python evaluation/scripts/run_formal_experiments.py --plan plan.json --dry-run
    python evaluation/scripts/run_formal_experiments.py --plan plan.json

默认不调用任何真实模型/付费 API。真实执行须由队长 A 交付真实适配器与可信运行时
导出，并显式设置 ``mode=real``、``allow_paid=true`` 及两个环境变量门禁。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EVALUATION_DIR = Path(__file__).resolve().parents[1]
if str(EVALUATION_DIR) not in sys.path:
    sys.path.insert(0, str(EVALUATION_DIR))

from xuemai_eval.formal_runner import execute_formal_plan


def _load_json_arg(value: str | None) -> Any:
    if value is None:
        return None
    path = Path(value)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(value)


def _build_plan_from_args(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "experiment_id": args.experiment_id,
        "groups": args.groups,
        "dataset_version": args.dataset_version,
        "dataset_dir": args.dataset_dir,
        "split": args.split,
        "runtime_input_dir": args.runtime_input_dir,
        "runtime_export": args.runtime_export,
        "mapping_path": args.mapping_path,
        "mode": args.mode,
        "allow_paid": args.allow_paid,
        "adapter": args.adapter,
        "models": _load_json_arg(args.models_json) or {},
        "retrieval_params": _load_json_arg(args.retrieval_params_json) or {},
        "generation_params": _load_json_arg(args.generation_params_json) or {},
        "prompt_template_id": args.prompt_template_id,
        "seed": args.seed,
        "run_id": args.run_id,
        "output_dir": args.output_dir,
        "resume": not args.no_resume,
        "offline_fixture_path": args.offline_fixture,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="阶段八正式实验批量执行器（默认禁止真实付费）"
    )
    parser.add_argument("--plan", help="实验计划 JSON 文件路径；提供时忽略其他计划参数")
    parser.add_argument("--experiment-id", help="exp1..exp4 或完整 experiment_id")
    parser.add_argument("--groups", nargs="+", help="对照组 ID 列表")
    parser.add_argument("--dataset-version", default="v6-frozen")
    parser.add_argument("--dataset-dir")
    parser.add_argument("--split", default="test", choices=["tune", "test", "all"])
    parser.add_argument("--runtime-input-dir")
    parser.add_argument("--runtime-export")
    parser.add_argument("--mapping-path")
    parser.add_argument(
        "--mode", default="offline_test", choices=["real", "offline_test"]
    )
    parser.add_argument("--allow-paid", action="store_true", default=False)
    parser.add_argument("--adapter")
    parser.add_argument(
        "--models-json", help='JSON 字符串或文件，例如 {"embedding":"..."}'
    )
    parser.add_argument(
        "--retrieval-params-json", help='JSON 字符串或文件，例如 {"top_k":10}'
    )
    parser.add_argument("--generation-params-json")
    parser.add_argument("--prompt-template-id")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--run-id")
    parser.add_argument("--output-dir")
    parser.add_argument("--offline-fixture", help="离线测试夹具 JSON/JSONL 路径")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument(
        "--dry-run", action="store_true", help="只校验计划，不调用任何适配器"
    )
    parser.add_argument("--repo-root", help="仓库根目录，默认由脚本位置推导")
    args = parser.parse_args(argv)

    if args.plan:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    else:
        plan = _build_plan_from_args(args)
    result = execute_formal_plan(
        plan,
        repo_root=args.repo_root,
        dry_run=args.dry_run,
        resume=False if args.no_resume else None,
    )
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
