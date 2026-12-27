"""Evidence-based P0 concepts, relations, timeline and Cytoscape graph reads."""

from __future__ import annotations

import math
import threading
import unicodedata
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.logging import get_logger
from app.models import (
    Chunk,
    Concept,
    ConceptAlias,
    ConceptOccurrence,
    Course,
    Document,
    DocumentVersion,
    KnowledgeRelation,
    Semester,
)
from app.rag.retrieval.history_scope import HistoryScope
from app.schemas.knowledge import (
    ConceptDetail,
    ConceptListResponse,
    ConceptModel,
    ConceptPeer,
    ConceptRelationEvidence,
    ConceptTimeline,
    ConceptTimelineItem,
    KnowledgeAxes,
    RelationDetail,
)
from app.utils.ids import make_concept_id, new_uuid
from app.utils.time import utc_now_iso

logger = get_logger(__name__)

_graph_lock = threading.RLock()


def _scope_version_condition(scope: HistoryScope | None) -> Any:
    """SQL condition for graph evidence scope.

    ``None``/current-only is the default for graph reads. Explicit history is
    strictly the already-validated whitelist; it never silently widens.
    """
    if scope is not None and scope.include_history:
        return DocumentVersion.id.in_(list(scope.version_ids))
    return DocumentVersion.id == Document.current_version_id


# P0 deterministic terminology: explicit semantic identity only, no embedding
# similarity merging. Terms are normalized by NFKC + casefold + punctuation/space
# removal. If a team adds aliases, they must be explicit and reviewed here (or
# via ConceptAlias rows marked manual). This small starter dictionary is not an
# ML extractor nor a complete ontology.
BASE_TERMS: dict[str, str] = {
    "梯度下降": "梯度下降",
    "梯度下降法": "梯度下降",
    "gradient descent": "梯度下降",
    "导数": "导数",
    "derivative": "导数",
    "梯度": "梯度",
    "gradient": "梯度",
    "向量": "向量",
    "线性代数": "线性代数",
    "矩阵": "矩阵",
    "matrix": "矩阵",
    "矩阵乘法": "矩阵乘法",
    "矩阵分解": "矩阵分解",
    "奇异值分解": "奇异值分解",
    "SVD": "奇异值分解",
    "贝叶斯公式": "贝叶斯公式",
    "贝叶斯定理": "贝叶斯公式",
    "概率": "概率",
    "条件概率": "条件概率",
    "期望": "期望",
    "方差": "方差",
    "标准差": "标准差",
    "极限": "极限",
    "微积分": "微积分",
    "积分": "积分",
    "偏导数": "偏导数",
    "损失函数": "损失函数",
    "学习率": "学习率",
    "线性回归": "线性回归",
    "概率论": "概率论",
    "机器学习": "机器学习",
    "优化": "优化",
    "最优化": "优化",
    "二叉树": "二叉树",
    "二叉搜索树": "二叉搜索树",
    "哈希表": "哈希表",
    "堆": "堆",
    "栈": "栈",
    "队列": "队列",
    "图": "图",
    "排序": "排序",
    "快速排序": "快速排序",
    "动态规划": "动态规划",
    "递归": "递归",
    "时间复杂度": "时间复杂度",
    "空间复杂度": "空间复杂度",
    "算法": "算法",
    "最短路径": "最短路径",
    "图的遍历": "图的遍历",
    "广度优先搜索": "广度优先搜索",
    "深度优先搜索": "深度优先搜索",
    "BFS": "广度优先搜索",
    "DFS": "深度优先搜索",
    "Dijkstra": "最短路径",
    "关系": "关系",
    "关系代数": "关系代数",
    "SQL": "SQL",
    "范式": "范式",
    "第一范式": "第一范式",
    "第二范式": "第二范式",
    "第三范式": "第三范式",
    "函数依赖": "函数依赖",
    "主键": "主键",
    "外键": "外键",
    "事务": "事务",
    "ACID": "事务",
    "索引": "索引",
    "数据库": "数据库",
    "数据库原理": "数据库",
    "实体关系模型": "实体关系模型",
    "神经网络": "神经网络",
    "反向传播": "反向传播",
    "激活函数": "激活函数",
    "过拟合": "过拟合",
    "正则化": "正则化",
    "交叉熵": "交叉熵",
    "卷积": "卷积",
    "熵": "熵",
    "抽样": "抽样",
    "随机变量": "随机变量",
    "假设检验": "假设检验",
    "最大似然估计": "最大似然估计",
    "大数定律": "大数定律",
    "中心极限定理": "中心极限定理",
    "条件": "条件",
    "变量": "变量",
    "函数": "函数",
    "积分定理": "积分定理",
    "程序设计": "程序设计",
    "循环": "循环",
    "分支": "分支",
    "数组": "数组",
    "指针": "指针",
    "结构体": "结构体",
    "链表": "链表",
    "文件": "文件",
    "异常处理": "异常处理",
    "面向对象": "面向对象",
    "操作系统": "操作系统",
    "进程": "进程",
    "线程": "线程",
    "死锁": "死锁",
    "内存管理": "内存管理",
    "计算机网络": "计算机网络",
    "TCP": "TCP",
    "UDP": "UDP",
    "HTTP": "HTTP",
    "IP": "IP",
}


def normalize_concept(name: str) -> str:
    """NFKC/casefold and drop spaces/punctuation, preserving exact identity."""
    value = unicodedata.normalize("NFKC", name).casefold()
    return "".join(
        ch
        for ch in value
        if not ch.isspace() and not unicodedata.category(ch).startswith(("P", "S"))
    )


def normalized_key(user_id: str, normalized: str) -> str:
    """Namespaced key for the pre-existing global UNIQUE constraints.

    The stage 3/6 schema makes ``concepts.normalized_name`` and
    ``concept_aliases.alias_normalized`` globally unique. Two users may own the
    same learned term, so the persisted key is user-scoped while ``name``
    remains the display name. A later authorized schema migration should
    replace the global constraints with per-user uniques.
    """
    return f"{user_id}\u001f{normalized}"


def _alias_map() -> dict[str, str]:
    return {normalize_concept(k): v for k, v in BASE_TERMS.items() if normalize_concept(k)}


def _term_patterns() -> list[tuple[str, str, str]]:
    """Longer terms first, normalized at character level for punctuation freedom."""
    return sorted(
        [(k, normalize_concept(k), v) for k, v in _alias_map().items()],
        key=lambda item: len(item[1]),
        reverse=True,
    )


_PATTERNS = _term_patterns()
_ALIASES = _alias_map()


def _normalized_with_map(text: str) -> tuple[str, list[int]]:
    """Lowercase word letters are allowed while ignoring punctuation/space."""
    chars: list[str] = []
    positions: list[int] = []
    for index, ch in enumerate(text):
        value = unicodedata.normalize("NFKC", ch).casefold()
        for norm_char in value:
            if norm_char.isspace() or unicodedata.category(norm_char).startswith(("P", "S")):
                continue
            chars.append(norm_char)
            positions.append(index)
    return "".join(chars), positions


def extract_terms(text: str) -> list[tuple[str, int, int]]:
    """Greedy deterministic term matching with real character spans.

    Latin acronym terms must match whole letter/digit tokens, while Chinese
    terms can be matched in contiguous normalized text. Overlaps are resolved
    longest-first without allowing vector-similarity invented identities.
    """
    normalized, positions = _normalized_with_map(text)
    if not normalized:
        return []
    taken = [False] * len(normalized)
    found: list[tuple[str, int, int]] = []
    for raw, key, canonical in _PATTERNS:
        if not key:
            continue
        cursor = 0
        while (start := normalized.find(key, cursor)) >= 0:
            end = start + len(key)
            cursor = start + 1
            if any(taken[start:end]):
                continue
            # Keep Latin short tokens distinct from inside unrelated words.
            if raw.isascii() and raw.isalpha():
                left = normalized[start - 1] if start > 0 else ""
                right = normalized[end] if end < len(normalized) else ""
                if (left.isascii() and left.isalpha()) or (right.isascii() and right.isalpha()):
                    continue
            for n in range(start, end):
                taken[n] = True
            found.append((canonical, positions[start], positions[end - 1] + 1))
    found.sort(key=lambda item: (item[1], item[2]))
    return found


