# 评估数据集与实验目录（evaluation）

> **阶段七第三轮状态（2026-12-22）**：10 份合成资料的阶段六解析/分块盘点、40 题评估集、`v1-draft`（62 条证据）、`v1-candidate`（14 题修订、71 条证据）与 **`v2-candidate`（AI 辅助全量审核，71 条证据，待队长确认）**已准备；运行时映射契约 v3、真实运行时 qrels 转换器、指标 schema v2、三组 P0 + 一组 P1 实验协议与运行手册已对齐。**尚无真实向量检索、真实 LLM 或真实检索实验结果。**
>
> 按队长 2026-12-22 调整，数据集审核方式为 **AI 辅助全量审核 + 人工重点抽查**：`v2-candidate` 的 `review_method=ai_assisted`、`reviewer_type=ai`、`human_verified=false`，仅待队长确认后冻结。仓库外报告为 `stage-07-dataset-ai-review.md` 与 `stage-07-dataset-review-confirmation.md`；原双人独立人工审核表和 Cohen's Kappa 计算要求已取消。实验二的答案要点审核与实验三的时间线审核仍需真实人员完成，不由 AI 代填。
>
> §1–§7 保留为阶段四的初始规划；与当前实现不一致处（尤其是数据集规模、字段、相关性等级口径）以 §9「阶段七实际状态与工具」和 `datasets/v1/README.md` 为准。

> **2026-12-24 收尾修复状态**：当前候选是 `datasets/v4-candidate/`（保留 v1-draft/v1-candidate/v2-candidate/v3-candidate）。v4 为40题（tune 32 / test 8）、**69条qrel**、`frozen=false`、`human_verified=false`；15题队长真实抽查决定与待再次确认状态见 `leader_decisions_2026_12_24.json` 和 `candidate_changes.json`。**人工重点抽查仍仅是15/40，不是全量人工核验；新题/实质改题待再次确认，v4仍是候选。** q040 的歧义处理支持独立统计；`evaluate_retrieval.py` 的普通排名分母排除 ambiguous 和 no_answer（分别计 `ambiguous_query_count`/`no_answer_query_count`），真实人工路径判断通过 `evaluate_answers.py --ambiguous-judgments` 提供；无人工判断保持 not_provided/null。v4 真实运行时映射/qrels 与此派生输入在仓库外 `stage-07-integration-work/final-remediation/`，不能把探针或 synthetic_fixture 当正式实验。
>
> **2026-12-24 最终集中修订（冻结前候选）**：当前候选为 `datasets/v5-candidate/`（由 v4 派生；v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate 均保留）。40题、tune32/test8、**68 qrel**；类型实际为 `cross_semester=12`、`multi_hop=6`、`single_hop=15`、`no_answer=6`、`ambiguous=1`。两轮真实人工共25次判断、18道不同题（重叠7、第二轮新增q016/q028/q029），已覆盖全部8测试题与10调优题，22题未逐题人工审核；六项集中决策是处理方案授权，不是6道题逐题人工通过。第二轮9题同意保留、`q029`待重新设计；最终实质性新题 `q009`（集中决策2条件触发）、`q029`、`q032`（集中决策1）为待最后人工确认草稿，**不得声称已人工通过**。`human_verified`全部false、`frozen=false`，状态 `FINAL_CANDIDATE_READY_PENDING_HUMAN_CONFIRMATION`。`q016`按第二轮授权、`q019`按集中决策3条件核验改为 `single_hop`；`q015`按集中决策4暂留 `multi_hop`但在质量/运行映射报告披露实际单child覆盖局限。`requires_explicit_history`仅q014/q028，新v5临时索引的真实version IDs在 `stage-07-integration-work/final-consolidation/` 的报告/派生目录，严禁复用v4旧UUID。正式实验仍未执行。
>
> **2026-12-24 最终修正与G1前验收**：最新候选是 `datasets/v6-candidate/`（由v5派生；v1-draft至v5-candidate全程保留）。q029最终选择B：D07合成资料的BCNF由错误“候选键”纠正为“关系模式的超键（Superkey）”并同步标准答案；生成器、D07样本、清单/盘点均更新；旧语料快照见 `reports/archive/pre-bcnf-correction-2026-12-24/`，v1-v5不可宣称无条件按纠错后语料复现。q009/q032最终A确认；q033按遗留决策1最小修订到D04p4（数组/链表实现栈队列+四操作复杂度分析，tune/single_hop不变）；q015/q018按遗留2/3保留multi_hop并披露v6实际同child覆盖局限。**累计28次逐题人工判断/20道不同题（8/8测试、12/32调优，20题未逐题审）；六项集中+三项遗留授权不新增覆盖率。** `frozen=false`、`human_verified=false`、`status=FINAL_CANDIDATE_READY_FOR_G1_FREEZE_AUTHORIZATION`；v6独立真实运行时/派生输入/报告在仓库外 `stage-07-integration-work/final-delivery/`。正式冻结需G1授权，正式实验未执行。
>
> **2026-12-24 G1后正式冻结**：队长审阅四份G1报告并明确授权正式冻结。**当前正式冻结版为 `datasets/v6-frozen/`**（`dataset_version=v6-frozen`、`frozen=true`、`status=FROZEN_STAGE_07_G1_AUTHORIZED`，冻结时间2026-12-24T19:49:49+08:00）；它由v6-candidate派生，queries/qrels字节完全相同，只更新版本/冻结元数据及来源绑定。候选v6-candidate及更早版本全部保留。正式冻结不等于全40题独立人工验证，`human_verified=false`保持；G1不含合并develop/main或阶段八。G1运行时仍为v6候选构建的`stage07-delivery-6cb4287151de`（未重建，未伪造新索引）；冻结派生输入在仓库外 `stage-07-integration-work/g1-delivery/runtime-eval-input-v6-frozen/`。正式实验未执行。

