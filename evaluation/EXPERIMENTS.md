# 阶段七对照实验协议（第二轮冻结稿；2026-12-22 数据集审核方式修订）

> **冻结日期：2026-12-22**。本文件冻结 **3 组 P0 实验 + 1 组 P1 实验** 的研究问题、对照关系、参数口径、输入输出和统计方法；2026-12-22 仅补充数据集审核方式调整说明，不改变实验对照关系。
> **当前状态：全部 `not_executed`**。没有运行任何真实向量检索、真实 LLM、Agent 或付费 API 实验；`evaluation/reports/` 中的空运行记录只是 `not_executed` 记录，不是实验结果。
> **2026-12-23 统一集成补充**：当前待冻结候选为 `v3-candidate`（由已审核的 `v2-candidate` 按项目总协调批准的技术决策修订），仍是 `human_verified=false` 的候选，未冻结。后端真实导出入口、运行时映射 v3、真实运行时 qrels 转换和接口口径已见 `stage-07-integrated-interface-contract.md` 与 `RUNTIME_MAPPING_CONTRACT.md`。少量真实合成索引/映射验证不等于正式实验；正式 40 题对照实验和真实 DeepSeek 调用仍须另获授权。

## 0. 共同约束

1. **数据集**：当前待冻结候选为 `v3-candidate`（40 题、调参 32 / 测试 8；由 `v2-candidate` 按批准决策修订），状态为 `leader_decision_applied_pending_human_spotcheck`、`human_verified=false`，必须先完成真实人员重点抽查并由项目总协调确认冻结后才能用于正式实验；`v1-draft`/`v1-candidate`/`v2-candidate` 仅保留追溯，不自动作为正式实验集。测试集不用于调参；所有结果必须同时报告真实样本量。全量 40 题可作描述性分析，但不得与独立测试集结果混写。
2. **运行时映射**：只接受 `stage07-runtime-chunk-map-v3`（字段见 `RUNTIME_MAPPING_CONTRACT.md`），必须显式声明 `provenance`。必须保留完整 `version_id`、`chunk_id`，不使用截断 UUID、前缀匹配或模糊相似度。阶段六参考映射 `stage6_reference` 只能验证算法，不能作为正式实验证据。
3. **结果来源**：外部结果通过 `--provenance` 显式声明。所有真实系统导出的结果声明 `real_retrieval`；`synthetic_fixture` 仅用于测试工具；`not_executed` 不得写成结果。
4. **统一口径**：同一实验内各系统使用相同问题集、资料范围、TopK、参数、证据映射和指标定义；不得根据结果修改测试题、split 或阈值。
5. **无答案题**：不进入 Hit/Recall/Precision/MRR/nDCG 分母，单独统计正确拒答率。`v3-candidate` 每道可回答题均有 `necessary` 标注；历史 `v1-draft` 的 `necessary` 为空，必要证据覆盖率应返回 `null`，不得把 grade 1/2 全当必要证据。
6. **引用与正确性**：引用合法率只检查引用 ID/结构合法，不等于事实正确率。实验二答案要点覆盖与实验三时间线/前置关系判断必须由真实人员完成，不能由 AI 审核替代；数据集本身的审核已按队长指令改为 AI 辅助全量审核 + 人工重点抽查。
7. **边界**：本轮不调用真实模型、不安装 Ollama/MSVC、不升级依赖、不修改锁文件；正式实验需队长另行批准和真实运行时映射。Git 交付以本轮授权范围为准。

## 1. 共同参数配置（实验一至三）

| 参数 | 冻结值 | 说明 |
| --- | --- | --- |
| 数据集版本 | 队长确认并冻结的版本 | 当前待冻结候选 `v3-candidate`（已应用批准决策，仍待人工重点抽查）；40 题，32/8 |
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
- **子集**：以真实人员确认并冻结的数据集为准；当前 `v3-candidate` 的 `type == cross_semester` 仍为 12 题，但 q007 的必要证据仅覆盖 2025-2026-1（D02 p15 为 `necessary=false`），只能算知识关联，**不是必须跨学期检索成功样例**；必须跨学期（必要证据）统计只纳入 `requires_multi_semester_evidence=true` 的题（本候选 12 题，包括主类 `multi_hop` 的 q020，排除 q007），按属性单独报告，不与主类型相加。测试集跨学期主类型 2 题（q005、q010），q020 主类仍为 `multi_hop`。q012 经审核由 `cross_semester` 改为 `multi_hop`（同学期 2024-2025-1 跨资料）；q013 修订后证据覆盖 2024-2025-1 与 2025-2026-1；q014 的 D06→D07 已由项目总协调确认。不因结果删除题目，报告同时列出真实必要证据学期覆盖。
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