def matched_concepts(text: str) -> list[str]:
    """Unique canonical names matched in the order of their first occurrence."""
    return list(dict.fromkeys(name for name, _start, _end in extract_terms(text)))


def _eligible_chunk_rows(session: Session, *, user_id: str) -> list[Any]:
    """Only owned READY versions of non-deleted documents can become evidence."""
    return list(
        session.execute(
            select(
                Chunk.id,
                Chunk.content,
                Chunk.version_id,
                Document.id,
                Document.title,
                Course.id,
                Course.name,
                Semester.id,
                Semester.name,
                Semester.start_date,
                Semester.end_date,
                Semester.academic_year,
                Semester.term_no,
                Chunk.page_start,
                Chunk.section_path,
                Document.doc_type,
                DocumentVersion.file_ext,
                Chunk.parent_id,
            )
            .select_from(Chunk)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Course, Course.id == Document.course_id)
            .join(Semester, Semester.id == Course.semester_id)
            .where(
                Chunk.user_id == user_id,
                Document.user_id == user_id,
                DocumentVersion.user_id == user_id,
                Course.user_id == user_id,
                Semester.user_id == user_id,
                Document.deleted_at.is_(None),
                DocumentVersion.status == C.DocumentStatus.READY.value,
                DocumentVersion.id == Document.current_version_id,
                Chunk.chunk_type == "child",
                Chunk.parent_id.is_not(None),
            )
            .order_by(Chunk.id.asc())
        ).all()
    )


def _get_or_create_concept(session: Session, *, user_id: str, name: str) -> Concept:
    normalized = normalize_concept(name)
    key = normalized_key(user_id, normalized)
    concept = session.scalar(
        select(Concept).where(Concept.user_id == user_id, Concept.normalized_name == key)
    )
    if concept is not None:
        return concept
    concept = Concept(
        id=make_concept_id(),
        user_id=user_id,
        name=name,
        normalized_name=key,
        category="concept",
        **{"description": None},
    )
    session.add(concept)
    session.flush()
    for alias in sorted(
        {
            raw
            for raw, value in BASE_TERMS.items()
            if value == name and normalize_concept(raw) != normalized
        }
    ):
        alias_norm = normalized_key(user_id, normalize_concept(alias))
        if session.scalar(
            select(ConceptAlias.id).where(
                ConceptAlias.user_id == user_id, ConceptAlias.alias_normalized == alias_norm
            )
        ):
            continue
        session.add(
            ConceptAlias(
                id=new_uuid(),
                user_id=user_id,
                concept_id=concept.id,
                alias=alias,
                alias_normalized=alias_norm,
                merge_method="manual",
            )
        )
    return concept


