"""Build v5-candidate from v4-candidate for the final pre-freeze consolidation.

Preserves all historical datasets.  It only applies leader-authorized changes;
new questions stay pending final human confirmation.  No runtime UUIDs are
invented here; they are attached from a fresh v5 runtime mapping later.
"""

from __future__ import annotations

import copy
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EVAL = REPO / "evaluation"
BASE = EVAL / "datasets" / "v4-candidate"
OUT = EVAL / "datasets" / "v5-candidate"
INV_PATH = EVAL / "reports" / "stage07-parser-inventory.json"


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


if OUT.exists():
    raise SystemExit(f"refusing to overwrite existing {OUT}")

INV = json.loads(INV_PATH.read_text(encoding="utf-8"))
DOCS = {d["file_id"]: d for d in INV["documents"]}
V4Q = read_jsonl(BASE / "queries.jsonl")
V4R = read_jsonl(BASE / "qrels.jsonl")
Q = {q["id"]: copy.deepcopy(q) for q in V4Q}
RELS: dict[str, list[dict[str, Any]]] = defaultdict(list)
for row in V4R:
    RELS[row["query_id"]].append(copy.deepcopy(row))
V4_META = json.loads((BASE / "META.json").read_text(encoding="utf-8"))
V4_ROUND1 = json.loads(
    (BASE / "leader_decisions_2026_12_24.json").read_text(encoding="utf-8")
)
assert len(V4Q) == 40 and len(V4R) == 69
assert [q["id"] for q in V4Q if q["split"] == "test"] == [
    "q005",
    "q010",
    "q015",
    "q020",
    "q025",
    "q030",
    "q035",
    "q040",
]


def expected_from_qrel(row: dict[str, Any]) -> dict[str, Any]:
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


def qrel_for(
    qid: str,
    doc_id: str,
    para_index: int,
    *,
    grade: int = 2,
    necessary: bool = True,
) -> dict[str, Any]:
    """Create a logical qrel by copying the current-doc metadata template."""
    template = next(r for r in V4R if r["doc_id"] == doc_id)
    doc = DOCS[doc_id]
    para = next(p for p in doc["paragraphs"] if p["para_index"] == para_index)
    row = copy.deepcopy(template)
    row.update(
        {
            "query_id": qid,
            "chunk_id": None,
            "doc_id": doc_id,
            "logical_doc_id": doc["logical_doc_id"],
            "file_name": doc["file_name"],
            "semester": doc["semester"],
            "course": doc["course"],
            "page": para.get("page"),
            "para_index": para_index,
            "section": para.get("section"),
            "evidence_quote": para["text"],
            "grade": grade,
            "necessary": necessary,
            "human_verified": False,
            "review_method": "ai_assisted",
            "reviewer_type": "ai",
            "reviewed_on": "2026-12-24",
            "review_action": "v5_final_consolidation_new_question_draft",
            "status": "ai_designed_pending_final_human_confirmation",
            "leader_decision_state": "final_consolidation_new_question_pending_confirmation",
            "version_label": doc.get("version_label"),
            "version_relation": doc.get("version_relation") or "none",
            "version_relation_to": doc.get("version_relation_to"),
        }
    )
    # The inventory's v4-era labels for D06/D07 were superseded by the
    # leader-confirmed version metadata already used by v4 qrels.
    if doc_id in {"D06", "D07"}:
        for key in (
            "version_label",
            "version_relation",
            "version_relation_confirmation",
            "version_relation_to",
        ):
            if key in template:
                row[key] = copy.deepcopy(template[key])
    else:
        row.pop("version_relation_confirmation", None)
    return row


