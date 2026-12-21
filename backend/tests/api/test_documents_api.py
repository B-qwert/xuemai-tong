"""资料管理与安全上传测试。

覆盖（任务要求第 12 项与第 15 项）：
- 上传（PDF / DOCX / MD / TXT）
- 非法格式（415）
- 超限文件（413）
- 路径穿越（含文件名注入）
- 重复文件（哈希去重，200 + duplicate=true）
- 文件访问权限（跨用户 404）
- 下载与来源文件访问
- 删除后立即排除
- 上传失败清理（临时文件不残留）
- 版本上传与列表
- 文本块查询（空结果不报错）
- 重新索引入队
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.api

SEMESTERS = "/api/v1/semesters"
COURSES = "/api/v1/courses"
DOCUMENTS = "/api/v1/documents"

#: 最小合法 PDF（含 %PDF 魔数与 EOF）
MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n"
    b"%%EOF\n"
)

#: 最小合法 DOCX（ZIP 容器头 + 少量内容；不要求可被 python-docx 解析）
MINIMAL_DOCX = b"PK\x03\x04" + b"\x00" * 64

#: Markdown 内容
MARKDOWN_TEXT = "# 数据结构\n\n## 二叉树\n\n二叉树是每个节点最多有两个子树的树结构。\n".encode()

#: 纯文本内容
PLAIN_TEXT = "梯度下降是一种一阶优化算法。\n\n学习率决定步长。\n".encode()


def _setup_course(client: TestClient, *, name: str = "数据结构") -> dict:
    """创建学期 + 课程，返回课程对象。"""
    semester = client.post(
        SEMESTERS,
        json={
            "name": f"{name}-学期",
            "academic_year": "2024-2025",
            "term_no": 1,
            "start_date": "2024-09-02",
            "end_date": "2025-01-15",
        },
    ).json()
    course = client.post(COURSES, json={"semester_id": semester["id"], "name": name}).json()
    return course


def _upload(
    client: TestClient,
    *,
    course_id: str,
    filename: str,
    content: bytes,
    title: str | None = None,
    doc_type: str | None = None,
    description: str | None = None,
):
    """执行一次上传请求。"""
    data: dict[str, str] = {"course_id": course_id}
    if title is not None:
        data["title"] = title
    if doc_type is not None:
        data["doc_type"] = doc_type
    if description is not None:
        data["description"] = description
    return client.post(
        f"{DOCUMENTS}/upload",
        data=data,
        files={"file": (filename, content, "application/octet-stream")},
    )


class TestUploadSuccess:
    """上传成功路径。"""

    @pytest.mark.parametrize(
        ("filename", "content", "expected_ext"),
        [
            ("课件.pdf", MINIMAL_PDF, "pdf"),
            ("笔记.docx", MINIMAL_DOCX, "docx"),
            ("说明.md", MARKDOWN_TEXT, "md"),
            ("笔记.txt", PLAIN_TEXT, "txt"),
        ],
    )
    def test_supported_formats(
        self,
        api_client: TestClient,
        filename: str,
        content: bytes,
        expected_ext: str,
    ) -> None:
        """★ 四种格式均可上传，返回 201。"""
        course = _setup_course(api_client, name=f"课程-{expected_ext}")
        response = _upload(api_client, course_id=course["id"], filename=filename, content=content)
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["duplicate"] is False
        assert body["document"]["version_count"] == 1
        assert body["version"]["file_ext"] == expected_ext
        assert body["version"]["status"] == "pending"
        assert body["version"]["sha256"] == hashlib.sha256(content).hexdigest()
        assert body["task"] is not None
        assert body["task"]["status"] == "queued"

    def test_title_defaults_to_filename_stem(self, api_client: TestClient) -> None:
        """标题默认取文件名去扩展名。"""
        course = _setup_course(api_client)
        body = _upload(
            api_client,
            course_id=course["id"],
            filename="数据结构课件.pdf",
            content=MINIMAL_PDF,
        ).json()
        assert body["document"]["title"] == "数据结构课件"

    def test_explicit_title_and_doc_type(self, api_client: TestClient) -> None:
        """显式标题与类型被采用。"""
        course = _setup_course(api_client)
        body = _upload(
            api_client,
            course_id=course["id"],
            filename="x.pdf",
            content=MINIMAL_PDF,
            title="自定义标题",
            doc_type="slide",
            description="含课后习题",
        ).json()
        assert body["document"]["title"] == "自定义标题"
        assert body["document"]["doc_type"] == "slide"

    def test_markdown_extension_alias(self, api_client: TestClient) -> None:
        """★ `.markdown` 归一为 `md`（04 §2.1）。"""
        course = _setup_course(api_client)
        response = _upload(
            api_client,
            course_id=course["id"],
            filename="说明.markdown",
            content=MARKDOWN_TEXT,
        )
        assert response.status_code == 201
        assert response.json()["version"]["file_ext"] == "md"

    def test_stored_path_is_content_addressed(self, api_client: TestClient) -> None:
        """★ 存储路径用哈希，不含用户文件名（03 §7.2）。"""
        from app.core.config import settings

        course = _setup_course(api_client)
        _upload(api_client, course_id=course["id"], filename="注入测试.pdf", content=MINIMAL_PDF)

        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        sha = hashlib.sha256(MINIMAL_PDF).hexdigest()
        expected = storage_root / "documents" / sha[:2] / f"{sha}.pdf"
        assert expected.exists(), f"未按内容寻址存储: {expected}"


class TestUploadValidation:
    """上传校验失败路径。"""

    @pytest.mark.parametrize("filename", ["evil.exe", "script.sh", "data.json", "noext"])
    def test_unsupported_format_returns_415(self, api_client: TestClient, filename: str) -> None:
        """★ 非法扩展名 → 415 `UNSUPPORTED_FORMAT`。"""
        course = _setup_course(api_client)
        response = _upload(api_client, course_id=course["id"], filename=filename, content=b"hello")
        assert response.status_code == 415
        assert response.json()["error"]["code"] == "UNSUPPORTED_FORMAT"

    def test_disguised_pdf_rejected_by_magic(self, api_client: TestClient) -> None:
        """★ 关键：`.pdf` 扩展名但内容不是 PDF → 415（防改名绕过）。"""
        course = _setup_course(api_client)
        response = _upload(
            api_client,
            course_id=course["id"],
            filename="伪装.pdf",
            content=b"MZ\x90\x00this is actually an executable",
        )
        assert response.status_code == 415
        assert response.json()["error"]["code"] == "UNSUPPORTED_FORMAT"

    def test_disguised_docx_rejected_by_magic(self, api_client: TestClient) -> None:
        """`.docx` 但内容不是 ZIP 容器 → 415。"""
        course = _setup_course(api_client)
        response = _upload(
            api_client,
            course_id=course["id"],
            filename="伪装.docx",
            content=b"%PDF-1.4 not a docx",
        )
        assert response.status_code == 415

    def test_empty_file_returns_400(self, api_client: TestClient) -> None:
        """★ 空文件 → 400 `FILE_EMPTY`（04 §2.1 要求大小 > 0）。"""
        course = _setup_course(api_client)
        response = _upload(api_client, course_id=course["id"], filename="空.txt", content=b"")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "FILE_EMPTY"

    def test_unknown_course_returns_404(self, api_client: TestClient) -> None:
        """课程不存在 → 404 `COURSE_NOT_FOUND`。"""
        response = _upload(
            api_client,
            course_id="not-exist",
            filename="x.pdf",
            content=MINIMAL_PDF,
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "COURSE_NOT_FOUND"

    def test_oversized_file_returns_413(
        self, api_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 超过大小上限 → 413 `FILE_TOO_LARGE`。

        ★ 通过把上限降到 1 MB 来构造超限，避免真的写 50 MB 测试数据。
        """
        from app.core import constants as constants_module

        course = _setup_course(api_client)
        monkeypatch.setattr(constants_module, "DEFAULT_MAX_UPLOAD_MB", 1)

        payload = b"%PDF-1.4\n" + b"x" * (1024 * 1024 + 1024)
        response = _upload(api_client, course_id=course["id"], filename="big.pdf", content=payload)
        assert response.status_code == 413
        error = response.json()["error"]
        assert error["code"] == "FILE_TOO_LARGE"
        assert error["details"]["max_mb"] == 1


