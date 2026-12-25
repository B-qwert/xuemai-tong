"""Build the leader-decision v3-candidate from v2-candidate without overwriting history.

The v3 candidate is still a candidate: AI-assisted review metadata is preserved
and ``human_verified`` remains false. The leader decisions below were explicitly
approved for technical revision on 2026-12-23; they do not claim a human
question-by-question verification.
"""

from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from pathlib import Path
from typing import Any

DECISION_DATE = "2026-12-23"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _paragraph_text(
    inventory_docs: list[dict[str, Any]], file_id: str, para_index: int
) -> str:
    doc = next(item for item in inventory_docs if item["file_id"] == file_id)
    return str(doc["paragraphs"][para_index]["text"])


def _decision_entry(
    query_id: str,
    *,
    action: str,
    summary: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "query_id": query_id,
        "decision_date": DECISION_DATE,
        "leader_action": action,
        "summary": summary,
        "before": before or {},
        "after": after or {},
        "human_verified": False,
        "kind": "leader_confirmed_technical_decision_not_human_question_review",
    }


def build_v3_candidate(
    *,
    source_dir: Path,
    output_dir: Path,
    inventory_path: Path,
) -> dict[str, Any]:
    if output_dir.exists():
        raise FileExistsError(
            f"refusing to overwrite existing candidate directory: {output_dir}"
        )
    source_queries = _read_jsonl(source_dir / "queries.jsonl")
    source_qrels = _read_jsonl(source_dir / "qrels.jsonl")
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    inventory_docs = inventory["documents"]
    queries = copy.deepcopy(source_queries)
    qrels = copy.deepcopy(source_qrels)
    q_by_id = {q["id"]: q for q in queries}
    rels_by_q: dict[str, list[dict[str, Any]]] = {}
    for rel in qrels:
        rels_by_q.setdefault(rel["query_id"], []).append(rel)

    # Leader-confirmed D06/D07 synthetic-document succession.
    final_relation = {
        "D06": ("confirmed_prior_version", "D07"),
        "D07": ("confirmed_subsequent_version", "D06"),
    }
    for query in queries:
        for evidence in query.get("expected_evidence", []):
            if evidence.get("doc_id") in final_relation:
                relation, target = final_relation[evidence["doc_id"]]
                evidence["version_relation"] = relation
                evidence["version_relation_to"] = target
                evidence["version_relation_confirmation"] = (
                    "leader_confirmed_2026-12-23"
                )
    for rel in qrels:
        if rel.get("doc_id") in final_relation:
            relation, target = final_relation[rel["doc_id"]]
            rel["version_relation"] = relation
            rel["version_relation_to"] = target
            rel["version_relation_confirmation"] = "leader_confirmed_2026-12-23"

    # q005: D01 p11 directly supports a now-necessary answer point. Grade 2 is
    # "directly answers/core information" in the evaluation rubric.
    q005 = q_by_id["q005"]
    q005_grade_before = [
        e["grade"]
        for e in q005["expected_evidence"]
        if e["doc_id"] == "D01" and e["para_index"] == 11
    ]
    for evidence in q005["expected_evidence"]:
        if evidence.get("doc_id") == "D01" and evidence.get("para_index") == 11:
            evidence["grade"] = 2
    for rel in rels_by_q["q005"]:
        if rel.get("doc_id") == "D01" and rel.get("para_index") == 11:
            rel["grade"] = 2
            rel["review_action"] = "leader_grade_adjusted"
    q005["review_note"] = (
        "队长确认：函数特征为首要答案要点，D01 p11 直接支持；其 grade 按评分定义由1调整为2。"
        "其余 q005 修订沿用 v2-candidate（AI辅助审核、human_verified=false）。"
    )
    q005["leader_decision_notes"] = ["q005: D01 p11 grade 1→2（直接支持必要要点）"]

    # q010: original answer could be completed from D02 p10 alone. Require the
    # database course's actual B+ tree structure/range-query support (D07 p13).
    q010 = q_by_id["q010"]
    q010_before = {
        "query": q010["query"],
        "expected_answer_points": copy.deepcopy(q010["expected_answer_points"]),
        "expected_concepts": copy.deepcopy(q010["expected_concepts"]),
    }
    q010["query"] = (
        "数据结构中二叉搜索树退化为链表后查找复杂度会怎样？"
        "数据库课程中的 B+ 树有哪些结构特征，为什么适合范围查询和排序？"
    )
    q010["expected_answer_points"] = [
        "二叉搜索树退化为链表时，查找时间复杂度退化为 O(n)",
        "B+ 树非叶子节点只存储键和指针，所有数据记录存储在叶子节点，叶子节点通过指针连接形成有序链表",
        "B+ 树适合范围查询和排序",
    ]
    q010["expected_concepts"] = [
        "二叉搜索树",
        "B+ 树",
        "时间复杂度",
        "有序链表",
        "范围查询",
    ]
    q010["notes"] = (
        "跨学期：退化问题与 B+ 树结构、适用范围；不能仅凭 D02 p10 完成全部要点"
    )
    q010["review_recommendation"] = "leader_revised"
    q010["review_note"] = (
        "队长要求：原答案可由 D02 p10 单独完成，修订题干与答案要点，"
        "明确要求数据库课程 D07 p13 的 B+ 树结构及范围查询/排序依据。"
    )
    q010["leader_decision_notes"] = ["q010: 补充真正需要 D07 p13 的结构/应用要点"]

    # q007: single later-semester source (D07 p17) fully answers; D02 p15 is
    # non-necessary. Keep cross-semester knowledge relation but do not count it
    # as a query requiring multi-semester evidence retrieval.
    q007 = q_by_id["q007"]
    q007["review_note"] = (
        "队长确认：D07 p17 已完整支持两个要点；D02 p15 necessary=false。"
        "本题保留跨学期知识关联，但不属于必须跨学期检索的成功样例。"
    )
    q007["leader_decision_notes"] = ["q007: 仅知识关联；非必要跨学期证据"]

    # q011: D07 p17's actual text is about prior-course linkage / B+ tree
    # engineering relation, NOT about leftmost prefix/covering index (those are
    # in p14). The JSONL quote already matches the original; make the decision
    # note authoritative for future reports.
    q011 = q_by_id["q011"]
    q011["review_note"] = (
        "D07 p15 扩为完整段并新增 D07 p17；D07 p17 原文主题是程序设计基础/数据结构与数据库课程的关联，"
        "联合索引最左前缀与覆盖索引在 D07 p14，报告不得把两者混写。"
    )
    q011["leader_decision_notes"] = ["q011: 按 D07 原文纠正 p17 描述；qrel 不变"]

    # q012: approved multi_hop (same-semester cross-document comparison).
    q012 = q_by_id["q012"]
    q012["review_note"] = (
        "队长确认：q012 为同学期（2024-2025-1）跨资料对比，主类别 multi_hop；"
        "不列入必须跨学期证据检索题。"
    )
    q012["leader_decision_notes"] = ["q012: multi_hop 分类确认"]

    # q013: all four qrels verified to directly cover loop/array/SQL/course link.
    q013 = q_by_id["q013"]
    q013["review_note"] = (
        "队长复核：qrels 中 D01 p8 覆盖循环、D01 p9 覆盖数组、D07 p4 覆盖 SQL 子句、"
        "D07 p17 覆盖数据库与程序设计/数据结构课程关联；四项均有直接证据，无需增补。"
    )
    q013["leader_decision_notes"] = ["q013: qrel 覆盖循环/数组/SQL/课程关联，保持"]

    # q014: synthetic generation confirms D06(v1)→D07(v2); default current-only
    # retrieval is insufficient. Only this query explicitly requests history.
    q014 = q_by_id["q014"]
    q014["notes"] = (
        "队长确认 D06(v1)→D07(v2) 为合成资料设计中的先后版本；需显式历史检索范围"
    )
    q014["review_recommendation"] = "leader_confirmed_version_relation"
    q014["review_note"] = (
        "确认依据：sample-data/generate_samples.py 中 MD_NOTES_V1/MD_NOTES_V2 为同课程先后版本，"
        "D07 标题“第2版”、章节“第2版扩展”，注明在 v1 基础上增加隔离级别/B+结构/联合与覆盖索引/查询优化；"
        "docs_manifest 同 version_family_id。q014 保留，需显式 include_history=true 与 D06/D07 运行时 version_ids，"
        "不得扩成全局默认历史检索。"
    )
    q014["requires_explicit_history"] = True
    q014["history_scope"] = {
        "include_history": True,
        "file_ids": ["D06", "D07"],
        "note": "仅本历史版本对比题显式启用；运行时version_ids由真实v3映射给出。",
    }
    q014["leader_decision_notes"] = ["q014: D06/D07 确认为先后版本；仅该题显式历史检索"]

    # q020 keeps primary multi_hop but records the secondary cross-semester
    # requirement; its necessary evidence spans both semesters.
    q020 = q_by_id["q020"]
    q020["review_note"] = (
        "队长确认：主类别保持 multi_hop（测试集不变）；同时记录跨学期属性及必要证据学期。"
        "主类别统计与跨学期属性统计分别报告，不能重复计入总体。"
    )
    q020["leader_decision_notes"] = ["q020: 主类别 multi_hop；跨学期属性另记"]

    # q035: narrow the no-answer question to what the current materials do or do
    # not provide about MVCC snapshot-read implementation details.
    q035 = q_by_id["q035"]
    q035["query"] = (
        "当前提供的数据库原理资料是否详细说明了多版本并发控制（MVCC）下“快照读”的实现细节"
        "（如版本链或可见性判断）？"
    )
    q035["expected_answer_points"] = [
        "当前资料只提到多版本并发控制保证隔离性，未给出快照读、版本链或可见性判断的实现细节，应明确说明资料不足"
    ]
    q035["expected_concepts"] = ["多版本并发控制", "MVCC", "快照读"]
    q035["notes"] = (
        "全量探针：仅命中多版本并发控制术语，无快照读/版本链/可见性判断实现细节；保留 no_answer"
    )
    q035["review_note"] = (
        "队长确认：保留 no_answer，但问题限定为当前资料是否提供 MVCC 快照读实现细节，"
        "不考查模型自身知识；仅命中术语，不构成实现细节。"
    )
    q035["leader_decision_notes"] = ["q035: 保留 no_answer，限定当前资料范围"]

    # q040 deliberately ambiguous: no forced unique answer.
    q040 = q_by_id["q040"]
    q040["review_note"] = (
        "队长确认：保留 ambiguous；允许请求澄清或分排序算法说明复杂度，不强制唯一答案。"
    )
    q040["leader_decision_notes"] = ["q040: 保留 ambiguous，允许澄清/分情况"]

    # q015 already has non-necessary D08 p7 in v2; preserve and record approval.
    q015 = q_by_id["q015"]
    q015["leader_decision_notes"] = ["q015: D08 p7 necessary=false 确认"]

    # Mark every query/qrel with the current leader-decision state, but keep
    # AI-assisted review/human_verified=false untouched.
    for query in queries:
        rel_rows = rels_by_q.get(query["id"], [])
        necessary_semesters = sorted(
            {
                str(r["semester"])
                for r in rel_rows
                if r.get("necessary") is True and r.get("semester")
            }
        )
        query["necessary_evidence_semesters"] = necessary_semesters
        query["requires_multi_semester_evidence"] = len(necessary_semesters) >= 2
        if query.get("type") == "cross_semester" and len(necessary_semesters) >= 2:
            query["cross_semester_attribute"] = "required_evidence"
        elif query["id"] == "q007":
            query["cross_semester_attribute"] = "knowledge_relation_only"
        elif len(necessary_semesters) >= 2:
            query["cross_semester_attribute"] = "secondary_required_evidence"
        else:
            query["cross_semester_attribute"] = "none"
        query["leader_decision_state"] = "leader_decided_pending_human_spotcheck"
        query["leader_decision_date"] = DECISION_DATE
        query["human_verified"] = False
    for rel in qrels:
        rel["leader_decision_state"] = "leader_decided_pending_human_spotcheck"
        rel["human_verified"] = False
    # q035's expected evidence must be empty (no_answer); enforce consistency.
    q035["expected_evidence"] = []
    for rel in rels_by_q.get("q035", []):
        rel["necessary"] = False  # unreachable safety; q035 has no v1/v2 rows
    qrels = [rel for rel in qrels if rel["query_id"] != "q035"]

    # q005 grade adjustment in expected_evidence retained; q010 no qrel changes
    # were needed because D07 p13 already contains the complete paragraph.
    # Recompute counts from final arrays, never hard-code.
    type_counts = dict(Counter(q["type"] for q in queries))
    split_counts = dict(Counter(q["split"] for q in queries))
    required_cross_ids = [
        q["id"] for q in queries if q.get("requires_multi_semester_evidence") is True
    ]
    if len(queries) != 40 or len(qrels) != 71:
        raise ValueError("v3 candidate must preserve 40 queries / 71 qrels")
    if {q["id"]: q["split"] for q in queries} != {
        q["id"]: q["split"] for q in source_queries
    }:
        raise ValueError("v3 candidate changed split membership")
    for query in queries:
        if query["id"] == "q007":
            assert query["type"] == "cross_semester"
            assert query["requires_multi_semester_evidence"] is False
        if query["id"] == "q020":
            assert query["type"] == "multi_hop"
            assert query["requires_multi_semester_evidence"] is True
        assert query["human_verified"] is False
    if q_by_id["q014"].get("requires_explicit_history") is not True:
        raise AssertionError("q014 history scope missing")
    # Every query's leader notes only on affected ones; keep no fabricated human info.
    output_dir.mkdir(parents=True, exist_ok=False)
    _write_jsonl(output_dir / "queries.jsonl", queries)
    _write_jsonl(output_dir / "qrels.jsonl", qrels)

    changed_ids = [
        "q005",
        "q007",
        "q010",
        "q011",
        "q012",
        "q013",
        "q014",
        "q015",
        "q020",
        "q035",
        "q040",
    ]
    changes = [
        _decision_entry(
            "q005",
            action="modify_evidence_grade",
            summary="D01 p11 直接支持新增的必要要点“函数封装/参数/返回”，grade 1→2。",
            before={"D01_p11_grade": q005_grade_before},
            after={
                "D01_p11_grade": 2,
                "expected_answer_points": q005["expected_answer_points"],
            },
        ),
        _decision_entry(
            "q007",
            action="add_cross_semester_requirement_attribute",
            summary="保留知识关联题与 type=cross_semester；required evidence 仅 D07 p17(2025-2026-1)，不作为必须跨学期检索样例。",
            before={
                "necessary_evidence_semesters": ["2025-2026-1"],
                "requires_multi_semester_evidence": None,
            },
            after={
                "necessary_evidence_semesters": q007["necessary_evidence_semesters"],
                "requires_multi_semester_evidence": q007[
                    "requires_multi_semester_evidence"
                ],
                "cross_semester_attribute": q007["cross_semester_attribute"],
            },
        ),
        _decision_entry(
            "q010",
            action="revise_answer_requirements",
            summary="原答案可仅凭 D02 p10 完成；题干与要点新增 D07 p13 的 B+ 树结构、范围查询/排序要求。",
            before=q010_before,
            after={
                "query": q010["query"],
                "expected_answer_points": q010["expected_answer_points"],
                "expected_concepts": q010["expected_concepts"],
            },
        ),
        _decision_entry(
            "q011",
            action="correct_report_description_no_dataset_change",
            summary="D07 p17 原文是课程关联/B+树工程关系；联合索引最左前缀与覆盖索引在 D07 p14。JSONL quote 原本正确，仅修正报告口径。",
            before={"wrong_report_description": "D07 p17 联合索引最左前缀、覆盖索引"},
            after={"D07_p17": _paragraph_text(inventory_docs, "D07", 17)},
        ),
        _decision_entry(
            "q012",
            action="confirm_multi_hop",
            summary="同学期（2024-2025-1）跨资料对比，type=multi_hop 确认；无跨学期要求。",
            before={"type": "cross_semester"},
            after={
                "type": "multi_hop",
                "semester": q012["semester"],
                "requires_multi_semester_evidence": False,
            },
        ),
        _decision_entry(
            "q013",
            action="confirm_evidence_coverage",
            summary="确认 qrels 直接覆盖循环(D01 p8)、数组(D01 p9)、SQL(D07 p4)、课程关联(D07 p17)，不增补。",
            before={"qrel_docs": sorted({r["doc_id"] for r in rels_by_q["q013"]})},
            after={
                "covered_evidence": [
                    "D01 p8: 循环/while/for",
                    "D01 p9: 数组",
                    "D07 p4: SQL 标准与 SELECT/FROM/WHERE/GROUP BY/ORDER BY",
                    "D07 p17: 程序设计基础/数据结构→数据库课程关联",
                ]
            },
        ),
        _decision_entry(
            "q014",
            action="confirm_versions_and_explicit_history_scope",
            summary="确认 D06(v1)→D07(v2) 为合成资料设计先后版本；q014 保留 tune，仅该题显式历史检索 D06+D07，默认 current-only 不外扩。",
            before={"version_relation": "version_candidate_pending_confirmation"},
            after={
                "version_relation": "confirmed_successive_versions",
                "requires_explicit_history": True,
                "history_scope": q014["history_scope"],
            },
        ),
        _decision_entry(
            "q015",
            action="confirm_nonnecessary_evidence",
            summary="确认 D08 p7 necessary=false；D06 p10/p11 足够回答 ACID 与并发问题；D08 不是版本。",
            before={"D08_p7_necessary": False},
            after={"D08_p7_necessary": False, "type": "multi_hop"},
        ),
        _decision_entry(
            "q020",
            action="retain_multi_hop_add_cross_semester_attribute",
            summary="主类别保持 multi_hop（test 不变）；必要证据跨 2024-2025-2 与 2025-2026-1，额外记录跨学期属性。",
            before={"type": "multi_hop"},
            after={
                "type": "multi_hop",
                "requires_multi_semester_evidence": True,
                "necessary_evidence_semesters": q020["necessary_evidence_semesters"],
                "cross_semester_attribute": q020["cross_semester_attribute"],
            },
        ),
        _decision_entry(
            "q035",
            action="retain_no_answer_narrow_scope",
            summary="保留 no_answer；问题限定当前资料是否说明 MVCC 快照读实现细节（版本链/可见性），不考模型自身知识。",
            before={
                "query": "数据库原理笔记中事务隔离级别「快照读」在 MVCC 下的具体实现细节是什么？"
            },
            after={
                "query": q035["query"],
                "expected_answer_points": q035["expected_answer_points"],
            },
        ),
        _decision_entry(
            "q040",
            action="retain_ambiguous",
            summary="保留 ambiguous；允许请求澄清或按排序算法分情况，不强制唯一答案。",
            before={"type": "ambiguous"},
            after={"type": "ambiguous", "allow_clarification_or_multi_case": True},
        ),
    ]
    changes_payload = {
        "schema_version": "stage07-leader-candidate-changes-v1",
        "candidate_version": "v3-candidate",
        "source_version": "v2-candidate",
        "generated_on": DECISION_DATE,
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "leader_decision_authority": "项目总协调第三轮明确批准的七项数据决策；不代表逐题人工核验",
        "changed_query_ids": changed_ids,
        "changes": changes,
        "inherited_v2_changes": [
            "q001/q003/q005/q011/q012/q013 AI-assisted revisions accepted as v3 baseline",
            "q007 D02 p15 / q015 D08 p7 necessary=false",
        ],
        "leader_decisions": [
            "six题修订方向批准；q005 D01 p11 grade 1→2（直接支持必要要点）",
            "q007 D02 p15、q015 D08 p7 necessary=false 批准；q007 仅知识关联，不是必须跨学期检索",
            "D06/D07 确认为合成资料设计先后版本；q014 仅该题显式历史检索",
            "q020 主类别 multi_hop 保留，额外记录跨学期属性",
            "q035 保留 no_answer，限定为当前资料是否提供 MVCC 快照读实现细节",
            "q040 保留 ambiguous，不强制唯一答案",
            "q010 补充需要数据库课程 B+ 树结构/范围查询的直接要点；q011 报告描述纠正，JSONL 原文为准",
        ],
        "still_pending": [
            "真实人员重点抽查未完成；human_verified=false",
            "正式冻结须真实人员抽查并由项目总协调确认；本轮仅生成 v3-candidate",
            "正式40题对照实验未执行",
        ],
        "frozen": False,
    }
    _write_json(output_dir / "candidate_changes.json", changes_payload)
    meta = {
        "version": "v3-candidate",
        "created": DECISION_DATE,
        "generated_on": DECISION_DATE,
        "derived_from": "v2-candidate",
        "creator": "队长A统一集成（执行项目总协调已批准决策；AI辅助）",
        "status": "leader_decision_applied_pending_human_spotcheck",
        "frozen": False,
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "human_verified": False,
        "human_review_required": True,
        "query_count": len(queries),
        "qrel_count": len(qrels),
        "split_counts": split_counts,
        "type_counts": type_counts,
        "changed_query_ids": changed_ids,
        "leader_decision_date": DECISION_DATE,
        "leader_decision_report": "stage-07-leader-decisions-v3.json",
        "changes_file": "candidate_changes.json",
        "requires_multi_semester_evidence_query_ids": required_cross_ids,
        "requires_multi_semester_evidence_count": len(required_cross_ids),
        "primary_cross_semester_type_count": type_counts.get("cross_semester", 0),
        "cross_semester_required_count": len(required_cross_ids),
        "primary_cross_semester_required_count": sum(
            1
            for q in queries
            if q["type"] == "cross_semester" and q["requires_multi_semester_evidence"]
        ),
        "secondary_cross_semester_multi_hop_ids": ["q020"],
        "requires_explicit_history_query_ids": ["q014"],
        "pending_human_spotcheck_ids": changed_ids,
        "notes": [
            "v2-candidate/v1-candidate/v1-draft 保留未覆盖。",
            "AI 辅助审核元数据保留；队长批准属于技术决策，不是逐题人工核验；human_verified=false。",
            "q014 历史版本范围不得并入默认 current-only 检索；运行时 version_ids 以真实 v3 映射为准。",
            "v3-candidate 仍是待冻结候选，正式冻结等待真实人员重点抽查和项目总协调确认。",
        ],
    }
    _write_json(output_dir / "META.json", meta)
    _write_human_spotcheck(output_dir / "human_spotcheck_v3.md", q_by_id, rels_by_q)
    decisions = {
        "schema_version": "stage07-leader-decisions-v1",
        "dataset_version": "v3-candidate",
        "decision_date": DECISION_DATE,
        "approved_by": "项目总协调（明确批准七项决策）",
        "human_verified": False,
        "review_method": "ai_assisted",
        "reviewer_type": "ai",
        "requires_further_human_spotcheck": True,
        "frozen": False,
        "decisions": changes_payload["leader_decisions"],
        "changed_query_ids": changed_ids,
    }
    _write_json(output_dir / "leader_decisions.json", decisions)
    return {"meta": meta, "changes": changes_payload}


