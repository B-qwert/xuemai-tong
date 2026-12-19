"""比对"全新生成"的 lock 与正式 lock，判断能否安全替换。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ORIG = ROOT / "frontend" / "package-lock.json"
CAND = ROOT / "_locktest_stage5" / "package-lock.json"


def pkgs(p: Path) -> dict[str, dict]:
    d = json.loads(p.read_text(encoding="utf-8"))
    return {k: v for k, v in d.get("packages", {}).items() if k}


def main() -> None:
    """执行比对。"""
    o = pkgs(ORIG)
    c = pkgs(CAND)

    print("=" * 74)
    print("全新生成 lock 与正式 lock 的逐包比对")
    print("=" * 74)
    print(f"\n正式: {len(o)} 包，integrity {sum(1 for v in o.values() if 'integrity' in v)}")
    print(f"全新: {len(c)} 包，integrity {sum(1 for v in c.values() if 'integrity' in v)}")

    only_o = sorted(set(o) - set(c))
    only_c = sorted(set(c) - set(o))
    print(f"\n仅正式有: {len(only_o)}")
    for k in only_o[:20]:
        print(f"  - {k} @ {o[k].get('version')}")
    print(f"仅全新有: {len(only_c)}")
    for k in only_c[:20]:
        print(f"  + {k} @ {c[k].get('version')}")

    ver_changed = []
    dev_changed = []
    peer_changed = []
    optional_changed = []
    for k in sorted(set(o) & set(c)):
        ov, cv = o[k], c[k]
        if ov.get("version") != cv.get("version"):
            ver_changed.append((k, ov.get("version"), cv.get("version")))
        if ov.get("dev") != cv.get("dev"):
            dev_changed.append((k, ov.get("dev"), cv.get("dev")))
        if ov.get("peer") != cv.get("peer"):
            peer_changed.append((k, ov.get("peer"), cv.get("peer")))
        if ov.get("optional") != cv.get("optional"):
            optional_changed.append((k, ov.get("optional"), cv.get("optional")))

    print(f"\n★ 版本变化: {len(ver_changed)}")
    for k, a, b in ver_changed:
        print(f"  ~ {k}: {a} → {b}")

    print(f"\ndev 标记变化: {len(dev_changed)}")
    for k, a, b in dev_changed[:10]:
        print(f"  ~ {k}: {a} → {b}")

    print(f"\npeer 标记变化: {len(peer_changed)}")
    for k, a, b in peer_changed[:10]:
        print(f"  ~ {k}: {a} → {b}")

    print(f"\noptional 标记变化: {len(optional_changed)}")
    for k, a, b in optional_changed[:10]:
        print(f"  ~ {k}: {a} → {b}")

    # 检查 root 依赖是否一致
    od = json.loads(ORIG.read_text(encoding="utf-8")).get("packages", {}).get("", {})
    cd = json.loads(CAND.read_text(encoding="utf-8")).get("packages", {}).get("", {})
    print("\n根包依赖一致性:")
    for field in ["dependencies", "devDependencies", "peerDependencies"]:
        same = od.get(field) == cd.get(field)
        print(f"  {field}: {'✅ 一致' if same else '❌ 不同'}")
        if not same:
            print(f"    正式: {od.get(field)}")
            print(f"    全新: {cd.get(field)}")

    # 结论
    print("\n" + "=" * 74)
    safe = not only_o and not only_c and not ver_changed
    print(f"包集合一致: {'✅' if not only_o and not only_c else '❌'}")
    print(f"版本完全一致: {'✅' if not ver_changed else f'❌ ({len(ver_changed)} 处不同)'}")
    print(f"\n{'✅ 可安全替换（需队长批准）' if safe else '❌ 存在版本差异，不得擅自替换'}")

    # 保存
    out = ROOT / "evaluation" / "results" / "stage05-npm-lock-regenerated-diff.json"
    out.write_text(
        json.dumps(
            {
                "original": {
                    "packages": len(o),
                    "integrity": sum(1 for v in o.values() if "integrity" in v),
                },
                "regenerated": {
                    "packages": len(c),
                    "integrity": sum(1 for v in c.values() if "integrity" in v),
                },
                "only_original": [{"path": k, "version": o[k].get("version")} for k in only_o],
                "only_regenerated": [
                    {"path": k, "version": c[k].get("version")} for k in only_c
                ],
                "version_changed": [
                    {"path": k, "from": a, "to": b} for k, a, b in ver_changed
                ],
                "dev_changed": [{"path": k, "from": a, "to": b} for k, a, b in dev_changed],
                "peer_changed": [{"path": k, "from": a, "to": b} for k, a, b in peer_changed],
                "safe_to_replace": safe,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    print(f"\n结果已保存: {out}")


if __name__ == "__main__":
    main()