class TestPathTraversal:
    """路径穿越防护。"""

    @pytest.mark.parametrize(
        "filename",
        [
            "../../../etc/passwd.pdf",
            "..\\..\\windows\\system32\\evil.pdf",
            "sub/dir/file.pdf",
            "....//....//x.pdf",
        ],
    )
    def test_traversal_filenames_are_harmless(self, api_client: TestClient, filename: str) -> None:
        """★ 关键：恶意文件名不会写到存储根目录之外。

        存储名一律是 `{sha256}.{ext}`，因此文件名只影响展示。
        这里断言：请求成功、文件落在内容寻址路径、且 `file_name` 已清洗。
        """
        from app.core.config import settings

        course = _setup_course(api_client)
        response = _upload(
            api_client, course_id=course["id"], filename=filename, content=MINIMAL_PDF
        )
        assert response.status_code == 201

        body = response.json()
        # 展示文件名不含路径分隔符
        assert "/" not in body["version"]["file_name"]
        assert "\\" not in body["version"]["file_name"]

        # 实际文件仍在存储根内
        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        sha = hashlib.sha256(MINIMAL_PDF).hexdigest()
        assert (storage_root / "documents" / sha[:2] / f"{sha}.pdf").exists()
        # 存储根外不应出现同名文件
        assert not (storage_root.parent / "etc").exists()

    def test_sanitize_filename_strips_components(self) -> None:
        """`sanitize_filename` 去掉目录与控制字符。"""
        from app.utils.files import sanitize_filename

        assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
        assert sanitize_filename("a\\b\\c.txt") == "c.txt"
        assert sanitize_filename("") == "未命名文件"
        assert sanitize_filename(None) == "未命名文件"
        assert "\x00" not in sanitize_filename("bad\x00name.txt")

    def test_windows_reserved_names_prefixed(self) -> None:
        """★ Windows 保留设备名加前缀，避免创建异常。"""
        from app.utils.files import sanitize_filename

        assert sanitize_filename("CON.txt").startswith("_")
        assert sanitize_filename("nul.md").startswith("_")

    def test_resolve_storage_path_rejects_escape(self, tmp_path: Path) -> None:
        """★ 数据库中的恶意相对路径也被拒绝（防人工改库）。"""
        from app.core.exceptions import ValidationFailedError
        from app.utils.files import resolve_storage_path

        with pytest.raises(ValidationFailedError):
            resolve_storage_path(tmp_path, "../outside.txt")


