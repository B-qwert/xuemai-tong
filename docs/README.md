# 学脉通 XueMaiTong · 设计文档

> **跨学期个人资料的 RAG 知识脉络引擎**
> 软件创新大赛参赛作品 · 团队 3 人

---

## ⚠️ 当前状态声明（请先读）

**本仓库当前处于「阶段三：设计审查与集中修订」完成态，等待队长人工审核。**

| 项 | 状态 |
| --- | --- |
| 设计文档 | ✅ 已完成阶段三修订（**待人工审核**） |
| 接口契约 | ✅ 已完成（OpenAPI 3.1 + Mock，已同步四分数与 `relevance`） |
| 业务代码 | ❌ **未编写** |
| 前后端工程 | ❌ **未初始化** |
| 依赖安装 | ❌ **未执行**（uv / torch / rank-bm25 均未安装） |
| 模型下载 | ❌ **未执行** |
| Git 提交 | ❌ **未提交**（仓库仍为空） |
| 实验执行 | ❌ **未执行** |

> 文档中所有性能指标、准确率、召回率均为**目标值**，非实测结果。
> 所有对比实验**尚未执行**，实验报告表格留空。
> 所有 Mock 数据为**虚构示例**，不含真实个人资料与密钥。

**阶段三主要修订**（详见 [阶段三修订总结](./ai-records/stage-03-design-revision-summary.md)）：

| 修订项 | 内容 |
| --- | --- |
| 检索分数语义 | 移除笼统 `score`，拆为 `cosine_similarity` / `cosine_distance` / `bm25_score` / `rrf_score` + `hit_sources` |
| 证据充分性 | 由单阈值改为**四信号判定**（语义强度 / 关键词命中 / 证据有效性 / 覆盖率），`rrf_score` 仅用于排序 |
| BM25 | 自研倒排索引改为 `rank-bm25` + jieba（自研降为 P1） |
| 智能体工具 | P0 由 5 个收敛为 **3 个**；意图识别与首工具选择合并为 1 次 LLM 调用 |
| 概念合并 | 改为 M0/M1/M2/M3 四级；向量相似 ≥0.92 只作候选，**不自动合并** |
| 双存储一致性 | 新增 ready 版本过滤、幂等、重启恢复、删除保护、引用快照、确定性 ID |
| 部署安全 | 默认 `127.0.0.1`、Docker `127.0.0.1:8000:8000`、CORS 非认证、**不可信数据原则** |
| MVP 收敛 | P0 明确为 10 项核心功能，多项降为 P1 |
| 多用户预留 | 新增 `users` 表 + 10 张表 `user_id` + `get_current_user()` 桩（**P0 不做鉴权逻辑**） |
| 六份比赛文档 | 新增 7 个任务（T-A01~A07），12-29 定稿 |

---

## 🚀 快速导航

### 我想快速了解项目

| 文档 | 内容 |
| --- | --- |
| [00 项目概览](./architecture/00-project-overview.md) | 一句话定位、目标、场景、边界、术语表 |
| [01 需求分析](./architecture/01-requirements.md) | 功能需求、优先级、MVP、验收标准 |

### 我想了解技术方案

| 文档 | 内容 |
| --- | --- |
| [02 系统架构](./architecture/02-system-architecture.md) | 分层架构、7 张架构图、**§8.1 多用户预留 / §8.2 部署安全 / §8.3 不可信数据**、**§9 密钥安全架构** |
| [03 数据库设计](./architecture/03-database-design.md) | **18 张表**（含 `users`）、ChromaDB、**§9.4~9.9 一致性**、引用追溯、**§16 多用户预留** |
| [04 RAG 设计](./architecture/04-rag-design.md) | 入库链路、父子块切分、BM25+向量+RRF、**§3.4.1 分数定义**、**§3.9 结果结构**、引用溯源 |
| [05 智能体设计](./architecture/05-agent-design.md) | LangGraph 状态图、**3 个 P0 工具**、**§4.5 四信号证据判定**、**§4.6 预算与降级** |
| [06 知识脉络设计](./architecture/06-knowledge-graph-design.md) | 概念抽取、**§4.2 四级合并策略**、**§5.1.1 三类关系**、Cytoscape 格式 |

### 我想开始写代码

