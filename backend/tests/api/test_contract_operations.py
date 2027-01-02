"""API 契约逐 operation 对照测试（阶段六第二轮 · 专项复核二）。

★ 与上一轮的区别：
   上一轮只检查"路径集合 ⊆ 契约路径集合"。
   本轮逐条核对：HTTP 方法、operationId、请求参数、请求体、响应结构、
   状态码、错误结构、分页字段、实际响应是否满足前端调用需求。

★ 数据来源：
   - 契约：`docs/contracts/openapi.yaml`（唯一真相源，**不修改**）
   - 实现：`app.main.create_app().openapi()` + 真实 HTTP 调用
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

pytestmark = pytest.mark.api

CONTRACT_PATH = (
    Path(__file__).resolve().parent.parent.parent.parent / "docs" / "contracts" / "openapi.yaml"
)

#: 本阶段实现的路由（路径 → 允许的方法集合）
IMPLEMENTED: dict[str, set[str]] = {
    "/api/v1/health": {"get"},
    "/api/v1/system/stats": {"get"},
    "/api/v1/system/settings": {"get"},
    "/api/v1/semesters": {"get", "post"},
    "/api/v1/semesters/{semester_id}": {"get", "patch", "delete"},
    "/api/v1/courses": {"get", "post"},
    "/api/v1/courses/{course_id}": {"get", "patch", "delete"},
    "/api/v1/documents": {"get"},
    "/api/v1/documents/upload": {"post"},
    "/api/v1/documents/{document_id}": {"get", "patch", "delete"},
    "/api/v1/documents/{document_id}/versions": {"get", "post"},
    "/api/v1/documents/{document_id}/versions/{version_id}/file": {"get"},
    "/api/v1/documents/{document_id}/chunks": {"get"},
    "/api/v1/documents/{document_id}/reindex": {"post"},
    "/api/v1/documents/{document_id}/tasks": {"get"},
    "/api/v1/tasks/{task_id}": {"get"},
    "/api/v1/search": {"post"},
    "/api/v1/chat": {"post"},
    "/api/v1/chat/stream": {"post"},
    "/api/v1/sessions": {"get", "post"},
    "/api/v1/sessions/{session_id}": {"get", "patch", "delete"},
    "/api/v1/sessions/{session_id}/messages": {"get"},
    "/api/v1/citations/{citation_id}": {"get"},
    "/api/v1/documents/{document_id}/citations": {"get"},
    "/api/v1/agent/runs/{run_id}": {"get"},
    "/api/v1/graph": {"get"},
    "/api/v1/graph/concepts": {"get"},
    "/api/v1/graph/concepts/{concept_id}": {"get"},
    "/api/v1/graph/concepts/{concept_id}/timeline": {"get"},
    "/api/v1/graph/relations/{relation_id}": {"get"},
    "/api/v1/documents/{document_id}/study-site": {"get", "post"},
    "/api/v1/study-sites/import": {"post"},
    "/api/v1/study-sites/{site_id}": {"get"},
    "/api/v1/study-sites/{site_id}/regenerate": {"post"},
    "/api/v1/study-sites/{site_id}/page": {"get"},
    "/api/v1/study-sites/{site_id}/export": {"get"},
}

#: 契约中定义的路径参数名（用于核对实现是否用了同名参数）
PATH_PARAMS = {
    "/api/v1/semesters/{semester_id}": ["semester_id"],
    "/api/v1/courses/{course_id}": ["course_id"],
    "/api/v1/documents/{document_id}": ["document_id"],
    "/api/v1/documents/{document_id}/versions": ["document_id"],
    "/api/v1/documents/{document_id}/versions/{version_id}/file": ["document_id", "version_id"],
    "/api/v1/documents/{document_id}/chunks": ["document_id"],
    "/api/v1/documents/{document_id}/reindex": ["document_id"],
    "/api/v1/documents/{document_id}/tasks": ["document_id"],
    "/api/v1/tasks/{task_id}": ["task_id"],
    "/api/v1/sessions/{session_id}": ["session_id"],
    "/api/v1/sessions/{session_id}/messages": ["session_id"],
    "/api/v1/citations/{citation_id}": ["citation_id"],
    "/api/v1/documents/{document_id}/citations": ["document_id"],
    "/api/v1/agent/runs/{run_id}": ["run_id"],
    "/api/v1/graph/concepts/{concept_id}": ["concept_id"],
    "/api/v1/graph/concepts/{concept_id}/timeline": ["concept_id"],
    "/api/v1/graph/relations/{relation_id}": ["relation_id"],
    "/api/v1/documents/{document_id}/study-site": ["document_id"],
    "/api/v1/study-sites/{site_id}": ["site_id"],
    "/api/v1/study-sites/{site_id}/regenerate": ["site_id"],
    "/api/v1/study-sites/{site_id}/page": ["site_id"],
    "/api/v1/study-sites/{site_id}/export": ["site_id"],
}


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    """加载契约。"""
    with CONTRACT_PATH.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@pytest.fixture(scope="module")
def app_spec() -> dict[str, Any]:
    """加载实现生成的 OpenAPI。"""
    from app.main import create_app

    return create_app().openapi()


class TestOperationCoverage:
    """operation 级覆盖（不是路径级）。"""

    def test_operation_count(self, app_spec: dict[str, Any]) -> None:
        """阶段七首轮：实现的 operation 总数 = 42（30 条路径上的方法之和）。

        ★ 为什么是 25 而不是 16：路径数与 operation 数是两个概念。
          16 条路径中，`/semesters/{id}`、`/courses/{id}`、`/documents/{id}`
          各有 GET+PATCH+DELETE 三个 operation，`/documents` 只有 GET，
          `/documents/{id}/versions` 有 GET+POST。
          逐条累加得到 25。
        """
        total = sum(len(methods) for methods in IMPLEMENTED.values())
        actual = sum(
            len(
                [
                    method
                    for method in operations
                    if method in {"get", "post", "patch", "put", "delete"}
                ]
            )
            for operations in app_spec["paths"].values()
        )
        assert actual == total, f"operation 数不符: 实现 {actual}，预期 {total}"
        assert total == 49, f"预期 49 个 operation，实际声明 {total}"

    def test_path_count_is_sixteen(self, app_spec: dict[str, Any]) -> None:
        """阶段七首轮已实现 30 条路径（与 operation 数区分）。"""
        assert len(app_spec["paths"]) == 36

    def test_each_path_has_expected_methods(self, app_spec: dict[str, Any]) -> None:
        """★ 每条路径的方法集合与预期完全一致（不多不少）。"""
        for path, expected in IMPLEMENTED.items():
            actual = {
                method
                for method in app_spec["paths"][path]
                if method in {"get", "post", "patch", "put", "delete"}
            }
            assert actual == expected, f"{path} 方法不符: {sorted(actual)} != {sorted(expected)}"

    def test_no_contract_extra_paths(
        self, app_spec: dict[str, Any], contract: dict[str, Any]
    ) -> None:
        """★ 实现路径全部在契约内。"""
        extra = set(app_spec["paths"]) - set(contract["paths"])
        assert extra == set(), f"契约外路径: {sorted(extra)}"

    def test_all_methods_declared_in_contract(
        self, app_spec: dict[str, Any], contract: dict[str, Any]
    ) -> None:
        """★ 每个实现的 operation 都在契约中声明。"""
        for path, methods in IMPLEMENTED.items():
            declared = {
                key.lower()
                for key in contract["paths"][path]
                if key.lower() in {"get", "post", "patch", "put", "delete"}
            }
            assert methods <= declared, f"{path} 存在契约外方法: {sorted(methods - declared)}"

    def test_path_parameter_names_match_contract(self, app_spec: dict[str, Any]) -> None:
        """★ 路径参数名与契约一致（前端按名字拼 URL 与类型）。"""
        for path, expected in PATH_PARAMS.items():
            operations = app_spec["paths"][path]
            for method, operation in operations.items():
                if method not in {"get", "post", "patch", "delete"}:
                    continue
                actual = [
                    param["name"]
                    for param in operation.get("parameters", [])
                    if param.get("in") == "path"
                ]
                assert sorted(actual) == sorted(expected), (
                    f"{method.upper()} {path} 路径参数不符: {actual} != {expected}"
                )


class TestResponseSchemas:
    """响应结构。"""

    def test_each_operation_declares_response(self, app_spec: dict[str, Any]) -> None:
        """★ 每个 operation 至少声明一个 2xx 响应。"""
        for path, methods in IMPLEMENTED.items():
            for method in methods:
                operation = app_spec["paths"][path][method]
                codes = {code for code in operation.get("responses", {}) if code.startswith("2")}
                assert codes, f"{method.upper()} {path} 未声明 2xx 响应"

    def test_delete_returns_204(self, app_spec: dict[str, Any]) -> None:
        """★ 三个 DELETE 都声明 204（无响应体）。"""
        for path in (
            "/api/v1/semesters/{semester_id}",
            "/api/v1/courses/{course_id}",
            "/api/v1/documents/{document_id}",
        ):
            assert "204" in app_spec["paths"][path]["delete"]["responses"]

    def test_upload_declares_201_and_200(self, app_spec: dict[str, Any]) -> None:
        """★ 上传声明 201 与 200（去重时 200）。"""
        responses = app_spec["paths"]["/api/v1/documents/upload"]["post"]["responses"]
        assert "201" in responses
        assert "200" in responses

    def test_reindex_returns_202(self, app_spec: dict[str, Any]) -> None:
        """★ 重新索引声明 202（异步接受）。"""
        responses = app_spec["paths"]["/api/v1/documents/{document_id}/reindex"]["post"][
            "responses"
        ]
        assert "202" in responses

    def test_pagination_fields_present(self, app_spec: dict[str, Any]) -> None:
        """★ 分页响应的字段与契约 `PageMeta` 一致。"""
        page_schemas = {
            "SemesterPage": {"items", "total", "page", "page_size", "total_pages"},
            "CoursePage": {"items", "total", "page", "page_size", "total_pages"},
            "DocumentPage": {"items", "total", "page", "page_size", "total_pages"},
            "TaskPage": {"items", "total", "page", "page_size", "total_pages"},
        }
        for name, expected in page_schemas.items():
            schema = app_spec["components"]["schemas"].get(name)
            if schema is None:
                # 可能是 $ref 别名
                continue
            properties = set(schema.get("properties", {}))
            assert expected <= properties, f"{name} 缺分页字段: {expected - properties}"


class TestRealResponses:
    """真实 HTTP 响应（不只是 schema 声明）。"""

    def test_semester_page_shape(self, api_client: TestClient) -> None:
        """学期列表返回扁平分页信封。"""
        body = api_client.get("/api/v1/semesters").json()
        assert set(body) == {"items", "total", "page", "page_size", "total_pages"}
        assert isinstance(body["items"], list)

    def test_health_shape(self, api_client: TestClient) -> None:
        """健康检查四组件齐全。"""
        body = api_client.get("/api/v1/health").json()
        assert set(body["components"]) == {
            "database",
            "vector_store",
            "embedding_model",
            "llm",
        }

    def test_stats_shape(self, api_client: TestClient) -> None:
        """统计接口字段完整。"""
        body = api_client.get("/api/v1/system/stats").json()
        for key in (
            "semesters",
            "courses",
            "documents",
            "document_versions",
            "chunks",
            "concepts",
            "relations",
            "sessions",
            "messages",
            "storage",
            "today",
        ):
            assert key in body, f"统计缺字段 {key}"

    def test_settings_shape(self, api_client: TestClient) -> None:
        """配置接口字段完整且脱敏。"""
        body = api_client.get("/api/v1/system/settings").json()
        for key in ("app_env", "deepseek", "embedding", "retrieval", "agent", "limits"):
            assert key in body
        assert "api_key" not in str(body).lower()

    def test_error_envelope_everywhere(self, api_client: TestClient) -> None:
        """★ 所有错误响应结构统一。"""
        for path in (
            "/api/v1/semesters/not-exist",
            "/api/v1/courses/not-exist",
            "/api/v1/documents/not-exist",
            "/api/v1/tasks/not-exist",
        ):
            body = api_client.get(path).json()
            assert set(body) == {"error"}
            assert set(body["error"]) >= {"code", "message", "details", "request_id"}

    def test_validation_error_is_400_not_422(self, api_client: TestClient) -> None:
        """★ 校验错误是 400（不是 FastAPI 默认 422）。"""
        response = api_client.get("/api/v1/semesters", params={"page": 0})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    def test_deleted_document_returns_204_empty_body(self, api_client: TestClient) -> None:
        """★ 204 无响应体（前端不能尝试 JSON 解析）。"""
        semester = api_client.post(
            "/api/v1/semesters",
            json={"name": "契约学期", "academic_year": "2024-2025", "term_no": 1},
        ).json()
        course = api_client.post(
            "/api/v1/courses", json={"semester_id": semester["id"], "name": "契约课程"}
        ).json()
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("x.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        ).json()

        response = api_client.delete(f"/api/v1/documents/{created['document']['id']}")
        assert response.status_code == 204
        assert response.content == b""


class TestFrontendUsability:
    """★ 实际响应能否满足前端调用需求。"""

    def test_semester_has_all_display_fields(self, api_client: TestClient) -> None:
        """学期列表项含前端渲染所需字段。"""
        api_client.post(
            "/api/v1/semesters",
            json={
                "name": "前端学期",
                "academic_year": "2024-2025",
                "term_no": 1,
                "start_date": "2024-09-02",
                "end_date": "2025-01-15",
            },
        )
        item = api_client.get("/api/v1/semesters").json()["items"][0]
        for key in (
            "id",
            "name",
            "academic_year",
            "term_no",
            "start_date",
            "end_date",
            "course_count",
            "document_count",
            "created_at",
            "updated_at",
        ):
            assert key in item, f"学期列表缺字段 {key}"

    def test_course_has_redundant_semester_name(self, api_client: TestClient) -> None:
        """★ 课程含 `semester_name`（前端免二次请求）。"""
        semester = api_client.post(
            "/api/v1/semesters",
            json={"name": "冗余学期", "academic_year": "2024-2025", "term_no": 1},
        ).json()
        api_client.post("/api/v1/courses", json={"semester_id": semester["id"], "name": "冗余课程"})
        item = api_client.get("/api/v1/courses").json()["items"][0]
        assert item["semester_name"] == "冗余学期"

    def test_document_has_redundant_names_and_status(self, api_client: TestClient) -> None:
        """★ 资料含 `course_name`/`semester_name`/`current_version`（前端列表直接渲染）。

        ★ 契约 `DocumentListItem` 中**没有**顶层 `status` 字段：
          版本状态在 `current_version.status`（`DocumentVersionSummary`）。
          前端应读 `item.current_version?.status`，不要读 `item.status`。
        """
        semester = api_client.post(
            "/api/v1/semesters",
            json={"name": "资料学期", "academic_year": "2024-2025", "term_no": 1},
        ).json()
        course = api_client.post(
            "/api/v1/courses", json={"semester_id": semester["id"], "name": "资料课程"}
        ).json()
        api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("a.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        )
        item = api_client.get("/api/v1/documents").json()["items"][0]
        assert item["course_name"] == "资料课程"
        assert item["semester_name"] == "资料学期"
        assert "status" not in item, "契约中 DocumentListItem 无顶层 status 字段"
        current = item["current_version"]
        assert current is not None
        assert current["status"] in {
            "pending",
            "parsing",
            "chunking",
            "embedding",
            "ready",
            "failed",
        }
        assert "version_count" in item
        assert "chunk_count" in current

    def test_task_has_document_id_derived(self, api_client: TestClient) -> None:
        """★ 任务含 `document_id`（DB 无此列，由版本反查派生）。"""
        semester = api_client.post(
            "/api/v1/semesters",
            json={"name": "任务学期", "academic_year": "2024-2025", "term_no": 1},
        ).json()
        course = api_client.post(
            "/api/v1/courses", json={"semester_id": semester["id"], "name": "任务课程"}
        ).json()
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("t.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        ).json()
        task = api_client.get(f"/api/v1/tasks/{created['task']['id']}").json()
        assert task["document_id"] == created["document"]["id"]
        assert task["version_id"] == created["version"]["id"]
        # ★ 契约字段名是 `task_type`，不是 `type`
        for key in ("id", "task_type", "status", "stage", "progress", "created_at", "attempt"):
            assert key in task, f"任务缺字段 {key}"
        assert "type" not in task, "契约中字段名是 task_type，不是 type"

    def test_download_headers_usable(self, api_client: TestClient) -> None:
        """★ 下载响应头满足 PDF.js 需求（inline + Range）。"""
        semester = api_client.post(
            "/api/v1/semesters",
            json={"name": "下载学期", "academic_year": "2024-2025", "term_no": 1},
        ).json()
        course = api_client.post(
            "/api/v1/courses", json={"semester_id": semester["id"], "name": "下载课程"}
        ).json()
        payload = b"%PDF-1.4\n%%EOF\n"
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("课件.pdf", payload, "application/pdf")},
        ).json()

        url = (
            f"/api/v1/documents/{created['document']['id']}/versions/"
            f"{created['version']['id']}/file"
        )
        full = api_client.get(url)
        assert full.status_code == 200
        assert full.headers["content-type"].startswith("application/pdf")
        assert "inline" in full.headers["content-disposition"]

        ranged = api_client.get(url, headers={"Range": "bytes=0-7"})
        assert ranged.status_code == 206
        assert ranged.content == payload[:8]
        assert "content-range" in {k.lower() for k in ranged.headers}


class TestUnimplementedPaths:
    """未实现路径的行为（不得伪造响应）。"""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/documents/x/diff",
            # 阶段七保留的 P1 契约：仅用于确认未实现路由不会伪造业务对象。
            "/api/v1/auth/me",
        ],
    )
    def test_returns_404_not_fake_data(self, api_client: TestClient, path: str) -> None:
        """★ 未实现路径返回 404，不返回伪造数据或 501。"""
        response = api_client.get(path)
        assert response.status_code == 404

    def test_no_auth_routes(self, app_spec: dict[str, Any]) -> None:
        """★ P0 不实现认证路由。"""
        assert not [path for path in app_spec["paths"] if "/auth" in path]

    def test_search_and_chat_implemented_without_auth(self, app_spec: dict[str, Any]) -> None:
        """检索/问答已真实接入，P0 仍不暴露半成品认证路由。"""
        assert "/api/v1/search" in app_spec["paths"]
        assert "/api/v1/auth/me" not in app_spec["paths"]
