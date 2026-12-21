"""RAG / 智能体的正式业务读接口（阶段六预留）。

设计依据：
- 任务要求第 14 项（为 RAG 和智能体预留正式业务接口）
- `docs/architecture/03-database-design.md` §9.4（只有 ready 版本参与检索，INV-3）
  / §9.7（删除后立即排除）/ §11（引用可追溯）/ §16.6.1（U-06 ~ U-21）
- `docs/architecture/04-rag-design.md` §3.6（元数据过滤）

★ 本模块只提供**只读查询**，不实现向量检索、不调用 LLM、不组装答案。
   它是后续 `RetrievalService` / `AgentState` 的唯一数据入口，
   把"哪些版本可检索""块在哪里""引用快照长什么样"集中到一处，
   避免检索链路各处重复实现（也就避免了漏加 `user_id` 过滤）。

★ 能力边界（必须如实保留）：
   - `semantic_support` 恒为 `"not_checked"`：引用 ID 合法 **不等于** 语义受支持。
   - 本模块**不**做事实核验，也**不**声称做了。
   - 阶段五的合成图谱数据**不**在此返回；概念/关系表当前为空即如实返回空。

★ INV-3 三层防御的第 1 层就在这里：
   `eligible_version_ids()` 是检索候选集的**唯一合法来源**。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.logging import get_logger
from app.models import (
    Chunk,
    Citation,
    Concept,
    ConceptOccurrence,
    Course,
    Document,
    DocumentVersion,
    KnowledgeRelation,
    Semester,
)

logger = get_logger(__name__)

#: 语义支持状态（★ 不得虚报）
SEMANTIC_SUPPORT_NOT_CHECKED = "not_checked"
#: 引用合法性状态
CITATION_STATUS_VALID = "valid"
CITATION_STATUS_INVALID = "invalid"


@dataclass(frozen=True)
class ChunkRef:
    """检索命中的文本块引用（含定位信息）。

    Attributes:
        chunk_id: 块 ID。
        version_id: 版本 ID。
        document_id: 文档 ID。
        semester_id: 学期 ID。
        course_id: 课程 ID。
        content: 块文本。
        parent_id: 父块 ID（子块才有）。
        page_start: 起始页码（1 基）。
        page_end: 结束页码。
        para_start: 起始段落序号。
        section_path: 章节路径。
        document_title: 文档标题快照。
        semester_name: 学期名快照。
        course_name: 课程名快照。
        doc_type: 文档类型。
        version_no: 版本号。
        char_offset_start: 块内起始偏移。
    """

    chunk_id: str
    version_id: str
    document_id: str
    semester_id: str
    course_id: str
    content: str
    parent_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    para_start: int | None = None
    section_path: str | None = None
    document_title: str = ""
    semester_name: str | None = None
    course_name: str | None = None
    doc_type: str = "other"
    version_no: int = 1
    char_offset_start: int | None = None

    def location(self) -> dict[str, object]:
        """来源定位（供引用卡片展示与 PDF 跳转）。"""
        return {
            "document_id": self.document_id,
            "document_title": self.document_title,
            "version_id": self.version_id,
            "version_no": self.version_no,
            "semester_name": self.semester_name,
            "course_name": self.course_name,
            "page": self.page_start,
            "section": self.section_path,
        }


@dataclass(frozen=True)
class CitationSnapshot:
    """引用快照（供历史引用展示，不依赖原文存在）。

    Attributes:
        citation_id: 引用 ID。
        citation_index: 引用编号（对应答案中的 `[n]`）。
        document_id: 文档 ID（★ 可空：文档被硬删除后外键置 NULL）。
        version_id: 版本 ID（★ 可空：同上，快照仍可展示）。
        chunk_id: 块 ID（可能已失效）。
        document_title: 文档标题快照。
        semester_name: 学期名快照。
        course_name: 课程名快照。
        page_no: 页码快照。
        section_path: 章节路径快照。
        quote: 原文片段快照。
        relevance: 相关度定性分档（**不是**可信度）。
        is_valid: 证据是否仍有效。
        file_available: 原始文件是否仍可访问。
        semantic_support: 语义支持状态（★ 恒为 `not_checked`）。

    ★ 阶段六集成修复（类型注解必须与数据库一致）：
      `citations.document_id` 与 `citations.version_id` 的外键都是
      `ON DELETE SET NULL`（见 `app/models/citation.py`，迁移 `r3` 明确改为 SET NULL）。
      因此这两个字段在数据库层面**可以为 NULL**。
      原注解写成不可空 `str`，与数据库约束矛盾：
        - 静态检查无法发现"硬删除后取值为 None"的路径；
        - 引用快照在文档被物理删除后仍要能展示（这正是快照存在的意义），
          此时 `document_id` / `version_id` 必为 None。
      故改为 `str | None`，与 `chunk_id` 保持一致。
    """

    citation_id: str
    citation_index: int
    document_id: str | None
    version_id: str | None
    chunk_id: str | None
    document_title: str
    semester_name: str | None
    course_name: str | None
    page_no: int | None
    section_path: str | None
    quote: str
    relevance: str | None
    is_valid: bool
    file_available: bool
    semantic_support: str = SEMANTIC_SUPPORT_NOT_CHECKED


@dataclass(frozen=True)
class Scope:
    """检索范围（用户 + 可选学期/课程/文档类型过滤）。

    Attributes:
        user_id: 当前用户（**必填，来自服务端**）。
        semester_ids: 限定学期。
        course_ids: 限定课程。
        doc_types: 限定文档类型。
    """

    user_id: str
    semester_ids: list[str] = field(default_factory=list)
    course_ids: list[str] = field(default_factory=list)
    doc_types: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# INV-3：可检索版本集合（唯一合法来源）
# ---------------------------------------------------------------------------


def eligible_versions_statement(scope: Scope) -> Select[tuple[str]]:
    """构造"可参与检索的版本 ID"查询（03 §9.4 的 SQL 等价实现）。

    条件（**全部**必须满足）：
    1. `document_versions.status = 'ready'`
    2. `documents.deleted_at IS NULL`
    3. `document_versions.id = documents.current_version_id`（只用当前版本）
    4. `document_versions.chunk_count > 0`
    5. `documents.user_id = scope.user_id`（★ P0 也必须过滤）

    可选过滤：学期 / 课程 / 文档类型。

    Args:
        scope: 检索范围。

    Returns:
        仅返回版本 ID 的 Select。
    """
    statement = (
        select(DocumentVersion.id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            DocumentVersion.status == C.DocumentStatus.READY.value,
            Document.deleted_at.is_(None),
            DocumentVersion.id == Document.current_version_id,
            DocumentVersion.chunk_count > 0,
            Document.user_id == scope.user_id,
        )
    )
    if scope.course_ids:
        statement = statement.where(Document.course_id.in_(scope.course_ids))
    if scope.semester_ids:
        statement = statement.where(
            Document.course_id.in_(
                select(Course.id).where(Course.semester_id.in_(scope.semester_ids))
            )
        )
    if scope.doc_types:
        statement = statement.where(Document.doc_type.in_(scope.doc_types))
    return statement


def eligible_version_ids(session: Session, scope: Scope) -> list[str]:
    """返回可参与检索的版本 ID 列表。

    Args:
        session: 数据库会话。
        scope: 检索范围。

    Returns:
        版本 ID 列表（可能为空）。
    """
    return list(session.scalars(eligible_versions_statement(scope)).all())


def is_version_eligible(session: Session, *, user_id: str, version_id: str) -> bool:
    """判断单个版本当前是否可参与检索（后置过滤用，INV-3 第 3 层）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        version_id: 版本 ID。

    Returns:
        是否可检索。
    """
    statement = eligible_versions_statement(Scope(user_id=user_id)).where(
        DocumentVersion.id == version_id
    )
    return session.scalar(statement) is not None


# ---------------------------------------------------------------------------
# 文本块查询（U-06）
# ---------------------------------------------------------------------------


def load_chunk_refs(
    session: Session,
    *,
    user_id: str,
    chunk_ids: list[str],
) -> dict[str, ChunkRef]:
    """按 ID 批量加载块引用（含定位与冗余名称）。

    ★ 只返回属于当前用户的块；其余静默丢弃（调用方据此判定引用非法）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        chunk_ids: 块 ID 列表。

    Returns:
        块 ID → ChunkRef。
    """
    if not chunk_ids:
        return {}
    rows = session.execute(
        select(
            Chunk.id,
            Chunk.version_id,
            Chunk.content,
            Chunk.parent_id,
            Chunk.page_start,
            Chunk.page_end,
            Chunk.para_start,
            Chunk.section_path,
            Chunk.char_offset_start,
            Document.id,
            Document.title,
            Document.doc_type,
            Document.course_id,
            DocumentVersion.version_no,
            Semester.id,
            Semester.name,
            Course.name,
        )
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Chunk.id.in_(chunk_ids), Chunk.user_id == user_id)
    ).all()

    result: dict[str, ChunkRef] = {}
    for row in rows:
        (
            chunk_id,
            version_id,
            content,
            parent_id,
            page_start,
            page_end,
            para_start,
            section_path,
            char_offset_start,
            document_id,
            document_title,
            doc_type,
            course_id,
            version_no,
            semester_id,
            semester_name,
            course_name,
        ) = row
        result[chunk_id] = ChunkRef(
            chunk_id=chunk_id,
            version_id=version_id,
            document_id=document_id,
            semester_id=semester_id,
            course_id=course_id,
            content=content,
            parent_id=parent_id,
            page_start=page_start,
            page_end=page_end,
            para_start=para_start,
            section_path=section_path,
            document_title=document_title,
            semester_name=semester_name,
            course_name=course_name,
            doc_type=doc_type,
            version_no=int(version_no),
            char_offset_start=char_offset_start,
        )
    return result


def load_chunk_contents(session: Session, *, user_id: str, chunk_ids: list[str]) -> dict[str, str]:
    """按 ID 批量取块文本（BM25 语料构建用）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        chunk_ids: 块 ID 列表。

    Returns:
        块 ID → 文本。
    """
    if not chunk_ids:
        return {}
    rows = session.execute(
        select(Chunk.id, Chunk.content).where(Chunk.id.in_(chunk_ids), Chunk.user_id == user_id)
    ).all()
    return dict(rows)


def bm25_corpus_statement(scope: Scope) -> Select[tuple[str, str]]:
    """构造 BM25 语料查询（只含可检索版本下的**子块**）。

    ★ U-08：语料必须带 `user_id` 过滤，且只取 ready 版本的 child 块
      （父块不参与向量与 BM25 检索，见 03 §3.5）。

    Args:
        scope: 检索范围。

    Returns:
        (chunk_id, content) 的 Select。
    """
    eligible = eligible_versions_statement(scope)
    return select(Chunk.id, Chunk.content).where(
        Chunk.user_id == scope.user_id,
        Chunk.chunk_type == C.ChunkType.CHILD.value,
        Chunk.version_id.in_(eligible),
    )


# ---------------------------------------------------------------------------
# 引用快照（U-12）
# ---------------------------------------------------------------------------


def load_citation_snapshots(
    session: Session, *, user_id: str, citation_ids: list[str]
) -> dict[str, CitationSnapshot]:
    """按 ID 批量加载引用快照（用于历史引用展示）。

    ★ 快照字段不依赖 JOIN：即使原文已删，也能展示标题/课程/页码/原文片段。
      `file_available` 单独查询版本是否仍存在且文档未删除。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        citation_ids: 引用 ID 列表。

    Returns:
        引用 ID → CitationSnapshot。
    """
    if not citation_ids:
        return {}
    rows = session.execute(
        select(
            Citation.id,
            Citation.citation_index,
            Citation.document_id,
            Citation.version_id,
            Citation.chunk_id,
            Citation.document_title,
            Citation.semester_name,
            Citation.course_name,
            Citation.page_no,
            Citation.section_path,
            Citation.quote,
            Citation.relevance,
            Citation.is_valid,
        ).where(Citation.id.in_(citation_ids), Citation.user_id == user_id)
    ).all()

    snapshots: dict[str, CitationSnapshot] = {}
    version_ids = {row[3] for row in rows}
    available = _available_versions(session, user_id=user_id, version_ids=list(version_ids))

    for row in rows:
        (
            citation_id,
            citation_index,
            document_id,
            version_id,
            chunk_id,
            document_title,
            semester_name,
            course_name,
            page_no,
            section_path,
            quote,
            relevance,
            is_valid,
        ) = row
        snapshots[citation_id] = CitationSnapshot(
            citation_id=citation_id,
            citation_index=int(citation_index),
            document_id=document_id,
            version_id=version_id,
            chunk_id=chunk_id,
            document_title=document_title,
            semester_name=semester_name,
            course_name=course_name,
            page_no=page_no,
            section_path=section_path,
            quote=quote,
            relevance=relevance,
            is_valid=bool(is_valid),
            file_available=version_id in available,
            # ★ 恒为 not_checked：ID 合法不等于语义受支持
            semantic_support=SEMANTIC_SUPPORT_NOT_CHECKED,
        )
    return snapshots


def _available_versions(session: Session, *, user_id: str, version_ids: list[str]) -> set[str]:
    """判断哪些版本的文件仍可访问（版本存在且文档未删除）。"""
    if not version_ids:
        return set()
    rows = session.scalars(
        select(DocumentVersion.id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            DocumentVersion.id.in_(version_ids),
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
    ).all()
    return set(rows)


# ---------------------------------------------------------------------------
# 资料状态与版本关系（U-03 / U-05）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DocumentStatusSnapshot:
    """资料状态快照（供智能体判断"是否有可用资料"）。

    Attributes:
        document_id: 文档 ID。
        title: 标题。
        doc_type: 类型。
        course_id: 课程 ID。
        course_name: 课程名。
        semester_id: 学期 ID。
        semester_name: 学期名。
        current_version_id: 当前版本 ID。
        version_status: 当前版本状态。
        chunk_count: 子块数。
        deleted: 是否已删除。
        searchable: 当前是否可参与检索（INV-3 综合判定）。
    """

    document_id: str
    title: str
    doc_type: str
    course_id: str
    course_name: str | None
    semester_id: str | None
    semester_name: str | None
    current_version_id: str | None
    version_status: str | None
    chunk_count: int
    deleted: bool
    searchable: bool


def list_document_status(
    session: Session,
    *,
    user_id: str,
    course_ids: list[str] | None = None,
    limit: int = 200,
) -> list[DocumentStatusSnapshot]:
    """列出资料及其当前可检索状态。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        course_ids: 限定课程。
        limit: 返回上限（防止智能体一次拉取过多）。

    Returns:
        资料状态快照列表。
    """
    statement = (
        select(
            Document.id,
            Document.title,
            Document.doc_type,
            Document.course_id,
            Course.name,
            Semester.id,
            Semester.name,
            Document.current_version_id,
            DocumentVersion.status,
            DocumentVersion.chunk_count,
            Document.deleted_at,
        )
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
        .where(Document.user_id == user_id)
        .order_by(Document.created_at.desc())
        .limit(limit)
    )
    if course_ids:
        statement = statement.where(Document.course_id.in_(course_ids))

    result: list[DocumentStatusSnapshot] = []
    for row in session.execute(statement).all():
        (
            document_id,
            title,
            doc_type,
            course_id,
            course_name,
            semester_id,
            semester_name,
            current_version_id,
            version_status,
            chunk_count,
            deleted_at,
        ) = row
        deleted = deleted_at is not None
        searchable = (
            not deleted
            and version_status == C.DocumentStatus.READY.value
            and int(chunk_count or 0) > 0
        )
        result.append(
            DocumentStatusSnapshot(
                document_id=document_id,
                title=title,
                doc_type=doc_type,
                course_id=course_id,
                course_name=course_name,
                semester_id=semester_id,
                semester_name=semester_name,
                current_version_id=current_version_id,
                version_status=version_status,
                chunk_count=int(chunk_count or 0),
                deleted=deleted,
                searchable=searchable,
            )
        )
    return result


@dataclass(frozen=True)
class VersionPair:
    """版本关系（供版本对比与 evolves_to 判定）。

    Attributes:
        document_id: 文档 ID。
        base_version_id: 基线版本。
        target_version_id: 目标版本。
        base_version_no: 基线版本号。
        target_version_no: 目标版本号。
    """

    document_id: str
    base_version_id: str
    target_version_id: str
    base_version_no: int
    target_version_no: int


def latest_version_pair(session: Session, *, user_id: str, document_id: str) -> VersionPair | None:
    """取文档"最新两版"的关系；不足两版返回 None。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        document_id: 文档 ID。

    Returns:
        VersionPair 或 None（对应契约 422 `SINGLE_VERSION`）。
    """
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        return None
    versions = session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_no.desc())
        .limit(2)
    ).all()
    if len(versions) < 2:
        return None
    target, base = versions[0], versions[1]
    return VersionPair(
        document_id=document.id,
        base_version_id=base.id,
        target_version_id=target.id,
        base_version_no=base.version_no,
        target_version_no=target.version_no,
    )


# ---------------------------------------------------------------------------
# 知识图谱查询入口（U-13 ~ U-17）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConceptSummary:
    """概念摘要（供图谱与时间线）。

    Attributes:
        concept_id: 概念 ID。
        name: 规范名。
        category: 分类。
        semester_span: 出现的不同学期数。
        document_count: 出现的文档数。
        occurrence_count: 出现次数。
        importance: 重要性（0~1）。
    """

    concept_id: str
    name: str
    category: str | None
    semester_span: int
    document_count: int
    occurrence_count: int
    importance: float


def list_concepts(
    session: Session,
    *,
    user_id: str,
    keyword: str | None = None,
    limit: int = 100,
) -> list[ConceptSummary]:
    """概念列表（**只读**；阶段六概念表为空时如实返回空列表）。

    ★ 禁止在此返回阶段五的合成图谱数据冒充真实抽取结果。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        keyword: 按名称模糊搜索。
        limit: 返回上限。

    Returns:
        概念摘要列表。
    """
    statement = (
        select(
            Concept.id,
            Concept.name,
            Concept.category,
            Concept.semester_span,
            Concept.document_count,
            Concept.occurrence_count,
            Concept.importance,
        )
        .where(Concept.user_id == user_id)
        .order_by(Concept.importance.desc(), Concept.name.asc())
        .limit(limit)
    )
    if keyword:
        statement = statement.where(Concept.name.like(f"%{keyword.strip()}%", escape="\\"))

    return [
        ConceptSummary(
            concept_id=row[0],
            name=row[1],
            category=row[2],
            semester_span=int(row[3]),
            document_count=int(row[4]),
            occurrence_count=int(row[5]),
            importance=float(row[6]),
        )
        for row in session.execute(statement).all()
    ]


@dataclass(frozen=True)
class ConceptTimelineEntry:
    """概念时间线条目（概念在某学期/课程/文档中的出现）。

    Attributes:
        semester_id: 学期 ID。
        semester_name: 学期名。
        course_id: 课程 ID。
        course_name: 课程名。
        document_id: 文档 ID。
        document_title: 文档标题。
        occurrence_count: 该组合下的出现次数。
    """

    semester_id: str
    semester_name: str | None
    course_id: str
    course_name: str | None
    document_id: str
    document_title: str
    occurrence_count: int


def concept_timeline(
    session: Session, *, user_id: str, concept_id: str
) -> list[ConceptTimelineEntry]:
    """概念时间线（按学期 → 课程 → 文档聚合）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        concept_id: 概念 ID。

    Returns:
        时间线条目列表（概念不存在或未抽取时为空）。
    """
    rows = session.execute(
        select(
            Semester.id,
            Semester.name,
            Course.id,
            Course.name,
            Document.id,
            Document.title,
        )
        .select_from(ConceptOccurrence)
        .join(DocumentVersion, DocumentVersion.id == ConceptOccurrence.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(Course, Course.id == ConceptOccurrence.course_id)
        .join(Semester, Semester.id == ConceptOccurrence.semester_id)
        .where(
            ConceptOccurrence.user_id == user_id,
            ConceptOccurrence.concept_id == concept_id,
        )
        .group_by(Semester.id, Semester.name, Course.id, Course.name, Document.id, Document.title)
        .order_by(Semester.start_date.asc(), Course.name.asc())
    ).all()

    return [
        ConceptTimelineEntry(
            semester_id=row[0],
            semester_name=row[1],
            course_id=row[2],
            course_name=row[3],
            document_id=row[4],
            document_title=row[5],
            occurrence_count=1,
        )
        for row in rows
    ]


def relation_count(session: Session, *, user_id: str) -> int:
    """当前用户的知识关系总数（图谱接口与统计复用）。"""
    from sqlalchemy import func

    return int(
        session.scalar(
            select(func.count(KnowledgeRelation.id)).where(KnowledgeRelation.user_id == user_id)
        )
        or 0
    )


__all__ = [
    "CITATION_STATUS_INVALID",
    "CITATION_STATUS_VALID",
    "SEMANTIC_SUPPORT_NOT_CHECKED",
    "ChunkRef",
    "CitationSnapshot",
    "ConceptSummary",
    "ConceptTimelineEntry",
    "DocumentStatusSnapshot",
    "Scope",
    "VersionPair",
    "bm25_corpus_statement",
    "concept_timeline",
    "eligible_version_ids",
    "eligible_versions_statement",
    "is_version_eligible",
    "latest_version_pair",
    "list_concepts",
    "list_document_status",
    "load_chunk_contents",
    "load_chunk_refs",
    "load_citation_snapshots",
    "relation_count",
]
