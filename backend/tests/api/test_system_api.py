"""系统 API 测试：统计概览与配置状态（脱敏）。

覆盖（任务要求第 15 项「API 参数校验」「契约一致性」）：
- `/system/stats` 计数按用户过滤
- `/system/settings` **绝不**返回密钥明文
- 响应结构对齐契约
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.api

STATS = "/api/v1/system/stats"
SETTINGS = "/api/v1/system/settings"
SEMESTERS = "/api/v1/semesters"
COURSES = "/api/v1/courses"
DOCUMENTS = "/api/v1/documents"

MINIMAL_PDF = b"%PDF-1.4\n%%EOF\n"


class TestStats:
    """统计概览。"""

    def test_empty_stats_shape(self, api_client: TestClient) -> None:
        """★ 空库返回全 0，且结构完整。"""
        body = api_client.get(STATS).json()
        assert body["semesters"] == 0
        assert body["courses"] == 0
        assert body["documents"] == 0
        assert body["chunks"] == 0
        assert body["concepts"] == 0
        assert body["sessions"] == 0
        assert body["storage"]["documents_bytes"] == 0
        assert body["storage"]["vector_count"] == 0
        assert body["today"]["llm_calls"] == 0

    def test_counts_reflect_created_data(self, api_client: TestClient) -> None:
        """★ 计数反映真实数据（全部按用户过滤）。"""
        semester = api_client.post(
            SEMESTERS,
            json={
                "name": "统计学期",
                "academic_year": "2024-2025",
                "term_no": 1,
            },
        ).json()
        course = api_client.post(
            COURSES, json={"semester_id": semester["id"], "name": "统计课程"}
        ).json()
        api_client.post(
            f"{DOCUMENTS}/upload",
            data={"course_id": course["id"]},
            files={"file": ("x.pdf", MINIMAL_PDF, "application/octet-stream")},
        )

        body = api_client.get(STATS).json()
        assert body["semesters"] == 1
        assert body["courses"] == 1
        assert body["documents"] == 1
        assert body["document_versions"] == 1
        assert body["storage"]["documents_bytes"] == len(MINIMAL_PDF)

    def test_deleted_documents_excluded(self, api_client: TestClient) -> None:
        """软删除的文档不计入 `documents`。"""
        semester = api_client.post(
            SEMESTERS, json={"name": "删除统计学期", "academic_year": "2024-2025", "term_no": 1}
        ).json()
        course = api_client.post(
            COURSES, json={"semester_id": semester["id"], "name": "删除统计课程"}
        ).json()
        created = api_client.post(
            f"{DOCUMENTS}/upload",
            data={"course_id": course["id"]},
            files={"file": ("x.pdf", MINIMAL_PDF, "application/octet-stream")},
        ).json()
        api_client.delete(f"{DOCUMENTS}/{created['document']['id']}")

        assert api_client.get(STATS).json()["documents"] == 0


class TestSettings:
    """配置状态（脱敏）。"""

    def test_no_key_configured(self, api_client: TestClient) -> None:
        """★ 未配置 Key 时 `configured=false`，掩码为空。"""
        body = api_client.get(SETTINGS).json()
        assert body["deepseek"]["configured"] is False
        assert body["deepseek"]["key_masked"] == ""

    def test_never_returns_secret(self, api_client: TestClient) -> None:
        """★ 关键：响应中不得出现任何密钥字段名或明文。"""
        raw = api_client.get(SETTINGS).text
        assert "api_key" not in raw.lower()
        assert "secret" not in raw.lower()
        assert "sk-" not in raw

    def test_settings_shape(self, api_client: TestClient) -> None:
        """结构包含契约要求的各分组。"""
        body = api_client.get(SETTINGS).json()
        for key in ("app_env", "deepseek", "embedding", "retrieval", "agent", "limits"):
            assert key in body, f"缺少分组 {key}"
        assert body["limits"]["max_upload_mb"] == 50
        assert body["retrieval"]["rrf_k"] == 60

    def test_embedding_dim_not_fabricated(self, api_client: TestClient) -> None:
        """★ 未实测时 `dim=0`，不得编造 1024。"""
        body = api_client.get(SETTINGS).json()
        from app.core.config import settings

        if settings.EMBEDDING_DIM is None:
            assert body["embedding"]["dim"] == 0

    def test_settings_is_read_only(self, api_client: TestClient) -> None:
        """★ 不提供修改配置的接口（契约只读）。"""
        for method in (api_client.post, api_client.patch, api_client.put):
            response = method(SETTINGS, json={})
            assert response.status_code == 405
        assert api_client.delete(SETTINGS).status_code == 405
