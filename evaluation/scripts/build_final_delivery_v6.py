"""Build v6-candidate: final synthetic correction, q033 revision, and decision metadata.

v5 and all earlier candidates remain byte-identical historical artifacts.
BCNF correction is in the current synthetic corpus/generator; this candidate
only carries its resulting evidence text, the authorized q029 answer fix and
q033 minimal revision. Runtime IDs are deliberately not invented here.
"""

from __future__ import annotations

import copy
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EVAL = REPO / "evaluation"
BASE = EVAL / "datasets" / "v5-candidate"
OUT = EVAL / "datasets" / "v6-candidate"
INV_PATH = EVAL / "reports" / "stage07-parser-inventory.json"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )


if OUT.exists():
    raise SystemExit(f"refusing to overwrite existing {OUT}")

INV = read_json(INV_PATH)
DOCS = {d["file_id"]: d for d in INV["documents"]}
V5Q = read_jsonl(BASE / "queries.jsonl")
V5R = read_jsonl(BASE / "qrels.jsonl")
Q = {q["id"]: copy.deepcopy(q) for q in V5Q}
R: dict[str, list[dict[str, Any]]] = defaultdict(list)
for row in V5R:
    R[row["query_id"]].append(copy.deepcopy(row))
V5_META = read_json(BASE / "META.json")
V5_ROUND2 = read_json(BASE / "round2_decisions_2026_12_24.json")
assert len(V5Q) == 40 and len(V5R) == 68

OLD_D07_SHA = "3ba3709ff9c4b638ecc74d4f441de3ffb9e296edbd912fe2c812e137eeb630f7"
NEW_D07_SHA = "55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc"
D07 = DOCS["D07"]
assert D07["file_sha256"] == NEW_D07_SHA
BCNF_NEW = D07["paragraphs"][8]["text"]
assert "必须是该关系模式的超键（Superkey）" in BCNF_NEW
assert "决定因素都是候选键" not in BCNF_NEW

D04 = DOCS["D04"]
Q033_QUOTE = D04["paragraphs"][4]["text"]
assert (
    "请分别用数组和链表实现栈与队列，并分析入栈、出栈、入队、出队操作的时间复杂度。" in Q033_QUOTE
)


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
    qid: str, doc_id: str, para_index: int, *, grade: int = 2, necessary: bool = True
) -> dict[str, Any]:
    template = next(r for r in V5R if r["doc_id"] == doc_id)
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
            "review_action": "v6_final_minimal_revision",
            "status": "final_authorized_revision_pending_G1_freeze_authorization",
            "leader_decision_state": "final_legacy_decision_1_authorized_minimal_revision",
        }
    )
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
        row["version_label"] = None
        row["version_relation"] = "none"
        row["version_relation_to"] = None
    return row


# 1) Synchronize every logical D07 p8 quote/expected-evidence text to corrected
#    synthetic material.  This affects q016 (answer unchanged) and q029.
for qid, rows in R.items():
    for row in rows:
        if row["doc_id"] == "D07" and row["para_index"] == 8:
            row["evidence_quote"] = BCNF_NEW
            row["reviewed_on"] = "2026-12-24"
            if qid == "q016":
                row["status"] = (
                    "round2_confirmed_evidence_text_synced_to_corrected_corpus_pending_G1_freeze"
                )
                row["review_action"] = "corpus_correction_sync_answer_unchanged"
                row["leader_decision_state"] = "round2_A_confirmed_and_corpus_corrected"
            elif qid == "q029":
                row["status"] = "final_decision_B_answer_corrected_pending_G1_freeze"
                row["review_action"] = "final_decision_B_authorized_BCNF_correction"
                row["leader_decision_state"] = "final_new_question_decision_B_corrected"

assert [r["query_id"] for r in V5R if r["doc_id"] == "D07" and r["para_index"] == 8] == [
    "q016",
    "q029",
]

