"""Evidence-based P0 concepts, relations, timeline and Cytoscape graph reads."""

from __future__ import annotations

import logging
import math
import re
import threading
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

import jieba
import jieba.posseg as pseg
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.logging import get_logger
from app.knowledge_graph.dependency_semantics import (
    JUDGE_PROMPT_VERSION,
    MAX_EVIDENCE_QUOTE,
    MIN_FINAL_CONFIDENCE,
    MIN_LLM_CONFIDENCE,
    RULE_VERSION,
    DependencyDecision,
    DependencyGateError,
    DependencyJudge,
    DependencyJudgeOutputError,
    DependencyJudgeRequest,
    EvidenceSentence,
    candidate_sentences,
    concept_group_present,
    deterministic_gate,
    parse_judge_decision,
    split_sentences,
)
from app.knowledge_graph.normalization import concept_present, normalize_concept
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
jieba.setLogLevel(logging.ERROR)

_graph_lock = threading.RLock()

PrerequisiteOutcome = Literal[
    "created",
    "updated",
    "unchanged",
    "reverse_conflict_kept_existing",
    "reverse_conflict_replaced_existing",
]


@dataclass(frozen=True)
class PrerequisiteMutation:
    """Result of an explicit manual prerequisite registration."""

    outcome: PrerequisiteOutcome
    relation: KnowledgeRelation
    related_relation_id: str | None = None
    message: str = ""
    assessment: DependencyAssessment | None = None


def _scope_version_condition(scope: HistoryScope | None) -> Any:
    """SQL condition for graph evidence scope.

    ``None``/current-only is the default for graph reads. Explicit history is
    strictly the already-validated whitelist; it never silently widens.
    """
    if scope is not None and scope.include_history:
        return DocumentVersion.id.in_(list(scope.version_ids))
    return DocumentVersion.id == Document.current_version_id


def _is_verified_prerequisite(relation: KnowledgeRelation) -> bool:
    """R7: only server-semantic-verified (judge_method=llm) prerequisites count."""
    return (
        relation.relation_type == C.RelationType.PREREQUISITE_OF.value
        and relation.judge_method == "llm"
    )


def _is_legacy_unverified_prerequisite(relation: KnowledgeRelation) -> bool:
    """R4 manual rows that never passed the R7 semantic gate stay audit-only."""
    return (
        relation.relation_type == C.RelationType.PREREQUISITE_OF.value
        and relation.judge_method != "llm"
    )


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
    "堆排序": "堆排序",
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
    "C++": "C++",
    "C#": "C#",
    "关系": "关系",
    "关系模型": "关系模型",
    "关系模式": "关系模式",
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
    "原子性": "原子性",
    "一致性": "一致性",
    "隔离性": "隔离性",
    "持久性": "持久性",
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
    "数据类型": "数据类型",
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
            if norm_char.isspace() or (
                norm_char not in {"+", "#"}
                and unicodedata.category(norm_char).startswith(("P", "S"))
            ):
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


# Frozen 06 §3.4 per-document limits. Explicit reviewed dictionary terms are
# never dropped; the budget applies to newly generated heading/keyword concepts.
_DOC_TYPE_CONCEPT_LIMITS: dict[str, int] = {
    "slide": 20,
    "note": 15,
    "paper": 10,
    "exercise": 8,
    "other": 10,
}

_SECTION_TITLE_SKIP = frozenset(
    normalize_concept(item)
    for item in (
        "目录",
        "前言",
        "引言",
        "概述",
        "导论",
        "小结",
        "本章小结",
        "总结",
        "结语",
        "习题",
        "练习题",
        "参考答案",
        "作业",
        "实验",
        "复习",
        "参考文献",
        "附录",
    )
)

# Deliberately conservative stopwords: generic words, discourse markers and
# boilerplate that are not useful knowledge concepts. Domain terms are not
# removed by fuzzy similarity; only exact normalized matches are filtered.
_KEYWORD_STOPWORDS = frozenset(
    normalize_concept(item)
    for item in (
        "一个",
        "一种",
        "一些",
        "很多",
        "许多",
        "各种",
        "各个",
        "每个",
        "所有",
        "其他",
        "另外",
        "同时",
        "目前",
        "当前",
        "以后",
        "之前",
        "之后",
        "时候",
        "时间",
        "部分",
        "领域",
        "工作",
        "发展",
        "提高",
        "增加",
        "减少",
        "影响",
        "关系",
        "方式",
        "条件",
        "情况",
        "方面",
        "问题",
        "方法",
        "过程",
        "结果",
        "内容",
        "特点",
        "作用",
        "意义",
        "概念",
        "定义",
        "原理",
        "结构",
        "系统",
        "数据",
        "信息",
        "技术",
        "研究",
        "分析",
        "设计",
        "使用",
        "主要",
        "不同",
        "相同",
        "相关",
        "基本",
        "重要",
        "一般",
        "常见",
        "具体",
        "实际",
        "理论",
        "应用",
        "学习",
        "知识",
        "课程",
        "老师",
        "同学",
        "通过",
        "版本",
        "资料",
        "规则",
        "人工",
        "验证",
        "实验",
        "图谱",
        "文档",
        "测试",
        "补充",
        "说明",
        "可以",
        "能够",
        "可能",
        "需要",
        "应当",
        "应该",
        "具有",
        "包括",
        "例如",
        "比如",
        "如图",
        "见表",
        "所示",
        "因此",
        "从而",
        "由于",
        "对于",
        "关于",
        "根据",
        "我们",
        "它们",
        "这个",
        "那个",
        "这些",
        "那些",
        "其中",
        "然后",
        "因为",
        "所以",
        "但是",
        "而且",
        "不仅",
        "本章",
        "本节",
        "如下",
        "上述",
        "以下",
        "以上",
        "这里",
        "那里",
        "没有",
        "不是",
        "就是",
        "还有",
        "称为",
        "指的是",
        "是指",
        "定义为",
        "作为",
        "成为",
        "使得",
        "the",
        "and",
        "for",
        "with",
        "this",
        "that",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "been",
        "into",
        "using",
        "used",
        "not",
        "can",
        "may",
        "will",
        "should",
        "would",
        "could",
        "which",
        "their",
        "there",
        "they",
        "them",
        "then",
        "than",
        "also",
        "such",
        "when",
        "where",
        "while",
        "more",
        "most",
        "some",
        "any",
        "each",
        "other",
        "only",
        "over",
        "under",
        "between",
        "within",
        "about",
        "after",
        "before",
        "during",
        "through",
        "because",
        "however",
        "therefore",
        "thus",
        "these",
        "those",
        "its",
        "is",
        "to",
        "of",
        "in",
        "on",
        "by",
        "as",
        "at",
        "an",
        "or",
        "be",
        "do",
        "does",
        "did",
        "but",
        "if",
        "so",
    )
    if normalize_concept(item)
)

# R7 FR-KGP-01: document-processing noise observed by R5 is excluded for every
# source (dictionary included). These are exact normalized matches only; valid
# compounds such as 条件概率 / 关系代数 remain separate reviewed terms.
_R7_NOISE_WORDS = frozenset(
    normalize_concept(item)
    for item in (
        "专属",
        "历史",
        "核验",
        "章节",
        "顺序",
        "编号",
        "调整",
        "第一版",
        "旧版",
        "新版",
        "复习提纲",
        "综合",
        "证据",
        "元素",
        "合理",
        "摘要",
        "关键词",
        "术语",
        "步骤",
        "目的",
        "要求",
        "注意事项",
        "思考题",
        "参考答案",
        "题目",
        "示例",
        "要点",
        "重点",
        "难点",
        "知识点",
        "基础",
        "类型",
        "程序",
        "本表",
        "前序",
        "中序",
        "后序",
        "层序",
        "左子",
        "右子",
        "全部",
        "学生",
        "语言",
        "log",
        "入队",
        "出队",
        "入栈",
        "出栈",
        "基本操作",
        "原则",
        "模型",
        "模式",
        "序列",
        "原子",
    )
)
_KEYWORD_STOPWORDS = _KEYWORD_STOPWORDS | _R7_NOISE_WORDS

# Reviewed dictionary entries below are recognised for longest-match/alias
# purposes but are too generic to be accepted as a standalone concept without
# reviewed context/compound support. This is an explicit quality list, not a
# fuzzy deletion pass.
_GENERIC_STANDALONE_TERMS = frozenset(
    normalize_concept(item)
    for item in (
        "关系",
        "条件",
        "图",
        "变量",
        "函数",
        "优化",
        "文件",
        "算法",
        "程序设计",
        "循环",
        "分支",
        "数组",
        "排序",
        "堆",
        "栈",
        "网络",
        "方法",
        "问题",
        "系统",
        "数据",
        "信息",
        "技术",
        "过程",
        "结果",
        "内容",
        "结构",
        "原理",
        "概念",
    )
)
_CONNECTOR_RE = re.compile(r"[与和及、或]")
_HEADING_BOILERPLATE_RE = re.compile(
    r"(初步|概述|简介|导论|入门|习题课|辨析|总结|小结|复习|练习|实验[一二三四五六七八九十\d]+|"
    r"作业[一二三四五六七八九十\d]+)"
)
_VERSION_MARKER_RE = re.compile(
    r"(?:第?\d+版|旧版|新版|第一版|V\d+|v\d+|20\d{2}\s*[-年/]|版本?\s*\d+)"
)
_SENTENCE_LIKE_RE = re.compile(r"[。！？!?；;]")


