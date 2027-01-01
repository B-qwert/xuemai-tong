# 00 项目概览（Project Overview）

> 文档状态：历史设计基线（阶段二总体设计，阶段三修订；后续需求变更见 RCR-001）
> 所属阶段：阶段二 · 项目总体设计（历史设计基线）
> 最后更新：2026-12-31（仅更新阶段标注与状态声明；总体架构设计内容保持冻结基线，未改动）
> 维护人：队长（lead）

---

## 1. 项目基本信息

| 项目 | 内容 |
| --- | --- |
| 正式名称 | 学脉通——跨学期个人资料的RAG知识脉络引擎 |
| 英文名称 | XueMaiTong |
| 仓库 | https://github.com/B-qwert/xuemai-tong |
| 项目类型 | 软件创新大赛参赛作品 |
| 团队规模 | 3 人（队长 1 人 + 队员 2 人，队员无编程基础，依赖 AI 辅助开发） |
| 功能冻结 | 2026-12-28 |
| 内部交付 | 2026-12-30 |
| 最终提交 | 2026-12-31 前 |
| 当前阶段（2026-12-31） | 阶段九已完成并正式接受：`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`（P0 56/56 PASS；P1 5 PASS / 9 DEFERRED；阶段十未启动、未授权） |

> 项目正式名称已确定，任何文档、代码、界面文案均不得擅自更改。智能体（Agent）是本项目的内部关键技术模块，不改变项目"跨学期个人资料 RAG 知识脉络引擎"的定位。

---

## 2. 一句话定位

**学脉通** 把一名大学生四年间散落在不同学期、课程、文件夹中的课件、笔记与文献，变成一个可以用自然语言提问、可以沿时间轴追溯、并且每句回答都能点回原文页码的个人知识脉络系统。

它不是"文档问答 Demo"，而是**以"跨学期"为第一等公民**的知识组织系统：时间维度（学期）、结构维度（课程）、语义维度（概念）三者同时参与检索与推理。

---

## 3. 问题定义

### 3.1 真实痛点

1. **资料孤岛**：同一门课的资料在 `大二上/数据结构/`，相关的前置课资料在 `大一下/程序设计基础/`，学生复习时无法关联。
2. **检索失效**：文件名检索只能命中"叫什么"，无法命中"讲了什么"。
3. **知识断层**：学生知道"这个概念我学过"，但说不清"在哪门课、哪个学期、哪一页学过"。
4. **重复劳动**：每次复习都要重新通读，无法复用历史理解。
5. **版本混乱**：同一份课件老师改了 3 版，学生不知道差异在哪、以哪版为准。

### 3.2 现有方案的不足

| 方案 | 不足 |
| --- | --- |
| 网盘 / 本地文件夹 | 仅文件名与目录结构，无语义 |
| 通用笔记软件（Notion 等） | 依赖手工建立双链，学生不会维护 |
| 通用 AI 问答（ChatGPT 上传文件） | 单文件、单轮、无学期维度、引用不可定位、无法跨资料推理 |
| 校园课程平台 | 以课程为单位封闭，跨学期不可见 |

### 3.3 本项目的差异化

- **时间轴是检索的一等维度**：学期不是标签，而是参与召回、重排、脉络构建的结构化约束。
- **证据可核验**：每个引用由后端检索结果绑定，指向 `document_version + chunk + page`，模型无权凭空生成引用编号。
- **知识脉络而非知识列表**：输出"概念 → 出现于哪些学期的哪些文档 → 与哪些概念构成前置/应用关系"的图结构。
- **智能体而非固定流水线**：按问题类型动态选择工具（检索 / 脉络追踪 / 版本比较 / 定位 / 应用分析），并展示可公开的执行轨迹。

---

## 4. 建设目标

### 4.1 总目标

构建一个可在单机（含中端笔记本 GPU）运行、可在比赛现场完整演示的个人跨学期知识管理系统，具备：统一资料管理 → 结构化解析入库 → 混合检索 → 智能体编排 → 引用溯源 → 脉络可视化 的完整闭环。

### 4.2 分目标

