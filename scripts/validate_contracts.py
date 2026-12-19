"""OpenAPI 契约校验脚本。

用途：在本地与 CI 中验证接口契约的真实有效性。

校验项：
1. YAML 语法可解析
2. OpenAPI 3.1 规范有效性（openapi-spec-validator）
3. 内部 $ref 全部可解析（无断链）
4. 所有 Mock JSON 语法合法
5. Mock 响应与对应 Schema 结构一致（jsonschema）
6. 后端实际暴露的接口与契约路径一致

用法：
    cd backend
    uv run python ../scripts/validate_contracts.py

退出码：0 全部通过；1 存在失败项。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = PROJECT_ROOT / "docs" / "contracts"
OPENAPI_PATH = CONTRACTS_DIR / "openapi.yaml"
MOCK_DIR = CONTRACTS_DIR / "mock"

# 统计容器
RESULTS: list[dict[str, Any]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append({"name": name, "ok": ok, "detail": detail})
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def load_yaml(path: Path) -> dict[str, Any]:
    import yaml

    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def collect_refs(node: Any, refs: list[str]) -> None:
    """递归收集所有 $ref 字符串。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                refs.append(value)
            else:
                collect_refs(value, refs)
    elif isinstance(node, list):
        for item in node:
            collect_refs(item, refs)