def _definition_like(text: str, surface: str) -> bool:
    """Cheap, auditable definition-sentence evidence for generated keywords."""
    if not isinstance(text, str) or not surface:
        return False
    value = unicodedata.normalize("NFKC", text)
    raw_surface = re.escape(surface.strip())
    if not raw_surface:
        return False
    pattern = re.compile(
        rf"{raw_surface}\s*(?:是指|指的是|定义为|是一种|称为|叫做|是[^。；\n]{{0,24}}?"
        r"(?:结构|算法|模型|方法|技术|过程|协议|系统|理论|知识点|概念))"
    )
    return bool(pattern.search(value))


def _quality_rejection(
    name: str,
    *,
    source: Literal["dictionary", "heading", "keyword"],
    reviewed: bool = False,
    count: int = 0,
    definition_hit: bool = False,
) -> str | None:
    """Unified R7 quality gate for every concept source.

    Returns a stable rejection reason, or ``None`` when the candidate passes.
    Dictionary membership is never an exemption.
    """
    if not isinstance(name, str):
        return "invalid_name"
    raw = unicodedata.normalize("NFKC", name).strip()
    normalized = normalize_concept(raw)
    if not raw or not normalized:
        return "empty_name"
    if len(normalized) < 2:
        return "too_short"
    if len(normalized) > 30:
        return "too_long"
    if source == "heading" and len(raw) > 20:
        return "section_title_too_long"
    if not any(ch.isalpha() or "\u4e00" <= ch <= "\u9fff" for ch in normalized):
        return "not_a_term"
    if normalized.isdigit():
        return "numeric_only"
    if _SENTENCE_LIKE_RE.search(raw):
        return "sentence_like"
    if normalized in _SECTION_TITLE_SKIP:
        return "boilerplate_or_section_title"
    if normalized in _KEYWORD_STOPWORDS:
        return "generic_or_noise"
    if normalized in _GENERIC_STANDALONE_TERMS:
        return "generic_standalone"
    if not reviewed and _VERSION_MARKER_RE.search(raw):
        return "version_or_date_marker"
    if not reviewed and source in {"heading", "keyword"} and _CONNECTOR_RE.search(raw):
        return "multi_topic_title"
    if (
        source == "heading"
        and not reviewed
        and (_HEADING_BOILERPLATE_RE.search(raw) or "的" in raw)
    ):
        return "descriptive_or_boilerplate_heading"
    if source == "keyword" and normalized.isascii() and not reviewed and not definition_hit:
        # Generated ASCII tokens are often code identifiers (for example the
        # SQL column ``major``); count alone is not definitional evidence.
        # Reviewed dictionary acronyms use source="dictionary" and are exempt.
        return "ascii_keyword_requires_definition"
    if source == "keyword" and not (count >= 2 or definition_hit):
        return "insufficient_keyword_evidence"
    return None


_SECTION_PREFIX_PATTERNS = (
    re.compile(r"^第[一二三四五六七八九十百零〇两\d]+[章节篇部分]\s*"),
    re.compile(r"^\d+(?:\.\d+)*(?:[\.、:：\s]+|(?=[\u4e00-\u9fff]))"),
    re.compile(r"^[（(][一二三四五六七八九十百零〇两\d]+[)）]\s*"),
    re.compile(r"^[一二三四五六七八九十百零〇两]+[、.．]\s*"),
)
_ASCII_KEYWORD_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:[-./+#][A-Za-z0-9]+)*(?![A-Za-z0-9])"
)
_ALLOWED_POS_TAGS = frozenset({"eng", "vn"})


def extract_section_title(section_path: str | None) -> str | None:
    """Return a conservative concept candidate from the final section title.

    Pure numbering, document boilerplate and one-character fragments are
    ignored. Exact reviewed aliases are resolved through ``BASE_TERMS``; no
    fuzzy or vector similarity is used.
    """
    if not isinstance(section_path, str) or not section_path.strip():
        return None
    value = unicodedata.normalize("NFKC", section_path)
    parts = [part.strip() for part in re.split(r"\s*[>＞|｜]\s*", value) if part.strip()]
    if not parts:
        return None
    candidate = parts[-1]
    for pattern in _SECTION_PREFIX_PATTERNS:
        candidate = pattern.sub("", candidate, count=1).strip()
    candidate = candidate.strip(" \t\r\n.-—_:：、，,;；")
    if not 2 <= len(candidate) <= 30:
        return None
    normalized = normalize_concept(candidate)
    if not normalized or normalized.isdigit() or normalized in _SECTION_TITLE_SKIP:
        return None
    if not any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in normalized):
        return None
    display = _ALIASES.get(normalized, candidate)
    if _quality_rejection(display, source="heading", reviewed=normalized in _ALIASES):
        return None
    return display


def _valid_keyword(normalized: str) -> bool:
    return (
        2 <= len(normalized) <= 30
        and not normalized.isdigit()
        and normalized not in _KEYWORD_STOPWORDS
        and normalized not in _GENERIC_STANDALONE_TERMS
        and normalized not in _SECTION_TITLE_SKIP
        and any(ch.isalpha() or "\u4e00" <= ch <= "\u9fff" for ch in normalized)
    )


def _skip_ascii_code_token(surface: str) -> bool:
    """Drop code-like uppercase/digit ASCII tokens that are poor concept names.

    Chinese keywords and mixed-case domain terms are unaffected. Short reviewed
    acronyms in BASE_TERMS are still extracted by the explicit dictionary.
    """
    value = surface.strip(".-/+")
    if not value.isascii():
        return False
    if any(ch.isdigit() for ch in value):
        return True
    letters = [ch for ch in value if ch.isalpha()]
    return bool(letters) and all(ch.isupper() for ch in letters) and len(letters) >= 4


def _keyword_tokens(text: str) -> list[tuple[str, str]]:
    """Deterministic POS-filtered tokens plus explicit ASCII compound tokens."""
    if not isinstance(text, str) or not text.strip():
        return []
    value = unicodedata.normalize("NFKC", text)
    tokens: list[tuple[str, str]] = []
    seen: set[str] = set()
    for word, flag in pseg.lcut(value):
        surface = word.strip()
        if not surface:
            continue
        if _skip_ascii_code_token(surface):
            continue
        if not (flag.startswith("n") or flag in _ALLOWED_POS_TAGS):
            continue
        normalized = normalize_concept(surface)
        if not _valid_keyword(normalized):
            continue
        tokens.append((normalized, surface))
        seen.add(normalized)
    for match in _ASCII_KEYWORD_RE.findall(value):
        surface = match.strip(".-/")
        if _skip_ascii_code_token(surface):
            continue
        normalized = normalize_concept(surface)
        if normalized in seen or not _valid_keyword(normalized):
            continue
        tokens.append((normalized, surface))
        seen.add(normalized)
    return tokens


def _document_keywords(rows: list[Any]) -> dict[str, list[dict[str, Any]]]:
    """Compute bounded deterministic TF-IDF keyword candidates per document."""
    documents: dict[str, dict[str, Any]] = {}
    for row in rows:
        document_id = row[3]
        entry = documents.setdefault(
            document_id,
            {
                "counts": Counter(),
                "surfaces": {},
                "chunks": {},
                "definition_hits": {},
            },
        )
        matched_normalized = {normalize_concept(term) for term in matched_concepts(row[1])}
        for normalized, surface in _keyword_tokens(row[1]):
            # Do not create a separate keyword when it is only a proper substring
            # of a longer explicit dictionary term already extracted from this
            # chunk (e.g. "梯度" inside the longer "梯度下降").
            if any(normalized != term and normalized in term for term in matched_normalized):
                continue
            entry["counts"][normalized] += 1
            entry["surfaces"].setdefault(normalized, Counter())[surface] += 1
            entry["chunks"].setdefault(normalized, set()).add(row[0])
            if _definition_like(row[1], surface):
                entry["definition_hits"].setdefault(normalized, set()).add(row[0])
    document_frequency: Counter[str] = Counter()
    for entry in documents.values():
        document_frequency.update(entry["counts"].keys())
    document_count = len(documents)
    result: dict[str, list[dict[str, Any]]] = {}
    for document_id, entry in documents.items():
        scored: list[dict[str, Any]] = []
        for normalized, count in entry["counts"].items():
            idf = math.log((document_count + 1) / (document_frequency[normalized] + 1)) + 1.0
            votes: Counter[str] = entry["surfaces"][normalized]
            surface = sorted(votes.items(), key=lambda item: (-item[1], item[0]))[0][0]
            scored.append(
                {
                    "normalized": normalized,
                    "surface": surface,
                    "score": round(float(count) * idf, 9),
                    "count": int(count),
                    "chunk_ids": frozenset(entry["chunks"][normalized]),
                    "definition_hit": bool(entry["definition_hits"].get(normalized)),
                }
            )
        scored.sort(key=lambda item: (-item["score"], -item["count"], item["normalized"]))
        result[document_id] = scored
    return result


