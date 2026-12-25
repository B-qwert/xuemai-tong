"""Build v4-candidate from v3-candidate after the 2026-12-24 leader spot-check.

This script never overwrites historical dataset directories.  It creates
v4-candidate, flags all not-yet-confirmed items, and avoids claiming full
human verification.  Runtime version IDs are added later from the real v4
runtime mapping (never invented here).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

EVALUATION = Path(__file__).resolve().parents[1]
REPO = EVALUATION.parent
SOURCE = EVALUATION / "datasets" / "v3-candidate"
OUTPUT = EVALUATION / "datasets" / "v4-candidate"
INVENTORY = EVALUATION / "reports" / "stage07-parser-inventory.json"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


INV = json.loads(INVENTORY.read_text(encoding="utf-8"))
DOCS = {d["file_id"]: d for d in INV["documents"]}
V3_QUERIES = read_jsonl(SOURCE / "queries.jsonl")
V3_QRELS = read_jsonl(SOURCE / "qrels.jsonl")
Q_BY_ID = {q["id"]: copy.deepcopy(q) for q in V3_QUERIES}
REL_BY_Q: dict[str, list[dict[str, Any]]] = {}
for r in V3_QRELS:
    REL_BY_Q.setdefault(r["query_id"], []).append(copy.deepcopy(r))

DECISIONS: list[dict[str, Any]] = [
    {
        "query_id": "q005",
        "split": "test",
        "decision_code": "A",
        "decision": "通过",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留现有函数与栈的跨学期知识题、标准答案及必要证据；无补充意见。",
        "implementation": "unchanged_retained",
    },
    {
        "query_id": "q010",
        "split": "test",
        "decision_code": "A",
        "decision": "通过，附评分细化",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留现有题目及证据；评分必须要求解释 B+ 树有序叶节点链表与范围查询、排序之间的关系，而不是仅断言适合。",
        "implementation": "expected_answer_points_and_grading_requirement_clarified",
    },
    {
        "query_id": "q015",
        "split": "test",
        "decision_code": "B",
        "decision": "待修订",
        "disposition_bucket": "pending_revision",
        "decision_text": "保留知识主题及答案；优先核验 D07 当前版本是否有等价必要证据，有则正式重绑；不足则仅本题显式历史范围。",
        "implementation": "verified_current_v2_evidence_and_rebound",
    },
    {
        "query_id": "q020",
        "split": "test",
        "decision_code": "B",
        "decision": "待重新设计",
        "disposition_bucket": "pending_revision",
        "decision_text": "保留题号、test、multi_hop 和必须跨学期属性；降低与 q010 的知识点/答案重合；不同知识点与证据组合，真实原文，新题需再次确认。",
        "implementation": "redesigned_draft_pending_leader_reconfirmation",
    },
    {
        "query_id": "q025",
        "split": "test",
        "decision_code": "A",
        "decision": "通过",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留有序表二分查找复杂度题及现有证据；无补充意见。",
        "implementation": "unchanged_retained",
    },
    {
        "query_id": "q030",
        "split": "test",
        "decision_code": "B",
        "decision": "待修订",
        "disposition_bucket": "pending_revision",
        "decision_text": "保留数据库三大范式题及答案；优先核验 D07 当前版本等价证据，有则重绑，无则显式历史范围；不得只凭此前摘要。",
        "implementation": "verified_current_v2_evidence_and_rebound",
    },
    {
        "query_id": "q035",
        "split": "test",
        "decision_code": "A",
        "decision": "通过",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留 no_answer，限定为当前资料是否详细说明 MVCC 快照读实现细节；允许引用术语说明不足；不将模型知识冒充资料；无答案题单独评价。",
        "implementation": "retained_scope_confirmed",
    },
    {
        "query_id": "q040",
        "split": "test",
        "decision_code": "A",
        "decision": "通过，附评分及证据标注修订",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留 ambiguous；允许主动澄清或按资料分算法回答；澄清不因缺引用判错；分类回答要证据；证据必要性按路径；重核快排证据等级；歧义能力单独统计。",
        "implementation": "path_specific_scoring_and_qrel_metadata_updated",
    },
    {
        "query_id": "q001",
        "split": "tune",
        "decision_code": "A",
        "decision": "通过",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留当前修订后的题目、答案及证据；必须覆盖冒泡平均复杂度及六种内部排序，不恢复无证据的“更高效”。",
        "implementation": "unchanged_retained",
    },
    {
        "query_id": "q003",
        "split": "tune",
        "decision_code": "B",
        "decision": "待重新设计",
        "disposition_bucket": "pending_revision",
        "decision_text": "保留 tune 与 cross_semester；降低与测试集 q010/q020 知识点及答案重合；必须有真实跨学期必要证据；新题需再次确认。",
        "implementation": "redesigned_draft_pending_leader_reconfirmation",
    },
    {
        "query_id": "q007",
        "split": "tune",
        "decision_code": "B",
        "decision": "待重新设计",
        "disposition_bucket": "pending_revision",
        "decision_text": "新题必须真的需要两个学期各自不可替代的答案要点；不得靠给原题增加 D02 引用制造必要性；保留 tune/cross_semester；需再次确认。",
        "implementation": "redesigned_draft_pending_leader_reconfirmation",
    },
    {
        "query_id": "q011",
        "split": "tune",
        "decision_code": "B",
        "decision": "待重新设计",
        "disposition_bucket": "pending_revision",
        "decision_text": "知识关联必须真实，降低与 q025 重合；不得强建原文未支持的二分查找—数据库索引实现关系；保留 tune/cross_semester；需再次确认。",
        "implementation": "redesigned_draft_pending_leader_reconfirmation",
    },
    {
        "query_id": "q012",
        "split": "tune",
        "decision_code": "A",
        "decision": "通过",
        "disposition_bucket": "agree_retain",
        "decision_text": "保留同学期 D01 PDF 与 D09 TXT 的冒泡排序对比和 multi_hop；必须两份证据，不能只看一份，且不统计为跨学期检索。",
        "implementation": "retained_retention_requirements_recorded",
    },
    {
        "query_id": "q013",
        "split": "tune",
        "decision_code": "A",
        "decision": "同意修订方向，待落实",
        "disposition_bucket": "pending_revision",
        "decision_text": "按建议方向补充循环作用、数组存储、SQL 子句及循环/数组与查询执行联系；核验原原文/等价证据/必要性；实质偏离需再次确认。",
        "implementation": "revised_from_approved_direction_pending_review",
    },
    {
        "query_id": "q014",
        "split": "tune",
        "decision_code": "A",
        "decision": "有条件通过",
        "disposition_bucket": "agree_retain",
        "decision_text": "确认 D06 v1→D07 v2 先后版本；保留版本对比、multi_hop 和仅 D06/D07 显式历史范围；阶段八补 Agent 历史能力，之前不得宣称公平 Agent 对照已执行。",
        "implementation": "retained_with_stage8_condition_and_verified_scope_pending_runtime_ids",
    },
]
DECISION_BY_Q = {d["query_id"]: d for d in DECISIONS}
AGREE_RETAIN = [
    d["query_id"] for d in DECISIONS if d["disposition_bucket"] == "agree_retain"
]
PENDING_REVISION = [
    d["query_id"] for d in DECISIONS if d["disposition_bucket"] == "pending_revision"
]
assert len(DECISIONS) == 15 and len(AGREE_RETAIN) == 8 and len(PENDING_REVISION) == 7


def _version_fields(doc_id: str) -> dict[str, Any]:
    if doc_id == "D06":
        return {
            "version_label": "v1",
            "version_relation": "confirmed_prior_version",
            "version_relation_confirmation": "leader_confirmed_2026-12-23",
            "version_relation_to": "D07",
        }
    if doc_id == "D07":
        return {
            "version_label": "v2",
            "version_relation": "confirmed_subsequent_version",
            "version_relation_confirmation": "leader_confirmed_2026-12-23",
            "version_relation_to": "D06",
        }
    return {
        "version_label": DOCS[doc_id].get("version_label"),
        "version_relation": DOCS[doc_id].get("version_relation") or "none",
        "version_relation_to": DOCS[doc_id].get("version_relation_to"),
    }


def _quote(doc_id: str, para_index: int, override: str | None = None) -> str:
    text = DOCS[doc_id]["paragraphs"][para_index]["text"]
    quote = override if override is not None else text
    if quote not in text:
        raise AssertionError(f"quote is not an exact substring: {doc_id} p{para_index}")
    return quote


def make_qrel(
    query_id: str,
    doc_id: str,
    para_index: int,
    grade: int,
    necessary: bool,
    *,
    quote: str | None = None,
    review_action: str = "v4_remediation_revision",
) -> dict[str, Any]:
    doc = DOCS[doc_id]
    para = doc["paragraphs"][para_index]
    v = _version_fields(doc_id)
    row: dict[str, Any] = {
        "query_id": query_id,
        "chunk_id": None,
        "doc_id": doc_id,
        "logical_doc_id": doc["logical_doc_id"],
        "file_name": doc["file_name"],
        "semester": doc["semester"],
        "course": doc["course"],
        "page": para.get("page"),
        "para_index": para_index,
        "section": para.get("section"),
        "evidence_quote": _quote(doc_id, para_index, quote),
        "grade": grade,
        "necessary": necessary,
        "human_verified": False,
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "reviewed_on": "2026-12-24",
        "review_action": review_action,
        "status": "ai_revision_draft_pending_human_confirmation",
        "leader_decision_state": "leader_spotcheck_2026_12_24_recorded",
        **v,
    }
    return row


def to_expected(row: dict[str, Any]) -> dict[str, Any]:
    out = {
        key: copy.deepcopy(row[key])
        for key in (
            "doc_id",
            "file_name",
            "logical_doc_id",
            "semester",
            "course",
            "page",
            "para_index",
            "section",
            "grade",
            "necessary",
            "human_verified",
            "review_method",
            "reviewer_type",
            "reviewed_on",
            "status",
            "version_label",
            "version_relation",
            "version_relation_to",
        )
        if key in row
    }
    out["quote"] = row["evidence_quote"]
    if "version_relation_confirmation" in row:
        out["version_relation_confirmation"] = row["version_relation_confirmation"]
    return out


def set_evidence(query: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    REL_BY_Q[query["id"]] = rows
    query["expected_evidence"] = [to_expected(row) for row in rows]
    query["relevant_doc_ids"] = sorted({row["doc_id"] for row in rows})
    necessary_sems = sorted({row["semester"] for row in rows if row["necessary"]})
    query["necessary_evidence_semesters"] = necessary_sems
    query["semester"] = sorted({row["semester"] for row in rows})
    query["course"] = sorted({row["course"] for row in rows})


def set_common_revision(
    query: dict[str, Any],
    *,
    reviewed: bool,
    requires_confirmation: bool,
    state: str,
) -> None:
    query["reviewed_on"] = "2026-12-24"
    query["review_method"] = "ai_assisted"
    query["reviewer_type"] = "ai"
    query["human_verified"] = False
    query["status"] = state
    query["requires_human_reconfirmation"] = requires_confirmation
    query["leader_decision_state"] = (
        "leader_spotcheck_2026_12_24_recorded"
        if reviewed
        else "not_in_15_spotcheck_unreviewed"
    )
    if reviewed:
        query["leader_spotcheck_2026_12_24"] = copy.deepcopy(DECISION_BY_Q[query["id"]])


# --- New drafts requiring leader reconfirmation ---------------------------

# q003: avoid the q010/q020 BST/B+ knowledge point; use the TXT course bridge
# plus the actual merge-sort/heap-sort properties in the current D02 data.
q003 = Q_BY_ID["q003"]
q003.update(
    {
        "query": "程序设计基础 TXT 笔记指出，后续数据结构课程会进一步介绍哪些排序方法？数据结构课件对归并排序的稳定性、时间复杂度和辅助空间分别怎样说明，堆排序又是借助什么结构在何处完成？",
        "expected_answer_points": [
            "程序设计基础 TXT 笔记指出，后续数据结构课程会进一步介绍快速排序、归并排序和堆排序及其适用场景。",
            "归并排序稳定，时间复杂度稳定为 O(n log n)，但需要额外的辅助空间。",
            "堆排序借助堆这种完全二叉树结构在数组上原地完成。",
        ],
        "expected_concepts": ["快速排序", "归并排序", "堆排序", "稳定性", "辅助空间"],
        "notes": "2026-12-24重新设计草稿（原q003与q010/q020都考BST/B+，已放弃该知识点）：用程序设计基础TXT关于后续排序的明确衔接 + 数据结构归并/堆排序原文性质。两文件分属不同学期，均不可由另一份替代。仍需队长再次确认。",
        "review_note": "项目总协调2026-12-24真实决策：q003待重新设计，保留tune与cross_semester，降低与测试集q010/q020的知识点及答案重合，必须有真实跨学期必要证据。本行是AI据此提出的新题草稿，不是人工确认结论。",
        "review_recommendation": "pending_leader_reconfirmation",
        "requires_multi_semester_evidence": True,
        "cross_semester_attribute": "required_evidence",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_revision_draft_pending_reconfirmation",
    }
)
set_evidence(
    q003,
    [
        make_qrel(
            "q003",
            "D09",
            6,
            2,
            True,
            quote="学习排序算法是后续数据结构课程中高效排序与查找的基础；数据结构课程会进一步介绍快速排序、归并排序和堆排序及其适用场景。",
        ),
        make_qrel("q003", "D02", 13, 2, True),
    ],
)

# q007: neither document alone answers the comparison; both cross-semester
# statements are explicitly necessary (not an added optional citation).
q007 = Q_BY_ID["q007"]
q007.update(
    {
        "query": "数据结构课件和数据库原理笔记第2版都谈到了排序、查找与数据库索引／查询优化的关系。请分别概述两者的原文表述，并指出它们共同强调了什么？",
        "expected_answer_points": [
            "数据结构课件指出：排序与查找是程序设计基础课程中算法的延伸，也是数据库索引与查询优化的知识基础。",
            "数据库原理笔记第2版指出：数据结构中的树、排序与查找算法会直接应用到索引结构和查询优化中；树形索引 B+ 树是对二叉树查找结构的工程化改进。",
            "两者都认为数据结构中的排序、查找等知识是数据库索引与查询优化的基础。",
        ],
        "expected_concepts": ["排序", "查找", "数据库索引", "查询优化", "课程关联"],
        "notes": "2026-12-24重新设计草稿：原q007仅D07 p17即可完整回答，D02是非必要补充，故不能充当跨学期必要证据。新题要求分别比较两个学期的原文表述并找共同点，D02 p15与D07 p17各自不可替代。仍需队长再次确认。",
        "review_note": "项目总协调2026-12-24真实决策：q007待重新设计，必须两个学期各自提供不可替代答案要点；不能靠增加D02引用制造跨学期必要性。本行是新题AI草稿，未见人工确认结论。",
        "review_recommendation": "pending_leader_reconfirmation",
        "requires_multi_semester_evidence": True,
        "cross_semester_attribute": "required_evidence",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_revision_draft_pending_reconfirmation",
    }
)
set_evidence(
    q007,
    [
        make_qrel("q007", "D02", 15, 2, True),
        make_qrel("q007", "D07", 17, 2, True),
    ],
)

# q011: real lexical/conceptual bridge through hash table / hash index only;
# no unsupported binary-search -> database index implementation claim.
q011 = Q_BY_ID["q011"]
q011.update(
    {
        "query": "数据结构课件如何说明哈希表定位数据的方式？数据库原理笔记第2版列出的常见索引实现包含哪些类型，其中是否包括哈希索引？",
        "expected_answer_points": [
            "哈希表通过哈希函数把关键字映射到存储位置。",
            "数据库原理笔记列出的常见索引实现包括 B 树、B+ 树和哈希索引。",
        ],
        "expected_concepts": ["哈希表", "哈希函数", "常见索引", "哈希索引"],
        "notes": "2026-12-24重新设计草稿：移除原文未明确支持的“二分查找→数据库索引实现”关系，改问哈希表定位方式与D07明确列出的索引实现。本版证据只列D02 p14与D07 p13；未宣称数据库哈希索引的内部实现或复杂度等于哈希表；仍需队长再次确认。",
        "review_note": "项目总协调2026-12-24真实决策：q011待重新设计，知识关联必须真实，降低与测试集q025的重合，不得强行建立原文未明确支持的二分查找与数据库索引实现关系。本行是新题AI草稿，未见人工确认结论。",
        "review_recommendation": "pending_leader_reconfirmation",
        "requires_multi_semester_evidence": True,
        "cross_semester_attribute": "required_evidence",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_revision_draft_pending_reconfirmation",
    }
)
set_evidence(
    q011,
    [
        make_qrel("q011", "D02", 14, 2, True),
        make_qrel("q011", "D07", 13, 2, True),
    ],
)

# q020: no BST/B+ content at all.  Keeps test/multi_hop and required
# multi-semester evidence with a different knowledge/evidence combination.
q020 = Q_BY_ID["q020"]
q020.update(
    {
        "query": "程序设计基础 TXT 笔记指出，后续数据结构课程会进一步介绍哪些排序方法？数据结构课件对归并排序的稳定性、时间复杂度和辅助空间分别怎样说明，堆排序又是借助什么结构在何处完成？",
        "expected_answer_points": [
            "程序设计基础 TXT 笔记指出，后续数据结构课程会进一步介绍快速排序、归并排序和堆排序及其适用场景。",
            "归并排序稳定，时间复杂度稳定为 O(n log n)，但需要额外的辅助空间。",
            "堆排序借助堆这种完全二叉树结构在数组上原地完成。",
        ],
        "expected_concepts": ["快速排序", "归并排序", "堆排序", "稳定性", "辅助空间"],
        "notes": "2026-12-24重新设计草稿：原q020与q010都考BST/B+结构/复杂度；新题完全改用TXT后续课程衔接与D02归并/堆原文特征，不以B+为答案。保留test/multi_hop及必须跨学期证据属性。仍需队长再次确认。",
        "review_note": "项目总协调2026-12-24真实决策：q020待重新设计，保留题号/test/multi_hop/必须跨学期证据属性，降低与q010知识点及答案重合，使用不同知识点及证据组合，采用真实原文。本行是新题AI草稿，不是人工确认。",
        "review_recommendation": "pending_leader_reconfirmation",
        "requires_multi_semester_evidence": True,
        "cross_semester_attribute": "secondary_required_evidence",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_revision_draft_pending_reconfirmation",
    }
)
set_evidence(
    q020,
    [
        make_qrel(
            "q020",
            "D09",
            6,
            2,
            True,
            quote="学习排序算法是后续数据结构课程中高效排序与查找的基础；数据结构课程会进一步介绍快速排序、归并排序和堆排序及其适用场景。",
        ),
        make_qrel("q020", "D02", 13, 2, True),
    ],
)

# q003 and q020 are intentionally the same candidate at this point: q003 is
# tune/cross_semester while q020 is test/multi_hop.  The leader requires new
# questions; duplicate candidates cannot be independently evaluated.
# Replace the q003 draft with the other distinct cross-semester candidate
# (time complexity vs query-optimizer cost) so there is no duplicate in v4.
q003.update(
    {
        "query": "程序设计基础中，算法的时间复杂度描述什么、常见量级有哪些？数据库原理笔记第2版的查询优化器如何估计不同执行计划的代价，并据此选择什么？",
        "expected_answer_points": [
            "时间复杂度描述输入规模增长时运行时间的增长趋势。",
            "常见量级有 O(1)、O(log n)、O(n)、O(n log n)、O(n^2)。",
            "查询优化器根据统计信息估计不同执行计划的代价，并选择连接顺序与访问方式。",
        ],
        "expected_concepts": ["时间复杂度", "查询优化器", "执行计划", "代价"],
        "notes": "2026-12-24重新设计草稿（替代原BST/B+题）：跨程序设计基础时间复杂度概念与数据库查询优化器代价估计；两者均必要，且资料没有直接断言两种“代价”是同一度量。保留tune/cross_semester及真实跨学期必要证据；与q020新题不重复。仍需队长再次确认。",
        "review_note": "项目总协调2026-12-24真实决策：q003待重新设计，保留tune/cross_semester，降低与测试集q010/q020的知识点及答案重合，使用真实跨学期必要证据，新题需再次确认。本行是AI草稿，不是人工确认。",
        "review_recommendation": "pending_leader_reconfirmation",
        "requires_multi_semester_evidence": True,
        "cross_semester_attribute": "required_evidence",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_revision_draft_pending_reconfirmation",
    }
)
set_evidence(
    q003,
    [
        make_qrel("q003", "D01", 13, 2, True),
        make_qrel("q003", "D07", 15, 2, True),
    ],
)

# --- Implemented leader directions / evidence rebindings -----------------

# q013: implement the exact confirmed direction.  Evidence is the same four
# actual paragraphs; D01 is now necessary because its facts are explicit
# answer requirements, not because a citation was added artificially.
q013 = Q_BY_ID["q013"]
q013.update(
    {
        "query": "程序设计基础中的 while、for 循环有什么作用，数组具有什么存储特征？数据库原理笔记指出这些知识与查询执行有什么联系？SQL 常用查询包含哪些子句？",
        "expected_answer_points": [
            "while 与 for 循环用于重复执行一段代码，循环需要设置合理的终止条件。",
            "数组是一组连续存储的同类型元素。",
            "循环与数组是理解数据库查询执行过程的基础。",
            "SQL 常用查询包括 SELECT、FROM、WHERE、GROUP BY、ORDER BY 等子句。",
        ],
        "expected_concepts": ["while", "for", "数组", "查询执行", "SQL"],
        "notes": "2026-12-24按队长确认方向落实（非新题）：补齐循环作用/数组存储特征/SQL子句；D01 p8,p9 与 D07 p17,p4 均直接支撑各自答案要点。未实质偏离已确认方向；实际落实结果列入复核材料。",
        "review_note": "项目总协调2026-12-24真实决策：q013同意修订方向待落实。本版按确认方向实现，D01不再是仅为制造跨学期的补充证据，而是回答循环作用/数组特征所必需；仍不标human_verified=true。",
        "review_recommendation": "leader_direction_implemented_pending_review",
        "requires_multi_semester_evidence": True,
        "cross_semester_attribute": "required_evidence",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_direction_implemented_pending_human_review",
    }
)
# Keep the four existing q013 qrel rows; refresh expected_evidence from them.
# The full actual text of D01 p8/p9 and D07 p17/p4 must support the new points.
for row in REL_BY_Q["q013"]:
    if row["doc_id"] in {"D01", "D07"} and row["para_index"] in {8, 9, 17, 4}:
        row["necessary"] = True
        row["grade"] = 2
        row["reviewed_on"] = "2026-12-24"
        row["review_action"] = "v4_revision_answer_points_use_existing_evidence"
        row["status"] = "ai_revision_draft_pending_human_confirmation"
q013["expected_evidence"] = [to_expected(row) for row in REL_BY_Q["q013"]]

# q015: D07 p10/p11 current v2 cover ACID + anomalies (actual text verified).
q015 = Q_BY_ID["q015"]
q015.update(
    {
        "notes": "2026-12-24实际原文核验：D07 v2(current) p10给出ACID四特性，p11给出脏读/不可重复读/幻读；不再需要D06 v1。D08 p7保留为非必要补充。",
        "review_note": "项目总协调2026-12-24真实决策：优先核验D07当前版本等价必要证据；存在则正式重绑。本版按实际D07 p10/p11原文重绑，不引用历史D06。",
        "review_recommendation": "leader_condition_actual_equivalence_rebound_current",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_condition_rebound_current_pending_review",
    }
)
set_evidence(
    q015,
    [
        make_qrel(
            "q015",
            "D07",
            10,
            2,
            True,
            review_action="rebind_to_current_v2_actual_text_verified",
        ),
        make_qrel(
            "q015",
            "D07",
            11,
            2,
            True,
            review_action="rebind_to_current_v2_actual_text_verified",
        ),
        make_qrel(
            "q015", "D08", 7, 1, False, review_action="retain_nonnecessary_context"
        ),
    ],
)

# q030: D07 p7 has the identical three normal-form requirements.
q030 = Q_BY_ID["q030"]
q030.update(
    {
        "notes": "2026-12-24实际原文核验：D07 v2(current) p7 逐字包含1NF不可再分、2NF完全依赖候选键、3NF不传递依赖候选键；从D06 v1重绑当前证据。",
        "review_note": "项目总协调2026-12-24真实决策：优先核验D07当前版本等价证据。实际原文核验D07 p7覆盖答案全部三点，正式重绑current D07，不引用历史D06。",
        "review_recommendation": "leader_condition_actual_equivalence_rebound_current",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_condition_rebound_current_pending_review",
    }
)
set_evidence(
    q030,
    [
        make_qrel(
            "q030",
            "D07",
            7,
            2,
            True,
            review_action="rebind_to_current_v2_actual_text_verified",
        )
    ],
)

# q016 / q029 were not in the 15 spot-check.  Rebind to the actual current
# D07 paragraphs (same facts, D07 p8 also adds BCNF) and mark for human review.
q016 = Q_BY_ID["q016"]
q016.update(
    {
        "notes": "全量D06依赖审计（2026-12-24）：D07 v2(current) p8逐字包含原D06 p8的范式化目的/异常/过度规范化代价，并补充BCNF；重绑current D07。尚未经15题抽查，列入待人工复核。",
        "review_note": "未经过2026-12-24的15题人工抽查；本轮仅依据实际D07 p8原文核验作证据重绑，human_verified保持false，需队长复核。",
        "review_recommendation": "unreviewed_revision_pending_human_review",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "unreviewed_v4_evidence_revision_pending_human_review",
        "requires_human_reconfirmation": True,
        "leader_decision_state": "not_in_15_spotcheck_unreviewed",
    }
)
set_evidence(
    q016,
    [
        make_qrel(
            "q016",
            "D07",
            8,
            2,
            True,
            review_action="unreviewed_universal_audit_current_rebind",
        )
    ],
)

q029 = Q_BY_ID["q029"]
q029.update(
    {
        "notes": "全量D06依赖审计（2026-12-24）：D07 v2(current) p10与D06 v1 p10逐字相同（ACID四特性）；重绑current D07。尚未经15题抽查，列入待人工复核。",
        "review_note": "未经过2026-12-24的15题人工抽查；D07 p10实际原文完整给出ACID四特性，重绑当前证据；human_verified=false。",
        "review_recommendation": "unreviewed_revision_pending_human_review",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "unreviewed_v4_evidence_revision_pending_human_review",
        "requires_human_reconfirmation": True,
        "leader_decision_state": "not_in_15_spotcheck_unreviewed",
    }
)
set_evidence(
    q029,
    [
        make_qrel(
            "q029",
            "D07",
            10,
            2,
            True,
            review_action="unreviewed_universal_audit_current_rebind",
        )
    ],
)

# q028 is genuinely version-specific (it asks for "第1版").  It was not in the
# 15 spot-check; make its history scope explicit and mark it for human review.
q028 = Q_BY_ID["q028"]
q028.update(
    {
        "notes": "全量D06依赖审计（2026-12-24）：题干明确询问“第1版第4节索引初步”，D07 v2是扩展后的第2版，不能当作等价当前证据；保留真实D06 v1证据，并为仅本题显式声明历史范围。尚未经15题抽查，待人工复核。",
        "review_note": "未经过2026-12-24的15题人工抽查；因题干明确指定第1版，不能静默替换为D07，改为逐题显式历史范围（仅D06 v1）。human_verified=false，待队长复核。",
        "review_recommendation": "unreviewed_history_scope_added_pending_human_review",
        "requires_explicit_history": True,
        "history_scope": {
            "file_ids": ["D06"],
            "include_history": True,
            "note": "仅因题干明确询问第1版，显式使用D06 v1；不得全局开放历史检索。",
        },
        "requires_multi_semester_evidence": False,
        "cross_semester_attribute": "none",
        "reviewed_on": "2026-12-24",
        "status": "unreviewed_v4_history_scope_pending_human_review",
        "requires_human_reconfirmation": True,
        "leader_decision_state": "not_in_15_spotcheck_unreviewed",
    }
)

# q010: only scoring wording changes; qrels stayed.
q010 = Q_BY_ID["q010"]
q010["expected_answer_points"] = [
    "二叉搜索树退化为链表时，查找时间复杂度退化为 O(n)。",
    "B+ 树的非叶子节点只存储键和指针，所有数据记录存储在叶子节点。",
    "B+ 树的叶子节点通过指针连接形成有序链表，这种结构使其能够进行范围查询与排序。",
]
q010["grading_requirements"] = [
    "评分必须要求回答解释有序叶节点链表与范围查询/排序之间的关系（至少说明可由叶链有序扫描/顺序访问），不得只断言“B+ 树适合范围查询和排序”。",
]
q010["notes"] = "2026-12-24落实队长评分细化；原题与原证据保留。"
q010["review_note"] = (
    "项目总协调2026-12-24真实决策：q010通过但评分须要求解释B+树有序叶节点链表与范围查询/排序关系，不得只断言。本版细化答案要点/评分说明，题干未改。"
)
q010["review_recommendation"] = "leader_approved_with_scoring_refinement_implemented"
q010["reviewed_on"] = "2026-12-24"
q010["status"] = "leader_spotcheck_approved_with_required_scoring_note"

# q040: path-specific requirements; both qrels are relevant but no unconditional
# "necessary" evidence (clarification path legitimately uses no citation).
q040 = Q_BY_ID["q040"]
q040.update(
    {
        "expected_answer_points": [
            "“排序的复杂度”未说明排序算法，也未说明时间/空间复杂度口径，问题存在歧义；主动请求澄清是合理回答。",
            "若按资料分算法回答：快速排序平均 O(n log n)、最坏 O(n^2)；归并排序稳定且时间 O(n log n)、需要额外辅助空间；堆排序借助堆这种完全二叉树结构在数组上原地完成。",
            "不得强制所有合理路径使用同一组必要引用：主动澄清无需引用；分类路径必须由真实资料原文支持所声明的算法与复杂度。",
        ],
        "expected_concepts": ["排序", "时间复杂度", "歧义", "澄清", "快速排序"],
        "notes": "2026-12-24按队长决策细化q040评分与证据：允许主动澄清或按资料分算法；澄清不因无引用判错；分类回答需真实证明；证据必要性按路径而定。",
        "review_note": "项目总协调2026-12-24真实决策：保留ambiguous；两种合理路径；澄清不因缺引用判错；分类回答必须证据；按路径细化必要性；重核快排证据等级；歧义处理单独统计。D02 p12直接给出快速排序平均/最坏复杂度，grade由1→2；两条qrel necessary改false以免强制同一组引用。",
        "review_recommendation": "leader_approved_path_specific_scoring_metadata_updated",
        "requires_multi_semester_evidence": False,
        "cross_semester_attribute": "none",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "status": "leader_spotcheck_approved_with_path_specific_scoring",
    }
)
answer_paths = [
    {
        "path_id": "clarification",
        "description": "主动请求澄清具体排序算法及时间/空间复杂度口径。",
        "citation_requirement": "none",
        "required_evidence": [],
        "missing_citation_is_error": False,
        "notes": "单独归类为澄清路径；不应因缺少引用判错。",
    },
    {
        "path_id": "algorithm_classification",
        "description": "依据实际资料按不同排序算法分类说明复杂度与空间特点。",
        "citation_requirement": "each_claimed_algorithm_must_be_supported",
        "required_evidence_by_algorithm": [
            {
                "algorithms": ["快速排序"],
                "required_evidence": [{"doc_id": "D02", "para_index": 12}],
            },
            {
                "algorithms": ["归并排序", "堆排序"],
                "required_evidence": [{"doc_id": "D02", "para_index": 13}],
            },
        ],
        "all_algorithms_required": False,
        "notes": "只对回答实际声称的算法检查相应证据；不要求所有合理回答引用同一组证据。",
    },
]
q040["answer_paths"] = answer_paths
q040["grading_requirements"] = [
    "主动澄清路径不因缺少引用判错，且可单独统计澄清能力。",
    "分类回答必须有实际证据；不要强制所有路径使用同一组必要引用。",
    "快速排序复杂度证据相关性等级已按直接支持重核：D02 p12 grade=2。",
    "两条qrel的necessary=false表示没有跨路径无条件必要引用，不表示它们在分类路径中不相关；路径特定证据见answer_paths。",
]
q040["evidence_policy"] = "path_specific_ambiguous_v1"
for row in REL_BY_Q["q040"]:
    if row["doc_id"] == "D02" and row["para_index"] == 12:
        row["grade"] = 2
        row["review_action"] = "v4_ambiguous_path_and_grade_recheck"
    elif row["doc_id"] == "D02" and row["para_index"] == 13:
        row["review_action"] = "v4_ambiguous_path_required_evidence_recheck"
    row["necessary"] = False
    row["reviewed_on"] = "2026-12-24"
    row["status"] = "leader_spotcheck_approved_with_path_specific_scoring"
    row["evidence_roles"] = (
        ["required_if_quicksort_is_answered"]
        if row["para_index"] == 12
        else ["required_if_merge_or_heap_is_answered"]
    )
q040["expected_evidence"] = [to_expected(row) for row in REL_BY_Q["q040"]]
q040["necessary_evidence_semesters"] = []

# q014: preserve the confirmed version-comparison question. Runtime version IDs
# are filled by a separate verified step after the fresh v4 index mapping.
q014 = Q_BY_ID["q014"]
q014.update(
    {
        "notes": "2026-12-24队长复核：A有条件通过；确认D06 v1/D07 v2同一文档先后版本，保留multi_hop与显式历史范围；Agent历史能力属阶段八，未完成前不得宣称公平Agent对照已执行。",
        "review_note": "项目总协调2026-12-24真实决策：q014有条件通过，确认D06/D07版本关系并保留历史范围；阶段八补Agent显式历史能力，之前不将其计为成功执行的公平Agent对照。",
        "review_recommendation": "leader_conditional_pass_stage8_history_required",
        "requires_explicit_history": True,
        "history_scope": {
            "file_ids": ["D06", "D07"],
            "include_history": True,
            "note": "仅本题版本对比显式启用；运行时真实version_ids由v4真实映射补入，不得全局开放历史。",
        },
        "reviewed_on": "2026-12-24",
        "status": "leader_conditional_pass_pending_stage8_history_capability",
    }
)

# The other approved retained questions get decision records without content edits.
for qid in ("q005", "q025", "q035", "q001", "q012"):
    query = Q_BY_ID[qid]
    query["leader_spotcheck_2026_12_24"] = copy.deepcopy(DECISION_BY_Q[qid])
    query["reviewed_on"] = "2026-12-24"
    query["status"] = "leader_spotcheck_approved_pending_freeze"
    query["review_recommendation"] = "leader_spotcheck_approved_2026_12_24"

# Attach the real human decision records to all 15 (including revision items),
# but never turn that into human_verified=true or fabricate names/signatures.
for qid, decision in DECISION_BY_Q.items():
    query = Q_BY_ID[qid]
    query["leader_spotcheck_2026_12_24"] = copy.deepcopy(decision)
    query["human_verified"] = False
    query["review_method"] = "ai_assisted"
    query["reviewer_type"] = "ai"
for qid in ("q003", "q007", "q011", "q013", "q015", "q020", "q030"):
    query = Q_BY_ID[qid]
    query["requires_human_reconfirmation"] = True
for qid in ("q005", "q010", "q025", "q035", "q040", "q001", "q012", "q014"):
    query = Q_BY_ID[qid]
    query.setdefault("requires_human_reconfirmation", False)

# Structural and evidence invariants for this candidate.
assert list(Q_BY_ID) == [q["id"] for q in V3_QUERIES]
assert [q["id"] for q in V3_QUERIES if q["split"] == "test"] == [
    "q005",
    "q010",
    "q015",
    "q020",
    "q025",
    "q030",
    "q035",
    "q040",
]
assert len(Q_BY_ID) == 40
assert sorted({row["semester"] for row in REL_BY_Q["q003"]}) == [
    "2024-2025-1",
    "2025-2026-1",
]
assert sorted({row["semester"] for row in REL_BY_Q["q007"]}) == [
    "2024-2025-2",
    "2025-2026-1",
]
assert sorted({row["semester"] for row in REL_BY_Q["q011"]}) == [
    "2024-2025-2",
    "2025-2026-1",
]
assert sorted({row["semester"] for row in REL_BY_Q["q020"]}) == [
    "2024-2025-1",
    "2024-2025-2",
]
assert {row["doc_id"] for row in REL_BY_Q["q003"]} == {"D01", "D07"}
assert {row["doc_id"] for row in REL_BY_Q["q020"]} == {"D09", "D02"}
assert all(
    row["necessary"]
    for row in REL_BY_Q["q003"] + REL_BY_Q["q007"] + REL_BY_Q["q011"] + REL_BY_Q["q020"]
)
assert all(row["doc_id"] == "D07" for row in REL_BY_Q["q015"] if row["doc_id"] != "D08")
assert all(
    row["doc_id"] == "D07"
    for row in REL_BY_Q["q016"] + REL_BY_Q["q029"] + REL_BY_Q["q030"]
)
assert all(row["doc_id"] == "D06" for row in REL_BY_Q["q028"])
assert {row["doc_id"] for row in REL_BY_Q["q014"]} == {"D06", "D07"}
# D06 should only remain for explicit history-scope questions.
d06_queries = sorted(
    {
        r["query_id"]
        for r in V3_QRELS + [r for rows in REL_BY_Q.values() for r in rows]
        if r["doc_id"] == "D06"
    }
)
# Use the fresh dictionary rather than the historical concat above.
d06_queries = sorted(
    qid for qid, rows in REL_BY_Q.items() if any(r["doc_id"] == "D06" for r in rows)
)
assert d06_queries == ["q014", "q028"], d06_queries
assert [
    qid
    for qid in PENDING_REVISION
    if qid not in {"q003", "q007", "q011", "q013", "q015", "q020", "q030"}
] == []

# Compute v4 counts freshly; no hard-coded qrel or cross-semester totals.
all_q = [Q_BY_ID[q["id"]] for q in V3_QUERIES]
all_r = [row for q in all_q for row in REL_BY_Q.get(q["id"], [])]
type_counts = {
    t: sum(1 for q in all_q if q["type"] == t)
    for t in sorted({q["type"] for q in all_q})
}
split_counts = {s: sum(1 for q in all_q if q["split"] == s) for s in ("tune", "test")}
req_cross_ids = [
    q["id"] for q in all_q if q.get("requires_multi_semester_evidence") is True
]
explicit_hist_ids = sorted(
    q["id"] for q in all_q if q.get("requires_explicit_history") is True
)
reconfirm_ids = sorted(
    q["id"] for q in all_q if q.get("requires_human_reconfirmation") is True
)
assert len(all_q) == 40 and len(all_r) > 0 and split_counts == {"tune": 32, "test": 8}
assert (
    "q020" in req_cross_ids
    and "q003" in req_cross_ids
    and "q007" in req_cross_ids
    and "q011" in req_cross_ids
    and "q013" in req_cross_ids
)
assert explicit_hist_ids == ["q014", "q028"], explicit_hist_ids
assert reconfirm_ids == sorted([*PENDING_REVISION, "q016", "q028", "q029"]), (
    reconfirm_ids
)

# Content changes relative to v3 (not counting a newly attached decision record).
tracked_fields = [
    "query",
    "type",
    "split",
    "expected_answer_points",
    "expected_concepts",
    "expected_evidence",
    "relevant_doc_ids",
    "necessary_evidence_semesters",
    "requires_multi_semester_evidence",
    "cross_semester_attribute",
    "requires_explicit_history",
    "history_scope",
    "notes",
    "review_note",
    "review_recommendation",
    "status",
    "grading_requirements",
    "answer_paths",
    "evidence_policy",
]
original_by_id = {q["id"]: q for q in V3_QUERIES}
changed_ids = []
for qid, q in Q_BY_ID.items():
    before = original_by_id[qid]
    if any(before.get(k) != q.get(k) for k in tracked_fields):
        changed_ids.append(qid)

# Write a complete, standalone candidate directory and never touch v3.
if OUTPUT.exists():
    raise SystemExit(f"refusing to overwrite existing {OUTPUT}")
OUTPUT.mkdir(parents=True)
write_jsonl(OUTPUT / "queries.jsonl", all_q)
write_jsonl(OUTPUT / "qrels.jsonl", all_r)
write_json(
    OUTPUT / "leader_decisions_2026_12_24.json",
    {
        "schema_version": "stage07-leader-spotcheck-decisions-v1",
        "candidate_version": "v4-candidate",
        "decision_date": "2026-12-24",
        "decision_source": "项目总协调对话中队长逐题真实判断（本轮任务输入）",
        "decision_scope": "15题重点人工抽查：test 8 + tune 7；不是40题全量人工审核",
        "original_counts": {"agree_retain": 8, "pending_revision": 7},
        "decisions": DECISIONS,
        "not_human_verified_fields": "human_verified remain false; no reviewer signature/name/date invented; no human agreement/Kappa/pass-rate computed",
    },
)

meta = {
    "version": "v4-candidate",
    "created": "2026-12-24",
    "generated_on": "2026-12-24",
    "derived_from": "v3-candidate",
    "creator": "阶段七最终收尾修复（AI依据项目总协调真实决策起草；human_verified=false）",
    "status": "remediation_candidate_pending_reconfirmation",
    "frozen": False,
    "review_method": "ai_assisted",
    "reviewer_type": "ai",
    "human_verified": False,
    "human_review_required": True,
    "query_count": len(all_q),
    "qrel_count": len(all_r),
    "split_counts": split_counts,
    "type_counts": type_counts,
    "leader_spotcheck_2026_12_24": {
        "completed_on": "2026-12-24",
        "query_ids": sorted(DECISION_BY_Q),
        "total": 15,
        "test": 8,
        "tune": 7,
        "original_agree_retain_count": len(AGREE_RETAIN),
        "original_pending_revision_count": len(PENDING_REVISION),
        "agree_retain_ids": AGREE_RETAIN,
        "pending_revision_ids": PENDING_REVISION,
        "decision_file": "leader_decisions_2026_12_24.json",
        "does_not_imply_full_40_human_review": True,
    },
    "changed_query_ids": sorted(changed_ids),
    "requires_multi_semester_evidence_query_ids": req_cross_ids,
    "requires_multi_semester_evidence_count": len(req_cross_ids),
    "primary_cross_semester_type_count": sum(
        1 for q in all_q if q["type"] == "cross_semester"
    ),
    "primary_cross_semester_required_count": sum(
        1
        for q in all_q
        if q["type"] == "cross_semester"
        and q.get("requires_multi_semester_evidence") is True
    ),
    "cross_semester_required_count": len(req_cross_ids),
    "secondary_cross_semester_multi_hop_ids": [
        q["id"]
        for q in all_q
        if q["type"] == "multi_hop"
        and q.get("requires_multi_semester_evidence") is True
    ],
    "requires_explicit_history_query_ids": explicit_hist_ids,
    "history_scope_status": "logical_file_ids_recorded_here; real runtime version_ids added after fresh v4 index mapping",
    "requires_human_reconfirmation_query_ids": reconfirm_ids,
    "requires_human_reconfirmation_count": len(reconfirm_ids),
    "unreviewed_evidence_revision_query_ids": ["q016", "q028", "q029"],
    "changes_file": "candidate_changes.json",
    "leader_decision_report": "leader_decisions_2026_12_24.json",
    "notes": [
        "v1-draft/v1-candidate/v2-candidate/v3-candidate 均保留未覆盖。",
        "human_verified=false；15题抽查不等于40题全量人工审核；不生成人工一致率/Kappa/人工通过率。",
        "q003/q007/q011/q020 为待再次确认的新题草稿；q013为按确认方向落实待复核；q015/q030按条件核验后重绑当前D07；q016/q028/q029原未抽查、改动后待复核。",
        "q014与q028是显式历史范围题；默认current-only不得全局放宽。",
        "所有证据引文均为实际盘点原文精确子串；所有未抽查/待确认题仍未标记人工确认。",
    ],
}
write_json(OUTPUT / "META.json", meta)

# Candidate change log with old/new complete snapshots and exact reason.
CHANGE_REASON = {
    "q003": "队长B待重新设计：降低与q010/q020重合；改为时间复杂度概念+DB优化器代价（跨semester necessary）。待确认。",
    "q007": "队长B待重新设计：原D07单份足够回答；新题要求分别比较D02 p15与D07 p17原文并找共同点，两者不可替代。待确认。",
    "q011": "队长B待重新设计：删除原文未支持二分查找→数据库索引关系；改为哈希表定位方式+实际列出的索引实现，减少与q025重合。待确认。",
    "q020": "队长B待重新设计：完全移除BST/B+考点；改为TXT后续排序衔接+DS归并/堆性质；保留test/multi_hop/跨学期属性。待确认。",
    "q013": "队长A同意修订方向：按确认方向补齐循环作用/数组存储/SQL子句，D01相应成为必要证据。请复核实际落实。",
    "q015": "队长B：实际核验D07 v2 p10/p11等价；重绑current D07，保留D08 p7非必要。",
    "q030": "队长B：实际核验D07 v2 p7逐字等价；重绑current D07。",
    "q016": "全量D06依赖审计：D07 p8含原D06 p8全部事实并扩BCNF；未抽查，改后待复核。",
    "q029": "全量D06依赖审计：D07 p10等同原D06 p10 ACID；未抽查，改后待复核。",
    "q028": "全量D06依赖审计：题干明确第1版，D07不是等价；保留D06 v1并加逐题显式历史范围；未抽查，待复核。",
    "q010": "队长A附评分细化：答案要点解释有序叶链表→范围查询/排序关系；加评分要求；原qrels不变。",
    "q040": "队长A附评分/证据标注：two accepted paths；路径特定证据；D02 p12 grade1→2；necessary=false（无不随路径的强制证据）；加answer_paths。",
    "q014": "队长A有条件通过：保留历史范围；实际运行时version_ids待v4真实映射补齐；阶段八 Agent 历史能力未实现前不宣称公平对照。",
}

changes = []
for qid in sorted(changed_ids, key=lambda x: int(x[1:])):
    before = original_by_id[qid]
    after = Q_BY_ID[qid]
    before_rel = REL_BY_Q.get(qid, [])
    before_qrel_from_v3 = [r for r in V3_QRELS if r["query_id"] == qid]
    if before_rel != before_qrel_from_v3:
        before_snapshot = copy.deepcopy(before_qrel_from_v3)
        after_snapshot = copy.deepcopy(before_rel)
    else:
        before_snapshot = after_snapshot = "unchanged"
    changes.append(
        {
            "query_id": qid,
            "decision_date": "2026-12-24",
            "reason": CHANGE_REASON.get(qid, "metadata/review alignment"),
            "before": copy.deepcopy(before),
            "after": copy.deepcopy(after),
            "qrels_before": before_snapshot,
            "qrels_after": after_snapshot,
            "human_verified": False,
            "requires_reconfirmation": bool(after.get("requires_human_reconfirmation")),
        }
    )
write_json(
    OUTPUT / "candidate_changes.json",
    {
        "schema_version": "stage07-remediation-candidate-changes-v1",
        "candidate_version": "v4-candidate",
        "source_version": "v3-candidate",
        "generated_on": "2026-12-24",
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "leader_decision_authority": "项目总协调对话2026-12-24中队长真实逐题判断（15题重点抽查）；新题尚待再次确认",
        "changed_query_ids": sorted(changed_ids),
        "requires_human_reconfirmation_query_ids": reconfirm_ids,
        "changes": changes,
        "notes": [
            "v3-candidate保持原样；v4-candidate为未冻结候选。",
            "AI按真实决策起草/落实，不冒充人工结论；所有人/引文/历史范围均见实际原文或真实映射。",
        ],
    },
)

print(
    json.dumps(
        {
            "output": str(OUTPUT),
            "queries": len(all_q),
            "qrels": len(all_r),
            "split_counts": split_counts,
            "type_counts": type_counts,
            "changed_query_ids": sorted(changed_ids, key=lambda x: int(x[1:])),
            "requires_multi_semester_evidence_count": len(req_cross_ids),
            "requires_explicit_history_query_ids": explicit_hist_ids,
            "requires_human_reconfirmation_query_ids": reconfirm_ids,
        },
        ensure_ascii=False,
        indent=2,
    )
)
