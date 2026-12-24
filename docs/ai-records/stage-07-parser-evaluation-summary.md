# 阶段七 AI 辅助编程记录汇总

- 日期：2026-12-21
- 使用工具：DeepSeek Harness（会话运行时未提供版本号）；模型 `deepseek-v4.1-flash`
- 任务：成员 B 阶段七首轮——合成资料质量审核、40 题评估集审核、证据映射、检索/回答指标、四组对照实验准备与评估执行工具
- 输入上下文：`AGENTS.md`、`README.md`、`docs/architecture/04-rag-design.md`、`docs/architecture/11-testing-evaluation.md`、`evaluation/` 已有规则与脚本、`sample-data/evaluation/`、阶段六解析器/父子分块/版本识别实际代码与测试、阶段六正式交付报告
- 输出：见文末“实际代码”与“工作区文件”
- 人工目标：按阶段七任务书建立**可信、可复现、可用于技术研究报告**的评估体系；不得把阶段六解析器重复开发，不得调用真实模型/付费 API，不得提交、推送、合并或修改稳定分支，不得把未经人工审核的数据集标为 final。
- 人工决策/约束来源：本轮唯一可核验的人工输入是阶段七任务书（会话消息 m00002）。任务书明确授权创建 `feature/parser-evaluation` 分支，但禁止 `git add/commit/push/PR/merge/rebase/reset/stash/clean`、删除分支和强制推送。任务书要求保留原始 40 题 draft、允许候选修订但需队长确认、测试集不用于调参。
- 人工修改：本轮执行会话中未见成员 B 对生成代码作人工修改；40 题人工审核表的“人工决定”列保持空白，等待成员 B 与队长填写。AI 自主形成的建议不等同于人工批准。

## 1. AI 提出的方案

1. **不安装新依赖**：评估工具仅使用 Python 标准库与阶段六已有解析器/测试依赖；不触碰 `pyproject.toml`、`uv.lock`、正式解析器/分块算法、队长生产代码。
2. **资料盘点**：用阶段六正式解析器实际读取 10 份合成资料，保存逐段原文、页码/章节、SHA256、父子分块与解析警告，建立 `逻辑资料 ID / 文件 ID / 运行时 chunk_id` 三层标识。两对精确重复文件保留但不作为独立证据。
3. **评估集审核**：保持 `evaluation/datasets/v1/` 不变；用确定性审计检查 Schema、题号唯一性、分区隔离、证据引用、quote/段落/页码、重复证据、无答案探针、跨学期真实学期覆盖。生成逐题 AI 审核表，所有题目标记 `pending_human_review`。
4. **候选修订**：只生成 `v1-candidate`，应用 14 题证据补全/合并/扩 quote 和两处答案要点同步；不修改题型与 split，不标 final。
5. **证据映射**：默认使用阶段六正式解析/分块输出验证算法，明确 scope=`stage6_reference`；为真实运行时映射定义 `stage07-runtime-chunk-map-v1` 契约，只有提供 `--runtime-map` 才输出 `runtime_verified`。不做模糊相似度自动认定。
6. **指标工具**：分别实现文档级/分块级的多证据 Hit@K、Recall@K、MRR@K、Precision@K、nDCG@K；无答案题不进入排名分母，单独统计拒答；另实现必要证据覆盖率、跨学期覆盖率、引用合法率、延迟、调用次数与 token/费用统计入口。
7. **四组实验**：只准备协议、输入输出与统计工具。`evaluate_retrieval.py` 统计外部真实检索结果，`evaluate_answers.py` 统计普通/Agent 的回答与人工要点审核；不执行真实模型/检索实验。
8. **合成测试夹具**：用人工构造的小结果验证指标，并在结果中标记 `synthetic_fixture`；未执行运行标记 `not_executed`，不写成实验结果。

## 2. 人工智能自主决定、待人工确认的事项