## 7. 统一集成口径补遗（2026-12-23）

1. **跨学期属性与主类型分开**：`type=cross_semester` 的主类型计数与“必须用跨学期资料证据”属性分开报告。后者只由显式 `necessary=true` 的 qrel 学期集合判断，至少跨两个真实学期才适用；没有 `necessary` 标注返回“不适用”，不得默认 true。`q007` 不作为必须跨学期样例；`q020` 主类保持 `multi_hop`，另计入跨学期属性。二者都不是新增题目，40 题总数不变。
2. **MRR 口径**：有相关证据定义但未命中时，MRR 为 `0`（已执行的成功空结果同理）；只有该层级**没有相关证据定义**（如尚未映射 `chunk_id`）时排名指标为 `null`（不适用）。不可把“未命中”写成不适用，也不可把“无相关证据”硬填 0。
3. **历史版本检索范围**：q014 必须使用 D06(v1) 与 D07(v2) 的完整运行时 `version_id`，并显式设置 `include_history=true`、`version_ids=[D06 的 version_id, D07 的 version_id]`；仅对 q014 生效，默认 current-only 检索不得全局放宽。该题单列或作为历史检索敏感性结果报告，不混入当前版本默认实验。运行时实际 ID 只在真实 `stage07-runtime-chunk-map-v3` 中取得，不在此处猜写。
4. **结果状态**：正式实验尚未执行。真实运行时映射/qrels 的隔离生成与转换验证仅是工程验收，不能写成 40 题模型指标或提升结论。
5. **q014 当前实现边界（2026-12-23 收尾核查）**：显式 `include_history/version_ids` 仅由 `SearchRequest`→`retrieve`（`POST /api/v1/search`）支持。`ChatRequest`（`/chat`、`/chat/stream`）没有这两个字段；Agent 的 `SearchInput`、`AgentServices` 也不携带历史范围，`search_knowledge` 构造 SearchRequest 时没有传 `include_history/version_ids`，`trace_knowledge` 同样没有显式历史参数。**当前 `/chat` / Agent 路径不能按 q014 的 history_scope 检索旧版本，因此 q014 尚无普通 RAG 与 Agent RAG 的公平历史对照结果。** 阶段八最小实现须先让请求把显式历史范围绑定到 `AgentServices`，只在会话显式允许时透传 `retrieve(... include_history=True, version_ids=[...])`（并决定/约束 trace 的版本范围），补充默认仍 current-only、权限/失效/READY 校验和双系统同范围测试；不得用全局放开历史检索替代。

## 9. 2026-12-24 最终集中修订（冻结前验收口径，仍不是正式实验）

