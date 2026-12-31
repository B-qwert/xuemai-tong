"""Search request/response models, aligned with the shared OpenAPI contract."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationInfo, field_validator

from app.core.constants import DocType
from app.schemas.chat import PdfLocationPrecision
from app.schemas.common import ApiModel


class SearchRequest(ApiModel):
    query: str = Field(min_length=1, max_length=500)
    semester_ids: list[str] | None = None
    course_ids: list[str] | None = None
    doc_types: list[DocType] | None = None
    top_n: int = Field(default=8, ge=1, le=20)
    use_hybrid: bool = True
    expand_semesters: bool = False
    mode: Literal["vector", "bm25", "hybrid"] | None = None
    rrf_k: int = Field(
        default=60,
        ge=1,
        le=1000,
        description="RRF 平滑常数 k（排名融合参数，默认60，范围1-1000；不是分数权重/置信度）。",
    )
    include_history: bool = False
    version_ids: list[str] | None = Field(default=None, validate_default=True)

    @field_validator("query")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("query 不能为空")
        return value

    @field_validator("semester_ids", "course_ids")
    @classmethod
    def _unique_scope_ids(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(not item or len(item) > 200 for item in value):
            raise ValueError("过滤 ID 无效")
        return list(dict.fromkeys(value))

    @field_validator("version_ids")
    @classmethod
    def _history_version_ids(
        cls, value: list[str] | None, info: ValidationInfo
    ) -> list[str] | None:
        include = bool(info.data.get("include_history", False))
        if value is None:
            if include:
                raise ValueError("include_history=true 时必须提供非空 version_ids")
            return None
        if any(not item.strip() or item != item.strip() or len(item) > 200 for item in value):
            raise ValueError("历史版本 ID 无效")
        normalized = list(dict.fromkeys(value))
        if include:
            if not normalized:
                raise ValueError("include_history=true 时必须提供非空 version_ids")
            return normalized
        if normalized:
            raise ValueError("include_history=false 时不得提供非空 version_ids")
        return None


class SearchTiming(ApiModel):
    preprocess_ms: int = 0
    vector_ms: int = 0
    bm25_ms: int = 0
    fusion_ms: int = 0
    total_ms: int = 0


class SearchFilterEcho(ApiModel):
    semester_ids: list[str] | None = None
    course_ids: list[str] | None = None
    doc_types: list[DocType] | None = None


class SearchResultItem(ApiModel):
    chunk_id: str
    parent_id: str | None = None
    content: str
    context: str | None = None
    rrf_score: float
    vector_rank: int | None = None
    bm25_rank: int | None = None
    hit_sources: list[Literal["vector", "bm25"]]
    cosine_similarity: float | None = None
    cosine_distance: float | None = None
    bm25_score: float | None = None
    semester: dict[str, str] | None = None
    course: dict[str, str] | None = None
    document: dict[str, str] | None = None
    version: dict[str, str | int] | None = None
    page: int | None = None
    page_end: int | None = None
    location_precision: PdfLocationPrecision = "not_applicable"
    location_reason: str | None = None
    section: str | None = None
    doc_type: DocType


class SearchResponse(ApiModel):
    query: str
    results: list[SearchResultItem]
    total: int
    filters_applied: SearchFilterEcho
    timing: SearchTiming
