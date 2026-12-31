# P0 需求与任务映射（Requirement → Task Traceability）

> 文档状态：阶段四收尾新增（2026-12-19）
> 上游：[需求分析](../architecture/01-requirements.md) · [任务清单](./task-backlog.md) · [验收标准](./acceptance-criteria.md)
> 目的：确认**每条 P0 需求都有对应任务**、**每个任务都有验收标准**、**已裁剪功能不再伪装成 P0 必交付**

---

## 1. 本文档要解决的问题

人工审核提出三个必须核实的风险：

| # | 风险 | 本文档的检查方式 |
| --- | --- | --- |
| R-1 | **核心需求没有对应开发任务**（需求写了但没人做） | §3 逐条列出 10 项 P0 功能 → 对应任务编号 |
| R-2 | **任务没有明确验收标准**（做了但不知道算不算完成） | §4 逐条列出任务 → 对应验收条目 |
| R-3 | **已裁剪/降级的功能仍被列为 P0 必交付**（承诺了但砍掉了） | §5 对照裁剪清单，确认清单状态一致 |

---

## 2. 检查方法与范围

| 项 | 说明 |
| --- | --- |
| **需求来源** | `01-requirements.md` §7.1 的 10 项 P0 功能 |
| **任务来源** | `task-backlog.md` §2 的 83 个任务（P0 = 74） |
| **验收来源** | `acceptance-criteria.md` §3 的 8 个分组 |
| **裁剪来源** | `development-roadmap.md` §4.2 的 C-01~C-11 |
| **检查方式** | 人工逐条比对，**不是自动校验** |
| **检查时间** | 2026-12-19（阶段四收尾） |

---

## 3. P0 需求 → 任务映射

### 3.1 映射表

| # | P0 功能（01 §7.1） | 对应需求编号 | 对应任务 | 对应验收（acceptance §3） | 覆盖 |
| --- | --- | --- | --- | --- | --- |
| 1 | 学期、课程及个人资料管理 | FR-SEM-01/02, FR-CRS-01/02, FR-DOC-01/02/03/05/08 | T-101, T-102, T-103, T-104, T-201, T-202, T-203, T-204, T-205, T-801, T-802, T-803, T-804, T-805 | §3.1 资料管理 | ✅ |
| 2 | PDF/DOCX/Markdown/TXT 解析与入库 | FR-ING-01~08 | T-301, T-302, T-303, T-304, T-305, T-306, T-307, T-308 | §3.2 解析与入库 | ✅ |
| 3 | Qwen 本地向量化 | FR-RAG-01 | T-401（EmbeddingService）, T-402（ChromaDB 封装） | §3.3 检索 | ✅ |
| 4 | BM25 + 向量 + RRF 混合检索 | FR-RAG-02~06 | T-403, T-404, T-405, T-406, T-407 | §3.3 检索 | ✅ |
| 5 | DeepSeek RAG 问答及流式输出 | FR-RAG-07, FR-CHT-01/02 | T-508（SSE）, T-701（上下文构建）, T-806, T-807, T-808 | §3.4 问答与引用 | ✅ |
| 6 | LangGraph 动态工具调用 | FR-AGT-01~08 | T-501, T-502, T-503, T-504, T-505, T-506, T-507, T-509, T-510 | §3.5 智能体 | ✅ |
| 7 | 智能体执行轨迹展示 | FR-AGT-06/07 | T-510（轨迹记录）, T-809（轨迹面板） | §3.5 智能体 | ✅ |
| 8 | 真实引用绑定及 PDF 页码定位 | FR-RAG-08, FR-CIT-01/02 | T-702（引用校验）, T-703（引用 API）, T-704（证据充分性）, T-810（PDF.js） | §3.4 问答与引用 | ✅ |
| 9 | 跨学期概念关联、图谱及时间线 | FR-KGP-01/02/03/04/05/06/07/09 | T-601, T-602, T-603, T-604, T-605, T-606, T-812 | §3.6 知识脉络 | ✅ |
| 10 | 核心功能测试、对比实验及比赛文档 | NFR-15, 六份文档 | T-901, T-902, T-903, T-904, T-905, T-906, T-909, T-914, T-915, T-A01~A07 | §5 覆盖率 · §7 文档 | ✅ |