def _stats(
    session: Session,
    *,
    user_id: str,
    concept_ids: list[str],
    scope: HistoryScope | None = None,
) -> dict[str, dict[str, Any]]:
    if not concept_ids:
        return {}
    rows = session.execute(
        select(
            ConceptOccurrence.concept_id,
            func.count(ConceptOccurrence.id),
            func.count(func.distinct(Document.id)),
            func.count(func.distinct(Course.semester_id)),
        )
        .select_from(ConceptOccurrence)
        .join(Chunk, Chunk.id == ConceptOccurrence.chunk_id)
        .join(DocumentVersion, DocumentVersion.id == ConceptOccurrence.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(Course, Course.id == Document.course_id)
        .where(
            ConceptOccurrence.user_id == user_id,
            ConceptOccurrence.concept_id.in_(concept_ids),
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            DocumentVersion.status == C.DocumentStatus.READY.value,
            _scope_version_condition(scope),
        )
        .group_by(ConceptOccurrence.concept_id)
    ).all()
    return {
        row[0]: {
            "occurrence_count": int(row[1]),
            "document_count": int(row[2]),
            "semester_span": int(row[3]),
        }
        for row in rows
    }


def _refresh_stats(session: Session, *, user_id: str, concept_ids: list[str]) -> None:
    stats = _stats(session, user_id=user_id, concept_ids=concept_ids)
    for cid in concept_ids:
        concept = session.get(Concept, cid)
        if concept is None or concept.user_id != user_id:
            continue
        value = stats.get(cid, {"occurrence_count": 0, "document_count": 0, "semester_span": 0})
        concept.occurrence_count = value["occurrence_count"]
        concept.document_count = value["document_count"]
        concept.semester_span = value["semester_span"]
        # Deterministic, bounded metadata. It is not an AI confidence score.
        # No occurrence => 0. More distinct sources/terms give only a simple
        # capped visibility weight used for ordering, not a factual truth signal.
        concept.importance = round(
            min(1.0, (value["semester_span"] * 0.25 + value["document_count"] * 0.15) / 2.0), 6
        )


def refresh_user_concepts(session: Session, *, user_id: str) -> list[str]:
    """Rebuild P0 deterministic concepts/occurrences for READY child chunks.

    Only explicit term matches create nodes. We never call an LLM per chunk and
    never use embeddings to merge concepts. Existing snapshots on citations are
    independent; only derived graph rows for non-READY/deleted data are removed.
    """
    with _graph_lock:
        rows = _eligible_chunk_rows(session, user_id=user_id)
        concept_cache: dict[str, Concept] = {}
        touched: dict[str, int] = {}
        dict(
            session.execute(
                select(Course.id, Course.semester_id).where(Course.user_id == user_id)
            ).all()
        )
        for row in rows:
            content = row[1]
            terms = matched_concepts(content)
            for name in terms:
                concept = concept_cache.get(name) or _get_or_create_concept(
                    session, user_id=user_id, name=name
                )
                concept_cache[name] = concept
                touched[concept.id] = touched.get(concept.id, 0) + 1
                existing = session.scalar(
                    select(ConceptOccurrence).where(
                        ConceptOccurrence.concept_id == concept.id,
                        ConceptOccurrence.chunk_id == row[0],
                    )
                )
                if existing is None:
                    session.add(
                        ConceptOccurrence(
                            id=new_uuid(),
                            user_id=user_id,
                            concept_id=concept.id,
                            chunk_id=row[0],
                            version_id=row[2],
                            semester_id=row[7],
                            course_id=row[5],
                            occurrence_weight=1.0,
                            extract_method="keyword",
                        )
                    )
                elif (
                    existing.version_id != row[2]
                    or existing.course_id != row[5]
                    or existing.semester_id != row[7]
                ):
                    # A chunk unique key may persist while version/course metadata
                    # changed; never return stale dimensions from old occurrences.
                    existing.version_id = row[2]
                    existing.course_id = row[5]
                    existing.semester_id = row[7]
        session.flush()
        if touched:
            valid_versions = {row[0]: row[2] for row in rows}
            # Remove only derived rows owned by this user that no longer point
            # at an eligible READY child version. Never touch citations.
            occurrences = session.scalars(
                select(ConceptOccurrence).where(ConceptOccurrence.user_id == user_id)
            ).all()
            for occurrence in occurrences:
                if valid_versions.get(occurrence.chunk_id) != occurrence.version_id:
                    session.delete(occurrence)
            _refresh_stats(session, user_id=user_id, concept_ids=list(touched))
        # Rebuild all relation rows for the user's derived graph from exact
        # same-child co-occurrence. related_to is symmetric semantically; store
        # one canonical (source<target) edge. No prerequisite is inferred here.
        pairs: dict[tuple[str, str], list[Any]] = {}
        {c.id: c for c in concept_cache.values()}
        for row in rows:
            terms = [
                concept_cache[name] for name in matched_concepts(row[1]) if name in concept_cache
            ]
            for i, source in enumerate(terms):
                for target in terms[i + 1 :]:
                    if source.id == target.id:
                        continue
                    a, b = sorted((source, target), key=lambda c: c.id)
                    pairs.setdefault((a.id, b.id), []).append((row, a, b))
        # Remove auto-derived relation rows that no longer have evidence.
        prior_relations = session.scalars(
            select(KnowledgeRelation).where(
                KnowledgeRelation.user_id == user_id,
                KnowledgeRelation.judge_method.in_(("rule", "cooccurrence")),
            )
        ).all()
        keep_keys: set[tuple[str, str, str]] = set()
        for (a_id, b_id), evidence_rows in pairs.items():
            relation_type = C.RelationType.RELATED_TO.value
            keep_keys.add((a_id, b_id, relation_type))
            relation = session.scalar(
                select(KnowledgeRelation).where(
                    KnowledgeRelation.user_id == user_id,
                    KnowledgeRelation.source_concept_id == a_id,
                    KnowledgeRelation.target_concept_id == b_id,
                    KnowledgeRelation.relation_type == relation_type,
                )
            )
            if relation is None:
                relation = KnowledgeRelation(
                    id=new_uuid(),
                    user_id=user_id,
                    source_concept_id=a_id,
                    target_concept_id=b_id,
                    relation_type=relation_type,
                    confidence=0.0,
                    judge_method="rule",
                    evidence_chunk_id=None,
                    evidence_quote=None,
                    cross_semester=False,
                    cross_course=False,
                )
                session.add(relation)
            evidence_row, _a, _b = evidence_rows[0]
            relation.evidence_chunk_id = evidence_row[0]
            relation.evidence_quote = evidence_row[1][:300]
            relation.judge_method = "rule"
            # No fabricated probability: 0 is an explicit "not calibrated"
            # placeholder in the legacy NOT NULL column; P0 read APIs expose
            # confidence=None and judge_method=rule alongside evidence.
            relation.confidence = 0.0
            semesters = {r[0][7] for r in evidence_rows}
            courses = {r[0][5] for r in evidence_rows}
            relation.cross_semester = int(len(semesters) > 1)
            relation.cross_course = int(len(courses) > 1)
        session.flush()
        for relation in prior_relations:
            key = (relation.source_concept_id, relation.target_concept_id, relation.relation_type)
            if key not in keep_keys:
                session.delete(relation)
        session.flush()
        return sorted(touched)


def refresh_user_concepts_safely(session: Session, *, user_id: str) -> bool:
    """Best-effort derived-graph refresh inside a savepoint.

    Indexing/README/delete state is authoritative; a concept refresh failure
    must not roll back a successfully verified index or block deletion. The
    savepoint prevents partial derived rows from leaking into the caller.
    """
    try:
        with session.begin_nested():
            refresh_user_concepts(session, user_id=user_id)
        return True
    except Exception as exc:
        logger.warning(
            "概念/图谱派生刷新失败，保留权威资料状态 user=%s type=%s",
            user_id,
            type(exc).__name__,
        )
        return False


def _peer(concept: Concept) -> ConceptPeer:
    return ConceptPeer(id=concept.id, name=concept.name)


def _model(concept: Concept, stats: dict[str, Any] | None, aliases: list[str]) -> ConceptModel:
    values = stats or {}
    return ConceptModel(
        id=concept.id,
        name=concept.name,
        normalized_name=concept.normalized_name,
        category=concept.category,
        description=concept.description,
        semester_span=int(values.get("semester_span", 0)),
        document_count=int(values.get("document_count", 0)),
        occurrence_count=int(values.get("occurrence_count", 0)),
        importance=float(values.get("importance", 0.0)),
        aliases=aliases,
    )


def _aliases_for(session: Session, concept_ids: list[str]) -> dict[str, list[str]]:
    if not concept_ids:
        return {}
    result: dict[str, list[str]] = {}
    for concept_id, alias in session.execute(
        select(ConceptAlias.concept_id, ConceptAlias.alias).where(
            ConceptAlias.concept_id.in_(concept_ids)
        )
    ).all():
        result.setdefault(concept_id, []).append(alias)
    return result


def _owned_concept(session: Session, *, user_id: str, concept_id: str) -> Concept | None:
    return session.scalar(
        select(Concept).where(Concept.id == concept_id, Concept.user_id == user_id)
    )


def _scope_allows_source(
    session: Session,
    *,
    user_id: str,
    document_id: str | None,
    version_id: str | None,
    scope: HistoryScope | None,
) -> bool:
    if not version_id:
        return False
    if scope is not None and scope.include_history:
        return version_id in scope.version_ids
    from app.rag.citation.service import citation_version_is_current

    return (
        citation_version_is_current(
            session, user_id=user_id, document_id=document_id, version_id=version_id
        )
        is True
    )


def _evidence(
    session: Session,
    relation: KnowledgeRelation,
    *,
    scope: HistoryScope | None = None,
) -> ConceptRelationEvidence | None:
    """Resolve relation evidence under ownership/READY, else return safe snapshot."""
    if relation.evidence_chunk_id:
        from app.rag.citation.service import locate_source

        location = locate_source(
            session, user_id=relation.user_id, chunk_id=relation.evidence_chunk_id
        )
        if location is not None and not _scope_allows_source(
            session,
            user_id=relation.user_id,
            document_id=location.document_id,
            version_id=location.version_id,
            scope=scope,
        ):
            # A readable but out-of-scope version must not fall through to the
            # persisted quote snapshot below: that would re-leak history.
            return None
        if location is not None:
            return ConceptRelationEvidence(
                chunk_id=location.chunk_id,
                document_id=location.document_id,
                version_id=location.version_id,
                version_no=location.version_no,
                document_title=location.document_title,
                semester_id=location.semester_id,
                semester_name=location.semester_name,
                course_id=location.course_id,
                course_name=location.course_name,
                page_no=location.page_no,
                section_path=location.section_path,
                quote=location.quote,
                is_valid=location.is_valid,
                file_available=location.file_available,
            )
    if relation.evidence_chunk_id and relation.judge_method == "manual":
        # Persisted manual evidence may refer to a real source snapshot even if
        # the document was later deleted; do not drop this provenance.
        from app.rag.citation.service import locate_source

        location = locate_source(
            session, user_id=relation.user_id, chunk_id=relation.evidence_chunk_id
        )
        # Never upgrade an invalid/deleted pointer to usable current evidence.
        source_snapshot = (
            location
            if location is not None
            and location.is_valid
            and _scope_allows_source(
                session,
                user_id=relation.user_id,
                document_id=location.document_id,
                version_id=location.version_id,
                scope=scope,
            )
            else None
        )
        if source_snapshot is not None:
            return ConceptRelationEvidence(
                chunk_id=source_snapshot.chunk_id,
                document_id=source_snapshot.document_id,
                version_id=source_snapshot.version_id,
                version_no=source_snapshot.version_no,
                document_title=source_snapshot.document_title,
                semester_id=source_snapshot.semester_id,
                semester_name=source_snapshot.semester_name,
                course_id=source_snapshot.course_id,
                course_name=source_snapshot.course_name,
                page_no=source_snapshot.page_no,
                section_path=source_snapshot.section_path,
                quote=relation.evidence_quote or source_snapshot.quote,
                is_valid=True,
                file_available=source_snapshot.file_available,
            )
    if relation.evidence_quote:
        return ConceptRelationEvidence(
            chunk_id=relation.evidence_chunk_id,
            quote=relation.evidence_quote,
            is_valid=False,
            file_available=False,
        )
    return None


def relation_detail(
    session: Session,
    *,
    user_id: str,
    relation: KnowledgeRelation,
    scope: HistoryScope | None = None,
) -> RelationDetail | None:
    source = _owned_concept(session, user_id=user_id, concept_id=relation.source_concept_id)
    target = _owned_concept(session, user_id=user_id, concept_id=relation.target_concept_id)
    if source is None or target is None:
        return None
    evidence = _evidence(session, relation, scope=scope)
    confidence = None if relation.judge_method in {"rule", "cooccurrence"} else relation.confidence
    # A prerequisite's evidence pointer may become NULL via ON DELETE SET NULL
    # after source deletion. We never present such a row as evidenced/current;
    # the database CHECK is only checked at mutation time and cannot retroactively
    # forbid SET NULL. This read boundary reports its invalidity honestly.
    return RelationDetail(
        id=relation.id,
        source=_peer(source),
        target=_peer(target),
        relation_type=relation.relation_type,
        confidence=confidence,
        judge_method=relation.judge_method,
        cross_semester=bool(relation.cross_semester),
        cross_course=bool(relation.cross_course),
        evidence=evidence,
        created_at=relation.created_at,
    )


def get_relation(session: Session, *, user_id: str, relation_id: str) -> RelationDetail | None:
    relation = session.scalar(
        select(KnowledgeRelation).where(
            KnowledgeRelation.id == relation_id, KnowledgeRelation.user_id == user_id
        )
    )
    return (
        relation_detail(session, user_id=user_id, relation=relation)
        if relation is not None
        else None
    )


def _relations_for(
    session: Session, *, user_id: str, concept_ids: set[str]
) -> list[KnowledgeRelation]:
    if not concept_ids:
        return []
    return list(
        session.scalars(
            select(KnowledgeRelation)
            .where(
                KnowledgeRelation.user_id == user_id,
                KnowledgeRelation.source_concept_id.in_(concept_ids),
                KnowledgeRelation.target_concept_id.in_(concept_ids),
            )
            .order_by(
                KnowledgeRelation.source_concept_id.asc(),
                KnowledgeRelation.target_concept_id.asc(),
                KnowledgeRelation.relation_type.asc(),
            )
        ).all()
    )


def list_concepts(
    session: Session,
    *,
    user_id: str,
    keyword: str | None = None,
    category: str | None = None,
    semester_id: str | None = None,
    min_importance: float | None = None,
    page: int = 1,
    page_size: int = 20,
    sort: str = "importance:desc",
) -> ConceptListResponse:
    """List only concepts owning eligible READY evidence for this user."""
    concepts = list(
        session.scalars(
            select(Concept).where(Concept.user_id == user_id).order_by(Concept.name.asc())
        ).all()
    )
    stats = _stats(session, user_id=user_id, concept_ids=[c.id for c in concepts])
    if semester_id:
        valid_ids = set(
            session.scalars(
                select(ConceptOccurrence.concept_id)
                .join(DocumentVersion, DocumentVersion.id == ConceptOccurrence.version_id)
                .join(Document, Document.id == DocumentVersion.document_id)
                .join(Course, Course.id == Document.course_id)
                .where(
                    ConceptOccurrence.user_id == user_id,
                    Document.user_id == user_id,
                    Document.deleted_at.is_(None),
                    DocumentVersion.status == C.DocumentStatus.READY.value,
                    DocumentVersion.id == Document.current_version_id,
                    Course.semester_id == semester_id,
                )
                .distinct()
            ).all()
        )
    else:
        valid_ids = set(stats)
    aliases = _aliases_for(session, [c.id for c in concepts])
    items = []
    for concept in concepts:
        if concept.id not in valid_ids:
            continue
        value = stats.get(concept.id, {})
        if (
            keyword
            and keyword.casefold() not in concept.name.casefold()
            and not any(
                keyword.casefold() in alias.casefold() for alias in aliases.get(concept.id, [])
            )
        ):
            continue
        if category and concept.category != category:
            continue
        importance = float(value.get("importance", 0.0))
        if min_importance is not None and importance < min_importance:
            continue
        items.append(_model(concept, value, aliases.get(concept.id, [])))
    # Whitelist sorting, stable name/id tie-breaker.
    field, _, direction = sort.partition(":")
    allowed = {"importance", "name", "occurrence_count", "semester_span", "document_count"}
    if field not in allowed or direction not in {"asc", "desc"}:
        raise ValueError("非法排序")
    reverse = direction == "desc"
    items.sort(key=lambda x: x.id)
    items.sort(key=lambda x: getattr(x, field), reverse=reverse)
    total = len(items)
    start = (page - 1) * page_size
    return ConceptListResponse(
        items=items[start : start + page_size],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size if page_size else 0,
    )


def concept_detail(session: Session, *, user_id: str, concept_id: str) -> ConceptDetail | None:
    concept = _owned_concept(session, user_id=user_id, concept_id=concept_id)
    if concept is None:
        return None
    stats = _stats(session, user_id=user_id, concept_ids=[concept.id]).get(concept.id)
    if not stats or stats["occurrence_count"] <= 0:
        return None
    aliases = _aliases_for(session, [concept.id]).get(concept.id, [])
    model = _model(concept, stats, aliases)
    semesters = list(
        session.execute(
            select(Semester.id, Semester.name)
            .join(Course, Course.semester_id == Semester.id)
            .join(Document, Document.course_id == Course.id)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .join(ConceptOccurrence, ConceptOccurrence.version_id == DocumentVersion.id)
            .where(
                ConceptOccurrence.user_id == user_id,
                ConceptOccurrence.concept_id == concept.id,
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                DocumentVersion.status == C.DocumentStatus.READY.value,
                DocumentVersion.id == Document.current_version_id,
            )
            .distinct()
            .order_by(Semester.start_date.asc(), Semester.name.asc())
        ).all()
    )
    relations = session.scalars(
        select(KnowledgeRelation)
        .where(
            KnowledgeRelation.user_id == user_id,
            (
                (KnowledgeRelation.source_concept_id == concept.id)
                | (KnowledgeRelation.target_concept_id == concept.id)
            ),
        )
        .order_by(KnowledgeRelation.id.asc())
    ).all()
    related = []
    for relation in relations:
        other_id = (
            relation.target_concept_id
            if relation.source_concept_id == concept.id
            else relation.source_concept_id
        )
        other = _owned_concept(session, user_id=user_id, concept_id=other_id)
        if other is None:
            continue
        if relation.judge_method in {"rule", "cooccurrence"} and not _evidence(session, relation):
            continue
        related.append(
            {
                "id": other.id,
                "name": other.name,
                "relation_type": relation.relation_type,
                "confidence": None
                if relation.judge_method in {"rule", "cooccurrence"}
                else relation.confidence,
                "direction": "out" if relation.source_concept_id == concept.id else "in",
                "relation_id": relation.id,
            }
        )
    return ConceptDetail(
        **model.model_dump(),
        semesters=[{"id": r[0], "name": r[1]} for r in semesters],
        related_concepts=related,
        created_at=concept.created_at,
        updated_at=concept.updated_at,
    )


def concept_timeline(
    session: Session,
    *,
    user_id: str,
    concept_id: str,
    scope: HistoryScope | None = None,
) -> ConceptTimeline | None:
    """Group requested concept's real occurrences by semester/course/doc.

    Each semester/course/document/occurrence keeps real citation-ready fields.
    Rows lacking current READY/deletion ownership are excluded at read time.
    """
    concept = _owned_concept(session, user_id=user_id, concept_id=concept_id)
    if concept is None:
        return None
    rows = session.execute(
        select(
            Semester.id,
            Semester.name,
            Semester.start_date,
            Semester.academic_year,
            Semester.term_no,
            Course.id,
            Course.name,
            Document.id,
            Document.title,
            Chunk.id,
            Chunk.page_start,
            Chunk.section_path,
            Chunk.content,
            DocumentVersion.file_ext,
            DocumentVersion.id,
            DocumentVersion.version_no,
            Chunk.parent_id,
            Document.course_id,
            ConceptOccurrence.version_id,
            ConceptOccurrence.course_id,
            ConceptOccurrence.semester_id,
        )
        .select_from(ConceptOccurrence)
        .join(Chunk, Chunk.id == ConceptOccurrence.chunk_id)
        .join(DocumentVersion, DocumentVersion.id == ConceptOccurrence.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            ConceptOccurrence.user_id == user_id,
            ConceptOccurrence.concept_id == concept.id,
            Chunk.user_id == user_id,
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            Course.user_id == user_id,
            Semester.user_id == user_id,
            Document.deleted_at.is_(None),
            DocumentVersion.status == C.DocumentStatus.READY.value,
            _scope_version_condition(scope),
            Chunk.chunk_type == "child",
        )
        .order_by(
            Semester.start_date.asc(),
            Semester.id.asc(),
            Course.name.asc(),
            Document.id.asc(),
            Chunk.id.asc(),
        )
    ).all()
    total = len(rows)
    if total == 0:
        return None
    semesters: dict[str, dict[str, Any]] = {}
    for row in rows:
        (
            semester_id,
            semester_name,
            start_date,
            academic_year,
            term_no,
            course_id,
            course_name,
            document_id,
            document_title,
            chunk_id,
            page,
            section,
            content,
            file_ext,
            version_id,
            version_no,
            parent_id,
            _document_course_id,
            occurrence_version_id,
            occurrence_course_id,
            occurrence_semester_id,
        ) = row
        if (
            occurrence_version_id != version_id
            or occurrence_course_id != course_id
            or occurrence_semester_id != semester_id
            or not file_ext
        ):
            continue
        term_key = (academic_year or "", int(term_no or 0), semester_id)
        sem = semesters.setdefault(
            semester_id,
            {
                "semester": {"id": semester_id, "name": semester_name, "start_date": start_date},
                "sort_key": term_key,
                "courses": {},
            },
        )
        course = sem["courses"].setdefault(
            course_id,
            {
                "course": {"id": course_id, "name": course_name},
                "documents": {},
            },
        )
        document = course["documents"].setdefault(
            document_id,
            {
                "document": {"id": document_id, "title": document_title},
                "occurrences": [],
            },
        )
        document["occurrences"].append(
            {
                "chunk_id": chunk_id,
                "page": page if file_ext == "pdf" else None,
                "section": section,
                "quote": content[:500],
                "document_id": document_id,
                "version_id": version_id,
                "version_no": version_no,
                "parent_id": parent_id,
                "file_ext": file_ext,
                "content": content,
                "char_offset_start": 0,
                "char_offset_end": len(content[:500]),
                "semester_id": semester_id,
                "semester_name": semester_name,
                "course_id": course_id,
                "course_name": course_name,
                "document_title": document_title,
            }
        )
    ordered = sorted(semesters.values(), key=lambda item: item["sort_key"])
    timeline = [
        ConceptTimelineItem(
            semester=item["semester"],
            courses=[
                {"course": c["course"], "documents": list(c["documents"].values())}
                for c in item["courses"].values()
            ],
        )
        for item in ordered
    ]
    earliest = None
    if ordered:
        history_scoped = bool(scope is not None and scope.include_history)
        earliest = {
            "semester": ordered[0]["semester"],
            "scope": (
                "explicit_authorized_versions_only"
                if history_scoped
                else "current_ready_library_query_visible"
            ),
            "note": (
                "仅本次后端校验通过的授权历史版本范围内可确认的最早学期（按学年、学期序号排序）。"
                if history_scoped
                else "当前资料库和查询范围内可确认的最早学期（按学年、学期序号排序）。"
            ),
        }
    return ConceptTimeline(
        concept=_peer(concept),
        cross_semester=len(ordered) > 1,
        timeline=timeline,
        total_occurrences=total,
        earliest_observed=earliest,
    )


def _axes_for(
    session: Session,
    *,
    user_id: str,
    concept_ids: list[str],
    query: str,
    scope: HistoryScope | None = None,
) -> list[KnowledgeAxes]:
    axes: list[KnowledgeAxes] = []
    for concept_id in concept_ids:
        concept = _owned_concept(session, user_id=user_id, concept_id=concept_id)
        timeline = concept_timeline(session, user_id=user_id, concept_id=concept_id, scope=scope)
        if concept is None or timeline is None:
            continue
        occurrences = [
            occ
            for term in timeline.timeline
            for course in term.courses
            for doc in course["documents"]
            for occ in doc["occurrences"]
        ]
        related = session.scalars(
            select(KnowledgeRelation)
            .where(
                KnowledgeRelation.user_id == user_id,
                (KnowledgeRelation.source_concept_id == concept.id)
                | (KnowledgeRelation.target_concept_id == concept.id),
            )
            .order_by(KnowledgeRelation.id.asc())
        ).all()
        details = []
        for relation in related:
            detail = relation_detail(session, user_id=user_id, relation=relation, scope=scope)
            if detail is not None and (
                detail.evidence is not None or detail.judge_method not in {"rule", "cooccurrence"}
            ):
                details.append(detail)
        semesters = [term.semester for term in timeline.timeline]
        axes.append(
            KnowledgeAxes(
                concept=_peer(concept),
                semesters=semesters,
                occurrences=occurrences,
                relations=details,
                timeline=timeline.timeline,
                earliest_observed=timeline.earliest_observed,
                total_occurrences=timeline.total_occurrences,
            )
        )
    return axes


def _organize_retrieval_trace(
    session: Session,
    *,
    user_id: str,
    query: str,
    hits: list[dict[str, Any]],
    mode: str,
    note: str = "",
    scope: HistoryScope | None = None,
) -> dict[str, Any]:
    """Revalidate hybrid hits against SQLite and organize by semester/course/doc."""
    requested = {}
    for hit in hits:
        if isinstance(hit, dict) and isinstance(hit.get("chunk_id"), str):
            requested.setdefault(hit["chunk_id"], hit)
    if not requested:
        history_scoped = bool(scope is not None and scope.include_history)
        return {
            "query": query,
            "mode": mode,
            "hits": [],
            "semesters": [],
            "cross_semester": False,
            "scope_note": (
                "仅本次后端校验通过的授权历史版本范围内真实片段；无命中不代表资料中不存在。"
                if history_scoped
                else "仅本次混合检索命中的真实 READY 当前版本片段；无命中不代表资料中不存在。"
            ),
            "note": note,
        }
    rows = session.execute(
        select(
            Semester.id,
            Semester.name,
            Semester.start_date,
            Semester.academic_year,
            Semester.term_no,
            Course.id,
            Course.name,
            Document.id,
            Document.title,
            Document.doc_type,
            DocumentVersion.id,
            DocumentVersion.version_no,
            DocumentVersion.file_ext,
            Chunk.id,
            Chunk.parent_id,
            Chunk.page_start,
            Chunk.section_path,
            Chunk.content,
            Chunk.content_hash,
        )
        .select_from(Chunk)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(
            Document,
            (Document.id == DocumentVersion.document_id)
            & (Document.user_id == DocumentVersion.user_id),
        )
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Chunk.id.in_(requested),
            Chunk.user_id == user_id,
            Chunk.chunk_type == "child",
            Chunk.parent_id.is_not(None),
            DocumentVersion.user_id == user_id,
            DocumentVersion.status == C.DocumentStatus.READY.value,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            _scope_version_condition(scope),
            Course.user_id == user_id,
            Semester.user_id == user_id,
        )
    ).all()
    actual = {row[13]: row for row in rows}
    normalized: list[dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        chunk_id = hit.get("chunk_id")
        row = actual.get(chunk_id)
        if row is None:
            continue
        if hit.get("document_id") not in {None, row[7]} or hit.get("version_id") not in {
            None,
            row[10],
        }:
            continue
        content = str(row[17])
        if not content.strip():
            continue
        metrics: dict[str, Any] = {}
        for key in (
            "rrf_score",
            "cosine_similarity",
            "cosine_distance",
            "bm25_score",
        ):
            value = hit.get(key)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
            ):
                metrics[key] = float(value)
        sources = hit.get("hit_sources")
        normalized.append(
            {
                "chunk_id": row[13],
                "parent_id": row[14],
                "content": content,
                "quote": content[:500],
                "char_offset_start": 0,
                "char_offset_end": len(content[:500]),
                "document_id": row[7],
                "document_title": row[8],
                "doc_type": row[9],
                "version_id": row[10],
                "version_no": int(row[11]),
                "file_ext": row[12],
                "semester_id": row[0],
                "semester_name": row[1],
                "semester_start_date": row[2],
                "academic_year": row[3],
                "term_no": row[4],
                "course_id": row[5],
                "course_name": row[6],
                "page": row[15] if row[12] == "pdf" else None,
                "page_no": row[15] if row[12] == "pdf" else None,
                "section": row[16],
                "section_path": row[16],
                "content_hash": row[18],
                "hit_sources": list(sources) if isinstance(sources, (list, tuple)) else [],
                "rrf_score": metrics.get("rrf_score"),
                "cosine_similarity": metrics.get("cosine_similarity"),
                "cosine_distance": metrics.get("cosine_distance"),
                "bm25_score": metrics.get("bm25_score"),
            }
        )
    normalized.sort(
        key=lambda item: (
            str(item.get("academic_year") or ""),
            int(item.get("term_no") or 0),
            item["semester_id"],
            item["course_name"],
            item["document_id"],
            item["chunk_id"],
        )
    )
    semesters: dict[str, dict[str, Any]] = {}
    for hit in normalized:
        sem = semesters.setdefault(
            hit["semester_id"],
            {
                "semester": {
                    "id": hit["semester_id"],
                    "name": hit["semester_name"],
                    "start_date": hit["semester_start_date"],
                },
                "sort_key": (
                    str(hit.get("academic_year") or ""),
                    int(hit.get("term_no") or 0),
                    hit["semester_id"],
                ),
                "courses": {},
            },
        )
        course = sem["courses"].setdefault(
            hit["course_id"],
            {"course": {"id": hit["course_id"], "name": hit["course_name"]}, "documents": {}},
        )
        document = course["documents"].setdefault(
            hit["document_id"],
            {
                "document": {
                    "id": hit["document_id"],
                    "title": hit["document_title"],
                    "doc_type": hit["doc_type"],
                },
                "occurrences": [],
            },
        )
        document["occurrences"].append(hit)
    ordered = sorted(semesters.values(), key=lambda item: item["sort_key"])
    timeline = [
        {
            "semester": item["semester"],
            "courses": [
                {"course": c["course"], "documents": list(c["documents"].values())}
                for c in item["courses"].values()
            ],
        }
        for item in ordered
    ]
    return {
        "query": query,
        "mode": mode,
        "hits": normalized,
        "timeline": timeline,
        "semesters": [item["semester"] for item in ordered],
        "cross_semester": len(ordered) > 1,
        "scope_note": (
            "仅本次混合检索命中的真实 READY 片段，并按所属学期排序；"
            "无命中或只命中一个学期不代表资料中不存在/最早出现，"
            "也不代表客观知识起源。不从此结果自动建立概念关系或先修关系。"
        ),
        "note": note,
    }


