# 学脉通——跨学期个人资料的RAG知识脉络引擎

> 把学生跨学期的课程资料变成**可溯源、可串联、可追问**的个人知识脉络。

高数笔记、线代课件、机器学习讲义散落在不同学期。同一个"梯度下降"可能在四门课讲过，但你记不清哪门课、哪一页。通用 AI 能给答案，却指不回你自己的原始资料。

学脉通把个人课程资料建成本地知识库，用**混合检索**找到相关片段，让大模型**只依据这些片段**回答，并标注**可点击的来源页码**。

## 当前状态（2026-12-31）

| 项 | 状态 |
| --- | --- |
| 阶段九验收 | 已完成并正式接受：`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`（R11 独立验收选项 B；队长 2026-12-31 电子签署） |
| P0 冻结需求 | **56/56 PASS**（0 项阻断缺陷） |
| P1 需求 | **5 PASS / 9 DEFERRED**（版本演化/段落 diff/变更摘要、基础注册登录与数据隔离、前端登录页等 9 项延期） |
| 非阻断观察项 | OBS-01 ～ OBS-10 全部保留并披露（详见下文"已知限制与风险"） |
| 当前正式开发分支 | `develop`（PR #19 合并提交 `b96da4cd09ee28c49a9ab21b1db503afff5d7fdb`） |
| `main` 分支 | 仍停留在阶段七集成状态（`e934fdeb35b7cff45780f0a278f144f05f3fce84`），未同步 develop，未创建 Tag / Release |
| 阶段十 | **未启动、未授权** |
| R16 安全整改专项 | `D25_R16_BLOCKED_PENDING_FIX`：四项阻断 `R16-BLOCK-01` ～ `R16-BLOCK-04` 均未关闭；130 项安全测试全部 `NOT_EXECUTED` |
| 六份比赛材料 | 项目计划书 V1.0 已有正式文件（位于尚未纳入 Git 的 `docs/competition/project-plan/`）；其余五份暂缓；PPT 与系统演示视频准备中 |

> ⚠️ **必须明确**：阶段九"接受"是**带非阻断观察项的接受**，不代表所有功能、所有安全测试、所有部署场景均已通过。P1 9 项延期、130 项安全测试未执行、R16 四项阻断未关闭、Docker 生产部署未验证，均不得表述为"已通过"。

## 核心功能

| 功能 | 说明 | 状态 |
| --- | --- | --- |
| 跨学期资料库 | 学期→课程→文档三级组织，支持 PDF/DOCX/MD/TXT 上传、解析、切分、入库、任务状态与重试 | 已实现（阶段九 P0 验收通过） |
| 混合检索 | BM25（jieba）+ 向量语义 + RRF 排名融合（k=60） | 已实现（阶段九 P0 验收通过） |
| 引用溯源 | 答案带 `[n]` 标记，绑定文档、版本、页码与原文片段；前端支持页级 PDF.js 预览 | 已实现（引用合法 ≠ 语义支持正确，见下） |
| 单智能体编排 | LangGraph 单智能体 + 多工具，按问题动态选择检索/溯源策略，展示公开执行轨迹 | 已实现（3 个 P0 工具；`compare_versions`、`analyze_application` 为 P1 延期） |
| 知识脉络 | 概念抽取、关系判定（含前置依赖服务端门禁）、图谱可视化与跨学期时间线 | 已实现（概念抽取按 RCR-001 AI 辅助评审口径，非真人/专家评审） |
| 版本对比 / 登录注册 | 段落级 diff、变更摘要、基础注册登录、数据隔离 | **P1 延期（9 项 DEFERRED）**，未实现、未验收 |

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 19 · TypeScript · Vite 6 · Ant Design 5 · React Router · Zustand · Axios · Cytoscape.js · PDF.js · React Markdown · Lucide React |
| 后端 | Python 3.12 · uv · FastAPI · Pydantic v2 · SQLAlchemy 2.0 · SQLite |
| Embedding | Qwen3-Embedding-0.6B 经 Ollama 本地推理（阶段五实测 1024 维，GPU） |
| 向量库 | ChromaDB（本地持久化，Cosine 距离） |
| 检索 | jieba · rank-bm25 · RRF（k=60） |
| 智能体 | LangChain Core · LangGraph（单智能体 · 多工具） |
| 大模型 | DeepSeek API（默认 `deepseek-flash`，thinking 默认关闭） |
| 工程 | pytest · Ruff · Vitest · Playwright · ESLint · Prettier · GitHub Actions |

