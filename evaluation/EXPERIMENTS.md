# 阶段七对照实验协议（第二轮冻结稿；2026-12-22 数据集审核方式修订）

> **冻结日期：2026-12-22**。本文件冻结 **3 组 P0 实验 + 1 组 P1 实验** 的研究问题、对照关系、参数口径、输入输出和统计方法；2026-12-22 仅补充数据集审核方式调整说明，不改变实验对照关系。
> **当前状态：全部 `not_executed`**。没有运行任何真实向量检索、真实 LLM、Agent 或付费 API 实验；`evaluation/reports/` 中的空运行记录只是 `not_executed` 记录，不是实验结果。
> 后端 HTTP 接口、部署路径和结果导出字段尚未最终定稿；在队长提供最终接口文件和运行时 chunk 导出前，不能猜测字段或执行真实实验。评估命令本身可直接使用，见 `stage-07-experiment-runbook.md`（仓库外）。

## 0. 共同约束

1. **数据集**：当前审核候选为 `v2-candidate`（40 题、调参 32 / 测试 8，测试集跨学期题 2 题），状态为 `ai_reviewed_pending_human_confirmation`，必须经队长确认并冻结后才能用于正式实验；`v1-draft`/`v1-candidate` 仅保留追溯，不自动作为正式实验集。测试集不用于调参；所有结果必须同时报告真实样本量。全量 40 题可作描述性分析，但不得与独立测试集结果混写。
2. **运行时映射**：只接受 `stage07-runtime-chunk-map-v3`（字段见 `RUNTIME_MAPPING_CONTRACT.md`），必须显式声明 `provenance`。必须保留完整 `version_id`、`chunk_id`，不使用截断 UUID、前缀匹配或模糊相似度。阶段六参考映射 `stage6_reference` 只能验证算法，不能作为正式实验证据。
3. **结果来源**：外部结果通过 `--provenance` 显式声明。所有真实系统导出的结果声明 `real_retrieval`；`synthetic_fixture` 仅用于测试工具；`not_executed` 不得写成结果。
4. **统一口径**：同一实验内各系统使用相同问题集、资料范围、TopK、参数、证据映射和指标定义；不得根据结果修改测试题、split 或阈值。
5. **无答案题**：不进入 Hit/Recall/Precision/MRR/nDCG 分母，单独统计正确拒答率。`v2-candidate` 每道可回答题均有 `necessary` 标注；历史 `v1-draft` 的 `necessary` 为空，必要证据覆盖率应返回 `null`，不得把 grade 1/2 全当必要证据。
6. **引用与正确性**：引用合法率只检查引用 ID/结构合法，不等于事实正确率。实验二答案要点覆盖与实验三时间线/前置关系判断必须由真实人员完成，不能由 AI 审核替代；数据集本身的审核已按队长指令改为 AI 辅助全量审核 + 人工重点抽查。
7. **边界**：本轮不调用真实模型、不安装 Ollama/MSVC、不升级依赖、不修改锁文件；正式实验需队长另行批准和真实运行时映射。Git 交付以本轮授权范围为准。

## 1. 共同参数配置（实验一至三）

| 参数 | 冻结值 | 说明 |
| --- | --- | --- |
| 数据集版本 | 队长确认并冻结的版本 | 当前审核候选 `v2-candidate`，待确认；40 题，32/8 |
| 文档范围 | 清单中的 10 份文件 | 重复文件按 `file_id` 保留，不当作独立证据 |
| 报告 TopK | `k=10` | 三系统一致；所有 @K 指标均按 K=10 |
| 检索块类型 | `child` | 文档级结果与分块级指标分开报告 |
| 检索版本条件 | `status='ready'` | 遵循 INV-3；实验前确认实际版本 |
| 用户过滤 | 默认本地用户 | 不把客户端传入 `user_id` 当身份 |
| Embedding | `qwen3-embedding:0.6b` | 通过既定 `EmbeddingProvider`/Ollama；维度以真实返回为准，不硬编码 1024 |
| 向量相似度 | cosine | 与生产向量索引一致，实验前记录实际实现 |
| BM25 分词 | `jieba` | 与项目既定检索方案一致；记录实际参数 |
| RRF | `rrf_k=60` | 仅排序融合分数，**不是概率/置信度**，不展示为百分比 |
| Hybrid 候选深度 | 每路 `candidate_k=20`，融合后报告 Top10 | 若最终接口不支持，须先由队长确认并记录，不得事后挑最佳配置 |
| 检索结果文件 | `stage07-retrieval-result-v1` JSONL/JSON | 字段见 `RUNTIME_MAPPING_CONTRACT.md` §3.2 |

