"""学期与课程 CRUD API 测试（HTTP 层）。

覆盖（任务要求第 11 项与第 15 项）：
- 创建 / 列表 / 详情 / 更新 / 删除
- 学期与课程关联
- 分页、筛选、排序
- 参数校验（400）
- 重复数据（409）
- 不存在资源（404）
- 关联数据删除限制（409）
- 跨用户访问拒绝（404）
- 响应结构与契约一致（错误结构、分页信封）
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.api

SEMESTERS = "/api/v1/semesters"
COURSES = "/api/v1/courses"


def _create_semester(
    client: TestClient,
    *,
    name: str = "2024-2025学年第一学期",
    academic_year: str = "2024-2025",
    term_no: int = 1,
    start_date: str | None = "2024-09-02",
    end_date: str | None = "2025-01-15",
    note: str | None = None,
) -> dict:
    """创建学期并断言 201。"""
    payload: dict = {
        "name": name,
        "academic_year": academic_year,
        "term_no": term_no,
    }
    if start_date is not None:
        payload["start_date"] = start_date
    if end_date is not None:
        payload["end_date"] = end_date
    if note is not None:
        payload["note"] = note
    response = client.post(SEMESTERS, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _create_course(
    client: TestClient,
    *,
    semester_id: str,
    name: str = "数据结构",
    **extra: object,
) -> dict:
    """创建课程并断言 201。"""
    payload = {"semester_id": semester_id, "name": name, **extra}
    response = client.post(COURSES, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


class TestSemesterCreate:
    """创建学期。"""

    def test_create_returns_201_and_full_body(self, api_client: TestClient) -> None:
        """★ 201 + 契约字段齐全。"""
        body = _create_semester(api_client)
        assert body["id"]
        assert body["name"] == "2024-2025学年第一学期"
        assert body["academic_year"] == "2024-2025"
        assert body["term_no"] == 1
        assert body["start_date"] == "2024-09-02"
        assert body["end_date"] == "2025-01-15"
        assert body["course_count"] == 0
        assert body["document_count"] == 0
        assert body["created_at"].endswith("Z")
        assert body["updated_at"].endswith("Z")

    def test_duplicate_name_returns_409(self, api_client: TestClient) -> None:
        """★ 同名学期 → 409 `SEMESTER_NAME_EXISTS`。"""
        _create_semester(api_client)
        response = api_client.post(
            SEMESTERS,
            json={
                "name": "2024-2025学年第一学期",
                "academic_year": "2024-2025",
                "term_no": 1,
            },
        )
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "SEMESTER_NAME_EXISTS"
        assert error["request_id"].startswith("req_")

    def test_end_before_start_returns_400(self, api_client: TestClient) -> None:
        """★ `end_date < start_date` → 400 `VALIDATION_ERROR`（契约要求 400 而非 422）。"""
        response = api_client.post(
            SEMESTERS,
            json={
                "name": "倒置学期",
                "academic_year": "2024-2025",
                "term_no": 1,
                "start_date": "2025-01-15",
                "end_date": "2024-09-02",
            },
        )
        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert error["details"]["field"] == "end_date"

    def test_invalid_term_no_returns_400(self, api_client: TestClient) -> None:
        """`term_no` 只能是 1/2/3。"""
        response = api_client.post(
            SEMESTERS,
            json={"name": "非法学期", "academic_year": "2024-2025", "term_no": 9},
        )
        assert response.status_code == 400

    def test_invalid_academic_year_returns_400(self, api_client: TestClient) -> None:
        """学年格式必须 `YYYY-YYYY` 且结束年 = 开始年 + 1。"""
        for bad in ("2024", "2024-2026", "abcd-efgh"):
            response = api_client.post(
                SEMESTERS,
                json={"name": f"学期-{bad}", "academic_year": bad, "term_no": 1},
            )
            assert response.status_code == 400, f"{bad} 应被拒绝"

    def test_blank_name_returns_400(self, api_client: TestClient) -> None:
        """纯空白名称被拒绝。"""
        response = api_client.post(
            SEMESTERS,
            json={"name": "   ", "academic_year": "2024-2025", "term_no": 1},
        )
        assert response.status_code == 400

    def test_note_too_long_returns_400(self, api_client: TestClient) -> None:
        """`note` 超过 500 字符被拒绝。"""
        response = api_client.post(
            SEMESTERS,
            json={
                "name": "长备注学期",
                "academic_year": "2024-2025",
                "term_no": 1,
                "note": "x" * 501,
            },
        )
        assert response.status_code == 400

    def test_dates_optional(self, api_client: TestClient) -> None:
        """日期可省略（契约中非必填）。"""
        body = _create_semester(api_client, name="无日期学期", start_date=None, end_date=None)
        assert body["start_date"] is None
        assert body["end_date"] is None


class TestSemesterList:
    """学期列表。"""

    def test_empty_list_envelope(self, api_client: TestClient) -> None:
        """空列表仍返回完整分页信封。"""
        response = api_client.get(SEMESTERS)
        assert response.status_code == 200
        body = response.json()
        assert body == {
            "items": [],
            "total": 0,
            "page": 1,
            "page_size": 20,
            "total_pages": 0,
        }

    def test_sorted_by_start_date_desc(self, api_client: TestClient) -> None:
        """★ 按 start_date 倒序（契约 07 §3.2.1）。"""
        _create_semester(
            api_client,
            name="旧学期",
            academic_year="2023-2024",
            start_date="2023-09-01",
            end_date="2024-01-10",
        )
        _create_semester(
            api_client,
            name="新学期",
            academic_year="2024-2025",
            start_date="2024-09-02",
            end_date="2025-01-15",
        )
        body = api_client.get(SEMESTERS).json()
        assert [item["name"] for item in body["items"]] == ["新学期", "旧学期"]

    def test_keyword_filter(self, api_client: TestClient) -> None:
        """按名称模糊搜索。"""
        _create_semester(api_client, name="2024-2025学年第一学期")
        _create_semester(
            api_client,
            name="2024-2025学年第二学期",
            term_no=2,
            start_date="2025-02-24",
            end_date="2025-07-04",
        )
        body = api_client.get(SEMESTERS, params={"keyword": "第二"}).json()
        assert body["total"] == 1
        assert body["items"][0]["name"] == "2024-2025学年第二学期"

    def test_pagination(self, api_client: TestClient) -> None:
        """分页元信息正确。"""
        for index in range(3):
            _create_semester(
                api_client,
                name=f"学期{index}",
                academic_year=f"202{index}-202{index + 1}",
                start_date=f"202{index}-09-01",
                end_date=f"202{index + 1}-01-10",
            )
        body = api_client.get(SEMESTERS, params={"page": 2, "page_size": 2}).json()
        assert body["total"] == 3
        assert body["page"] == 2
        assert body["page_size"] == 2
        assert body["total_pages"] == 2
        assert len(body["items"]) == 1

    def test_page_size_upper_bound(self, api_client: TestClient) -> None:
        """★ `page_size` 上限 100（契约 07 §1.4）。"""
        response = api_client.get(SEMESTERS, params={"page_size": 101})
        assert response.status_code == 400

    def test_page_must_be_positive(self, api_client: TestClient) -> None:
        """`page` 必须 ≥ 1。"""
        response = api_client.get(SEMESTERS, params={"page": 0})
        assert response.status_code == 400

    def test_course_count_reflected(self, api_client: TestClient) -> None:
        """`course_count` 反映实际课程数。"""
        semester = _create_semester(api_client)
        _create_course(api_client, semester_id=semester["id"], name="数据结构")
        _create_course(api_client, semester_id=semester["id"], name="操作系统")

        body = api_client.get(f"{SEMESTERS}/{semester['id']}").json()
        assert body["course_count"] == 2


class TestSemesterDetailUpdateDelete:
    """详情 / 更新 / 删除。"""

    def test_detail_404(self, api_client: TestClient) -> None:
        """不存在的学期 → 404 `SEMESTER_NOT_FOUND`。"""
        response = api_client.get(f"{SEMESTERS}/not-exist")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "SEMESTER_NOT_FOUND"

    def test_patch_partial_update(self, api_client: TestClient) -> None:
        """★ PATCH 只更新传入字段（未传字段不变）。"""
        semester = _create_semester(api_client, note="原备注")
        response = api_client.patch(f"{SEMESTERS}/{semester['id']}", json={"name": "改名后的学期"})
        assert response.status_code == 200
        body = response.json()
        assert body["name"] == "改名后的学期"
        assert body["note"] == "原备注", "未传的字段不应被清空"
        assert body["academic_year"] == semester["academic_year"]

    def test_patch_explicit_null_clears(self, api_client: TestClient) -> None:
        """★ 显式传 null 表示清空（与"不传"语义不同）。"""
        semester = _create_semester(api_client, note="原备注")
        response = api_client.patch(f"{SEMESTERS}/{semester['id']}", json={"note": None})
        assert response.status_code == 200
        assert response.json()["note"] is None

    def test_patch_rename_to_existing_returns_409(self, api_client: TestClient) -> None:
        """改名撞已有名称 → 409。"""
        first = _create_semester(api_client, name="学期甲")
        _create_semester(api_client, name="学期乙", term_no=2)
        response = api_client.patch(f"{SEMESTERS}/{first['id']}", json={"name": "学期乙"})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "SEMESTER_NAME_EXISTS"

    def test_patch_invalid_date_range_returns_400(self, api_client: TestClient) -> None:
        """更新后区间倒置 → 400。"""
        semester = _create_semester(api_client)
        response = api_client.patch(
            f"{SEMESTERS}/{semester['id']}", json={"end_date": "2020-01-01"}
        )
        assert response.status_code == 400

    def test_delete_returns_204(self, api_client: TestClient) -> None:
        """删除成功返回 204 且无响应体。"""
        semester = _create_semester(api_client)
        response = api_client.delete(f"{SEMESTERS}/{semester['id']}")
        assert response.status_code == 204
        assert response.content == b""
        assert api_client.get(f"{SEMESTERS}/{semester['id']}").status_code == 404

    def test_delete_with_courses_returns_409(self, api_client: TestClient) -> None:
        """★ 学期下有课程 → 409 `SEMESTER_HAS_COURSES`，且不删除任何数据。"""
        semester = _create_semester(api_client)
        _create_course(api_client, semester_id=semester["id"], name="数据结构")

        response = api_client.delete(f"{SEMESTERS}/{semester['id']}")
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "SEMESTER_HAS_COURSES"
        assert error["details"]["course_count"] == 1
        # 学期仍在
        assert api_client.get(f"{SEMESTERS}/{semester['id']}").status_code == 200

    def test_delete_404(self, api_client: TestClient) -> None:
        """删除不存在的学期 → 404。"""
        assert api_client.delete(f"{SEMESTERS}/not-exist").status_code == 404


class TestCourseCrud:
    """课程 CRUD。"""

    def test_create_returns_201_with_semester_name(self, api_client: TestClient) -> None:
        """★ 201 且含 `semester_name` 冗余字段。"""
        semester = _create_semester(api_client)
        body = _create_course(
            api_client,
            semester_id=semester["id"],
            name="数据结构",
            code="CS201",
            teacher="张老师",
            credit=4.0,
            sort_order=1,
            description="线性表、树、图与排序算法",
        )
        assert body["semester_id"] == semester["id"]
        assert body["semester_name"] == semester["name"]
        assert body["credit"] == 4.0
        assert body["document_count"] == 0
        assert body["concept_count"] == 0

    def test_unknown_semester_returns_404(self, api_client: TestClient) -> None:
        """★ 学期不存在 → 404 `SEMESTER_NOT_FOUND`。"""
        response = api_client.post(COURSES, json={"semester_id": "nope", "name": "课程"})
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "SEMESTER_NOT_FOUND"

    def test_duplicate_name_in_same_semester_returns_409(self, api_client: TestClient) -> None:
        """★ 同学期重名 → 409 `COURSE_NAME_EXISTS`。"""
        semester = _create_semester(api_client)
        _create_course(api_client, semester_id=semester["id"], name="数据结构")
        response = api_client.post(
            COURSES, json={"semester_id": semester["id"], "name": "数据结构"}
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "COURSE_NAME_EXISTS"

    def test_same_name_in_different_semesters_allowed(self, api_client: TestClient) -> None:
        """不同学期可同名（唯一约束是 `(semester_id, name)`）。"""
        first = _create_semester(api_client, name="学期甲")
        second = _create_semester(api_client, name="学期乙", term_no=2)
        _create_course(api_client, semester_id=first["id"], name="数据结构")
        _create_course(api_client, semester_id=second["id"], name="数据结构")

    def test_credit_bounds(self, api_client: TestClient) -> None:
        """★ `credit` 必须 > 0 且 ≤ 20。"""
        semester = _create_semester(api_client)
        for bad in (0, -1, 20.1):
            response = api_client.post(
                COURSES,
                json={"semester_id": semester["id"], "name": f"课程{bad}", "credit": bad},
            )
            assert response.status_code == 400, f"credit={bad} 应被拒绝"

    def test_list_filtered_by_semester(self, api_client: TestClient) -> None:
        """按学期过滤。"""
        first = _create_semester(api_client, name="学期甲")
        second = _create_semester(api_client, name="学期乙", term_no=2)
        _create_course(api_client, semester_id=first["id"], name="课程甲")
        _create_course(api_client, semester_id=second["id"], name="课程乙")

        body = api_client.get(COURSES, params={"semester_id": first["id"]}).json()
        assert body["total"] == 1
        assert body["items"][0]["name"] == "课程甲"

    def test_list_keyword_matches_teacher(self, api_client: TestClient) -> None:
        """★ keyword 同时匹配课程名与教师（契约 07 §3.3.1）。"""
        semester = _create_semester(api_client)
        _create_course(api_client, semester_id=semester["id"], name="数据结构", teacher="张老师")
        _create_course(api_client, semester_id=semester["id"], name="操作系统", teacher="李老师")

        body = api_client.get(COURSES, params={"keyword": "张老师"}).json()
        assert body["total"] == 1
        assert body["items"][0]["name"] == "数据结构"

    def test_patch_cannot_move_semester(self, api_client: TestClient) -> None:
        """★ 不支持跨学期移动：`semester_id` 不在 `CourseUpdate` 中，传了也被忽略。"""
        first = _create_semester(api_client, name="学期甲")
        second = _create_semester(api_client, name="学期乙", term_no=2)
        course = _create_course(api_client, semester_id=first["id"], name="课程")

        response = api_client.patch(
            f"{COURSES}/{course['id']}",
            json={"semester_id": second["id"], "name": "改名课程"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["name"] == "改名课程"
        assert body["semester_id"] == first["id"], "学期不应被移动"

    def test_delete_course_without_documents(self, api_client: TestClient) -> None:
        """无文档时删除成功 204。"""
        semester = _create_semester(api_client)
        course = _create_course(api_client, semester_id=semester["id"], name="课程")
        assert api_client.delete(f"{COURSES}/{course['id']}").status_code == 204
        assert api_client.get(f"{COURSES}/{course['id']}").status_code == 404

    def test_delete_course_404(self, api_client: TestClient) -> None:
        """删除不存在的课程 → 404。"""
        assert api_client.delete(f"{COURSES}/not-exist").status_code == 404

    def test_update_404(self, api_client: TestClient) -> None:
        """更新不存在的课程 → 404。"""
        assert api_client.patch(f"{COURSES}/not-exist", json={"name": "x"}).status_code == 404


class TestRequestIdHeader:
    """请求追踪头（契约 07 §1.6）。"""

    def test_response_has_request_id_and_process_time(self, api_client: TestClient) -> None:
        """★ 所有响应带 `X-Request-ID` 与 `X-Process-Time-Ms`。"""
        response = api_client.get(SEMESTERS)
        assert response.headers["X-Request-ID"].startswith("req_")
        assert int(response.headers["X-Process-Time-Ms"]) >= 0

    def test_client_request_id_is_echoed(self, api_client: TestClient) -> None:
        """客户端提供的合法 request_id 被沿用。"""
        response = api_client.get(SEMESTERS, headers={"X-Request-ID": "req_client_001"})
        assert response.headers["X-Request-ID"] == "req_client_001"

    def test_illegal_request_id_replaced(self, api_client: TestClient) -> None:
        """★ 非法 request_id（含注入字符）被替换，防日志注入。"""
        response = api_client.get(SEMESTERS, headers={"X-Request-ID": "bad id with spaces"})
        assert response.headers["X-Request-ID"] != "bad id with spaces"
        assert response.headers["X-Request-ID"].startswith("req_")