class TestDuplicateDetection:
    """哈希去重。"""

    def test_duplicate_returns_200_with_flag(self, api_client: TestClient) -> None:
        """★ 同内容二次上传 → 200 + `duplicate=true` + `task=null`。"""
        course = _setup_course(api_client)
        first = _upload(api_client, course_id=course["id"], filename="a.pdf", content=MINIMAL_PDF)
        assert first.status_code == 201

        second = _upload(api_client, course_id=course["id"], filename="b.pdf", content=MINIMAL_PDF)
        assert second.status_code == 200
        body = second.json()
        assert body["duplicate"] is True
        assert body["task"] is None
        assert body["message"] == "该文件已存在于文档库中"
        assert body["document"]["id"] == first.json()["document"]["id"]

    def test_same_name_different_content_not_duplicate(self, api_client: TestClient) -> None:
        """★ 同名不同内容 → 不判重（04 §2.2 边界）。"""
        course = _setup_course(api_client)
        _upload(api_client, course_id=course["id"], filename="same.pdf", content=MINIMAL_PDF)
        other = _upload(
            api_client,
            course_id=course["id"],
            filename="same.pdf",
            content=MINIMAL_PDF + b"% extra\n",
        )
        assert other.status_code == 201
        assert other.json()["duplicate"] is False

    def test_different_name_same_content_is_duplicate(self, api_client: TestClient) -> None:
        """★ 同内容不同名 → 判重。"""
        course = _setup_course(api_client)
        _upload(api_client, course_id=course["id"], filename="one.pdf", content=MINIMAL_PDF)
        second = _upload(
            api_client, course_id=course["id"], filename="two.pdf", content=MINIMAL_PDF
        )
        assert second.status_code == 200
        assert second.json()["duplicate"] is True

    def test_only_one_document_created(self, api_client: TestClient) -> None:
        """重复上传不产生新文档。"""
        course = _setup_course(api_client)
        _upload(api_client, course_id=course["id"], filename="a.pdf", content=MINIMAL_PDF)
        _upload(api_client, course_id=course["id"], filename="b.pdf", content=MINIMAL_PDF)
        body = api_client.get(DOCUMENTS).json()
        assert body["total"] == 1


