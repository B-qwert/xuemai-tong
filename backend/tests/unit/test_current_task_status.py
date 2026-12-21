"""阶段六发布前：`current_task_status` 透传一致性测试。

★ 背景（真实浏览器发现）：
  详情页顶部状态与"版本记录"标签页对**同一版本**曾显示不同文案：
    - 顶部："待确认处理进度"（因为 `current_version` 没带任务状态）
    - 版本记录："分块完成，待建立索引"（带了任务状态）
  这是真实 UI 缺陷，已修复：`get_document` 给 `current_version` 也传任务状态。

本测试锁定：
  1. 详情响应的 `current_version` 与 `versions[]` 中同一版本任务状态一致；
  2. 列表接口的 `current_version` 也带任务状态；
  3. 只使用**该版本自己**的任务，不使用其他版本的历史任务；
  4. 无任务时字段为 None（前端显示中性文案，不伪造成功）。
"""

from __future__ import annotations

import io
import uuid

import pytest
from app.core import constants as C
from app.models import Course, DocumentVersion, ProcessingTask, Semester
from app.services import document_service, task_service
from sqlalchemy import select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _setup(session: Session, *, suffix: str = "1") -> Course:
    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name=f"状态学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=f"状态课程-{suffix}")
    session.add(course)
    session.flush()
    return course


def _upload(session: Session, *, course: Course, payload: bytes = PDF, name: str = "x.pdf"):
    return document_service.upload_document(
        session,
        user_id=C.DEFAULT_USER_ID,
        stream=io.BytesIO(payload),
        filename=name,
        declared_size=None,
        course_id=course.id,
    )


def test_detail_current_version_has_task_status(db_session: Session) -> None:
    """★ 详情响应的 `current_version` 必须带任务状态（修复前为 None）。"""
    course = _setup(db_session, suffix="a")
    result = _upload(db_session, course=course)
    db_session.commit()

    detail = document_service.get_document(
        db_session, user_id=C.DEFAULT_USER_ID, document_id=result.response.document.id
    )

    assert detail.current_version is not None
    # 上传会自动入队 ingest 任务 → 应为 queued
    assert detail.current_version.current_task_status is not None, (
        "current_version 必须携带任务状态，否则前端顶部会显示“待确认处理进度”，与版本记录不一致"
    )
    assert detail.current_version.current_task_status == "queued"


def test_detail_current_version_matches_versions_list(db_session: Session) -> None:
    """★ 详情顶部与版本列表中**同一版本**的任务状态必须一致。"""
    course = _setup(db_session, suffix="b")
    result = _upload(db_session, course=course)
    db_session.commit()

    detail = document_service.get_document(
        db_session, user_id=C.DEFAULT_USER_ID, document_id=result.response.document.id
    )

    same = [v for v in detail.versions or [] if v.id == detail.current_version_id]
    assert len(same) == 1, "版本列表应包含当前版本"
    assert same[0].current_task_status == detail.current_version.current_task_status, (
        "同一版本在详情顶部与版本列表中的任务状态必须一致"
    )


def test_list_item_current_version_has_task_status(db_session: Session) -> None:
    """★ 列表接口的 `current_version` 也带任务状态。"""
    course = _setup(db_session, suffix="c")
    _upload(db_session, course=course)
    db_session.commit()

    page = document_service.list_documents(
        db_session, user_id=C.DEFAULT_USER_ID, page=1, page_size=10
    )
    assert page.items, "应至少有一条资料"
    item = page.items[0]
    assert item.current_version is not None
    assert item.current_version.current_task_status == "queued"


def test_task_status_reflects_only_own_version(db_session: Session) -> None:
    """★ 只使用**该版本自己**的任务，不使用其他版本的历史成功任务。

    构造：v1 成功、v2 仍在 queued。若实现错误地取"该文档最新任务"或
    "任一成功任务"，v2 会显示 succeeded。正确结果：v1=succeeded，v2=queued。
    """
    course = _setup(db_session, suffix="d")
    first = _upload(db_session, course=course, payload=PDF, name="v1.pdf")
    db_session.commit()

    # v1 的任务置为成功
    task = task_service.find_active_task(db_session, first.response.version.id)
    assert task is not None
    task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
    task_service.succeed_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
    db_session.commit()

    # 上传 v2（内容不同 → 新版本），其任务保持 queued
    second = document_service.upload_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        document_id=first.response.document.id,
        stream=io.BytesIO(PDF + b"\n% v2 unique\n"),
        filename="v2.pdf",
        declared_size=None,
    )
    db_session.commit()

    detail = document_service.get_document(
        db_session, user_id=C.DEFAULT_USER_ID, document_id=first.response.document.id
    )
    by_id = {v.id: v for v in detail.versions or []}

    assert by_id[first.response.version.id].current_task_status == "succeeded"
    assert by_id[second.version.id].current_task_status == "queued", (
        "v2 不得因 v1 曾成功而显示 succeeded"
    )
    # 当前版本是 v2
    assert detail.current_version_id == second.version.id
    assert detail.current_version is not None
    assert detail.current_version.current_task_status == "queued"


def test_no_task_means_null_status(db_session: Session) -> None:
    """★ 无任务记录时字段为 None（前端显示中性文案，不伪造成功）。"""
    course = _setup(db_session, suffix="e")
    result = _upload(db_session, course=course)
    db_session.commit()

    # 删除该版本的所有任务，模拟"无任务记录"
    version_id = result.response.version.id
    for row in db_session.scalars(
        select(ProcessingTask).where(ProcessingTask.version_id == version_id)
    ).all():
        db_session.delete(row)
    db_session.commit()

    detail = document_service.get_document(
        db_session, user_id=C.DEFAULT_USER_ID, document_id=result.response.document.id
    )
    assert detail.current_version is not None
    assert detail.current_version.current_task_status is None
    assert detail.versions is not None
    assert detail.versions[0].current_task_status is None


def test_other_user_task_not_leaked(db_session: Session) -> None:
    """★ 任务状态查询带 user_id 过滤，不泄露他人任务。"""
    from app.models import User

    course = _setup(db_session, suffix="f")
    result = _upload(db_session, course=course)
    db_session.commit()

    other_id = str(uuid.uuid4())
    db_session.add(User(id=other_id, username="other-status-user", display_name="他人"))
    db_session.flush()

    # 伪造一条属于他人的、指向同一版本的任务记录
    version = db_session.get(DocumentVersion, result.response.version.id)
    assert version is not None
    db_session.add(
        ProcessingTask(
            id=str(uuid.uuid4()),
            user_id=other_id,
            version_id=version.id,
            task_type="ingest",
            status="succeeded",
            created_at="2026-01-01 00:00:00",
        )
    )
    db_session.commit()

    detail = document_service.get_document(
        db_session, user_id=C.DEFAULT_USER_ID, document_id=result.response.document.id
    )
    # 当前用户自己的任务是 queued；不得因他人 succeeded 记录而变成 succeeded
    assert detail.current_version is not None
    assert detail.current_version.current_task_status == "queued"
