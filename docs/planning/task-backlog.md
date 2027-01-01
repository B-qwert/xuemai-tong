# 任务清单（Task Backlog）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19（阶段三修订）
> 上游：[开发排期](./development-roadmap.md)、[任务分工](./team-division.md)
> 下游：[验收标准](./acceptance-criteria.md)
> **本清单中所有任务状态均为 `TODO`（未开始）。本阶段未编写任何业务代码。**

> ### 📌 历史状态说明（2026-12-31 追加，不覆盖历史 TODO 记录）
>
> - 本文档是**阶段三的历史任务清单**，表中 `TODO` 为当时的计划状态记录，**不逐条回填**；保留原始编号、优先级、日期与工时依据。
> - 实际完成情况以阶段九 R11 验收矩阵与需求变更记录为准：P0 **56/56 PASS**；P1 14 项中 **5 PASS / 9 DEFERRED**；0 阻断缺陷；OBS-01 ～ OBS-10 保留披露；阶段九结论 `STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`（队长 2026-12-31 电子签署）。
> - FR-KGP-01 按 [RCR-001](./requirement-change-records/RCR-001-fr-kgp-01-ai-assisted-review.md) 的 AI 辅助评审口径关闭：`human_verified=false`，**不是**真人/专家评审，20/20 为固定合成样本的 AI 覆盖率而非客观准确率，原人工评审要求从未由真人执行。
> - P1 9 项（FR-KGP-08、FR-VER-02/03、FR-USR-05 ～ FR-USR-10）维持 DEFERRED；阶段十未启动、未授权；R16 安全整改 `D25_R16_BLOCKED_PENDING_FIX`，`R16-BLOCK-01` ～ `R16-BLOCK-04` 均未关闭，130 项安全测试全部 `NOT_EXECUTED`。
> - 引用 `semantic_support=not_checked`（引用格式/版本合法不等于语义支持正确）；FR-RAG-07 / FR-AGT-02 基于合成/构造样例。
> - 其余五份比赛材料暂缓；项目计划书 V1.0 已有正式文件（位于尚未纳入 Git 的 `docs/competition/project-plan/`）。

---

## 1. 任务编号规则

| 前缀 | 领域 |
| --- | --- |
| `T-0XX` | 工程与基础设施 |
| `T-1XX` | 数据库与模型 |
| `T-2XX` | 资料管理（学期/课程/文档） |
| `T-3XX` | 文档解析与入库 |
| `T-4XX` | RAG 检索 |
| `T-5XX` | 智能体 |
| `T-6XX` | 知识脉络 |
| `T-7XX` | 引用与溯源 |
| `T-8XX` | 前端 |
| `T-9XX` | 测试、评估、文档、交付 |
| `T-A0X` | **六份正式比赛文档** |

---

## 2. 任务总览