---

## 1. 目录结构

```
evaluation/
├── README.md               本文件（数据集与指标说明）
├── datasets/               📋 数据集定义与标注
│   ├── README.md           数据集说明
│   ├── annotation-guide.md 标注规范
│   └── (待生成) *.jsonl    标注文件
├── scripts/                🔧 评估脚本
│   ├── (待生成) build_dataset.py
│   ├── (待生成) run_retrieval_eval.py
│   ├── (待生成) run_citation_eval.py
│   └── (待生成) run_agent_eval.py
└── results/                📊 实验结果
    ├── (待生成) raw/       原始输出
    └── (待生成) reports/   汇总报告
```

---

## 2. 数据集说明

### 2.1 数据集类型

| 数据集 | 用途 | 规模（规划） | 状态 |
| --- | --- | --- | --- |
| **检索评估集** | 评估混合检索效果（Recall@k、MRR） | 60 条查询 | ❌ 未生成 |
| **引用评估集** | 评估引用准确性（幻觉引用率） | 40 条 | ❌ 未生成 |
| **智能体评估集** | 评估工具选择与答案质量 | 20 条 | ❌ 未生成 |
| **跨学期评估集** | 评估跨学期概念关联 | 20 条 | ❌ 未生成 |
| **鲁棒性测试集** | 无答案、模糊、对抗问题 | 15 条 | ❌ 未生成 |

> **以上规模均为规划值**，实际规模以最终生成的数据集为准，**不得虚构**。

### 2.2 数据格式（JSONL）

每行一个 JSON 对象：

```jsonl
{"id": "q001", "query": "梯度下降的学习率如何选择？", "type": "single_hop", "relevant_chunk_ids": ["c4e8a1b2_00042_child", "a1b2c3d4_00018_child"], "relevant_doc_ids": ["doc_01HQ0000000000000000025"], "expected_concepts": ["梯度下降", "学习率"], "notes": "跨学期问题：最优化方法 + 机器学习"}
```

**字段说明**：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `id` | string | ✅ | 唯一标识，如 `q001` |
| `query` | string | ✅ | 用户问题原文 |
| `type` | string | ✅ | `single_hop` / `multi_hop` / `cross_semester` / `no_answer` / `ambiguous` |
| `relevant_chunk_ids` | string[] | ✅ | 相关文本块 ID（可为空数组表示无答案） |
| `relevant_doc_ids` | string[] | ✅ | 相关文档 ID |
| `expected_concepts` | string[] | ⚠️ | 期望命中的概念（用于图谱评估） |
| `expected_answer_points` | string[] | ⚠️ | 期望答案应包含的要点 |
| `notes` | string | ⚠️ | 标注说明 |

### 2.3 数据集构建原则

| # | 原则 |
| --- | --- |
| 1 | **标注先于实验**。不得边跑边调标注，否则数据被污染 |
| 2 | **AI 辅助全量审核 + 人工重点抽查**（2026-12-22 队长调整）。不要求双人独立标注，不计算 Cohen's Kappa |
| 3 | **保留原始标注**。不得因为"结果不好看"而修改标注 |
| 4 | **记录标注者与时间**。便于追溯 |
| 5 | **包含负样本**。至少 15% 为"资料中无答案"的问题 |
| 6 | **覆盖跨学期场景**。至少 30% 为跨学期问题（这是项目特色） |

