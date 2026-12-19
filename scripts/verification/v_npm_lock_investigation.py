"""阶段五 npm 锁定文件完整性专项调查。

在项目内隔离目录中尝试恢复 integrity 元数据，并逐包比对是否保持版本不变。

★ 不删除正式 frontend/node_modules
★ 不清理全局 npm 缓存
★ 不手工伪造 integrity
★ 不修改正式 package-lock.json（只生成候选并比对）
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND = PROJECT_ROOT / "frontend"
WORK = PROJECT_ROOT / "_locktest_stage5"

# ★ Windows 上 npm 是可执行脚本，需用 npm.cmd
NPM = "npm.cmd" if sys.platform == "win32" else "npm"


def run(cmd: list[str], cwd: Path, *, timeout: int = 600) -> tuple[int, str]:
    """执行命令并返回 (退出码, 输出)。"""
    print(f"  $ {' '.join(cmd)}")
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, shell=False)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def load_lock(path: Path) -> dict:
    """读取 lock 文件。"""
    return json.loads(path.read_text(encoding="utf-8"))


def pkg_map(lock: dict) -> dict[str, dict]:
    """提取非根包条目。"""
    return {k: v for k, v in lock.get("packages", {}).items() if k}


def compare(orig: dict, cand: dict) -> dict:
    """逐包比对两个 lock 文件。"""
    o = pkg_map(orig)
    c = pkg_map(cand)

    only_orig = sorted(set(o) - set(c))
    only_cand = sorted(set(c) - set(o))

    version_changed = []
    deps_changed = []
    peer_changed = []
    for k in sorted(set(o) & set(c)):
        ov, cv = o[k], c[k]
        if ov.get("version") != cv.get("version"):
            version_changed.append((k, ov.get("version"), cv.get("version")))
        if ov.get("dependencies") != cv.get("dependencies"):
            deps_changed.append((k, ov.get("dependencies"), cv.get("dependencies")))
        if ov.get("peerDependencies") != cv.get("peerDependencies"):
            peer_changed.append((k, ov.get("peerDependencies"), cv.get("peerDependencies")))

    def count_field(m: dict, field: str) -> tuple[int, int]:
        total = len(m)
        has = sum(1 for v in m.values() if field in v)
        return has, total

    o_res = count_field(o, "resolved")
    o_int = count_field(o, "integrity")
    c_res = count_field(c, "resolved")
    c_int = count_field(c, "integrity")

    return {
        "orig_total": len(o),
        "cand_total": len(c),
        "only_orig": only_orig,
        "only_cand": only_cand,
        "version_changed": version_changed,
        "deps_changed": deps_changed,
        "peer_changed": peer_changed,
        "orig_resolved": o_res,
        "orig_integrity": o_int,
        "cand_resolved": c_res,
        "cand_integrity": c_int,
    }


def main() -> int:  # noqa: C901, PLR0915
    """执行调查。"""
    print("=" * 74)
    print("阶段五 npm 锁定文件完整性专项调查")
    print("=" * 74)

    # ---------- 1. 现状统计 ----------
    print("\n[1] 正式 package-lock.json 现状")
    orig_path = FRONTEND / "package-lock.json"
    orig = load_lock(orig_path)
    o = pkg_map(orig)
    print(f"  lockfileVersion: {orig.get('lockfileVersion')}")
    print(f"  包条目: {len(o)}")
    print(f"  有 resolved: {sum(1 for v in o.values() if 'resolved' in v)}")
    print(f"  有 integrity: {sum(1 for v in o.values() if 'integrity' in v)}")
    print(f"  两者都缺: {sum(1 for v in o.values() if 'resolved' not in v and 'integrity' not in v)}")
    print(f"  link=true（合法例外）: {sum(1 for v in o.values() if v.get('link'))}")

    code, out = run([NPM, "--version"], PROJECT_ROOT)
    print(f"  npm 版本: {out.strip()}")
    code, out = run([NPM, "config", "get", "registry"], PROJECT_ROOT)
    print(f"  registry: {out.strip()}")

    # ---------- 2. 隔离目录准备 ----------
    print("\n[2] 隔离目录")
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    shutil.copy2(FRONTEND / "package.json", WORK / "package.json")
    shutil.copy2(orig_path, WORK / "package-lock.json")
    print(f"  {WORK}")
    print("  ★ 不含 node_modules，不含 .npmrc")

    # ---------- 3. 方法 A：npm install --package-lock-only ----------
    print("\n[3] 方法 A：npm install --package-lock-only（干净目录）")
    code, out = run(
        [NPM, "install", "--package-lock-only", "--no-audit", "--no-fund"],
        WORK,
        timeout=900,
    )
    print(f"  退出码: {code}")
    if code != 0:
        print(f"  输出尾部: {out[-500:]}")
        return 1

    cand_a = load_lock(WORK / "package-lock.json")
    ca = pkg_map(cand_a)
    print(f"  生成包数: {len(ca)}")
    print(f"  有 resolved: {sum(1 for v in ca.values() if 'resolved' in v)}")
    print(f"  有 integrity: {sum(1 for v in ca.values() if 'integrity' in v)}")

    # ---------- 4. 逐包比对 ----------
    print("\n[4] 候选 A 与正式文件逐包比对")
    diff = compare(orig, cand_a)
    print(f"  正式包数: {diff['orig_total']}  →  候选包数: {diff['cand_total']}")
    print(f"  仅正式有: {len(diff['only_orig'])}")
    for k in diff["only_orig"][:10]:
        print(f"    - {k}")
    print(f"  仅候选有: {len(diff['only_cand'])}")
    for k in diff["only_cand"][:10]:
        print(f"    + {k}")
    print(f"  版本变化: {len(diff['version_changed'])}")
    for k, ov, cv in diff["version_changed"]:
        print(f"    ~ {k}: {ov} → {cv}")
    print(f"  依赖关系变化: {len(diff['deps_changed'])}")
    for k, _, _ in diff["deps_changed"][:10]:
        print(f"    ~ {k}")
    print(f"  peerDependencies 变化: {len(diff['peer_changed'])}")

    print("\n  resolved / integrity 覆盖:")
    print(f"    正式: resolved {diff['orig_resolved'][0]}/{diff['orig_resolved'][1]}, "
          f"integrity {diff['orig_integrity'][0]}/{diff['orig_integrity'][1]}")
    print(f"    候选: resolved {diff['cand_resolved'][0]}/{diff['cand_resolved'][1]}, "
          f"integrity {diff['cand_integrity'][0]}/{diff['cand_integrity'][1]}")

    # ---------- 5. 结论判定 ----------
    print("\n[5] 判定")
    clean = (
        not diff["only_orig"]
        and not diff["only_cand"]
        and not diff["version_changed"]
        and not diff["deps_changed"]
        and not diff["peer_changed"]
    )
    integrity_restored = diff["cand_integrity"][0] == diff["cand_integrity"][1]

    if clean and integrity_restored:
        print("  ✅ 候选 A 保持全部版本与依赖关系不变，且完整性信息完整")
        print("     → 可考虑替换正式文件（需队长批准后执行）")
    elif clean:
        print("  ⚠️ 候选 A 版本一致，但 integrity 仍不完整")
        print(f"     ({diff['cand_integrity'][0]}/{diff['cand_integrity'][1]})")
    else:
        print("  ❌ 候选 A 存在版本或依赖变化")
        print("     → 按任务要求，不得替换正式文件，需队长决定")

    # ---------- 6. 保存候选与报告 ----------
    out_dir = PROJECT_ROOT / "evaluation" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    cand_copy = out_dir / "stage05-package-lock-candidate.json"
    shutil.copy2(WORK / "package-lock.json", cand_copy)
    print(f"\n  候选文件已保存: {cand_copy}")

    report = {
        "meta": {
            "date": "2026-12-19",
            "npm_version": run([NPM, "--version"], PROJECT_ROOT)[1].strip(),
            "registry": run([NPM, "config", "get", "registry"], PROJECT_ROOT)[1].strip(),
            "method": "npm install --package-lock-only in clean dir",
        },
        "original": {
            "packages": diff["orig_total"],
            "resolved": diff["orig_resolved"][0],
            "integrity": diff["orig_integrity"][0],
            "missing_both": diff["orig_total"] - diff["orig_integrity"][0],
        },
        "candidate": {
            "packages": diff["cand_total"],
            "resolved": diff["cand_resolved"][0],
            "integrity": diff["cand_integrity"][0],
        },
        "diff": {
            "only_original": diff["only_orig"],
            "only_candidate": diff["only_cand"],
            "version_changed": [
                {"package": k, "from": ov, "to": cv} for k, ov, cv in diff["version_changed"]
            ],
            "deps_changed": [k for k, _, _ in diff["deps_changed"]],
            "peer_changed": [k for k, _, _ in diff["peer_changed"]],
        },
        "verdict": {
            "versions_identical": clean,
            "integrity_complete": integrity_restored,
            "safe_to_replace": clean and integrity_restored,
            "requires_lead_approval": not (clean and integrity_restored),
        },
    }
    rp = out_dir / "stage05-npm-lock-investigation.json"
    rp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(f"  报告已保存: {rp}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