| 编号 | 任务 | 负责人 | 优先级 | 日期 | 工时 | 状态 |
| --- | --- | --- | --- | --- | --- | --- |
| T-001 | 安装 uv 并初始化后端工程 | 队长 | P0 | 12-20 | 4 | TODO |
| T-002 | 初始化前端工程（npm） | 队员 C | P0 | 12-20 | 4 | TODO |
| T-003 | `.gitignore` / `.env.example` / `.editorconfig` | 队长 | P0 | 12-20 | 1 | TODO |
| T-004 | **创建 `AGENTS.md`**（按 09 §13 草案） | 队长 | P0 | 12-20 | 1 | TODO |
| T-005 | **验证 V-01/V-02/V-03（阻塞性）** | 队长 | P0 | 12-20 | 3 | TODO |
| T-006 | CI 工作流配置 | 队长 | P1 | 12-26 | 1 | TODO |
| T-101 | SQLAlchemy 模型（**18 张表，含 users**） | 队长 | P0 | 12-21 | 5 | TODO |
| T-102 | Pydantic Schemas | 队长 | P0 | 12-21 | 2 | TODO |
| T-103 | 数据库初始化与 WAL 配置 | 队长 | P0 | 12-21 | 1 | TODO |
| T-104 | **`get_current_user()` 桩 + `user_id` 默认值注入** | 队长 | P0 | 12-21 | 1 | TODO |
| T-201 | 学期 CRUD API | 队长 | P0 | 12-21 | 1.5 | TODO |
| T-202 | 课程 CRUD API | 队长 | P0 | 12-21 | 1.5 | TODO |
| T-203 | 文档上传 API + 哈希去重 | 队长 | P0 | 12-22 | 3 | TODO |
| T-204 | 文档列表/详情/删除 API | 队长 | P0 | 12-22 | 2 | TODO |
| T-205 | 处理任务状态 API | 队长 | P0 | 12-22 | 1 | TODO |
| T-301 | PDF 解析器 | 队员 B | P0 | 12-21 | 4 | TODO |
| T-302 | DOCX 解析器 | 队员 B | P0 | 12-22 | 1.5 | TODO |
| T-303 | Markdown 解析器 | 队员 B | P0 | 12-22 | 1 | TODO |
| T-304 | TXT 解析器 | 队员 B | P0 | 12-22 | 1 | TODO |
| T-305 | 文本清洗 | 队员 B | P0 | 12-21 | 2 | TODO |
| T-306 | 父子块切分器（确定性 chunk_id） | 队长 | P0 | 12-22 | 2 | TODO |
| T-307 | 入库流水线（含幂等 + 启动自检） | 队长 | P0 | 12-22 | 5 | TODO |
| T-308 | 解析器单元测试 | 队员 B | P0 | 12-22 | 1.5 | TODO |
| T-401 | EmbeddingService（单例） | 队长 | P0 | 12-23 | 3 | TODO |
| T-402 | ChromaDB 封装（ready 三层过滤） | 队长 | P0 | 12-23 | 2 | TODO |
| T-403 | **`rank-bm25` + jieba 封装** | 队长 | P0 | 12-23 | 1.5 | TODO |
| T-404 | RRF 融合（保留四分数） | 队长 | P0 | 12-23 | 1.5 | TODO |
| T-405 | 混合检索器 | 队长 | P0 | 12-23 | 1 | TODO |
| T-406 | 检索 API（含分数字段） | 队长 | P0 | 12-23 | 1 | TODO |
| T-407 | RRF/BM25 单元测试 | 队长 | P0 | 12-23 | 1 | TODO |
| T-501 | LangGraph 状态图与节点（意图+首工具合并） | 队长 | P0 | 12-24 | 5 | TODO |
| T-502 | 工具基类与注册表 | 队长 | P0 | 12-24 | 1 | TODO |
| T-503 | `search_knowledge` 工具 | 队长 | P0 | 12-24 | 1 | TODO |
| T-504 | `trace_knowledge` 工具 | 队长 | P0 | 12-24 | 1.5 | TODO |
| T-505 | `locate_source` 工具 | 队长 | P0 | 12-24 | 1 | TODO |
| T-506 | 工具调用适配器（**L1 + L2 必须，L3 最小**） | 队长 | P0 | 12-24 | 2 | TODO |
| T-507 | **调用预算控制（LLM≤3，答案保留 1）** | 队长 | P0 | 12-24 | 1.5 | TODO |
| T-508 | SSE 流式输出 | 队长 | P0 | 12-24 | 1 | TODO |
| T-509 | 降级路径（额度/工具/超时） | 队长 | P0 | 12-24 | 1.5 | TODO |
| T-510 | 轨迹记录 | 队长 | P0 | 12-24 | 1 | TODO |
| T-511 | `compare_versions` 工具 | 队长 | **P1** | 视进度 | 2 | TODO（R7 D1 确认 P1/DEFERRED；不属 P0 验收，本轮不实现） |
| T-512 | `analyze_application` 工具 | 队长 | **P1** | 视进度 | 3 | TODO |
| T-601 | 概念抽取（LLM） | 队长 | P0 | 12-25 | 2 | TODO |
| T-602 | 概念规范化与合并（**仅 M0/M1**；M2/M3 已裁剪，见 C-02） | 队长 | P0 | 12-25 | 1.5 | TODO |
| T-603 | 关系构建（**7 种关系**；共现/向量 2 来源，`applied_in` 与 LLM 来源已裁剪，见 C-07/C-11） | 队长 | P0 | 12-25 | 2 | TODO |
| T-604 | 图谱查询 API | 队长 | P0 | 12-26 | 1.5 | TODO |
| T-605 | 概念时间线 API | 队长 | P0 | 12-26 | 1 | TODO |
| T-606 | 概念抽取提示词调优 | 队员 B | P0 | 12-25 | 2 | TODO |
| T-701 | 上下文构建与引用编号 | 队长 | P0 | 12-25 | 2 | TODO |
| T-702 | **引用校验（幻觉引用率=0）** | 队长 | P0 | 12-25 | 1.5 | TODO |
| T-703 | 引用 API | 队长 | P0 | 12-25 | 1 | TODO |
| T-704 | **证据充分性四信号判定** | 队长 | P0 | 12-25 | 2 | TODO |
| T-801 | 前端路由与布局（P0 六页面） | 队员 C | P0 | 12-20 | 4 | TODO |
| T-802 | 通用组件库 | 队员 C | P0 | 12-21 | 3 | TODO |
| T-803 | 首页概览（**含隐私提示 + 系统状态**） | 队员 C | P0 | 12-21 | 3 | TODO |
| T-804 | 资料管理页 | 队员 C | P0 | 12-22 | 4 | TODO |
| T-805 | 上传对话框与进度 | 队员 C | P0 | 12-22 | 2 | TODO |
| T-806 | 智能问答页布局 | 队员 C | P0 | 12-23 | 4 | TODO |
| T-807 | 消息组件与 Markdown | 队员 C | P0 | 12-23 | 2 | TODO |
| T-808 | SSE 解析与 chatStore | 队员 C | P0 | 12-24 | 4 | TODO |
| T-809 | 执行轨迹面板 | 队员 C | P0 | 12-24 | 2 | TODO |
| T-810 | 引用抽屉与 PDF.js | 队员 C | P0 | 12-25 | 5 | TODO |
| T-811 | **相关度定性标签组件** | 队员 C | P0 | 12-25 | 1 | TODO |
| T-812 | 知识脉络页与 Cytoscape | 队员 C | P0 | 12-26 | 5 | TODO |
| T-813 | 版本追踪页 | 队员 C | **P1** | 视进度 | 4 | TODO |
| T-814 | 系统设置页 | 队员 C | **P1** | 视进度 | 2 | TODO |
| T-815 | 响应式与视觉打磨 | 队员 C | P1 | 12-27 | 2 | TODO |
| T-816 | 登录/注册页 + 路由守卫 | 队员 C | **P1** | 视进度 | 12 | TODO |
| T-901 | 样例资料准备 | 队员 B | P0 | 12-20 | 3 | TODO |
| T-902 | 评估数据集构建（30~50 条） | 队员 B | P0 | 12-23 | 4 | TODO |
| T-903 | **评估数据集标注（双人，先于实验）** | 队员 B | P0 | 12-24 | 4 | TODO |
| T-904 | 实验二：混合检索对比（**P0 核心**） | 队员 B | P0 | 12-25 | 4 | TODO |
| T-905 | 实验三：智能体对比（**P0 核心**） | 队员 B | P0 | 12-26 | 4 | TODO |
| T-906 | 实验四：跨学期对比（**P0 核心**） | 队员 B | P0 | 12-27 | 3 | TODO |
| T-907 | 实验一：切分对比（**P1，小样本**） | 队员 B | P1 | 12-26 | 2 | TODO |
| T-908 | 前端单元测试 | 队员 C | P1 | 12-29 | 2 | TODO |
| T-909 | E2E 测试（**4 条**核心路径；已裁剪，见 C-10） | 队员 C | P0 | 12-27 | 4 | TODO |
| T-910 | 演示数据脚本 | 队长 | P0 | 12-27 | 2 | TODO |
| T-911 | 演示脚本与彩排 | 队长 | P0 | 12-28 | 2 | TODO |
| T-912 | 演示视频录制 | 队长 | P0 | 12-30 | 3 | TODO |
| T-913 | README 与部署文档 | 队长 | P0 | 12-29 | 1 | TODO |
| T-914 | 安全自查（含 4 条不变量） | 队长 | P0 | 12-28 | 1.5 | TODO |
| T-915 | 全局一致性检查（文档 vs 实现） | 队长 | P0 | 12-28 | 1.5 | TODO |
| **T-A01** | **项目计划书**（队长） | 队长 | P0 | 12-29 | 3 | TODO |
| **T-A02** | **项目开发文档**（队长） | 队长 | P0 | 12-29 | 3 | TODO |
| **T-A03** | **技术研究报告**（队员 B） | 队员 B | P0 | 12-29 | 3 | TODO |
| **T-A04** | **AI 辅助编程交互记录汇总**（队员 B） | 队员 B | P0 | 12-29 | 2 | TODO |
| **T-A05** | **设计及创新性分析报告**（队员 C） | 队员 C | P0 | 12-29 | 3 | TODO |
| **T-A06** | **项目测试文档**（队员 C） | 队员 C | P0 | 12-29 | 2 | TODO |
| **T-A07** | **六份文档终审**（队长） | 队长 | P0 | 12-29 | 1 | TODO |