| # | 决定 | 理由 | 状态 |
| --- | --- | --- | --- |
| 1 | 保留 `v1-draft`，另建 `v1-candidate` | 原始数据必须可追溯，不能试验中改标注 | 待成员 B/队长确认后再决定是否形成正式新版本 |
| 2 | q012 类别是否由 cross_semester 改为 multi_hop | 其两条证据均来自同一 2024-2025-1 学期的资料组，不是真正跨学期；但改题型会影响统计口径 | **待队长确认**，未改 type |
| 3 | q005、q040 等测试题只记录问题，不修题 | 测试集不用于调参，修复须队长确认 | **待人工决定** |
| 4 | v1 的 `necessary` 未显式标注，必要证据覆盖率返回不适用（null） | 不能把每条 grade 1/2 证据都擅自当必要证据 | 待标注规范确认 |
| 5 | 引用合法率只验证引用 ID/结构，不当作事实正确率 | 与 AGENTS 的引用规则及“语义支持未核验”一致 | 后续人工审核要点，补充语义核验 |
| 6 | 当前证据映射只验证算法，不伪造运行时 chunk_id | 队长真实索引接口尚未交付，随机数据库 UUID 不可复现 | 等待 `stage07-runtime-chunk-map-v1` 导出 |
| 7 | 固定分块基线仅在 `evaluation/` 内准备，不修改生产分块 | 任务书要求 P1 且不得改正式算法 | 尚未实现基线代码 |

## 3. 实际代码

所有新增/修改均在成员 B 所有权范围内：`evaluation/`、`docs/ai-records/`；未修改 `backend/` 生产代码、`docs/contracts/`、前端、根配置与锁文件。核心实现：

- `evaluation/xuemai_eval/inventory.py`：`parse_file`/`chunk_document`、`build_parser_inventory`、`write_parser_inventory`、`validate_parser_inventory`。
- `evaluation/xuemai_eval/dataset.py`：`load_dataset`、`validate_dataset`、`queries`/`qrels` JSONL 读写、`META.json` 版本读取、字段/引用/唯一性校验；跨学期校验使用资料真实学期而非问题类型字样。
- `evaluation/xuemai_eval/mapping.py`：`runtime_chunks_from_export`、`reference_corpora`、`map_evidence`、`mapping_summary`、`load_runtime_map`；严格 quote 精确匹配（仅空白归一化）、段落范围和包含关系；歧义/未匹配进入人工审核。
- `evaluation/xuemai_eval/audit.py`：逐题自动审计、重复证据、quote/段落/页码验证、无答案探针、人工审核 CSV/JSON 输出。
- `evaluation/xuemai_eval/metrics.py`：`normalize_ranking`、`_rank_metrics`、`evaluate_retrieval`、`evaluate_answer_points`；定义多证据 Recall、文档级/分块级区分、无答案排除与拒答统计。
- `evaluation/xuemai_eval/runner.py`：结果适配、运行记录（Git SHA/模型/参数/时间/数据版本）、按类型与 split 聚合、JSON/CSV/Markdown 导出。
- `evaluation/xuemai_eval/answers.py`：回答指标、引用合法率、拒答率、跨学期覆盖、延迟、LLM/工具调用、token/费用与要点判断统计。
- `evaluation/xuemai_eval/experiments.py`：四组实验状态矩阵；`baselines.py`：纯向量/BM25/RRF 的评估专用参考函数，只用于 synthetic fixture，不代表真实检索。
- `evaluation/scripts/`：`build_parser_inventory.py`、`map_evidence.py`、`audit_dataset.py`、`build_candidate_dataset.py`、`evaluate_retrieval.py`、`evaluate_answers.py`、`prepare_experiments.py`。
- 文档：`evaluation/EXPERIMENTS.md`、`evaluation/RUNTIME_MAPPING_CONTRACT.md`、`evaluation/audit/stage07-manual-review.md`、`evaluation/README.md` §9；本记录。
- 数据/报告：`evaluation/docs_manifest.json`、`evaluation/datasets/v1-candidate/`、`evaluation/reports/stage07-parser-inventory.json`、`stage07-query-audit.csv/json`、`stage07-v1-reference-evidence-map*`、`stage07-v1-candidate-evidence-map*`、`stage07-not-executed*`、`stage07-answer-not-executed*`、`stage07-experiment-status.json`。

## 4. 测试与修复

实际执行的验证（均在仓库 `backend` 目录，经 `uv run`）：

