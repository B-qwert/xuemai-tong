"""Mock 一致性检查：前端只读副本必须与共享契约 Mock 逐字节一致。

★ 背景
  前端 Mock 模式读取 `frontend/src/mock/data/*.json`，这些文件是
  `docs/contracts/mock/*.json` 的**逐字节副本**（见 `fixtures.ts` 头部说明）。
  一旦共享 Mock 修正而副本未同步，前端演示会展示**错误的关系方向/截断的 ID**，
  但单元测试仍可能全绿——这是阶段六集成中实际发现的缺陷：

    - `graph-concepts.json` 的 `rel_e007` 方向被写成 `反向传播 → 梯度下降`，
      而证据原文是"在理解反向传播之前，需要先掌握梯度下降"，
      正确方向应为 `梯度下降 → 反向传播`；
    - `evidence.chunk_id` 被截断成 `b2c3d4e5_00031_child`
      （丢失完整 UUID 前缀，不符合 DB-10 稳定 ID 规则）；
    - `sse-events.json` 的 `highlight_ids[0]` 被截断成 `cpt_9f3a2b1c`。

用法（在 `backend/` 下运行）：

    .\\.venv\\Scripts\\python.exe ..\\scripts\\check_mock_sync.py

退出码：0 = 全部一致；1 = 存在不一致或缺失。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

#: 仓库根目录（本脚本位于 `<repo>/scripts/`）
REPO_ROOT = Path(__file__).resolve().parent.parent
SHARED_DIR = REPO_ROOT / "docs" / "contracts" / "mock"
COPY_DIR = REPO_ROOT / "frontend" / "src" / "mock" / "data"

#: `fixtures.ts` 实际引用的文件（新增引用时需同步更新此列表）
REFERENCED_FILES = (
    "agent-run.json",
    "chat-response.json",
    "citations.json",
    "courses.json",
    "document-detail.json",
    "documents.json",
    "graph-concepts.json",
    "graph.json",
    "health.json",
    "semesters.json",
    "session-detail.json",
    "sessions.json",
    "settings.json",
    "sse-events.json",
    "stats.json",
    "tasks.json",
    "upload-response.json",
)


def _sha256(path: Path) -> str:
    """文件内容哈希。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _semantic_diff(left: object, right: object, path: str = "") -> list[str]:
    """比较两个 JSON 值，返回人类可读的差异描述。"""
    problems: list[str] = []

    if type(left) is not type(right):
        problems.append(f"{path}: 类型不同 {type(left).__name__} != {type(right).__name__}")
        return problems

    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left:
                problems.append(f"{path}.{key}: 仅副本存在")
            elif key not in right:
                problems.append(f"{path}.{key}: 仅共享 Mock 存在")
            else:
                problems.extend(_semantic_diff(left[key], right[key], f"{path}.{key}"))
        return problems

    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            problems.append(f"{path}: 数组长度不同 {len(left)} != {len(right)}")
        for index in range(min(len(left), len(right))):
            problems.extend(_semantic_diff(left[index], right[index], f"{path}[{index}]"))
        return problems

    if left != right:
        problems.append(f"{path}: 值不同 {left!r} != {right!r}")
    return problems


def main() -> int:
    """执行一致性检查。"""
    print(f"共享 Mock: {SHARED_DIR}")
    print(f"前端副本: {COPY_DIR}")
    print()

    if not SHARED_DIR.is_dir():
        print(f"[错误] 共享 Mock 目录不存在: {SHARED_DIR}")
        return 1
    if not COPY_DIR.is_dir():
        print(f"[错误] 前端副本目录不存在: {COPY_DIR}")
        return 1

    identical = 0
    failures: list[str] = []

    for name in REFERENCED_FILES:
        shared = SHARED_DIR / name
        copy = COPY_DIR / name

        if not shared.is_file():
            failures.append(f"{name}: 共享 Mock 中缺失")
            print(f"[缺失] {name}（共享 Mock 无此文件）")
            continue
        if not copy.is_file():
            failures.append(f"{name}: 前端副本缺失")
            print(f"[缺失] {name}（前端副本无此文件）")
            continue

        if _sha256(shared) == _sha256(copy):
            identical += 1
            continue

        print(f"[不一致] {name}")
        try:
            shared_json = json.loads(shared.read_text(encoding="utf-8"))
            copy_json = json.loads(copy.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            failures.append(f"{name}: 不是合法 JSON（{exc}）")
            print(f"    JSON 解析失败: {exc}")
            continue

        diffs = _semantic_diff(shared_json, copy_json)
        if not diffs:
            print("    语义一致（仅格式/BOM/换行差异）")
        for item in diffs[:20]:
            print(f"    {item}")
        if len(diffs) > 20:
            print(f"    ... 另有 {len(diffs) - 20} 处差异")
        failures.append(f"{name}: {len(diffs)} 处语义差异")

    print()
    print(f"结果: 一致 {identical}/{len(REFERENCED_FILES)}")

    if failures:
        print("\n失败项:")
        for item in failures:
            print(f"  - {item}")
        print("\n修复方式：把共享 Mock 同步到前端副本（共享 Mock 是唯一真相源）：")
        print("  Copy-Item docs\\contracts\\mock\\<file>.json frontend\\src\\mock\\data\\<file>.json -Force")
        return 1

    print("全部一致 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