---

## 3. 标注规范

### 3.1 相关性判定标准（三级）

| 等级 | 定义 | 是否计入 relevant |
| --- | --- | --- |
| **高度相关（2）** | 片段直接回答了问题，或包含答案的核心信息 | ✅ |
| **部分相关（1）** | 片段提供了背景/上下文，但不直接回答 | ⚠️ 单独记录，不计入主指标 |
| **不相关（0）** | 与问题无关 | ❌ |

**判定流程**：

1. 先不看检索结果，独立判断"什么样的片段能回答问题"
2. 再逐条查看候选片段，按上述标准打分
3. 不确定时标记 `unsure`，由队长裁决

### 3.2 常见分歧与处理

| 分歧场景 | 处理原则 |
| --- | --- |
| 片段提到关键词但语义无关 | 判 0（关键词匹配 ≠ 相关） |
| 片段是相关内容的"前置知识" | 判 1（背景，非答案） |
| 多个片段合起来才能回答 | 每个片段判 1，合起来算"完整" |
| 片段内容正确但过时（旧版本） | 判 1，并在 notes 注明 |

### 3.3 标注质量检查

| 检查项 | 方法 |
| --- | --- |
| 可追溯性 | AI 审核逐题记录 `review_method`、`reviewer_type`、`human_verified`；人工抽查范围与决定另记，不使用 Cohen's Kappa |
| 完整性 | 每条查询至少 1 个 relevant 片段（`no_answer` 类型除外） |
| 无泄漏 | 标注时不得查看检索结果 |

---

## 4. 指标说明

### 4.1 检索指标

| 指标 | 定义 | 目标（初始） |
| --- | --- | --- |
| **Recall@k** | 前 k 个结果中命中的相关片段数 / 总相关片段数 | @8 ≥ 0.70 |
| **Precision@k** | 前 k 个结果中相关片段数 / k | @8 ≥ 0.40 |
| **MRR** | 第一个相关结果排名的倒数均值 | ≥ 0.60 |
| **nDCG@k** | 考虑排序位置的归一化折损累积增益 | @8 ≥ 0.65 |

> **以上目标为初始预期，非实测结果**。实际值以实验为准。

### 4.2 引用指标

| 指标 | 定义 | 目标 |
| --- | --- | --- |
| **幻觉引用率** | 答案中 `[n]` 无法在 citations 中找到的比例 | **必须 = 0**（INV-1） |
| **引用准确率** | 引用片段确实支撑对应论断的比例 | ≥ 0.85 |
| **定位准确率** | 引用页码与实际页码一致的比例 | ≥ 0.90 |

> **幻觉引用率 = 0 是硬性不变量**，任何非零值都是缺陷，不是"可接受的误差"。

### 4.3 智能体指标

| 指标 | 定义 | 目标 |
| --- | --- | --- |
| **工具选择准确率** | 选择了正确工具的比例 | ≥ 0.75 |
| **平均工具调用次数** | 每次问答的工具调用数 | ≤ 4 |
| **超预算率** | 触发调用上限的比例 | ≤ 5% |
| **端到端成功率** | 返回有效答案（非错误/超时）的比例 | ≥ 0.90 |

### 4.4 跨学期指标（项目特色）

| 指标 | 定义 | 目标 |
| --- | --- | --- |
| **跨学期召回率** | 跨学期问题的答案能覆盖 ≥ 2 个学期的比例 | ≥ 0.60 |
| **概念链接准确率** | 识别的跨学期概念对确实同义的比例 | ≥ 0.80 |
| **前置关系准确率** | `prerequisite_of` 边正确的比例 | ≥ 0.70 |

> 前置关系准确率需要**人工逐条核验**，无法自动计算。

### 4.5 禁止的指标表述

| 禁止 | 原因 |
| --- | --- |
| 只报最好的那次结果 | 选择性报告 |
| 不报样本量 | 无法判断可信度 |
| 不报随机基线 | 无法判断提升是否有意义 |
| 用"显著提升"但无统计检验 | 夸大 |
| 把 `rrf_score` 当准确率 | 语义错误 |

---

## 5. 实验设计

### 5.1 核心对比实验（3 组）