## 2. 实验一（P0）：Vector、BM25、Hybrid(RRF) 对照

**研究问题**：在相同资料、问题、证据和 TopK 下，Vector、BM25 与 Vector+BM25+RRF 的检索质量、覆盖、延迟和失败情况分别是什么？**不预先假定混合检索或任一单路一定更好。**

- **系统**：`vector`、`bm25`、`vector_bm25_rrf`。
- **控制变量**：语料版本、问题集、qrels、TopK=10、child 块、版本条件、用户过滤、评估脚本。
- **自变量**：检索系统/融合策略。
- **输入**：三个系统各自导出的逐题检索结果文件；字段须符合结果 schema。
- **输出指标**：文档级/分块级 Hit@K、Recall@K、Precision@K、MRR@K、nDCG@K；重复召回、非法 ID、空结果、失败/未执行/缺失数量；平均/P95 延迟；跨学期学期覆盖率；必要证据覆盖率为 `null` 时如实显示。
- **统计报告**：`overall`、`by_type`、`by_split`；测试集 8 题单独列表并报告样本量，不能只报总体。全量 40 题为描述性分析。
- **执行命令（评估工具本身）**：

```powershell
cd backend
uv run python ../evaluation/scripts/evaluate_retrieval.py `
  --results ../evaluation/reports/stage07-exp1-vector-results.jsonl `
  --provenance real_retrieval --k 10 `
  --prefix stage07-exp1-vector --model "qwen3-embedding:0.6b" `
  --params '{"system":"vector","top_k":10,"chunk_type":"child","similarity":"cosine"}'
```

BM25 与 Hybrid 分别替换 `--prefix`、`--model`、`--params` 后重复；`bm25` 的 `--model` 填实际 BM25 配置标识，Hybrid 在 `--params` 写明 `rrf_k=60,candidate_k=20`。三份结果必须使用同一 `--dataset-dir`、`--docs-manifest` 和 K。

**当前状态**：`not_executed`；结果导出接口等待队长最终接口文件。

## 3. 实验二（P0）：普通 RAG 与 Agent RAG 对照

**研究问题**：在相同模型、资料范围、问题、回答要求和预算下，固定流程普通 RAG 与具有动态工具调用的 Agent RAG 在人工答案要点覆盖、引用合法性、拒答、延迟、调用次数、Token 和费用上有什么区别？**不预设 Agent 一定更好。**

- **系统**：`fixed_rag`、`agent_rag`。
- **冻结参数**：模型 `deepseek-flash`；thinking 默认关闭（`DEEPSEEK_THINKING_ENABLED=false`）；`temperature=0.0`（接口不支持时必须先确认并记录，不临时改协议）；TopK=10；普通 RAG 固定检索流程，Agent 使用本项目已授权工具；预算 `max_llm_calls=3`、`max_tools=6`、`max_retries=1`、`timeout_seconds=90`；相同系统提示、资料分隔和禁止执行文档指令的约束。
- **输入**：每个系统一份回答结果 JSONL/JSON（`answer`、`citations`、`refused`、可选的检索排名、延迟、LLM/工具调用、Token、费用、状态）；以及独立人工答案要点审核文件。
- **人工要点审核**：先用固定标准答案要点，在查看系统输出前锁定；`status` 只能是 `covered` / `partial` / `missing` / `wrong`，审核人必须填入真实姓名；不得由脚本模拟，不伪造 Cohen's Kappa。
- **输出指标**：人工答案要点覆盖率；引用合法率（仅为结构/来源合法性）；无答案正确拒答率；跨学期证据覆盖；平均/P95 延迟；LLM/工具调用次数；Token；实际费用；失败/截断数。
- **执行命令**：