# 2) q029 final decision B: keep the already approved question/type/split and
#    correct only the answer (and evidence quotation) to superkey.
q29 = Q["q029"]
assert (
    q29["query"]
    == "数据库原理笔记第2版中的巴斯范式（BCNF）要求：每个非平凡函数依赖的决定因素必须是什么？"
)
q29["expected_answer_points"] = [
    "每个非平凡函数依赖的决定因素必须是该关系模式的超键（Superkey）。",
    "对于关系模式中的每一个非平凡函数依赖 X→Y，X 必须是该关系模式的超键；候选键是最小超键，但超键不一定是候选键。",
]
q29["expected_concepts"] = [
    "BCNF",
    "巴斯范式",
    "函数依赖",
    "超键",
    "Superkey",
    "候选键",
    "最小超键",
]
q29["expected_evidence"] = [expected_from_qrel(r) for r in R["q029"]]
q29["reviewed_on"] = "2026-12-24"
q29["status"] = "final_decision_B_corrected_answer_pending_G1_freeze_authorization"
q29["review_recommendation"] = "final_human_decision_B_authorized_BCNF_correction"
q29["notes"] = (
    "最终三道新题人工复核选择B：不重新设计题干，授权纠正合成资料专业知识错误。"
    "原v5答案“决定因素都是候选键”错误；正确为每个非平凡函数依赖X→Y的决定因素X必须是该关系模式的超键（Superkey）。"
    "候选键是最小超键，但超键不一定是候选键。题干、tune、single_hop、D07当前版本必要证据、无历史/无跨学期属性保留。"
    "D07合成原文已同步纠正、生成器与盘点同步，仍为同一D07合成文件v2，不伪造新历史版本。"
)
q29["review_note"] = (
    "最终人工决定B授权专业知识纠错；修正后答案与D07 p8真实原文均用超键定义。"
    "人工未逐字核验全部实际原文的声明保留，不以此新增逐题覆盖率。"
)
q29["final_new_question_decision_2026_12_24"] = {
    "decision_code": "B",
    "authorization": "纠正D07合成资料BCNF定义和q029答案：候选键→超键；不重新设计",
    "query_changed": False,
    "answer_changed": True,
    "synthetic_corpus_correction": True,
}

# q016 is confirmed unchanged in query/answer/type, but the one evidence quote
# is synchronized because its paragraph contains the corrected BCNF sentence.
q16 = Q["q016"]
q16["corpus_correction_note"] = (
    "2026-12-24 v6: D07 p8引文随授权专业纠错同步为超键定义；q016原题干/标准答案/题型/证据索引不变。"
    "保留原round2 A确认；不因同段BCNF纠错重新设计q016。"
)
q16["expected_evidence"] = [expected_from_qrel(r) for r in R["q016"]]

# 3) q033 final legacy decision 1: minimal authorized rewrite on D04 p4.
q33 = Q["q033"]
assert q33["split"] == "tune" and q33["type"] == "single_hop"
q33.update(
    {
        "query": "实验要求分别用哪两种存储方式实现栈和队列，并要求分析哪些操作的时间复杂度？",
        "expected_answer_points": [
            "使用数组和链表两种存储方式实现栈和队列。",
            "分析入栈、出栈、入队、出队操作的时间复杂度。",
        ],
        "expected_concepts": [
            "数组",
            "链表",
            "栈",
            "队列",
            "入栈",
            "出栈",
            "入队",
            "出队",
            "时间复杂度",
        ],
        "relevant_doc_ids": ["D04"],
        "relevant_chunk_ids": [],
        "semester": ["2024-2025-2"],
        "course": ["数据结构"],
        "type": "single_hop",
        "split": "tune",
        "requires_multi_semester_evidence": False,
        "necessary_evidence_semesters": ["2024-2025-2"],
        "cross_semester_attribute": "none",
        "requires_explicit_history": False,
        "history_scope": None,
        "reviewed_on": "2026-12-24",
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "status": "central_legacy_decision_1_minimal_revision_applied_pending_G1_freeze_authorization",
        "review_recommendation": "authorized_minimal_revision_implemented_pending_G1_overall_acceptance",
        "notes": (
            "集中遗留决策1授权采用最小修订：旧q033只问三种结构出队/出栈O(1)，答案是q019的严格子集。"
            "实际读取D04p4原文：栈LIFO、队列FIFO；请分别用数组和链表实现栈与队列，并分析入栈、出栈、入队、出队操作时间复杂度。"
            "原文一个段落/证据单元完整支持两答案要点；保持q033/tune/single_hop（原分类即single_hop，无类型变化），"
            "证据D04p4 grade2 necessary；不扩大设计范围。授权是方案落实，不等同逐题原文人工验证，新增不计入逐题覆盖率。"
        ),
        "review_note": "AI按最终遗留决策1核对D04p4并落实；方案由队长授权，未声称队长逐字核验原文。human_verified=false。",
        "final_legacy_decision_2026_12_24": {
            "id": 1,
            "decision": "同意q033最小修订方案",
            "effective_evidence_para_index": 4,
            "classification_after": "single_hop (unchanged)",
        },
    }
)
R["q033"] = [qrel_for("q033", "D04", 4, grade=2, necessary=True)]
q33["expected_evidence"] = [expected_from_qrel(r) for r in R["q033"]]

