"""CLI: 审计 evaluation/datasets/v6-frozen 正式数据集（离线）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_EVAL_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _EVAL_ROOT.parent
if str(_EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(_EVAL_ROOT))

from xuemai_eval.v6_frozen_audit import audit_v6_frozen, write_audit_report  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v6-frozen 专项离线审计")
    parser.add_argument("--dataset-dir", type=Path, default=_EVAL_ROOT / "datasets" / "v6-frozen")
    parser.add_argument("--repo-root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    report = audit_v6_frozen(args.dataset_dir, args.repo_root)
    if args.output is not None:
        write_audit_report(report, args.output)
    if not args.quiet:
        print(json.dumps({**report, "compact": True}, ensure_ascii=False)[:400])
    if not report["ok"]:
        for issue in report["issues"]:
            print("AUDIT_FAIL:", issue, file=sys.stderr)
        return 1
    print(f"v6-frozen audit OK ({len(report['checks'])} checks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