def _add_concept_candidate(
    candidates: dict[str, dict[str, Any]],
    normalized: str,
    display: str,
    *,
    priority: int,
    weight: float,
    chunk_ids: Any,
    source: Literal["dictionary", "heading", "keyword"] = "keyword",
    score: float = 0.0,
) -> None:
    """Merge one extracted candidate into a document's bounded candidate map."""
    if not normalized:
        return
    current = candidates.get(normalized)
    if current is None:
        candidates[normalized] = {
            "normalized": normalized,
            "display": display,
            "priority": priority,
            "source": source,
            "weight": weight,
            "chunks": set(chunk_ids),
            "score": score,
        }
        return
    if priority < current["priority"]:
        current["priority"] = priority
        current["source"] = source
        current["display"] = display
        current["weight"] = weight
    elif priority == current["priority"]:
        current["weight"] = max(current["weight"], weight)
    current["chunks"].update(chunk_ids)
    current["score"] = max(current["score"], score)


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


_GLOBAL_CONCEPT_LIMIT = 3000
_DICTIONARY_POOL_RATIO = 0.70


@dataclass
class ConceptRefreshReport:
    """Auditable statistics for one deterministic concept refresh (R7-02).

    Returned by :func:`refresh_user_concepts_with_report`. It records which
    candidates were rejected and why, per-document quotas, pool selection and
    the global 3,000 admission result, without storing unbounded raw text.
    """

    documents: int = 0
    selected_total: int = 0
    selected_by_source: dict[str, int] = field(default_factory=dict)
    per_document: list[dict[str, Any]] = field(default_factory=list)
    filtered: list[dict[str, Any]] = field(default_factory=list)
    global_limit: int = _GLOBAL_CONCEPT_LIMIT
    existing_before: int = 0
    new_concepts_admitted: int = 0
    skipped_by_global_cap: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "documents": self.documents,
            "selected_total": self.selected_total,
            "selected_by_source": dict(self.selected_by_source),
            "per_document": self.per_document,
            "filtered": self.filtered,
            "global_limit": self.global_limit,
            "existing_before": self.existing_before,
            "new_concepts_admitted": self.new_concepts_admitted,
            "skipped_by_global_cap": self.skipped_by_global_cap,
        }


