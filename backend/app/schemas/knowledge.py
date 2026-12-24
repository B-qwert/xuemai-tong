"""Knowledge-graph P0 read models (evidence-first, extensible graph shapes)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from app.schemas.chat import (
    ConceptDetail,
    ConceptListResponse,
    ConceptModel,
    ConceptOccurrence,
    ConceptPeer,
    ConceptRelationEvidence,
    RelationDetail,
)


class ConceptTimelineItem(BaseModel):
    semester: dict[str, Any]
    courses: list[dict[str, Any]]


class ConceptTimeline(BaseModel):
    concept: ConceptPeer
    cross_semester: bool
    earliest_observed: dict[str, Any] | None = None
    timeline: list[ConceptTimelineItem]
    total_occurrences: int
    scope_note: str = "最早出现仅指当前资料库与查询范围内可确认的最早记录，不代表客观知识起源。"


class KnowledgeAxes(BaseModel):
    concept: ConceptPeer
    semesters: list[dict[str, Any]] = []
    occurrences: list[dict[str, Any]] = []
    relations: list[RelationDetail] = []
    timeline: list[ConceptTimelineItem] = []
    earliest_observed: dict[str, Any] | None = None
    total_occurrences: int = 0
    scope_note: str = "最早出现仅指当前资料库范围内可确认的最早记录，不是客观知识起源。"


class TraceToolResult(BaseModel):
    """Serializable output of ``trace_knowledge`` and the graph update hint."""

    query: str
    concept_id: str | None = None
    concepts: list[ConceptModel] = []
    axes: list[KnowledgeAxes] = []
    relations: list[RelationDetail] = []
    highlights: list[str] = []
    total: int = 0
    note: str = "P0 使用确定性概念词典与真实共现证据。无方向证据时不声称前置关系。"


class ToolError(BaseModel):
    ok: Literal[False] = False
    error_code: str
    message: str
    retryable: bool = False


__all__ = [
    "ConceptDetail",
    "ConceptListResponse",
    "ConceptModel",
    "ConceptOccurrence",
    "ConceptPeer",
    "ConceptRelationEvidence",
    "ConceptTimeline",
    "ConceptTimelineItem",
    "KnowledgeAxes",
    "RelationDetail",
    "ToolError",
    "TraceToolResult",
]
