"""Knowledge-graph P0 read models (evidence-first, extensible graph shapes)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat import (
    ConceptDetail,
    ConceptListResponse,
    ConceptModel,
    ConceptOccurrence,
    ConceptPeer,
    ConceptRelationEvidence,
    RelationDetail,
)


class PrerequisiteCreate(BaseModel):
    """Explicit human-confirmed prerequisite registration request (R7).

    Clients no longer submit a confidence: the server computes
    ``llm_confidence × evidence_strength`` after sentence and judge gates.
    """

    model_config = ConfigDict(extra="forbid")

    source_concept_id: str = Field(min_length=1, max_length=200)
    target_concept_id: str = Field(min_length=1, max_length=200)
    evidence_chunk_id: str = Field(min_length=1, max_length=200)
    evidence_quote: str | None = Field(default=None, max_length=300)
    human_confirmed: Literal[True]


class PrerequisiteMutationResponse(BaseModel):
    outcome: Literal[
        "created",
        "updated",
        "unchanged",
        "reverse_conflict_kept_existing",
        "reverse_conflict_replaced_existing",
    ]
    relation: RelationDetail
    related_relation_id: str | None = None
    message: str
    assessment: dict[str, Any] | None = None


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
    "PrerequisiteCreate",
    "PrerequisiteMutationResponse",
    "RelationDetail",
    "ToolError",
    "TraceToolResult",
]