def refresh_user_concepts_with_report(
    session: Session,
    *,
    user_id: str,
    global_limit: int = _GLOBAL_CONCEPT_LIMIT,
) -> tuple[list[str], ConceptRefreshReport]:
    """Rebuild deterministic concepts and return the R7 audit report.

    R7 FR-KGP-01 rules (frozen 06 §3.1–§3.4/§4.2.1.1):
    * every source passes the same quality gate; dictionary membership is not
      an exemption and never bypasses stopwords/generic/one-character checks;
    * per-document hard limit 20/15/10/8/10; when enough qualified generated
      candidates exist, the dictionary pool is capped at floor(0.70 × limit)
      and the remainder is reserved for heading/keyword candidates; unused
      slots may be borrowed back deterministically;
    * one user-level global cap of 3,000 concepts; at capacity no new automatic
      concept or automatic occurrence is added; existing concepts/aliases and
      manual/LLM occurrences are never deleted to satisfy the cap;
    * only the deterministic fallback (reviewed dictionary + section titles +
      bounded keywords) is used. No LLM/embedding call, no vector merge.
    """
    report = ConceptRefreshReport(global_limit=global_limit)
    with _graph_lock:
        rows = _eligible_chunk_rows(session, user_id=user_id)
        keyword_rows = _document_keywords(rows)
        doc_groups: dict[str, list[Any]] = {}
        for row in rows:
            doc_groups.setdefault(row[3], []).append(row)

        selected_by_doc: dict[str, list[dict[str, Any]]] = {}
        filtered_seen: set[tuple[str, str, str, str]] = set()

        def record_filtered(
            document_id: str, normalized: str, display: str, source: str, reason: str
        ) -> None:
            key = (document_id, normalized, source, reason)
            if key in filtered_seen:
                return
            filtered_seen.add(key)
            report.filtered.append(
                {
                    "document_id": document_id,
                    "normalized": normalized,
                    "display": display[:60],
                    "source": source,
                    "reason_code": reason,
                }
            )

        for document_id in sorted(doc_groups):
            doc_rows = doc_groups[document_id]
            row_by_chunk = {row[0]: row for row in doc_rows}
            doc_type = doc_rows[0][15] or "other"
            limit = _DOC_TYPE_CONCEPT_LIMITS.get(doc_type, _DOC_TYPE_CONCEPT_LIMITS["other"])
            candidates: dict[str, dict[str, Any]] = {}
            dictionary_frequency: Counter[str] = Counter()
            for row in doc_rows:
                for canonical, _start, _end in extract_terms(row[1] or ""):
                    dictionary_frequency[canonical] += 1

            for row in doc_rows:
                chunk_id = row[0]
                for name in matched_concepts(row[1]):
                    normalized = normalize_concept(name)
                    reason = _quality_rejection(
                        name, source="dictionary", reviewed=normalized in _ALIASES.values()
                    )
                    if reason is not None:
                        record_filtered(document_id, normalized, name, "dictionary", reason)
                        continue
                    _add_concept_candidate(
                        candidates,
                        normalized,
                        name,
                        priority=0,
                        weight=1.0,
                        chunk_ids=(chunk_id,),
                        source="dictionary",
                    )
                    candidates[normalized]["frequency"] = int(dictionary_frequency.get(name, 0))
                heading = extract_section_title(row[14])
                if heading:
                    normalized = normalize_concept(heading)
                    reason = _quality_rejection(
                        heading,
                        source="heading",
                        reviewed=normalized in _ALIASES,
                    )
                    if reason is not None:
                        record_filtered(document_id, normalized, heading, "heading", reason)
                    else:
                        _add_concept_candidate(
                            candidates,
                            normalized,
                            heading,
                            priority=1,
                            weight=1.2,
                            chunk_ids=(chunk_id,),
                            source="heading",
                        )

            for keyword in keyword_rows.get(document_id, []):
                normalized = keyword["normalized"]
                display = _ALIASES.get(normalized, keyword["surface"])
                canonical_normalized = normalize_concept(display)
                reason = _quality_rejection(
                    display,
                    source="keyword",
                    reviewed=False,
                    count=int(keyword.get("count", 0)),
                    definition_hit=bool(keyword.get("definition_hit")),
                )
                if reason is not None:
                    record_filtered(document_id, normalized, display, "keyword", reason)
                    continue
                if not canonical_normalized:
                    continue
                _add_concept_candidate(
                    candidates,
                    canonical_normalized,
                    display,
                    priority=2,
                    weight=0.8,
                    chunk_ids=keyword["chunk_ids"],
                    source="keyword",
                    score=keyword["score"],
                )

            dictionary_items = sorted(
                (
                    candidate
                    for candidate in candidates.values()
                    if candidate["source"] == "dictionary"
                ),
                key=lambda item: (
                    -int(item.get("frequency", 0)),
                    -item["weight"],
                    -len(item["chunks"]),
                    item["normalized"],
                ),
            )
            generated_items = sorted(
                (
                    candidate
                    for candidate in candidates.values()
                    if candidate["source"] != "dictionary"
                ),
                key=lambda item: (
                    item["priority"],
                    -item["score"],
                    -len(item["chunks"]),
                    item["display"],
                ),
            )
            dictionary_cap = int(limit * _DICTIONARY_POOL_RATIO)
            generated_reserved = min(len(generated_items), limit - dictionary_cap)
            dictionary_take = min(len(dictionary_items), limit - generated_reserved)
            generated_take = min(len(generated_items), limit - dictionary_take)
            selected = dictionary_items[:dictionary_take] + generated_items[:generated_take]
            selected.sort(key=lambda item: (item["priority"], -item["score"], item["display"]))
            selected_by_doc[document_id] = selected
            report.per_document.append(
                {
                    "document_id": document_id,
                    "doc_type": doc_type,
                    "limit": limit,
                    "dictionary_cap": dictionary_cap,
                    "dictionary_available": len(dictionary_items),
                    "generated_available": len(generated_items),
                    "dictionary_selected": dictionary_take,
                    "generated_selected": generated_take,
                    "total_selected": len(selected),
                }
            )

        existing_by_key = {
            concept.normalized_name: concept
            for concept in session.scalars(select(Concept).where(Concept.user_id == user_id)).all()
        }
        existing_count = len(existing_by_key)
        report.existing_before = existing_count
        at_capacity_before = existing_count >= global_limit

        new_profiles: dict[str, dict[str, Any]] = {}
        for document_id, selected in selected_by_doc.items():
            for candidate in selected:
                key = normalized_key(user_id, candidate["normalized"])
                if key in existing_by_key:
                    continue
                profile = new_profiles.setdefault(
                    key,
                    {
                        "normalized": candidate["normalized"],
                        "display": candidate["display"],
                        "priority": candidate["priority"],
                        "source": candidate["source"],
                        "documents": set(),
                        "score": float(candidate["score"]),
                    },
                )
                profile["documents"].add(document_id)
                profile["priority"] = min(profile["priority"], candidate["priority"])
                profile["score"] = max(profile["score"], float(candidate["score"]))
                if candidate["priority"] < 2:
                    profile["display"] = candidate["display"]
                    profile["source"] = candidate["source"]

        capacity = max(0, global_limit - existing_count)
        ranked_new = sorted(
            new_profiles.items(),
            key=lambda item: (
                0 if item[1]["priority"] <= 1 else 1,
                -len(item[1]["documents"]),
                -item[1]["score"],
                item[1]["normalized"],
            ),
        )
        admitted_new_keys = {key for key, _profile in ranked_new[:capacity]}
        report.new_concepts_admitted = len(admitted_new_keys)
        for _key, profile in ranked_new[capacity:]:
            report.skipped_by_global_cap.append(
                {
                    "normalized": profile["normalized"],
                    "display": profile["display"],
                    "source": profile["source"],
                    "reason_code": "global_concept_limit_reached",
                }
            )

        concept_cache: dict[str, Concept] = {}
        selected_by_chunk: dict[str, set[str]] = {}
        selected_pairs: set[tuple[str, str]] = set()
        touched: set[str] = set()
        selected_source_counts: Counter[str] = Counter()
        allow_new_occurrences = not at_capacity_before

        for document_id in sorted(selected_by_doc):
            doc_rows = doc_groups[document_id]
            row_by_chunk = {row[0]: row for row in doc_rows}
            for candidate in selected_by_doc[document_id]:
                normalized = candidate["normalized"]
                key = normalized_key(user_id, normalized)
                concept = existing_by_key.get(key) or concept_cache.get(normalized)
                if concept is None:
                    if key not in admitted_new_keys:
                        continue
                    concept = _get_or_create_concept(
                        session, user_id=user_id, name=candidate["display"]
                    )
                    existing_by_key[key] = concept
                concept_cache[normalized] = concept
                touched.add(concept.id)
                selected_source_counts[candidate["source"]] += 1

                for chunk_id in sorted(candidate["chunks"]):
                    row = row_by_chunk.get(chunk_id)
                    if row is None:
                        continue
                    existing = session.scalar(
                        select(ConceptOccurrence).where(
                            ConceptOccurrence.concept_id == concept.id,
                            ConceptOccurrence.chunk_id == chunk_id,
                        )
                    )
                    if existing is None:
                        if not allow_new_occurrences:
                            continue
                        session.add(
                            ConceptOccurrence(
                                id=new_uuid(),
                                user_id=user_id,
                                concept_id=concept.id,
                                chunk_id=chunk_id,
                                version_id=row[2],
                                semester_id=row[7],
                                course_id=row[5],
                                occurrence_weight=candidate["weight"],
                                extract_method="keyword",
                            )
                        )
                        selected_pairs.add((concept.id, chunk_id))
                        selected_by_chunk.setdefault(chunk_id, set()).add(concept.id)
                    else:
                        if (
                            existing.version_id != row[2]
                            or existing.course_id != row[5]
                            or existing.semester_id != row[7]
                        ):
                            existing.version_id = row[2]
                            existing.course_id = row[5]
                            existing.semester_id = row[7]
                        if existing.extract_method == "keyword":
                            existing.occurrence_weight = candidate["weight"]
                        selected_pairs.add((concept.id, chunk_id))
                        selected_by_chunk.setdefault(chunk_id, set()).add(concept.id)

        session.flush()
        valid_versions = {row[0]: row[2] for row in rows}
        # Derived keyword occurrences that are no longer selected are cleaned;
        # manual/LLM occurrences and citation snapshots are never deleted here.
        occurrences = session.scalars(
            select(ConceptOccurrence).where(ConceptOccurrence.user_id == user_id)
        ).all()
        affected = set(touched)
        for occurrence in occurrences:
            if occurrence.extract_method != "keyword":
                continue
            if (
                valid_versions.get(occurrence.chunk_id) != occurrence.version_id
                or (occurrence.concept_id, occurrence.chunk_id) not in selected_pairs
            ):
                affected.add(occurrence.concept_id)
                session.delete(occurrence)
        session.flush()
        _refresh_stats(session, user_id=user_id, concept_ids=sorted(affected))

        # Rebuild auto related_to rows from exact same-child co-occurrence of
        # selected concepts. No prerequisite is inferred here; manual/LLM
        # relations are left untouched.
        concept_by_id = {concept.id: concept for concept in concept_cache.values()}
        pairs: dict[tuple[str, str], list[Any]] = {}
        for row in rows:
            terms = sorted(
                (
                    concept_by_id[concept_id]
                    for concept_id in selected_by_chunk.get(row[0], set())
                    if concept_id in concept_by_id
                ),
                key=lambda concept: concept.id,
            )
            for i, source in enumerate(terms):
                for target in terms[i + 1 :]:
                    if source.id == target.id:
                        continue
                    a, b = sorted((source, target), key=lambda c: c.id)
                    pairs.setdefault((a.id, b.id), []).append((row, a, b))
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
            elif relation.judge_method not in {"rule", "cooccurrence"}:
                continue
            evidence_row, _a, _b = evidence_rows[0]
            relation.evidence_chunk_id = evidence_row[0]
            relation.evidence_quote = evidence_row[1][:300]
            relation.judge_method = "rule"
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

        report.documents = len(doc_groups)
        report.selected_total = len(touched)
        report.selected_by_source = dict(sorted(selected_source_counts.items()))
        logger.info(
            "r7_concept_refresh documents=%d selected=%d sources=%s filtered=%d "
            "global_limit=%d existing_before=%d admitted_new=%d skipped_by_cap=%d",
            report.documents,
            report.selected_total,
            report.selected_by_source,
            len(report.filtered),
            report.global_limit,
            report.existing_before,
            report.new_concepts_admitted,
            len(report.skipped_by_global_cap),
        )
        return sorted(touched), report


def refresh_user_concepts(session: Session, *, user_id: str) -> list[str]:
    """Compatibility wrapper returning only the touched concept IDs."""
    concept_ids, _report = refresh_user_concepts_with_report(session, user_id=user_id)
    return concept_ids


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
                quote=relation.evidence_quote or location.quote,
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
        verification_status=(
            "not_applicable"
            if relation.relation_type != C.RelationType.PREREQUISITE_OF.value
            else "semantic_verified"
            if relation.judge_method == "llm"
            else "legacy_unverified"
        ),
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