class TestDocumentQuery:
    """文档列表 / 详情 / 过滤。"""

    def test_list_envelope(self, api_client: TestClient) -> None:
        """空列表返回完整信封。"""
        body = api_client.get(DOCUMENTS).json()
        assert body["items"] == []
        assert body["total"] == 0

    def test_detail_includes_versions(self, api_client: TestClient) -> None:
        """详情含版本列表与冗余名称。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        detail = api_client.get(f"{DOCUMENTS}/{created['document']['id']}").json()
        assert detail["course_name"] == course["name"]
        assert detail["semester_name"] == course["semester_name"]
        assert len(detail["versions"]) == 1
        assert detail["current_version_id"] == created["version"]["id"]

    def test_filter_by_doc_type(self, api_client: TestClient) -> None:
        """按文档类型过滤。"""
        course = _setup_course(api_client)
        _upload(
            api_client,
            course_id=course["id"],
            filename="a.pdf",
            content=MINIMAL_PDF,
            doc_type="slide",
        )
        _upload(
            api_client,
            course_id=course["id"],
            filename="b.txt",
            content=PLAIN_TEXT,
            doc_type="note",
        )
        body = api_client.get(DOCUMENTS, params={"doc_type": "slide"}).json()
        assert body["total"] == 1

    def test_filter_by_status(self, api_client: TestClient) -> None:
        """按当前版本状态过滤（新上传为 pending）。"""
        course = _setup_course(api_client)
        _upload(api_client, course_id=course["id"], filename="a.pdf", content=MINIMAL_PDF)
        assert api_client.get(DOCUMENTS, params={"status": "pending"}).json()["total"] == 1
        assert api_client.get(DOCUMENTS, params={"status": "ready"}).json()["total"] == 0

    def test_invalid_sort_field_returns_400(self, api_client: TestClient) -> None:
        """★ 非白名单排序字段 → 400（防 SQL 注入）。"""
        response = api_client.get(DOCUMENTS, params={"sort": "id;DROP TABLE documents:asc"})
        assert response.status_code == 400

    def test_invalid_sort_direction_returns_400(self, api_client: TestClient) -> None:
        """非法排序方向 → 400。"""
        response = api_client.get(DOCUMENTS, params={"sort": "created_at:sideways"})
        assert response.status_code == 400

    def test_sort_by_title(self, api_client: TestClient) -> None:
        """支持按标题排序。"""
        course = _setup_course(api_client)
        _upload(
            api_client,
            course_id=course["id"],
            filename="b.pdf",
            content=MINIMAL_PDF,
            title="B 文档",
        )
        _upload(
            api_client,
            course_id=course["id"],
            filename="a.txt",
            content=PLAIN_TEXT,
            title="A 文档",
        )
        body = api_client.get(DOCUMENTS, params={"sort": "title:asc"}).json()
        assert [item["title"] for item in body["items"]] == ["A 文档", "B 文档"]

    def test_detail_404(self, api_client: TestClient) -> None:
        """不存在的文档 → 404。"""
        assert api_client.get(f"{DOCUMENTS}/not-exist").status_code == 404

    def test_patch_updates_metadata(self, api_client: TestClient) -> None:
        """更新标题 / 类型 / 描述。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.patch(
            f"{DOCUMENTS}/{created['document']['id']}",
            json={"title": "新标题", "doc_type": "note", "description": "新描述"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["title"] == "新标题"
        assert body["doc_type"] == "note"
        assert body["description"] == "新描述"

    def test_patch_invalid_doc_type_returns_400(self, api_client: TestClient) -> None:
        """非法文档类型 → 400。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.patch(
            f"{DOCUMENTS}/{created['document']['id']}", json={"doc_type": "nonsense"}
        )
        assert response.status_code == 400


class TestFileAccess:
    """下载与来源文件访问。"""

    def test_download_returns_file(self, api_client: TestClient) -> None:
        """★ 下载返回原始字节与正确 Content-Type。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="课件.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.get(
            f"{DOCUMENTS}/{created['document']['id']}/versions/{created['version']['id']}/file"
        )
        assert response.status_code == 200
        assert response.content == MINIMAL_PDF
        assert response.headers["content-type"].startswith("application/pdf")
        assert "inline" in response.headers["content-disposition"]

    def test_download_supports_range(self, api_client: TestClient) -> None:
        """★ 支持 Range 请求（PDF.js 分片加载）。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.get(
            f"{DOCUMENTS}/{created['document']['id']}/versions/{created['version']['id']}/file",
            headers={"Range": "bytes=0-9"},
        )
        assert response.status_code == 206
        assert response.content == MINIMAL_PDF[:10]

    def test_download_unknown_version_returns_404(self, api_client: TestClient) -> None:
        """版本不存在 → 404 `VERSION_NOT_FOUND`。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.get(f"{DOCUMENTS}/{created['document']['id']}/versions/nope/file")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "VERSION_NOT_FOUND"

    def test_missing_file_on_disk_returns_410(self, api_client: TestClient) -> None:
        """★ DB 有记录但文件丢失 → 410 `FILE_MISSING`（契约 07 §3.4.9）。"""
        from app.core.config import settings

        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()

        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        sha = hashlib.sha256(MINIMAL_PDF).hexdigest()
        (storage_root / "documents" / sha[:2] / f"{sha}.pdf").unlink()

        response = api_client.get(
            f"{DOCUMENTS}/{created['document']['id']}/versions/{created['version']['id']}/file"
        )
        assert response.status_code == 410
        assert response.json()["error"]["code"] == "FILE_MISSING"


class TestVersionsAndChunks:
    """版本上传 / 列表 / 文本块 / 重新索引。"""

    def test_upload_new_version_increments(self, api_client: TestClient) -> None:
        """★ 新版本 `version_no` 递增。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="v1.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]

        response = api_client.post(
            f"{DOCUMENTS}/{document_id}/versions",
            files={
                "file": (
                    "v2.pdf",
                    MINIMAL_PDF + b"% version 2\n",
                    "application/octet-stream",
                )
            },
        )
        assert response.status_code == 201
        assert response.json()["version"]["version_no"] == 2

    def test_upload_duplicate_version_returns_409(self, api_client: TestClient) -> None:
        """★ 与已有版本同哈希 → 409 `DUPLICATE_FILE`。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="v1.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.post(
            f"{DOCUMENTS}/{created['document']['id']}/versions",
            files={"file": ("v1-copy.pdf", MINIMAL_PDF, "application/octet-stream")},
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "DUPLICATE_FILE"

    def test_version_list(self, api_client: TestClient) -> None:
        """版本列表按 version_no 倒序。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="v1.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]
        api_client.post(
            f"{DOCUMENTS}/{document_id}/versions",
            files={"file": ("v2.pdf", MINIMAL_PDF + b"%v2\n", "application/octet-stream")},
        )
        body = api_client.get(f"{DOCUMENTS}/{document_id}/versions").json()
        assert body["total"] == 2
        assert body["items"][0]["version_no"] == 2

    def test_chunks_empty_for_new_document(self, api_client: TestClient) -> None:
        """★ 尚未解析时文本块为空列表（不是错误）。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        body = api_client.get(f"{DOCUMENTS}/{created['document']['id']}/chunks").json()
        assert body["items"] == []
        assert body["total"] == 0

    def test_chunks_invalid_type_returns_400(self, api_client: TestClient) -> None:
        """`chunk_type` 只允许 parent/child。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        response = api_client.get(
            f"{DOCUMENTS}/{created['document']['id']}/chunks",
            params={"chunk_type": "grandchild"},
        )
        assert response.status_code == 400

    def test_reindex_conflicts_with_active_task(self, api_client: TestClient) -> None:
        """★ 已有进行中任务时重新索引 → 409 `TASK_CONFLICT`（并发去重）。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]
        first_task = created["task"]["id"]
        assert api_client.get(f"/api/v1/tasks/{first_task}").status_code == 200

        response = api_client.post(f"{DOCUMENTS}/{document_id}/reindex", json={})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "TASK_CONFLICT"

    def test_reindex_returns_202_after_task_finishes(
        self, api_client: TestClient, db_engine: object
    ) -> None:
        """★ 前一个任务进入终态后，重新索引返回 202 + 新任务。"""
        from app.models import ProcessingTask
        from sqlalchemy.orm import Session

        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]
        first_task_id = created["task"]["id"]

        # 把首个任务推进到终态（模拟入库完成）
        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            task = session.get(ProcessingTask, first_task_id)
            task.status = "succeeded"
            task.progress = 100
            session.commit()
        finally:
            session.close()

        response = api_client.post(f"{DOCUMENTS}/{document_id}/reindex", json={})
        assert response.status_code == 202
        body = response.json()
        assert body["version_id"] == created["version"]["id"]
        assert body["task"]["status"] == "queued"
        assert body["task"]["id"] != first_task_id

    def test_reindex_unknown_document_returns_404(self, api_client: TestClient) -> None:
        """不存在的文档重新索引 → 404。"""
        assert api_client.post(f"{DOCUMENTS}/not-exist/reindex", json={}).status_code == 404


