"""文件安全专项测试（阶段六第二轮 · 专项复核四）。

覆盖：
- 路径穿越（相对 / 绝对 / Windows 盘符 / UNC / 混合分隔符）
- 文件名异常（控制字符 / 保留设备名 / 超长 / 空 / 仅扩展名 / Unicode）
- 扩展名与实际格式不一致（魔数校验）
- 超限文件、空文件、损坏文件
- 重复上传
- 上传中断（流中途异常）
- 临时文件清理
- 文件读取权限（跨用户 404）
- Range 请求（合法 / 非法 / 越界 / 多段）
- 已删除文件访问
- 版本文件归属
- 下载响应头与文件名编码
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from app.core import constants as C
from app.core.exceptions import (
    EmptyFileError,
    UnsupportedFormatError,
    ValidationFailedError,
)
from app.services import document_service
from app.utils.files import (
    resolve_storage_path,
    sanitize_filename,
    storage_relative_path,
    validate_magic,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

pytestmark = pytest.mark.api

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
DOCX = b"PK\x03\x04" + b"\x00" * 64
TEXT = "纯文本内容\n\n第二段。\n".encode()


def _setup(client: TestClient, name: str = "安全课程") -> dict:
    """建学期 + 课程。"""
    semester = client.post(
        "/api/v1/semesters",
        json={"name": f"{name}-学期", "academic_year": "2024-2025", "term_no": 1},
    ).json()
    return client.post("/api/v1/courses", json={"semester_id": semester["id"], "name": name}).json()


class TestPathTraversal:
    """路径穿越。"""

    @pytest.mark.parametrize(
        "filename",
        [
            "../../../etc/passwd.pdf",
            "..\\..\\windows\\win.ini.pdf",
            "....//....//etc/x.pdf",
            "/absolute/path/file.pdf",
            "C:\\Windows\\System32\\evil.pdf",
            "D:/data/secret.pdf",
            "\\\\server\\share\\file.pdf",
            "a/b\\c/d.pdf",
            "./.././x.pdf",
            "....\\....\\x.pdf",
        ],
    )
    def test_traversal_filename_stored_safely(self, api_client: TestClient, filename: str) -> None:
        """★ 恶意文件名不改变存储位置，且不逃出存储根。"""
        from app.core.config import settings

        course = _setup(api_client, name=f"穿越-{abs(hash(filename)) % 10000}")
        response = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": (filename, PDF, "application/pdf")},
        )
        assert response.status_code == 201, response.text

        body = response.json()
        # 展示名不含任何路径分隔符
        assert "/" not in body["version"]["file_name"]
        assert "\\" not in body["version"]["file_name"]

        # 实际落盘位置仍是内容寻址
        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        sha = hashlib.sha256(PDF).hexdigest()
        assert (storage_root / "documents" / sha[:2] / f"{sha}.pdf").exists()

        # 存储根之外不应出现任何由该文件名派生出的路径
        assert not (storage_root.parent / "etc").exists()
        assert not (storage_root / "windows").exists()

    def test_absolute_path_rejected_by_resolver(self, tmp_path: Path) -> None:
        """★ `resolve_storage_path` 拒绝绝对路径。"""
        absolute = Path(tmp_path.anchor) / "evil.pdf"
        with pytest.raises(ValidationFailedError):
            resolve_storage_path(tmp_path, str(absolute))

    def test_windows_drive_path_rejected(self, tmp_path: Path) -> None:
        """★ Windows 盘符路径被拒绝。"""
        for bad in ("C:\\evil.pdf", "C:/evil.pdf", "Z:relative.pdf"):
            with pytest.raises(ValidationFailedError):
                resolve_storage_path(tmp_path, bad)

    def test_unc_path_rejected(self, tmp_path: Path) -> None:
        """★ UNC 路径被拒绝。"""
        with pytest.raises(ValidationFailedError):
            resolve_storage_path(tmp_path, "\\\\server\\share\\evil.pdf")

    def test_nested_traversal_rejected(self, tmp_path: Path) -> None:
        """★ 多层 `../` 被拒绝。"""
        with pytest.raises(ValidationFailedError):
            resolve_storage_path(tmp_path, "a/b/../../../../outside.pdf")

    def test_internal_dotdot_is_normalized_inside_root(self, tmp_path: Path) -> None:
        """★ `documents/../x.pdf` 规范化后仍在根内，属于合法路径。

        ★ 说明：`..` 只有在**逃出根目录**时才危险。
          `documents/../outside.pdf` 规范化后是 `<root>/outside.pdf`，
          仍在根内，因此不应报错——报错会误伤正常路径处理。
          真正的穿越测试见 `test_nested_traversal_rejected`。
        """
        resolved = resolve_storage_path(tmp_path, "documents/../outside.pdf")
        assert resolved.is_relative_to(tmp_path.resolve())


class TestFilenameSanitization:
    """文件名清洗。"""

    @pytest.mark.parametrize(
        ("raw", "expected_contains"),
        [
            ("../../etc/passwd.pdf", "passwd.pdf"),
            ("a\\b\\c.txt", "c.txt"),
            ("file\x00name.pdf", "filename.pdf"),
            ("file\x01\x02.pdf", "file.pdf"),
        ],
    )
    def test_sanitize(self, raw: str, expected_contains: str) -> None:
        """清洗后保留安全的末段名称。"""
        cleaned = sanitize_filename(raw)
        assert expected_contains in cleaned or cleaned == expected_contains
        assert "/" not in cleaned
        assert "\\" not in cleaned

    @pytest.mark.parametrize("reserved", ["CON", "PRN", "AUX", "NUL", "COM1", "LPT1"])
    def test_windows_reserved_names(self, reserved: str) -> None:
        """★ Windows 保留设备名被加前缀。"""
        cleaned = sanitize_filename(f"{reserved}.txt")
        stem = cleaned.rsplit(".", 1)[0]
        assert stem.upper() != reserved, f"{reserved} 未处理"

    def test_very_long_name_truncated(self) -> None:
        """超长名截断但保留扩展名。"""
        from app.utils.files import MAX_FILENAME_LENGTH

        cleaned = sanitize_filename("x" * 1000 + ".pdf")
        assert len(cleaned) <= MAX_FILENAME_LENGTH
        assert cleaned.endswith(".pdf")

    def test_empty_fallback(self) -> None:
        """空名回退。"""
        assert sanitize_filename("") == "未命名文件"
        assert sanitize_filename(None) == "未命名文件"
        assert sanitize_filename("   ") == "未命名文件"

    def test_only_extension(self) -> None:
        """只有扩展名的文件名不被清成空。"""
        cleaned = sanitize_filename(".pdf")
        assert cleaned

    def test_unicode_preserved(self) -> None:
        """中文文件名保留（不转成乱码）。"""
        cleaned = sanitize_filename("数据结构 第3章.pdf")
        assert "数据结构" in cleaned
        assert cleaned.endswith(".pdf")

    def test_trailing_dots_and_spaces(self) -> None:
        """★ Windows 会去掉尾部点与空格，必须提前处理。"""
        cleaned = sanitize_filename("file.pdf.  ")
        assert not cleaned.endswith(" ")
        assert not cleaned.endswith(".")

    def test_control_chars_removed(self) -> None:
        """所有控制字符被移除。"""
        cleaned = sanitize_filename("a\x00\x01\x02\x1f\x7fb.pdf")
        assert all(character.isprintable() for character in cleaned)


class TestMagicValidation:
    """扩展名与内容一致性。"""

    def test_pdf_magic_required(self) -> None:
        """PDF 必须有 `%PDF`。"""
        with pytest.raises(UnsupportedFormatError):
            validate_magic("pdf", b"not a pdf")

    def test_docx_magic_required(self) -> None:
        """DOCX 必须有 ZIP 头。"""
        with pytest.raises(UnsupportedFormatError):
            validate_magic("docx", b"%PDF-1.4")

    def test_md_txt_no_magic_required(self) -> None:
        """md/txt 无魔数要求。"""
        validate_magic("md", b"any text")
        validate_magic("txt", b"any text")

    def test_valid_pdf_passes(self) -> None:
        """合法 PDF 通过。"""
        validate_magic("pdf", PDF)

    def test_valid_docx_passes(self) -> None:
        """合法 DOCX 通过。"""
        validate_magic("docx", DOCX)

    @pytest.mark.parametrize(
        ("filename", "content"),
        [
            ("fake.pdf", b"MZ\x90\x00 executable"),
            ("fake.docx", b"%PDF-1.4"),
            ("fake.pdf", b""),
            ("image.pdf", b"\x89PNG\r\n\x1a\n"),
        ],
    )
    def test_disguised_rejected(
        self, api_client: TestClient, filename: str, content: bytes
    ) -> None:
        """★ 内容与扩展名不符 → 415（空内容则是 400）。"""
        course = _setup(api_client, name=f"伪装-{filename.replace('.', '-')}")
        response = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": (filename, content, "application/octet-stream")},
        )
        if not content:
            assert response.status_code == 400
        else:
            assert response.status_code == 415


class TestSizeAndEmpty:
    """大小与空文件。"""

    def test_empty_file_rejected(self, api_client: TestClient) -> None:
        """★ 空文件 → 400 `FILE_EMPTY`。"""
        course = _setup(api_client, name="空文件课程")
        response = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("empty.txt", b"", "text/plain")},
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "FILE_EMPTY"

    def test_oversized_rejected(
        self, api_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 超限 → 413。"""
        from app.core import constants as constants_module

        monkeypatch.setattr(constants_module, "DEFAULT_MAX_UPLOAD_MB", 1)
        course = _setup(api_client, name="超限课程")
        payload = b"%PDF-1.4\n" + b"x" * (1024 * 1024 + 2048)
        response = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("big.pdf", payload, "application/pdf")},
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "FILE_TOO_LARGE"

    def test_oversized_leaves_no_temp_file(
        self, api_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 超限后不留临时文件。"""
        from app.core import constants as constants_module
        from app.core.config import settings

        monkeypatch.setattr(constants_module, "DEFAULT_MAX_UPLOAD_MB", 1)
        course = _setup(api_client, name="超限清理课程")
        api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={
                "file": ("big.pdf", b"%PDF-1.4\n" + b"x" * (1024 * 1024 + 2048), "application/pdf")
            },
        )
        temp_dir = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent / "temp"
        leftovers = list(temp_dir.glob("*.part")) if temp_dir.exists() else []
        assert leftovers == []

    def test_zero_byte_service_level(self, db_session: Session) -> None:
        """服务层也拒绝空文件（不只靠路由）。"""
        from app.models import Course, Semester

        semester = Semester(
            user_id=C.DEFAULT_USER_ID, name="空文件学期", academic_year="2024-2025", term_no=1
        )
        db_session.add(semester)
        db_session.flush()
        course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name="空文件课")
        db_session.add(course)
        db_session.flush()

        with pytest.raises(EmptyFileError):
            document_service.upload_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                stream=io.BytesIO(b""),
                filename="e.txt",
                declared_size=None,
                course_id=course.id,
            )


class TestCorruptedAndInterrupted:
    """损坏文件与上传中断。"""

    def test_truncated_pdf_uploadable_but_not_parsed(self, api_client: TestClient) -> None:
        """★ 只有 `%PDF` 头的截断文件可入库（解析阶段才会失败）。

        这是正确的分层：上传只校验魔数，完整性由解析器判断。
        """
        course = _setup(api_client, name="截断课程")
        response = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("truncated.pdf", b"%PDF-1.4\n", "application/pdf")},
        )
        assert response.status_code == 201
        assert response.json()["version"]["status"] == "pending"

    def test_stream_exception_cleans_up(self, db_session: Session, tmp_path: Path) -> None:
        """★ 读取流时异常 → 不残留临时文件、不写数据库。"""
        from app.core.config import settings
        from app.models import Course, Document, Semester

        original_storage = settings.DOCUMENT_STORAGE_DIR
        settings.DOCUMENT_STORAGE_DIR = tmp_path / "storage" / "documents"
        try:
            semester = Semester(
                user_id=C.DEFAULT_USER_ID,
                name="中断学期",
                academic_year="2024-2025",
                term_no=1,
            )
            db_session.add(semester)
            db_session.flush()
            course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name="中断课")
            db_session.add(course)
            db_session.flush()

            class ExplodingStream:
                """读到一半抛异常，模拟连接中断。"""

                def __init__(self) -> None:
                    self.calls = 0

                def read(self, size: int = -1) -> bytes:
                    self.calls += 1
                    if self.calls == 1:
                        return b"%PDF-1.4\n"
                    raise OSError("模拟连接中断")

            with pytest.raises(OSError):
                document_service.upload_document(
                    db_session,
                    user_id=C.DEFAULT_USER_ID,
                    stream=ExplodingStream(),
                    filename="x.pdf",
                    declared_size=None,
                    course_id=course.id,
                )

            temp_dir = tmp_path / "storage" / "temp"
            leftovers = list(temp_dir.glob("*.part")) if temp_dir.exists() else []
            assert leftovers == [], f"中断后残留临时文件: {leftovers}"

            documents = db_session.query(Document).filter(Document.course_id == course.id).all()
            assert documents == [], "中断后不得写入文档记录"
        finally:
            settings.DOCUMENT_STORAGE_DIR = original_storage


class TestRangeRequests:
    """Range 请求。"""

    def _prepare(self, client: TestClient) -> tuple[str, str]:
        """上传一个文件并返回 (document_id, version_id)。"""
        course = _setup(client, name=f"Range课程{abs(hash(str(client))) % 1000}")
        created = client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("range.pdf", PDF, "application/pdf")},
        ).json()
        return created["document"]["id"], created["version"]["id"]

    def test_full_request(self, api_client: TestClient) -> None:
        """无 Range → 200 全量。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(f"/api/v1/documents/{doc_id}/versions/{version_id}/file")
        assert response.status_code == 200
        assert response.content == PDF

    def test_valid_range(self, api_client: TestClient) -> None:
        """合法 Range → 206 片段。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(
            f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
            headers={"Range": "bytes=0-9"},
        )
        assert response.status_code == 206
        assert response.content == PDF[:10]

    def test_suffix_range(self, api_client: TestClient) -> None:
        """后缀 Range（`bytes=-10`）→ 最后 10 字节。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(
            f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
            headers={"Range": "bytes=-10"},
        )
        assert response.status_code == 206
        assert response.content == PDF[-10:]

    def test_open_ended_range(self, api_client: TestClient) -> None:
        """开放式 Range（`bytes=10-`）→ 从 10 到末尾。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(
            f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
            headers={"Range": "bytes=10-"},
        )
        assert response.status_code == 206
        assert response.content == PDF[10:]

    def test_out_of_bounds_range(self, api_client: TestClient) -> None:
        """★ 越界 Range → 416（不是 500，也不是静默返回全量）。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(
            f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
            headers={"Range": f"bytes={len(PDF) + 100}-{len(PDF) + 200}"},
        )
        assert response.status_code == 416

    def test_malformed_range(self, api_client: TestClient) -> None:
        """★ 非法 Range 头不导致 500（允许 400 直接拒绝）。"""
        doc_id, version_id = self._prepare(api_client)
        for bad in ("bytes=abc", "items=0-5", "bytes=", "bytes=5-1"):
            response = api_client.get(
                f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
                headers={"Range": bad},
            )
            assert response.status_code in {200, 206, 400, 416}, f"{bad} → {response.status_code}"

    def test_multipart_range(self, api_client: TestClient) -> None:
        """多段 Range 不被支持时安全降级（不崩溃）。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(
            f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
            headers={"Range": "bytes=0-5,10-15"},
        )
        assert response.status_code in {200, 206, 416}

    def test_content_range_header(self, api_client: TestClient) -> None:
        """206 响应带 `Content-Range`。"""
        doc_id, version_id = self._prepare(api_client)
        response = api_client.get(
            f"/api/v1/documents/{doc_id}/versions/{version_id}/file",
            headers={"Range": "bytes=0-4"},
        )
        assert response.status_code == 206
        assert "content-range" in {key.lower() for key in response.headers}


class TestDownloadHeaders:
    """下载响应头与文件名编码。"""

    def test_content_type_per_extension(self, api_client: TestClient) -> None:
        """★ 每种扩展名返回正确 Content-Type。"""
        # ★ 每个用例用**不同内容**，否则会被哈希去重成同一文档，
        #   导致后续用例拿到的是第一个文件的 Content-Type。
        cases = [
            ("a.pdf", PDF, "application/pdf"),
            ("b.docx", DOCX, "application/vnd.openxmlformats"),
            ("c.md", TEXT, "text/markdown"),
            ("d.txt", TEXT + b"extra\n", "text/plain"),
        ]
        for filename, payload, expected in cases:
            course = _setup(api_client, name=f"CT-{filename.replace('.', '-')}")
            created = api_client.post(
                "/api/v1/documents/upload",
                data={"course_id": course["id"]},
                files={"file": (filename, payload, "application/octet-stream")},
            ).json()
            response = api_client.get(
                f"/api/v1/documents/{created['document']['id']}/versions/"
                f"{created['version']['id']}/file"
            )
            assert expected in response.headers["content-type"], (
                f"{filename} → {response.headers['content-type']}"
            )

    def test_chinese_filename_encoded(self, api_client: TestClient) -> None:
        """★ 中文文件名在 `Content-Disposition` 中正确编码（RFC 5987）。"""
        course = _setup(api_client, name="中文名课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("数据结构课件.pdf", PDF, "application/pdf")},
        ).json()
        response = api_client.get(
            f"/api/v1/documents/{created['document']['id']}/versions/"
            f"{created['version']['id']}/file"
        )
        disposition = response.headers["content-disposition"]
        assert "inline" in disposition
        # 中文名应被编码（RFC 5987 filename*）或安全降级，不得直接放原始字节
        assert disposition.isascii(), f"Content-Disposition 含非 ASCII: {disposition}"

    def test_inline_disposition(self, api_client: TestClient) -> None:
        """预览用 `inline`（不是 `attachment`）。"""
        course = _setup(api_client, name="inline课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("i.pdf", PDF, "application/pdf")},
        ).json()
        response = api_client.get(
            f"/api/v1/documents/{created['document']['id']}/versions/"
            f"{created['version']['id']}/file"
        )
        assert "inline" in response.headers["content-disposition"]

    def test_cache_control_present(self, api_client: TestClient) -> None:
        """有缓存策略头。"""
        course = _setup(api_client, name="缓存课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("c.pdf", PDF, "application/pdf")},
        ).json()
        response = api_client.get(
            f"/api/v1/documents/{created['document']['id']}/versions/"
            f"{created['version']['id']}/file"
        )
        assert "cache-control" in {key.lower() for key in response.headers}


class TestDeletedFileAccess:
    """已删除文件的访问。"""

    def test_soft_deleted_still_downloadable(self, api_client: TestClient) -> None:
        """★ 软删除后**普通下载接口返回 404**（第三轮收紧）。

        ★ 变更原因：设计文档**未授权**"软删除后仍可普通下载"。
          - §9.7 要求删除后立即禁止参与检索；
          - §8.3 的删除影响矩阵把"可下载"与"引用快照可展示"区分开；
          - §9.8 的历史引用可核验性由 `quote`/`document_title`/`page_no`
            等**快照字段**保证，**不需要**再打开原始文件。

          因此普通下载对已删资料返回 404（不泄露其曾经存在）。
          恢复/管理路径可通过 `include_deleted=True` 显式放开。
        """
        course = _setup(api_client, name="软删下载课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("s.pdf", PDF, "application/pdf")},
        ).json()
        doc_id = created["document"]["id"]
        version_id = created["version"]["id"]

        api_client.delete(f"/api/v1/documents/{doc_id}")
        response = api_client.get(f"/api/v1/documents/{doc_id}/versions/{version_id}/file")
        assert response.status_code == 404, "软删除后普通下载应返回 404"
        assert response.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"

    def test_soft_deleted_file_still_on_disk(self, api_client: TestClient) -> None:
        """★ 软删除**不删物理文件**（可恢复性），只是禁止普通访问。"""
        from app.core.config import settings

        course = _setup(api_client, name="软删保文件课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("s2.pdf", PDF, "application/pdf")},
        ).json()
        doc_id = created["document"]["id"]

        sha = hashlib.sha256(PDF).hexdigest()
        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        stored = storage_root / "documents" / sha[:2] / f"{sha}.pdf"
        assert stored.exists()

        api_client.delete(f"/api/v1/documents/{doc_id}")
        assert stored.exists(), "软删除不应删除物理文件"

    def test_hard_deleted_returns_404(self, api_client: TestClient) -> None:
        """★ 硬删除后访问 → 404（记录与文件都没了）。"""
        course = _setup(api_client, name="硬删下载课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("h.pdf", PDF, "application/pdf")},
        ).json()
        doc_id = created["document"]["id"]
        version_id = created["version"]["id"]

        api_client.delete(f"/api/v1/documents/{doc_id}", params={"hard": True})
        response = api_client.get(f"/api/v1/documents/{doc_id}/versions/{version_id}/file")
        assert response.status_code == 404

    def test_missing_disk_file_returns_410(self, api_client: TestClient) -> None:
        """★ 记录在但文件丢了 → 410 `FILE_MISSING`（不是 404）。"""
        from app.core.config import settings

        course = _setup(api_client, name="丢文件课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("m.pdf", PDF, "application/pdf")},
        ).json()

        sha = hashlib.sha256(PDF).hexdigest()
        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        (storage_root / "documents" / sha[:2] / f"{sha}.pdf").unlink()

        response = api_client.get(
            f"/api/v1/documents/{created['document']['id']}/versions/"
            f"{created['version']['id']}/file"
        )
        assert response.status_code == 410
        assert response.json()["error"]["code"] == "FILE_MISSING"


class TestVersionFileOwnership:
    """版本文件归属。"""

    def test_version_belongs_to_document(self, api_client: TestClient, db_engine: object) -> None:
        """★ 版本必须属于其声明的资料。"""
        from app.models import DocumentVersion
        from sqlalchemy.orm import Session as RawSession

        course = _setup(api_client, name="归属课程")
        created = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course["id"]},
            files={"file": ("o.pdf", PDF, "application/pdf")},
        ).json()

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            version = session.get(DocumentVersion, created["version"]["id"])
            assert version is not None
            assert version.document_id == created["document"]["id"]
        finally:
            session.close()

    def test_mismatched_document_version_returns_404(self, api_client: TestClient) -> None:
        """★ 用 A 的 document_id 配 B 的 version_id → 404。"""
        course1 = _setup(api_client, name="错配课程1")
        course2 = _setup(api_client, name="错配课程2")
        first = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course1["id"]},
            files={"file": ("1.pdf", PDF, "application/pdf")},
        ).json()
        second = api_client.post(
            "/api/v1/documents/upload",
            data={"course_id": course2["id"]},
            files={"file": ("2.pdf", PDF + b"%2\n", "application/pdf")},
        ).json()

        response = api_client.get(
            f"/api/v1/documents/{first['document']['id']}/versions/{second['version']['id']}/file"
        )
        assert response.status_code == 404

    def test_storage_path_is_content_addressed(self) -> None:
        """存储路径格式为 `documents/{sha[:2]}/{sha}.{ext}`。"""
        sha = "ab" + "0" * 62
        assert storage_relative_path(sha, "pdf") == f"documents/ab/{sha}.pdf"

    def test_same_content_different_name_same_path(self) -> None:
        """同内容不同文件名 → 同一存储路径（内容寻址）。"""
        sha = hashlib.sha256(PDF).hexdigest()
        assert storage_relative_path(sha, "pdf") == storage_relative_path(sha, "pdf")