**结论**：10 项 P0 功能**全部有对应任务与验收条目**，无"需求无人做"的情况。

### 3.2 需求编号完整性抽查

抽查需求文档中出现但**未列入 §7.1 十项**的编号，确认其去向：

| 需求编号 | 是否在 P0 十项内 | 实际归属 | 说明 |
| --- | --- | --- | --- |
| FR-DOC-04（文档标签） | ❌ | P1 | 标签功能非核心 |
| FR-DOC-06/07（批量操作） | ❌ | P1 | 单文件上传足够 |
| FR-RAG-09（相关度反馈） | ❌ | P1 | 无用户体系，反馈价值低 |
| FR-AGT-09（多轮澄清） | ❌ | P1 | 单轮已可演示 |
| FR-KGP-08（图谱导出） | ❌ | P1 | 演示不需要导出 |
| FR-VER-01/04（版本链） | ❌ | **P0 保留结构，P1 做分析** | 见 §5 C-01 |
| FR-USR-01~04（用户） | ❌ | P1（仅预留结构） | users 表 + user_id 保留 |
| FR-SYS-01~05（系统设置） | 部分 | P1（页面）/ P0（接口） | 见 01 §7.4 |

> 抽查未发现"核心需求遗漏"。上表列出的 P1 项均在 `01-requirements.md` §7.2/§7.3 有明确降级记录。

---

## 4. 任务 → 验收标准映射

### 4.1 关键 P0 任务的验收标准

| 任务 | 任务名 | 验收标准（可核验） | 来源 |
| --- | --- | --- | --- |
| T-101 | SQLAlchemy 模型（18 张表） | 18 张表全部建表成功；`users` 表存在；外键约束生效 | acceptance §3.1 |
| T-104 | `get_current_user()` 桩 | 返回默认用户；**不接受客户端传入的 user_id** | acceptance §3.8 |
| T-301 | PDF 解析器 | 文本型 PDF 提取成功；扫描件报 `PARSE_NO_TEXT_LAYER`；页码正确 | acceptance §3.2 |
| T-306 | 父子块切分器 | 同一文档两次切分产生**相同 chunk_id**（确定性） | acceptance §3.2 |
| T-307 | 入库流水线 | 重复上传同一文件不产生重复记录（幂等）；中断后重启可恢复 | acceptance §3.2 |
| T-403 | `rank-bm25` + jieba | **允许负分**；不因负分过滤结果 | acceptance §3.3 · 04 §3.3.4 |
| T-404 | RRF 融合 | 响应中**保留四个分数**（vector/bm25/rrf/rerank） | acceptance §3.3 |
| T-702 | 引用校验 | **INV-1：幻觉引用率 = 0**（单测严格断言） | acceptance §2 |
| T-704 | 证据充分性四信号 | 四信号分别可观测；不足时明确说"资料不足"而非编造 | acceptance §3.4 |
| T-507 | 调用预算控制 | LLM 调用 ≤ 3 次；**答案生成保留 1 次预算** | acceptance §3.5 |
| T-811 | 相关度定性标签 | **INV-4：`rrf_score` 不得显示为百分比或"可信度"** | acceptance §2 |
| T-812 | 图谱与 Cytoscape | `prerequisite_of` 边有 `evidence_chunk_id`（INV-2） | acceptance §2 |

### 4.2 验收标准缺失检查

| 检查项 | 结果 |
| --- | --- |
| 74 个 P0 任务是否都有验收条目 | ⚠️ **部分任务仅靠分组验收覆盖**，未逐条列出 |
| 是否存在"完成但无法判定"的任务 | ✅ 未发现（每组验收均有可观测输出） |
| 不变量是否有独立验收 | ✅ 有（acceptance §2，四条独立） |

