"""将已确认的运行时证据映射转换为新 qrels，并输出确定性变更报告。

安全边界：
- 只接受 ``schema_version=stage07-runtime-chunk-map-v3`` 且 provenance 为
  ``real_runtime`` 的 matched、唯一 child chunk；
- 不修改原始 v1/qrels 和已有候选数据集；
- 存在任何拒绝项时不写出 qrels（只写报告并返回非零）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVALUATION_ROOT = Path(__file__).resolve().parents[1]
if str(EVALUATION_ROOT) not in sys.path:
    sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.dataset import read_jsonl
from xuemai_eval.runtime_qrels import (
    RuntimeQrelsError,
    convert_runtime_qrels,
)

_PROTECTED_DATASET_DIRS = (
    EVALUATION_ROOT / "datasets" / "v1",
    EVALUATION_ROOT / "datasets" / "v1-candidate",
    EVALUATION_ROOT / "datasets" / "v2-candidate",
)


def _is_protected(path: Path) -> bool:
    resolved = path.resolve()
    return any(
        resolved.is_relative_to(protected.resolve())
        for protected in _PROTECTED_DATASET_DIRS
    )


def _write_exact(path: Path, text: str) -> None:
    if path.exists():
        if path.read_text(encoding="utf-8") == text:
            return
        raise RuntimeQrelsError(
            f"输出文件已存在且内容不同，拒绝覆盖（幂等保护）: {path}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="转换运行时 qrels（不覆盖原始数据集）")
    parser.add_argument("--qrels", type=Path, required=True, help="原始 qrels.jsonl")
    parser.add_argument(
        "--mapping-jsonl",
        type=Path,
        required=True,
        help="map_evidence 输出的证据映射 JSONL",
    )
    parser.add_argument(
        "--output-qrels", type=Path, required=True, help="新的 qrels.jsonl"
    )
    parser.add_argument(
        "--output-report", type=Path, required=True, help="转换/拒绝报告 JSON"
    )
    args = parser.parse_args()

    for path in (args.output_qrels, args.output_report):
        if _is_protected(path):
            print(f"错误：拒绝写入受保护数据集目录: {path}", file=sys.stderr)
            return 2
    try:
        qrels = read_jsonl(args.qrels)
        mapping_rows = read_jsonl(args.mapping_jsonl)
        conversion = convert_runtime_qrels(
            qrels, mapping_rows, require_real_runtime=True
        )
    except (OSError, ValueError, RuntimeQrelsError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    report_text = (
        json.dumps(conversion.report, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n"
    )
    try:
        _write_exact(args.output_report, report_text)
        if conversion.report["rejected_count"]:
            print(
                "错误：存在未通过校验的 qrels，未写出 qrels；请先修复映射或人工复核。",
                file=sys.stderr,
            )
            print(report_text, file=sys.stderr)
            return 2
        if len(conversion.rows) != len(qrels):
            print("错误：转换后 qrels 数量与输入不一致，拒绝写出。", file=sys.stderr)
            return 2
        qrels_text = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
            for row in conversion.rows
        )
        _write_exact(args.output_qrels, qrels_text)
    except (OSError, RuntimeQrelsError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "converted_count": conversion.report["converted_count"],
                "rejected_count": conversion.report["rejected_count"],
                "output_qrels": str(args.output_qrels),
                "output_report": str(args.output_report),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