def _concept_quote(
    content: str, *, name: str, aliases: list[str], section: str | None
) -> tuple[str, Literal["sentence", "section", "chunk_prefix"]]:
    """Return concept-level evidence, never a silently mislabeled chunk prefix."""
    names = [name, *aliases]
    for sentence in split_sentences(content):
        normalized = normalize_concept(sentence.text)
        if any(concept_present(normalized, normalize_concept(item)) for item in names):
            return sentence.text[:500], "sentence"
    if section:
        return section[:500], "section"
    return content[:200], "chunk_prefix"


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
    occurrence_rows = session.execute(
        select(
            Chunk.id,
            Chunk.page_start,
            Chunk.section_path,
            Chunk.content,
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
            DocumentVersion.id == Document.current_version_id,
            Chunk.chunk_type == "child",
            ConceptOccurrence.version_id == DocumentVersion.id,
        )
        .order_by(Document.id.asc(), Chunk.id.asc())
    ).all()
    occurrences = []
    for chunk_id, page, section, content in occurrence_rows:
        quote, quote_kind = _concept_quote(
            content or "", name=concept.name, aliases=aliases, section=section
        )
        occurrences.append(
            {
                "chunk_id": chunk_id,
                "page": page,
                "section": section,
                "quote": quote,
                "quote_kind": quote_kind,
            }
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
        evidence = _evidence(session, relation)
        if relation.judge_method in {"rule", "cooccurrence"} and not evidence:
            continue
        if _is_legacy_unverified_prerequisite(relation):
            continue
        if relation.relation_type == C.RelationType.PREREQUISITE_OF.value and (
            evidence is None or not evidence.is_valid
        ):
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
        occurrences=occurrences,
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
            if _is_legacy_unverified_prerequisite(relation):
                continue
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
            if _is_legacy_unverified_prerequisite(relation):
                continue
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
                    and _is_verified_prerequisite(relation)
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
        if _is_legacy_unverified_prerequisite(relation):
            # R4 manual prerequisites never passed the R7 semantic gate; keep
            # the row for audit only and never render it as a confirmed edge.
            continue
        if relation.relation_type == C.RelationType.PREREQUISITE_OF.value and (
            detail.evidence is None or not detail.evidence.is_valid
        ):
            # A prerequisite whose evidence became invalid/deleted is never
            # rendered as an evidenced dependency. The stored row remains for
            # audit; read APIs expose it honestly as unevidenced.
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
    prerequisite_edges = [
        edge["data"]
        for edge in unique_edges
        if edge["data"].get("type") == C.RelationType.PREREQUISITE_OF.value
    ]
    prerequisites_by_source: dict[str, set[str]] = {}
    for edge in prerequisite_edges:
        prerequisites_by_source.setdefault(edge["source"], set()).add(edge["target"])

    def _can_reach(start: str, target: str) -> bool:
        stack = [start]
        visited: set[str] = set()
        while stack:
            node = stack.pop()
            if node == target:
                return True
            if node in visited:
                continue
            visited.add(node)
            stack.extend(prerequisites_by_source.get(node, set()))
        return False

    for edge in prerequisite_edges:
        edge["cycle"] = _can_reach(edge["target"], edge["source"])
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


def _find_prerequisite(
    session: Session, *, user_id: str, source_id: str, target_id: str
) -> KnowledgeRelation | None:
    return session.scalar(
        select(KnowledgeRelation).where(
            KnowledgeRelation.user_id == user_id,
            KnowledgeRelation.source_concept_id == source_id,
            KnowledgeRelation.target_concept_id == target_id,
            KnowledgeRelation.relation_type == C.RelationType.PREREQUISITE_OF.value,
        )
    )


@dataclass(frozen=True)
class PrerequisiteEvidence:
    """Validated real chunk provenance for one semantic prerequisite check."""

    chunk_id: str
    content: str
    document_id: str
    version_id: str
    course_id: str
    semester_id: str
    page_no: int | None
    section_path: str | None
    preferred_quote: str | None
    source_aliases: tuple[str, ...]
    target_aliases: tuple[str, ...]


@dataclass(frozen=True)
class DependencyAssessment:
    """Traceable R7 dependency decision returned on success and error details.

    No database migration is introduced: the durable row keeps the real chunk
    pointer, exact dependency sentence, server-computed confidence and
    ``judge_method='llm'``. The assessment is returned to the caller and the
    reason codes/counts are logged without raw chunk text or secrets.
    """

    classification: str
    reason_code: str
    direction: str
    sentence: str | None
    sentence_ordinal: int | None
    char_start: int | None
    char_end: int | None
    markers: tuple[str, ...]
    keyword_match_score: float
    evidence_strength: float
    llm_confidence: float | None
    final_confidence: float | None
    judge_method: str
    judge_impl: str | None
    judge_model_label: str | None
    prompt_version: str
    rule_version: str
    human_confirmed: bool
    reason: str
    evidence_chunk_id: str
    document_id: str
    version_id: str
    course_id: str
    semester_id: str
    page_no: int | None
    section_path: str | None
    source_concept_id: str | None = None
    target_concept_id: str | None = None
    suggested_source_concept_id: str | None = None
    suggested_target_concept_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "classification": self.classification,
            "reason_code": self.reason_code,
            "direction": self.direction,
            "sentence": self.sentence,
            "sentence_ordinal": self.sentence_ordinal,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "markers": list(self.markers),
            "keyword_match_score": self.keyword_match_score,
            "evidence_strength": self.evidence_strength,
            "llm_confidence": self.llm_confidence,
            "final_confidence": self.final_confidence,
            "judge_method": self.judge_method,
            "judge_impl": self.judge_impl,
            "judge_model_label": self.judge_model_label,
            "prompt_version": self.prompt_version,
            "rule_version": self.rule_version,
            "human_confirmed": self.human_confirmed,
            "reason": self.reason,
            "evidence_chunk_id": self.evidence_chunk_id,
            "document_id": self.document_id,
            "version_id": self.version_id,
            "course_id": self.course_id,
            "semester_id": self.semester_id,
            "page_no": self.page_no,
            "section_path": self.section_path,
            "source_concept_id": self.source_concept_id,
            "target_concept_id": self.target_concept_id,
            "suggested_source_concept_id": self.suggested_source_concept_id,
            "suggested_target_concept_id": self.suggested_target_concept_id,
        }


_GATE_FAILURE_MESSAGES = {
    "negated_dependency": "原文是否定表达，不构成先修关系。",
    "conditional_or_advisory": "原文是条件或建议性表达，默认不构成硬性先修依赖。",
    "no_explicit_dependency_predicate": (
        "原文没有明确的前置依赖表述；仅共现、普通相关、相似、应用或组成不构成先修。"
    ),
    "overlapping_concept_names": "两个概念名称存在包含关系，无法可靠判定方向；未创建先修关系。",
    "ambiguous_direction": "原文的依赖方向不明确；未创建先修关系。",
    "dependency_marker_missing": "原文缺少冻结要求的依赖表述关键词；未创建先修关系。",
    "sentence_missing_concept": "原句没有同时出现先修与后继概念；未创建先修关系。",
}


def _assessment_failure(
    assessment: DependencyAssessment, message: str, *, http_status: int = 400
) -> DependencyGateError:
    return DependencyGateError(
        message,
        reason_code=assessment.reason_code,
        classification=assessment.classification,  # type: ignore[arg-type]
        http_status=http_status,
        details=assessment.to_dict(),
    )


def _base_assessment(
    source: Concept,
    target: Concept,
    evidence: PrerequisiteEvidence,
    *,
    judge: DependencyJudge | None,
) -> dict[str, Any]:
    return {
        "classification": "unsupported",
        "reason_code": "semantic_unconfirmed",
        "direction": "none",
        "sentence": None,
        "sentence_ordinal": None,
        "char_start": None,
        "char_end": None,
        "markers": (),
        "keyword_match_score": 0.0,
        "evidence_strength": 0.4,
        "llm_confidence": None,
        "final_confidence": None,
        "judge_method": "llm",
        "judge_impl": type(judge).__name__ if judge is not None else None,
        "judge_model_label": getattr(judge, "model_label", None),
        "prompt_version": JUDGE_PROMPT_VERSION,
        "rule_version": RULE_VERSION,
        "human_confirmed": True,
        "reason": "",
        "evidence_chunk_id": evidence.chunk_id,
        "document_id": evidence.document_id,
        "version_id": evidence.version_id,
        "course_id": evidence.course_id,
        "semester_id": evidence.semester_id,
        "page_no": evidence.page_no,
        "section_path": evidence.section_path,
        "source_concept_id": source.id,
        "target_concept_id": target.id,
    }


def _validate_prerequisite_evidence(
    session: Session,
    *,
    user_id: str,
    source: Concept,
    target: Concept,
    evidence_chunk_id: str,
    evidence_quote: str | None,
    human_confirmed: bool,
) -> PrerequisiteEvidence:
    """Require human confirmation, a real current READY child, co-occurrence and quote."""
    if human_confirmed is not True:
        raise DependencyGateError(
            "登记先修关系需要人工明确确认原文；未创建先修关系。",
            reason_code="human_confirmation_required",
            classification="unsupported",
        )
    if not isinstance(evidence_chunk_id, str) or not evidence_chunk_id.strip():
        raise DependencyGateError(
            "先修关系必须绑定真实证据块。",
            reason_code="evidence_chunk_required",
            classification="unsupported",
        )
    row = session.execute(
        select(
            Chunk.id,
            Chunk.content,
            Document.id,
            DocumentVersion.id,
            Course.id,
            Semester.id,
            Chunk.page_start,
            Chunk.section_path,
        )
        .select_from(Chunk)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Chunk.id == evidence_chunk_id,
            Chunk.user_id == user_id,
            Chunk.chunk_type == "child",
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            Course.user_id == user_id,
            Semester.user_id == user_id,
            Document.deleted_at.is_(None),
            DocumentVersion.status == C.DocumentStatus.READY.value,
            DocumentVersion.id == Document.current_version_id,
        )
    ).first()
    if row is None:
        raise DependencyGateError(
            "只有当前 READY 版本中可定位的真实子块才能作为先修关系证据。",
            reason_code="evidence_not_current_ready",
            classification="unsupported",
        )
    concept_ids = set(
        session.scalars(
            select(ConceptOccurrence.concept_id).where(
                ConceptOccurrence.user_id == user_id,
                ConceptOccurrence.chunk_id == evidence_chunk_id,
                ConceptOccurrence.concept_id.in_([source.id, target.id]),
            )
        ).all()
    )
    if concept_ids != {source.id, target.id}:
        raise DependencyGateError(
            "证据块必须同时包含先修概念与后继概念，普通相关证据不能冒充先修。",
            reason_code="cooccurrence_required",
            classification="related_to",
        )
    content = row[1] or ""
    preferred_quote: str | None = None
    if evidence_quote is not None:
        if not isinstance(evidence_quote, str):
            raise DependencyGateError(
                "evidence_quote 必须是字符串原文片段。",
                reason_code="evidence_quote_invalid",
                classification="unsupported",
            )
        quote = evidence_quote.strip()
        if quote:
            if len(quote) > MAX_EVIDENCE_QUOTE or quote not in content:
                raise DependencyGateError(
                    "evidence_quote 必须是证据块原文的真实子串（不超过 300 字）。",
                    reason_code="evidence_quote_invalid",
                    classification="unsupported",
                )
            preferred_quote = quote
    aliases = _aliases_for(session, [source.id, target.id])
    return PrerequisiteEvidence(
        chunk_id=row[0],
        content=content,
        document_id=row[2],
        version_id=row[3],
        course_id=row[4],
        semester_id=row[5],
        page_no=row[6],
        section_path=row[7],
        preferred_quote=preferred_quote,
        source_aliases=tuple(aliases.get(source.id, [])),
        target_aliases=tuple(aliases.get(target.id, [])),
    )