> **说明**：`acceptance-criteria.md` 采用**按功能分组**的验收方式（8 组），
> 而非逐任务列出 74 条。这是合理的设计——任务粒度细，逐条列会重复。
> 但**关键任务**（上表 12 个）必须有独立可核验标准，已确认具备。

---

## 5. 裁剪/降级功能的状态一致性检查（★ 重点）

### 5.1 问题：裁剪项在任务清单中仍标 P0

人工审核指出：`development-roadmap.md` §4.2 已决定裁剪 C-01~C-08，
但 `task-backlog.md` §2 中相关任务**仍标记为 P0**，存在"承诺了却砍掉"的风险。

### 5.2 逐项核对

| 裁剪项 | 影响的任务 | 任务清单原状态 | 应改为 | 处理 |
| --- | --- | --- | --- | --- |
| **C-01** 完整版本差异分析 | T-813 版本追踪页 | **P1**（已是 P1） | P1 | ✅ 一致，无需改 |
| **C-02** 复杂概念合并 | T-602 概念规范化与合并 | **P0** | P0（**保留 M0/M1，去掉 M2/M3**） | ⚠️ 需注明范围 |
| **C-03** 非核心统计页 | 无独立任务（属 T-803 首页） | — | — | ✅ 无独立任务 |
| **C-04** 额外参数消融实验 | T-907 实验一（已是 P1） | **P1** | P1 | ✅ 一致 |
| **C-05** 非必要自动化 | 无独立任务 | — | — | ✅ 无独立任务 |
| **C-06** 非必要视觉效果 | T-815 响应式打磨 | **P1**（已是 P1） | P1 | ✅ 一致 |
| **C-07** `applied_in` 关系 | T-603 关系构建 | **P0** | P0（**7 种关系，去掉 applied_in**） | ⚠️ 需注明范围 |
| **C-08** 图谱最短路径 | 无独立任务（属 T-604） | — | — | ✅ 无独立任务 |
| **C-09** 会话历史恢复 | T-808 / T-806 | P0 | P0（**暂不裁剪**，第二道缓冲） | ✅ 一致 |
| **C-10** E2E 减至 4 条 | T-909 E2E 测试 | **P0** | P0（**4 条而非 6 条**） | ⚠️ 需注明范围 |
| **C-11** `related_to` 来源 C | T-603 关系构建 | **P0** | P0（**2 种来源而非 3 种**） | ⚠️ 需注明范围 |

### 5.3 发现的问题

| # | 问题 | 严重程度 | 处理 |
| --- | --- | --- | --- |
| P-1 | T-602 未注明"仅 M0/M1，不含 M2/M3" | 中 | **已修正**：在任务清单补充范围说明 |
| P-2 | T-603 未注明"7 种关系，不含 applied_in" | 中 | **已修正**：在任务清单补充范围说明 |
| P-3 | T-909 未注明"4 条路径，非 6 条" | 中 | **已修正**：在任务清单补充范围说明 |
| P-4 | 无"裁剪项已在任务清单标记"的汇总表 | 低 | **已新增**：见 §5.4 |

### 5.4 裁剪项汇总表（供审核快速核对）