def set_new_question(
    qid: str,
    *,
    query: str,
    points: list[str],
    concepts: list[str],
    qrels: list[dict[str, Any]],
    notes: str,
    review_note: str,
    qtype: str,
    split: str,
    requires_cross: bool,
    cross_attribute: str,
    central_decisions: list[dict[str, Any]],
    round2: dict[str, Any] | None,
) -> None:
    q = Q[qid]
    q.update(
        {
            "query": query,
            "expected_answer_points": points,
            "expected_concepts": concepts,
            "expected_evidence": [expected_from_qrel(r) for r in qrels],
            "relevant_doc_ids": sorted({r["doc_id"] for r in qrels}),
            "relevant_chunk_ids": [],
            "semester": sorted({r["semester"] for r in qrels}),
            "course": sorted({r["course"] for r in qrels}),
            "type": qtype,
            "split": split,
            "requires_multi_semester_evidence": requires_cross,
            "necessary_evidence_semesters": sorted(
                {r["semester"] for r in qrels if r["necessary"]}
            ),
            "cross_semester_attribute": cross_attribute,
            "requires_explicit_history": False,
            "history_scope": None,
            "review_method": "ai_assisted",
            "reviewer_type": "ai",
            "human_verified": False,
            "reviewed_on": "2026-12-24",
            "review_recommendation": "pending_final_human_confirmation",
            "status": "new_question_draft_pending_final_human_confirmation",
            "requires_human_reconfirmation": True,
            "leader_decision_state": "central_decision_applied_new_question_pending_confirmation",
            "notes": notes,
            "review_note": review_note,
            "central_decisions_2026_12_24": central_decisions,
        }
    )
    if round2 is not None:
        q["round2_human_decision_2026_12_24"] = round2
    RELS[qid] = qrels


# --- Round 2 ledger (real decisions supplied by the leader) -----------------
ROUND2 = [
    {
        "query_id": "q003",
        "decision": "A",
        "summary": "同意v4新题、标准答案及两条必要证据；保留tune/cross_semester/required cross-semester",
    },
    {
        "query_id": "q007",
        "decision": "A",
        "summary": "同意v4新题/答案/两条必要证据；保留D02 p15与D07 p17及tune/cross_semester",
    },
    {
        "query_id": "q011",
        "decision": "A",
        "summary": "同意v4新题/答案/两条必要证据；不宣称DB哈希索引实现/复杂度等同哈希表；接受与q025/q026合理共享",
    },
    {
        "query_id": "q013",
        "decision": "A",
        "summary": "同意v4题干、四个答案要点及四条必要证据",
    },
    {
        "query_id": "q015",
        "decision": "A",
        "summary": "同意D06→D07现绑并保留D08 p7非必要；保留test；暂留multi_hop",
    },
    {
        "query_id": "q016",
        "decision": "A",
        "summary": "同意D06→D07现绑；正式授权multi_hop→single_hop，保留D07 p8必要证据",
    },
    {
        "query_id": "q020",
        "decision": "A",
        "summary": "同意v4新题/三要点/两条必要证据；保留test/multi_hop/required cross-semester",
    },
    {
        "query_id": "q028",
        "decision": "A",
        "summary": "保留原题/答案/D06历史证据；tune/single_hop/history仅D06 v1",
    },
    {
        "query_id": "q029",
        "decision": "B",
        "summary": "确认D06→D07重绑正确，但不接受原ACID题；授权重新设计(tune/single_hop，不同DB知识点)",
    },
    {
        "query_id": "q030",
        "decision": "A",
        "summary": "同意D06→D07重绑；保留原题/答案/test/single_hop/D07 p7",
    },
]
ROUND2 = [
    {**d, "round": 2, "decision_date": "2026-12-24", "no_additional_comment": True}
    for d in ROUND2
]
ROUND2_BY_Q = {d["query_id"]: d for d in ROUND2}
assert len(ROUND2) == 10 and sum(1 for d in ROUND2 if d["decision"] == "A") == 9
assert [d["query_id"] for d in ROUND2 if d["decision"] == "B"] == ["q029"]