**统计**（本表实际行数）：共 **83 个任务**；P0 = **74**，P1 = **9**。

> 其中含 7 个六份比赛文档任务（T-A01~A07，均为 P0），详见 §3。

---

## 3. 六份正式比赛文档（★ 本次新增，独立小节）

### 3.1 为什么单列

设计文档（`docs/architecture/`）**不能直接视为正式比赛文档已完成**。六份正式文档需要：
- 面向评审的叙事结构（不是设计说明书）
- 真实数据（实验结果、测试结果、AI 交互记录）
- 统一的排版与封面

### 3.2 六份文档清单

| 编号 | 文档 | 负责人 | 依赖 | 产出路径 | 工时 |
| --- | --- | --- | --- | --- | --- |
| T-A01 | **项目计划书** | 队长 | 需求、排期、分工 | `docs/reports/01-项目计划书.md` | 3 |
| T-A02 | **项目开发文档** | 队长 | 架构、API、数据库 | `docs/reports/02-项目开发文档.md` | 3 |
| T-A03 | **技术研究报告** | 队员 B | 四组实验结果 | `docs/reports/03-技术研究报告.md` | 3 |
| T-A04 | **AI 辅助编程交互记录文档** | 队员 B | 全员 AI 记录 | `docs/reports/04-AI辅助编程交互记录.md` | 2 |
| T-A05 | **设计及创新性分析报告** | 队员 C | 前端设计、创新点论证 | `docs/reports/05-设计及创新性分析报告.md` | 3 |
| T-A06 | **项目测试文档** | 队员 C | 测试用例、E2E 结果 | `docs/reports/06-项目测试文档.md` | 2 |
| T-A07 | **六份文档终审** | 队长 | 以上六份 | — | 1 |

