# v2-candidate — AI 辅助审核候选评估数据集

> **不是正式版本，不是 final，不是人工审核通过。**
> 本目录从 `v1-candidate` 派生，完成 AI 辅助的全量逐题审核建议；尚未经过真实人员逐题核验。
> `human_verified=false`。在队长明确确认前，不得冻结为正式数据集，也不得用于正式调参、
> 对照实验或对外报告中的正式指标。

## 来源与状态

- 来源：`datasets/v1-candidate`，版本 `v1-candidate`。
- `review_method`: `ai_assisted`
- `reviewer_type`: `ai`
- `human_verified`: `false`
- 状态：`ai_reviewed_pending_human_confirmation`
- 题目数：40；qrel 数：71。
- 划分：tune 32 / test 8（与 v1 相同）。
- 类型计数：`{'ambiguous': 1, 'cross_semester': 12, 'multi_hop': 8, 'no_answer': 6, 'single_hop': 13}`。
- 审核建议：保留 34、修订 6、排除 0。
- 待队长明确决定：q014（D06/D07 版本关系）、q020（类别口径）、q035（no_answer 口径）。

## 与 v1-candidate 的差异

- 修订题目：q001, q003, q005, q011, q012, q013。
- 变更题目总数（含非必要证据标注）：8。
- q012 的分类由 cross_semester 改为 multi_hop；课程/学期同步为程序设计基础 / 2024-2025-1；
  删除无关的 D02 p13，扩展 D01 p12 与 D09 p4 引文，重写第二条答案要点。
- q005 的题干改为函数特点与栈的调用管理，答案要点补充函数封装/参数/返回结果。
- q013 用 D01 p8 替换 p7、用 D07 p4 替换 D06 p4，并重写 SQL 子句答案要点。
- q001 的题干改为询问第3章内部排序、答案补充六种排序清单，并把 D02 p12 引文扩到完整段；
  q003 删除未支持的“退化时 O(n)”；q011 扩展 D07 p15 并新增 D07 p17；详见
  `candidate_changes.json`。
- 所有 query 与 qrel 增加 review 元数据；qrel 增加 necessary/page/section/course/semester/
  version 元数据；`expected_evidence` 由盘点中的原文段落重建。
- q007 D02 p15、q015 D08 p7 标为 `necessary=false`，题干与答案要点不变。

## 文件

- `queries.jsonl` / `qrels.jsonl`：候选数据。
- `META.json`：版本、来源、状态、计数、审核方式。
- `candidate_changes.json`：逐题前后对照与变更原因。
- `README.md`：本文件。

## 限制与使用边界

- 审核方式为 AI 辅助审核；不存在人工逐题核验记录，不计算 Cohen's Kappa，也不得宣称
  “双人独立人工标注”或“人工审核通过”。
- DOCX 的完整性已通过 zip 包检查（D05 为 9 段 + 1 表，无 word/media）；但这不等于人工审阅。
- D06/D07 的版本关系、D02/D03 与 D09/D10 的完全重复关系已记录在盘点/报告中；
  未确认的版本关系不用于 D06→D07 改进结论。
- `chunk_id` 仍为 null，`relevant_chunk_ids` 仍为空数组；这不是运行时数据库 chunk。
- 候选数据集必须等待队长确认后才能冻结。实验结果与结论必须说明数据集仍待批准。