# --- Central decisions (all six approved; result from actual audit) -------
CENTRAL = [
    {
        "id": 1,
        "title": "授权重新设计q032",
        "authorized": True,
        "query_ids": ["q032"],
        "result": "redesigned new single_hop question pending final human confirmation",
    },
    {
        "id": 2,
        "title": "q009条件式修订",
        "authorized": True,
        "query_ids": ["q009"],
        "result": "verified split=tune and substantive answer/evidence overlap with q010 -> conditional redesign triggered; previous audit 'both test' corrected; new question pending final confirmation",
    },
    {
        "id": 3,
        "title": "q019条件式分类调整",
        "authorized": True,
        "query_ids": ["q019"],
        "result": "verified one independent D04 p7 paragraph/one child chunk supports complete answer -> multi_hop changed to single_hop",
    },
    {
        "id": 4,
        "title": "q015暂保留multi_hop",
        "authorized": True,
        "query_ids": ["q015"],
        "result": "retained test multi_hop; runtime audit records single-child coverage classification limitation; no type change",
    },
    {
        "id": 5,
        "title": "q004/q008原则上保留",
        "authorized": True,
        "query_ids": ["q004", "q008"],
        "result": "shared 3 evidence paragraphs but different definition/target (concept/application vs magnitude values) -> retained; no rewrite",
    },
    {
        "id": 6,
        "title": "q019/q033原则上保留",
        "authorized": True,
        "query_ids": ["q019", "q033"],
        "result": "q019 classification applied; answer/evaluation overlap analysis and minimal revision suggestion recorded; q033 not rewritten pending further authorization",
    },
]

# --- New q009: conditional redesign (actual v4 split is tune) ---------------
q009 = Q["q009"]
assert q009["split"] == "tune"
q009_central = [CENTRAL[1]]
set_new_question(
    "q009",
    query="程序设计基础提到哪些常见基本数据类型，并说明不同语言的名称可能有何差异？数据结构中线性表的元素需要满足什么共同要求？",
    points=[
        "常见基本数据类型包括整数、浮点数、字符和布尔类型。",
        "不同语言的具体名称可能不同。",
        "线性表是具有相同数据类型元素的有限序列。",
    ],
    concepts=["基本数据类型", "整数", "浮点数", "字符", "布尔类型", "线性表"],
    qrels=[
        qrel_for("q009", "D01", 4),
        qrel_for("q009", "D02", 3),
    ],
    notes=(
        "2026-12-24集中决策2：先核验实际JSONL q009.split=tune（旧审计误写为test，已纠正），"
        "且旧答案的BST退化O(n)、B+结构/叶链及共同证据实质覆盖/重复q010核心答案；"
        "故按授权重新设计。新题用D01 p4常见基本数据类型+不同语言名称差异，以及D02 p3"
        "线性表同类型元素要求；保留tune、cross_semester、required cross-semester。新题待最后人工确认。"
    ),
    review_note="根据集中决策2条件核验由AI起草的新题，非队长已审核结论；D01 p4与D02 p3均为实际原文，答点无需额外推断。",
    qtype="cross_semester",
    split="tune",
    requires_cross=True,
    cross_attribute="required_evidence",
    central_decisions=q009_central,
    round2=None,
)

# --- New q029: second round B -> redesign --------------------------------
q029_central = []
set_new_question(
    "q029",
    query="数据库原理笔记第2版中的巴斯范式（BCNF）要求：每个非平凡函数依赖的决定因素必须是什么？",
    points=[
        "巴斯范式（BCNF）要求每个非平凡函数依赖的决定因素都是候选键。",
    ],
    concepts=["BCNF", "巴斯范式", "函数依赖", "候选键"],
    qrels=[qrel_for("q029", "D07", 8)],
    notes=(
        "第二轮真实人工决定B：原ACID题的全部答案要点被test q015的部分答案覆盖，不接受保留；"
        "保持q029/tune/single_hop，改选不同数据库知识点：D07 p8的巴斯范式（BCNF）要求。"
        "该段当前原文直接支持；与q016共享同段但q016问范式化目的/过度规范化代价，不问BCNF定义。"
        "该新题需要最后一次人工确认，未标为通过。首稿曾选D08 p5主键/外键，实际v5映射为两个child同时匹配而ambiguous，"
        "在冻结前修正为唯一映射的D07 p8；不把ambiguous标为成功。"
    ),
    review_note="AI依据第二轮B授权重新设计q029；D07 p8实际完整原文直接支持BCNF要求。新题不是人工已审核，human_verified=false。",
    qtype="single_hop",
    split="tune",
    requires_cross=False,
    cross_attribute="none",
    central_decisions=q029_central,
    round2=ROUND2_BY_Q["q029"],
)