| 编号 | 目标 | 可验证形式 |
| --- | --- | --- |
| G1 | 跨学期资料统一管理 | 学期/课程/文档三级结构，文档可归属、可筛选、可版本化 |
| G2 | 自然语言历史知识检索 | 输入问题，返回 Top-K 相关片段，附学期/课程/页码 |
| G3 | 跨课程跨学期概念关联 | 图谱中同一概念可跨 ≥2 个学期、≥2 门课程出现并被连线 |
| G4 | 历史知识复用 | 回答中显式区分"历史资料中的表述"与"模型的归纳" |
| G5 | 版本变化追踪 | 同一文档两版本可对比，输出差异段落与变更摘要 |
| G6 | 可核验引用 | 每条引用可跳转到原 PDF 对应页码并高亮片段 |
| G7 | 智能体动态工具调用 | 不同问题触发不同工具序列，轨迹可在前端展开查看 |
| G8 | 知识脉络可视化 | Cytoscape.js 渲染学期-课程-文档-概念四类节点及关系边 |

### 4.3 非目标（明确不做）

- 不做多用户社交 / 分享 / 协作编辑。
- 不做公网 SaaS 部署与账号体系（本地单用户，无鉴权，仅在文档中说明边界）。
- 不做多模态（图片 OCR、音频转写）。
- 不做多智能体协作框架（LangGraph 单智能体 + 多工具）。
- 不做分布式向量库、不做图数据库（Neo4j）、不做消息队列。

---

## 5. 目标用户

| 用户画像 | 描述 | 核心诉求 |
| --- | --- | --- |
| 主用户：在校本科生（大二~大四） | 已积累 2~3 年课程资料，面临考研/保研/项目复习 | 快速找回"我学过什么、在哪学的" |
| 次用户：考研/保研备考学生 | 需要跨学期串联专业课知识 | 前置知识链路、概念对比 |
| 场景用户：课程助教 / 学习小组长 | 需要整理多版本课件 | 版本差异、资料归档 |
| 评审用户：大赛评委 | 5~8 分钟内理解创新点 | 演示路径清晰、证据可核验 |

> 本项目为**单用户本地系统**，不做账号体系；文档中的"用户"均指本机使用者。

---

## 6. 核心使用场景

### S1 跨学期概念追溯（演示主场景）

> 学生问："我在大三上学机器学习时用到的梯度下降，最早是在哪门课学的？"

系统行为：`analyze_intent` 识别为"概念溯源" → 调用 `trace_knowledge` → 跨学期召回该概念的全部出现位置 → 按学期排序 → 生成时间线回答 → 附 3 条可点击引用 + 图谱高亮路径。

### S2 面向当前问题的历史复用

> "这次数据结构课设要做最短路径，我以前学过的相关内容能直接用吗？"

系统行为：`search_knowledge`（当前课程上下文）+ `analyze_application`（历史资料可复用性分析）→ 输出"可复用要点 + 差异点 + 引用"。

### S3 课件版本对比（R7 D1：MVP 降级为检索；`compare_versions` 为 P1/DEFERRED）

> "这门课第 3 版课件比第 1 版多了什么？"

系统行为（R7 D1 = A，替代旧愿景式描述）：MVP/P0 **不实现** `compare_versions`；用户比较两个版本的意图由 `search_knowledge` 分别检索两版本内容并区分引用版本降级处理（05 §5.3）。`compare_versions` 的段落级 diff、变更摘要与新增/删除片段引用仅作为 P1/DEFERRED 目标保留（T-511、AC-903，未实现时标注“未实现”）；演示与验收不得声称已交付该 P0 工具。

### S4 原文定位核验

> 评委质疑某条结论，点击引用编号 → 右侧抽屉打开 PDF 并跳到第 42 页高亮对应段落。

### S5 知识脉络浏览

> 打开"知识脉络"页 → 选择"操作系统"课程 → 看到该课程概念与"计算机组成原理""数据结构"的概念连线 → 点击边查看证据片段。

### S6 资料入库

> 上传 12 个 PDF/DOCX → 自动解析、切分、向量化 → 列表显示处理进度与状态 → 失败项可重试。

---

## 7. 系统边界

### 7.1 系统内（In Scope）