| 组 | 配置 | 目的 |
| --- | --- | --- |
| **A. 纯向量** | 仅 Chroma 向量检索 | 基线 |
| **B. 纯 BM25** | 仅 rank-bm25 | 关键词基线 |
| **C. 混合（RRF）** | 向量 + BM25 + RRF | 本项目方案 |

**预期**：C > max(A, B)。**若结果不符，必须如实报告，不得调整数据**。

### 5.2 消融实验（已裁剪，见排期 §4.2）

| 实验 | 状态 |
| --- | --- |
| chunk_size 敏感性 | ❌ 已裁剪（C-04） |
| RRF k 值影响 | ❌ 已裁剪（C-04） |
| 父子块 vs 单层块 | ❌ 已裁剪（C-04） |

> **裁剪原因**：工时限制。**必须在技术研究报告中如实说明"未做参数消融"**。

### 5.3 实验记录要求

每次实验必须记录：

```json
{
  "experiment_id": "exp-20261226-001",
  "timestamp": "2026-12-26T14:30:00+08:00",
  "config": {
    "embedding_provider": "ollama",
    "embedding_model": "qwen3-embedding:0.6b",
    "embedding_dim": 1024,
    "chunk_size": 400,
    "chunk_overlap": 80,
    "top_k_vector": 20,
    "top_k_bm25": 20,
    "top_n": 8,
    "rrf_k": 60
  },
  "dataset": "retrieval-eval-v1",
  "dataset_size": 60,
  "metrics": {
    "recall_at_8": 0.0,
    "precision_at_8": 0.0,
    "mrr": 0.0,
    "ndcg_at_8": 0.0
  },
  "notes": "示例格式，数值需填入真实结果"
}
```

> ⚠️ 上例中 `metrics` 全为 0.0 是**占位符**，不是实验结果。

---

## 6. 结果存储规范

| 目录 | 内容 | 是否提交 |
| --- | --- | --- |
| `results/raw/` | 原始输出（每次运行的完整结果） | ⚠️ 小文件可提交 |
| `results/reports/` | 汇总报告（Markdown + 图表） | ✅ 提交 |
| `results/logs/` | 运行日志 | ❌ 不提交（已在 .gitignore） |

**命名规范**：

```
results/raw/exp-{YYYYMMDD}-{序号}_{实验名}.json
results/reports/{实验名}_report.md
```

---

## 7. 当前状态与计划

| 项 | 状态 | 负责人 | 计划时间 |
| --- | --- | --- | --- |
| 目录结构 | ✅ 已创建 | 队长 | 阶段四 |
| 数据集说明 | ✅ 本文档 | 队长 | 阶段四 |
| 标注规范 | ✅ 本文档 §3 | 队长 | 阶段四 |
| 指标定义 | ✅ 本文档 §4 | 队长 | 阶段四 |
| 检索评估集 | ❌ 未生成 | 队员 B | 阶段七 |
| 引用评估集 | ❌ 未生成 | 队员 B | 阶段七 |
| 评估脚本 | ❌ 未编写 | 队员 B | 阶段七 |
| 实验结果 | ❌ **无任何结果** | — | 阶段七 |

> **★ 本目录当前没有任何真实数据或结果。**
> 任何声称"实验表明"、"准确率达到"的表述，在阶段七之前都是**虚构**。

---

## 8. 相关文档

- [11 测试与评估设计](../docs/architecture/11-testing-evaluation.md)
- [样例数据说明](../sample-data/README.md)
- [任务清单](../docs/planning/task-backlog.md)
- [根 README](../README.md)

---

## 9. 阶段七实际状态与工具（2026-12-23 统一集成更新）

### 9.1 当前数据