# --- New q032: centralized decision 1 -> redesign -------------------------
q032_central = [CENTRAL[0]]
set_new_question(
    "q032",
    query="关系模型用什么形式表示数据？二维表中的一行和一列分别称为什么，关系模式又是什么？",
    points=[
        "关系模型用二维表表示数据。",
        "表中的一行称为元组，一列称为属性。",
        "关系模式是对关系的结构描述。",
    ],
    concepts=["关系模型", "二维表", "元组", "属性", "关系模式"],
    qrels=[qrel_for("q032", "D08", 3)],
    notes=(
        "集中决策1：原q032是test q010中B+树结构/范围查询的直接子问题（同D07 p13），授权重新设计。"
        "保持q032题号、tune、single_hop；改选当前D08 p3关系模型/元组/属性/关系模式，不再问B+，"
        "与其余39题无重复证据。新题待最后人工确认。"
    ),
    review_note="AI依据集中决策1起草的新题，非人工已审核；D08 p3实际原文支持全部三个答案要点。",
    qtype="single_hop",
    split="tune",
    requires_cross=False,
    cross_attribute="none",
    central_decisions=q032_central,
    round2=None,
)

# --- Apply round-2 confirmations and classification decisions to existing qs
for qid, d in ROUND2_BY_Q.items():
    q = Q[qid]
    q["round2_human_decision_2026_12_24"] = copy.deepcopy(d)
    q["reviewed_on"] = "2026-12-24"
    if qid != "q029":
        q["requires_human_reconfirmation"] = False
        q["status"] = (
            "round2_human_confirmed_retained_multi_hop_classification_limitation"
            if qid == "q015"
            else (
                "round2_human_confirmed_type_reclassified_single_hop"
                if qid == "q016"
                else "round2_human_confirmed_candidate_pending_freeze"
            )
        )
        q["review_recommendation"] = "round2_human_confirmed_2026_12_24"
    q["human_verified"] = False

# q016: explicitly authorized classification change.
q016 = Q["q016"]
assert q016["type"] == "multi_hop"
q016["type"] = "single_hop"
q016["notes"] = (
    q016["notes"]
    + " 2026-12-24第二轮人工决定A及集中决策5的题型操作性定义：仅一个独立证据段落D07 p8可直接支持完整答案，正式将multi_hop→single_hop；答案/证据不变。"
)

# q015: retain multi_hop per central decision; record the limitation to be
# compared with the fresh v5 runtime mapping later.
q015 = Q["q015"]
assert q015["type"] == "multi_hop"
q015["central_decisions_2026_12_24"] = [CENTRAL[3]]
q015["classification_basis"] = (
    "multi_hop retained by central decision 4; final v5 runtime chunk-coverage limitation recorded separately"
)
q015["notes"] = (
    q015["notes"]
    + " 2026-12-24集中决策4：暂保留multi_hop（不改为single_hop）；本项目multi_hop操作性定义=多证据综合检索，不等于复杂链式推理；实际child级覆盖限制见final-consolidation质量审计/运行时验证。"
)

# q019: conditional classification change triggered by actual one-evidence check.
q019 = Q["q019"]
assert q019["type"] == "multi_hop"
q019["type"] = "single_hop"
q019["central_decisions_2026_12_24"] = [CENTRAL[2], CENTRAL[5]]
q019["notes"] = (
    q019["notes"]
    + " 2026-12-24集中决策3条件核验：D04 p7一个独立表格段落即可直接支持完整答案（一个child即覆盖整表）；按授权multi_hop→single_hop，保留原题/答案/证据/tune。"
)
q019["review_action_note"] = (
    "central_decision_3_condition_met_classification_changed; individual human review absent"
)

