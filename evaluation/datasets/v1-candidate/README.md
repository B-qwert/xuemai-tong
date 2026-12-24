# v1-candidate — 待人工审核的候选评估数据集

> **不是正式版本，不是 final。** 本目录从 `datasets/v1`（`v1-draft`）派生，只做 AI 建议的证据修订，等待成员 B 与队长逐题人工确认。确认前不得用于正式实验、调参或对外报告中的正式指标。

## 来源与规模

- 来源：`datasets/v1`，版本 `v1-draft`。
- 题目数：40（未改问题文本、未改 type、未改 split）。
- 证据数：71（v1 为 62）。
- 变更题目：14 题（q004、q006、q008、q009、q010、q013、q014、q015、q017、q019、q021、q028、q033、q040）。
- 调参集 32、测试集 8，与 v1 完全一致。

## 变更类型

1. 补齐答案要点所需证据（如 q006、q009、q013、q021）。
2. 将同段落/同表格的重复片段合并为一条完整证据（q017、q019、q033）。
3. 将只引半句的 quote 扩为解析器实际段落的完整文本（q008、q010、q014、q015、q028）。
4. 只同步两处答案要点（q006、q009），其余答案要点不变。

## 文件

- `queries.jsonl` / `qrels.jsonl`：候选数据。
- `META.json`：版本、来源、状态、qrel 数量、变更文件指向。
- `candidate_changes.json`：逐题变更原因、优先级、前后 qrel 数量。
- `README.md`：本文件。

## 人工审核要求

- 逐题阅读 `evaluation/audit/stage07-manual-review.md` 与 `evaluation/audit/stage07-query-audit.csv`。
- 重点确认：证据是否真的支持答案要点、合并后的表格证据是否完整、q006/q009 的答案要点修订是否被接受。
- 未解决的类别问题（q012、q020 等）不在本候选版中擅自修改，仍需队长确认。
- 审核通过后才能另行生成 `v2` 或 `final`；不要覆盖 `v1`。

## 重新生成

```powershell
cd backend
uv run python ../evaluation/scripts/build_candidate_dataset.py
uv run python ../evaluation/scripts/audit_dataset.py --dataset-dir ../evaluation/datasets/v1-candidate --prefix stage07-candidate-query-audit
uv run python ../evaluation/scripts/map_evidence.py --dataset-dir ../evaluation/datasets/v1-candidate --prefix stage07-v1-candidate
```

映射输出仍只是阶段六参考分块（`verification_scope=stage6_reference`），不是队长运行时数据库 chunk，也不是真实检索实验结果。