# 4) q009 and q032 final decision A: no content rewrite; statuses updated.
q9 = Q["q009"]
q9["reviewed_on"] = "2026-12-24"
q9["status"] = "final_new_question_decision_A_accepted_pending_G1_freeze_authorization"
q9["review_recommendation"] = "final_human_decision_A_accepted_no_change"
q9["final_new_question_decision_2026_12_24"] = {
    "decision_code": "A",
    "authorization": "同意v5新题、标准答案、D01 p4+D02 p3、tune/cross_semester/required cross-sem；接受与q002合理共享资料",
    "no_content_change": True,
}
q9["notes"] = q9["notes"] + " 2026-12-24最终人工确认A；不再修改已确认题目。"

q32 = Q["q032"]
q32["reviewed_on"] = "2026-12-24"
q32["status"] = "final_new_question_decision_A_accepted_pending_G1_freeze_authorization"
q32["review_recommendation"] = "final_human_decision_A_accepted_no_change"
q32["final_new_question_decision_2026_12_24"] = {
    "decision_code": "A",
    "authorization": "同意v5新题、标准答案及D08 p3 grade2 necessary；tune/single_hop；无历史/无跨学期属性",
    "no_content_change": True,
}
q32["notes"] = q32["notes"] + " 2026-12-24最终人工确认A；不再修改已确认题目。"

# 5) final legacy decisions 2/3: retain q015/q018 multi_hop, disclose actual
#    child coverage from the fresh v6 mapping later; do not reuse v5 IDs here.
q15 = Q["q015"]
q15["reviewed_on"] = "2026-12-24"
q15["status"] = "final_legacy_decision_2_retained_multi_hop_pending_G1_freeze_authorization"
q15["final_legacy_decision_2026_12_24"] = {
    "id": 2,
    "decision": "保留q015 multi_hop分类，不改题/答案/证据/属性；披露同child覆盖局限",
    "classification_after": "multi_hop",
}
q15["notes"] = (
    q15["notes"]
    + " 2026-12-24最终遗留决策2：明确保留multi_hop；逻辑段落级多证据综合，实际child同块局限按新v6映射披露。"
)

q18 = Q["q018"]
q18["reviewed_on"] = "2026-12-24"
q18["status"] = "final_legacy_decision_3_retained_multi_hop_pending_G1_freeze_authorization"
q18["classification_basis"] = (
    "multi_hop retained by final legacy decision 3; actual v6 child coverage limitation reported"
)
q18["final_legacy_decision_2026_12_24"] = {
    "id": 3,
    "decision": "保留q018 tune/multi_hop及原题/标准答案/必要证据；披露实际同child局限",
    "classification_after": "multi_hop",
}
q18["notes"] = (
    q18.get("notes", "")
    + " 2026-12-24最终遗留决策3：保留multi_hop，不因D07p14/p15同child自动改类；实际v6映射关系另行披露。"
)

# 6) record earlier central applications as final authorized metadata.
for qid in ("q004", "q008"):
    Q[qid]["status"] = "central_decision5_retained_pending_G1_freeze_authorization"
    Q[qid]["final_retention_authorization_2026_12_24"] = (
        "central_decision5_condition_confirmed_retain_no_content_change"
    )
Q["q019"]["status"] = "central_decision3_single_hop_applied_pending_G1_freeze_authorization"

# 7) Clear pending human reconfirmation: final decisions now exist. Keep the
#    historical "human_verified" false; it is not a full independent audit.
for q in Q.values():
    q["requires_human_reconfirmation"] = False
    q["human_verified"] = False
    # q015/q018 static classification notes remain valid; actual v6 child IDs
    # are verified in the runtime audit/report, not guessed before ingestion.

# q014/q028: clear all prior runtime IDs; they will be attached after fresh v6
# ingestion and verification.
for qid in ("q014", "q028"):
    sc = Q[qid].get("history_scope") or {}
    for key in (
        "version_ids",
        "runtime_index_build_id",
        "runtime_version_ids_source",
        "resolved_on",
    ):
        sc.pop(key, None)
    Q[qid]["history_scope"] = sc
    Q[qid]["notes"] = (
        Q[qid].get("notes", "")
        + " v6候选：已清除v5旧运行时UUID；待新鲜v6真实映射后仅补入本构建的version_ids。"
    )