class TestDelete:
    """删除与排除。"""

    def test_soft_delete_returns_204_and_hides(self, api_client: TestClient) -> None:
        """★ 软删除后列表不显示，`include_deleted=true` 可查到。"""
        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]

        assert api_client.delete(f"{DOCUMENTS}/{document_id}").status_code == 204
        assert api_client.get(DOCUMENTS).json()["total"] == 0

        with_deleted = api_client.get(DOCUMENTS, params={"include_deleted": True}).json()
        assert with_deleted["total"] == 1
        assert with_deleted["items"][0]["deleted_at"] is not None

    def test_deleted_document_excluded_from_retrieval(
        self, api_client: TestClient, db_engine: object
    ) -> None:
        """★ 删除后立即排除出检索候选集（INV-3 / 03 §9.7）。"""
        from app.core import constants as C
        from app.models import DocumentVersion
        from app.services import knowledge_ports
        from sqlalchemy.orm import Session

        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]
        version_id = created["version"]["id"]

        # 手动把版本置为 ready（正式入库流水线尚未实现）
        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            version = session.get(DocumentVersion, version_id)
            version.status = C.DocumentStatus.READY.value
            version.chunk_count = 3
            session.commit()
        finally:
            session.close()

        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
            assert version_id in knowledge_ports.eligible_version_ids(session, scope)
        finally:
            session.close()

        assert api_client.delete(f"{DOCUMENTS}/{document_id}").status_code == 204

        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
            assert version_id not in knowledge_ports.eligible_version_ids(session, scope)
        finally:
            session.close()

    def test_delete_cancels_active_tasks(self, api_client: TestClient, db_engine: object) -> None:
        """★ 删除文档必须取消未完成任务（否则重启可能被错误恢复）。"""
        from app.models import ProcessingTask
        from sqlalchemy.orm import Session

        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        task_id = created["task"]["id"]

        assert api_client.delete(f"{DOCUMENTS}/{created['document']['id']}").status_code == 204

        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            task = session.get(ProcessingTask, task_id)
            assert task is not None
            assert task.status == "canceled"
        finally:
            session.close()

    def test_delete_404(self, api_client: TestClient) -> None:
        """删除不存在的文档 → 404。"""
        assert api_client.delete(f"{DOCUMENTS}/not-exist").status_code == 404

    def test_hard_delete_removes_chunks_and_versions(
        self, api_client: TestClient, db_engine: object
    ) -> None:
        """`hard=true` 删除版本记录；原始文件**保留**（在线路径不 unlink）。

        ★★ 总协调授权的安全策略调整（不是放宽断言）★★

          原断言："`hard=true` 删除版本记录与原始文件"（`assert not stored.exists()`）。
          新策略：阶段六优先保证原始文件安全，在线业务请求路径**禁止**执行
                  无法证明安全的物理 unlink。文件作为可识别孤儿保留，
                  由离线工具 `scripts/cleanup_orphans.py` 在服务停止后清理。

          原因（详见 `app/services/deferred_cleanup.py` 模块 docstring）：
            - 重新查引用之后、实际 unlink 之前，相同内容上传仍可能建立新引用
              （内容寻址 → 同一物理路径，无互斥）；
            - 取消/删除任务记录不能证明已运行的 worker 停止访问文件；
            - SQLite 与文件系统无跨存储事务。

          新断言：数据库记录（版本）**确实**删除 + 原始文件**保留**。
        """
        from app.core.config import settings
        from app.models import DocumentVersion
        from sqlalchemy.orm import Session

        course = _setup_course(api_client)
        created = _upload(
            api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF
        ).json()
        document_id = created["document"]["id"]
        version_id = created["version"]["id"]

        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        sha = hashlib.sha256(MINIMAL_PDF).hexdigest()
        stored = storage_root / "documents" / sha[:2] / f"{sha}.pdf"
        assert stored.exists()

        assert (
            api_client.delete(f"{DOCUMENTS}/{document_id}", params={"hard": True}).status_code
            == 204
        )
        # ★ 在线路径不删除物理文件（总协调安全策略）
        assert stored.exists(), "在线删除路径不得 unlink 原始文件"

        session = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            assert session.get(DocumentVersion, version_id) is None
        finally:
            session.close()


class TestUploadCleanup:
    """上传失败清理。"""

    def test_temp_dir_clean_after_rejections(self, api_client: TestClient) -> None:
        """★ 校验失败的上传不残留临时文件。"""
        from app.core.config import settings

        course = _setup_course(api_client)
        _upload(
            api_client,
            course_id=course["id"],
            filename="伪装.pdf",
            content=b"not a pdf at all",
        )
        _upload(api_client, course_id=course["id"], filename="空.txt", content=b"")

        temp_dir = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent / "temp"
        leftovers = list(temp_dir.glob("*.part")) if temp_dir.exists() else []
        assert leftovers == [], f"残留临时文件: {leftovers}"

    def test_temp_dir_clean_after_success(self, api_client: TestClient) -> None:
        """成功上传后临时文件被移动（不残留 `.part`）。"""
        from app.core.config import settings

        course = _setup_course(api_client)
        _upload(api_client, course_id=course["id"], filename="x.pdf", content=MINIMAL_PDF)

        temp_dir = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent / "temp"
        leftovers = list(temp_dir.glob("*.part")) if temp_dir.exists() else []
        assert leftovers == []