| 文档 | 内容 |
| --- | --- |
| [07 API 契约](./architecture/07-api-contract.md) | **46 个操作**（34 路径）+ SSE 协议 + **§9 多用户预留接口** |
| [OpenAPI 3.1](./contracts/openapi.yaml) | 机器可读契约（唯一真相源） |
| [Mock 数据](./contracts/mock/) | 前端独立开发用 |
| [08 前端设计](./architecture/08-frontend-design.md) | **6 个 P0 页面**、组件、Zustand、TS 类型、**§5.4.1 分数展示规范**、**§16 认证预留** |
| [09 工程结构](./architecture/09-project-structure.md) | Monorepo 目录树、**§10 Docker 端口安全**、**§13 AGENTS.md 设计** |
| [10 开发规范](./architecture/10-development-standards.md) | Git/Commit/PR/代码规范 + **§7 密钥规范** + **§12.7 AGENTS.md 与 4 条不变量** |

### 我想了解测试与风险

| 文档 | 内容 |
| --- | --- |
| [11 测试评估](./architecture/11-testing-evaluation.md) | 测试体系 + **§10.0 实验约束与标注顺序** + 4 组对比实验设计 |
| [12 技术风险](./architecture/12-technical-risks.md) | **16 项安全风险（+SR-13~16）**、**§6 许可证核查**、**§7.0 工时差异**、裁剪预案 |

### 我想了解计划

| 文档 | 内容 |
| --- | --- |
| [任务分工](./planning/team-division.md) | 三人职责（**45%/27.5%/27.5%**）、目录权限、RACI、六份文档责任 |
| [开发排期](./planning/development-roadmap.md) | 12-19 ~ 12-30 逐日计划、**§4.1 工时差异分析（225 h vs 200 h）** |
| [任务清单](./planning/task-backlog.md) | **83 个任务**（P0 74 / P1 9）+ **§3 六份比赛文档专章** |
| [验收标准](./planning/acceptance-criteria.md) | **§2 四条核心不变量** + P0/P1 分组验收 + 安全清单 |

**六份正式比赛文档**（12-29 定稿，队长终审）：

| # | 文档 | 负责人 |
| --- | --- | --- |
| T-A01 | 项目计划书 | 队长 |
| T-A02 | 项目开发文档 | 队长 |
| T-A03 | 技术研究报告 | 队员 B |
| T-A04 | AI 辅助编程交互记录文档汇总 | 队员 B |
| T-A05 | 设计及创新性分析报告 | 队员 C |
| T-A06 | 项目测试文档 | 队员 C |
| T-A07 | 六份文档终审 | 队长 |

> ⚠️ 设计文档（`docs/architecture/`）**不能视为正式比赛文档已完成**，需重新组织为面向评审的叙事结构，并填入真实实验与测试数据。

### 我想了解设计过程

| 文档 | 内容 |
| --- | --- |
| [阶段二 AI 辅助设计记录](./ai-records/stage-02-design-summary.md) | 输入、输出、决策、待审核事项 |
| [**阶段三设计修订总结**](./ai-records/stage-03-design-revision-summary.md) | **10 组审查意见处理结果、修订前后对比、一致性检查真实结果、未验证事项** |

---

## 📁 目录结构

```
docs/
├── README.md                              ← 当前文件
├── architecture/                          # 总体设计（14 篇）
│   ├── 00-project-overview.md             # 项目概览
│   ├── 01-requirements.md                 # 需求分析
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
│   └── 12-technical-risks.md              # 技术风险 ★含安全风险
├── contracts/
│   ├── openapi.yaml                       # OpenAPI 3.1 契约
│   └── mock/                              # Mock 数据（20 个 JSON + 说明）
│       ├── README.md
│       ├── index.ts
│       ├── health.json
│       ├── stats.json
│       ├── settings.json
│       ├── semesters.json
│       ├── courses.json
│       ├── documents.json
│       ├── document-detail.json
│       ├── upload-response.json
│       ├── tasks.json
│       ├── search-response.json
│       ├── chat-response.json
│       ├── sse-events.json
│       ├── sessions.json
│       ├── session-detail.json
│       ├── citations.json
│       ├── graph.json
│       ├── graph-concepts.json
│       ├── diff.json
│       ├── agent-run.json
│       └── errors.json
├── planning/
│   ├── team-division.md
│   ├── development-roadmap.md
│   ├── task-backlog.md
│   └── acceptance-criteria.md
└── ai-records/
    ├── stage-02-design-summary.md
    └── stage-03-design-revision-summary.md      ← 阶段三修订总结
```