# 8) Round-3 and legacy decision payloads/coverage.
ROUND3 = [
    {
        "query_id": "q009",
        "decision_code": "A",
        "decision": "同意v5新题、标准答案、D01 p4与D02 p3必要证据、tune/cross_semester/required cross-semester；接受与q002合理共享资料但不同目标；不再修改。",
        "effect": "accepted_without_content_change",
    },
    {
        "query_id": "q029",
        "decision_code": "B",
        "decision": "授权纠正D07合成资料与q029标准答案的BCNF错误：每个非平凡函数依赖的决定因素必须是该关系模式的超键（Superkey）；保持题干、tune、single_hop、D07当前必要证据、不需历史/跨学期；不得重新设计。",
        "effect": "accepted_with_authorized_answer_and_corpus_correction",
    },
    {
        "query_id": "q032",
        "decision_code": "A",
        "decision": "同意v5新题、三维标准答案、D08 p3 grade2 necessary、tune/single_hop、不需历史/跨学期；不再修改。",
        "effect": "accepted_without_content_change",
    },
]
round3_payload = {
    "schema_version": "stage07-final-round3-new-question-decisions-v1",
    "decision_date": "2026-12-24",
    "source": "项目总协调对话中队长三道新题最终人工决定（本轮任务输入）",
    "counts": {
        "judgments": 3,
        "A": 2,
        "B": 1,
        "B_query_ids": ["q029"],
        "repeat_covered_query_ids": ["q029"],
        "new_distinct_query_ids": ["q009", "q032"],
        "new_judged_total_after_round": 28,
        "distinct_judged_after_round": 20,
    },
    "decisions": [{**d, "round": 3, "decision_date": "2026-12-24"} for d in ROUND3],
}
LEGACY = {
    "schema_version": "stage07-final-legacy-decisions-v1",
    "decision_date": "2026-12-24",
    "decisions": [
        {
            "id": 1,
            "decision": "同意q033最小修订方案，无补充意见",
            "authorization": "若原文完整支持授权方案且无新的严重重合，可直接落实，无需新增逐题人工审核，但须G1报告展示完整题干/答案/原文/映射整体验收；不得把方案授权描述为已逐字核验实际原文。",
            "actual_result": "D04 p4真实原文完整支持两答案要点；一独立段/证据单元足够，保持q033/tune/single_hop，新证据D04p4 grade2 necessary；已完成，不等同新增逐题人工验证。",
        },
        {
            "id": 2,
            "decision": "保留q015 multi_hop分类",
            "authorization": "保留test/multi_hop/原题/答案/D07 p10,p11必要、D08 p7非必要；披露两个D07必要段同child且child+parent覆盖完整答案，不得作为复杂链式推理充分证明。",
            "actual_result": "未改q015内容或分类；v6按新索引重新验证child映射。",
        },
        {
            "id": 3,
            "decision": "保留q018 multi_hop分类",
            "authorization": "保留tune/multi_hop/原题/答案/必要证据；与q015同口径披露D07 p14,p15同child局限，不擅改。",
            "actual_result": "未改q018内容或分类；v6按新索引重新验证child映射。",
        },
    ],
    "note": "These three are final handling-policy decisions; they are not added to per-question human review coverage (25→28 or 18→20) and q033 is not counted as a new individual original-text review.",
}

# Changed queries compared with v5 after all authorized updates.
changed_ids = [qid for qid in Q if Q[qid] != next(q for q in V5Q if q["id"] == qid)]
subst_ids = ["q016", "q029", "q033"]
assert set(subst_ids) <= set(changed_ids)
assert len(Q) == 40 and Counter(q["split"] for q in Q.values()) == {"tune": 32, "test": 8}

