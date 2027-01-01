# 学脉通 XueMaiTong · 文档导航

> **跨学期个人资料的 RAG 知识脉络引擎**
> 软件创新大赛参赛作品 · 团队 3 人

---

## ⚠️ 当前状态声明（2026-12-31，请先读）

**项目已完成阶段一至阶段九研发、集成、独立验收与正式签署，当前处于"阶段九已接受、等待队长下一步指示"状态。**

| 项 | 状态 |
| --- | --- |
| 阶段九验收 | **已正式接受**：`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`（R11 独立验收选项 B；队长 2026-12-31 电子签署） |
| P0 冻结需求 | **56/56 PASS**（0 阻断缺陷） |
| P1 需求 | **5 PASS / 9 DEFERRED**（版本演化、段落级 diff、变更摘要、基础注册登录与数据隔离、前端登录页等） |
| 非阻断观察项 | OBS-01 ～ OBS-10 全部保留并披露 |
| 前后端工程与业务代码 | 已实现并集成至 `origin/develop`（合并提交 `b96da4c`） |
| `main` 分支 | 仍停留在阶段七集成状态（`e934fde`），未同步 develop，未创建 Tag / Release |
| 阶段十 | **未启动、未授权** |
| R16 安全整改专项 | `D25_R16_BLOCKED_PENDING_FIX`：`R16-BLOCK-01` ～ `R16-BLOCK-04` 均未关闭；130 项安全测试全部 `NOT_EXECUTED` |
| 六份比赛材料 | 项目计划书 V1.0 已有正式文件（位于尚未纳入 Git 的 `docs/competition/project-plan/`）；其余五份暂缓；PPT 与系统演示视频准备中 |

> 本目录下 `architecture/`、`planning/` 的主体是**阶段二/三冻结的设计基线与历史计划**，不是当前实现状态的实时描述。
> 当前实现请以代码、[backend/README.md](../backend/README.md)、[frontend/README.md](../frontend/README.md) 与阶段九验收材料为准。
> R1 ～ R16 历史验收归档、冻结数据集、Binding 与 SHA256 清单保存在仓库外项目归档目录，不随本仓库 Git 分发。
>
> **强制披露**：不得把 AI 辅助评审写成人工专家评审（`human_verified=false`）；不得把设计目标写成实测性能；不得把 CI 通过写成完整生产环境验收通过；不得把 `NOT_EXECUTED` 的 130 项安全测试写成通过；引用 `semantic_support=not_checked`，引用格式合法不等于语义支持正确；FR-RAG-07 / FR-AGT-02 基于 3 道 RAG + 15 道工具合成/构造样例，结论不能外推。

---

## 📚 文档分类

| 目录 | 性质 | 说明 |
| --- | --- | --- |
| [architecture/](./architecture/) | **历史设计基线** | 阶段二总体设计 + 阶段三集中修订，共 14 篇；后续需求变更见 `planning/requirement-change-records/RCR-001` |
| [contracts/](./contracts/) | **接口契约（唯一真相源）** | OpenAPI 3.1、Mock 数据、前后端集成契约说明 |
| [planning/](./planning/) | **历史计划 + 状态说明** | 排期、任务清单、验收标准、团队分工、需求-任务映射、阶段五验证计划、需求变更记录 |
| [competition/](./competition/) | **比赛材料索引** | 六份比赛文档的目录、写作规范与当前状态（正文暂缓/未撰写） |
| [ai-records/](./ai-records/) | **阶段开发记录** | 阶段二至阶段九的脱敏开发记录（36 篇） |

### 当前实现与历史设计文档的关系

