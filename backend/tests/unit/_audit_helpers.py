"""静态审计辅助工具（供 `test_isolation_comprehensive.py` 使用）。

★ 为什么单独成模块：
   审计逻辑需要 AST 解析，放在测试文件里会与业务断言混杂。
   放在 `tests/unit/_audit_helpers.py`（下划线前缀）表示它不是测试文件。

★ 审计规则：
   对模块内每个函数，若其源码出现 `select(<表>)` 且该表是用户归属表，
   但函数源码中**没有** `user_id` 字样，则视为"可能缺少过滤"，交由调用方判断。
"""

from __future__ import annotations

import ast
import inspect
from types import ModuleType

#: 需要 `user_id` 过滤的用户归属表（与 `app.models.USER_SCOPED_TABLES` 对齐）
USER_SCOPED_MODELS: frozenset[str] = frozenset(
    {
        "Semester",
        "Course",
        "Document",
        "Chunk",
        "Concept",
        "ConceptAlias",
        "ConceptOccurrence",
        "KnowledgeRelation",
        "ChatSession",
        "Citation",
        "AgentRun",
        "ProcessingTask",
    }
)


def all_function_names(module: ModuleType) -> set[str]:
    """列出模块内所有函数名（含私有函数）。

    Args:
        module: 目标模块。

    Returns:
        函数名集合。
    """
    return {
        name
        for name, member in inspect.getmembers(module, inspect.isfunction)
        if member.__module__ == module.__name__
    }


def find_unfiltered_query_functions(module: ModuleType) -> list[tuple[str, str]]:
    """找出可能缺少 `user_id` 过滤的查询函数。

    Args:
        module: 目标模块。

    Returns:
        [(函数名, 函数源码)] 列表。函数源码便于调用方打印诊断信息。
    """
    try:
        module_source = inspect.getsource(module)
    except OSError:  # pragma: no cover
        return []

    lines = module_source.splitlines(keepends=True)
    tree = ast.parse(module_source)

    results: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        start = node.lineno - 1
        end = node.end_lineno or start + 1
        body = "".join(lines[start:end])

        if not _queries_user_scoped_model(body):
            continue
        if "user_id" in body:
            continue
        results.append((node.name, body))

    return results


def _queries_user_scoped_model(function_source: str) -> bool:
    """判断函数源码是否对用户归属表发起 `select(...)`。

    Args:
        function_source: 函数源码。

    Returns:
        是否查询了用户归属表。
    """
    try:
        tree = ast.parse(function_source)
    except SyntaxError:  # pragma: no cover
        return False

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        # 匹配 select(Model) / select(Model.xxx)
        func = node.func
        is_select = (isinstance(func, ast.Name) and func.id == "select") or (
            isinstance(func, ast.Attribute) and func.attr == "select"
        )
        if not is_select:
            continue
        for argument in node.args:
            target = argument
            if isinstance(target, ast.Attribute):
                target = target.value
            if isinstance(target, ast.Name) and target.id in USER_SCOPED_MODELS:
                return True
    return False


__all__ = [
    "USER_SCOPED_MODELS",
    "all_function_names",
    "find_unfiltered_query_functions",
]