def _construct_assessment(base: dict[str, Any], **overrides: Any) -> DependencyAssessment:
    """Merge defaults with explicit overrides without duplicate keyword errors."""
    return DependencyAssessment(**{**base, **overrides})


def _assess_dependency(
    session: Session,
    *,
    user_id: str,
    source: Concept,
    target: Concept,
    evidence: PrerequisiteEvidence,
    judge: DependencyJudge | None,
) -> DependencyAssessment:
    """Run sentence gate, structured judge and server verification; fail closed."""
    del session, user_id  # provenance was already verified; kept for a clear call boundary
    base = _base_assessment(source, target, evidence, judge=judge)
    source_names = [source.name, *evidence.source_aliases]
    target_names = [target.name, *evidence.target_aliases]
    candidates = candidate_sentences(
        evidence.content,
        source_names=source_names,
        target_names=target_names,
        preferred_quote=evidence.preferred_quote,
    )
    normalized_evidence = normalize_concept(evidence.content)
    concepts_here = concept_group_present(
        normalized_evidence,
        tuple(normalize_concept(name) for name in source_names if normalize_concept(name)),
    ) and concept_group_present(
        normalized_evidence,
        tuple(normalize_concept(name) for name in target_names if normalize_concept(name)),
    )
    if not candidates:
        if evidence.preferred_quote is not None:
            reason_code = "evidence_quote_not_dependency_sentence"
            message = "evidence_quote 必须是同时包含两个概念的真实原句片段；未创建先修关系。"
        else:
            reason_code = (
                "no_single_dependency_sentence" if concepts_here else "concepts_not_in_chunk_text"
            )
            message = "证据块中没有同时包含两个概念的原句；仅共现或未定位不构成先修关系。"
        assessment = _construct_assessment(
            base,
            classification="related_to" if concepts_here else "unsupported",
            reason_code=reason_code,
            reason=message,
        )
        raise _assessment_failure(assessment, message)

    gated: list[tuple[EvidenceSentence, Any]] = []
    failed: list[tuple[EvidenceSentence, Any]] = []
    for sentence in candidates:
        gate = deterministic_gate(
            sentence.text,
            source_name=source.name,
            target_name=target.name,
            source_aliases=evidence.source_aliases,
            target_aliases=evidence.target_aliases,
        )
        if gate.passed:
            gated.append((sentence, gate))
        else:
            failed.append((sentence, gate))
    if not gated:
        sentence, gate = failed[0]
        message = _GATE_FAILURE_MESSAGES.get(
            gate.reason_code, "原句未通过确定性的依赖语义必要条件；未创建先修关系。"
        )
        classification = gate.classification
        if classification == "related_to" and not concepts_here:
            classification = "unsupported"
        assessment = _construct_assessment(
            base,
            classification=classification,
            reason_code=gate.reason_code,
            direction=gate.direction,
            sentence=sentence.text,
            sentence_ordinal=sentence.ordinal,
            char_start=sentence.char_start,
            char_end=sentence.char_end,
            markers=gate.markers,
            keyword_match_score=gate.keyword_match_score,
            evidence_strength=gate.evidence_strength,
            reason=message,
        )
        raise _assessment_failure(assessment, message)

    if judge is None:
        message = "语义判定器未配置；无法确认语义，未创建先修关系。"
        assessment = _construct_assessment(
            base,
            reason_code="judge_not_configured",
            sentence=gated[0][0].text,
            sentence_ordinal=gated[0][0].ordinal,
            char_start=gated[0][0].char_start,
            char_end=gated[0][0].char_end,
            markers=gated[0][1].markers,
            keyword_match_score=gated[0][1].keyword_match_score,
            evidence_strength=gated[0][1].evidence_strength,
            reason=message,
        )
        raise _assessment_failure(assessment, message, http_status=503)

    request = DependencyJudgeRequest(
        source_name=source.name,
        target_name=target.name,
        source_aliases=evidence.source_aliases,
        target_aliases=evidence.target_aliases,
        evidence_sentences=tuple(sentence for sentence, _gate in gated),
        chunk_id=evidence.chunk_id,
        document_id=evidence.document_id,
        version_id=evidence.version_id,
        course_id=evidence.course_id,
        semester_id=evidence.semester_id,
        page_no=evidence.page_no,
        section_path=evidence.section_path,
    )
    try:
        raw_decision = judge.judge(request)
    except Exception as exc:
        error_name = type(exc).__name__
        if isinstance(exc, DependencyJudgeOutputError):
            reason_code = "judge_invalid_output"
        elif "Timeout" in error_name:
            reason_code = "judge_timeout"
        elif error_name in {"CallNotAuthorizedError", "BudgetExceededError", "BudgetStateError"}:
            reason_code = "judge_not_authorized_or_budget_unavailable"
        elif error_name == "UpstreamCallError":
            reason_code = "judge_upstream_error"
        else:
            reason_code = "judge_failed"
        message = "语义判定服务不可用或输出无效；无法确认语义，未创建先修关系。"
        logger.warning("r7_prerequisite_judge_failure reason=%s impl=%s", reason_code, error_name)
        assessment = _construct_assessment(
            base,
            reason_code=reason_code,
            sentence=gated[0][0].text,
            sentence_ordinal=gated[0][0].ordinal,
            char_start=gated[0][0].char_start,
            char_end=gated[0][0].char_end,
            markers=gated[0][1].markers,
            keyword_match_score=gated[0][1].keyword_match_score,
            evidence_strength=gated[0][1].evidence_strength,
            reason=message,
        )
        raise _assessment_failure(assessment, message, http_status=503) from None

    try:
        decision: DependencyDecision = parse_judge_decision(raw_decision)
    except DependencyJudgeOutputError:
        message = "语义判定输出不是严格有效的 JSON 结构；未创建先修关系。"
        assessment = _construct_assessment(
            base,
            reason_code="judge_invalid_output",
            sentence=gated[0][0].text,
            sentence_ordinal=gated[0][0].ordinal,
            char_start=gated[0][0].char_start,
            char_end=gated[0][0].char_end,
            markers=gated[0][1].markers,
            keyword_match_score=gated[0][1].keyword_match_score,
            evidence_strength=gated[0][1].evidence_strength,
            reason=message,
        )
        raise _assessment_failure(assessment, message, http_status=503) from None

    index = decision.evidence_sentence_index
    if index is None or not 0 <= index < len(gated):
        message = "语义判定引用的候选句索引无效；未创建先修关系。"
        assessment = _construct_assessment(
            base,
            reason_code="judge_evidence_index_invalid",
            direction=decision.direction,
            llm_confidence=decision.confidence,
            reason=message,
        )
        raise _assessment_failure(assessment, message)

    sentence, gate = gated[index]
    chosen = {
        **{
            key: value
            for key, value in base.items()
            if key not in {"classification", "reason_code"}
        },
        "direction": decision.direction,
        "sentence": sentence.text,
        "sentence_ordinal": sentence.ordinal,
        "char_start": sentence.char_start,
        "char_end": sentence.char_end,
        "markers": gate.markers,
        "keyword_match_score": gate.keyword_match_score,
        "evidence_strength": gate.evidence_strength,
        "llm_confidence": decision.confidence,
        "reason": decision.reason,
    }

    if not decision.has_dependency or decision.direction == "none":
        message = "语义判定未确认前置依赖；不创建先修关系（最多作为普通相关或未决）。"
        assessment = _construct_assessment(
            chosen,
            classification="related_to" if concepts_here else "unsupported",
            reason_code="judge_no_dependency",
        )
        raise _assessment_failure(assessment, message)

    if decision.direction != gate.direction:
        message = "语义判定方向与原文依赖句式不一致；无法确认，未创建先修关系。"
        assessment = _construct_assessment(
            chosen,
            classification="related_to",
            reason_code="direction_disagreement",
        )
        raise _assessment_failure(assessment, message)

    if decision.direction != "A_to_B":
        message = (
            f"原文依赖方向与提交方向相反：{target.name} → {source.name}；"
            "未自动创建反向关系，请交换先修/后继后重新提交。"
        )
        assessment = _construct_assessment(
            chosen,
            classification="unsupported",
            reason_code="direction_mismatch",
            suggested_source_concept_id=target.id,
            suggested_target_concept_id=source.id,
        )
        raise _assessment_failure(assessment, message)

    quote = decision.evidence_quote.strip()
    sentence_text = sentence.text.strip()
    if not quote or quote not in sentence_text:
        message = "语义判定返回的 evidence_quote 不是所选原句的真实子串；未创建先修关系。"
        assessment = _construct_assessment(
            chosen,
            classification="unsupported",
            reason_code="evidence_quote_mismatch",
        )
        raise _assessment_failure(assessment, message)
    if len(sentence_text) > MAX_EVIDENCE_QUOTE:
        message = "依赖原句超过 300 字，无法完整保存证据；未创建先修关系。"
        assessment = _construct_assessment(
            chosen,
            classification="unsupported",
            reason_code="evidence_sentence_too_long",
        )
        raise _assessment_failure(assessment, message)

    final_confidence = round(decision.confidence * gate.evidence_strength, 6)
    chosen["final_confidence"] = final_confidence
    if decision.confidence < MIN_LLM_CONFIDENCE:
        message = "语义判定置信度低于 0.6；未创建先修关系。"
        assessment = _construct_assessment(
            chosen,
            classification="related_to" if concepts_here else "unsupported",
            reason_code="low_llm_confidence",
        )
        raise _assessment_failure(assessment, message)
    if final_confidence < MIN_FINAL_CONFIDENCE:
        message = "llm_confidence × evidence_strength 低于 0.6；未创建先修关系。"
        assessment = _construct_assessment(
            chosen,
            classification="related_to" if concepts_here else "unsupported",
            reason_code="low_final_confidence",
        )
        raise _assessment_failure(assessment, message)

    final_chosen = {
        **chosen,
        "reason": chosen["reason"] or "原文明确表达依赖且语义判定确认。",
    }
    return DependencyAssessment(
        **final_chosen,
        classification="prerequisite",
        reason_code="semantic_verified",
    )