# q004/q008 and q033: retained after semantic audit; attach decision references only.
for qid in ("q004", "q008"):
    Q[qid]["central_decisions_2026_12_24"] = [CENTRAL[4]]
    Q[qid]["central_decision_result"] = (
        "retained; distinct evaluation target; shared evidence alone is not duplicate"
    )
q033 = Q["q033"]
q033["central_decisions_2026_12_24"] = [CENTRAL[5]]
q033["central_decision_result"] = (
    "retained current v4 question; strict-subset-overlap risk recorded with minimal revision suggestion for q033; not rewritten without further approval"
)

# q028/q014: clear v4 runtime IDs because this v5 build will have a new index.
for qid in ("q014", "q028"):
    q = Q[qid]
    hs = q.get("history_scope") or {}
    hs.pop("version_ids", None)
    hs.pop("runtime_index_build_id", None)
    hs.pop("runtime_version_ids_source", None)
    hs.pop("resolved_on", None)
    q["history_scope"] = hs
    q["notes"] = (
        q["notes"]
        + " 2026-12-24 final consolidation: v4 runtime IDs invalid for v5 fresh index and were removed; v5 real version_ids will be attached from the fresh v5 runtime mapping."
    )

# Explicitly clear old pending flags first, then mark only the three new drafts.
for q in Q.values():
    q["requires_human_reconfirmation"] = False
for qid in ("q009", "q029", "q032"):
    Q[qid]["requires_human_reconfirmation"] = True

# --- Recompute stats, invariants, metadata -------------------------------
all_q = [Q[q["id"]] for q in V4Q]
all_r = [row for q in all_q for row in RELS.get(q["id"], [])]
assert len(all_q) == 40
assert Counter(q["split"] for q in all_q) == {"tune": 32, "test": 8}
assert [q["id"] for q in all_q if q["split"] == "test"] == [
    "q005",
    "q010",
    "q015",
    "q020",
    "q025",
    "q030",
    "q035",
    "q040",
]
type_count = Counter(q["type"] for q in all_q)
assert type_count == {
    "cross_semester": 12,
    "multi_hop": 6,
    "single_hop": 15,
    "no_answer": 6,
    "ambiguous": 1,
}, type_count
assert sorted(
    qid for qid, rows in RELS.items() if any(r["doc_id"] == "D06" for r in rows)
) == [
    "q014",
    "q028",
]
assert all(q.get("type") == "single_hop" for q in (Q["q016"], Q["q019"]))
assert Q["q015"]["type"] == "multi_hop"
assert Q["q029"]["split"] == "tune" and Q["q029"]["type"] == "single_hop"
assert Q["q032"]["split"] == "tune" and Q["q032"]["type"] == "single_hop"
assert Q["q009"]["split"] == "tune" and Q["q009"]["type"] == "cross_semester"
assert all(q["human_verified"] is False for q in all_q)
assert all(
    q.get("requires_human_reconfirmation") is True
    for q in (Q["q009"], Q["q029"], Q["q032"])
)
assert sum(1 for q in all_q if q.get("requires_human_reconfirmation") is True) == 3
assert all(
    q.get("requires_explicit_history") is not True or qid in {"q014", "q028"}
    for qid, q in Q.items()
)

