"""契约一致性测试（后端实现 vs OpenAPI 契约）。

覆盖（任务要求第 15 项「契约一致性」）：
- 后端暴露的路径必须存在于 `docs/contracts/openapi.yaml`
- 已实现路径的 HTTP 方法必须在契约中声明
- 错误响应结构与契约 `ErrorResponse` 一致
- 分页信封结构与契约 `PageMeta` 一致
- 枚举取值必须在契约枚举范围内
- **不**存在契约外的路径（防擅自扩展公共契约）
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.api

CONTRACT_PATH = (
    Path(__file__).resolve().parent.parent.parent.parent / "docs" / "contracts" / "openapi.yaml"
)

#: 本阶段明确实现的路由（用于断言"实现 ⊆ 契约"）
IMPLEMENTED_PATHS = {
    "/api/v1/health",
    "/api/v1/system/stats",
    "/api/v1/system/settings",
    "/api/v1/semesters",
    "/api/v1/semesters/{semester_id}",
    "/api/v1/courses",
    "/api/v1/courses/{course_id}",
    "/api/v1/documents",
    "/api/v1/documents/upload",
    "/api/v1/documents/{document_id}",
    "/api/v1/documents/{document_id}/versions",
    "/api/v1/documents/{document_id}/versions/{version_id}/file",
    "/api/v1/documents/{document_id}/chunks",
    "/api/v1/documents/{document_id}/reindex",
    "/api/v1/documents/{document_id}/tasks",
    "/api/v1/tasks/{task_id}",
    "/api/v1/search",
    "/api/v1/chat",
    "/api/v1/chat/stream",
    "/api/v1/sessions",
    "/api/v1/sessions/{session_id}",
    "/api/v1/sessions/{session_id}/messages",
    "/api/v1/citations/{citation_id}",
    "/api/v1/documents/{document_id}/citations",
    "/api/v1/agent/runs/{run_id}",
    "/api/v1/graph",
    "/api/v1/graph/concepts",
    "/api/v1/graph/concepts/{concept_id}",
    "/api/v1/graph/concepts/{concept_id}/timeline",
    "/api/v1/graph/relations/{relation_id}",
    "/api/v1/documents/{document_id}/study-site",
    "/api/v1/study-sites/import",
    "/api/v1/study-sites/{site_id}",
    "/api/v1/study-sites/{site_id}/regenerate",
    "/api/v1/study-sites/{site_id}/page",
    "/api/v1/study-sites/{site_id}/export",
}


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    """加载 OpenAPI 契约。"""
    assert CONTRACT_PATH.exists(), f"契约文件不存在: {CONTRACT_PATH}"
    with CONTRACT_PATH.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _app_paths() -> dict[str, set[str]]:
    """后端实际暴露的路径与方法。"""
    from app.main import create_app

    spec = create_app().openapi()
    return {
        path: {method.lower() for method in operations}
        for path, operations in spec["paths"].items()
    }


class TestPathCoverage:
    """路径与方法覆盖。"""

    def test_implemented_paths_subset_of_contract(self, contract: dict[str, Any]) -> None:
        """★ 实现的所有路径都必须在契约中声明（不得擅自新增公共接口）。"""
        contract_paths = set(contract["paths"])
        actual = set(_app_paths())
        unexpected = actual - contract_paths
        assert unexpected == set(), f"存在契约外的接口: {sorted(unexpected)}"

    def test_implemented_paths_match_expected_set(self) -> None:
        """本阶段实现的路径集合与预期一致（防止意外增删）。"""
        assert set(_app_paths()) == IMPLEMENTED_PATHS

    def test_methods_declared_in_contract(self, contract: dict[str, Any]) -> None:
        """★ 每个实现的 HTTP 方法都在契约中声明。"""
        contract_paths = contract["paths"]
        for path, methods in _app_paths().items():
            declared = {
                key.lower()
                for key in contract_paths[path]
                if key.lower() in {"get", "post", "put", "patch", "delete", "head", "options"}
            }
            extra = methods - declared
            assert extra == set(), f"{path} 存在契约外方法: {sorted(extra)}"

    def test_all_contract_paths_have_at_least_one_method(self, contract: dict[str, Any]) -> None:
        """契约中每条路径至少声明一个方法（契约自身完整性）。"""
        for path, operations in contract["paths"].items():
            methods = {key for key in operations if not key.startswith("x-")}
            assert methods, f"契约路径 {path} 未声明任何方法"


class TestErrorEnvelope:
    """错误响应结构。"""

    def test_error_structure_matches_contract(self, api_client) -> None:
        """★ 错误体为 `{error: {code, message, details, request_id}}`。"""
        response = api_client.get("/api/v1/semesters/not-exist")
        assert response.status_code == 404
        body = response.json()
        assert set(body) == {"error"}
        error = body["error"]
        assert set(error) >= {"code", "message", "details", "request_id"}
        assert isinstance(error["code"], str)
        assert isinstance(error["message"], str)
        assert isinstance(error["request_id"], str)

    def test_validation_error_uses_400(self, api_client) -> None:
        """★ 契约要求参数校验失败返回 **400**（不是 FastAPI 默认的 422）。"""
        response = api_client.get("/api/v1/semesters", params={"page": 0})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    def test_error_codes_are_from_contract_list(self, api_client, contract: dict[str, Any]) -> None:
        """★ 所有错误码都在契约/文档定义的枚举范围内。"""
        allowed = {
            "VALIDATION_ERROR",
            "INVALID_QUERY",
            "UNAUTHORIZED",
            "FORBIDDEN",
            "SEMESTER_NOT_FOUND",
            "COURSE_NOT_FOUND",
            "DOCUMENT_NOT_FOUND",
            "VERSION_NOT_FOUND",
            "SESSION_NOT_FOUND",
            "MESSAGE_NOT_FOUND",
            "CITATION_NOT_FOUND",
            "CONCEPT_NOT_FOUND",
            "TASK_NOT_FOUND",
            "RUN_NOT_FOUND",
            "SEMESTER_NAME_EXISTS",
            "COURSE_NAME_EXISTS",
            "SEMESTER_HAS_COURSES",
            "COURSE_HAS_DOCUMENTS",
            "DUPLICATE_FILE",
            "FILE_TOO_LARGE",
            "UNSUPPORTED_FORMAT",
            "FILE_EMPTY",
            "PARSE_ENCRYPTED",
            "PARSE_NO_TEXT_LAYER",
            "PARSE_ENCODING_ERROR",
            "SINGLE_VERSION",
            "RATE_LIMITED",
            "INTERNAL_ERROR",
            "LLM_UNAVAILABLE",
            "EMBEDDING_MODEL_UNAVAILABLE",
            "VECTOR_STORE_ERROR",
            "FILE_MISSING",
            "TASK_CONFLICT",
            "PARSER_UNAVAILABLE",
        }

        observed: set[str] = set()
        for path in (
            "/api/v1/semesters/not-exist",
            "/api/v1/courses/not-exist",
            "/api/v1/documents/not-exist",
            "/api/v1/tasks/not-exist",
        ):
            observed.add(api_client.get(path).json()["error"]["code"])
        observed.add(
            api_client.get("/api/v1/semesters", params={"page_size": 999}).json()["error"]["code"]
        )
        assert observed <= allowed, f"契约外错误码: {sorted(observed - allowed)}"


class TestPaginationEnvelope:
    """分页信封结构。"""

    def test_envelope_matches_page_meta(self, api_client) -> None:
        """★ 分页信封为扁平 `{items,total,page,page_size,total_pages}`。"""
        body = api_client.get("/api/v1/semesters").json()
        assert set(body) == {"items", "total", "page", "page_size", "total_pages"}
        assert isinstance(body["items"], list)
        assert isinstance(body["total"], int)

    def test_page_meta_schema_required_fields(self, contract: dict[str, Any]) -> None:
        """契约 `PageMeta` 的必填字段与实现一致。"""
        required = set(contract["components"]["schemas"]["PageMeta"]["required"])
        assert required == {"total", "page", "page_size", "total_pages"}


class TestEnums:
    """枚举取值一致性。"""

    @pytest.mark.parametrize(
        ("schema_name", "expected"),
        [
            ("DocType", {"slide", "note", "paper", "exercise", "other"}),
            ("DocumentStatus", {"pending", "parsing", "chunking", "embedding", "ready", "failed"}),
            ("TaskStatus", {"queued", "running", "succeeded", "failed", "canceled"}),
            ("TaskType", {"ingest", "reindex", "concept_extract", "graph_build"}),
            ("TaskStage", {"parse", "clean", "chunk", "embed", "persist"}),
        ],
    )
    def test_contract_enum_values(
        self, contract: dict[str, Any], schema_name: str, expected: set[str]
    ) -> None:
        """契约枚举取值符合设计。"""
        schema = contract["components"]["schemas"][schema_name]
        assert set(schema["enum"]) == expected

    def test_doc_type_enum_matches_code(self, contract: dict[str, Any]) -> None:
        """★ 代码中的 `DocType` 与契约一致。"""
        from app.core.constants import DocType

        contract_values = set(contract["components"]["schemas"]["DocType"]["enum"])
        assert {item.value for item in DocType} == contract_values

    def test_document_status_enum_matches_code(self, contract: dict[str, Any]) -> None:
        """★ 代码中的 `DocumentStatus` 与契约一致。"""
        from app.core.constants import DocumentStatus

        contract_values = set(contract["components"]["schemas"]["DocumentStatus"]["enum"])
        assert {item.value for item in DocumentStatus} == contract_values

    def test_task_status_enum_matches_code(self, contract: dict[str, Any]) -> None:
        """★ 代码中的 `TaskStatus` 与契约一致。"""
        from app.core.constants import TaskStatus

        contract_values = set(contract["components"]["schemas"]["TaskStatus"]["enum"])
        assert {item.value for item in TaskStatus} == contract_values

    def test_task_type_enum_matches_code(self, contract: dict[str, Any]) -> None:
        """★ 代码中的 `TaskType` 与契约一致。"""
        from app.core.constants import TaskType

        contract_values = set(contract["components"]["schemas"]["TaskType"]["enum"])
        assert {item.value for item in TaskType} == contract_values

    def test_task_stage_enum_matches_code(self, contract: dict[str, Any]) -> None:
        """★ 代码中的 `TaskStage` 与契约一致。"""
        from app.core.constants import TaskStage

        contract_values = set(contract["components"]["schemas"]["TaskStage"]["enum"])
        assert {item.value for item in TaskStage} == contract_values


class TestNoAuthEndpoints:
    """P0 不得出现半成品鉴权（验收 AC-805）。"""

    def test_no_auth_paths_exposed(self) -> None:
        """★ 不得暴露 `/auth/*` 接口。"""
        paths = _app_paths()
        auth_paths = {path for path in paths if "/auth/" in path}
        assert auth_paths == set(), f"P0 不应实现鉴权接口: {sorted(auth_paths)}"

    def test_no_bearer_security_scheme_applied(self) -> None:
        """P0 不应用 JWT 安全方案。"""
        from app.main import create_app

        spec = create_app().openapi()
        assert "security" not in spec or not spec["security"]