def _write_human_spotcheck(
    path: Path, q_by_id: dict[str, Any], rels_by_q: dict[str, list[dict[str, Any]]]
) -> None:
    """Generate a concise idle document for real people; no human result is pre-filled."""
    lines = [
        "# v3-candidate 人工重点抽查材料（待真实人员填写）",
        "",
        "> 本表由 AI 生成供真实人员抽查，**不是人工审核记录**。所有题保持 human_verified=false；",
        "> 请真实人员阅读原文后填写结论、姓名、日期；不要以 AI 意见代替。",
        "",
        "## 必看题目（队长决策相关）",
        "",
    ]
    for qid in (
        "q005",
        "q007",
        "q010",
        "q011",
        "q012",
        "q013",
        "q014",
        "q020",
        "q035",
        "q040",
    ):
        q = q_by_id[qid]
        lines.extend(
            [
                f"### {qid} · {q['type']} · {q['split']}",
                "",
                f"- 题干：{q['query']}",
                "- 建议答案要点：" + "；".join(q.get("expected_answer_points", [])),
                f"- 队长决策记录：{'；'.join(q.get('leader_decision_notes', []))}",
                "- 当前 AI 状态：ai_assisted / reviewer_type=ai / human_verified=false",
                "- 人工核对结果：☐ 同意 ☐ 需修订 ☐ 证据不足　核对人：__________　日期：__________",
                "- 备注：____________________________________________________________",
                "",
            ]
        )
    lines.extend(
        [
            "## 其他需要检查的全局事项",
            "",
            "- D06/D07 是否确认为合成资料设计中的先后版本；q014 是否仅在该题启用显式历史范围。",
            "- q007/q015 的非必要证据标记；其他跨学期题必要证据是否确实覆盖多个学期。",
            "- q035 no_answer 范围、q040 ambiguous 是否接受“澄清或分情况”。",
            "- q010 改题后是否仍需数据库课程 D07 p13 支撑；q011 报告描述是否已按原文纠正。",
            "- 任何人工重点抽查结果必须由真实人员记录；当前没有人工验收、人工一致率或 Kappa。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source", type=Path, default=Path("evaluation/datasets/v2-candidate")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("evaluation/datasets/v3-candidate")
    )
    parser.add_argument(
        "--inventory",
        type=Path,
        default=Path("evaluation/reports/stage07-parser-inventory.json"),
    )
    args = parser.parse_args()
    build_v3_candidate(
        source_dir=args.source, output_dir=args.output, inventory_path=args.inventory
    )
    print("v3-candidate built", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