def _concept_dimensions(
    session: Session, *, user_id: str, concept_ids: list[str]
) -> dict[str, dict[str, set[str]]]:
    result: dict[str, dict[str, set[str]]] = {
        concept_id: {"courses": set(), "semesters": set()} for concept_id in concept_ids
    }
    rows = session.execute(
        select(
            ConceptOccurrence.concept_id,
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
            ConceptOccurrence.concept_id.in_(concept_ids),
            Chunk.user_id == user_id,
            Chunk.chunk_type == "child",
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            Course.user_id == user_id,
            Semester.user_id == user_id,
            Document.deleted_at.is_(None),
            DocumentVersion.status == C.DocumentStatus.READY.value,
            DocumentVersion.id == Document.current_version_id,
            ConceptOccurrence.version_id == DocumentVersion.id,
        )
    ).all()
    for concept_id, course_id, semester_id in rows:
        target = result.get(concept_id)
        if target is None:
            continue
        target["courses"].add(course_id)
        target["semesters"].add(semester_id)
    return result


def _cross_flags(
    dimensions: dict[str, dict[str, set[str]]], source_id: str, target_id: str
) -> tuple[bool, bool]:
    source = dimensions.get(source_id, {"courses": set(), "semesters": set()})
    target = dimensions.get(target_id, {"courses": set(), "semesters": set()})
    cross_course = any(left != right for left in source["courses"] for right in target["courses"])
    cross_semester = any(
        left != right for left in source["semesters"] for right in target["semesters"]
    )
    return cross_semester, cross_course


def _ensure_related_relation(
    session: Session,
    *,
    user_id: str,
    source_id: str,
    target_id: str,
    confidence: float,
    evidence_chunk_id: str,
    evidence_quote: str,
    cross_semester: bool,
    cross_course: bool,
) -> KnowledgeRelation:
    """Return a real related_to edge for a downgraded prerequisite; never prerequisite."""
    left, right = sorted((source_id, target_id))
    existing = session.scalar(
        select(KnowledgeRelation).where(
            KnowledgeRelation.user_id == user_id,
            KnowledgeRelation.source_concept_id == left,
            KnowledgeRelation.target_concept_id == right,
            KnowledgeRelation.relation_type == C.RelationType.RELATED_TO.value,
        )
    )
    if existing is not None:
        return existing
    relation = KnowledgeRelation(
        id=new_uuid(),
        user_id=user_id,
        source_concept_id=left,
        target_concept_id=right,
        relation_type=C.RelationType.RELATED_TO.value,
        confidence=float(confidence),
        evidence_chunk_id=evidence_chunk_id,
        evidence_quote=evidence_quote,
        judge_method="manual",
        cross_semester=int(cross_semester),
        cross_course=int(cross_course),
    )
    session.add(relation)
    session.flush()
    return relation


def _demote_prerequisite_to_related(
    session: Session, relation: KnowledgeRelation
) -> KnowledgeRelation:
    """Keep one directional prerequisite and downgrade the competing one."""
    existing_related = session.scalar(
        select(KnowledgeRelation).where(
            KnowledgeRelation.user_id == relation.user_id,
            KnowledgeRelation.source_concept_id.in_(
                (relation.source_concept_id, relation.target_concept_id)
            ),
            KnowledgeRelation.target_concept_id.in_(
                (relation.source_concept_id, relation.target_concept_id)
            ),
            KnowledgeRelation.relation_type == C.RelationType.RELATED_TO.value,
        )
    )
    # Prefer the canonical related edge if one already exists, so the graph
    # never has duplicate undirected representations.
    if existing_related is not None and {
        existing_related.source_concept_id,
        existing_related.target_concept_id,
    } == {relation.source_concept_id, relation.target_concept_id}:
        session.delete(relation)
        session.flush()
        return existing_related
    left, right = sorted((relation.source_concept_id, relation.target_concept_id))
    relation.source_concept_id = left
    relation.target_concept_id = right
    relation.relation_type = C.RelationType.RELATED_TO.value
    relation.judge_method = "manual"
    session.flush()
    return relation


def _apply_verified_fields(
    relation: KnowledgeRelation,
    *,
    assessment: DependencyAssessment,
    source_id: str,
    target_id: str,
    evidence: PrerequisiteEvidence,
    cross_semester: bool,
    cross_course: bool,
) -> None:
    relation.source_concept_id = source_id
    relation.target_concept_id = target_id
    relation.relation_type = C.RelationType.PREREQUISITE_OF.value
    relation.confidence = float(assessment.final_confidence or 0.0)
    relation.evidence_chunk_id = evidence.chunk_id
    relation.evidence_quote = (assessment.sentence or "")[:MAX_EVIDENCE_QUOTE]
    # Frozen 06 requires LLM judgment + source. Even when a human confirmed the
    # action, the verification method recorded is the structured semantic judge.
    relation.judge_method = "llm"
    relation.cross_semester = int(cross_semester)
    relation.cross_course = int(cross_course)