round1_ids = [d["query_id"] for d in V4_ROUND1["decisions"]]
round2_ids = [d["query_id"] for d in ROUND2]
union_human = sorted(set(round1_ids) | set(round2_ids), key=lambda x: int(x[1:]))
overlap = sorted(set(round1_ids) & set(round2_ids), key=lambda x: int(x[1:]))
new_cov = sorted(set(round2_ids) - set(round1_ids), key=lambda x: int(x[1:]))
assert len(round1_ids) == 15 and len(round2_ids) == 10 and len(overlap) == 7
assert new_cov == ["q016", "q028", "q029"]
assert len(union_human) == 18
assert sorted(
    q["id"] for q in all_q if q["id"] in union_human and q["split"] == "test"
) == [
    "q005",
    "q010",
    "q015",
    "q020",
    "q025",
    "q030",
    "q035",
    "q040",
]
covered_tune = [
    q["id"] for q in all_q if q["id"] in union_human and q["split"] == "tune"
]
assert len(covered_tune) == 10
unreviewed = sorted(set(Q) - set(union_human), key=lambda x: int(x[1:]))
assert len(unreviewed) == 22

req_cross_ids = [
    q["id"] for q in all_q if q.get("requires_multi_semester_evidence") is True
]
explicit_hist_ids = ["q014", "q028"]
pending_ids = ["q009", "q029", "q032"]

substantive_ids = ["q009", "q016", "q019", "q029", "q032"]

CHANGE_REASONS = {
    "q009": "集中决策2条件触发（实际split=tune且旧答案/证据实质重复q010）；新题基本数据类型+线性表元素同类型要求，待最后确认。",
    "q016": "第二轮A：授权multi_hop→single_hop（D07 p8一个必要段落直接支持完整答案）；原题/答案/证据保留。",
    "q019": "集中决策3条件触发：D04 p7一个独立段落/child覆盖完整答案，授权multi_hop→single_hop；原题/答案/证据保留。",
    "q029": "第二轮B：拒绝原ACID题（被q015部分答案覆盖）；改选D07 p8巴斯范式BCNF要求，tune/single_hop，待最后确认。",
    "q032": "集中决策1：原题是q010子问题，改用D08 p3关系模型/元组/属性/关系模式，保持tune/single_hop，待最后确认。",
}

# Build change log with complete before/after for the changed queries, plus
# the complete actual evidence and reviewer/decision pointers.
changes = []
rel_idx = {(r["query_id"], r["doc_id"], r["para_index"]): r for r in V4R}
for qid in substantive_ids:
    bfr = next(q for q in V4Q if q["id"] == qid)
    aft = Q[qid]
    changes.append(
        {
            "query_id": qid,
            "decision_date": "2026-12-24",
            "reason": CHANGE_REASONS[qid],
            "before": copy.deepcopy(bfr),
            "after": copy.deepcopy(aft),
            "qrels_before": copy.deepcopy([r for r in V4R if r["query_id"] == qid]),
            "qrels_after": copy.deepcopy(RELS[qid]),
            "human_verified": False,
            "requires_final_human_confirmation": bool(
                aft.get("requires_human_reconfirmation")
            ),
        }
    )

round2_payload = {
    "schema_version": "stage07-final-round2-decisions-v1",
    "decision_date": "2026-12-24",
    "source": "项目总协调对话中队长第二轮最终人工复核（本轮任务输入）",
    "all_ten_no_additional_comment": True,
    "counts": {
        "judgments": 10,
        "agree_keep": 9,
        "pending_redesign": 1,
        "pending_redesign_query_ids": ["q029"],
    },
    "decisions": ROUND2,
}
central_payload = {
    "schema_version": "stage07-final-central-decisions-v1",
    "decision_date": "2026-12-24",
    "source": "项目总协调对话中队长六项集中人工决策（本轮任务输入）",
    "all_six_approved": True,
    "count": 6,
    "distinction": "These are policy/authorization decisions, not six additional individual question human verifications.",
    "decisions": CENTRAL,
}