1. **当前唯一候选为 `v5-candidate`**：由 v4 派生，40题、tune32/test8、**68条qrel**；类型实计 `cross_semester=12`、`multi_hop=6`、`single_hop=15`、`no_answer=6`、`ambiguous=1`；`requires_multi_semester_evidence=true` 13题，`requires_explicit_history=true` 仅 q014/q028。v1–v4保留；`frozen=false`、`human_verified=false`、状态 `FINAL_CANDIDATE_READY_PENDING_HUMAN_CONFIRMATION`。没有任何正式实验执行记录。
2. **人工覆盖口径**：第一轮15个判断（15道不同题，原始同意保留8/待修订7）；第二轮10个判断（9A同意保留、1B q029重新设计；均无补充意见）；合计25次判断、18道不同题，重叠7道，第二轮新增 q016/q028/q029；覆盖全部8测试题、10调优题，22题没有逐题人工决定。六项集中决策是起草/条件调整的方案授权，不计为6道题人工验证，不计入25次/18题覆盖统计。
3. **第二轮与集中决策已落实**：v4新题 q003/q007/q011/q020 与修订 q013/q015/q016/q030、q028取得第二轮确认；q016按授权 `multi_hop→single_hop`；q019按集中决策3核验D04 p7一个证据段/一个child足以支持全答，`multi_hop→single_hop`；q015按集中决策4暂留 `multi_hop`（实际v5映射两个必要段落合并为D07 child `…_00009_child`、该child和parent覆盖全部答案：报告分类局限，不擅改）。q029第二轮被拒后重新设计为D07 p8 BCNF要求；q032按集中决策1重新设计为D08 p3关系模型/元组/属性/关系模式；q009因实际split=tune且旧答案/证据实质覆盖q010，按集中决策2条件触发重新设计为D01 p4基本数据类型+D02 p3线性表同类型元素。**q009/q029/q032 三道实质新题仍待最后人工确认**，不能标人工通过。q032首稿D08 p5在实际v5映射出现双child ambiguous，已弃用该证据稿并改D07p8；不把ambiguous记成功。
4. **保留/建议**：q004/q008共享D01p13、D02p12、D02p14同一组3个child（实证），但题号考点/评分目标不同（概念定义与应用 vs 量级清单及实例），按集中决策5保留；q007/q013只共享D07p17段、q011/q025只共享D02p14段但答案/考点不同；q020保留，与其它排序题的共享仅主题/无共同证据，不把字符指标直接当泄漏。q023/q040属于已批准的歧义路径设计（q040排除普通排名，不强制统一引用）；不将q040当普通样本重复。**q019/q033 实际共享D04 p7同一child，q033答案/评价是q019的严格子集：审计判定实质答案子集重叠，未获重写授权，保留原状并提出q033最小修订建议；待队长最终决定。**
5. **评测输入/历史边界**：正式评分必须使用本次v5真实派生目录 `final-consolidation/runtime-eval-input-v5/`（含真实runtime qrels，68条；raw v5-candidate qrels仍chunk_id=null）。当前索引 `index_build_id=stage07-final-8e9f5654bfd4` 的v5 runtime为独立临时环境（真实Ollama 1024维）；v4索引/ID不续用。技术可达性探针只用于诊断，不是正式指标；不得据测试集探针调top_k/RRF/模型/提示词。ChatRequest/Agent/前端仍无显式历史范围能力，q014/q028不可用于已执行的公平 Agent 历史对照。
6. **阶段八必需登记**：Agent显式历史（q028单一旧版、q014多版本对比）与正式实验执行器（数据/索引构建绑定、运行时qrels、tune/test隔离、失败/未执行、拒答、引用合法与语义正确分离、人工答案要点/时间线、延迟/调用/tokens/费用、题型定义与child合并局限）见 `evaluation/STAGE08_HISTORY_SCOPE_TASK.md`。本轮不实现、不执行、不冻结。

## 10. 2026-12-24 最终修正（v6-candidate，冻结前G1候选）

1. **最新候选**是 `datasets/v6-candidate/`，v1-v5均保留；`frozen=false`、`human_verified=false`、`status=FINAL_CANDIDATE_READY_FOR_G1_FREEZE_AUTHORIZATION`。40题、tune32/test8、**68条qrel**，实际类型仍为 `cross_semester=12, multi_hop=6, single_hop=15, no_answer=6, ambiguous=1`；`requires_multi_semester_evidence=true`13题，`requires_explicit_history=true`仅q014/q028。
2. **q029专业知识纠错（最终人工决定B）**：不改已确认题干、tune、single_hop；只把D07合成资料与答案由错误“每个非平凡函数依赖的决定因素都是候选键”纠正为“必须是该关系模式的超键（Superkey）；对每个非平凡X→Y，X必须是超键；候选键是最小超键，但超键不一定是候选键”。`sample-data/generate_samples.py::MD_NOTES_V2` 与D07实际文件同步；D07旧SHA `3ba3709f…`→新SHA `55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc`。没有新课程资料版本，D06 v1/D07 v2逻辑同Document关系保持不变。旧D07/manifest/盘点快照在 `evaluation/reports/archive/pre-bcnf-correction-2026-12-24/`；v1-v5旧候选只对应纠错前语料，不能宣称无条件按纠错后语料复现。q016与q029引文同步到修正D07p8；q016答案未变。
3. **最终新题决定**：q009 A（同意v5新题、D01p4+D02p3、tune/cross_semester/required cross-sem；接受与q002合理共享资料）；q032 A（同意v5新题D08p3，tune/single_hop）；q029 B（上述纠错，不再重设计）。三题皆有最终决定，不再列待确认。
4. **最后三项遗留决定**：q033按授权最小修订为D04p4“实验要求分别用哪两种存储方式实现栈和队列，并要求分析哪些操作的时间复杂度？”答案数组+链表实现、分析入栈/出栈/入队/出队复杂度；tune/single_hop保持（原本即single_hop），D04p4 grade2 necessary；完整原文由AI核验支持，方案授权不等于逐字人工核验、不计新增逐题覆盖。q015/q018分别按遗留2/3保留multi_hop；v6真实映射：q015必要D07p10/p11同child `6a30d751-…_00009_child`（p9-11）、q018必要D07p14/p15同child `6a30d751-…_00011_child`（p12-15），对应child+parent均覆盖完整答案；逻辑段落级多证据分类保留，但不得当作复杂链式推理或多child检索，运行时难度另行报告。
5. **统一题型定义**：single_hop=一个独立逻辑资料证据单元直接支持完整答案；multi_hop=完整回答需综合多个独立逻辑资料证据单元（可同文档不同内容或不同文档）；cross_semester=主要评价跨学期知识关联及证据综合；requires_multi_semester_evidence=必要证据依赖不同学期；requires_explicit_history=必须访问明确指定的历史版本。分类以逻辑资料证据为单位，不随实验分块策略自动改变；实际必要逻辑证据数、必要child数、parent覆盖、文档/学期数及历史范围作为运行时检索难度另列，不和题型混同。
6. **人工覆盖准确累计**：15（第一轮）＋10（第二轮）＋3（最终新题q009/q029/q032）＝**28次逐题判断、20道不同题**；q029重复覆盖，q009/q032新增2题；覆盖8/8测试、12/32调优，20题未逐题人工审核。六项集中决策与三项最后遗留决策不新增逐题覆盖，q033最小修订不计新增逐题原文验证。`human_verified`不是全量独立人工验证，保持false；未伪造签名、Kappa、一致率。
7. **本阶段未执行**：正式冻结、真实DeepSeek复验、正式对照实验或调参。此前真实18次付费复验及3通过3部分通过历史结论保持；离线修复/技术探针不冒充修复后真实模型全过。G1需队长另行授权后执行冻结与Git交付。

