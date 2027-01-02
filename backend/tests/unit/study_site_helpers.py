"""学习网页测试共用的合成资料、图片与离线 LLM 替身（不发起任何真实调用）。"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import zlib
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from app.core import constants as C
from app.core.config import settings
from app.models import Course, Document, DocumentVersion, Semester
from app.utils.time import utc_now_iso
from sqlalchemy.orm import Session

STUDY_MD = """# 未定式与洛必达法则

## 先认形式

把趋近值代入后，如果分子、分母同时趋于 0，单看形式无法确定结果，这类极限叫未定式。

所以拿到分式极限，第一步是分别计算分子和分母的极限，再判断是否属于未定式。

例1 求 $\\lim_{x\\to 0}\\frac{\\sin x}{x}$。
A. 0
B. 1
C. 不存在

答案：B

## 洛必达法则怎么用

洛必达法则把未定式的极限换成导数之比的极限，但必须同时检查形式、可导条件与导数之比极限存在。

练习 2 判断：只要分式极限是 0/0 型，就一定可以直接使用洛必达法则吗？请说明理由。
"""

NO_QUESTION_MD = """# 事务的四个特性

## 原子性与一致性

事务是一组要么全部成功、要么全部回滚的操作。原子性保证这些操作不可再分，一致性保证事务前后数据库都满足完整性约束。