| 裁剪项 | 节省 | 任务清单状态 | 是否仍承诺为 P0 完整功能 |
| --- | --- | --- | --- |
| C-01 完整版本差异分析 | 5 h | T-813 = **P1** | ❌ 否，已降 P1 |
| C-02 复杂概念合并 | 4 h | T-602 = P0（**限 M0/M1**） | ⚠️ 部分（精确合并仍做） |
| C-03 非核心统计页 | 3 h | 无独立任务 | ❌ 否 |
| C-04 额外参数消融 | 4 h | T-907 = **P1** | ❌ 否，已降 P1 |
| C-05 非必要自动化 | 3 h | 无独立任务 | ❌ 否 |
| C-06 非必要视觉效果 | 3 h | T-815 = **P1** | ❌ 否，已降 P1 |
| C-07 `applied_in` 关系 | 2 h | T-603 = P0（**7 种关系**） | ⚠️ 部分（少 1 种） |
| C-08 图谱最短路径 | 1.5 h | 无独立任务 | ❌ 否 |
| **C-09 会话历史恢复** | 2 h | T-808 = P0 | ✅ **是**（暂不裁剪） |
| **C-10 E2E 减至 4 条** | 2 h | T-909 = P0（**4 条**） | ⚠️ 部分（数量减少） |
| **C-11 `related_to` 来源 C** | 2 h | T-603 = P0（**2 种来源**） | ⚠️ 部分（少 1 种来源） |

**结论**：执行前 8 项裁剪后，**没有任何功能被"砍掉却仍宣称完整交付"**。
C-02/C-07 是**范围收窄**而非取消，C-10/C-11 暂未裁剪（第二道缓冲）。

---

## 6. 检查结论

### 6.1 三项风险的核实结果

| 风险 | 结论 | 依据 |
| --- | --- | --- |
| **R-1 核心需求无对应任务** | ✅ **未发现** | §3.1 十项 P0 功能全部有任务 |
| **R-2 任务无验收标准** | ✅ **基本具备** | 12 个关键任务有独立标准；其余靠分组验收覆盖 |
| **R-3 已裁剪功能仍列 P0** | ⚠️ **发现 3 处需注明范围，已修正** | §5.3 的 P-1/P-2/P-3 |

### 6.2 本次修订内容

| 文件 | 修订 |
| --- | --- |
| `docs/planning/task-backlog.md` | T-602、T-603、T-909 补充范围说明（标注已裁剪的部分） |
| `docs/planning/requirement-task-mapping.md` | **本文件，新增** |

### 6.3 未做的事

| 不做 | 原因 |
| --- | --- |
| 重新扩大项目范围 | 本阶段只做映射核查，不新增功能 |
| 逐条为 74 个任务写验收标准 | 现有分组验收已足够，逐条会重复 |
| 修改 P0/P1 划分 | 划分已在阶段三确认，本次只核对一致性 |

---

## 7. 相关文档

- [需求分析](../architecture/01-requirements.md) §7 MVP 功能范围
- [任务清单](./task-backlog.md) §2 任务总览
- [验收标准](./acceptance-criteria.md) §2 不变量 · §3 P0 验收
- [开发排期](./development-roadmap.md) §4.2 功能裁剪清单
- [AGENTS.md](../../AGENTS.md) §8.3 四条核心不变量

---

## 8. R7 协调修复的增量追踪（2026-12-31，开发自测，非独立验收）

> 依据：队长书面决策 D1–D4 与 R6 `reports/08-r7-repair-task-freeze-matrix.md`。本表只记录 R7 worktree 新版本；原 2026-12-19 映射保留以便审计。R7 的“证据”路径相对阶段九 R7 交付根（`stage-09-final-acceptance-work/round-07-coordination-repairs/`），待 R8 独立复核。