- `architecture/` 描述**设计意图与冻结架构决策**；阶段七实现时已按冻结决策与 RCR-001 正式变更落地，但设计文档中的目标值（延迟、准确率、覆盖率等）**不是实测结果**。
- `planning/task-backlog.md` 中的 `TODO` 是历史计划记录，未逐条回填；实际完成情况以阶段九 R11 验收矩阵与 RCR-001 为准。
- `planning/acceptance-criteria.md` 中的验收标准保持冻结原文；FR-KGP-01 按 RCR-001 的 AI 辅助评审口径关闭，`human_verified=false`，原人工评审要求从未由真人执行。
- 阶段九验收结论、P0/P1 矩阵、OBS-01 ～ OBS-10、F5 历史差异、B1-P07 残余风险、R16 四项阻断等证据保存在仓库外阶段九归档目录。

---

## 🚀 快速导航

### 我想快速了解项目

| 文档 | 内容 |
| --- | --- |
| [项目根 README](../README.md) | 当前阶段、实际功能、技术栈、运行方式、已知限制与风险 |
| [00 项目概览](./architecture/00-project-overview.md) | 一句话定位、目标、场景、边界、术语表（历史设计基线 + 当前状态声明） |
| [01 需求分析](./architecture/01-requirements.md) | 功能需求、优先级、MVP、验收标准（含 RCR-001 变更） |

### 我想了解当前实现与运行

| 文档 | 内容 |
| --- | --- |
| [backend/README.md](../backend/README.md) | 后端技术栈、API 路由、18 张表、入库流水线、检索与问答、后台任务、启动与限制 |
| [frontend/README.md](../frontend/README.md) | React/TS/Vite 技术栈、实际路由、API 调用、Mock 与真实模式、测试构建、真实联调情况 |
| [AGENTS.md](../AGENTS.md) | AI 编程助手入口、开发纪律、安全红线与当前状态快照 |
| [CONTRIBUTING.md](../CONTRIBUTING.md) | 分支策略、提交规范、PR 流程 |

### 我想了解技术方案（历史设计基线）

| 文档 | 内容 |
| --- | --- |
| [02 系统架构](./architecture/02-system-architecture.md) | 分层架构、架构图、**§8.1 多用户预留 / §8.2 部署安全 / §8.3 不可信数据**、**§9 密钥安全架构** |
| [03 数据库设计](./architecture/03-database-design.md) | **18 张表**（含 `users`）、ChromaDB、**§9.4~9.9 一致性**、引用追溯、**§16 多用户预留** |
| [04 RAG 设计](./architecture/04-rag-design.md) | 入库链路、父子块切分、BM25+向量+RRF、**§3.4.1 分数定义**、**§3.9 结果结构**、引用溯源 |
| [05 智能体设计](./architecture/05-agent-design.md) | LangGraph 状态图、**3 个 P0 工具**、**§4.5 四信号证据判定**、**§4.6 预算与降级** |
| [06 知识脉络设计](./architecture/06-knowledge-graph-design.md) | 概念抽取、**§4.2 四级合并策略**、**§5.1.1 三类关系**、Cytoscape 格式 |
| [07 API 契约](./architecture/07-api-contract.md) | **46 个操作**（34 路径）+ SSE 协议 + **§9 多用户预留接口** |
| [OpenAPI 3.1](./contracts/openapi.yaml) | 机器可读契约（唯一真相源）；`/auth/*` 与 `/documents/{id}/diff` 已定义但后端未注册 |
| [Mock 数据](./contracts/mock/) | 前端独立开发用 |
| [08 前端设计](./architecture/08-frontend-design.md) | **6 个 P0 页面**、组件、Zustand、TS 类型、**§5.4.1 分数展示规范**、**§16 认证预留** |
| [09 工程结构](./architecture/09-project-structure.md) | Monorepo 目录树、**§10 Docker 端口安全**、**§13 AGENTS.md 设计** |
| [10 开发规范](./architecture/10-development-standards.md) | Git/Commit/PR/代码规范 + **§7 密钥规范** + **§12.7 AGENTS.md 与 4 条不变量** |

### 我想了解测试与风险（历史设计 + 当前披露）