- 学期 / 课程 / 文档 / 文档版本 的 CRUD。
- PDF、DOCX、Markdown、TXT 四类文件的解析、切分、向量化、入库。
- 本地 Qwen3-Embedding-0.6B 向量化。
- BM25 + 向量 + RRF 混合检索，支持学期/课程过滤。
- DeepSeek API 调用（意图识别、关系抽取、答案生成）。
- LangGraph 单智能体 + 5 工具编排。
- 引用记录、原文定位、PDF 页码跳转。
- 概念抽取、关系构建、图谱查询与可视化。
- 智能体执行轨迹记录与前端展示。
- 文档版本比较。

### 7.2 系统外（Out of Scope）

- 用户注册、登录、权限、多租户。
- 公网部署、HTTPS 证书、域名。
- 移动端原生 App。
- 云端 Embedding 服务。
- 实时协作、评论、分享链接。
- OCR / 手写识别 / 公式识别。
- 自动爬取教务系统或网盘。

### 7.3 外部依赖边界

| 依赖 | 边界说明 |
| --- | --- |
| DeepSeek API | 唯一外部网络依赖；不可用时系统降级为"纯检索模式"（见 05-agent-design.md §9） |
| Qwen3-Embedding-0.6B | 本地模型权重，首次运行需下载（约 1.2 GB，**本阶段不下载**） |
| 本地文件系统 | 原始文档存储，路径规则见 03-database-design.md §7 |
| 浏览器 | Chrome/Edge 最新版，需支持 SSE 与 PDF.js |

---

## 8. 技术栈总览（已确定，不得擅自替换）

| 层 | 技术 |
| --- | --- |
| 前端 | React 19、TypeScript、Vite、Ant Design、React Router、Zustand、Axios、Cytoscape.js、PDF.js、React Markdown、Lucide React、Fetch + SSE |
| 后端 | Python 3.12、uv、pyproject.toml、uv.lock、FastAPI、Uvicorn、Pydantic、SQLAlchemy 2.0、SQLite、ChromaDB |
| AI/RAG | DeepSeek API、Qwen/Qwen3-Embedding-0.6B（本地）、PyTorch、Transformers、Sentence Transformers、LangChain、LangGraph、单智能体+多工具、BM25、jieba、RRF |
| 文档处理 | **pypdf**（BSD-3-Clause）、python-docx、markdown-it-py、difflib、RapidFuzz、hashlib |
| 工程化 | Git、GitHub、GitHub Actions、pytest、Vitest、Playwright、Ruff、ESLint、Prettier、Docker Compose |

**允许补充的轻量依赖（需说明原因）**：

| 依赖 | 原因 | 风险 |
| --- | --- | --- |
| `sse-starlette` 或手写 `StreamingResponse` | FastAPI 原生 SSE 支持不完整；优先手写 `StreamingResponse`，避免额外依赖 | 低 |
| `python-multipart` | FastAPI 处理 `multipart/form-data` 上传的必需依赖 | 低 |
| `rank-bm25` 或自研 BM25 | 中文 BM25 需自定义分词，倾向自研（约 80 行），避免依赖锁死 | 低 |
| `python-dotenv` | 读取 `.env` 环境变量 | 低 |
| `tenacity`（可选） | DeepSeek API 重试退避 | 可用标准库 `asyncio` 实现，非必需 |
| `alembic`（可选） | SQLite 迁移；若表结构在冻结前稳定，可用 `create_all` + 手写迁移脚本替代 | 中 |

**明确禁止引入**：Redis、Celery、Neo4j、Kubernetes、消息队列、微服务拆分、多智能体协作框架（AutoGen/CrewAI 等）。

---

## 9. 文档体系与阅读顺序

```
docs/
├── README.md                       # 统一导航入口
├── architecture/                   # 总体设计（本目录）
│   ├── 00-project-overview.md      # ← 当前文档
│   ├── 01-requirements.md
│   ├── 02-system-architecture.md
│   ├── 03-database-design.md
│   ├── 04-rag-design.md
│   ├── 05-agent-design.md
│   ├── 06-knowledge-graph-design.md
│   ├── 07-api-contract.md
│   ├── 08-frontend-design.md
│   ├── 09-project-structure.md
│   ├── 10-development-standards.md
│   ├── 11-testing-evaluation.md
│   └── 12-technical-risks.md
├── contracts/
│   ├── openapi.yaml                # OpenAPI 3.1 契约（唯一接口真相源）
│   └── mock/                       # 前端 Mock 数据
├── planning/
│   ├── team-division.md
│   ├── development-roadmap.md
│   ├── task-backlog.md
│   └── acceptance-criteria.md
└── ai-records/
    └── stage-02-design-summary.md
```