all_q = [Q[q["id"]] for q in V5Q]
all_r = [r for q in all_q for r in R[q["id"]]]
assert len(all_r) == 68
assert Counter(q["type"] for q in all_q) == {
    "cross_semester": 12,
    "multi_hop": 6,
    "single_hop": 15,
    "no_answer": 6,
    "ambiguous": 1,
}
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
assert all(q["human_verified"] is False for q in all_q)
assert all(q["requires_human_reconfirmation"] is False for q in all_q)
assert [q["id"] for q in all_q if q.get("requires_explicit_history") is True] == ["q014", "q028"]
assert sorted({r["query_id"] for r in all_r if r["doc_id"] == "D06"}) == ["q014", "q028"]
assert all(
    "决定因素都是候选键" not in q["query"]
    and "决定因素都是候选键" not in str(q["expected_answer_points"])
    for q in all_q
)
assert next(q for q in all_q if q["id"] == "q029")["expected_answer_points"][0].endswith(
    "超键（Superkey）。"
)
assert next(q for q in all_q if q["id"] == "q033")["query"].startswith(
    "实验要求分别用哪两种存储方式"
)

ROUND1 = read_json(BASE / "round1_decisions_2026_12_24.json")
CENTRAL = read_json(BASE / "central_decisions_2026_12_24.json")
reviewed_before = set(
    json.loads((BASE / "human_decisions_final_2026_12_24.json").read_text(encoding="utf-8"))[
        "union_reviewed_ids"
    ]
)
reviewed_after = sorted(reviewed_before | {"q009", "q032"}, key=lambda x: int(x[1:]))
unreviewed = sorted(set(Q) - set(reviewed_after), key=lambda x: int(x[1:]))
tune_reviewed = [qid for qid in reviewed_after if Q[qid]["split"] == "tune"]
test_reviewed = [qid for qid in reviewed_after if Q[qid]["split"] == "test"]
assert len(reviewed_after) == 20 and len(unreviewed) == 20
assert len(tune_reviewed) == 12 and len(test_reviewed) == 8

coverage = {
    "round1_judgments": 15,
    "round2_judgments": 10,
    "round3_final_new_question_judgments": 3,
    "total_judgments": 28,
    "round1_distinct_questions": 15,
    "round2_distinct_questions": 10,
    "round3_new_distinct_questions": 2,
    "distinct_questions": 20,
    "round1_round2_overlap": 7,
    "round3_repeat_covered": ["q029"],
    "round3_newly_covered": ["q009", "q032"],
    "covered_test_questions": len(test_reviewed),
    "covered_test_ids": test_reviewed,
    "covered_tune_questions": len(tune_reviewed),
    "covered_tune_ids": tune_reviewed,
    "unreviewed_questions": len(unreviewed),
    "unreviewed_ids": unreviewed,
    "central_decisions_first_six": 6,
    "final_legacy_decisions": 3,
    "central_and_legacy_are_policy_authorizations_not_per_question_judgments": True,
    "q033_minimal_revision_not_added_to_coverage": True,
    "note": "28次逐题判断=第一轮15+第二轮10+最终新题3；涉及20道不同题。q029重复覆盖，q009/q032新增覆盖。六项集中决策和三项遗留授权不计入。human_verified仍false。",
}

changes = []
for qid in changed_ids:
    before = next(q for q in V5Q if q["id"] == qid)
    changes.append(
        {
            "query_id": qid,
            "substantive_change": qid in subst_ids,
            "decision_or_metadata_change": True,
            "before": copy.deepcopy(before),
            "after": copy.deepcopy(Q[qid]),
            "qrels_before": copy.deepcopy([r for r in V5R if r["query_id"] == qid]),
            "qrels_after": copy.deepcopy(R[qid]),
            "requires_g1_overall_acceptance": True,
        }
    )

OUT.mkdir(parents=True)
write_jsonl(OUT / "queries.jsonl", all_q)
write_jsonl(OUT / "qrels.jsonl", all_r)
for fname in (
    "round1_decisions_2026_12_24.json",
    "round2_decisions_2026_12_24.json",
    "central_decisions_2026_12_24.json",
):
    (OUT / fname).write_bytes((BASE / fname).read_bytes())