- 历史版本：`datasets/v1/` 的 `v1-draft` 为 40 题（跨学期 13、多证据 7、单证据 13、无答案 6、歧义 1）、62 条证据；`v1-candidate` 为 14 题修订、71 条证据。两者保留供追溯，均不自动作为正式实验集。
- 当前待冻结候选：`datasets/v3-candidate/`（由 `v2-candidate` 派生，不覆盖历史版本），40 题、71 条 qrel，调参 32 / 测试 8，类型计数仍为跨学期 12、多证据 8、单证据 13、无答案 6、歧义 1。测试集仍为 q005、q010、q015、q020、q025、q030、q035、q040。它已应用项目总协调批准的技术决策，但仍是 `leader_decision_applied_pending_human_spotcheck`、`frozen=false`、`human_verified=false`，不得用于正式实验或对外报告正式指标。
- 资料盘点：10 份合成文件，3 个学期、8 份唯一内容；`D02`/`D03` 与 `D09`/`D10` 是两对精确重复文件（相同 SHA256）。**统一集成修正**：B 第二轮在 CRLF 工作副本上计算了 D06–D10 的 SHA256；仓库 `.gitattributes` 将文本文件规范为 LF，集成已按当前 Git 文件重生成盘点，只有 SHA 随之改变（D06 `d8da…`、D07 `3ba3…`、D08 `8be5…`、D09/D10 `0612…`），段落/分块计数未变。真实运行时上传 SHA 与修正后的盘点一致。D06/D07 已由项目总协调确认为合成资料设计中的先后版本；隔离运行通过实际“上传新版本”接口建立 v1→v2 关系。
- `v3-candidate`：q005 D01 p11 为直接支持必要要点，grade 1→2；q007 必要证据仅 D07 p17（2025-2026-1），D02 p15 `necessary=false`，保留知识关联类但不计入必须跨学期证据；q010 题干与要点新增 D07 p13 的 B+ 树结构/范围查询要求；q011 修正报告描述（联合索引/覆盖索引在 D07 p14，p17 是课程关联），JSONL 原文不变；q014 的 D06/D07 已确认，且仅该题要求显式历史检索范围；q020 主类 `multi_hop` 并记录跨学期属性；q035 保留 `no_answer`，限定当前资料是否说明 MVCC 快照读实现；q040 保留 `ambiguous`。`review_method=ai_assisted`、`reviewer_type=ai`、`human_verified=false` 保持，真实人员重点抽查尚未执行。
- 仓库外交付：`stage-07-dataset-ai-review.md`（40 题逐题 10 项审核、原文证据和变更建议）、`stage-07-dataset-review-confirmation.md`（队长快速确认版）；原 `stage-07-dataset-human-review.md` 不再要求填写，作为历史材料保留。本轮不计算 Cohen's Kappa，不声称双人独立人工标注。

### 9.2 工具

```powershell
cd backend
uv run python ../evaluation/scripts/build_ai_reviewed_dataset.py
uv run python ../evaluation/scripts/render_dataset_review.py
uv run python ../evaluation/scripts/map_evidence.py
uv run python ../evaluation/scripts/build_candidate_dataset.py
uv run python ../evaluation/scripts/map_evidence.py --dataset-dir ../evaluation/datasets/v1-candidate --prefix stage07-v1-candidate
uv run python ../evaluation/scripts/map_evidence.py --dataset-dir ../evaluation/datasets/v2-candidate --prefix stage07-v2-candidate
uv run python ../evaluation/scripts/audit_dataset.py --output-dir ../evaluation/reports --prefix stage07-query-audit
uv run python ../evaluation/scripts/evaluate_retrieval.py --prefix stage07-not-executed
uv run python ../evaluation/scripts/evaluate_answers.py --prefix stage07-answer-not-executed
uv run python ../evaluation/scripts/prepare_experiments.py
```