| 原始需求 | R6 决策/任务 | R7 决策 | R7 实现（源码/文档） | 自动化测试（R7 本轮新增/迁移） | R7 证据 |
| --- | --- | --- | --- | --- | --- |
| 01 §4.6 FR-AGT-01 旧示例 compare_versions；§7.2/T-511/AC-903 为 P1 | R6 R7-05A（选 A 后文档裁决）；R7-05B 不启动 | D1=A：`compare_versions = P1 / DEFERRED`，不实现 | `docs/architecture/01-requirements.md`、`00-project-overview.md` S3、`docs/planning/acceptance-criteria.md` AC-903、`task-backlog.md` T-511；本文件 §3.1 第 6 行只保留 D1 确认的三工具 P0 | 文档口径/链接一致性脚本 + 源码无 compare 工具的三工具回归（见测试总报告）；非产品功能测试 | `reports/06-fr-agt-01-requirement-change.md`、`reports/07-d03-rule-revision.md`、`reports/10-test-report.md` |
| 01 L165 FR-RAG-05；04 §3.7 去重规则 | R6 R7-03B（B）；R7-03A 被 B 取代不单独实施 | D2=B：普通 current 优先；显式 `include_history=true`+多版本保留跨版本 exact/near；单版本仅版本内；移除未冻结 current-near 优先 | `backend/app/rag/retrieval/dedup.py`、`hybrid.py`、`04-rag-design.md` §3.7、`07-api-contract.md` §10.12 | `tests/unit/test_r7_cross_version_dedup.py`、迁移后的 `test_r4_cross_version_dedup.py`/pipeline、R7 真实 API 检索验证（本地 Ollama） | `reports/07-d03-rule-revision.md`、`reports/11-api-validation-report.md`、`evidence/r7-plan-a-*.json`（若重跑） |
| 01 L196/L408 FR-KGP-01 20 概念人工相关率；06 §3.1–3.4/§4.2.1.1 | R6 R7-02 + R7-06（原人工）；AI 替代需另批 | D3：AI 辅助独立交叉评审替代人工方法；保留 20/60%；`human_verified=false` | `backend/app/knowledge_graph/service.py`（全来源质量门、分层配额、全局 3000、符号敏感规范化、标题/关键词规则、ConceptRefreshReport）、`normalization.py`、`docs/architecture/06` §15.2/`01`/`acceptance-criteria` | `tests/unit/test_r7_concept_extraction.py`、迁移后的 `test_r4_concept_extraction.py`/`test_r4_knowledge_graph.py`（来源/quote/幂等）、真实 API 抽取验证 | `reports/06-fr-kgp-01-repair.md`、`reports/08-fr-kgp-01-ai-review-report.md`、`evidence/r7-kgp01-ai-samples.json` |
| 01 L200 FR-KGP-05 先修依赖；06 §2.2/§5.1.1/§5.3/§6.1/§7.2 | R6 R7-01；真实 LLM 验证另批 | D4=later；本地测试 judge 零远程，生产 DeepSeekClient 默认 ZeroBudget | `backend/app/knowledge_graph/dependency_semantics.py`、`service.py`、`api/v1/graph.py`、`schemas/knowledge.py`、`schemas/chat.py`、`main.py`、`frontend/src/components/graph/PrerequisiteForm.tsx`、`types/graph.ts`、OpenAPI/07/06 §15.1 | `tests/unit/test_r7_dependency_semantics.py`、`tests/api/test_r7_dependency_api.py`、迁移后的 `test_r4_knowledge_graph.py`/`test_r4_graph_api.py`、前端 `prerequisite-form.test.tsx`、真实隔离 API + 注入本地 judge、Edge | `reports/04-fr-kgp-05-repair.md`、`reports/11-api-validation-report.md` |
| 01 FR-KGP-01/06 概念来源与关系证据 | R6 R7-02 来源精度（关联 FR-KGP-03/06） | 无新增需求变更 | `ConceptOccurrence` 增加 `quote_kind`；`concept_detail` 返回含概念原句或明确 section；`_evidence` 优先返回存储依赖句；保留真实 chunk/document/version/course/semester | `test_r7_concept_extraction.py::test_quote_kinds_and_cross_course_semester_provenance`、`test_r7_dependency_semantics.py::test_assessment_keeps_full_provenance...` | `reports/04`、`reports/06`、OpenAPI |
| R4/R5 qrels/Binding 口径治理 | R6 R7-04 | 本轮任务书未列独立启动项/未授权 | **不实施**；不改 qrels/Binding/F6/历史指标 | 不适用（仅只读校验器未新增） | `reports/12-git-and-history-protection.md` 待批事项 |
| FR-RAG-07/FR-AGT-02 真实模型验证 | R6 R7-07 | D4=later：`REAL_MODEL_VERIFICATION = NOT_AUTHORIZED` | 不实现验证执行、不读 Key、不发真实请求 | 默认 ZeroBudget/无真实 HTTP 的测试与边界证据 | `final-status.json`、`reports/12`、`reports/10` |