- `ruff check ../evaluation`、`ruff format --check ../evaluation`：通过（最终改动后重跑）；修复了未使用变量 `RUF059`、格式问题和导入顺序问题。
- `pytest ../evaluation/tests -q`：**53 passed**；覆盖数据集 Schema、ID 唯一性、拆分隔离、证据存在性、重复资料、页码/段落映射、多证据指标、空结果、重复召回、无答案、跨学期覆盖、回答统计、结果导出、未执行/失败结果。
- 既有解析器/分块回归：**192 passed, 1 warning**（命令：`uv run pytest tests/unit/test_parsers.py tests/unit/test_chunker.py tests/unit/test_cleaner.py tests/unit/test_parser_adapter.py -q`；本轮未修改该代码）。
- 完整后端 `uv run pytest -q` 已尝试：收集阶段 3 errors，`ModuleNotFoundError: No module named 'langgraph'`（`tests/unit/test_agent_safety.py`、`tests/unit/test_budget_enforcement.py`、`tests/unit/test_minimal_agent.py`），未进入测试执行；未安装 AI 依赖/编译工具。完整后端测试因此不能声称通过。
- Synthetic fixture 只验证指标计算，不标记为真实实验；未调用 Ollama、DeepSeek、Docker 或付费 API。
- 修复过程要点：
  1. 平台运行入口：根目录无 Python 项目；统一改用 `uv run --directory backend python ../evaluation/...`。这是环境命令问题，不是产品代码缺陷。
  2. 映射边界：q019 的“结构”曾同时在多个子块出现，属于标题词假歧义；改为先按真实段落范围筛选 child 候选。
  3. 文档级召回：结果同时提供 `ranked_chunk_ids` 与 `ranked_doc_ids` 时，`evaluate_retrieval` 保留文档级召回字段，不用文档级 ID 去冲淡分块级结果。
  4. 无答案处理：无答案题不进入 Hit/Recall/Precision/MRR/nDCG 分母；正确拒答率单独统计。
  5. 跨学期：原先只依据题型字样算覆盖，不符任务书要求；改为从资料真实 semester 聚合，q013 映射前因证据仅有一个学期而告警。
  6. `necessary` 字段缺失时不再默认所有证据为必要证据，覆盖率返回 `null`。
  7. 引用合法率只检查引用 ID 是否属于候选集合/结构合法，不能推导事实正确。
  8. 回答记录只提供 answer/citations/refused 时允许适配，不会把无排名记录伪造为 Recall=0。

## 5. AI 方案的局限（必须如实写入技术报告）

1. **没有真实实验数据**：没有队长真实向量索引、没有真实 LLM/Agent 运行结果；本轮所有 `not_executed` 记录不代表效果结论，不能写成“系统已提升 X%”。
2. **运行时映射未完成**：目前只有阶段六参考分块映射；阶段六 chunk_id 不是生产数据库 ID，不能把 `71/71 matched` 解读为正式检索或证据命中。
3. **无语义正确性自动评估**：引用合法率、答案要点覆盖的“覆盖/部分/缺失/错误”需人工判定；自动工具不能替代事实正确率。
4. **样本规模限制**：v1 的测试集仅 8 题，其中跨学期测试仅 2 题；任何统计结论都应报告样本量与置信局限，不能据此夸大泛化能力。
5. **审核建议为 AI 辅助判断**：40 题中高优先级 10 题、中优先级 11 题，AI 的 quote/类别/答案要点建议需人工确认；候选版尚未 final。
6. **无答案探针词法有限**：只能用于发现关键词命中，不能证明资料中绝无等价表述；q038 的 DOCX 附件完整性、q035 的“仅提及 MVCC 是否构成回答”需人工确认。
7. **固定分块基线未实现**：实验四仅协议，尚未提供 evaluation 专用的固定分块代码或真实分块映射；不能宣称已完成四组实验。
8. **环境限制未绕过**：完整后端 `pytest` 历史上受 chromadb/MSVC 等 AI 依赖阻塞；本轮未安装 MSVC/Ollama/模型，未改锁文件。

## 6. 未完成项与下一步（本记录生成时）

- 成员 B/队长完成 40 题人工审核表（尤其是 10 个 high 项和测试集边界题）；
- 确认 q012 类别、q005/q040 口径、无答案题判定、`necessary` 标注规范；
- 队长提供真实运行时 `stage07-runtime-chunk-map-v1` 与检索接口字段，再运行 `map_evidence.py --runtime-map ...`；
- 按 `evaluation/EXPERIMENTS.md` 执行四组实验（本轮不执行）；
- 人工审核要点后填写 `evaluate_answers.py --judgments` 的 judgments 文件；
- 视队长决定决定是否将 `v1-candidate` 形成正式新版本；在此之前 v1 继续保留为 draft。

---

## 第二轮补充（2026-12-22）