### 3.3 每份文档的内容要求

#### T-A01 项目计划书（队长）

| 章节 | 内容来源 |
| --- | --- |
| 项目背景与意义 | 00 §1-2 |
| 目标与创新点 | 00 §2、04 §4.3 |
| 功能范围（P0/P1/P2） | 01 §7 |
| 技术路线 | 02 §1 |
| 团队分工与工时 | team-division |
| 进度计划 | development-roadmap |
| 风险与应对 | 12 §2-4 |
| 预期成果 | 01 §9 |

#### T-A02 项目开发文档（队长）

| 章节 | 内容来源 |
| --- | --- |
| 系统架构 | 02（含图） |
| 数据库设计 | 03（含 ER 图） |
| API 接口 | 07 + openapi.yaml |
| 核心算法 | 04/05/06 |
| 前端设计 | 08 |
| 部署与运行 | 09 §10、README |
| 开发规范 | 10 |

#### T-A03 技术研究报告（队员 B）

| 章节 | 内容来源 | 状态 |
| --- | --- | --- |
| 研究问题 | 04 §4 | ✅ 可写 |
| 方法设计 | 04/05/06 | ✅ 可写 |
| 实验设计 | 11 §10 | ✅ 可写 |
| **实验结果** | `evaluation/results/` | ⬜ **待实测** |
| **结果分析** | 实测数据 | ⬜ **待实测** |
| 局限性 | 如实说明 | ✅ 可写 |

> ⚠️ **禁止**在结果未测出前编造数据。若某实验未完成，报告中必须写明"未执行"并说明原因。

#### T-A04 AI 辅助编程交互记录（队员 B 汇总）

| 要求 | 说明 |
| --- | --- |
| 来源 | 全员 `docs/ai-records/` 下的记录 |
| 内容 | 每条的：日期、任务、使用的 AI 工具、输入上下文、输出、人工修改、验证方式 |
| 脱敏 | **必须**删除真实密钥、真实个人资料、真实文件路径 |
| 真实性 | 必须来自真实交互，**不得**事后编造 |
| 格式 | 统一模板，按日期或按模块组织 |

#### T-A05 设计及创新性分析报告（队员 C）

| 章节 | 内容来源 |
| --- | --- |
| 设计理念与用户场景 | 00 §3、01 §3 |
| 界面设计与交互 | 08（含截图） |
| 创新点分析 | 04 §4.3（I1-I4） |
| 与现有方案对比 | 04 §4.2（D1-D7） |
| 设计取舍说明 | 02 ADR、08 §15 |

#### T-A06 项目测试文档（队员 C）

| 章节 | 内容来源 |
| --- | --- |
| 测试策略 | 11 §1 |
| 单元测试 | `pytest` 结果 |
| API 测试 | `tests/api/` |
| 前端测试 | `vitest` 结果 |
| E2E 测试 | `playwright` 结果 + 截图 |
| 性能测试 | 11 §9 记录 |
| **测试结论** | 覆盖率、通过率（**如实**） |

### 3.4 依赖与时间安排

```mermaid
graph LR
    A["D8 12-27<br/>实验完成"] --> C["T-A03 技术研究报告"]
    B["D9 12-28<br/>初稿"] --> D["D10 12-29<br/>定稿"]
    C --> D
    E["全员 ai-records"] --> F["T-A04 AI 记录汇总"]
    F --> D
    G["E2E 完成"] --> H["T-A06 测试文档"]
    H --> D
    D --> I["T-A07 终审"]
```

| 日期 | 动作 |
| --- | --- |
| D8（12-27） | 实验数据齐全，可开始写结果章节 |
| D9（12-28） | 六份文档**初稿** |
| D10（12-29） | 六份文档**定稿** + 终审 |

### 3.5 明确声明

> **本阶段（阶段三设计修订）不编写任何正式比赛文档**。上表仅安排任务与内容来源。
> 当前 `docs/reports/` 目录**不存在**，将在阶段四创建。
> 设计文档可作为素材，但**不等于**正式文档已完成。

---

## 4. 任务详情（P0 关键任务）

### T-005 验证 V-01/V-02/V-03（阻塞性）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-20 |
| 前置 | T-001 |
| 工时 | 3 h |
| 优先级 | **P0（阻塞性，失败则全线调整）** |

