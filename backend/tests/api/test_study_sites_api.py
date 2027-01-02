"""学习网页 API 集成测试（TestClient + 临时 SQLite；离线 LLM 替身，无真实调用）。"""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from app.api.v1 import study_sites as study_sites_api
from app.core.budget import BudgetExceededError, UpstreamCallError
from app.core.config import settings
from app.models import Chunk, Document, DocumentVersion, StudySite
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.unit.study_site_helpers import (
    STUDY_MD,
    StudySiteLLM,
    build_valid_package,
    create_course,
    seed_ready_document,
)

pytestmark = pytest.mark.api


def _zip_names(raw: bytes) -> set[str]:
    with zipfile.ZipFile(BytesIO(raw)) as zf:
        return set(zf.namelist())


def _count(db_engine: object, model: type, *conditions: object) -> int:
    with Session(bind=db_engine) as session:  # type: ignore[arg-type]
        statement = select(func.count()).select_from(model)
        for condition in conditions:
            statement = statement.where(condition)  # type: ignore[arg-type]
        return int(session.scalar(statement) or 0)


class TestStudySiteGenerationFlow:
    def test_generate_open_cache_export_import_idempotent_zero_llm(
        self,
        api_client,
        db_engine: object,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        fake = StudySiteLLM()
        monkeypatch.setattr(study_sites_api, "_client", lambda: fake)
        seeded = seed_ready_document(db_engine, tmp_path, title="未定式与洛必达法则")
        doc_id = seeded["document_id"]

        # 1) 首次生成：1 次模型调用，资料列表 / 详情带出学习网页摘要。
        response = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["cache_hit"] is False and body["llm_calls"] == 1
        site_id = body["site"]["id"]
        assert body["site"]["origin"] == "generated"
        assert body["site"]["source_sha256"] == seeded["sha256"]
        assert body["site"]["question_count"] == 2
        assert body["site"]["knowledge_count"] >= 3
        assert fake.calls == 1

        listed = api_client.get(
            "/api/v1/documents", params={"course_id": seeded["course_id"]}
        ).json()["items"]
        assert listed[0]["study_site"]["id"] == site_id
        detail = api_client.get(f"/api/v1/documents/{doc_id}").json()
        assert detail["study_site"]["id"] == site_id
        assert api_client.get(f"/api/v1/documents/{doc_id}/study-site").json()["id"] == site_id
        assert api_client.get(f"/api/v1/study-sites/{site_id}").json()["id"] == site_id

        # 2) 打开自包含页面：固定模板、答案默认折叠、AI 提示、来源锚点与无外链资源。
        page = api_client.get(f"/api/v1/study-sites/{site_id}/page")
        assert page.status_code == 200
        html = page.text
        assert "AI 生成，请自行核对原文" in html
        assert html.count('<details class="exam-answer">') == 2
        assert '<details class="exam-answer" open' not in html
        assert (
            html.index('id="block-1-2"') < html.index('id="exam-1"') < html.index('id="chapter-2"')
        )
        assert html.index('id="block-2-1"') < html.index('id="exam-2"')
        assert "data:font/woff2;base64," in html
        assert "url(fonts/" not in html
        assert "<script src=" not in html and "<link" not in html
        assert "Content-Security-Policy" in page.headers
        assert fake.calls == 1

        # 3) 导出 ZIP：含 manifest / site.json / index.html（本例无图片），0 次模型调用。
        exported = api_client.get(f"/api/v1/study-sites/{site_id}/export")
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("application/zip")
        assert "attachment" in exported.headers["content-disposition"]
        package = exported.content
        names = _zip_names(package)
        assert {"manifest.json", "site.json", "index.html"} <= names
        with zipfile.ZipFile(BytesIO(package)) as zf:
            manifest = json.loads(zf.read("manifest.json"))
            site_json = json.loads(zf.read("site.json"))
            assert manifest["source_sha256"] == seeded["sha256"]
            assert manifest["pipeline_version"] == "study-site-v1"
            assert site_json["meta"]["source_sha256"] == seeded["sha256"]
            assert not any(
                ".env" in name or "DEEPSEEK" in zf.read(name).decode("utf-8", "ignore")
                for name in names
            )
        assert fake.calls == 1

        # 4) 再次生成命中缓存：0 次模型调用；再次导入同一个包也幂等返回已有页面。
        again = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert again.status_code == 200
        assert again.json()["cache_hit"] is True
        assert again.json()["llm_calls"] == 0
        assert again.json()["site"]["id"] == site_id
        assert fake.calls == 1

        import_course = create_course(db_engine, name="导入课程A")
        before_docs = _count(db_engine, Document)
        reuse = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": import_course},
            files={"file": ("分享学习包.zip", package, "application/zip")},
        )
        assert reuse.status_code == 200, reuse.text
        reused = reuse.json()
        assert reused["duplicate"] is True and reused["llm_calls"] == 0
        assert reused["site"]["id"] == site_id
        assert _count(db_engine, Document) == before_docs
        assert fake.calls == 1

        # 5) 模拟删除本地生成缓存（学习网页行）及原资料后，从 ZIP 导入：
        #    页面重新出现、可打开，且模型调用计数保持为 1（本次导入 0 次）。
        with Session(bind=db_engine) as session:  # type: ignore[arg-type]
            # 先解除 documents.current_version_id 循环外键，再删资料及其版本/缓存。
            session.execute(
                Document.__table__.update()
                .where(Document.id == doc_id)
                .values(current_version_id=None)
            )
            session.execute(StudySite.__table__.delete())
            session.execute(
                DocumentVersion.__table__.delete().where(DocumentVersion.document_id == doc_id)
            )
            session.execute(Document.__table__.delete().where(Document.id == doc_id))
            session.commit()
        assert _count(db_engine, StudySite) == 0
        assert fake.calls == 1

        imported = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": import_course},
            files={"file": ("分享学习包.zip", package, "application/zip")},
        )
        assert imported.status_code == 201, imported.text
        data = imported.json()
        assert data["duplicate"] is False and data["llm_calls"] == 0 and data["cache_hit"] is False
        new_site_id = data["site"]["id"]
        imported_doc_id = data["site"]["document_id"]
        assert data["site"]["origin"] == "imported"
        assert new_site_id != site_id
        assert fake.calls == 1

        # 占位资料是明确的“导入学习网页”记录：没有版本、没有 chunks，不是可检索的原文资料。
        with Session(bind=db_engine) as session:  # type: ignore[arg-type]
            placeholder = session.get(Document, imported_doc_id)
            assert placeholder is not None
            assert placeholder.version_count == 0 and placeholder.current_version_id is None
            assert placeholder.doc_type == "other"
            assert "导入的学习网页" in (placeholder.description or "")
            version_count = session.scalar(
                select(func.count())
                .select_from(DocumentVersion)
                .where(DocumentVersion.document_id == imported_doc_id)
            )
            chunk_count = session.scalar(
                select(func.count())
                .select_from(Chunk)
                .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
                .where(DocumentVersion.document_id == imported_doc_id)
            )
            assert version_count == 0 and chunk_count == 0

        imported_list = api_client.get(
            "/api/v1/documents", params={"course_id": import_course}
        ).json()
        assert imported_list["total"] == 1
        card = imported_list["items"][0]
        assert card["id"] == imported_doc_id
        assert card["current_version"] is None and card["version_count"] == 0
        assert card["study_site"]["id"] == new_site_id
        imported_detail = api_client.get(f"/api/v1/documents/{imported_doc_id}").json()
        assert imported_detail["versions"] == [] and imported_detail["current_version"] is None
        assert imported_detail["study_site"]["id"] == new_site_id

        imported_page = api_client.get(f"/api/v1/study-sites/{new_site_id}/page")
        assert imported_page.status_code == 200
        assert "AI 生成，请自行核对原文" in imported_page.text
        assert imported_page.text.count('<details class="exam-answer">') == 2
        assert "把这段意思换成自己的话" in imported_page.text
        assert fake.calls == 1

        # 重复导入同一个包：幂等，不重复创建，仍为 0 次模型调用。
        repeat = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": import_course},
            files={"file": ("分享学习包.zip", package, "application/zip")},
        )
        assert repeat.status_code == 200
        assert repeat.json()["duplicate"] is True
        assert repeat.json()["cache_hit"] is True
        assert repeat.json()["llm_calls"] == 0
        assert repeat.json()["site"]["id"] == new_site_id
        assert _count(db_engine, Document, Document.course_id == import_course) == 1
        assert _count(db_engine, StudySite) == 1
        assert fake.calls == 1

        # 导入占位资料没有原始文档：显式重新生成被拒绝且保留原页面。
        regen = api_client.post(f"/api/v1/study-sites/{new_site_id}/regenerate")
        assert regen.status_code == 409
        assert regen.json()["error"]["code"] == "STUDY_SITE_NOT_READY"
        assert "没有原始文档" in regen.json()["error"]["message"]
        assert fake.calls == 1
        assert api_client.get(f"/api/v1/study-sites/{new_site_id}/page").status_code == 200

    def test_forced_regeneration_failure_keeps_previous_page(
        self,
        api_client,
        db_engine: object,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        fake = StudySiteLLM()
        monkeypatch.setattr(study_sites_api, "_client", lambda: fake)
        seeded = seed_ready_document(db_engine, tmp_path)
        doc_id = seeded["document_id"]
        first = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert first.status_code == 200
        site_id = first.json()["site"]["id"]
        before_html = api_client.get(f"/api/v1/study-sites/{site_id}/page").text
        assert fake.calls == 1

        fake.error = UpstreamCallError("上游暂时失败")
        failed = api_client.post(f"/api/v1/documents/{doc_id}/study-site", json={"force": True})
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "STUDY_SITE_GENERATION_FAILED"
        assert fake.calls == 2
        after_html = api_client.get(f"/api/v1/study-sites/{site_id}/page").text
        assert after_html == before_html
        assert api_client.get(f"/api/v1/documents/{doc_id}/study-site").json()["id"] == site_id

        fake.error = None
        forced = api_client.post(f"/api/v1/documents/{doc_id}/study-site", json={"force": True})
        assert forced.status_code == 200
        assert forced.json()["cache_hit"] is False and forced.json()["llm_calls"] == 1
        assert forced.json()["site"]["id"] == site_id
        assert fake.calls == 3
        cached = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert cached.json()["cache_hit"] is True and cached.json()["llm_calls"] == 0
        assert fake.calls == 3

    def test_auth_gate_and_budget_fail_without_partial_page(
        self,
        api_client,
        db_engine: object,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        seeded = seed_ready_document(db_engine, tmp_path)
        doc_id = seeded["document_id"]
        monkeypatch.setattr(study_sites_api, "_client", lambda: None)
        gated = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert gated.status_code == 503
        assert gated.json()["error"]["code"] == "LLM_UNAVAILABLE"
        assert "XUEMAI_ALLOW_PAID_VERIFICATION" in gated.json()["error"]["message"]
        assert _count(db_engine, StudySite) == 0
        listed = api_client.get("/api/v1/documents").json()["items"][0]
        assert listed["study_site"] is None

        fake = StudySiteLLM(error=BudgetExceededError("预算已耗尽"))
        monkeypatch.setattr(study_sites_api, "_client", lambda: fake)
        limited = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "STUDY_SITE_BUDGET_EXCEEDED"
        assert "预算" in limited.json()["error"]["message"]
        assert _count(db_engine, StudySite) == 0
        assert fake.calls == 1

    def test_pipeline_version_change_regenerates_and_updates_cache(
        self,
        api_client,
        db_engine: object,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        fake = StudySiteLLM()
        monkeypatch.setattr(study_sites_api, "_client", lambda: fake)
        seeded = seed_ready_document(db_engine, tmp_path, title="版本变化测试资料")
        doc_id = seeded["document_id"]
        first = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert first.status_code == 200
        site_id = first.json()["site"]["id"]
        assert first.json()["site"]["pipeline_version"] == "study-site-v1"
        assert fake.calls == 1

        # 流水线/提示词版本变化：缓存失效，整页重生成并更新同一缓存行。
        monkeypatch.setattr(settings, "STUDY_SITE_PIPELINE_VERSION", "study-site-v2")
        changed = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert changed.status_code == 200, changed.text
        assert changed.json()["cache_hit"] is False
        assert changed.json()["llm_calls"] == 1
        assert changed.json()["site"]["id"] == site_id
        assert changed.json()["site"]["pipeline_version"] == "study-site-v2"
        assert fake.calls == 2
        assert _count(db_engine, StudySite) == 1

        cached = api_client.post(f"/api/v1/documents/{doc_id}/study-site")
        assert cached.status_code == 200
        assert cached.json()["cache_hit"] is True and cached.json()["llm_calls"] == 0
        assert fake.calls == 2

    def test_not_ready_scan_and_empty_sources_rejected_without_llm(
        self,
        api_client,
        db_engine: object,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        fake = StudySiteLLM()
        monkeypatch.setattr(study_sites_api, "_client", lambda: fake)
        pending = seed_ready_document(
            db_engine,
            tmp_path,
            content=(STUDY_MD + "\n<!-- pending -->\n").encode("utf-8"),
            status="chunking",
            title="排队中资料",
        )
        response = api_client.post(f"/api/v1/documents/{pending['document_id']}/study-site")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "STUDY_SITE_NOT_READY"

        scanned = seed_ready_document(
            db_engine,
            tmp_path,
            content=(STUDY_MD + "\n<!-- scanned -->\n").encode("utf-8"),
            status="failed",
            error_message="该 PDF 无文本层，疑似扫描件（暂不支持 OCR）",
            title="扫描件资料",
        )
        response = api_client.post(f"/api/v1/documents/{scanned['document_id']}/study-site")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "STUDY_SITE_SOURCE_EMPTY"
        assert "OCR" in response.json()["error"]["message"]

        empty = seed_ready_document(
            db_engine,
            tmp_path,
            content=b"   \n\t",
            file_ext="txt",
            file_name="empty.txt",
            title="空资料",
        )
        response = api_client.post(f"/api/v1/documents/{empty['document_id']}/study-site")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "STUDY_SITE_SOURCE_EMPTY"
        assert _count(db_engine, StudySite) == 0
        assert fake.calls == 0
        for seeded in (pending, scanned, empty):
            item = api_client.get(f"/api/v1/documents/{seeded['document_id']}").json()
            assert item["study_site"] is None


class TestStudySiteImportSecurity:
    @pytest.mark.parametrize(
        ("filename", "payload", "expected_code", "message_part"),
        [
            ("note.txt", b"not a zip", "STUDY_PACKAGE_INVALID", "ZIP"),
            ("broken.zip", b"PK\x03\x04broken", "STUDY_PACKAGE_INVALID", "损坏"),
            ("plain.zip", b"this is plain text", "STUDY_PACKAGE_INVALID", "ZIP"),
            ("empty.zip", b"", "STUDY_PACKAGE_INVALID", "空"),
        ],
    )
    def test_broken_or_non_zip_rejected_with_chinese_message(
        self,
        api_client,
        db_engine: object,
        monkeypatch: pytest.MonkeyPatch,
        filename: str,
        payload: bytes,
        expected_code: str,
        message_part: str,
    ) -> None:
        monkeypatch.setattr(
            study_sites_api,
            "_client",
            lambda: pytest.fail("导入学习包不得调用模型"),
        )
        course_id = create_course(db_engine)
        before = _count(db_engine, Document)
        response = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": course_id},
            files={"file": (filename, payload, "application/zip")},
        )
        assert response.status_code in {413, 422}
        error = response.json()["error"]
        assert error["code"] == expected_code
        assert message_part in error["message"]
        assert any("\u4e00" <= char <= "\u9fff" for char in error["message"])
        assert _count(db_engine, Document) == before
        assert _count(db_engine, StudySite) == 0

    def test_missing_manifest_traversal_and_unknown_version_rejected(
        self,
        api_client,
        db_engine: object,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(study_sites_api, "_client", lambda: pytest.fail("导入不得调用模型"))
        course_id = create_course(db_engine)
        valid = build_valid_package()
        before = _count(db_engine, Document)

        buffer = BytesIO()
        with zipfile.ZipFile(BytesIO(valid)) as source, zipfile.ZipFile(buffer, "w") as target:
            for info in source.infolist():
                if info.filename != "manifest.json":
                    target.writestr(info, source.read(info))
        missing_manifest = buffer.getvalue()

        traversal_buffer = BytesIO(valid)
        with zipfile.ZipFile(traversal_buffer, "a") as zf:
            zf.writestr("../escape.txt", b"evil")
        traversal = traversal_buffer.getvalue()

        version_buffer = BytesIO()
        with (
            zipfile.ZipFile(BytesIO(valid)) as source,
            zipfile.ZipFile(version_buffer, "w") as target,
        ):
            for info in source.infolist():
                data = source.read(info)
                if info.filename == "manifest.json":
                    payload = json.loads(data)
                    payload["schema_version"] = 99
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                target.writestr(info, data)
        unknown_version = version_buffer.getvalue()

        cases = [
            (missing_manifest, "STUDY_PACKAGE_INVALID", "manifest.json"),
            (traversal, "STUDY_PACKAGE_UNSAFE", "不安全"),
            (unknown_version, "STUDY_PACKAGE_UNSUPPORTED", "版本"),
        ]
        for raw, code, part in cases:
            response = api_client.post(
                "/api/v1/study-sites/import",
                data={"course_id": course_id},
                files={"file": ("package.zip", raw, "application/zip")},
            )
            assert response.status_code == 422, response.text
            error = response.json()["error"]
            assert error["code"] == code
            assert part in error["message"]
        assert _count(db_engine, Document) == before
        assert _count(db_engine, StudySite) == 0

    def test_oversize_and_unknown_course_rejected(
        self,
        api_client,
        db_engine: object,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        valid = build_valid_package()
        course_id = create_course(db_engine)
        monkeypatch.setattr(settings, "STUDY_SITE_MAX_ZIP_MB", 0)
        too_large = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": course_id},
            files={"file": ("package.zip", valid, "application/zip")},
        )
        assert too_large.status_code == 413
        assert too_large.json()["error"]["code"] == "STUDY_PACKAGE_TOO_LARGE"
        monkeypatch.setattr(settings, "STUDY_SITE_MAX_ZIP_MB", 50)
        wrong_course = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": "not-my-course"},
            files={"file": ("package.zip", valid, "application/zip")},
        )
        assert wrong_course.status_code == 404
        assert wrong_course.json()["error"]["code"] == "COURSE_NOT_FOUND"
        assert _count(db_engine, StudySite) == 0

    def test_imported_package_html_is_rebuilt_by_fixed_template(
        self,
        api_client,
        db_engine: object,
    ) -> None:
        course_id = create_course(db_engine)
        valid = build_valid_package(with_image=True)
        buffer = BytesIO()
        with zipfile.ZipFile(BytesIO(valid)) as source, zipfile.ZipFile(buffer, "w") as target:
            manifest = None
            files: dict[str, bytes] = {}
            for info in source.infolist():
                data = source.read(info)
                if info.filename == "index.html":
                    data = b"<html><body><script>window.PWNED=1</script>EVIL_INDEX</body></html>"
                files[info.filename] = data
            import hashlib

            manifest = json.loads(files["manifest.json"])
            for row in manifest["files"]:
                if row["path"] == "index.html":
                    row["bytes"] = len(files["index.html"])
                    row["sha256"] = hashlib.sha256(files["index.html"]).hexdigest()
            files["manifest.json"] = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
            for name, data in files.items():
                target.writestr(name, data)
        response = api_client.post(
            "/api/v1/study-sites/import",
            data={"course_id": course_id},
            files={"file": ("tampered-index.zip", buffer.getvalue(), "application/zip")},
        )
        assert response.status_code == 201, response.text
        site_id = response.json()["site"]["id"]
        assert response.json()["site"]["asset_count"] == 1
        page = api_client.get(f"/api/v1/study-sites/{site_id}/page").text
        assert "EVIL_INDEX" not in page and "window.PWNED" not in page
        assert "AI 生成，请自行核对原文" in page
        assert 'src="data:image/png;base64,' in page
        # 导入包的 index.html 不被当作可信页面；导出时重新渲染出的 index.html 也不含恶意内容。
        exported = api_client.get(f"/api/v1/study-sites/{site_id}/export").content
        with zipfile.ZipFile(BytesIO(exported)) as zf:
            assert "EVIL_INDEX" not in zf.read("index.html").decode("utf-8")
            assert "assets/img-01.png" in zf.namelist()
            manifest = json.loads(zf.read("manifest.json"))
            assert {row["path"] for row in manifest["files"]} == set(zf.namelist()) - {
                "manifest.json"
            }
