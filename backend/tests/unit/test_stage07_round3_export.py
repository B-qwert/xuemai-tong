"""Round-3 read-only runtime chunk-map export contract tests."""

from __future__ import annotations

import hashlib

import pytest
from app.core import constants as C
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.services.runtime_chunk_export import (
    CONTRACT_NAME,
    CONTRACT_NAME_V3,
    build_runtime_chunk_map,
    build_runtime_chunk_map_v3,
)
from app.utils.ids import make_chunk_id


def _seed_export_doc(
    db_session,
    *,
    user_id: str = C.DEFAULT_USER_ID,
    suffix: str = "r3export",
    ready: bool = True,
):
    sem = Semester(
        user_id=user_id,
        name=f"导出学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
        start_date="2024-09-01",
    )
    db_session.add(sem)
    db_session.flush()
    course = Course(user_id=user_id, semester_id=sem.id, name=f"导出课程-{suffix}", sort_order=1)
    db_session.add(course)
    db_session.flush()
    doc = Document(
        user_id=user_id,
        course_id=course.id,
        title=f"导出资料-{suffix}",
        doc_type="note",
        version_count=1,
    )
    db_session.add(doc)
    db_session.flush()
    content = "这是用于导出契约验证的完整真实子块文本：段落范围、页码与章节均来自数据库。"
    data = content.encode()
    version = DocumentVersion(
        user_id=user_id,
        document_id=doc.id,
        version_no=1,
        file_name=f"{suffix}.md",
        file_path=f"documents/{suffix}/{suffix}.md",
        file_ext="md",
        file_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        status=C.DocumentStatus.READY.value if ready else C.DocumentStatus.CHUNKING.value,
        page_count=4,
        chunk_count=1,
        parent_chunk_count=1,
        char_count=len(content),
    )
    db_session.add(version)
    db_session.flush()
    doc.current_version_id = version.id
    parent_id = make_chunk_id(version.id, 0, "parent")
    child_id = make_chunk_id(version.id, 1, "child")
    db_session.add_all(
        [
            Chunk(
                id=parent_id,
                user_id=user_id,
                version_id=version.id,
                chunk_index=0,
                chunk_type="parent",
                content="父块：" + content,
                char_count=len(content) + 3,
                content_hash=hashlib.sha256(("父块：" + content).encode()).hexdigest(),
                page_start=2,
                page_end=3,
                para_start=1,
                para_end=4,
                section_path="第2章 > 2.1",
                char_offset_start=0,
                char_offset_end=len(content),
            ),
            Chunk(
                id=child_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=1,
                chunk_type="child",
                content=content,
                char_count=len(content),
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
                page_start=2,
                page_end=2,
                para_start=2,
                para_end=3,
                section_path="第2章 > 2.1",
                char_offset_start=0,
                char_offset_end=len(content),
            ),
        ]
    )
    db_session.commit()
    return {
        "semester_id": sem.id,
        "course_id": course.id,
        "doc_id": doc.id,
        "version_id": version.id,
        "parent_id": parent_id,
        "child_id": child_id,
        "content": content,
        "sha256": version.sha256,
    }