**G1后更新（2026-12-24）**：队长审阅最终报告后已正式授权冻结。正式版 `datasets/v6-frozen/` 冻结于 `2026-12-24T19:49:49+08:00`，`frozen=true`、`status=FROZEN_STAGE_07_G1_AUTHORIZED`；由v6-candidate派生，queries/qrels字节一致，仅变更冻结元数据/来源绑定。v6-candidate及所有旧候选保留；`human_verified=false`、20题未逐题人工审核、q015/q018单child覆盖局限均不变。G1只授权冻结、提交推送、更新PR与CI，不含合并develop/main或阶段八；本段不表示正式实验已执行。

## 8. 2026-12-24 收尾修复口径（覆盖前文旧候选状态）

1. **当前候选是 `v4-candidate`，不是已冻结集**：由 `v3-candidate` 派生，40题（tune 32/test 8）保持；`frozen=false`、`human_verified=false`、`review_method=ai_assisted`、`reviewer_type=ai`。15题队长真实抽查决定记录在 `datasets/v4-candidate/leader_decisions_2026_12_24.json`；原始统计为“同意保留8、待修订7”，15题不等于40题全量人工审核。
2. **新候选计数不是沿用旧数值**：v4-candidate 为 **69 条 qrel**（不是一个固定的旧数）；`requires_multi_semester_evidence` 现为 **13** 题（q007 重新设计后为真；q020 仍兼记 secondary multi_hop 属性），`requires_explicit_history` 仅 **q014、q028**。q015/q016/q029/q030 已按实际原文重绑 D07 当前证据；q028 因题干明确“第1版”保留 D06 v1 并加逐题历史范围。`requires_human_reconfirmation` 的10题包括 q003/q007/q011/q013/q015/q020/q030 与未抽查的 q016/q028/q029；新题未标人工确认。详见 `datasets/v4-candidate/META.json`、`candidate_changes.json`。
3. **歧义题不再混入普通排名分母**：`type=ambiguous` 与 `no_answer` 分开计数（`ambiguous_query_count`）；标准 Hit/MRR 等不把 q040 当作唯一排序目标。`evaluate_answers.py --ambiguous-judgments` 接受真实人工路径判断（`clarification`/`algorithm_classification`/`other`，`handling_pass`、可选 `evidence_supported`、可追溯 reviewer）。无人工判断时 `ambiguous_handling.status=not_provided`、通过率 null；不得伪造。澄清路径不因缺引用判错，分类路径须按实际回答声称的算法检查证据；v4 q040 中两条 qrel `necessary=false` 是“无跨路径强制必要引用”，不是无相关性（路径要求见 query.answer_paths）。
4. **历史/证据输入**：v4 真实本地运行时映射、转换 qrels 与评测派生输入都在仓库外 `stage-07-integration-work/final-remediation/`；正式评分必须用 `runtime-eval-input-v4/`（`--dataset-dir` 内 qrels 为 runtime chunk_id），不得直接以 v4-candidate 逻辑 qrels 作为分块级输入，也不得把技术探针 Top-K 当作正式实验指标。