OUT.mkdir(parents=True)
write_jsonl(OUT / "queries.jsonl", all_q)
write_jsonl(OUT / "qrels.jsonl", all_r)
write_json(OUT / "round1_decisions_2026_12_24.json", V4_ROUND1)
write_json(OUT / "round2_decisions_2026_12_24.json", round2_payload)
write_json(OUT / "central_decisions_2026_12_24.json", central_payload)
write_json(
    OUT / "human_decisions_final_2026_12_24.json",
    {
        "schema_version": "stage07-final-human-decision-ledger-v1",
        "decision_date": "2026-12-24",
        "round1_file": "round1_decisions_2026_12_24.json",
        "round2_file": "round2_decisions_2026_12_24.json",
        "central_decision_file": "central_decisions_2026_12_24.json",
        "coverage": {
            "round1_judgments": 15,
            "round1_distinct_questions": 15,
            "round2_judgments": 10,
            "round2_agree_keep": 9,
            "round2_pending_redesign": 1,
            "total_judgments": 25,
            "total_distinct_questions": 18,
            "overlap_round1_round2": 7,
            "round2_newly_covered": new_cov,
            "covered_test_questions": 8,
            "covered_tune_questions": 10,
            "unreviewed_question_count": 22,
            "central_decision_count": 6,
            "central_decisions_not_individual_verifications": True,
            "new_questions_pending_final_confirmation": pending_ids,
        },
        "first_round_ids": round1_ids,
        "second_round_ids": round2_ids,
        "union_reviewed_ids": union_human,
        "unreviewed_ids": unreviewed,
        "note": "human_verified remains false for all 40; no reviewer name/signature/Cohen's Kappa/agreement rate was invented.",
    },
)
write_json(
    OUT / "candidate_changes.json",
    {
        "schema_version": "stage07-final-consolidation-candidate-changes-v1",
        "candidate_version": "v5-candidate",
        "source_version": "v4-candidate",
        "generated_on": "2026-12-24",
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "decision_authority": "两轮真实人工决定 + 六项集中人工决策（项目总协调对话，2026-12-24）",
        "changed_query_ids": substantive_ids,
        "pending_final_human_confirmation_query_ids": pending_ids,
        "changes": changes,
        "notes": [
            "v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate均保留原样。",
            "q009/q029/q032新题待最后人工确认，不标human_verified=true；其他按人工决定落实/确认。",
            "q016与q019的分类调整依据实际定义和单独立即直接支持完整答案；q015暂保留multi_hop并在运行时质量报告披露child级局限。",
        ],
    },
)

meta = copy.deepcopy(V4_META)
meta.update(
    {
        "version": "v5-candidate",
        "created": "2026-12-24",
        "generated_on": "2026-12-24",
        "derived_from": "v4-candidate",
        "creator": "阶段七最终集中修订（AI依据两轮真实人工与六项集中决策执行；human_verified=false）",
        "status": "FINAL_CANDIDATE_READY_PENDING_HUMAN_CONFIRMATION",
        "frozen": False,
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "human_review_required": True,
        "query_count": 40,
        "qrel_count": len(all_r),
        "split_counts": {"tune": 32, "test": 8},
        "type_counts": dict(sorted(type_count.items())),
        "changed_query_ids": substantive_ids,
        "decision_metadata_updated_query_ids": sorted(
            set(union_human) | set(pending_ids)
        ),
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
        "requires_human_reconfirmation_query_ids": pending_ids,
        "requires_human_reconfirmation_count": len(pending_ids),
        "pending_final_human_confirmation_query_ids": pending_ids,
        "round2_human_decisions": round2_payload["counts"],
        "central_decisions_count": 6,
        "human_decision_coverage": {
            "round1_judgments": 15,
            "round2_judgments": 10,
            "total_judgments": 25,
            "distinct_questions": 18,
            "overlap_7": True,
            "round2_newly_covered_ids": new_cov,
            "covered_test_count": 8,
            "covered_tune_count": 10,
            "unreviewed_count": 22,
            "unreviewed_query_ids": unreviewed,
            "central_decision_count": 6,
            "central_decisions_are_not_question_verifications": True,
            "human_verified_definition": "this field remains false for all: not a complete independent formal human evidence verification; real partial leader decisions are recorded separately",
        },
        "round2_decisions_file": "round2_decisions_2026_12_24.json",
        "central_decisions_file": "central_decisions_2026_12_24.json",
        "round1_decisions_file": "round1_decisions_2026_12_24.json",
        "human_decisions_file": "human_decisions_final_2026_12_24.json",
        "changes_file": "candidate_changes.json",
        "quality_audit": "pending final-consolidation audit",
        "notes": [
            "v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate保留未覆盖。",
            "第二轮9题同意保留、q029待重新设计；q009/q029/q032新题待最后人工确认，不标human_verified=true。",
            "q016按第二轮授权multi_hop→single_hop；q019按集中决策3条件核验→single_hop；q015按集中决策4暂留multi_hop并披露实际child级分类局限。",
            "requires_explicit_history仅q014/q028；v4运行时的version_ids已清除；v5重建索引后必须重新解析并补齐，不得直接复用旧UUID。",
            "q004/q008与q019/q033核验结果见集中决策记录和质量审计；未获授权的实质重写未执行。",
            "本轮最终候选未冻结；frozen=false；formal experiments not executed.",
        ],
    }
)
# Remove stale v4-only fields that would misstate the v5 state.
for stale in ("history_scope_runtime", "unreviewed_evidence_revision_query_ids"):
    meta.pop(stale, None)
