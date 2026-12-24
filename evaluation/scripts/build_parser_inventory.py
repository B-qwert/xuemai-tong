"""生成合成资料清单 + 阶段六解析/分块只读盘点。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.inventory import build_inventory, save_inventory  # noqa: E402


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="生成阶段七资料盘点（只读解析/分块）")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=repo_root,
        help="仓库根目录（默认根据脚本位置推断）",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=EVALUATION_ROOT / "docs_manifest.json",
        help="合成资料清单",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=EVALUATION_ROOT / "reports" / "stage07-parser-inventory.json",
        help="盘点 JSON 输出路径",
    )
    parser.add_argument("--no-chunks", action="store_true", help="只解析不分块")
    parser.add_argument(
        "--reference-prefix",
        default="stage6",
        help="阶段六本地参考 chunk_id 前缀（不是运行时真实 ID）",
    )
    args = parser.parse_args()
    inventory = build_inventory(
        args.repo_root,
        args.manifest,
        include_chunks=not args.no_chunks,
        reference_prefix=args.reference_prefix,
    )
    save_inventory(inventory, args.output)
    print(json.dumps(inventory["summary"], ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