**推荐阅读顺序**：

1. 想快速理解项目 → `00-project-overview.md`
2. 想知道做什么 → `01-requirements.md`
3. 想知道怎么搭 → `02-system-architecture.md`
4. 想知道数据长什么样 → `03-database-design.md`
5. 想知道接口怎么调 → `07-api-contract.md` + `contracts/openapi.yaml`
6. 想开始写代码 → `09-project-structure.md` + `10-development-standards.md` + 自己模块的详细设计

---

## 10. 术语表

| 术语 | 英文 / 标识符 | 定义 |
| --- | --- | --- |
| 学期 | `semester` | 时间维度容器，如"2024-2025学年第一学期" |
| 课程 | `course` | 归属于某学期的一门课 |
| 文档 | `document` | 逻辑文档，可有多个版本 |
| 文档版本 | `document_version` | 某次上传的具体文件快照，携带哈希与解析状态 |
| 文本块 | `chunk` | 切分后的检索单元，分父块/子块两级 |
| 知识概念 | `concept` | 规范化后的知识点实体 |
| 知识关系 | `relation` | 概念之间的关系（相关/前置/应用/演化） |
| 引用 | `citation` | 回答中的证据指针，绑定 chunk → version → page |
| 智能体 | `agent` | LangGraph 驱动的单智能体，含工具调用能力 |
| 执行轨迹 | `agent_run` / `agent_step` | 一次问答中智能体的节点与工具调用记录 |
| 混合检索 | hybrid retrieval | BM25 + 向量 + RRF 融合 |
| RRF | Reciprocal Rank Fusion | 倒数排名融合算法 |
| 脉络 | knowledge graph / lineage | 跨学期概念关系图 |

---

## 11. 状态声明（历史原文与当前状态）

### 11.1 阶段二历史声明（保留为历史记录）

> 以下为阶段二（2026-12-19）撰写本文件时的原始状态声明，仅作历史记录，**不代表当前状态**：

- 本文件及 `docs/` 下全部文档当时均为"设计稿"，不代表任何功能已经实现。
- 仓库当时为**空仓库**（`git log` 无提交），`docs/` 为首次创建的目录。
- 当时未编写任何业务代码、未安装依赖、未下载模型、未初始化前后端工程。
- 文档中出现的性能数字、准确率、召回率等指标，除明确标注"目标值"外，均为**待实验验证的目标**，不得引用为已取得成果。
- 所有"创新点"当时均为**待验证假设**，验证方案见 `11-testing-evaluation.md`。

### 11.2 当前状态声明（2026-12-31 追加）

- 项目已完成阶段一至阶段九研发、集成、独立验收与正式签署；阶段九结论为 **`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`**（P0 56/56 PASS；P1 5 PASS / 9 DEFERRED；0 阻断缺陷；OBS-01 ～ OBS-10 保留披露）。
- 当前实现见代码、`backend/README.md`、`frontend/README.md`；本文件第 1 ～ 10 节保留阶段二/三冻结的总体设计基线，不因实现进展而改写。
- **强制披露**：`human_verified=false`（FR-KGP-01 为 AI 辅助评审，不是真人/专家评审）；引用 `semantic_support=not_checked`；B1-P07 为已披露的非阻断残余模型风险；FR-RAG-07 / FR-AGT-02 基于合成/构造样例；F5 3 个 Chroma `length.bin` 差异为已知历史基线；设计文档中的性能指标为目标值而非实测；Docker 生产部署尚未验证；CI 通过不等于完整生产环境验收通过。
- **R16 安全整改专项**：`D25_R16_BLOCKED_PENDING_FIX`，`R16-BLOCK-01` ～ `R16-BLOCK-04` 未关闭，130 项安全测试全部 `NOT_EXECUTED`。
- 阶段十**未启动、未授权**；`main` 仍停留在阶段七集成状态，当前正式开发分支为 `origin/develop`（PR #19 合并提交 `b96da4c`）。

---

## 12. 相关文档

- [01 需求分析](./01-requirements.md)
- [02 系统总体架构](./02-system-architecture.md)
- [12 技术风险分析](./12-technical-risks.md)
- [文档导航](../README.md)