可以用转账理解：扣款与入账必须同时成功，否则余额总和就会被破坏。
"""


def make_png(width: int = 160, height: int = 90) -> bytes:
    """生成一张有渐变的合法 PNG（>256 字节，用于真实图片提取链路）。"""
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend(((x * 3 + y) % 256, (y * 5 + x * 2) % 256, (x + y * 7) % 256))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return (
            struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + chunk(b"IEND", b"")
    )


def md_with_data_uri_image(png: bytes | None = None) -> str:
    raw = png or make_png()
    encoded = base64.b64encode(raw).decode("ascii")
    return (
        "# 用流程图理解步骤\n\n"
        "## 先看图\n\n"
        "图示展示了从输入到结论的处理顺序。读者可以先观察箭头方向，再对照下面的说明。\n\n"
        f"![三步处理流程示意](data:image/png;base64,{encoded})\n\n"
        "得出结果后，还要检查它是否满足原始条件，不能只记住最后一步。\n"
    )


def make_docx_bytes() -> bytes:
    """生成含内联图片与紧邻例题的合成 DOCX。"""
    from docx import Document
    from docx.shared import Inches

    document = Document()
    document.add_heading("流程图与例题", level=1)
    document.add_heading("先看图理解", level=2)
    document.add_paragraph("图示展示了从输入到结论的处理顺序，先看箭头再读说明。")
    document.add_picture(BytesIO(make_png()), width=Inches(2.2))
    document.add_paragraph("得出结果后，还要检查它是否满足原始条件。")
    document.add_heading("练习", level=2)
    document.add_paragraph("例1 根据图示说明每一步分别解决什么问题。")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


class StudySiteLLM:
    """离线 LLM 替身：严格按输入章节/单元/题目生成结构化 JSON，可注入失败。"""

    def __init__(
        self,
        *,
        error: BaseException | None = None,
        error_then_success: list[BaseException | None] | None = None,
        omit_one_unit: bool = False,
        omit_solutions: bool = False,
        omit_images: bool = False,
        invalid_json: bool = False,
        conflict_with_source: bool = False,
    ) -> None:
        self.calls = 0
        self.error = error
        self.error_then_success = list(error_then_success or [])
        self.omit_one_unit = omit_one_unit
        self.omit_solutions = omit_solutions
        self.omit_images = omit_images
        self.invalid_json = invalid_json
        self.conflict_with_source = conflict_with_source
        self.last_messages: list[dict[str, Any]] = []

    def chat(self, purpose: str, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        del purpose, kwargs
        self.calls += 1
        self.last_messages = messages
        if self.error_then_success:
            action = self.error_then_success.pop(0)
            if action is not None:
                raise action
        if self.error is not None:
            raise self.error
        if self.invalid_json:
            return SimpleNamespace(
                data={"choices": [{"message": {"content": "不是 JSON"}, "finish_reason": "stop"}]}
            )
        user = messages[1]["content"]
        raw = user.split("<document>\n", 1)[1].rsplit("\n</document>", 1)[0].replace("<\\/", "</")
        payload = json.loads(raw)
        out: dict[str, Any] = {"sections": []}
        for item in payload["source_sections"]:
            units = item["units"]
            blocks: list[dict[str, Any]] = []
            for unit_index, unit in enumerate(units):
                if self.omit_one_unit and unit_index == len(units) - 1:
                    continue
                images = (
                    []
                    if self.omit_images
                    else [
                        image["id"]
                        for image in item["images"]
                        if image["anchor_source_id"] == unit["id"]
                    ]
                )
                related_questions = [
                    q["id"] for q in item["questions"] if q["after_source_id"] == unit["id"]
                ]
                blocks.append(
                    {
                        "title": f"理解：{item['title'][:20]}（{unit_index + 1}）",
                        "why": "先弄清它解决什么问题，才知道下一步为什么要这样做。",
                        "explanation": (
                            "把这段意思换成自己的话：先看当前条件，再按顺序处理，"
                            "并把结果代回去检查。关键关系可以写成公式 "
                            "$\\lim_{x\\to 0}\\frac{\\sin x}{x}=1$，"
                            "其中每一步都要说明理由，不能跳过条件只背结论。"
                            "如果题目给出具体数字，就把数字代进同一个流程逐项核对。"
                        ),
                        "key_points": ["先确认条件，再选择方法", "每一步写完都要回头检查"],
                        "pitfalls": ["没有检查条件就直接套用结论"],
                        "source_ids": [unit["id"]],
                        "images": images,
                        "question_ids": related_questions,
                    }
                )
            solutions: list[dict[str, Any]] = []
            if not self.omit_solutions:
                for question in item["questions"]:
                    solutions.append(
                        {
                            "question_id": question["id"],
                            "answer": "B（极限等于 1）"
                            if "sin" in question.get("stem", "")
                            else "不一定，需要检查全部条件。",
                            "steps": [
                                "先代入趋近值，判断分子与分母各自的极限。",
                                "再核对条件，必要时使用等价无穷小或洛必达法则。",
                                "最后复查每一步是否等价，并写出结论。",
                            ],
                            "check_note": "若原资料自带答案，请与原答案对照核对。",
                            "conflicts_with_source_answer": self.conflict_with_source,
                        }
                    )
            out["sections"].append(
                {
                    "source_section_id": item["source_section_id"],
                    "part": item["part"],
                    "title": item["title"],
                    "intro": "这一节先说明为什么需要它，再用步骤和例子讲清楚。",
                    "blocks": blocks,
                    "solutions": solutions,
                }
            )
        return SimpleNamespace(
            data={
                "choices": [
                    {
                        "message": {"content": json.dumps(out, ensure_ascii=False)},
                        "finish_reason": "stop",
                    }
                ]
            }
        )


def seed_ready_document(
    db_engine: object,
    tmp_path: Path,
    *,
    content: bytes | None = None,
    file_ext: str = "md",
    file_name: str = "study.md",
    title: str = "合成学习资料",
    status: str = "ready",
    error_message: str | None = None,
    user_id: str = C.DEFAULT_USER_ID,
    course_id: str | None = None,
) -> dict[str, str]:
    """在临时库与临时存储中写入一条资料记录 + 当前版本（含真实文件字节）。"""
    raw = content if content is not None else STUDY_MD.encode("utf-8")
    sha256 = hashlib.sha256(raw).hexdigest()
    storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
    relative = Path("documents") / sha256[:2] / f"{sha256}.{file_ext}"
    path = storage_root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    now = utc_now_iso()
    with Session(bind=db_engine) as session:  # type: ignore[arg-type]
        if course_id is None:
            semester = Semester(
                user_id=user_id,
                name=f"测试学期 {uuid4().hex[:8]}",
                academic_year="2026-2027",
                term_no=2,
            )
            session.add(semester)
            session.flush()
            course = Course(user_id=user_id, semester_id=semester.id, name="测试课程")
            session.add(course)
            session.flush()
            course_id = course.id
        document = Document(
            user_id=user_id,
            course_id=course_id,
            title=title,
            doc_type="note",
            description="合成测试资料",
            created_at=now,
            updated_at=now,
        )
        session.add(document)
        session.flush()
        version = DocumentVersion(
            user_id=user_id,
            document_id=document.id,
            version_no=1,
            file_name=file_name,
            file_path=relative.as_posix(),
            file_ext=file_ext,
            file_size=len(raw),
            sha256=sha256,
            status=status,
            page_count=1,
            chunk_count=0,
            parent_chunk_count=0,
            char_count=len(raw.decode("utf-8", errors="ignore")),
            parser_version="test-parser-v1",
            error_message=error_message,
            created_at=now,
            ready_at=now if status == "ready" else None,
        )
        session.add(version)
        session.flush()
        document.current_version_id = version.id
        document.version_count = 1
        session.commit()
        return {
            "document_id": document.id,
            "version_id": version.id,
            "course_id": course_id,
            "sha256": sha256,
        }


def create_course(db_engine: object, *, name: str = "导入目标课程") -> str:
    """新建学期与课程并返回课程 ID。"""
    now = utc_now_iso()
    with Session(bind=db_engine) as session:  # type: ignore[arg-type]
        semester = Semester(
            user_id=C.DEFAULT_USER_ID,
            name=f"导入学期 {name}",
            academic_year="2026-2027",
            term_no=1,
            created_at=now,
            updated_at=now,
        )
        session.add(semester)
        session.flush()
        course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=name)
        session.add(course)
        session.flush()
        session.commit()
        return course.id


def build_valid_package(*, with_image: bool = False) -> bytes:
    """用离线 LLM 替身生成一份可通过完整校验的学习包 ZIP。"""
    from app.core.budget import TaskBudget
    from app.services.study_site.generator import generate_study_content
    from app.services.study_site.package import build_package_zip
    from app.services.study_site.source import load_source_bundle

    markdown = md_with_data_uri_image() if with_image else STUDY_MD
    bundle = load_source_bundle(
        data=markdown.encode("utf-8"),
        file_ext="md",
        file_name="合成学习资料.md",
        document_title="合成学习资料",
    )
    content, _calls = generate_study_content(
        bundle,
        client=StudySiteLLM(),
        budget=TaskBudget(max_llm_calls=4, max_seconds=60),
        source_sha256="b" * 64,
        pipeline_version="study-site-v1",
    )
    assets = {image.asset_path: image.data for image in bundle.images}
    return build_package_zip(content, assets)


__all__ = [
    "NO_QUESTION_MD",
    "STUDY_MD",
    "StudySiteLLM",
    "build_valid_package",
    "create_course",
    "make_docx_bytes",
    "make_png",
    "md_with_data_uri_image",
    "seed_ready_document",
]
