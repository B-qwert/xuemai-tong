# 需求变更记录 RCR-001：FR-KGP-01 验收方法正式变更为 AI 辅助评审

| 项目 | 内容 |
| --- | --- |
| 变更编号 | RCR-001 |
| 需求编号 | FR-KGP-01（对应验收项 AC-601） |
| 变更类型 | 验收方法变更（不改变功能范围、样本量 20、阈值 ≥60%） |
| 提出/批准依据 | 阶段九 R10 项目总协调正式决策 A（2026-12-31，Asia/Shanghai） |
| 生效状态 | **正式批准并生效**（仅限 FR-KGP-01 验收口径；不等于独立验收结论） |
| 历史版本保留 | 是。原“人工判断”要求保留于 Git 提交 `4cce0885dd49eaa232814b120f2c4b4a6c379e36`（M18 原始提交）及冻结的 Stage 08 Binding 副本；原文档未被覆盖删除 |
| 评审数据保护 | R7 冻结的 20 条样本与原始评审响应保持只读，未修改、未重抽样、未重跑 |
| 披露边界 | `AI_REVIEW != HUMAN_REVIEW`；`human_verified=false`；AI 评审覆盖比例 **不是** 客观准确率；不宣称真人/专家评审已发生 |

## 1. 变更前（原始需求，历史版本）

来源：`xuemai-tong-stage08-integration/docs/architecture/01-requirements.md` 第 196 行（Git `4cce088`，M18 原始提交）与 `docs/planning/acceptance-criteria.md` 第 105 行：

- FR-KGP-01 原文：`对样例集抽取概念数 > 0，抽样 20 个概念人工判断相关性 ≥ 60%`
- AC-601 原文：`从 10 份文档抽取 ≥ 30 个概念，人工抽查准确率 ≥ 60%（目标，待实测）`

原要求中的“人工判断/人工抽查准确率”字面门槛**从未由真人执行**，本变更记录不对其做任何事后追认。

## 2. 变更过程（R7 中期口径 → R10 正式变更）

1. **R7（D3，2026-12-31）**：项目协调记录 D3 提出以 AI 辅助独立交叉评审替代人工评审方法，并在 R7 交付中完成 20 条样本的双轮独立评审与第三上下文仲裁（见 `stage-09-final-acceptance-work/round-07-coordination-repairs/reports/06-fr-kgp-01-ai-review-report.md`）。R7 文档将其记为“R7 D3 验收方法变更”，但当时尚未经过正式需求变更受理。
2. **R10（决策 A，2026-12-31）**：项目总协调正式作出决策 A，接受 AI 辅助评审作为 FR-KGP-01 正式验收方法，授权更新需求文档、验收标准、需求追踪矩阵及本变更记录，同时要求保留 R7 证据、保留双轮/仲裁/一致率统计、明确披露局限、保留 `human_verified=false`、不得称真人/专家评审、不得把 AI covered share 写成客观准确率、不得删除原人工评审要求的历史版本、不得修改原始评审数据。

## 3. 变更后（正式验收口径）

FR-KGP-01 的正式验收方法自 RCR-001 起为 **AI 辅助评审**，具体口径：

1. 对样例集抽取概念数 > 0；冻结 20 条 `document×concept` 样本（评审前冻结样本与 SHA256），按批准 rubric 判断相关性 ≥ 60%（≥12/20，不确定/未解析按不相关保守计）。
2. 采用双轮独立评审（每条样本独立无状态上下文）+ 分歧项第三上下文仲裁 + 一致率统计；评审只使用本地小模型，零付费。
3. 结果必须同时标注：`review_method=ai_assisted`、`reviewer_type=ai`、`human_verified=false`、`AI_REVIEW != HUMAN_REVIEW`。
4. “AI 评审覆盖/相关比例”（本次 R7 为 20/20）仅表示在该 AI 方法与 rubric 下的判定覆盖情况，**不得表述为客观准确率**，也不得表述为真人或专家评审结论。
5. 功能实现质量、配额、来源与幂等仍按既有 FR-KGP-01 功能测试与 R7 报告 06 验收；R10 不重新执行或修改 R7 原始评审数据。

