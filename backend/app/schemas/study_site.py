"""资料学习网页（study-sites）的 API 与结构化内容模型。

对应 `docs/contracts/openapi.yaml` 的 study-sites 接口，以及 ZIP 内 `site.json` 的
schema（`format_version=1`）。结构化内容模型使用 `extra="forbid"`，导入时拒绝
未知字段；所有可见文本均为不可信数据，由固定模板转义/渲染，不含原始 HTML。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.common import ApiModel

AI_NOTICE = "AI 生成，请自行核对原文"

Hex64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
AssetPath = Annotated[
    str, StringConstraints(pattern=r"^assets/[a-z0-9][a-z0-9-]{0,60}\.(png|jpg|jpeg|gif|webp)$")
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
AnswerText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class ContentModel(BaseModel):
    """site.json 内容模型：禁止未知字段，保证导入包结构可预期。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _iso_datetime(value: str) -> str:
    """校验 ISO 8601 时间字符串（保留原字符串，不做时区改写）。"""
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("generated_at 必须是 ISO 8601 时间") from exc
    return value


class StudySiteSummary(ApiModel):
    """学习网页摘要（契约 `StudySiteSummary`）。"""

    id: str
    document_id: str
    title: str
    origin: Literal["generated", "imported"]
    source_type: Literal["document", "video"]
    pipeline_version: str
    source_sha256: str
    generated_at: str
    section_count: int = Field(ge=0)
    knowledge_count: int = Field(ge=0)
    question_count: int = Field(ge=0)
    asset_count: int = Field(ge=0)
    llm_calls: int = Field(ge=0)
    created_at: str
    updated_at: str


class StudySiteGenerateRequest(ApiModel):
    """生成请求：默认复用缓存；只有 force=true 才绕过缓存重新生成。"""

    force: bool = False


class StudySiteResponse(ApiModel):
    """生成/重新生成响应。"""

    site: StudySiteSummary
    cache_hit: bool
    llm_calls: int = Field(ge=0)
    message: str


class StudySiteImportResponse(ApiModel):
    """学习包导入响应（llm_calls 恒为 0）。"""

    site: StudySiteSummary
    duplicate: bool
    cache_hit: bool
    llm_calls: int = Field(ge=0)
    message: str


# ---------------------------------------------------------------------------
# site.json（导入、导出与模板渲染的共享结构）
# ---------------------------------------------------------------------------


class StudyQuestionSolution(ContentModel):
    """AI 预生成的解答。"""

    answer: AnswerText
    steps: list[LongText] = Field(min_length=1, max_length=16)
    check_note: str | None = Field(default=None, max_length=1500)
    conflicts_with_source_answer: bool = False


class StudyImage(ContentModel):
    """可可靠定位并已提取的源图片。"""

    id: str = Field(min_length=1, max_length=40, pattern=r"^img-[0-9]+$")
    asset_path: AssetPath
    caption: str = Field(default="", max_length=300)
    source_label: str = Field(min_length=1, max_length=200)


class StudyQuestion(ContentModel):
    """原资料中的题目（题干保留原文，解答由 AI 预生成）。"""

    id: str = Field(min_length=1, max_length=40, pattern=r"^q-[0-9]+$")
    number: int = Field(ge=1)
    stem: AnswerText
    options: list[ShortText] = Field(default_factory=list, max_length=12)
    source_answer: str | None = Field(default=None, max_length=8000)
    has_source_answer: bool = False
    solution: StudyQuestionSolution
    conflicts_with_source_answer: bool = False
    placed_after: str | None = None
    placement_note: str | None = Field(default=None, max_length=300)
    source_ids: list[str] = Field(min_length=1, max_length=200)
    source_label: str = Field(min_length=1, max_length=300)


class StudyBlock(ContentModel):
    """一个可独立阅读的知识块：动机 → 讲解 → 关键结论 → 易错点 → 图片 → 题目。"""

    id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=160)
    why: str = Field(min_length=1, max_length=3000)
    explanation: str = Field(min_length=40, max_length=30000)
    key_points: list[LongText] = Field(min_length=1, max_length=20)
    pitfalls: list[LongText] = Field(default_factory=list, max_length=20)
    source_ids: list[str] = Field(min_length=1, max_length=200)
    source_label: str = Field(min_length=1, max_length=400)
    images: list[StudyImage] = Field(default_factory=list, max_length=12)
    questions: list[StudyQuestion] = Field(default_factory=list, max_length=50)


class StudyReviewItem(ContentModel):
    """速查卡条目。"""

    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=1200)


class StudySection(ContentModel):
    """章 / 节。题目既可以在 `blocks[*].questions`（紧跟讲解），也可以在 `leading_questions`（章节开头/归属不清）。"""

    id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    intro: str = Field(default="", max_length=4000)
    source_label: str = Field(default="", max_length=400)
    blocks: list[StudyBlock] = Field(default_factory=list, max_length=40)
    leading_questions: list[StudyQuestion] = Field(default_factory=list, max_length=50)
    quick_review: list[StudyReviewItem] = Field(default_factory=list, max_length=20)
    missing_image_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _require_content(self) -> StudySection:
        if not self.blocks and not self.leading_questions:
            raise ValueError("每个章节至少需要一个知识块或一道保留原位置的题目")
        return self