def test_runtime_chunk_map_exports_full_ids_parent_child_ranges_and_ready_scope(db_session):
    ids = _seed_export_doc(db_session)
    exported = build_runtime_chunk_map(
        db_session, user_id=C.DEFAULT_USER_ID, document_ids=[ids["doc_id"]]
    )
    assert exported["contract"] == CONTRACT_NAME == "stage07-runtime-chunk-map-v2"
    assert exported["user_id"] == C.DEFAULT_USER_ID
    assert exported["scope"] == {
        "user_scoped": True,
        "only_current_ready": True,
        "document_ids": [ids["doc_id"]],
    }
    assert exported["stats"] == {
        "documents": 1,
        "versions": 1,
        "chunks": 2,
        "parents": 1,
        "children": 1,
    }
    parent, child = exported["chunks"]
    assert parent["chunk_type"] == "parent" and parent["parent_chunk_id"] is None
    assert child["chunk_type"] == "child"
    assert [parent["chunk_id"], child["chunk_id"]] == [ids["parent_id"], ids["child_id"]]
    assert child["parent_chunk_id"] == parent["chunk_id"]
    for row in (parent, child):
        assert row["logical_doc_id"] == row["doc_id"] == row["document_id"] == ids["doc_id"]
        assert row["file_id"] == row["version_id"] == ids["version_id"]
        assert row["file_sha256"] == row["sha256"] == ids["sha256"]
        assert row["chunk_id"] == make_chunk_id(
            ids["version_id"], row["chunk_index"], row["chunk_type"]
        )
        assert row["semester_id"] == ids["semester_id"] and row["semester_name"]
        assert row["course_id"] == ids["course_id"] and row["course_name"]
        assert row["document_title"] and row["version_status"] == "ready"
        assert row["is_ready"] is True and row["is_current"] is True
        assert row["user_id"] == C.DEFAULT_USER_ID
        assert row["page_start"] == 2 and row["page_end"] in {2, 3}
        assert row["para_start"] in {1, 2} and row["para_end"] in {3, 4}
        assert row["section_path"] == "第2章 > 2.1"
        assert row["char_offset_start"] == 0 and row["char_offset_end"] == len(ids["content"])
        assert row["content_hash"] == hashlib.sha256(row["content"].encode()).hexdigest()
    assert child["content"] == ids["content"]
    assert "…" not in ids["child_id"] and len(ids["doc_id"]) == 36
    # No filesystem path leaks; this contract returns database/runtime metadata.
    assert "file_path" not in json_keys(exported)


