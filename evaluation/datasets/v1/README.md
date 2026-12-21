# evaluation/datasets/v1 — 解析模块评估问题样例（草案）

> **状态：草案（draft）**，尚未完成双人独立标注与一致性核验，**不得**作为正式实验数据集使用。
> 按 `docs/architecture/11-testing-evaluation.md` §10.0.3，正式实验必须在标注冻结后启动。

## 1. 生成方式

- 脚本：`evaluation/scripts/build_parser_eval_dataset.py`
- 数据来源：`sample-data/public/` 下的合成样例资料（D01–D10，见 `sample-data/README.md` §7.1）
- 运行方式（仓库根目录）：

  ```powershell
  cd backend
  uv run python ..\evaluation\scripts\build_parser_eval_dataset.py
  ```

脚本会重新解析全部样例文件，按"段落原文包含预期引文"定位 `para_index` / `page` / `section`，若引文在样例中找不到会直接报错，从而保证每条证据都与样例文本一致。

## 2. 文件

| 文件 | 内容 |
| --- | --- |
| `queries.jsonl` | 40 条查询草案：`id` / `query` / `type` / `split` / `course` / `semester` / `expected_concepts` / `expected_answer_points` / `expected_evidence` / `notes` / `status` |
| `qrels.jsonl` | 62 行段落级证据：`query_id` / `doc_id` / `file_name` / `para_index` / `grade`(2/1) / `evidence_quote` / `chunk_id`(待回填) / `status` |
| `META.json` | 版本、日期、创建者、规模统计、划分、状态与待办说明 |

## 3. 规模统计（由脚本实际生成）

| 类型 | 数量 |
| --- | --- |
| cross_semester（跨学期） | 13 |
| multi_hop（多跳） | 7 |
| single_hop（单跳） | 13 |
| no_answer（无答案） | 6 |
| ambiguous（歧义） | 1 |
| **合计** | **40** |

- 无答案占比：6/40 = 15.0%（要求 ≥ 15%）
- 跨学期占比：13/40 = 32.5%（要求 ≥ 30%）
- 划分：`tune` 32 条、`test` 8 条（规则：编号为 5 的倍数为 test，20%）

## 4. 与正式评估集的差距（待办）

1. **双人独立标注**（队员 B 与另一人）：按 `evaluation/README.md` §3 三级相关性打分，汇总待队长仲裁，计算 Cohen's Kappa，目标 ≥ 0.7（架构文档 §10.0.3 为 ≥ 0.6，按更严格文档执行）。
2. **chunk_id 回填**：目前 `relevant_chunk_ids` 为空、`qrels.chunk_id` 为 `null`；需在正式入库/切分完成后，按"chunk 覆盖目标段落 ≥ 50% 字符"映射回填子块 ID。
3. **冻结**：标注完成并复核后由队长将 `META.json` 的 `status` 改为 `frozen`、版本改为 `v1`。
4. **不包含**任何检索/引用/智能体实验结果——本阶段不做真实 RAG 对比，`evaluation/results/stage05-*` 文件未改动。

## 5. 证据字段说明

| 字段 | 说明 |
| --- | --- |
| `doc_id` | 样例文档编号 D01–D10（见 `sample-data/README.md` §7.1） |
| `file_name` | 样例文件名（不含路径） |
| `para_index` | 解析后的段落序号（0 起，清洗前解析结果） |
| `page` | PDF 为 1 基页码；DOCX/MD/TXT 为 `null`（不伪造页码） |
| `section` | 解析得到的章节路径（如 `第3章 函数与算法初步`） |
| `quote` / `evidence_quote` | 证据原文片段，已由脚本校验存在于样例段落中 |
| `grade` | 2 = 高度相关（直接回答）；1 = 部分相关（背景/上下文） |

## 6. 相关文档

- [evaluation/README.md](../../README.md)
- [sample-data/README.md](../../../sample-data/README.md)
- [11 测试与评估设计](../../../docs/architecture/11-testing-evaluation.md) §10