**重要边界**：本表是开发实现与自测追踪，不改变原 P0/P1 优先级，也不代表 R7 已通过独立验收或阶段九/产品最终验收。D3 是已记录的验收方法变更，原“人工判断”字面要求与 `human_verified=false` 的差异必须在 R8 复核中保留披露。

---

## 9. R10 正式需求变更追踪（2026-12-31，FR-KGP-01 验收方法）

> 依据：阶段九 R10 项目总协调正式决策 A。本节只记录 FR-KGP-01 验收方法的正式变更追踪，不改变实现与其他需求。原 2026-12-19 映射、R7 §8 增量与历史要求版本均保留。

| 追踪项 | 变更前（M18 原始，`4cce088`） | R7 中期（D3） | R10 正式变更后（RCR-001 / 决策 A） | 证据 |
| --- | --- | --- | --- | --- |
| 原始需求 FR-KGP-01 | `01-requirements.md` L196：抽样 20 个概念**人工判断**相关性 ≥60% | 追加“R7 D3 验收方法变更”说明，未正式受理 | 标注 **R10 正式需求变更 RCR-001**：验收方法正式变更为 **AI 辅助评审**（双轮独立 + 第三上下文仲裁 + 一致率统计）；样本 20/阈值 60% 不变 | `docs/architecture/01-requirements.md` L196；`round-10-authorized-verification/reports/01-fr-kgp-01-requirement-change-report.md` |
| 验收标准 AC-601 | 人工抽查准确率 ≥60%（目标，待实测） | 写入 AI 辅助独立交叉评审与 `human_verified=false` | 标注 RCR-001 正式生效；强制披露 `AI_REVIEW != HUMAN_REVIEW`、`human_verified=false`、AI 覆盖比例不是客观准确率、不称真人/专家评审、原历史版本保留 | `docs/planning/acceptance-criteria.md` AC-601 |
| 设计/测试条款 | 功能测试与 20 概念评审分离 | 06 §15.2、11 §15.2 引用 D3 | 06 §15.2 / 11 §15.2 追加 RCR-001 正式变更引用与局限 | `docs/architecture/06-knowledge-graph-design.md` §15.2；`11-testing-evaluation.md` §15.2 |
| 变更记录 | 无 | 无独立 RCR | 新增 `docs/planning/requirement-change-records/RCR-001-fr-kgp-01-ai-assisted-review.md`（含变更前原文、过程、变更后口径、追踪表、强制披露） | RCR-001 |
| 原始评审证据 | 无 | 20 条冻结样本、双轮独立评审、第三上下文仲裁、一致率 18/20 | **保留只读引用，不修改、不重抽样、不重跑原始评审数据** | `round-07-coordination-repairs/reports/06-fr-kgp-01-ai-review-report.md`、`evidence/r7-kgp01-ai-samples.json`（SHA256 `4e3ec014...`）、`evidence/ai-review/r7-ai-review-final.json`（SHA256 `e12aac0b...`） |
| FR-KGP-01 验收口径状态 | 未执行（无真人评审） | 方法未正式受理 | 按正式变更后口径：**满足**（仅表示该方法与冻结证据满足新验收口径；不声称原始人工评审发生） | R10 `reports/01`、`final-status.json` |

**R10 边界声明**：人工评审仍未发生，`human_verified=false`；AI 评审覆盖比例（R7：20/20）不是客观准确率；本节不把 AI 评审等同于真人或专家评审；不改变其他 P0/P1 状态，不代表阶段九或产品最终验收已通过。