write_json(OUT / "META.json", meta)

# Replace the README placeholder text (written as Markdown, not JSON).
(OUT / "README.md").write_text(
    "\n".join(
        [
            "# v5-candidate（阶段七最终集中修订候选，未冻结）",
            "",
            "- 由 `v4-candidate` 派生；v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate 保留未覆盖。",
            f"- 40题：tune 32 / test 8；**{len(all_r)} qrel**；类型计数：{dict(sorted(type_count.items()))}。",
            "- `status=FINAL_CANDIDATE_READY_PENDING_HUMAN_CONFIRMATION`；`frozen=false`、`human_verified=false`、`human_review_required=true`、`review_method=ai_assisted`、`reviewer_type=ai`。",
            "- 两轮真实人工：第一轮15题、第二轮10题，共25次判断、18道不同题、重叠7题、第二轮新增q016/q028/q029；已覆盖8测试题、10调优题，22题未逐题人工审。六项集中决策是授权方案，不等同于六道题逐题人工通过。",
            "- 第二轮9题同意保留；q029待重新设计。最终仍需最后人工确认的新题：`q009`、`q029`、`q032`（当前不标人工通过）。",
            "- q016: multi_hop→single_hop；q019: 依据集中决策3条件核验 multi_hop→single_hop；q015暂保留multi_hop并在质量审计披露child级分类局限。",
            "- q004/q008原则上保留（不同评价目标）；q019/q033：q019已改single_hop，q033与q019的答案子集风险已在审计中提出最小修订建议，未获授权不改。",
            "- `requires_explicit_history`仅q014/q028；v5重建索引后在其history_scope补入新的真实version_ids，绝不复用v4旧UUID。",
            "- 决策记录：`round1_decisions_2026_12_24.json`、`round2_decisions_2026_12_24.json`、`central_decisions_2026_12_24.json`、`human_decisions_final_2026_12_24.json`；差异：`candidate_changes.json`；质量审计见仓库外 final-consolidation 报告。",
            "- 这是未冻结候选：不得直接用于正式实验；不得声称已获得全部人工确认。",
        ]
    )
    + "\n",
    encoding="utf-8",
)
print(
    json.dumps(
        {
            "output": str(OUT),
            "query_count": 40,
            "qrel_count": len(all_r),
            "type_counts": dict(sorted(type_count.items())),
            "requires_multi_semester_evidence_count": len(req_cross_ids),
            "requires_explicit_history_query_ids": explicit_hist_ids,
            "pending_final_human_confirmation_query_ids": pending_ids,
            "human_decisions_total": 25,
            "distinct_human_questions": 18,
            "unreviewed_questions": 22,
        },
        ensure_ascii=False,
        indent=2,
    )
)