- `build_parser_inventory.py` 用阶段六正式解析器读取 `sample-data/evaluation/`。
- `build_ai_reviewed_dataset.py` 在 `v1-candidate` 基础上生成 `v2-candidate`，不改写 v1 或 v1-candidate；每条 query/qrel 写入审核元数据，`review_method=ai_assisted`、`reviewer_type=ai`、`human_verified=false`，不会声称人工审核。
- `render_dataset_review.py` 只读取 v2 候选并生成仓库外 `stage-07-dataset-ai-review.md`、`stage-07-dataset-review-confirmation.md`，不修改数据集。
- `map_evidence.py` 默认只在阶段六参考分块上验证映射算法；提供 `--runtime-map`（v3 字段见 `RUNTIME_MAPPING_CONTRACT.md`）时才做运行时映射，不能猜测生产数据库 ID。v1/v2 映射导出会被拒绝。没有运行时导出时结果 scope 明确标记为 `stage6_reference`，**不是正式运行时映射或真实检索实验**。
- `convert_runtime_qrels.py` 只接受 `provenance=real_runtime` 的 v3 映射、唯一 child chunk、完整 `version_id` 且 `manual_review_required=false` 的行；缺失、歧义、跨块、父块或非真实 provenance 会整体拒绝，不写部分 qrels，也不修改 v1/v1-candidate/v2-candidate。
- `evaluate_retrieval.py` 未提供 `--results` 时生成 40 题 `not_executed` 记录；提供结果时必须用 `--provenance` 声明来源。无结果时不生成任何检索指标。文档级与分块级统计分开；失败、缺失、明确未执行、空结果、重复召回、非法 ID 分别计数。检索结果 schema 为 `stage07-eval-metrics-v2`，新增执行成功率、无答案拒答判定来源、零填充排名指标等口径。
- `evaluate_answers.py` 读取外部回答记录（`answer`、`citations`、`refused`，以及可选的 `ranked_chunk_ids`）和可选人工要点审核 `--judgments`；不调用模型，引用合法率与答案要点覆盖均不会被当作事实正确率。实验二/三的答案要点、时间线审核仍需真实人员完成，AI 审核不能替代。
- `build_candidate_dataset.py` 从 v1 生成 `v1-candidate`（14 题、71 条证据），只做证据补全/合并与两处答案要点同步；`v2-candidate` 由 `build_ai_reviewed_dataset.py` 基于 v1-candidate 再做 AI 审核修订。
- `build_leader_decisions_candidate.py` 只读 `v2-candidate` 与阶段六盘点，生成新的 `v3-candidate` 及 `candidate_changes.json`、`leader_decisions.json`、`human_spotcheck_v3.md`；不覆盖 v1/v2，不伪造人工审核。`stage07-runtime-chunk-map-v3` 由 `backend/app/services/runtime_chunk_export.py::build_runtime_chunk_map_v3` 从隔离运行的真实 DB/storage/Chroma 导出；v3 loader 只接受显式 `real_runtime`，全 ID 唯一匹配，不接受截断/前缀/模糊匹配。
- 三组 P0 + 一组 P1 的冻结协议、输入输出和统计口径见 `EXPERIMENTS.md`；运行时映射与结果 Schema 见 `RUNTIME_MAPPING_CONTRACT.md`；示例输入见 `examples/`。数据集审核方式按队长 2026-12-22 指令调整为 AI 辅助全量审核 + 人工重点抽查，不计算 Cohen's Kappa。
- 测试命令：在 `backend` 目录执行 `uv run pytest ../evaluation/tests -q`（或 `uv run --directory backend pytest ../evaluation/tests -q`）；阶段七 2026-12-24 G1正式冻结后评估自测 **107 项通过**（含 v3/v4/v5 历史候选回归、v6纠错与q033不变量、v6-frozen冻结完整性、歧义路径与必要跨学期证据口径）；解析器/后端回归另见 final-delivery/g1-delivery 报告。

### 9.3 结果文件

- 解析盘点：`reports/stage07-parser-inventory.json`。
- 证据映射：`reports/stage07-v1-reference-evidence-map.jsonl` / `-summary.json` / `-manual-review.csv`；`stage07-v1-candidate-evidence-map*`、`stage07-v2-candidate-evidence-map*` 为候选映射，scope 仍是 `stage6_reference`。
- 运行时 qrels 示例：`examples/runtime-qrels.example.jsonl`（虚构 ID，仅说明转换后的字段结构）；结构契约见 `RUNTIME_MAPPING_CONTRACT.md`。
- 评估运行：`reports/stage07-not-executed-run.json` / `-per-query.csv` / `-summary.md`；回答工具未执行记录 `stage07-answer-not-executed-run.json` / `-per-query.csv`。
- 实验准备：`reports/stage07-experiment-status.json` 与 `EXPERIMENTS.md`。
- 数据集审核：`datasets/v2-candidate/` 及 `candidate_changes.json`；仓库外 `stage-07-dataset-ai-review.md`、`stage-07-dataset-review-confirmation.md`；阶段二逐题审核记录保留在 `reports/stage07-query-audit.*`、`audit/stage07-query-review-notes.json`、`audit/stage07-manual-review.md`，原 `stage-07-dataset-human-review.md` 作为历史材料保留。

### 9.4 未执行

正式 40 题检索/Agent 对照实验与真实 DeepSeek 调用仍为 `not_executed`；三组 P0 与一组 P1 实验均为 `not_executed`。统一集成只在隔离 SQLite/storage/Chroma 中完成真实本地 Ollama 合成索引与映射验证，并生成仓库外 `runtime-mapping/`、`runtime-qrels-v3/`；它们不是正式实验指标。没有安装额外 AI 依赖、修改锁文件或调用真实付费 API；`v3-candidate` 仍待真实人员重点抽查/复核，不能视为人工批准或正式冻结。没有生成或伪造人工审核记录、Kappa 值、人工一致率、实验结果表或提升比例。