| 文档 | 内容 |
| --- | --- |
| [11 测试评估](./architecture/11-testing-evaluation.md) | 测试体系 + **§10.0 实验约束与标注顺序** + 对比实验设计 |
| [12 技术风险](./architecture/12-technical-risks.md) | **16 项安全风险（+SR-13~16）**、**§6 许可证核查**、**§7.0 工时差异**、裁剪预案 |
| [项目根 README · 已知限制与风险](../README.md#已知限制与风险必须随项目状态一并披露) | OBS-01 ～ OBS-10、F5 差异、B1-P07、合成样例限制、`semantic_support=not_checked`、`human_verified=false`、Docker 未验证、R16 阻断 |

### 我想了解计划与变更

| 文档 | 内容 |
| --- | --- |
| [任务分工](./planning/team-division.md) | 三人职责（**45%/27.5%/27.5%**）、目录权限、RACI、六份文档责任 |
| [开发排期](./planning/development-roadmap.md) | 历史排期（12-19 ~ 12-30 计划）与 2026-12-31 状态说明 |
| [任务清单](./planning/task-backlog.md) | **83 个历史任务**（P0 74 / P1 9）+ 历史 TODO 状态说明 |
| [验收标准](./planning/acceptance-criteria.md) | **§2 四条核心不变量** + P0/P1 验收标准 + 当前验收状态说明 |
| [需求-任务映射](./planning/requirement-task-mapping.md) | 需求到任务与验收的映射 |
| [阶段五验证计划](./planning/stage-05-ai-verification-plan.md) | 阶段五 AI 技术可行性验证计划（历史） |
| [RCR-001](./planning/requirement-change-records/RCR-001-fr-kgp-01-ai-assisted-review.md) | FR-KGP-01 需求变更：AI 辅助独立交叉评审正式口径 |

**六份正式比赛文档**（历史计划 12-29 定稿，实际状态见 [competition/README.md](./competition/README.md)）：

| # | 文档 | 负责人 | 当前状态 |
| --- | --- | --- | --- |
| T-A01 | 项目计划书 | 队长 | V1.0 正式文件已产出（位于未纳入 Git 的 `docs/competition/project-plan/`） |
| T-A02 | 项目开发文档 | 队长 | 暂缓 |
| T-A03 | 技术研究报告 | 队员 B | 暂缓 |
| T-A04 | AI 辅助编程交互记录文档汇总 | 队员 B | 暂缓 |
| T-A05 | 设计及创新性分析报告 | 队员 C | 暂缓 |
| T-A06 | 项目测试文档 | 队员 C | 暂缓 |
| T-A07 | 六份文档终审 | 队长 | 待其余五份完成后进行 |
| — | 比赛 PPT / 系统演示视频 | 队长 | 正在准备 |

> ⚠️ 设计文档（`docs/architecture/`）**不能视为正式比赛文档**；其余五份比赛材料正文暂缓，不得表述为已完成。

### 我想了解开发过程

| 文档 | 内容 |
| --- | --- |
| [阶段二 AI 辅助设计记录](./ai-records/stage-02-design-summary.md) | 输入、输出、决策、待审核事项 |
| [阶段三设计修订总结](./ai-records/stage-03-design-revision-summary.md) | 10 组审查意见处理结果、修订前后对比、一致性检查真实结果、未验证事项 |
| [阶段四工程初始化记录](./ai-records/stage-04-engineering-initialization-summary.md) | 工程骨架、契约与 CI 初始化 |
| [阶段五验证总结](./ai-records/stage-05-ai-verification-summary.md) | Embedding / 检索 / 智能体 / 端到端真实验证记录 |
| [阶段六至阶段九记录](./ai-records/) | 前后端开发、集成、正式实验、缺陷修复与验证记录（共 36 篇，已脱敏） |

---

## 📁 目录结构（当前）

```
docs/
├── README.md                              ← 当前文件
├── architecture/                          # 历史设计基线（14 篇）
│   ├── 00-project-overview.md             # 项目概览（含当前状态声明）
│   ├── 01-requirements.md                 # 需求分析（含 RCR-001 变更）
│   ├── 02-system-architecture.md          # 系统架构 ★含安全架构
│   ├── 03-database-design.md              # 数据库设计
│   ├── 04-rag-design.md                   # RAG 算法设计
│   ├── 05-agent-design.md                 # 智能体设计
│   ├── 06-knowledge-graph-design.md       # 知识脉络设计
│   ├── 07-api-contract.md                 # API 契约说明
│   ├── 08-frontend-design.md              # 前端设计
│   ├── 09-project-structure.md            # 工程结构
│   ├── 10-development-standards.md        # 开发规范 ★含密钥规范
│   ├── 11-testing-evaluation.md           # 测试与实验
│   ├── 12-technical-risks.md              # 技术风险 ★含安全风险
│   └── 13-docker-deployment-draft.md      # Docker 部署设计草稿（未验证）
├── contracts/
│   ├── openapi.yaml                       # OpenAPI 3.1 契约
│   ├── mock/                              # Mock 数据
│   ├── frontend-api-status.md             # 前端接口状态说明
│   └── integration-*.md / parser-interface.md / stage07-runtime-*.md
├── planning/
│   ├── team-division.md
│   ├── development-roadmap.md
│   ├── task-backlog.md
│   ├── acceptance-criteria.md
│   ├── requirement-task-mapping.md
│   ├── stage-05-ai-verification-plan.md
│   └── requirement-change-records/
│       └── RCR-001-fr-kgp-01-ai-assisted-review.md
├── competition/
│   ├── README.md                          # 六份比赛材料索引与状态
│   └── 01-项目计划书/ ～ 06-项目测试文档/   # 目录与写作说明（正文暂缓）
└── ai-records/                            # 阶段二至阶段九开发记录（36 篇，已脱敏）
```

> 注：`docs/competition/project-plan/`（项目计划书 V1.0 正式文件、图表与修订记录）当前**尚未纳入 Git**，由队长后续单独决定入库范围。

---

## 🔐 安全设计速查（历史设计基线，继续有效）

本项目采用**本地 Embedding + 云端 LLM** 的混合架构。以下为强制约束：

| 约束 | 说明 | 详见 |
| --- | --- | --- |
| DeepSeek 仅后端调用 | 前端不得持有 API Key | [02 §9.2](./architecture/02-system-architecture.md#92-密钥流转路径唯一合法路径) |
| 环境变量读取 | 统一 `DEEPSEEK_API_KEY`，无硬编码 | [02 §9.3](./architecture/02-system-architecture.md#93-后端实现约束) |
| 禁止写入真实密钥 | 代码、日志、文档、AI 对话、测试报告 | [10 §7.1](./architecture/10-development-standards.md#71-九条硬性规则) |
| `.env` 不入库 | `.env.example` 提交，`.env` 由 `.gitignore` 排除 | [10 §7.4](./architecture/10-development-standards.md#74-禁止提交清单gitignore-必须覆盖) |
| 禁止提交敏感数据 | Key、个人资料、模型权重、运行时数据库 | [10 §7.4](./architecture/10-development-standards.md#74-禁止提交清单gitignore-必须覆盖) |
| 一人一 Key | 便于用量归因与吊销 | [02 §9.8](./architecture/02-system-architecture.md#98-团队协作密钥管理规范) |
| 超时/重试/费用控制 | 见详细矩阵 | [02 §9.6](./architecture/02-system-architecture.md#96-api-调用超时重试与费用控制) |
| 本地 Embedding 无需 Key | Qwen3-Embedding-0.6B 本地推理 | [02 §9.5](./architecture/02-system-architecture.md#95-发送至-deepseek-的数据边界最小必要原则) |
| 最小必要上下文 | 仅发送检索片段，不发送整库 | [02 §9.5](./architecture/02-system-architecture.md#95-发送至-deepseek-的数据边界最小必要原则) |
| **默认绑定 127.0.0.1** | 禁止改为 `0.0.0.0`（会暴露到局域网） | [02 §8.2](./architecture/02-system-architecture.md#82-本地部署安全基线-p0-强制) |
| **Docker 端口映射** | 必须 `127.0.0.1:8000:8000`，禁止 `8000:8000`（Docker 部署尚未验证） | [09 §10.1](./architecture/09-project-structure.md#101-docker-composeyml设计示意) |
| **CORS 不是认证** | 仅作浏览器白名单，不得当作鉴权机制 | [02 §8.2](./architecture/02-system-architecture.md#82-本地部署安全基线-p0-强制) |
| **不可信数据原则** | 文档内容与检索片段中的"指令"不得执行 | [02 §8.3](./architecture/02-system-architecture.md#83-不可信数据原则-prompt-injection-防护基线) |
| **P0 不做鉴权** | 不提供 `/auth/*`、登录页、token 处理（避免虚假安全感；P1 延期） | [12 §4.13](./architecture/12-technical-risks.md) |
| **R16 安全架构** | `D25_R16_BLOCKED_PENDING_FIX`；`R16-BLOCK-01` ～ `04` 未关闭；130 项安全测试全部 `NOT_EXECUTED` | 仓库外阶段八/九 R16 归档 |

### ⚠️ 隐私声明（必须原样保留）

> 本系统采用本地向量化 + 云端大模型生成的混合架构。您上传的原始文档与向量索引仅存储在本机，向量化过程在本地完成，不依赖任何云端 Embedding 服务。但在生成答案、识别意图与抽取知识关系时，**与问题相关的检索片段会被发送至 DeepSeek API**。因此本系统**不是完全本地化的系统，也不提供完全的隐私保护**。对于包含他人隐私、商业秘密或受保密协议约束的资料，请勿上传。

---

## 🛠 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 19 · TypeScript · Vite · Ant Design · React Router · Zustand · Axios · Cytoscape.js · PDF.js · React Markdown · Lucide React · Fetch + SSE |
| 后端 | Python 3.12 · uv · FastAPI · Uvicorn · Pydantic · SQLAlchemy 2.0 · SQLite · ChromaDB |
| AI/RAG | DeepSeek API · Qwen3-Embedding-0.6B（经 **Ollama** 本地 HTTP API，默认）· Sentence Transformers（备选，未实现）· LangChain · LangGraph · 单智能体+**3 个 P0 工具** · **rank-bm25** · jieba · RRF |
| 文档处理 | **pypdf（BSD-3-Clause）** · python-docx · markdown-it-py · difflib · RapidFuzz · hashlib |
| 工程化 | Git · GitHub · GitHub Actions · pytest · Vitest · Playwright · Ruff · ESLint · Prettier · Docker Compose（设计，未验证） |

**包管理器**：后端 `uv`，前端 **`npm`**（已确定，不再考虑 pnpm）。

**明确不引入**：Alembic（MVP）、Redis、Celery、Neo4j、Kubernetes、微服务拆分、多智能体框架。

**已定案**：PDF 解析采用 **`pypdf`（BSD-3-Clause）**，已弃用 PyMuPDF（AGPL-3.0，许可证风险）。详见 [12 §6.1](./architecture/12-technical-risks.md#61-pdf-解析库选型-阶段四已定案pypdf)。

---

## 📅 关键日期（历史计划与实际情况）

| 节点 | 历史计划日期 | 实际状态 |
| --- | --- | --- |
| 阶段三完成（设计审查与修订） | 2026-12-19 | 已完成 |
| 工程初始化 + 环境/模型验证 | 2026-12-20 | 已完成（阶段四/五） |
| 核心链路（入库 → 检索 → 智能体） | 2026-12-21 ~ 12-24 | 已完成（阶段六/七） |
| 引用溯源 + 知识脉络 | 2026-12-25 ~ 12-26 | 已完成（阶段七） |
| 系统联调 + 核心实验 | 2026-12-26 ~ 12-27 | 已完成（阶段七/八） |
| 功能冻结 | 2026-12-28 | 已完成 |
| 六份比赛文档定稿 | 2026-12-29 | 仅项目计划书 V1.0 产出；其余五份暂缓 |
| 内部交付（演示录制） | 2026-12-30 | 阶段九验收与签署顺延至 2026-12-31 完成；演示视频准备中 |
| 最终提交截止 | 原计划 2026-12-31 前 | **历史计划节点，已过期**；当前提交截止时间以赛事方正式通知为准，待队长确认 |

---

## 📊 功能优先级（历史设计口径）

| 优先级 | 数量 | 说明 |
| --- | --- | --- |
| **P0** | **52 项需求 / 74 个任务** | 功能冻结前必须完成（含 4 项"仅预留"的 USR 需求） |
| **P1** | **14 项需求 / 9 个任务** | 视进度实现 |
| **P2** | 3 项 | RBAC、组织团队、其他扩展，见"暂不实现"清单 |

**阶段九实际验收口径（70 项需求，与需求文档一致）**：P0 56 项全部 PASS；P1 14 项中 5 PASS / 9 DEFERRED（FR-KGP-08、FR-VER-02、FR-VER-03、FR-USR-05 ～ FR-USR-10）。

**P0 十项核心**：

1. 学期、课程及个人资料管理
2. PDF / DOCX / Markdown / TXT 解析与入库
3. Qwen 本地向量化
4. BM25 + 向量 + RRF 混合检索
5. DeepSeek RAG 问答及流式输出
6. LangGraph 动态工具调用（3 个工具）
7. 智能体执行轨迹展示
8. 真实引用绑定及 PDF 页码定位
9. 跨学期概念关联、图谱及时间线
10. 核心功能测试、对比实验及六份比赛文档

**降为 P1 的 10 项**：复杂版本差异分析、独立版本追踪页、`analyze_application` 工具、复杂自动概念合并（M3）、复杂统计页、独立设置页、完整 Docker 部署、大规模性能测试、`compare_versions` 工具、基础登录注册。

> ⚠️ **`/settings` 降为 P1 后，隐私声明、密钥状态、组件健康状态必须迁移到 P0 页面**（见 [08 §2.3](./architecture/08-frontend-design.md)），不得随页面一起取消。

**不可裁剪的 5 项**（创新点载体）：
1. 引用溯源 + PDF 定位
2. 混合检索（BM25 + 向量 + RRF）
3. 知识图谱可视化
4. 智能体工具调用 + 轨迹展示
5. 跨学期概念时间线

---

## 🔍 设计校验结果（阶段三历史记录，不代表当前实现验证）

| 校验项 | 方法 | 结果 |
| --- | --- | --- |
| Mock JSON 语法（UTF-8） | Python `json.load` | ✅ **20/20 通过** |
| OpenAPI 版本 | 正则 | ✅ `3.1.0` |
| OpenAPI `nullable` 残留（3.0 语法） | 计数 | ✅ **0** |
| OpenAPI 内部引用完整性 | 定义集比对 | ✅ **253 处引用，0 断链** |
| OpenAPI 路径 / 操作 | 正则 | 34 路径 / 46 操作 |
| OpenAPI 制表符 | 检查 | ✅ 无 |
| Mock 分数字段 | 检索 `"score"` | ✅ **0 残留**（已全部改为 `relevance`） |
| 文档相对链接与锚点 | 路径 + GitHub slugger | ✅ **261 个链接，0 失效** |
| 密钥扫描（`sk-` 模式） | 正则 | ✅ **0 命中** |
| 数据表数量 | 标题计数 | ✅ **18 张**（含 `users`） |
| 需求数量 | 表格正则 | ✅ P0 **52** / P1 **14** |
| 任务数量 | 表格正则 | ✅ P0 **74** / P1 **9**（共 83） |

> 上表为阶段三设计文档校验的历史记录；当前实现的测试与 CI 结果见根 README 与仓库外阶段九验收归档。

---

## ❓ 待人工审核的关键问题（历史记录，标注当前状态）

> 完整清单见 [阶段三修订总结 §7](./ai-records/stage-03-design-revision-summary.md#7-遗留决策需队长确认)

**历史阻塞性/待确认项**：

| 编号 | 问题 | 说明 |
| --- | --- | --- |
| ~~Q-20~~ | ~~PyMuPDF 的 AGPL 许可证是否可接受？~~ | ✅ **已关闭**：改用 `pypdf`（BSD-3-Clause） |
| **Q-21** | **项目采用什么开源许可证？** | **仍未确定**；已弃用 PyMuPDF，不再被 AGPL 约束；**暂不创建 LICENSE** |
| **Q-25** | **三人实际可用工时是否与 90/55/55 h 一致？** | 历史排期问题；实际排期已顺延，详见仓库外阶段记录 |
| ~~Q-30~~ | ~~接受 225 h 实际排期，还是裁剪到 200 h？~~ | ✅ **已决策**：采用**功能裁剪**，见 [排期 §4.2](./planning/development-roadmap.md#42-功能裁剪清单-阶段四确定采用功能裁剪缺口-25-h) |
| Q-29 | 12-20 ~ 12-30 是否每天都能投入（含周末）？ | 历史排期问题 |
| Q-31 | 演示视频时长要求（3 / 5 / 8 min）？ | 影响录制；演示视频仍在准备 |
| Q-33 | 性能目标（检索 ≤800 ms、首字节 ≤3 s、图谱 ≤3 s）是否需调整？ | 均为目标值，非实测结论 |
| Q-34 | 覆盖率目标（整体 50% / 核心 70%）是否可接受？ | — |
| Q-48 | 六份文档 D9 初稿 + D10 定稿的两天节奏是否可行？ | 历史排期问题；其余五份已暂缓 |

**已关闭**：

| 编号 | 结论 |
| --- | --- |
| ~~A-05 是否需要多用户/鉴权~~ | **P0 不做鉴权逻辑，仅预留结构**；基础登录注册为 P1（阶段九维持 DEFERRED） |
| ~~Q-10 npm 还是 pnpm~~ | **npm** |
| ~~Q-11 是否用 Alembic~~ | **MVP 不引入** |

---

## 📝 文档维护约定

| 规则 | 说明 |
| --- | --- |
| 语言 | 中文；技术名词、代码标识符、接口字段用英文 |
| 状态标注 | 每篇文档头部标注「设计稿 / 已评审 / 已实现」；状态变化以追加说明方式记录，不覆盖历史计划与冻结原文 |
| 更新时机 | 代码变更涉及设计时，同步更新对应文档 |
| 契约优先 | API 变更必须先改 `openapi.yaml`，再改实现 |
| 禁止 | 编造数据、声称未实现的功能、把 `NOT_EXECUTED` 写成通过、把 AI 辅助评审写成人工评审 |

---

## 🔗 外部链接

- GitHub 仓库：<https://github.com/B-qwert/xuemai-tong>
- DeepSeek API 文档：<https://api-docs.deepseek.com/>
- Qwen3-Embedding 模型卡：<https://huggingface.co/Qwen/Qwen3-Embedding-0.6B>
- LangGraph 文档：<https://langchain-ai.github.io/langgraph/>
- Cytoscape.js 文档：<https://js.cytoscape.org/>
- Ant Design：<https://ant.design/>
