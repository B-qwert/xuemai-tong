"""资料（文档）与版本相关 Pydantic 模型。

严格对齐 `docs/contracts/openapi.yaml`：
- `DocumentVersionSummary` / `DocumentListItem` / `DocumentDetail`
- `DocumentPage` / `VersionPage` / `ChunkPage`
- `UploadResponse` / `ReindexResponse`
- `DocumentUpdate`

★ `sha256` 只在**创建响应**中返回（契约 `DocumentVersionSummary.sha256` 描述），
   列表/详情不返回，减少无关信息暴露。
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from app.core.constants import DocType, DocumentStatus
from app.schemas.common import ApiModel, Page
from app.schemas.study_site import StudySiteSummary


class DocumentVersionSummary(ApiModel):
    """文档版本摘要（契约 `DocumentVersionSummary`）。"""

    id: str
    version_no: int = Field(ge=1)
    file_name: str
    file_ext: Literal["pdf", "docx", "md", "txt"]
    file_size: int
    sha256: str | None = Field(default=None, description="仅在创建响应中返回")
    status: DocumentStatus
    page_count: int | None = None
    chunk_count: int = 0
    parent_chunk_count: int = 0
    char_count: int | None = None
    parser_version: str | None = None
    error_message: str | None = Field(default=None, description="已脱敏，不含文件路径")
    created_at: str
    ready_at: str | None = None
    #: ★ 阶段六发布前新增（最小兼容方案）：
    #: **该版本当前对应的处理任务状态**（`queued` / `running` / `succeeded` /
    #: `failed` / `canceled`），无活跃或最近任务时为 `None`。
    #:
    #: 为什么需要：`status`（`pending`/`parsing`/`chunking`/`embedding`/`ready`/
    #: `failed`）只描述**版本**所处的阶段，不区分"正在分块"与"分块已完成、
    #: 等待阶段七建索引"。阶段六不做真实 embedding，版本会停在 `chunking`，
    #: 若前端只看 `status` 就无法区分"处理中"与"已完成本阶段工作"。
    #:
    #: 取值只反映**该版本自己**的任务，不使用其他版本的历史成功任务，
    #: 避免把旧版本的成功误判为当前版本已完成。
    current_task_status: Literal["queued", "running", "succeeded", "failed", "canceled"] | None = (
        Field(
            default=None,
            description=(
                "该版本当前处理任务的状态；无任务时为 null。"
                "仅代表本版本，不使用其他版本的历史任务。"
            ),
        )
    )


class DocumentListItem(ApiModel):
    """文档列表项（契约 `DocumentListItem`）。"""

    id: str
    course_id: str
    course_name: str | None = None
    semester_id: str | None = None
    semester_name: str | None = None
    title: str
    doc_type: DocType
    description: str | None = None
    version_count: int = 0
    current_version: DocumentVersionSummary | None = None
    study_site: StudySiteSummary | None = Field(
        default=None,
        description="当前资料关联的学习网页摘要；未生成/导入时为 null。导入占位资料没有 current_version。",
    )
    deleted_at: str | None = None
    created_at: str
    updated_at: str


class DocumentDetail(DocumentListItem):
    """文档详情（契约 `DocumentDetail`）。"""

    current_version_id: str | None = None
    versions: list[DocumentVersionSummary] = Field(default_factory=list)
    concept_count: int = 0
    citation_count: int = 0


class DocumentUpdate(ApiModel):
    """更新文档元数据（契约 `DocumentUpdate`，全部字段可选）。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    doc_type: DocType | None = None
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        """去掉首尾空白并拒绝纯空白。"""
        if value is None:
            return None
        text = value.strip()
        if not text:
            raise ValueError("title 不能为空")
        return text


class DocumentPage(Page[DocumentListItem]):
    """文档分页响应（契约 `DocumentPage`）。"""


class VersionPage(Page[DocumentVersionSummary]):
    """版本分页响应（契约 `VersionPage`）。"""


class ChunkOut(ApiModel):
    """文本块（契约 `Chunk`）。"""

    id: str
    chunk_index: int = Field(ge=0)
    chunk_type: Literal["parent", "child"]
    parent_id: str | None = None
    content: str
    char_count: int
    page_start: int | None = None
    page_end: int | None = None
    para_start: int | None = None
    para_end: int | None = None
    section_path: str | None = None


class ChunkPage(Page[ChunkOut]):
    """文本块分页响应（契约 `ChunkPage`）。"""


class UploadDocumentBrief(ApiModel):
    """上传响应中的文档摘要（契约 `UploadResponse.document`）。"""

    id: str
    title: str
    course_id: str
    doc_type: DocType
    version_count: int


class TaskBrief(ApiModel):
    """任务摘要（契约 `TaskBrief`）。"""

    id: str
    status: str
    stage: str | None = None
    progress: int = Field(ge=0, le=100)


class UploadResponse(ApiModel):
    """上传响应（契约 `UploadResponse`）。"""

    document: UploadDocumentBrief
    version: DocumentVersionSummary
    task: TaskBrief | None = None
    duplicate: bool = False
    message: str | None = Field(default=None, description="重复文件时的人类可读提示")


class ReindexRequest(ApiModel):
    """重新索引请求体（契约 `ReindexResponse` 的入参）。"""

    version_id: str | None = Field(default=None, description="不传则重建当前版本")


class ReindexResponse(ApiModel):
    """重新索引响应（契约 `ReindexResponse`）。"""

    task: TaskBrief
    version_id: str


__all__ = [
    "ChunkOut",
    "ChunkPage",
    "DocumentDetail",
    "DocumentListItem",
    "DocumentPage",
    "DocumentUpdate",
    "DocumentVersionSummary",
    "ReindexRequest",
    "ReindexResponse",
    "TaskBrief",
    "UploadDocumentBrief",
    "UploadResponse",
    "VersionPage",
]