- 使用工具：DeepSeek Harness（会话运行时未提供版本号）；模型 `deepseek-v4.1-flash`
- 任务：成员 B 阶段七第二轮——整理 40 题人工审核材料、收尾证据映射与运行时契约、复核指标与 P0/P1 实验协议、准备可执行 runbook 和技术研究素材
- 输入上下文：阶段七第二轮任务书（会话消息 `m01161`）、首轮交付物、`evaluation/datasets/v1/` 与 `v1-candidate/`、`evaluation/xuemai_eval/` 现有实现、`evaluation/RUNTIME_MAPPING_CONTRACT.md`、`evaluation/EXPERIMENTS.md`、阶段六解析器参考输出
- 输出：
  - 仓库外：`stage-07-parser-round2-report.md`、`stage-07-dataset-human-review.md`、`stage-07-experiment-runbook.md`
  - 仓库内更新：`evaluation/xuemai_eval/mapping.py`、`evaluation/xuemai_eval/experiments.py`、`evaluation/tests/test_mapping.py`、`evaluation/RUNTIME_MAPPING_CONTRACT.md`、`evaluation/examples/`（5 个示例，含 `runtime-qrels.example.jsonl`）、`evaluation/EXPERIMENTS.md`、`evaluation/README.md`
  - 本轮未改动 `evaluation/datasets/v1/`、`v1-candidate/`、正式解析器、分块算法或队长生产代码
- 人工修改：本轮仍无人工审核结论。外部审核表的“人工审核决定/人工备注”保持待填写；未模拟双人独立标注，也未计算或虚构 Kappa。
- 关键变更：
  1. 证据映射改为 `stage07-runtime-chunk-map-v2`：强制完整 `version_id`/`chunk_id`，按 `file_id::version_id` 复合键区分版本，校验 chunk 唯一性、SHA256、页码/章节/段落与 quote 精确匹配；多候选、跨块、重复版本、unmatched 状态均显式输出，不做截断 UUID 或模糊匹配。
  2. 修复未标注 `necessary` 被自动提升为 `True` 的问题；未显式标注时输出 `null`。
  3. 契约补充运行时 qrels 要求：`map_evidence.py` 不重写 qrels，正式分块级实验需人工审核后的独立 qrels 副本。
  4. 冻结 3 组 P0 + 1 组 P1 协议，全部仍为 `not_executed`；不预设 Vector/Hybrid/Agent 的优劣。
- 验证方式：
  - `uv run pytest ../evaluation/tests -q`：**57 passed**
  - `uv run ruff check ../evaluation`：通过
  - `uv run ruff format --check ../evaluation`：已格式化
  - 解析器/分块/清洗/适配器回归 `tests/unit/test_parsers.py test_chunker.py test_cleaner.py test_parser_adapter.py`：**192 passed**（含 1 条 pytest 环境告警）
  - 未调用真实 DeepSeek/Ollama，未执行真实检索/回答实验，未安装依赖，未修改锁文件
  - 未运行完整后端 pytest；当前环境仍缺少 AI 依赖，任务书也不要求本轮执行完整后端回归
- 遗留问题：
  - 等待成员 B 与队长真实人工审核 40 题及候选修订，确认 q012 类别、q005/q040 口径、无答案题判定与 `necessary` 规范；
  - 等待队长提供最终后端接口与真实运行时 chunk 导出；
  - 在真实人工审核和运行时映射完成前，不冻结 `v1-candidate`，不输出正式指标结论。

---

## 第三轮补充（2026-12-22）

- 使用工具：DeepSeek Harness（会话运行时未提供版本号）；模型 `deepseek-v4.1-flash`
- 任务：成员 B 阶段七第三轮——收尾评估指标与运行时 qrels 工具、按队长新指令完成 40 题 AI 辅助全量审核、生成 v2 候选及两份仓库外审核报告、同步实验 Runbook 与最终交付报告
- 输入上下文：阶段七第三轮任务书；队长 2026-12-22 数据集审核方式调整指令（AI 辅助全量审核 + 人工重点抽查，取消双人独立人工标注和 Cohen's Kappa）；`v1-draft`、`v1-candidate`、阶段六材料盘点与原文段落；现有评估代码、`EXPERIMENTS.md`、`RUNTIME_MAPPING_CONTRACT.md` 与前两轮 AI 记录
- 输出：
  - 仓库外：`stage-07-dataset-ai-review.md`、`stage-07-dataset-review-confirmation.md`、`stage-07-parser-round3-report.md`、`stage-07-experiment-runbook.md`
  - 仓库内新增/更新：`evaluation/xuemai_eval/{metrics.py,runner.py,answers.py,mapping.py,runtime_qrels.py}`、`evaluation/scripts/{evaluate_retrieval.py,evaluate_answers.py,map_evidence.py,convert_runtime_qrels.py,build_ai_reviewed_dataset.py,render_dataset_review.py}`、`evaluation/tests/`、`evaluation/examples/`、`evaluation/datasets/v2-candidate/`、`evaluation/audit/stage07-dataset-ai-review-v2.json`、`evaluation/RUNTIME_MAPPING_CONTRACT.md`、`evaluation/EXPERIMENTS.md`、`evaluation/README.md`、本记录
  - `v1-draft`、`v1-candidate` 未被覆盖；数据划分保持 32/8