write_json(OUT / "round3_final_new_question_decisions_2026_12_24.json", round3_payload)
write_json(OUT / "final_legacy_decisions_2026_12_24.json", LEGACY)
write_json(
    OUT / "human_decisions_final_v6_2026_12_24.json",
    {
        "schema_version": "stage07-final-human-decision-ledger-v2",
        "decision_date": "2026-12-24",
        "round1_file": "round1_decisions_2026_12_24.json",
        "round2_file": "round2_decisions_2026_12_24.json",
        "central6_file": "central_decisions_2026_12_24.json",
        "round3_file": "round3_final_new_question_decisions_2026_12_24.json",
        "legacy3_file": "final_legacy_decisions_2026_12_24.json",
        "coverage": coverage,
        "union_reviewed_ids": reviewed_after,
        "unreviewed_ids": unreviewed,
        "note": "真实决定仅对具体版本有效；q029 v5旧答案被B纠正，正式记录见round3；q033为方案授权未计入新增逐题覆盖；不得伪造签名/Kappa/一致性/通过率。",
    },
)
write_json(
    OUT / "corpus_corrections_2026_12_24.json",
    {
        "file_id": "D07",
        "file_name": "2025-2026-1_数据库原理_笔记_02.md",
        "correction_type": "synthetic_material_professional_knowledge_correction",
        "old_sha256": OLD_D07_SHA,
        "new_sha256": NEW_D07_SHA,
        "wrong_text": "巴斯范式 BCNF 进一步要求每个非平凡函数依赖的决定因素都是候选键。",
        "correct_text": BCNF_NEW,
        "correct_definition": "每个非平凡函数依赖的决定因素必须是该关系模式的超键（Superkey）；对于每一个非平凡函数依赖X→Y，X必须是超键；候选键是最小超键，但超键不一定是候选键。",
        "synthetic_not_new_user_version": True,
        "version_relation_unchanged": "D06(v1)->D07(v2), same synthetic Document; no new historical version",
        "pre_correction_archive": "evaluation/reports/archive/pre-bcnf-correction-2026-12-24/",
        "queries_with_evidence_text_synced": ["q016", "q029"],
        "q016_answer_changed": False,
        "q029_answer_changed": True,
        "authorization": "最终三道新题人工决定q029选择B，授权纠正专业知识错误、不重新设计题干",
    },
)
write_json(
    OUT / "candidate_changes.json",
    {
        "schema_version": "stage07-final-delivery-candidate-changes-v1",
        "candidate_version": "v6-candidate",
        "source_version": "v5-candidate",
        "generated_on": "2026-12-24",
        "human_verified": False,
        "frozen": False,
        "changed_query_ids": changed_ids,
        "substantive_changed_query_ids": subst_ids,
        "qrel_count": len(all_r),
        "changes": changes,
        "corpus_correction": "D07 BCNF候选键→超键；仅q016/q029引用该段同步；q016答案不变；q029答案修正",
        "notes": [
            "v1-v5全部保留不改；旧语料快照在evaluation/reports/archive/pre-bcnf-correction-2026-12-24/。",
            "q009/q032最终A已确认，不改题/答/证据；q029最终B仅按授权纠错，不改题干/tune/single_hop。",
            "q033按遗留决策1最小修订到D04p4，保留tune/single_hop；未做额外逐题原文人工验证。",
            "q015/q018按遗留2/3保留multi_hop；v6新child映射在真实运行时验证后报告。",
            "v6仍只是候选，未冻结；等待G1授权。",
        ],
    },
)

meta = copy.deepcopy(V5_META)
meta.update(
    {
        "version": "v6-candidate",
        "created": "2026-12-24",
        "generated_on": "2026-12-24",
        "derived_from": "v5-candidate",
        "creator": "阶段七最终修正（AI依据队长最终人工决定及集中授权落实；human_verified=false）",
        "status": "FINAL_CANDIDATE_READY_FOR_G1_FREEZE_AUTHORIZATION",
        "frozen": False,
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "human_review_required": True,
        "freeze_authorization_required": "G1",
        "query_count": 40,
        "qrel_count": len(all_r),
        "split_counts": {"tune": 32, "test": 8},
        "test_query_ids": [q["id"] for q in all_q if q["split"] == "test"],
        "type_counts": dict(sorted(Counter(q["type"] for q in all_q).items())),
        "changed_query_ids": changed_ids,
        "substantive_changed_query_ids": subst_ids,
        "decision_metadata_updated_query_ids": changed_ids,
        "requires_human_reconfirmation_query_ids": [],
        "requires_human_reconfirmation_count": 0,
        "round3_final_new_question_decisions": round3_payload["counts"],
        "human_decision_coverage": coverage,
        "human_decisions_file": "human_decisions_final_v6_2026_12_24.json",
        "round3_decisions_file": "round3_final_new_question_decisions_2026_12_24.json",
        "final_legacy_decisions_file": "final_legacy_decisions_2026_12_24.json",
        "corpus_correction_file": "corpus_corrections_2026_12_24.json",
        "pre_correction_archive": "evaluation/reports/archive/pre-bcnf-correction-2026-12-24/",
        "corpus_version_note": "D07 corrected synthetic material sha=55cf...; v1-v5 tied to pre-correction archive and not directly reproducible on corrected corpus.",
        "qrel_historical_dependency": "v1-v5 retain old quotes/hashes; v6 uses corrected corpus + new runtime only.",
        "history_scope_status": "requires_fresh_v6_runtime_mapping",
        "quality_audit": "pending final v6 audit",
        "notes": [
            "v6-candidate由v5派生；全部旧候选和历史报告保留。",
            "q029按最终B完成BCNF超键纠错；q009 A、q032 A保持；q033按遗留1最小修订；q015/q018按遗留2/3保留multi_hop。",
            "累计28次逐题人工判断、20道不同题；8/8测试、12/32调优；20题未逐题人工审核；六项集中+三项遗留授权不计覆盖。",
            "frozen=false；正式冻结/Git授权需G1；未执行正式实验，无真实付费调用。",
            "v6 history_scope真实version IDs待fresh v6 ingestion/attach，不复制v5。",
        ],
    }
)
meta.pop("history_scope_runtime", None)
meta["human_decision_coverage"] = coverage
write_json(OUT / "META.json", meta)

