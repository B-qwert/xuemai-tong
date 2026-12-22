"""输出四组对照实验准备状态（不执行真实实验）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.experiments import write_experiment_status  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="生成四组对照实验准备状态")
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=EVALUATION_ROOT / "datasets" / "v1",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=EVALUATION_ROOT / "reports" / "stage07-experiment-status.json",
    )
    args = parser.parse_args()
    status = write_experiment_status(args.dataset_dir, args.output)
    print(json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