- 人工修改：本轮没有真实人工审核结论；AI 审核字段统一为 `review_method=ai_assisted`、`reviewer_type=ai`、`human_verified=false`，未模拟或伪造成员 B/队长意见，未计算或虚构 Kappa。q014（D06/D07 版本）、q020（类别重叠）、q035（no_answer 措辞）保留待队长决定。
- 关键变更：
  1. 指标 schema 升级为 `stage07-eval-metrics-v2`：区分 plan/attempted/successful/successful_empty/failed/missing/not_executed，新增成功率和分母定义；排名失败改为零填充补充而非静默删除；无答案仅由拒绝文本产生辅助信号，正确拒答率只能来自真实人工审核记录；答案要点审核增加校验。
  2. 运行时映射升级为 `stage07-runtime-chunk-map-v3`：显式 provenance、scope、版本/分块定位与人工复核要求；新增运行时 qrels 转换器和 CLI，只接受 `real_runtime`、唯一 child、完整 ID、无歧义且无需人工复核的映射；整体拒绝不写部分结果，幂等保护，不修改 v1/v1-candidate/v2-candidate。
  3. 在 `v1-candidate` 上逐题读取原文与证据，完成 40 题 AI 辅助全量审核（每题 10 项检查），生成 `v2-candidate`（71 条 qrel、12 条跨学期、全量 `necessary` 标注）：建议保留 34 题、修订 6 题（q001、q003、q005、q011、q012、q013）、排除 0 题；未将 q040 的故意歧义强行改成单一答案。
  3.1 对方案 B 的 `v2-candidate` 重新运行证据映射：71/71 matched、ambiguous 0、unmatched 0、`runtime_verified=0`、`verification_scope=stage6_reference`（仅验证阶段六参考分块，不是正式运行时映射或真实检索实验）。
  4. 按新指令同步 `EXPERIMENTS.md`、`README.md` 与 Runbook：不再要求双人独立人工标注/Kappa，v2-candidate 仅为 AI 审核候选，等待队长确认；实验二/三的真实人工审核要求保留。P0/P1 协议仍冻结且真实实验未执行。
- 验证方式：
  - `uv run pytest ../evaluation/tests -q`：**73 passed**
  - `uv run pytest tests/unit/test_parsers.py tests/unit/test_cleaner.py tests/unit/test_chunker.py tests/unit/test_parser_adapter.py -q`：**192 passed, 1 warning**
  - `uv run ruff check ../evaluation` 与 `uv run ruff format --check ../evaluation`：通过（39 个文件已格式化）
  - 完整后端 `tests/unit` 收集仍有 3 个 `ModuleNotFoundError: No module named 'langgraph'` 错误（`test_agent_safety.py`、`test_budget_enforcement.py`、`test_minimal_agent.py`），未安装 AI 依赖，不能声称完整后端通过
  - 未调用真实 DeepSeek/Ollama、真实向量检索、真实 Agent 或付费 API；未执行真实对照实验；未新增依赖、未改锁文件、未改生产解析器/分块算法
- 遗留问题：
  - v2-candidate 尚未经队长确认；AI 审核不等于人工审核，`human_verified=false`
  - q014 的 D06/D07 版本关系、q020 类别口径、q035 no_answer 措辞仍待明确决定
  - 真实运行时 chunk 映射与实际实验仍需队长提供和确认
  - 本文件前两轮关于“双人独立人工审核/Kappa”的计划已被 2026-12-22 队长指令调整；以第三轮记录为准
  - 本轮 Git 提交/推送/PR 状态以仓库外最终交付报告中的实际核验结果为准，未完成步骤必须如实标明受限原因