def trace_concepts(
    session: Session,
    *,
    user_id: str,
    query: str,
    top_n: int = 5,
    use_retrieval: bool | None = None,
    retrieval_hits: list[dict[str, Any]] | None = None,
    retrieval_top_n: int | None = None,
    provider: Any | None = None,
    store: Any | None = None,
    scope: HistoryScope | None = None,
) -> dict[str, Any]:
    """Trace real evidence via terms and/or hybrid retrieval; never fixed-only.

    Dictionary/graph matches are an enhancement. With no matched dictionary
    term, or with ``use_retrieval=True``, real current-READY hybrid retrieval
    supplies semester/course/document/child axes for any query phrase. The
    retrieval path never fabricates concept ids, related/prerequisite relations,
    history or an objective earliest date. ``retrieval_hits`` is injectable for
    deterministic evaluation/tests and is revalidated against SQLite.
    """
    names = matched_concepts(query)
    axes: list[KnowledgeAxes] = []
    retrieval: dict[str, Any] | None = None
    should_retrieve = (
        retrieval_hits is not None or use_retrieval is True or (use_retrieval is None and not names)
    )
    if should_retrieve:
        if retrieval_hits is not None:
            retrieval = _organize_retrieval_trace(
                session,
                user_id=user_id,
                query=query,
                hits=retrieval_hits,
                mode="provided",
                scope=scope,
            )
        else:
            from app.rag.retrieval.hybrid import RetrievalError, retrieve

            effective_retrieval_top_n = (
                retrieval_top_n if retrieval_top_n is not None else min(20, max(5, top_n * 2))
            )
            if not 1 <= int(effective_retrieval_top_n) <= 20:
                raise ValueError("retrieval_top_n 必须在 1..20")
            retrieve_kwargs: dict[str, Any] = {}
            if scope is not None:
                retrieve_kwargs["include_history"] = scope.include_history
                retrieve_kwargs["version_ids"] = (
                    list(scope.version_ids) if scope.include_history else None
                )
            try:
                hits, info = retrieve(
                    session,
                    user_id=user_id,
                    query=query,
                    mode="hybrid",
                    top_n=int(effective_retrieval_top_n),
                    provider=provider,
                    store=store,
                    **retrieve_kwargs,
                )
                mode = str(info.get("mode", "hybrid"))
                note = ""
            except RetrievalError as first_error:
                try:
                    hits, info = retrieve(
                        session,
                        user_id=user_id,
                        query=query,
                        mode="bm25",
                        top_n=int(effective_retrieval_top_n),
                        provider=provider,
                        store=store,
                        **retrieve_kwargs,
                    )
                    mode = "bm25_fallback"
                    note = (
                        "混合检索的向量路暂不可用，已如实回退到 BM25 真实检索；"
                        f"未返回向量相似度（原错误码 {first_error.code}）。"
                    )
                except RetrievalError as second_error:
                    hits, info = [], {}
                    mode = "unavailable"
                    note = (
                        "混合与 BM25 检索均暂不可用，未确认任何检索证据；"
                        f"错误码 {second_error.code}。"
                    )
            raw_hits = [
                hit.citation_evidence
                | {
                    "rrf_score": hit.rrf_score,
                    "hit_sources": list(hit.hit_sources),
                    "cosine_similarity": hit.cosine_similarity,
                    "cosine_distance": hit.cosine_distance,
                    "bm25_score": hit.bm25_score,
                    "file_ext": (hit.citation_evidence.get("doc_type") or ""),
                }
                for hit in hits
            ]
            retrieval = _organize_retrieval_trace(
                session,
                user_id=user_id,
                query=query,
                hits=raw_hits,
                mode=mode,
                note=note,
                scope=scope,
            )
            if isinstance(info, dict):
                retrieval["timing"] = info.get("timing", {})
                retrieval["eligible_children"] = int(info.get("eligible_children", 0))
    concept_ids = list(
        dict.fromkeys(
            session.scalars(
                select(Concept.id).where(
                    Concept.user_id == user_id,
                    Concept.normalized_name.in_(
                        [normalized_key(user_id, normalize_concept(name)) for name in names]
                    ),
                )
            ).all()
        )
    )
    if names:
        axes = _axes_for(
            session, user_id=user_id, concept_ids=concept_ids, query=query, scope=scope
        )[:top_n]
    all_ids = {axis.concept.id for axis in axes}
    relations: list[RelationDetail] = []
    if all_ids:
        for relation in _relations_for(session, user_id=user_id, concept_ids=all_ids):
            detail = relation_detail(session, user_id=user_id, relation=relation, scope=scope)
            if detail is None:
                continue
            if detail.judge_method in {"rule", "cooccurrence"} and detail.evidence is None:
                continue
            if (detail.judge_method == "rule" or relation.relation_type == "related_to") and not (
                {detail.source.id, detail.target.id} <= all_ids
            ):
                continue
            relations.append(detail)
    stats = _stats(session, user_id=user_id, concept_ids=list(all_ids), scope=scope)
    aliases = _aliases_for(session, list(all_ids))
    concepts = [
        _model(c, stats.get(c.id), aliases.get(c.id, []))
        for c in [_owned_concept(session, user_id=user_id, concept_id=cid) for cid in all_ids]
        if c is not None
    ]
    retrieval_hits_out = retrieval.get("hits", []) if retrieval else []
    if not axes and not retrieval_hits_out:
        result: dict[str, Any] = {
            "query": query,
            "concepts": [],
            "axes": [],
            "relations": [],
            "highlights": [],
            "total": 0,
        }
        if retrieval is not None:
            result["retrieval"] = retrieval
        return result
    axis_chunks = {
        occ["chunk_id"]
        for axis in axes
        for occ in axis.occurrences
        if isinstance(occ, dict) and occ.get("chunk_id")
    }
    retrieval_chunks = {hit["chunk_id"] for hit in retrieval_hits_out}
    legacy_total = sum(axis.total_occurrences for axis in axes)
    total = len(axis_chunks | retrieval_chunks) if retrieval is not None else legacy_total
    doc_ids: list[str] = []
    for axis in axes:
        for term in axis.timeline:
            for course in term.courses:
                for doc in course["documents"]:
                    doc_ids.append(doc["document"]["id"])
    if retrieval:
        doc_ids.extend(hit["document_id"] for hit in retrieval_hits_out)
    highlights = list(dict.fromkeys([*all_ids, *doc_ids]))
    result = {
        "query": query,
        "concepts": [c.model_dump() for c in concepts],
        "axes": [axis.model_dump() for axis in axes],
        "relations": [relation.model_dump() for relation in relations],
        "highlights": highlights,
        "total": total,
    }
    if retrieval is not None:
        result["retrieval"] = retrieval
    return result