class StudySiteMeta(ContentModel):
    """生成与来源元信息（不包含密钥、对话或服务器路径）。"""

    generated_at: str = Field(min_length=10, max_length=40)
    ai_generated: bool = True
    notice: str = Field(default=AI_NOTICE, min_length=1, max_length=200)
    source_sha256: Hex64
    pipeline_version: str = Field(min_length=1, max_length=50)
    source_type: Literal["document", "video"] = "document"
    generator_model: str = Field(default="deepseek-flash", min_length=1, max_length=100)
    llm_calls: int = Field(default=0, ge=0, le=100000)

    @field_validator("generated_at")
    @classmethod
    def _check_generated_at(cls, value: str) -> str:
        return _iso_datetime(value)

    @field_validator("notice")
    @classmethod
    def _notice_must_contain_ai(cls, value: str) -> str:
        if "AI" not in value or "核对" not in value:
            raise ValueError("学习网页必须保留“AI 生成，请核对原文”提示")
        return value


class StudySiteContent(ContentModel):
    """完整 `site.json`（format_version=1）。"""

    format_version: Literal[1] = 1
    meta: StudySiteMeta
    title: str = Field(min_length=1, max_length=200)
    subtitle: str = Field(default="", max_length=800)
    source_name: str = Field(default="", max_length=200)
    sections: list[StudySection] = Field(min_length=1, max_length=80)
    quick_review: list[StudyReviewItem] = Field(default_factory=list, max_length=120)

    @model_validator(mode="after")
    def _validate_placement_and_ids(self) -> StudySiteContent:
        block_ids: set[str] = set()
        section_ids: set[str] = set()
        question_ids: set[str] = set()
        asset_paths: set[str] = set()
        total_knowledge = 0
        total_questions = 0
        for section in self.sections:
            if section.id in section_ids:
                raise ValueError("章节 id 不能重复")
            section_ids.add(section.id)
            local_blocks: dict[str, StudyBlock] = {}
            for block in section.blocks:
                if block.id in block_ids:
                    raise ValueError("知识块 id 不能重复")
                block_ids.add(block.id)
                local_blocks[block.id] = block
                total_knowledge += 1
            for block in section.blocks:
                for question in block.questions:
                    if question.id in question_ids:
                        raise ValueError("题目 id 不能重复")
                    question_ids.add(question.id)
                    total_questions += 1
                    if question.placed_after != block.id:
                        raise ValueError("知识块内的题目 placed_after 必须等于该知识块 id")
            for question in section.leading_questions:
                if question.id in question_ids:
                    raise ValueError("题目 id 不能重复")
                question_ids.add(question.id)
                total_questions += 1
                if question.placed_after is not None:
                    raise ValueError("章节开头题目 placed_after 必须为 null")
            for block in section.blocks:
                for image in block.images:
                    if image.asset_path in asset_paths:
                        raise ValueError("同一图片资源不能被重复引用")
                    asset_paths.add(image.asset_path)
        if total_knowledge == 0 and total_questions == 0:
            raise ValueError("学习网页至少需要一个知识块或一道题目")
        # 题目数量可以为 0：原资料没有可识别题目时绝不伪造题目。
        _ = total_questions
        return self

    def question_count(self) -> int:
        """所有题目数（知识块后 + 章节开头）。"""
        return sum(
            len(block.questions) for section in self.sections for block in section.blocks
        ) + sum(len(section.leading_questions) for section in self.sections)

    def knowledge_count(self) -> int:
        """知识块总数。"""
        return sum(len(section.blocks) for section in self.sections)


class StudyPackageFile(ContentModel):
    """manifest.json 的文件条目。"""

    path: str = Field(min_length=1, max_length=200)
    sha256: Hex64
    bytes: int = Field(ge=0, le=100 * 1024 * 1024)


class StudyPackageManifest(ContentModel):
    """学习包 manifest.json（schema_version=1）。"""

    schema_version: Literal[1]
    package_type: Literal["xuemai-study-package"]
    pipeline_version: str = Field(min_length=1, max_length=50)
    source_sha256: Hex64
    source_type: Literal["document", "video"]
    generated_at: str = Field(min_length=10, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    files: list[StudyPackageFile] = Field(min_length=1, max_length=200)

    @field_validator("generated_at")
    @classmethod
    def _check_generated_at(cls, value: str) -> str:
        return _iso_datetime(value)


__all__ = [
    "AI_NOTICE",
    "ContentModel",
    "StudyBlock",
    "StudyImage",
    "StudyPackageFile",
    "StudyPackageManifest",
    "StudyQuestion",
    "StudyQuestionSolution",
    "StudyReviewItem",
    "StudySection",
    "StudySiteContent",
    "StudySiteGenerateRequest",
    "StudySiteImportResponse",
    "StudySiteMeta",
    "StudySiteResponse",
    "StudySiteSummary",
]