(OUT / "README.md").write_text(
    "\n".join(
        [
            "# v6-candidate（阶段七最终修正候选，冻结前待G1授权）",
            "",
            "- 由v5-candidate派生；v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate/v5-candidate全部保留未覆盖。",
            "- 40题，tune32/test8；**68 qrel**；类型实际：cross_semester12、multi_hop6、single_hop15、no_answer6、ambiguous1；requires_multi_semester_evidence13；requires_explicit_history仅q014/q028。",
            "- `status=FINAL_CANDIDATE_READY_FOR_G1_FREEZE_AUTHORIZATION`、`frozen=false`、`human_verified=false`；未冻结，等待队长G1。",
            "- q029按最终人工决定B纠正D07合成资料及标准答案：BCNF决定因素必须是关系模式的**超键（Superkey）**，非候选键；题干保持，tune/single_hop/D07当前必要证据保留。旧纠错前D07快照在`evaluation/reports/archive/pre-bcnf-correction-2026-12-24/`；v1-v5旧语料不可宣称无条件复现。",
            "- q009最终A（同意v5新题）、q032最终A（同意v5新题），均不改题；q033按遗留决策1最小修订为D04p4数组/链表实现与分析入栈/出栈/入队/出队复杂度，保持tune/single_hop（原本即single_hop）。",
            "- q015、q018按最终遗留决策2/3保留multi_hop；逻辑段落级多证据综合，实际v6 child/parent覆盖限制见运行时审计，不自动改类。",
            "- 累计逐题人工判断28次/20道不同题（第一轮15+第二轮10+最终新题3；q029重复，q009/q032新增）；8/8测试、12/32调优；20题未逐题人工审核。六项集中与三项遗留授权不计；q033未算新增逐题原文验证。",
            "- 决策文件：`human_decisions_final_v6_2026_12_24.json`、`round3_final_new_question_decisions_2026_12_24.json`、`final_legacy_decisions_2026_12_24.json`、`central_decisions_2026_12_24.json`、前两轮原始文件；差异：`candidate_changes.json`、`corpus_corrections_2026_12_24.json`。",
            "- 本目录只是等待G1的最终修正候选，不是已冻结正式版本。",
        ]
    )
    + "\n",
    encoding="utf-8",
)
print(
    json.dumps(
        {
            "output": str(OUT),
            "qrel_count": len(all_r),
            "type_counts": dict(sorted(Counter(q["type"] for q in all_q).items())),
            "changed_query_ids": changed_ids,
            "substantive_changed_query_ids": subst_ids,
            "coverage": {
                k: coverage[k]
                for k in (
                    "total_judgments",
                    "distinct_questions",
                    "covered_test_questions",
                    "covered_tune_questions",
                    "unreviewed_questions",
                )
            },
            "qrel_old_d07_phrase_rows": [
                r["query_id"] for r in all_r if "决定因素都是候选键" in r["evidence_quote"]
            ],
            "q029_answer": q29["expected_answer_points"],
            "q033_query": q33["query"],
        },
        ensure_ascii=False,
        indent=2,
    )
)