def _node(
    node_id: str, label: str, kind: str, *, color: str, size: float = 28, **extra: Any
) -> dict[str, Any]:
    return {
        "data": {"id": node_id, "label": label, "type": kind, "color": color, "size": size, **extra}
    }


def _edge(
    source: str, target: str, kind: str, *, line_style: str = "solid", **extra: Any
) -> dict[str, Any]:
    return {
        "data": {
            "id": f"{kind}:{source}:{target}",
            "source": source,
            "target": target,
            "type": kind,
            "line_style": line_style,
            **extra,
        }
    }


def build_graph(
    session: Session,
    *,
    user_id: str,
    root_type: str,
    root_id: str | None,
    depth: int = 2,
    relation_types: list[str] | None = None,
    min_confidence: float = 0.4,
    max_nodes: int = 300,
    max_edges: int = 800,
    include_structural: bool = True,
) -> dict[str, Any]:
    """Scope graph by real entity IDs; never invent a root for empty overview."""
    if root_type not in {"semester", "course", "concept", "document", "overview"}:
        raise ValueError("root_type 非法")
    if root_type == "overview" and root_id is not None:
        raise ValueError("overview 不接受 root_id")
    if root_type != "overview" and not root_id:
        raise ValueError("root_id 必填")
    generated_at = utc_now_iso()
    base_meta = {
        "root_type": root_type,
        "root_id": None if root_type == "overview" else root_id,
        "depth": depth,
        "node_count": 0,
        "edge_count": 0,
        "truncated": False,
        "generated_at": generated_at,
    }
    semesters: set[str] = set()
    courses: set[str] = set()
    documents: set[str] = set()
    concepts: set[str] = set()

    if root_id and root_type == "semester":
        row = session.scalar(
            select(Semester).where(Semester.id == root_id, Semester.user_id == user_id)
        )
        if row is None:
            raise LookupError(root_type)
        semesters.add(root_id)
    if root_id and root_type == "course":
        row = session.scalar(select(Course).where(Course.id == root_id, Course.user_id == user_id))
        if row is None:
            raise LookupError(root_type)
        courses.add(root_id)
        semesters.add(row.semester_id)
    if root_id and root_type == "document":
        row = session.scalar(
            select(Document)
            .join(Course, Course.id == Document.course_id)
            .where(
                Document.id == root_id,
                Document.user_id == user_id,
                Course.user_id == user_id,
                Document.deleted_at.is_(None),
            )
        )
        if row is None:
            raise LookupError(root_type)
        documents.add(root_id)
    elif root_id and root_type == "concept":
        if concept_detail(session, user_id=user_id, concept_id=root_id) is None:
            raise LookupError(root_type)
        concepts.add(root_id)
    # Expand the concept's real cross-term evidence documents/courses so the
    # subgraph is navigable (not a lone concept node with no source evidence).
    course_rows = list(
        session.scalars(
            select(Course)
            .where(
                Course.user_id == user_id,
                Course.id.in_(courses) if courses else True,
                Course.semester_id.in_(semesters) if semesters else True,
            )
            .order_by(Course.name.asc(), Course.id.asc())
        ).all()
    )
    courses = {c.id for c in course_rows}
    semesters = {c.semester_id for c in course_rows} | semesters
    semesters = set(
        session.scalars(
            select(Semester.id).where(Semester.user_id == user_id, Semester.id.in_(semesters))
        ).all()
    )
    doc_rows = list(
        session.scalars(
            select(Document)
            .where(
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                Document.id.in_(documents) if documents else True,
                Document.course_id.in_(courses) if courses else True,
            )
            .order_by(Document.updated_at.asc(), Document.id.asc())
        ).all()
    )
    documents = {d.id for d in doc_rows}
    # Eligible concepts come only from READY child occurrences of visible docs.
    eligible_docs = (
        set(
            session.scalars(
                select(Document.id)
                .join(DocumentVersion, DocumentVersion.document_id == Document.id)
                .where(
                    Document.id.in_(documents) if documents else False,
                    Document.user_id == user_id,
                    Document.deleted_at.is_(None),
                    DocumentVersion.status == C.DocumentStatus.READY.value,
                    DocumentVersion.id == Document.current_version_id,
                )
            ).all()
        )
        if documents
        else set()
    )
    doc_rows = [d for d in doc_rows if d.id in eligible_docs]
    documents = eligible_docs
    occurrence_pairs = (
        session.execute(
            select(
                ConceptOccurrence.concept_id,
                ConceptOccurrence.course_id,
                ConceptOccurrence.semester_id,
                ConceptOccurrence.chunk_id,
                ConceptOccurrence.version_id,
                Chunk.content,
                Chunk.parent_id,
                Document.id,
                Semester.id,
                Semester.name,
            )
            .join(Chunk, Chunk.id == ConceptOccurrence.chunk_id)
            .join(DocumentVersion, DocumentVersion.id == ConceptOccurrence.version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Course, Course.id == Document.course_id)
            .join(Semester, Semester.id == Course.semester_id)
            .where(
                ConceptOccurrence.user_id == user_id,
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                DocumentVersion.status == C.DocumentStatus.READY.value,
                DocumentVersion.id == Document.current_version_id,
                Chunk.chunk_type == "child",
                Document.id.in_(documents) if documents else False,
            )
        ).all()
        if documents
        else []
    )
    eligible_concept_ids = {row[0] for row in occurrence_pairs}
    if root_type == "concept" and concepts:
        if not concepts <= eligible_concept_ids:
            raise LookupError(root_type)
        # depth 1 = neighbours, depth 2+ = second hop via evidenced relations.
        selected = set(concepts)
        frontier = set(concepts)
        for _level in range(max(1, depth)):
            if not frontier:
                break
            rows = session.scalars(
                select(KnowledgeRelation).where(
                    KnowledgeRelation.user_id == user_id,
                    (
                        (KnowledgeRelation.source_concept_id.in_(frontier))
                        | (KnowledgeRelation.target_concept_id.in_(frontier))
                    ),
                )
            ).all()
            next_ids: set[str] = set()
            for relation in rows:
                if relation.relation_type == "related_to":
                    # Semantically symmetric. Store/read both orientations to
                    # depth 2 without claiming a learned prerequisite direction.
                    next_ids.add(
                        relation.source_concept_id
                        if relation.target_concept_id in frontier
                        else relation.target_concept_id
                    )
                elif (
                    relation.relation_type == "prerequisite_of"
                    and relation.source_concept_id in frontier
                ):
                    next_ids.add(relation.target_concept_id)
                elif relation.relation_type in {"part_of", "applied_in"}:
                    if (
                        relation.source_concept_id in frontier
                        or relation.target_concept_id in frontier
                    ):
                        next_ids.add(
                            relation.source_concept_id
                            if relation.target_concept_id in frontier
                            else relation.target_concept_id
                        )
                elif (
                    relation.relation_type == "evolves_to"
                    and relation.source_concept_id in frontier
                ):
                    next_ids.add(relation.target_concept_id)
            frontier = (next_ids & eligible_concept_ids) - selected
            selected |= frontier
            if not any(r.relation_type == "related_to" for r in rows):
                break
        concepts = selected
        other_sem_ids = {row[8] for row in occurrence_pairs if row[0] in concepts}
        semesters = semesters | other_sem_ids
    else:
        concepts = eligible_concept_ids
    nodes: list[dict[str, Any]] = []
    sem_ids = set(semesters)
    course_ids = set(courses)
    set(documents)
    # Preserve real structural path for overview (all owned leaf-ready docs).
    for row in (
        session.execute(
            select(Course)
            .join(Document, Document.course_id == Course.id)
            .where(
                Course.user_id == user_id,
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                Document.id.in_(documents) if documents else False,
            )
        )
        .scalars()
        .all()
        if documents
        else []
    ):
        if row.id not in course_ids:
            course_ids.add(row.id)
            courses.add(row.id)
    for cid in course_ids:
        row = session.get(Course, cid)
        if row is not None and row.user_id == user_id:
            sem_ids.add(row.semester_id)
    for sid in sem_ids:
        sem = session.scalar(
            select(Semester).where(Semester.id == sid, Semester.user_id == user_id)
        )
        if sem is not None:
            nodes.append(
                _node(
                    sem.id,
                    sem.name,
                    "semester",
                    color="#7c9cff",
                    size=46,
                    semester_id=sem.id,
                    semester_name=sem.name,
                )
            )
    for cid in sorted(course_ids):
        course = session.scalar(select(Course).where(Course.id == cid, Course.user_id == user_id))
        if course is not None and course.semester_id in sem_ids:
            nodes.append(
                _node(
                    course.id,
                    course.name,
                    "course",
                    color="#9a80ff",
                    size=36,
                    semester_id=course.semester_id,
                )
            )
    for doc in sorted(doc_rows, key=lambda item: item.id):
        nodes.append(
            _node(
                doc.id,
                doc.title,
                "document",
                color="#53b6a5",
                size=26,
                semester_id=session.scalar(
                    select(Course.semester_id).where(Course.id == doc.course_id)
                ),
            )
        )
    stats = _stats(session, user_id=user_id, concept_ids=list(concepts))
    for cid in sorted(concepts):
        concept = _owned_concept(session, user_id=user_id, concept_id=cid)
        if concept is None:
            continue
        value = stats.get(cid, {})
        if value.get("occurrence_count", 0) <= 0:
            continue
        nodes.append(
            _node(
                concept.id,
                concept.name,
                "concept",
                color="#f2b45c",
                size=22 + min(16, int(value.get("occurrence_count", 0))),
                category=concept.category,
                **value,
            )
        )
    # Enforce a deterministic budget, while retaining real root if any.
    truncated = False
    nodes = nodes[:max_nodes]
    allowed_ids = {n["data"]["id"] for n in nodes}
    edges: list[dict[str, Any]] = []
    allowed_types = set(
        relation_types
        or [x.value for x in C.RelationType]
        + ["belongs_to_semester", "belongs_to_course", "appears_in"]
    )
    if include_structural:
        for row in session.scalars(
            select(Course).where(
                Course.user_id == user_id, Course.id.in_(course_ids) if course_ids else False
            )
        ).all():
            if (
                row.id in allowed_ids
                and row.semester_id in allowed_ids
                and ("belongs_to_semester" in allowed_types)
            ):
                edges.append(
                    _edge(
                        row.id,
                        row.semester_id,
                        "belongs_to_semester",
                        color="#64748b",
                        confidence=None,
                        judge_method="rule",
                        has_evidence=True,
                        cross_semester=False,
                        cross_course=False,
                    )
                )
        for doc in doc_rows:
            if doc.id not in allowed_ids or doc.course_id not in allowed_ids:
                continue
            if "belongs_to_course" in allowed_types:
                edges.append(
                    _edge(
                        doc.id,
                        doc.course_id,
                        "belongs_to_course",
                        color="#64748b",
                        confidence=None,
                        judge_method="rule",
                        has_evidence=True,
                        cross_semester=False,
                        cross_course=False,
                    )
                )
        for row in occurrence_pairs:
            (
                concept_id,
                _course_id,
                _semester_id,
                chunk_id,
                _version_id,
                _content,
                _parent_id,
                doc_id,
                sid,
                _sname,
            ) = row
            if concept_id not in allowed_ids or "appears_in" not in allowed_types:
                continue
            if doc_id in allowed_ids:
                edges.append(
                    _edge(
                        concept_id,
                        doc_id,
                        "appears_in",
                        line_style="dotted",
                        color="#94a3b8",
                        confidence=None,
                        judge_method="rule",
                        has_evidence=True,
                        evidence_chunk_id=chunk_id,
                        cross_semester=False,
                        cross_course=False,
                    )
                )
            elif sid in allowed_ids:
                # At depth 1 for a concept root, related concepts' evidence
                # documents are not expanded to leaf nodes yet. Their actual
                # semester is still a real, authorized endpoint, not a fake root.
                edges.append(
                    _edge(
                        concept_id,
                        sid,
                        "appears_in",
                        line_style="dotted",
                        color="#94a3b8",
                        confidence=None,
                        judge_method="rule",
                        has_evidence=True,
                        evidence_chunk_id=chunk_id,
                        cross_semester=False,
                        cross_course=False,
                    )
                )
    for relation in session.scalars(
        select(KnowledgeRelation)
        .where(
            KnowledgeRelation.user_id == user_id,
            KnowledgeRelation.source_concept_id.in_(allowed_ids) if allowed_ids else False,
            KnowledgeRelation.target_concept_id.in_(allowed_ids) if allowed_ids else False,
        )
        .order_by(KnowledgeRelation.id.asc())
    ).all():
        if relation.relation_type not in allowed_types:
            continue
        detail = relation_detail(session, user_id=user_id, relation=relation)
        if detail is None:
            continue
        if relation.judge_method in {"rule", "cooccurrence"} and detail.evidence is None:
            continue
        if detail.confidence is not None and detail.confidence < min_confidence:
            continue
        edges.append(
            _edge(
                relation.source_concept_id,
                relation.target_concept_id,
                relation.relation_type,
                line_style="dotted" if relation.relation_type == "related_to" else "solid",
                label=relation.relation_type,
                confidence=detail.confidence,
                judge_method=relation.judge_method,
                has_evidence=detail.evidence is not None,
                relation_id=relation.id,
                evidence=detail.evidence.model_dump() if detail.evidence else None,
                cross_semester=bool(relation.cross_semester),
                cross_course=bool(relation.cross_course),
                directed=relation.relation_type != "related_to",
                color="#94a3b8" if relation.relation_type == "related_to" else "#f97316",
            )
        )
    # Deduplicate by ID; never fabricate missing endpoints or confidence.
    unique_edges = list({edge["data"]["id"]: edge for edge in edges}.values())
    if len(unique_edges) > max_edges:
        truncated = True
        unique_edges = unique_edges[:max_edges]
    return {
        "elements": {"nodes": nodes, "edges": unique_edges},
        "meta": {
            **base_meta,
            "node_count": len(nodes),
            "edge_count": len(unique_edges),
            "truncated": truncated,
        },
    }