def resolve_pointer(document: dict[str, Any], pointer: str) -> Any:
    """解析 JSON Pointer（#/a/b/c）。"""
    if not pointer.startswith("#/"):
        raise ValueError(f"不支持的外部引用: {pointer}")
    current: Any = document
    for raw in pointer[2:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if token not in current:
                raise KeyError(f"路径不存在: {token}")
            current = current[token]
        elif isinstance(current, list):
            current = current[int(token)]
        else:
            raise KeyError(f"无法继续解析: {token}")
    return current


def check_yaml_parse() -> dict[str, Any] | None:
    """1. YAML 可解析。"""
    try:
        document = load_yaml(OPENAPI_PATH)
    except Exception as exc:  # noqa: BLE001 - 需要捕获所有解析异常
        record("YAML 语法解析", False, str(exc))
        return None
    record("YAML 语法解析", True, f"{OPENAPI_PATH.name} 解析成功")
    return document


def check_openapi_valid(document: dict[str, Any]) -> None:
    """2. OpenAPI 3.1 规范有效性。"""
    try:
        from openapi_spec_validator import validate
    except ImportError:
        record("OpenAPI 规范校验", False, "未安装 openapi-spec-validator")
        return

    try:
        validate(document)
    except Exception as exc:  # noqa: BLE001 - 校验器异常类型多样
        record("OpenAPI 规范校验", False, f"{type(exc).__name__}: {str(exc)[:300]}")
        return
    record("OpenAPI 规范校验", True, f"版本 {document.get('openapi')}")


def check_refs(document: dict[str, Any]) -> None:
    """3. 内部 $ref 无断链。"""
    refs: list[str] = []
    collect_refs(document, refs)

    external = [ref for ref in refs if not ref.startswith("#/")]
    internal = [ref for ref in refs if ref.startswith("#/")]

    broken: list[str] = []
    for ref in internal:
        try:
            resolve_pointer(document, ref)
        except (KeyError, ValueError, IndexError) as exc:
            broken.append(f"{ref} ({exc})")

    detail = f"内部引用 {len(internal)} 处，外部引用 {len(external)} 处"
    if broken:
        record("内部 $ref 可解析", False, f"{len(broken)} 处断链: {broken[:5]}")
    elif external:
        record(
            "内部 $ref 可解析",
            True,
            f"{detail}；外部引用未做网络校验: {external[:3]}",
        )
    else:
        record("内部 $ref 可解析", True, detail)


def check_mock_json() -> dict[str, dict[str, Any]]:
    """4. Mock JSON 语法合法。"""
    mocks: dict[str, dict[str, Any]] = {}
    if not MOCK_DIR.exists():
        record("Mock JSON 语法", False, f"目录不存在: {MOCK_DIR}")
        return mocks

    files = sorted(MOCK_DIR.glob("*.json"))
    if not files:
        record("Mock JSON 语法", False, "未找到 Mock 文件")
        return mocks

    failures: list[str] = []
    for path in files:
        try:
            with path.open(encoding="utf-8") as handle:
                mocks[path.stem] = json.load(handle)
        except json.JSONDecodeError as exc:
            failures.append(f"{path.name}: {exc}")

    if failures:
        record("Mock JSON 语法", False, f"{len(failures)} 个文件解析失败: {failures[:3]}")
    else:
        record("Mock JSON 语法", True, f"{len(files)} 个文件全部可解析")
    return mocks


def check_mock_against_schema(document: dict[str, Any], mocks: dict[str, Any]) -> None:
    """5. Mock 与 Schema 结构一致。

    说明：Mock 文件名与 Schema 名的对应关系通过**显式映射表**维护，
    不做名称猜测，避免把"语法通过"误报为"结构校验通过"。
    """
    try:
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT202012
    except ImportError as exc:
        record("Mock 与 Schema 一致性", False, f"缺少依赖: {exc}")
        return

    schemas = document.get("components", {}).get("schemas", {})

    # 显式映射：mock 文件名 -> {子键: schema 名称}
    # 说明：health.json 是"容器"文件，内部按场景分成 ok / degraded_no_key 等子键。
    mapping: dict[str, dict[str, str]] = {
        "health": {
            "ok": "HealthResponse",
            "degraded_no_key": "HealthResponse",
        },
    }

    checked: list[str] = []
    failures: list[str] = []
    skipped: list[str] = []

    for mock_file, sub_map in mapping.items():
        if mock_file not in mocks:
            skipped.append(f"{mock_file}（Mock 缺失）")
            continue
        container = mocks[mock_file]
        for sub_key, schema_name in sub_map.items():
            label = f"{mock_file}.{sub_key}"
            if not isinstance(container, dict) or sub_key not in container:
                skipped.append(f"{label}（子键缺失）")
                continue
            if schema_name not in schemas:
                skipped.append(f"{label}（Schema {schema_name} 缺失）")
                continue
            try:
                # ★ 必须把完整文档注册为解析根，否则 allOf 中的内部 $ref 无法解析。
                # 直接 validate(schema=子schema) 会因缺少 components 上下文而报
                # PointerToNowhere。
                resource = Resource.from_contents(
                    document, default_specification=DRAFT202012
                )
                registry = Registry().with_resource(uri="urn:xuemai:openapi", resource=resource)
                schema_with_ref = {"$ref": f"urn:xuemai:openapi#/components/schemas/{schema_name}"}
                validator = Draft202012Validator(schema_with_ref, registry=registry)
                errors = sorted(validator.iter_errors(container[sub_key]), key=lambda e: e.path)
                if errors:
                    failures.append(f"{label}: {errors[0].message[:150]}")
                else:
                    checked.append(label)
            except Exception as exc:  # noqa: BLE001 - 引用解析异常
                failures.append(f"{label}: {type(exc).__name__}: {str(exc)[:120]}")

    # 未映射的 Mock 文件如实报告为"未校验"
    unmapped = sorted(set(mocks) - set(mapping))

    if failures:
        record("Mock 与 Schema 一致性", False, f"{len(failures)} 个不一致: {failures}")
    elif checked:
        detail = f"已校验 {len(checked)} 个: {checked}"
        if unmapped:
            detail += f"；未纳入自动校验 {len(unmapped)} 个（需人工核对）"
        record("Mock 与 Schema 一致性", True, detail)
    else:
        detail = "无可校验项"
        if skipped:
            detail += f"；跳过: {skipped}"
        record("Mock 与 Schema 一致性", False, detail)


def check_backend_paths(document: dict[str, Any]) -> None:
    """6. 后端实际路由与契约路径一致（仅比对已实现部分）。

    阶段四后端只实现 /api/v1/health 与根路径，
    因此这里只断言"已实现路径存在于契约中"，不要求契约全部已实现。
    """
    try:
        sys.path.insert(0, str(PROJECT_ROOT / "backend"))
        from app.main import create_app
    except Exception as exc:  # noqa: BLE001 - 导入失败原因多样
        record("后端路由与契约一致性", False, f"无法导入后端应用: {exc}")
        return

    app = create_app()
    # ★ 通过 app.openapi() 获取实际暴露的路径。
    # 直接遍历 app.routes 在 Starlette 1.11+ 上会拿到延迟的 _IncludedRouter
    # 对象，拿不到真实 path。
    try:
        generated = app.openapi()
    except Exception as exc:  # noqa: BLE001 - schema 生成失败
        record("后端路由与契约一致性", False, f"无法生成后端 OpenAPI: {exc}")
        return
    implemented = set(generated.get("paths", {}).keys())
    contract_paths = set(document.get("paths", {}).keys())

    missing_in_contract = sorted(implemented - contract_paths)
    implemented_in_contract = sorted(implemented & contract_paths)

    if missing_in_contract:
        record(
            "后端路由与契约一致性",
            False,
            f"后端实现了契约中不存在的路径: {missing_in_contract}",
        )
    else:
        record(
            "后端路由与契约一致性",
            True,
            f"已实现 {len(implemented_in_contract)} 个契约路径: {implemented_in_contract}；"
            f"契约共 {len(contract_paths)} 个路径，其余尚未实现（阶段四预期）",
        )


def check_no_nullable(document: dict[str, Any]) -> None:
    """7. OpenAPI 3.1 不应使用已废弃的 nullable 关键字。"""
    text = OPENAPI_PATH.read_text(encoding="utf-8")
    count = text.count("nullable:")
    if count == 0:
        record("无废弃 nullable 关键字", True, "0 处")
    else:
        record("无废弃 nullable 关键字", False, f"{count} 处（3.1 应使用 type 数组）")


def main() -> int:
    print("=" * 70)
    print("学脉通 OpenAPI 契约校验")
    print(f"契约文件: {OPENAPI_PATH}")
    print("=" * 70)

    if not OPENAPI_PATH.exists():
        print(f"[FAIL] 契约文件不存在: {OPENAPI_PATH}")
        return 1

    document = check_yaml_parse()
    if document is None:
        return 1

    check_openapi_valid(document)
    check_refs(document)
    mocks = check_mock_json()
    check_mock_against_schema(document, mocks)
    check_backend_paths(document)
    check_no_nullable(document)

    print()
    print("=" * 70)
    passed = sum(1 for item in RESULTS if item["ok"])
    failed = len(RESULTS) - passed
    print(f"结果: {passed} 项通过, {failed} 项失败, 共 {len(RESULTS)} 项")
    print("=" * 70)

    if failed:
        print("\n失败项：")
        for item in RESULTS:
            if not item["ok"]:
                print(f"  - {item['name']}: {item['detail']}")
        return 1

    print("\n全部校验通过。")
    print("说明：以上校验仅覆盖 YAML 语法、OpenAPI 结构、内部引用、Mock 语法与已实现路径。")
    print("      未覆盖：运行时响应与 Schema 的逐字段比对（除健康检查外）、SSE 事件流格式、")
    print("      业务语义正确性。这些需在功能实现后补充。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