def register_prerequisite(
    session: Session,
    *,
    user_id: str,
    source_id: str,
    target_id: str,
    evidence_chunk_id: str,
    evidence_quote: str | None = None,
    human_confirmed: bool = False,
    judge: DependencyJudge | None = None,
) -> PrerequisiteMutation:
    """Register a ``source prerequisite_of target`` relation after R7 gates.

    The caller's confidence is not accepted; the server computes
    ``llm_confidence × evidence_strength`` and requires the final value ≥ 0.6.
    Any missing/failed gate writes no prerequisite row (fail closed). A human
    confirmation flag and the UI action never bypass evidence or semantics.
    Legacy unverified manual rows are hidden from confirmed-prerequisite reads
    and are upgraded in place only after a successful semantic verification.
    """
    if source_id == target_id:
        raise DependencyGateError(
            "先修关系不能自环。", reason_code="self_loop", classification="unsupported"
        )
    if human_confirmed is not True:
        raise DependencyGateError(
            "登记先修关系需要人工明确确认原文；未创建先修关系。",
            reason_code="human_confirmation_required",
            classification="unsupported",
        )
    source = _owned_concept(session, user_id=user_id, concept_id=source_id)
    target = _owned_concept(session, user_id=user_id, concept_id=target_id)
    if source is None or target is None:
        raise DependencyGateError(
            "先修关系两端必须是当前用户自己的真实概念。",
            reason_code="concept_not_owned",
            classification="unsupported",
        )
    evidence = _validate_prerequisite_evidence(
        session,
        user_id=user_id,
        source=source,
        target=target,
        evidence_chunk_id=evidence_chunk_id,
        evidence_quote=evidence_quote,
        human_confirmed=human_confirmed,
    )
    assessment = _assess_dependency(
        session,
        user_id=user_id,
        source=source,
        target=target,
        evidence=evidence,
        judge=judge,
    )
    value = float(assessment.final_confidence or 0.0)
    related_id: str | None = None
    dimensions = _concept_dimensions(session, user_id=user_id, concept_ids=[source_id, target_id])
    cross_semester, cross_course = _cross_flags(dimensions, source_id, target_id)

    forward = _find_prerequisite(session, user_id=user_id, source_id=source_id, target_id=target_id)
    reverse = _find_prerequisite(session, user_id=user_id, source_id=target_id, target_id=source_id)
    forward_verified = forward is not None and _is_verified_prerequisite(forward)
    reverse_verified = reverse is not None and _is_verified_prerequisite(reverse)

    # Inconsistent legacy data may already hold two verified directions. Keep
    # the higher-confidence verified direction and downgrade the other.
    if forward_verified and reverse_verified:
        assert forward is not None and reverse is not None
        if forward.confidence >= reverse.confidence:
            demoted = _demote_prerequisite_to_related(session, reverse)
            related_id = demoted.id
            logger.warning(
                "检测到双向已验证先修关系，保留高置信方向 source=%s target=%s demoted=%s",
                forward.source_concept_id,
                forward.target_concept_id,
                demoted.id,
            )
        else:
            demoted = _demote_prerequisite_to_related(session, forward)
            related_id = demoted.id
            logger.warning(
                "检测到双向已验证先修关系，保留高置信方向 source=%s target=%s demoted=%s",
                reverse.source_concept_id,
                reverse.target_concept_id,
                demoted.id,
            )
        forward = _find_prerequisite(
            session, user_id=user_id, source_id=source_id, target_id=target_id
        )
        reverse = _find_prerequisite(
            session, user_id=user_id, source_id=target_id, target_id=source_id
        )
        forward_verified = forward is not None and _is_verified_prerequisite(forward)
        reverse_verified = reverse is not None and _is_verified_prerequisite(reverse)

    if forward_verified:
        assert forward is not None
        if value > forward.confidence:
            _apply_verified_fields(
                forward,
                assessment=assessment,
                source_id=source_id,
                target_id=target_id,
                evidence=evidence,
                cross_semester=cross_semester,
                cross_course=cross_course,
            )
            session.flush()
            return PrerequisiteMutation(
                outcome="updated",
                relation=forward,
                related_relation_id=related_id,
                message="已更新经服务端语义校验的先修关系置信度与原句证据。",
                assessment=assessment,
            )
        return PrerequisiteMutation(
            outcome="unchanged",
            relation=forward,
            related_relation_id=related_id,
            message="同方向已验证先修关系已存在；保留现有记录。",
            assessment=assessment,
        )

    if reverse_verified:
        assert reverse is not None
        if value > reverse.confidence:
            demoted = _demote_prerequisite_to_related(session, reverse)
            related_id = demoted.id
            if forward is not None:
                _apply_verified_fields(
                    forward,
                    assessment=assessment,
                    source_id=source_id,
                    target_id=target_id,
                    evidence=evidence,
                    cross_semester=cross_semester,
                    cross_course=cross_course,
                )
                session.flush()
                logger.warning(
                    "先修关系方向冲突：新方向置信度更高，原已验证反向已降级为 related_to id=%s",
                    related_id,
                )
                return PrerequisiteMutation(
                    outcome="reverse_conflict_replaced_existing",
                    relation=forward,
                    related_relation_id=related_id,
                    message="检测到反向已验证先修关系；新方向置信度更高，旧反向已降级为普通相关。",
                    assessment=assessment,
                )
            relation = KnowledgeRelation(
                id=new_uuid(),
                user_id=user_id,
                source_concept_id=source_id,
                target_concept_id=target_id,
                relation_type=C.RelationType.PREREQUISITE_OF.value,
                confidence=value,
                evidence_chunk_id=evidence.chunk_id,
                evidence_quote=(assessment.sentence or "")[:MAX_EVIDENCE_QUOTE],
                judge_method="llm",
                cross_semester=int(cross_semester),
                cross_course=int(cross_course),
            )
            session.add(relation)
            session.flush()
            logger.warning(
                "先修关系方向冲突：新方向置信度更高，原已验证反向已降级为 related_to id=%s",
                related_id,
            )
            return PrerequisiteMutation(
                outcome="reverse_conflict_replaced_existing",
                relation=relation,
                related_relation_id=related_id,
                message="检测到反向已验证先修关系；新方向置信度更高，旧反向已降级为普通相关。",
                assessment=assessment,
            )
        related = _ensure_related_relation(
            session,
            user_id=user_id,
            source_id=source_id,
            target_id=target_id,
            confidence=value,
            evidence_chunk_id=evidence.chunk_id,
            evidence_quote=(assessment.sentence or "")[:MAX_EVIDENCE_QUOTE],
            cross_semester=cross_semester,
            cross_course=cross_course,
        )
        logger.warning(
            "先修关系方向冲突：保留现有已验证反向关系 id=%s，本次候选降级为 related_to id=%s",
            reverse.id,
            related.id,
        )
        return PrerequisiteMutation(
            outcome="reverse_conflict_kept_existing",
            relation=reverse,
            related_relation_id=related.id,
            message="检测到反向已验证先修关系且其置信度不低于本次候选；保留原方向，本次仅作为普通相关。",
            assessment=assessment,
        )

    if forward is not None:
        # Legacy manual rows were never verified by the semantic gate. A valid
        # R7 verification upgrades the same-direction row in place (stable ID).
        _apply_verified_fields(
            forward,
            assessment=assessment,
            source_id=source_id,
            target_id=target_id,
            evidence=evidence,
            cross_semester=cross_semester,
            cross_course=cross_course,
        )
        session.flush()
        logger.info(
            "r7_prerequisite_upgraded_legacy relation_id=%s source=%s target=%s",
            forward.id,
            source_id,
            target_id,
        )
        return PrerequisiteMutation(
            outcome="updated",
            relation=forward,
            related_relation_id=related_id,
            message="原人工未核实先修关系已通过服务端语义校验并升级；普通未核实行不再展示为已确认先修。",
            assessment=assessment,
        )

    relation = KnowledgeRelation(
        id=new_uuid(),
        user_id=user_id,
        source_concept_id=source_id,
        target_concept_id=target_id,
        relation_type=C.RelationType.PREREQUISITE_OF.value,
        confidence=value,
        evidence_chunk_id=evidence.chunk_id,
        evidence_quote=(assessment.sentence or "")[:MAX_EVIDENCE_QUOTE],
        judge_method="llm",
        cross_semester=int(cross_semester),
        cross_course=int(cross_course),
    )
    session.add(relation)
    session.flush()
    logger.info(
        "r7_prerequisite_verified relation_id=%s source=%s target=%s "
        "llm_confidence=%.4f evidence_strength=%.4f final_confidence=%.4f "
        "rule_version=%s prompt_version=%s",
        relation.id,
        source_id,
        target_id,
        assessment.llm_confidence or 0.0,
        assessment.evidence_strength,
        value,
        assessment.rule_version,
        assessment.prompt_version,
    )
    return PrerequisiteMutation(
        outcome="created",
        relation=relation,
        related_relation_id=related_id,
        message="已登记经服务端语义校验的先修关系，并绑定原句与真实证据。",
        assessment=assessment,
    )


def add_manual_prerequisite(
    session: Session,
    *,
    user_id: str,
    source_id: str,
    target_id: str,
    evidence_chunk_id: str,
    evidence_quote: str | None = None,
    human_confirmed: bool = True,
    judge: DependencyJudge | None = None,
) -> KnowledgeRelation:
    """Compatibility wrapper around the verified registration boundary."""
    return register_prerequisite(
        session,
        user_id=user_id,
        source_id=source_id,
        target_id=target_id,
        evidence_chunk_id=evidence_chunk_id,
        evidence_quote=evidence_quote,
        human_confirmed=human_confirmed,
        judge=judge,
    ).relation


__all__ = [
    "BASE_TERMS",
    "ConceptRefreshReport",
    "PrerequisiteMutation",
    "add_manual_prerequisite",
    "build_graph",
    "concept_detail",
    "concept_timeline",
    "extract_section_title",
    "extract_terms",
    "get_relation",
    "list_concepts",
    "matched_concepts",
    "normalize_concept",
    "refresh_user_concepts",
    "refresh_user_concepts_with_report",
    "register_prerequisite",
    "relation_detail",
    "trace_concepts",
]