def add_manual_prerequisite(
    session: Session,
    *,
    user_id: str,
    source_id: str,
    target_id: str,
    evidence_chunk_id: str,
    evidence_quote: str,
    confidence: float,
    method: str = "manual",
) -> KnowledgeRelation:
    """Explicit manual review only. Never infer prerequisites from semester order."""
    if method not in {"manual", "llm"} or source_id == target_id:
        raise ValueError("前置关系必须由人工或明确证据审核，且不能自环")
    if confidence is not None and not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence 无效")
    source = _owned_concept(session, user_id=user_id, concept_id=source_id)
    target = _owned_concept(session, user_id=user_id, concept_id=target_id)
    from app.rag.citation.service import locate_source

    evidence = locate_source(session, user_id=user_id, chunk_id=evidence_chunk_id)
    if source is None or target is None or evidence is None:
        raise ValueError("只有可定位的真实 READY 证据才能登记前置关系")
    existing = session.scalar(
        select(KnowledgeRelation).where(
            KnowledgeRelation.source_concept_id == source_id,
            KnowledgeRelation.target_concept_id == target_id,
            KnowledgeRelation.relation_type == C.RelationType.PREREQUISITE_OF.value,
        )
    )
    if existing is not None:
        return existing
    relation = KnowledgeRelation(
        id=new_uuid(),
        user_id=user_id,
        source_concept_id=source_id,
        target_concept_id=target_id,
        relation_type=C.RelationType.PREREQUISITE_OF.value,
        confidence=float(confidence),
        evidence_chunk_id=evidence.chunk_id,
        evidence_quote=(evidence_quote or evidence.quote)[:300],
        judge_method=method,
        cross_semester=False,
        cross_course=False,
    )
    session.add(relation)
    session.flush()
    return relation


__all__ = [
    "BASE_TERMS",
    "add_manual_prerequisite",
    "build_graph",
    "concept_detail",
    "concept_timeline",
    "extract_terms",
    "get_relation",
    "list_concepts",
    "matched_concepts",
    "normalize_concept",
    "refresh_user_concepts",
    "relation_detail",
    "trace_concepts",
]
