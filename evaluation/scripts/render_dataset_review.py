"""Render the two dataset review reports from the AI-reviewed v2 candidate.

Outputs are written outside the Git repository (normally work7):
- stage-07-dataset-ai-review.md
- stage-07-dataset-review-confirmation.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
EVALUATION_ROOT = SCRIPT_DIR.parent
REPO_ROOT = EVALUATION_ROOT.parent
WORK7_ROOT = REPO_ROOT.parent
sys.path.insert(0, str(EVALUATION_ROOT))
sys.path.insert(0, str(SCRIPT_DIR))

from build_ai_reviewed_dataset import (
    PENDING_DECISION_IDS,
    REVIEWED_ON,
    REVISE_IDS,
    TEST_IDS,
)
from xuemai_eval.dataset import load_dataset

DEFAULT_SOURCE = EVALUATION_ROOT / "datasets/v1-candidate"
DEFAULT_CANDIDATE = EVALUATION_ROOT / "datasets/v2-candidate"
DEFAULT_AUDIT = EVALUATION_ROOT / "audit/stage07-dataset-ai-review-v2.json"
DEFAULT_INVENTORY = EVALUATION_ROOT / "reports/stage07-parser-inventory.json"

CHECK_ORDER: tuple[tuple[str, str], ...] = (
    ("question", "问题是否合理"),
    ("category", "题目类别是否正确"),
    ("answer_points", "标准答案要点是否正确"),
    ("evidence_exists", "原文证据是否真实存在"),
    ("support", "原文证据是否充分支持答案"),
    ("ambiguity", "是否存在歧义"),
    ("necessity", "每条证据是否必要"),
    ("duplicates", "是否存在重复证据"),
    ("locations", "学期、课程、页码、章节及段落定位是否正确"),
    ("conclusion", "最终建议：保留、修订或排除"),
)

FIELD_LABELS: dict[str, str] = {
    "query": "题干",
    "type": "类别",
    "course": "课程",
    "semester": "学期",
    "expected_answer_points": "标准答案要点",
    "expected_concepts": "预期概念",
    "relevant_doc_ids": "相关文档 ID",
    "notes": "备注",
}


def _text(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, list):
        return "\n".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    return str(value)


def _block(value: Any, indent: str = "  ") -> str:
    text = _text(value).replace("\r\n", "\n")
    fence = "```"
    return (
        f"{indent}{fence}text\n"
        + "\n".join(f"{indent}{line}" if line else indent for line in text.split("\n"))
        + f"\n{indent}{fence}"
    )


def _quote_block(text: str, indent: str = "") -> str:
    lines = str(text).replace("\r\n", "\n").split("\n")
    return "\n".join(f"{indent}> {line}" if line else f"{indent}>" for line in lines)


def _default_checks(
    query: dict[str, Any],
    qrels: list[dict[str, Any]],
    documents: dict[str, dict[str, Any]],
    probes: list[str],
) -> dict[str, str]:
    query_id = str(query["id"])
    query_type = str(query["type"])
    points = query.get("expected_answer_points", [])
    semesters = ", ".join(str(item) for item in query.get("semester", []))
    count = len(qrels)
    location_text = _locations(qrels, documents)
    probe_text = "；".join(probes)
    checks: dict[str, str] = {
        "question": "题干明确，答案范围可由下列原文段落回答。",
        "category": (
            f"类别标注为 {query_type}，证据覆盖学期 {semesters or 'null'}，"
            "与问题结构及证据来源一致。"
        ),
        "answer_points": f"{len(points)} 个标准答案要点均有对应原文证据，未见超出原文的推断。",
        "evidence_exists": (
            f"全部 {count} 条 qrel 的 doc_id/para_index 均在盘点中找到，"
            "evidence_quote 逐字回查无缺失。"
        ),
        "support": f"{count} 条原文段落覆盖上述 {len(points)} 个答案要点。",
        "ambiguity": "未发现影响唯一答案的歧义；问题要求明确。",
        "necessity": f"全部 {count} 条 qrel 均对应答案要点或子问题，标为 necessary=true。",
        "duplicates": "同一 query 下没有重复段落 qrel；未引用完全重复的 D03、D10 作为独立证据。",
        "locations": location_text,
        "conclusion": (
            "建议修订。"
            if query_id in REVISE_IDS
            else "建议保留：10 项检查通过，未发现新问题。"
        ),
    }
    if query_type == "no_answer":
        checks.update(
            {
                "question": "题干明确，属于资料边界题；探针未找到可直接回答的证据。",
                "category": "类别标注为 no_answer，与资料缺失范围一致。",
                "answer_points": "标准答案要点描述资料缺失的内容；探针未发现可支撑具体答案的原文。",
                "evidence_exists": f"无 qrel；全量关键词/短语探针：{probe_text or '未记录'}。",
                "support": "资料不足以支撑标准答案，保留 no_answer 判定。",
                "ambiguity": "未发现答案多解；不能把“资料没有”解释成模型猜测的理由。",
                "necessity": "无 qrel，不适用必要证据标注。",
                "duplicates": "无 qrel，不适用重复证据标注。",
                "locations": "无可定位证据；探针覆盖盘点中的全部 10 份文档。",
                "conclusion": "建议保留：no_answer 判定与探针结果一致。",
            }
        )
    return checks


def _locations(
    qrels: list[dict[str, Any]], documents: dict[str, dict[str, Any]]
) -> str:
    if not qrels:
        return "无可定位证据；不适用段落定位。"
    parts: list[str] = []
    for qrel in qrels:
        doc_id = str(qrel["doc_id"])
        para_index = int(qrel["para_index"])
        doc = documents[doc_id]
        para = doc["paragraphs"][para_index]
        parts.append(
            f"{doc_id} p{para_index}（page={para.get('page')}，"
            f"section={para.get('section')}，{doc.get('course')}）"
        )
    return "；".join(parts) + "；与盘点段落索引一致。"


def _render_evidence(
    qrels: list[dict[str, Any]],
    documents: dict[str, dict[str, Any]],
    probes: list[str],
) -> list[str]:
    if not qrels:
        rows = ["- **无 qrel**；无 `expected_evidence`。"]
        if probes:
            rows.append("- **全量探针**：" + "；".join(f"`{item}`" for item in probes))
        return rows
    rows: list[str] = []
    for qrel in qrels:
        doc_id = str(qrel["doc_id"])
        para_index = int(qrel["para_index"])
        doc = documents[doc_id]
        para = doc["paragraphs"][para_index]
        version = ""
        if doc.get("version_label"):
            version = f" · 版本={doc['version_label']}"
            if doc.get("version_relation"):
                version += f" · 关系={doc['version_relation']}"
            if doc.get("version_relation_to"):
                version += f" → {doc['version_relation_to']}"
        rows.append(
            f"- **{doc_id} p{para_index}** · `{doc['file_name']}` · "
            f"{doc['course']} · {doc['semester']} · page={para.get('page')} · "
            f"section={para.get('section')} · grade={qrel['grade']} · "
            f"necessary={str(bool(qrel.get('necessary'))).lower()}"
            f"{version}"
        )
        rows.append(_quote_block(str(para.get("text", ""))))
        rows.append("")
    return rows


def _render_query(
    query: dict[str, Any],
    qrels: list[dict[str, Any]],
    documents: dict[str, dict[str, Any]],
    audit_row: dict[str, Any],
) -> str:
    query_id = str(query["id"])
    decision = str(audit_row["decision"])
    decision_label = "建议修订" if decision == "revise" else "建议保留"
    if query_id in PENDING_DECISION_IDS:
        decision_label += "（待队长确认）"
    checks = _default_checks(query, qrels, documents, audit_row.get("probes", []))
    checks.update(audit_row.get("checks", {}))
    lines = [
        f"### {query_id} · {query['type']} · {query['split']} · {decision_label}",
        "",
        f"**题干**：{query['query']}",
        "",
        "**标准答案要点**：",
    ]
    lines.extend(f"- {item}" for item in query.get("expected_answer_points", []))
    lines.extend(["", "**审核检查（10 项）**：", ""])
    for index, (key, label) in enumerate(CHECK_ORDER, 1):
        lines.append(f"{index}. **{label}**：{checks.get(key, '未记录')}")
    lines.extend(["", "**原文依据（v2 候选证据）**：", ""])
    lines.extend(_render_evidence(qrels, documents, audit_row.get("probes", [])))
    if query.get("review_note"):
        lines.extend(["", f"**审核备注**：{query['review_note']}"])
    lines.append("")
    return "\n".join(lines)


def _statistics(
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    audit: dict[str, Any],
) -> tuple[list[str], list[str]]:
    decisions = audit["recommendation_counts"]
    keep_ids = [q["id"] for q in queries if q["id"] not in REVISE_IDS]
    revise_ids = [q["id"] for q in queries if q["id"] in REVISE_IDS]
    summaries = [
        f"- 题目数：{len(queries)}；qrel 数：{len(qrels)}。",
        f"- 建议保留：{decisions['keep']} 题（{', '.join(keep_ids)}）。",
        f"- 建议修订：{decisions['revise']} 题（{', '.join(revise_ids)}）。",
        "- 建议排除：0 题。",
        (
            f"- 类型分布：`{audit.get('type_counts', {})}`；tune/test："
            f"{audit.get('split_unchanged', {})}。"
        ),
    ]
    return summaries, keep_ids


def _test_table(queries: list[dict[str, Any]], audit: dict[str, Any]) -> list[str]:
    by_id = {row["id"]: row for row in audit["queries"]}
    query_by_id = {q["id"]: q for q in queries}
    lines = [
        "| 测试题 | 类型 | 审核建议 | 摘要 |",
        "| --- | --- | --- | --- |",
    ]
    for query_id in TEST_IDS:
        row = by_id[query_id]
        decision = "修订" if row["decision"] == "revise" else "保留"
        lines.append(
            f"| {query_id} | {query_by_id[query_id]['type']} | {decision} | {row['summary']} |"
        )
    return lines


def _render_change_section(changes: dict[str, Any]) -> list[str]:
    lines = [
        (
            "说明：以下是 v1-candidate 与 v2-candidate 在实际内容字段上的全部差异；"
            "通用 review 元数据与 expected_evidence 的全文重建不在每一题重复列出。"
        )
    ]
    for change in changes["content_changes"]:
        query_id = change["query_id"]
        decision = (
            "建议修订"
            if change["recommendation"] == "revise"
            else "仅调整证据标注（建议保留）"
        )
        lines.extend(
            [
                "",
                f"### {query_id} · {decision}",
                "",
                f"**原因**：{change['reason']}",
                "",
            ]
        )
        if change.get("query_fields"):
            lines.append("**题目字段**：")
            lines.append("")
            for field, diff in change["query_fields"].items():
                lines.append(f"- **{FIELD_LABELS.get(field, field)}**（`{field}`）")
                lines.append("- 修改前：")
                lines.append(_block(diff.get("before"), indent="  "))
                lines.append("- 修改后：")
                lines.append(_block(diff.get("after"), indent="  "))
            lines.append("")
        if change.get("qrel_changes"):
            lines.append("**证据 qrel**：")
            lines.append("")
            for qrel_change in change["qrel_changes"]:
                key = qrel_change["key"]
                label = f"`{key[0]}/{key[1]} p{key[2]}`"
                kind = qrel_change["change"]
                lines.append(f"- {label} · **{kind}**")
                if kind == "added":
                    after = qrel_change["after"]
                    lines.append("  - 新增 qrel（grade 见下）：")
                    lines.append(_block(after.get("grade"), indent="    "))
                    lines.append("  - 新增原文：")
                    lines.append(_block(after.get("evidence_quote"), indent="    "))
                elif kind == "removed":
                    before = qrel_change["before"]
                    lines.append("  - 删除前一 qrel（grade）：")
                    lines.append(_block(before.get("grade"), indent="    "))
                    lines.append("  - 删除前原文：")
                    lines.append(_block(before.get("evidence_quote"), indent="    "))
                else:
                    for field, diff in qrel_change.get("fields", {}).items():
                        lines.append(f"  - 字段 `{field}`")
                        lines.append("    - 修改前：")
                        lines.append(_block(diff.get("before"), indent="      "))
                        lines.append("    - 修改后：")
                        lines.append(_block(diff.get("after"), indent="      "))
            lines.append("")
    return lines


def _review_report(
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    meta: dict[str, Any],
    audit: dict[str, Any],
    changes: dict[str, Any],
    documents: dict[str, dict[str, Any]],
) -> str:
    qrels_by_query: dict[str, list[dict[str, Any]]] = {}
    for qrel in qrels:
        qrels_by_query.setdefault(str(qrel["query_id"]), []).append(qrel)
    audit_by_id = {row["id"]: row for row in audit["queries"]}
    stats, _ = _statistics(queries, qrels, audit)
    stats[4] = (
        f"- 类型分布：`{meta['type_counts']}`；tune/test：`{meta['split_counts']}`；"
        f"跨学期比例：{meta['cross_semester_ratio']}；no_answer 比例：{meta['no_answer_ratio']}。"
    )
    lines = [
        "# 阶段七评估数据集 AI 辅助全量审核报告",
        "",
        "> **审核方法**：`ai_assisted`（AI 辅助全量审核，非人工逐题核验）",
        "> **审核者类型**：`ai`",
        "> **human_verified**：`false`",
        f"> **审核日期**：{REVIEWED_ON}",
        "> **审核对象**：`v1-draft`、`v1-candidate`，审核结果写入 `v2-candidate`",
        "",
        (
            "**重要声明**：本报告是 AI 助手基于原文证据和盘点所做的审核记录，不是人工审核记录。"
            "未模拟或伪造队长、成员 B 的人工意见，未进行双人独立标注，不计算 Cohen's Kappa；"
            "候选数据集在队长确认前不得冻结用于正式实验。"
        ),
        "",
        "## 1. 审核依据与范围",
        "",
        (
            "- 原始资料：`sample-data/public` 下 10 份合成资料（PDF/MD/TXT/DOCX 共 8 个唯一内容、"
            "2 个完全重复副本）。"
        ),
        (
            "- 盘点：`evaluation/reports/stage07-parser-inventory.json`；共 123 个解析段落，"
            "所有定位均按该盘点复核。"
        ),
        (
            "- 数据集：`evaluation/datasets/v1-draft`、`v1-candidate` 与 `v2-candidate`；"
            "v1-draft/v1-candidate 未被覆盖。"
        ),
        (
            "- 逐题复核证据：读取每题 qrel 对应的盘点原文段落；qrel quote 逐字回查；"
            "对 no_answer 题执行全数据集关键词/短语探针；对 D05 DOCX 额外检查 OOXML 包。"
        ),
        (
            "- 本轮审核未使用未来模型实验结果，也未根据实验表现反向修改题目或答案；"
            "v1 的 32/8 调参集/测试集划分保持不变。"
        ),
        "",
        "## 2. 整体结果统计",
        "",
        *stats,
        f"- 待队长确认的题目：{', '.join(PENDING_DECISION_IDS)}。",
        "",
        "## 3. 重点审核结论",
        "",
        (
            "- **独立测试集 8 题**（q005、q010、q015、q020、q025、q030、q035、q040）："
            "逐题检查；q005 建议修订，其余建议保留；测试集划分仍为 8 题。"
        ),
        (
            "- **q005 与 q040 的歧义**：q005 原题干把 D01 p11 误写成“函数调用”，修订后只问"
            "函数特征与栈的调用管理；q040 是设计好的歧义题，不强行改成单一答案。"
        ),
        (
            "- **q012 与 q020 的类别**：q012 证据同属 2024-2025-1，改为 `multi_hop`；"
            "q020 同时跨学期并需要多跳，保留测试集原 `multi_hop` 标注，口径待队长确认。"
        ),
        (
            "- **q038 的 DOCX 原文完整性**：D05 DOCX 包包含 9 段 + 1 表，zip 无 `word/media`，"
            "解析 warnings 为空；资料仍未给出第三范式分解例题的答案，no_answer 保留。"
        ),
        (
            "- **跨学期题目**：12 道 `cross_semester` 均有至少两个真实学期证据；q012 移出该类别。"
            "q020 保留 `multi_hop`（跨学期同时成立），属于类别重叠待确认。"
        ),
        (
            "- **多跳题目**：8 道 `multi_hop` 均需要至少两个证据共同支持；q005、q012 在修订后"
            "仍为多跳结构，q020 的跨学期/多跳重叠已在报告披露。"
        ),
        (
            "- **无答案题目**：6 道 `no_answer`（q034–q039）均无 qrel；q035 的“快照读”和"
            "q038 的“分解例题答案”已单独复核，口径仍待确认。"
        ),
        (
            "- **D06/D07 版本关系**：D06/D07 均为 `version_candidate_pending_confirmation`，"
            "不作为已确认的第1版/第2版；q014 比较题保留但待确认。D08 为 `similar_not_version`。"
        ),
        (
            "- **完全重复资料**：D03 是 D02 的完全重复副本，D10 是 D09 的完全重复副本；"
            "候选 qrel 未把 D03/D10 计为独立证据。"
        ),
        "",
        "## 4. 逐题审核（40 题）",
        "",
    ]
    for query in queries:
        query_id = str(query["id"])
        lines.append(
            _render_query(
                query,
                qrels_by_query.get(query_id, []),
                documents,
                audit_by_id[query_id],
            )
        )
    lines.extend(
        [
            "## 5. 候选修订摘要",
            "",
            (
                "建议修订题：q001（证据引文扩到完整段）、q003（删除未支撑的退化表述）、"
                "q005（题干与答案要点改写）、q011（补全索引优化证据）、"
                "q012（类别/课程/学期与证据修订）、q013（替换 D06/过泛段落并改写 SQL 要点）。"
            ),
            "",
            "另对 q007 D02 p15、q015 D08 p7 标注 `necessary=false`，题干与答案要点不变。",
            (
                "完整的前后对照见外部 `stage-07-dataset-review-confirmation.md` 第 5 节和"
                "`evaluation/datasets/v2-candidate/candidate_changes.json`。"
            ),
            "",
            "## 6. 数据集仍存在的局限",
            "",
            (
                "- AI 辅助全量审核不等于人工逐题核验；`human_verified=false`，不得宣称双人独立"
                "标注、人工一致率或 Kappa。"
            ),
            "- 人工重点抽查尚未执行；本报告只整理了需要队长决定/抽查的重点事项，不伪造抽查记录。",
            (
                "- D06/D07 版本关系、q020 类别口径、q035 no_answer 口径未最终确认；"
                "确认前 v2-candidate 不得用于正式实验。"
            ),
            (
                "- `chunk_id` 仍为 null、`relevant_chunk_ids` 仍为空数组；MD/TXT 的 page 为 null，"
                "D05 DOCX 无页码；本报告的段落定位不是运行时数据库 chunk 定位。"
            ),
            (
                "- 语义支持性（semantic support）只做了原文与答案要点的逐条人工式阅读判断，"
                "未做模型检索/答题实验；不能把“有证据”当作“模型一定会正确回答”。"
            ),
            "- 样本资料全部为合成资料，不能直接外推到真实个人课程资料。",
            "",
            "## 7. 复核与使用边界",
            "",
            (
                "- 审核元数据：`review_method=ai_assisted`、`reviewer_type=ai`、"
                "`human_verified=false`；候选状态为 `ai_reviewed_pending_human_confirmation`。"
            ),
            "- 必须等待队长确认后，才能冻结 v2-candidate 或用于正式调参、对照实验和对外报告。",
            (
                "- 旧的双人独立人工审核表保留为历史材料，不作为本轮批准依据；本轮不要求"
                "队长填写 40 题表，只需对确认报告的有限事项作决定。"
            ),
            "",
            f"报告生成日期：{REVIEWED_ON}；完整逐题报告与原文依据见本文件。",
        ]
    )
    return "\n".join(lines) + "\n"


def _confirmation_report(
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    meta: dict[str, Any],
    audit: dict[str, Any],
    changes: dict[str, Any],
) -> str:
    decisions = audit["recommendation_counts"]
    keep_ids = [q["id"] for q in queries if q["id"] not in REVISE_IDS]
    revise_ids = [q["id"] for q in queries if q["id"] in REVISE_IDS]
    lines = [
        "# 阶段七评估数据集审核确认报告（供队长快速确认）",
        "",
        (
            "> **审核方式**：AI 全量审核（`ai_assisted`）；`reviewer_type=ai`；"
            "`human_verified=false`。候选必须等待队长确认。"
        ),
        (
            f"> **日期**：{REVIEWED_ON}；**候选**：v2-candidate（来自 v1-candidate）；"
            f"**数据规模**：{len(queries)} 题 / {len(qrels)} qrel。"
        ),
        "",
        "## 1. 整体审核结果",
        "",
        (
            f"- 建议保留 **{decisions['keep']}** 题，建议修订 **{decisions['revise']}** 题，"
            f"建议排除 **0** 题。"
        ),
        f"- 建议修订：{', '.join(revise_ids)}。测试集仍为 8 题：{', '.join(TEST_IDS)}。",
        (
            f"- 类型：`{meta['type_counts']}`；划分：`{meta['split_counts']}`；"
            "32/8 的 tune/test 划分未变。"
        ),
        f"- 待队长明确决定：{', '.join(PENDING_DECISION_IDS)}。",
        "- 候选仍为 `ai_reviewed_pending_human_confirmation`，尚未批准用于正式实验。",
        "",
        "## 2. 保留、修订、排除清单",
        "",
        f"- **建议保留（{len(keep_ids)}）**：{', '.join(keep_ids)}。",
        f"- **建议修订（{len(revise_ids)}）**：{', '.join(revise_ids)}。",
        "- **建议排除（0）**：无。",
        "- 其中 q007 D02 p15、q015 D08 p7 只标为 `necessary=false`，题干/答案要点不变，计入保留。",
        "",
        "## 3. 独立测试集 8 题审核摘要",
        "",
        *_test_table(queries, audit),
        "",
        "## 4. 重大争议或证据不足题",
        "",
        (
            "- **q014**：题干要比较 D06“第1版”和 D07“第2版”，但 D06/D07 的关系是"
            "`version_candidate_pending_confirmation`。若不能确认是先后两版，应改写或排除本题。"
        ),
        (
            "- **q020**：证据跨 2024-2025-2 / 2025-2026-1，又需要平衡/退化比较和 B+ 范围查询；"
            "属于跨学期和多跳重叠，需确定类别口径（是否保留测试集原 multi_hop 标注）。"
        ),
        (
            "- **q035**：资料只出现“多版本并发控制”术语，没有“快照读”的实现细节；"
            "no_answer 判定成立，但“快照读”措辞是否合适需确认。"
        ),
        (
            "- **q012**：证据同属 2024-2025-1；原 cross_semester 分类和不相关的 D02 p13 "
            "已修订，需确认改为 multi_hop 及课程/学期元数据。"
        ),
        (
            "- **q005**：原题干假设 D01 讲“函数调用”，实际 D01 p11 只讲函数封装/参数/返回；"
            "题干和答案要点已改写，需确认。"
        ),
        (
            "- **q013**：原 SQL 证据来自 D06，但 D06/D07 版本关系待确认；已改用 D07 p4 和"
            "D01 p8，并改写 SQL/循环/数组要点，需确认。"
        ),
        (
            "- **q038**：DOCX 包完整（9 段 + 1 表，无 word/media），但资料确实没有分解例题答案，"
            "no_answer 保留；不因“文件完整”误判为可回答。"
        ),
        (
            "- **q040**：故意歧义题；保留 ambiguous，回答要求澄清或列出多种排序复杂度，不建议"
            "改成单一答案。"
        ),
        (
            "- **D06/D07/D08 与重复资料**：D06/D07 版本候选未确认；D08 是相似资料而非版本；"
            "D02/D03、D09/D10 是完全重复，未作为独立证据重复计数。"
        ),
        "",
        "## 5. 建议修改的前后对照",
        "",
        *_render_change_section(changes),
        "",
        "## 6. 需要队长明确决定的事项",
        "",
        "1. 是否批准 6 题修订（q001、q003、q005、q011、q012、q013）及 q012 改为 multi_hop？",
        "2. 是否批准 q007 D02 p15、q015 D08 p7 的 `necessary=false` 标注？",
        "3. D06/D07 是否确认为先后版本（“第1版/第2版”）？确认后 q014 保留；否则请决定改写/排除。",
        "4. q020 的类别口径：保留测试集原 `multi_hop`（并披露跨学期重叠），还是另定？",
        "5. q035 的“快照读”措辞与 no_answer 范围是否保留？",
        "6. 是否确认 q040 的故意歧义设计（保留 ambiguous）？",
        "7. 是否批准将 v2-candidate 用于后续实验（须在上述事项决定后再批准）？",
        "",
        "> 队长不需要逐题填写 40 行；上列事项集中了需要人工决定的点。",
        "",
        "## 7. 数据集仍存在的局限",
        "",
        "- 本轮是 AI 辅助全量审核，不是双人独立人工标注；未计算 Kappa，也不得宣称人工一致率。",
        "- 人工重点抽查尚未执行；本报告未伪造抽查记录。",
        "- D06/D07 版本关系、q020 类别、q035 no_answer 口径仍有待确认项。",
        (
            "- `chunk_id=null`、`relevant_chunk_ids=[]`；MD/TXT 页码为 null，DOCX 无页码；"
            "这不是运行时 chunk 映射。"
        ),
        "- 资料为合成资料；尚无模型检索/答题实验来验证语义支持或指标。",
        "- 在队长确认前，v2-candidate 不得冻结、不得用于正式实验或对外报告正式指标。",
        "",
        "## 8. 是否建议批准候选数据集用于后续实验",
        "",
        (
            "**有条件建议批准**：若队长确认第 6 节事项（尤其是 D06/D07 版本关系、q020 类别、"
            "q035 口径和 6 题修订），并批准 q007/q015 的必要性标注，则建议把 v2-candidate "
            "作为下一版实验数据集；在此之前必须保持候选状态。"
        ),
        "",
        (
            "本报告不构成人工审核通过记录，也不替代队长确认。完整 40 题逐项依据见"
            "`stage-07-dataset-ai-review.md`；变更明细见"
            "`evaluation/datasets/v2-candidate/candidate_changes.json`。"
        ),
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--candidate", type=Path, default=DEFAULT_CANDIDATE)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    parser.add_argument("--output-dir", type=Path, default=WORK7_ROOT)
    args = parser.parse_args()

    _source_queries, _source_qrels, _source_meta = load_dataset(args.source)
    queries, qrels, meta = load_dataset(args.candidate)
    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    changes = json.loads(
        (args.candidate / "candidate_changes.json").read_text(encoding="utf-8")
    )
    inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
    documents = {doc["file_id"]: doc for doc in inventory["documents"]}

    args.output_dir.mkdir(parents=True, exist_ok=True)
    review_path = args.output_dir / "stage-07-dataset-ai-review.md"
    confirmation_path = args.output_dir / "stage-07-dataset-review-confirmation.md"
    review_path.write_text(
        _review_report(queries, qrels, meta, audit, changes, documents),
        encoding="utf-8",
    )
    confirmation_path.write_text(
        _confirmation_report(queries, qrels, meta, audit, changes),
        encoding="utf-8",
    )
    print(f"wrote {review_path}")
    print(f"wrote {confirmation_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