## 4. 变更前后追踪关系

| 追踪维度 | 变更前（原始 M18） | R7 中期记录 | R10 正式变更后 |
| --- | --- | --- | --- |
| 需求文档 | `01-requirements.md` L196：“抽样 20 个概念人工判断相关性 ≥ 60%” | 在该行追加“R7 D3 验收方法变更”说明 | 该行标注“R10 正式需求变更 RCR-001（决策 A）”，保留变更过程与披露 |
| 验收标准 | `acceptance-criteria.md` AC-601：“人工抽查准确率 ≥ 60%（目标，待实测）” | AC-601 写入 AI 辅助独立交叉评审与 `human_verified=false` | AC-601 标注 RCR-001 正式生效与强制披露 |
| 验收方法/测试设计 | 人工抽查 | 双轮独立 AI 评审 + 第三上下文仲裁（本地模型，零付费） | 继续沿用 R7 方法（不重跑、不改数据） |
| 验收证据 | 无人工评审证据 | `reports/06-fr-kgp-01-ai-review-report.md`、`evidence/r7-kgp01-ai-samples.json`（SHA256 `4e3ec014...`）、`evidence/ai-review/` | 保留 R7 证据只读引用；R10 报告 01 复核并汇总披露 |
| 需求追踪矩阵 | 原映射表 FR-KGP-01 指向人工判断 | §8 增量行记录 R7 D3 方法变更 | 新增 §9 正式变更追踪（本 RCR-001） |
| 设计文档验收条款 | 06 §15.2 第 6 条（无方法变更引用） | 追加“D3 批准的 AI 辅助交叉评审”说明 | 追加 RCR-001 正式变更引用与局限披露 |
| 测试规范 | 11 §15 第 2 条（无） | 追加“按 D3 做 AI 辅助两独立评分+第三仲裁” | 追加 RCR-001 正式变更引用 |
| 状态口径 | 未执行（人工门槛未达成） | `PARTIALLY_VERIFIED`（方法未经正式变更） | 按正式变更后口径 **满足**（仅验收方法维度）；人工评审仍未执行且不再作为 FR-KGP-01 的验收门槛 |

## 5. 强制披露与局限（必须与结果一并阅读）

- 评审模型为本地 Ollama 小模型：A=`qwen3:1.7b`，B=`deepseek-r1:1.5b`，仲裁 C 与 B 同模型不同上下文；**不是人类专家**，同环境/同提示风格可能导致错误相关，仲裁不是跨模型族或真人裁决。
- `human_verified=false`：没有任何真人复核或签署。
- AI 评审结果为“该 rubric 下 20 条样本最终相关 20/20、两轮一致 18/20（90.0%）、分歧 2 项、仲裁 2 项”；**该覆盖比例不是客观准确率**，不能外推到全部概念或真实课程资料。
- 样本为 20 条合成公开资料 `document×concept` 对，存在样本选择与提示词敏感性局限；R7 报告 06 保留了分歧理由（“范式”“事务”在“概念级相关性 vs 引文完整性”上的解释差异）。
- 本变更仅变更 FR-KGP-01 的验收方法口径，不改变实现、不关闭其他 P0/P1、不代表阶段九或产品最终验收通过。

## 6. 参考证据（只读，未修改）

- R7 AI 评审报告：`round-07-coordination-repairs/reports/06-fr-kgp-01-ai-review-report.md`
- R7 冻结样本：`round-07-coordination-repairs/evidence/r7-kgp01-ai-samples.json`（SHA256 `4e3ec0141762177f29bb3528a67b57bef0e0c7ff744893ed4685af1255029d54`）
- R7 评审最终 JSON：`round-07-coordination-repairs/evidence/ai-review/r7-ai-review-final.json`（SHA256 `e12aac0b570301a65459cb36caf733979579f9ec1ae0525c79c990d59f8921ce`）
- R9 复核：`round-09-final-acceptance-preparation/reports/02-fr-kgp-01-ai-review-decision.md`
- R10 正式变更报告：`round-10-authorized-verification/reports/01-fr-kgp-01-requirement-change-report.md`