**不引入**：Redis、Celery、Neo4j、Kubernetes、多智能体框架、PyMuPDF、Tailwind。

## 项目结构

```
xuemai-tong/
├── backend/       FastAPI 后端（见 backend/README.md）
├── frontend/      React 前端（见 frontend/README.md）
├── docs/          architecture/ · contracts/ · planning/ · competition/ · ai-records/
├── scripts/       契约校验、Mock 同步校验、迁移与清理脚本
├── evaluation/    合成语料、冻结数据集、评估脚本与评估测试
├── sample-data/   样例资料（合成）
└── .github/       Backend CI / Frontend CI / Evaluation CI
```

## 快速开始

**环境**：Python 3.12 · Node.js ≥ 20 · [uv](https://docs.astral.sh/uv/) · [Ollama](https://ollama.com/)（含 `qwen3-embedding:0.6b`）

```powershell
git clone https://github.com/B-qwert/xuemai-tong.git && cd xuemai-tong

cd backend && uv sync --extra dev --extra ai
uv run python -m app.launch --reload     # http://127.0.0.1:8000

cd ../frontend && npm ci                  # 新终端
npm run dev                               # http://127.0.0.1:5173
```

- 后端启动**必须**使用 `uv run python -m app.launch`（内置监听地址安全校验），不要直接使用 `uvicorn app.main:app --host 0.0.0.0`。
- 前端默认连接真实 API；仅演示时可用 `VITE_USE_MOCK=true` 进入显式标注的 Mock 模式（Mock 数据不代表真实后端返回）。
- 详细配置见 [backend/README.md](./backend/README.md) 与 [frontend/README.md](./frontend/README.md)。

## 开发状态与阶段记录

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| 一 ～ 三 | 需求分析、总体设计、设计审查与集中修订 | 完成 |
| 四 | 工程初始化（骨架、契约、CI） | 完成 |
| 4.5 | GitHub 首次提交、main/develop 双分支 | 完成 |
| 五 | AI 技术可行性验证（Embedding / 检索 / 智能体 / 端到端） | 完成 |
| 六 ～ 七 | 业务功能开发与系统集成（资料库、检索、问答、引用、图谱、前端工作台） | 完成 |
| 八 | 正式实验（F2 ～ F6）、D22/M18 Binding 与冻结数据 | 完成 |
| 九 | 缺陷修复、授权验证、独立验收、Git 合并、正式签署与归档 | 完成，`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS` |
| 十 | 后续阶段 | **未启动、未授权** |
| R16 | 安全整改专项（Windows OS 级安全架构设计审核） | `D25_R16_BLOCKED_PENDING_FIX`（只读审核，未实施、未执行测试） |

## 测试与验收状态

- **CI**：Backend CI（Python 3.12 · Ruff · pytest · 契约校验 · Mock 同步）、Frontend CI（Node 22 · ESLint · tsc · Vitest · 生产构建）、Evaluation CI（Ruff · 评估测试 · v6-frozen 专项 · v3-candidate 审计）在 PR #19 与合并提交 `b96da4c` 上均实际通过。
- **阶段九独立验收（R11）**：P0 56/56 PASS；P1 5 PASS / 9 DEFERRED；0 阻断缺陷；OBS-01 ～ OBS-10 保留披露。
- **真实模型验证（阶段九，受限预算内）**：B1（知识图谱/先修依赖）32 题、21 次 HTTP、费用 0.029566 CNY；B2（RAG 问答与智能体工具）51 次 HTTP、费用 0.353130 CNY；合计 72 次 HTTP、0.382696 CNY，未超出授权预算（≤ 86 次 / 1.50 CNY）；无失败/重试/未授权调用。默认 `pytest` 与 CI 不调用真实模型、不需要 API Key。
- **安全测试**：R16 测试矩阵共 130 项（98 项 R13 原 ID + 32 项 R15 新增），**实际执行 0 项，全部 `NOT_EXECUTED`**，不得计为通过。
- **CI 通过 ≠ 完整生产环境验收通过**：CI 只覆盖离线单元/接口/构建检查，不覆盖真实模型、真实课程资料、Docker 生产部署与 Windows OS 级安全架构。

## 已知限制与风险（必须随项目状态一并披露）

| 项 | 事实 |
| --- | --- |
| 非阻断观察项 | OBS-01 ～ OBS-10 全部保留：密钥扫描计数口径不一致（818/838）、B2 冻结 `batch_id` 前缀、B2-R01 中间规划调用触及 `max_tokens`、B1-P07 模型误报、G6 未真实触发 low-final 拒绝、AI 评审非真人、B2 样本量小、F5 历史差异、R11 SQLite 旁文件事件、验收标签名称映射 |
| F5 历史基线差异 | F5 清单中 3 个 Chroma `length.bin` 哈希差异为 R9 基线已知项，保持历史基线，不追溯修复 |
| B1-P07 残余风险 | 软依赖原句被模型误报为 `true`（置信度 0.85）；产品 E2E 路径被 `negated_dependency` 门禁与阈值（假设过门禁时 `0.595 < 0.6`）双重拦截，但不带否定/条件词的软依赖措辞仍属残余模型风险 |
| 合成评估样例限制 | FR-RAG-07 基于 3 道 RAG 合成用例，FR-AGT-02 基于 15 道构造工具用例；结论不能外推到真实课程资料规模与复杂问题 |
| 语义支持未核验 | 引用 `semantic_support=not_checked`：引用格式与版本合法不等于内容受证据语义支持 |
| AI 辅助评审 | FR-KGP-01 按 RCR-001 采用 AI 辅助评审口径，`human_verified=false`，**不是**真人或专家评审，20/20 为固定合成样本的 AI 覆盖率而非客观准确率，原人工评审要求从未由真人执行 |
| P1 延期 | 9 项 P1 功能（FR-KGP-08、FR-VER-02/03、FR-USR-05 ～ FR-USR-10）维持 DEFERRED，未实现 |
| Docker 生产部署 | **Docker 生产部署尚未验证**；仓库当前未包含可直接使用的 Docker 部署文件，容器内访问宿主机 Ollama 未测试 |
| 性能指标 | 设计文档中的检索延迟、首字节、图谱渲染、准确率等均为**目标值**，非阶段九实测性能结论 |
| R16 安全架构 | `D25_R16_BLOCKED_PENDING_FIX`，R16-BLOCK-01 ～ 04 未关闭，A1 ～ A5 五个模块均 `BLOCKED_PENDING_FIX`，未实施、未执行测试 |
| 历史验收材料 | R1 ～ R16 历史验收归档、冻结数据、Binding 与 SHA256 清单保存在仓库外项目归档目录，不随本仓库 Git 分发 |

## 隐私与数据流向

| 数据 | 位置 | 是否离开本机 |
| --- | --- | --- |
| 原始文档 | 本机磁盘 | 否 |
| 文本块、向量与向量化计算 | 本机 SQLite / ChromaDB / Ollama | 否 |
| **检索片段与问题** | **发送至 DeepSeek API** | **是** |

**本系统不是完全本地化的**。与问题相关的检索片段会被发送至 DeepSeek API。密钥只存后端（`SecretStr`），前端绝不持有；日志自动脱敏；默认只监听 `127.0.0.1`。禁止上传他人隐私信息、商业秘密、未授权教材或任何不希望出现在第三方 API 日志中的内容。

## 团队与文档

三人团队：队长（架构 / 后端 / RAG / 智能体）、队员 B（解析 / 数据 / 评估）、队员 C（前端）。

| 文档 | 用途 |
| --- | --- |
| [AGENTS.md](./AGENTS.md) | AI 编程助手入口与开发约束 |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | 分支策略、提交规范、PR 流程 |
| [docs/README.md](./docs/README.md) | 文档总导航与当前状态说明 |
| [docs/architecture/](./docs/architecture/) | 架构、数据库、RAG、智能体、接口设计（历史设计基线） |
| [docs/contracts/openapi.yaml](./docs/contracts/openapi.yaml) | 接口契约唯一真相源 |
| [docs/planning/](./docs/planning/) | 历史排期、任务清单、验收标准与需求变更记录（RCR-001） |
| [docs/competition/README.md](./docs/competition/README.md) | 六份比赛材料索引与状态 |
| [docs/ai-records/](./docs/ai-records/) | 阶段开发记录（已脱敏） |

**许可证**：尚未确定，未包含 LICENSE 文件，不代表采用任何开源许可证。

**本项目为软件创新大赛参赛作品。** 阶段九已完成并正式接受（`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`）；P1 9 项、R16 安全整改与阶段十均未完成/未启动，详见上方"当前状态"与"已知限制与风险"。