```powershell
cd backend
uv run python ../evaluation/scripts/evaluate_answers.py `
  --results ../evaluation/reports/stage07-exp2-fixed-results.jsonl `
  --provenance real_retrieval `
  --judgments ../evaluation/reports/stage07-exp2-fixed-answer-judgments.jsonl `
  --prefix stage07-exp2-fixed --k 10 --model "deepseek-flash" `
  --params '{"system":"fixed_rag","thinking":false,"temperature":0.0,"top_k":10,"max_llm_calls":3,"max_tools":6,"max_retries":1,"timeout_seconds":90}'
```

Agent 组替换 prefix、结果、judgments 和 system 参数后重复。真实 LLM/Agent 运行需另行批准，本轮不执行。

## 4. 实验三（P0）：普通知识检索与跨学期知识追溯对照

**研究问题**：在官方 `type == cross_semester` 子集（当前 `v2-candidate`：12 题，调参 10 / 测试 2；`v1-draft` 为 13 题，供追溯）上，普通检索与跨学期证据组织/追溯系统在真实学期覆盖、时间线和前置关系上有什么区别？**不预设追溯系统优越。**

- **系统**：`plain_retrieval`、`cross_semester_trace`。
- **子集**：以队长确认冻结的数据集为准；当前 `v2-candidate` 的 `type == cross_semester` 为 12 题，其中测试集 2 题（q005、q010）。q012 经审核由 `cross_semester` 改为 `multi_hop`；q013 修订后证据覆盖 2024-2025-1 与 2025-2026-1，原先“只有单学期证据”的问题已处理。q014 的 D06/D07 版本关系仍待确认；不因结果删除题目，报告同时列出真实证据学期覆盖。
- **控制变量**：模型、资料范围、TopK、回答要求、预算与证据映射；普通检索与追溯使用同一问题子集。
- **输入**：两个系统的检索结果（同实验一 schema），以及非强制的时间线/前置关系人工审核文件。模型自述不能当作证据。
- **自动指标**：`cross_semester_all_required_rate`、`cross_semester_mean_semester_coverage`、Recall/MRR、必要证据覆盖率等。
- **人工审核**：逐题记录 `timeline_correct`、`false_prerequisite_claim`、`course_located`、`evidence_supported`、审核人和备注；前置关系只能依据检索到的真实证据。
- **执行命令**：与实验一相同，分别以两个 prefix 运行 `evaluate_retrieval.py`；在 Markdown/CSV 中查看 `type:cross_semester` 和 `split:test` 组。当前工具没有单独的 `--subset` 参数，不能把其他组的总体值混入该子集（当前候选为 12 题）。
- **统计报告**：报告该子集及测试 2 题的样本量；若另做排除 q013 的敏感性统计，必须标记为事后敏感性分析，不得替代主分析。

**当前状态**：`not_executed`。

## 5. 实验四（P1，时间不足可不执行）：固定分块与父子分块

- **系统**：`fixed_chunk_baseline`、`parent_child_production`。
- **性质**：P1；只有前三组 P0 协议与结果流程完成后才开展，本轮不要求执行。
- **已有准备**：`evaluation/xuemai_eval/baselines.py` 提供评估专用 `fixed_chunks_from_document` 和 `rrf_fuse` 参考函数并通过单测；它们带 `eval_only` 标记，不使用生产 chunk 前缀，不代表真实索引结果。
- **要求**：不得修改生产分块算法；固定基线与父子分块使用相同资料、问题、TopK、Embedding、参数；换分块必须重新生成完整运行时映射，不能复用旧 `chunk_id`。
- **状态**：协议已准备；未执行真实实验，不能宣称任一分块方式优越。

## 6. 结果文件与禁止事项

- 每次运行保留原始结果文件；`run-info` 记录应包含 `provenance`、数据集版本、模型、参数、Git SHA、时间、结果文件 SHA256 和样本量。
- 禁止把 `stage07-not-executed*`、`synthetic_fixture` 或空运行记录写成真实结果；禁止只报最好一次、隐瞒失败/未执行/缺失；禁止把 RRF 分数写成概率/置信度。
- 禁止把全量 40 题结果与测试集 8 题混同；禁止把人工审核建议写成人工结论；禁止伪造 Kappa、引用、论文或提升比例。
- 正式实验状态：3 组 P0 + 1 组 P1 均为 `not_executed`；见 `reports/stage07-experiment-status.json`。