---

## 🔐 安全设计速查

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
| **Docker 端口映射** | 必须 `127.0.0.1:8000:8000`，禁止 `8000:8000` | [09 §10.1](./architecture/09-project-structure.md#101-docker-composeyml设计示意) |
| **CORS 不是认证** | 仅作浏览器白名单，不得当作鉴权机制 | [02 §8.2](./architecture/02-system-architecture.md#82-本地部署安全基线-p0-强制) |
| **不可信数据原则** | 文档内容与检索片段中的"指令"不得执行 | [02 §8.3](./architecture/02-system-architecture.md#83-不可信数据原则-prompt-injection-防护基线) |
| **P0 不做鉴权** | 不提供 `/auth/*`、登录页、token 处理（避免虚假安全感） | [12 §4.13](./architecture/12-technical-risks.md) |

### ⚠️ 隐私声明（必须原样保留）

> 本系统采用本地向量化 + 云端大模型生成的混合架构。您上传的原始文档与向量索引仅存储在本机，向量化过程在本地完成，不依赖任何云端 Embedding 服务。但在生成答案、识别意图与抽取知识关系时，**与问题相关的检索片段会被发送至 DeepSeek API**。因此本系统**不是完全本地化的系统，也不提供完全的隐私保护**。对于包含他人隐私、商业秘密或受保密协议约束的资料，请勿上传。

---

## 🛠 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 19 · TypeScript · Vite · Ant Design · React Router · Zustand · Axios · Cytoscape.js · PDF.js · React Markdown · Lucide React · Fetch + SSE |
| 后端 | Python 3.12 · uv · FastAPI · Uvicorn · Pydantic · SQLAlchemy 2.0 · SQLite · ChromaDB |
| AI/RAG | DeepSeek API · Qwen3-Embedding-0.6B（经 **Ollama** 本地 HTTP API，默认）· Sentence Transformers（备选）· LangChain · LangGraph · 单智能体+**3 个 P0 工具** · **rank-bm25** · jieba · RRF |
| 文档处理 | **pypdf（BSD-3-Clause）** · python-docx · markdown-it-py · difflib · RapidFuzz · hashlib |
| 工程化 | Git · GitHub · GitHub Actions · pytest · Vitest · Playwright · Ruff · ESLint · Prettier · Docker Compose |

**包管理器**：后端 `uv`，前端 **`npm`**（已确定，不再考虑 pnpm）。

**明确不引入**：Alembic（MVP）、Redis、Celery、Neo4j、Kubernetes、微服务拆分、多智能体框架。

**已定案**：PDF 解析采用 **`pypdf`（BSD-3-Clause）**，已弃用 PyMuPDF（AGPL-3.0，许可证风险）。详见 [12 §6.1](./architecture/12-technical-risks.md#61-pdf-解析库选型-阶段四已定案pypdf)。

---

## 📅 关键日期

| 节点 | 日期 |
| --- | --- |
| 阶段三完成（设计审查与修订） | 2026-12-19 |
| 工程初始化 + 环境/模型验证 | 2026-12-20 |
| 核心链路（入库 → 检索 → 智能体） | 2026-12-21 ~ 12-24 |
| 引用溯源 + 知识脉络 | 2026-12-25 ~ 12-26 |
| 系统联调 + 核心实验 | 2026-12-26 ~ 12-27 |
| **功能冻结** | **2026-12-28** |
| **六份比赛文档定稿** | **2026-12-29** |
| **内部交付（演示录制）** | **2026-12-30** |
| 最终提交 | 2026-12-31 前 |

---

## 📊 功能优先级

| 优先级 | 数量 | 说明 |
| --- | --- | --- |
| **P0** | **52 项需求 / 74 个任务** | 功能冻结前必须完成（含 4 项"仅预留"的 USR 需求） |
| **P1** | **14 项需求 / 9 个任务** | 视进度实现 |
| **P2** | 3 项 | RBAC、组织团队、其他扩展，见"暂不实现"清单 |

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

**P0 核心闭环**：建学期 → 传资料 → 自动解析入库 → 自然语言提问 → 混合检索 → 智能体编排 → 带引用回答 → 点击引用定位 PDF → 跨学期知识图谱。

**降为 P1 的 10 项**：复杂版本差异分析、独立版本追踪页、`analyze_application` 工具、复杂自动概念合并（M3）、复杂统计页、独立设置页、完整 Docker 部署、大规模性能测试、`compare_versions` 工具、基础登录注册。

> ⚠️ **`/settings` 降为 P1 后，隐私声明、密钥状态、组件健康状态必须迁移到 P0 页面**（见 [08 §2.3](./architecture/08-frontend-design.md)），不得随页面一起取消。

**不可裁剪的 5 项**（创新点载体）：
1. 引用溯源 + PDF 定位
2. 混合检索（BM25 + 向量 + RRF）
3. 知识图谱可视化
4. 智能体工具调用 + 轨迹展示
5. 跨学期概念时间线

---

## 🔍 设计校验结果（阶段三实际执行）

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

**未执行**（环境缺依赖）：

- OpenAPI 语义校验（需 `openapi-spec-validator`）
- YAML 解析校验（需 `PyYAML`）
- Mock 与 schema 的机器校验（需 `ajv`）
- 任何代码级测试、性能测试、对比实验

> 完整校验方法与结果见 [阶段三修订总结 §8](./ai-records/stage-03-design-revision-summary.md#8-一致性检查的真实结果)。

---

## ❓ 待人工审核的关键问题

> 完整清单见 [阶段三修订总结 §7](./ai-records/stage-03-design-revision-summary.md#7-遗留决策需队长确认)

**阻塞性（开发前必须确认）**：

| 编号 | 问题 | 说明 |
| --- | --- | --- |
| ~~Q-20~~ | ~~PyMuPDF 的 AGPL 许可证是否可接受？~~ | ✅ **已关闭**：改用 `pypdf`（BSD-3-Clause） |
| **Q-21** | **项目采用什么开源许可证？** | **仍未确定**；已弃用 PyMuPDF，不再被 AGPL 约束；**暂不创建 LICENSE** |
| **Q-25** | **三人实际可用工时是否与 90/55/55 h 一致？** | 阻塞排期 |
| ~~Q-30~~ | ~~接受 225 h 实际排期，还是裁剪到 200 h？~~ | ✅ **已决策**：采用**功能裁剪**，见 [排期 §4.2](./planning/development-roadmap.md#42-功能裁剪清单-阶段四确定采用功能裁剪缺口-25-h) |
| Q-29 | 12-20 ~ 12-30 是否每天都能投入（含周末）？ | 阻塞排期 |
| Q-31 | 演示视频时长要求（3 / 5 / 8 min）？ | 影响录制 |
| Q-33 | 性能目标（检索 ≤800 ms、首字节 ≤3 s、图谱 ≤3 s）是否需调整？ | 均为目标值 |
| Q-34 | 覆盖率目标（整体 50% / 核心 70%）是否可接受？ | — |
| Q-48 | 六份文档 D9 初稿 + D10 定稿的两天节奏是否可行？ | — |

**已关闭**：

| 编号 | 结论 |
| --- | --- |
| ~~A-05 是否需要多用户/鉴权~~ | **P0 不做鉴权逻辑，仅预留结构**；基础登录注册为 P1 |
| ~~Q-10 npm 还是 pnpm~~ | **npm** |
| ~~Q-11 是否用 Alembic~~ | **MVP 不引入** |

---

## 📝 文档维护约定

| 规则 | 说明 |
| --- | --- |
| 语言 | 中文；技术名词、代码标识符、接口字段用英文 |
| 状态标注 | 每篇文档头部标注「设计稿 / 已评审 / 已实现」 |
| 更新时机 | 代码变更涉及设计时，同步更新对应文档 |
| 契约优先 | API 变更必须先改 `openapi.yaml`，再改实现 |
| 禁止 | 编造数据、声称未实现的功能 |

---

## 🔗 外部链接

- GitHub 仓库：<https://github.com/B-qwert/xuemai-tong>
- DeepSeek API 文档：<https://api-docs.deepseek.com/>
- Qwen3-Embedding 模型卡：<https://huggingface.co/Qwen/Qwen3-Embedding-0.6B>
- LangGraph 文档：<https://langchain-ai.github.io/langgraph/>
- Cytoscape.js 文档：<https://js.cytoscape.org/>
- Ant Design：<https://ant.design/>