def json_keys(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from json_keys(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from json_keys(value)


def test_runtime_chunk_map_is_user_scoped_and_excludes_not_ready_or_deleted(
    db_session, second_user
):
    mine = _seed_export_doc(db_session)
    theirs = _seed_export_doc(db_session, user_id=second_user.id, suffix="other")
    exported = build_runtime_chunk_map(db_session, user_id=C.DEFAULT_USER_ID)
    assert {row["user_id"] for row in exported["chunks"]} == {C.DEFAULT_USER_ID}
    assert {row["document_id"] for row in exported["chunks"]} == {mine["doc_id"]}
    assert theirs["doc_id"] not in {row["document_id"] for row in exported["chunks"]}
    assert (
        build_runtime_chunk_map(
            db_session, user_id=C.DEFAULT_USER_ID, document_ids=[theirs["doc_id"]]
        )["chunks"]
        == []
    )
    assert (
        build_runtime_chunk_map(db_session, user_id=C.DEFAULT_USER_ID, document_ids=[])["chunks"]
        == []
    )

    version = db_session.get(DocumentVersion, mine["version_id"])
    assert version is not None
    version.status = C.DocumentStatus.CHUNKING.value
    db_session.commit()
    assert build_runtime_chunk_map(db_session, user_id=C.DEFAULT_USER_ID)["chunks"] == []
    version.status = C.DocumentStatus.READY.value
    doc = db_session.get(Document, mine["doc_id"])
    assert doc is not None
    doc.deleted_at = "2026-12-22T00:00:00Z"
    db_session.commit()
    assert build_runtime_chunk_map(db_session, user_id=C.DEFAULT_USER_ID)["chunks"] == []


def test_runtime_chunk_map_exports_only_current_version(db_session):
    ids = _seed_export_doc(db_session)
    doc = db_session.get(Document, ids["doc_id"])
    original = db_session.get(DocumentVersion, ids["version_id"])
    assert doc is not None and original is not None
    old_version_id = original.id
    newer = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=doc.id,
        version_no=2,
        file_name="newer.md",
        file_path="documents/r3export/newer.md",
        file_ext="md",
        file_size=1,
        sha256="a" * 64,
        status=C.DocumentStatus.READY.value,
        chunk_count=0,
        parent_chunk_count=0,
    )
    db_session.add(newer)
    db_session.flush()
    doc.current_version_id = newer.id
    doc.version_count = 2
    db_session.commit()
    exported = build_runtime_chunk_map(db_session, user_id=C.DEFAULT_USER_ID)
    assert exported["chunks"] == []
    assert old_version_id not in {row["version_id"] for row in exported["chunks"]}


def _v3_inventory(ids, *, file_id="D01", logical="L-TEST-RUNTIME-01", suffix="r3export"):
    return [
        {
            "file_id": file_id,
            "logical_doc_id": logical,
            "file_sha256": ids["sha256"],
            "file_name": f"{suffix}.md",
        }
    ]


def test_runtime_chunk_map_v3_nests_real_documents_and_full_ids(db_session):
    ids = _seed_export_doc(db_session)
    exported = build_runtime_chunk_map_v3(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        inventory_documents=_v3_inventory(ids),
        version_files={ids["version_id"]: "D01"},
        dataset_version="v3-candidate",
        git_sha="a" * 40,
        index_build_id="isolated-build-001",
    )
    assert exported["schema_version"] == CONTRACT_NAME_V3 == "stage07-runtime-chunk-map-v3"
    assert exported["provenance"] == "real_runtime"
    assert exported["dataset_version"] == "v3-candidate"
    assert exported["git_sha"] == "a" * 40
    assert exported["index_build_id"] == "isolated-build-001"
    assert exported["stats"]["documents"] == 1 and exported["stats"]["chunks"] == 2
    document = exported["documents"][0]
    assert document["file_id"] == "D01"
    assert document["logical_doc_id"] == "L-TEST-RUNTIME-01"
    assert document["file_sha256"] == ids["sha256"]
    assert document["version_id"] == ids["version_id"]
    assert document["version_status"] == "ready" and document["is_current"] is True
    assert document["document_id"] == ids["doc_id"]
    assert [chunk["chunk_type"] for chunk in document["chunks"]] == ["parent", "child"]
    child = document["chunks"][1]
    assert child["chunk_id"] == ids["child_id"] and child["version_id"] == ids["version_id"]
    assert child["parent_chunk_id"] == ids["parent_id"]
    assert child["content"] == ids["content"]
    assert child["para_start"] == 2 and child["para_end"] == 3
    assert child["page_start"] == 2 and child["page_end"] == 2
    assert child["section"] == document["chunks"][0]["section"] == "第2章 > 2.1"
    assert len(child["chunk_id"]) == 36 + len("_00001_child")


def test_runtime_chunk_map_v3_rejects_sha_filename_and_incomplete_bindings(db_session):
    ids = _seed_export_doc(db_session)
    kwargs = {
        "user_id": C.DEFAULT_USER_ID,
        "version_files": {ids["version_id"]: "D01"},
        "dataset_version": "v3-candidate",
        "git_sha": "b" * 40,
        "index_build_id": "isolated-build-002",
    }
    wrong_sha = _v3_inventory(ids)
    wrong_sha[0]["file_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="file_sha256 mismatch"):
        build_runtime_chunk_map_v3(db_session, inventory_documents=wrong_sha, **kwargs)
    wrong_name = _v3_inventory(ids)
    wrong_name[0]["file_name"] = "another.md"
    with pytest.raises(ValueError, match="file_name mismatch"):
        build_runtime_chunk_map_v3(db_session, inventory_documents=wrong_name, **kwargs)
    missing = [
        *_v3_inventory(ids),
        {**_v3_inventory(ids)[0], "file_id": "D02", "logical_doc_id": "L-MISSING"},
    ]
    with pytest.raises(ValueError, match="missing"):
        build_runtime_chunk_map_v3(db_session, inventory_documents=missing, **kwargs)