**输入**：
- [05 §8 工具调用验证方案](../architecture/05-agent-design.md#8-deepseek-工具调用兼容性验证方案)
- [12 §5 待验证事项](../architecture/12-technical-risks.md#5-技术不确定性清单待验证)

**输出**：
- `scripts/verify_environment.py`
- 验证记录（写入 `docs/ai-records/`）

**允许修改的目录**：`scripts/`、`docs/ai-records/`

**验收标准**：
1. V-01：记录 Qwen3-Embedding-0.6B 的**实际向量维度**与最大序列长度。
2. V-02：记录 8 GB 显存下可稳定运行的 `batch_size` 上限。
3. V-03：记录 DeepSeek 是否支持原生 function calling，明确采用 L1/L2/L3 哪一级。
4. 若 L1 不可用，验证 L2（JSON 模式）可用。
5. **不记录任何真实 API Key**。

**测试方式**：
```bash
uv run python scripts/verify_environment.py
```

---

### T-004 创建 `AGENTS.md`

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-20 |
| 前置 | T-003 |
| 工时 | 1 h |
| 优先级 | P0 |

**输入**：[09 §13.3 内容草案](../architecture/09-project-structure.md#133-内容草案阶段四据此创建)

**输出**：项目根目录 `AGENTS.md`（≤ 200 行）

**允许修改的目录**：项目根目录

**验收标准**：
1. 包含 §13.2 规定的 9 个部分。
2. 项目名称逐字正确。
3. 含 4 条核心不变量。
4. 含"禁止引入"技术清单。
5. 长度 ≤ 200 行。

**测试方式**：人工核对 9 个部分齐全；`wc -l AGENTS.md` ≤ 200。

---

### T-101 SQLAlchemy 模型（18 张表）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-21 |
| 前置 | T-001 |
| 工时 | 5 h |
| 优先级 | P0 |

**输入**：[03 §3](../architecture/03-database-design.md#3-表结构详细定义)

**输出**：`backend/app/models/` 下模型文件，覆盖 **18 张表**（含 `users`）

**允许修改的目录**：`backend/app/models/`、`backend/app/core/database.py`

**验收标准**：
1. 18 张表全部创建，字段名、类型、约束与文档一致。
2. **10 张业务表含 `user_id` 字段**（见 03 §16.3）。
3. `users` 表插入 1 行默认用户。
4. 外键关系正确（`PRAGMA foreign_keys=ON` 生效）。
5. 唯一约束与索引与文档一致。
6. 无 `lazy` 隐式加载导致的 N+1。

**测试方式**：
```bash
uv run python -c "from app.core.database import engine; from app.models import Base; Base.metadata.create_all(engine)"
uv run python -c "from app.core.database import engine; print(len(engine.dialect.get_table_names(engine.connect())))"
# 应输出 18
```

---

### T-306 父子块切分器（确定性 ID）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-22 |
| 前置 | T-101 |
| 工时 | 2 h |
| 优先级 | P0 |

**输入**：[04 §2.5](../architecture/04-rag-design.md)、[03 §6.4 确定性 ID](../architecture/03-database-design.md#64-确定性-id-生成规则-硬约束可重复生成)

**输出**：`backend/app/rag/chunker.py`

**允许修改的目录**：`backend/app/rag/chunker.py`、`backend/tests/unit/test_chunker.py`

**验收标准**：
1. 子块必有 `parent_id`，父块 `parent_id=None`。
2. 父块 ≤ 1600 字符（超长段落除外）。
3. 子块 300~500 字符，重叠 80 字符。
4. 代码块不被从中间切断。
5. **`chunk_id` 确定性**：同一 `(version_id, chunk_index, type)` 连续 1000 次生成结果一致。
6. **`chunk_id` 不含模型信息**（换 Embedding 模型不影响）。
7. 单测覆盖：正常文本、超长段落、代码块、空文本、纯空白。

**测试方式**：
```bash
uv run pytest tests/unit/test_chunker.py -v
```

---

### T-307 入库流水线（幂等 + 启动自检）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-22 |
| 前置 | T-203, T-306 |
| 工时 | 5 h |
| 优先级 | P0 |

**输入**：
- [03 §9.4-9.7 一致性约束](../architecture/03-database-design.md)
- [04 §2 入库链路](../architecture/04-rag-design.md)

**输出**：
- `backend/app/services/ingestion_service.py`
- `backend/app/core/startup.py`（重启自检）

**允许修改的目录**：`backend/app/services/`、`backend/app/core/`

**验收标准**：
1. **幂等**：同一文件连续入库 3 次，`chunks` 行数与 `chunk_id` 集合完全一致。
2. **只有 ready 参与检索**：入库中（`embedding` 状态）的版本不被检索到。
3. **失败无残留**：模拟向量化中断，DB 无残留 chunk，Chroma 无残留向量。
4. **重启自检**：构造中断任务 → 重启 → 任务标记 `failed`，残留清理干净。
5. 事务边界符合 03 §9.3。

**测试方式**：
```bash
uv run pytest tests/unit/test_ingestion.py -v
# 手动：上传 → kill 进程 → 重启 → 检查任务状态
```

---

### T-403 `rank-bm25` + jieba 封装

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-23 |
| 前置 | T-101 |
| 工时 | 1.5 h |
| 优先级 | P0 |

**输入**：[04 §3.3](../architecture/04-rag-design.md)

**输出**：`backend/app/rag/bm25.py`、`backend/app/rag/tokenizer.py`

**允许修改的目录**：`backend/app/rag/`

**验收标准**：
1. 使用 `rank-bm25` 的 `BM25Okapi`，不自研倒排索引。
2. 分词用 `jieba.cut_for_search`（索引）/ `jieba.cut`（查询）。
3. 支持按 `semester_id`/`course_id` 缩小候选集后再打分。
4. 返回 `bm25_score`（**不是** `score`）与 `bm25_rank`。
5. 单测覆盖：中文查询、英文查询、混合查询、空查询。

**测试方式**：
```bash
uv run pytest tests/unit/test_bm25.py -v
```

---

### T-404 RRF 融合（保留四分数）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-23 |
| 前置 | T-403 |
| 工时 | 1.5 h |
| 优先级 | P0 |

**输入**：[04 §3.5 RRF](../architecture/04-rag-design.md)、[04 §3.9 结果结构](../architecture/04-rag-design.md)

**输出**：`backend/app/rag/fusion.py`

**允许修改的目录**：`backend/app/rag/fusion.py`、`backend/tests/unit/test_fusion.py`

**验收标准**：
1. 公式正确：`score = Σ w_r / (k + rank_r)`。
2. **返回结构保留 `cosine_similarity` / `cosine_distance` / `bm25_score` / `rrf_score` 四个字段**。
3. 单测覆盖：双路命中、单路命中、同分排序、空输入、k 值影响。
4. 同分时"双路命中优先，再按向量排名"。
5. **代码中无任何把 `rrf_score` 转百分比或"可信度"的逻辑**。

**测试方式**：
```bash
uv run pytest tests/unit/test_fusion.py -v
```

---

### T-507 调用预算控制

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-24 |
| 前置 | T-501 |
| 工时 | 1.5 h |
| 优先级 | P0 |

**输入**：[05 §4.6.1 预算分配](../architecture/05-agent-design.md#461-调用预算分配-必须为答案生成保留额度)

**输出**：`backend/app/agent/budget.py`

**允许修改的目录**：`backend/app/agent/`

**验收标准**：
1. `llm_call_count` 上限 3，`tool_call_count` 上限 6。
2. **答案生成保留 1 次**：剩余额度 ≤ 1 时，只有 `purpose="answer"` 可调用。
3. **所有实际 HTTP 请求计入**：包括 SDK 自动重试与降级路径的请求。
4. 额度耗尽抛 `BudgetExceededError`，由智能体捕获降级。
5. 单测覆盖：正常、额度耗尽、答案保留、重试计入。

**测试方式**：
```bash
uv run pytest tests/unit/test_budget.py -v
```

---

### T-702 引用校验（幻觉引用率=0）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-25 |
| 前置 | T-701 |
| 工时 | 1.5 h |
| 优先级 | P0（**核心不变量 INV-1**） |

**输入**：[04 §3.8.4 引用编号绑定](../architecture/04-rag-design.md)

**输出**：`backend/app/rag/citation_validator.py`

**允许修改的目录**：`backend/app/rag/citation_validator.py`、`backend/tests/unit/test_citation_validator.py`

**验收标准**：
1. 答案中所有 `[n]` 的 n 必须在合法集合内，否则被剥离。
2. 返回清洗后文本与实际使用的编号列表。
3. 单测覆盖：合法编号、非法编号、重复编号、无编号、边界编号（0、负数、超大）。
4. **幻觉引用率为 0**（严格断言）。
5. 剥离后的答案文本不出现空角标 `[]`。

**测试方式**：
```bash
uv run pytest tests/unit/test_citation_validator.py -v
```

---

### T-704 证据充分性四信号判定

| 项 | 内容 |
| --- | --- |
| 负责人 | 队长 |
| 日期 | 2026-12-25 |
| 前置 | T-404, T-405 |
| 工时 | 2 h |
| 优先级 | P0 |

**输入**：[05 §4.5](../architecture/05-agent-design.md#45-证据充分性判定规则)

**输出**：`backend/app/agent/evidence.py`

**允许修改的目录**：`backend/app/agent/`

**验收标准**：
1. 实现四信号：`semantic_strength`、`keyword_hit`、`evidence_validity`、`coverage`。
2. **不使用 `rrf_score` 做阈值比较**（只用于排序）。
3. 支持 `strong_single`（单条高质量证据通过）。
4. 证据不足时返回 `insufficient_evidence`，**不生成引用**。
5. 阈值全部来自配置（可调），代码中无硬编码魔法数字。
6. 单测覆盖：空证据、单强证据、多弱证据、全部失效证据、高覆盖低相似。

**测试方式**：
```bash
uv run pytest tests/unit/test_evidence.py -v
```

---

### T-301 PDF 解析器（队员 B 首个任务）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队员 B |
| 日期 | 2026-12-21 |
| 前置 | T-001（队长提供 `base.py` 骨架） |
| 工时 | 4 h |
| 优先级 | P0 |

**输入**：
- [04 §2.3.1](../architecture/04-rag-design.md)
- 队长提供的 `backend/app/parsers/base.py` 骨架

**输出**：`backend/app/parsers/pdf_parser.py`

**允许修改的目录**：`backend/app/parsers/pdf_parser.py`

**验收标准**：
1. 返回 `ParsedDocument`，含 `paragraphs[]`，每段有 `text`、`page`（1 基）、`section`。
2. 页码与 PDF 实际页码一致（抽样 3 个文档核对）。
3. 加密 PDF 抛出 `ParseEncryptedError`。
4. 无文本层 PDF 抛出 `ParseNoTextLayerError`。
5. 页眉页脚被过滤（在 3 个文档上验证）。

**测试方式**：
```bash
uv run pytest tests/unit/test_parsers.py::test_pdf -v
```

**AI 使用提示**：向 AI 提供 `AGENTS.md` + `base.py` + `04 §2.3.1` 内容，要求实现 `parse(path) -> ParsedDocument`。

---

### T-801 前端路由与布局（队员 C 首个任务）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队员 C |
| 日期 | 2026-12-20 |
| 前置 | T-002 |
| 工时 | 4 h |
| 优先级 | P0 |

**输入**：[08 §2.1 路由表](../architecture/08-frontend-design.md#21-路由表)

**输出**：
- `frontend/src/App.tsx`
- `frontend/src/layouts/MainLayout.tsx`、`ChatLayout.tsx`
- `frontend/src/pages/` 下 **P0 六页面**占位 + 404

**允许修改的目录**：`frontend/src/`

**验收标准**：
1. P0 六个路由可访问（`/dashboard`、`/library`、`/library/documents/:id`、`/chat`、`/chat/:id`、`/graph`）+ 404。
2. **不创建** `/versions`、`/settings`、`/login`（P1）。
3. 侧边导航可切换页面。
4. 无 TypeScript 错误（`tsc --noEmit`）。
5. 无 ESLint 错误。

**测试方式**：
```bash
cd frontend && npm run dev
npm run typecheck && npm run lint
```

---

### T-808 SSE 解析与 chatStore

| 项 | 内容 |
| --- | --- |
| 负责人 | 队员 C |
| 日期 | 2026-12-24 |
| 前置 | T-807 |
| 工时 | 4 h |
| 优先级 | P0（最复杂的前端任务） |

**输入**：
- [08 §5.5 SSE 状态机](../architecture/08-frontend-design.md)
- [08 §11.4 SSE 事件类型](../architecture/08-frontend-design.md)
- [07 §4.3 前端解析实现](../architecture/07-api-contract.md)

**输出**：
- `frontend/src/api/sse.ts`
- `frontend/src/stores/chatStore.ts`
- `frontend/src/api/mock/sse-player.ts`

**允许修改的目录**：`frontend/src/api/`、`frontend/src/stores/`

**验收标准**：
1. `fetch` + `ReadableStream` 正确解析 SSE（含跨 chunk 分割）。
2. **10 种事件**均有 handler。
3. 状态机正确迁移（idle → connecting → streaming → completed）。
4. 支持 `AbortController` 取消。
5. 用 `sse-events.json` 回放，界面正确渲染。
6. **`citation` 事件的 `relevance` 字段正确映射到定性标签**（不显示数字）。

**测试方式**：
```bash
VITE_USE_MOCK=true npm run dev
# 手动：发送问题，观察流式渲染、轨迹、相关度标签
npm run test -- sse
```

---

### T-811 相关度定性标签组件

| 项 | 内容 |
| --- | --- |
| 负责人 | 队员 C |
| 日期 | 2026-12-25 |
| 前置 | T-810 |
| 工时 | 1 h |
| 优先级 | P0（**核心不变量 INV-4**） |

**输入**：[08 §5.4.1 分数展示规范](../architecture/08-frontend-design.md)

**输出**：`frontend/src/components/citation/RelevanceTag.tsx`

**允许修改的目录**：`frontend/src/components/`

**验收标准**：
1. 显示"相关度高/中/低"文字标签，**不显示任何百分比**。
2. **不显示 `rrf_score`、`cosine_similarity` 的原始数值**（生产构建）。
3. 调试面板仅在 `VITE_SHOW_DEBUG_PANEL=true` 时渲染，且必须附"非可信度"说明。
4. 生产构建产物中 `grep "rrf_score"` 无展示逻辑。

**测试方式**：
```bash
npm run build && grep -r "rrf_score" dist/ || echo "PASS: 无 rrf_score 展示"
```

---

### T-903 评估数据集标注（先于实验）

| 项 | 内容 |
| --- | --- |
| 负责人 | 队员 B |
| 日期 | 2026-12-24 |
| 前置 | T-902 |
| 工时 | 4 h |
| 优先级 | **P0（阻塞实验）** |

**输入**：[11 §10.0.2 标注管理](../architecture/11-testing-evaluation.md)

**输出**：
- `evaluation/datasets/v1/qrels.jsonl`
- `evaluation/datasets/v1/META.json`（含 `split: tune/test`）

**允许修改的目录**：`evaluation/datasets/`

**验收标准**：
1. **双人独立标注**，记录一致性 Kappa。
2. 标注以**原文段落**为单位（不是 chunk），符合 §10.0.1。
3. `META.json` 标记 20% 为 `test`，80% 为 `tune`。
4. 数据集**冻结**，标注完成后不得修改（如需修改则升版本）。
5. **标注完成前，不得启动 T-904/905/906 正式实验**。

**测试方式**：
```bash
python -c "import json; print(sum(1 for _ in open('evaluation/datasets/v1/qrels.jsonl', encoding='utf-8')))"
```

---

## 5. 任务依赖图

```mermaid
graph TB
    T001["T-001 后端工程"] --> T005["T-005 环境验证"]
    T001 --> T101["T-101 模型(18表)"]
    T101 --> T102["T-102 Schemas"]
    T101 --> T104["T-104 用户桩"]
    T102 --> T201["T-201/202 学期课程"]
    T201 --> T203["T-203 上传"]
    T203 --> T307["T-307 入库流水线"]
    T301["T-301 PDF解析"] --> T307
    T307 --> T401["T-401 Embedding"]
    T401 --> T405["T-405 混合检索"]
    T403["T-403 rank-bm25"] --> T404["T-404 RRF"]
    T404 --> T405
    T405 --> T501["T-501 LangGraph"]
    T501 --> T503["T-503~505 三工具"]
    T501 --> T507["T-507 预算控制"]
    T503 --> T701["T-701 上下文"]
    T701 --> T702["T-702 引用校验"]
    T404 --> T704["T-704 证据判定"]
    T501 --> T601["T-601 概念抽取"]
    T601 --> T603["T-603 关系构建"]
    T603 --> T604["T-604 图谱API"]

    T002["T-002 前端工程"] --> T801["T-801 路由(P0六页)"]
    T801 --> T802["T-802 通用组件"]
    T802 --> T803["T-803 首页+隐私"]
    T802 --> T806["T-806 问答页"]
    T806 --> T808["T-808 SSE"]
    T808 --> T809["T-809 轨迹"]
    T810["T-810 引用抽屉"] --> T811["T-811 相关度标签"]
    T812["T-812 图谱页"]

    T902["T-902 查询集"] --> T903["T-903 标注(阻塞)"]
    T903 --> T904["T-904 实验二"]
    T903 --> T905["T-905 实验三"]
    T903 --> T906["T-906 实验四"]
    T904 --> TA03["T-A03 技术研究报告"]
    T905 --> TA03
    T906 --> TA03
```

---

## 6. 状态说明

| 状态 | 含义 |
| --- | --- |
| `TODO` | 未开始 |
| `WIP` | 进行中 |
| `REVIEW` | 待评审 |
| `DONE` | 已完成并通过验收 |
| `CUT` | 已裁剪（附原因） |
| `BLOCKED` | 阻塞（附原因） |

> **当前所有任务均为 `TODO`**。本阶段只做设计修订，未开始任何开发任务。

---

## 7. 每日任务分配汇总

| 日期 | 队长任务 | 队员 B 任务 | 队员 C 任务 |
| --- | --- | --- | --- |
| 12-20 | T-001, T-003, T-004, T-005 | T-901 | T-002, T-801 |
| 12-21 | T-101, T-102, T-103, T-104, T-201, T-202 | T-301, T-305 | T-802, T-803 |
| 12-22 | T-203, T-204, T-205, T-306, T-307 | T-302, T-303, T-304, T-308 | T-804, T-805 |
| 12-23 | T-401, T-402, T-403, T-404, T-405, T-406, T-407 | T-902 | T-806, T-807 |
| 12-24 | T-501 ~ T-510 | T-903 | T-808, T-809 |
| 12-25 | T-601, T-602, T-603, T-701, T-702, T-703, T-704 | T-904, T-606 | T-810, T-811 |
| 12-26 | T-604, T-605, 联调 | T-905, T-907 | T-812 |
| 12-27 | 修复, T-910, 实验四协助 | T-906, 结果整理 | T-909, T-815 |
| 12-28 | T-911, T-914, T-915 | T-A03 初稿, T-A04 初稿 | T-A06 初稿, 修复 |
| 12-29 | T-A01, T-A02, T-A07, T-913 | T-A03 定稿, T-A04 定稿 | T-A05 定稿, T-A06 定稿 |
| 12-30 | T-912, 交付核对 | 归档, 校对 | 演示验证, 截图 |

---

## 8. 工时汇总

| 成员 | P0 任务工时 | P1 任务工时 | 排期计入 | 预算 | 差异 |
| --- | --- | --- | --- | --- | --- |
| 队长 | 103.5 | 6 | 103.5 | 90 | **+13.5** |
| 队员 B | 59.5 | 2 | 59.5 | 55 | **+4.5** |
| 队员 C | 62 | 20 | 62 | 55 | **+7** |
| **合计** | **225** | **28** | **225** | **200** | **+25** |

> **差异说明**：见 [roadmap §4.1](./development-roadmap.md#41-与-200-h-预算的差异分析-必须如实说明)。需队长决策采用"提高预算"还是"裁剪功能"，**不得**通过修改数字掩盖。

---

## 9. 相关文档

- [开发排期](./development-roadmap.md)
- [任务分工](./team-division.md)
- [验收标准](./acceptance-criteria.md)
- [需求分析](../architecture/01-requirements.md)
- [09 §13 AGENTS.md 设计](../architecture/09-project-structure.md#13-agentsmd-设计要求-本阶段只设计不创建文件)
