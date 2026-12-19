# 学脉通——跨学期个人资料的RAG知识脉络引擎

> 把学生跨学期的课程资料变成**可溯源、可串联、可追问**的个人知识脉络。

高数笔记、线代课件、机器学习讲义散落在不同学期。同一个"梯度下降"可能在四门课讲过，但你记不清哪门课、哪一页。通用 AI 能给答案，却指不回你自己的原始资料。

学脉通把个人课程资料建成本地知识库，用**混合检索**找到相关片段，让大模型**只依据这些片段**回答，并标注**可点击的来源页码**。

## 核心功能

| 功能 | 说明 | 状态 |
| --- | --- | --- |
| 跨学期资料库 | 学期→课程→文档三级组织，支持 PDF/DOCX/MD/TXT | 设计目标 |
| 混合检索 | BM25 关键词 + 向量语义 + RRF 排名融合 | 技术验证通过 |
| 引用溯源 | 答案带 `[n]` 标记，定位到文档、页码、原文 | 技术验证通过 |
| 单智能体编排 | 单智能体 + 多工具，按问题动态选择检索策略 | 技术验证通过 |
| 知识脉络 | 跨学期概念关系与时间线 | 设计目标 |

> "技术验证通过"指核心链路已用**合成资料**跑通，**不代表**业务功能已完成。当前**没有**可用的上传、问答、图谱界面。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 19 · TypeScript · Vite 6 · Ant Design 5 · Zustand |
| 后端 | Python 3.12 · uv · FastAPI · Pydantic · SQLAlchemy · SQLite |
| Embedding | **Qwen3-Embedding-0.6B 经 Ollama 本地推理**（实测 1024 维，GPU） |
| 向量库 | ChromaDB（本地持久化，Cosine 距离） |
| 检索 | jieba · rank-bm25 · RRF（k=60） |
| 智能体 | LangChain Core · LangGraph（单智能体 · 多工具） |
| 大模型 | DeepSeek API（`deepseek-flash`） |

**不引入**：Redis、Celery、Neo4j、Kubernetes、多智能体框架、PyMuPDF、Tailwind。

## 项目结构

```
xuemai-tong/
├── backend/       FastAPI 后端（见 backend/README.md）
├── frontend/      React 前端（见 frontend/README.md）
├── docs/          architecture/ · contracts/ · planning/ · ai-records/
├── scripts/       契约校验、技术验证脚本
├── evaluation/    合成语料与验证结果
└── sample-data/   样例资料（合成）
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

详细配置见 [backend/README.md](./backend/README.md) 与 [frontend/README.md](./frontend/README.md)。

## 开发状态

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| 一 ~ 三 | 需求、设计、设计审查 | 完成 |
| 四 | 工程初始化（骨架、契约、CI） | 完成 |
| 4.5 | GitHub 首次提交、main/develop 双分支 | 完成 |
| **五** | **AI 技术可行性验证** | **完成** |
| 六 ~ | 业务功能开发 | 未开始 |

**已验证**（真实运行）：后端 136 项测试、前端 13 项测试、契约 7 项校验、Ollama Embedding（1024 维 / GPU）、ChromaDB 持久化与用户隔离、DeepSeek 对话 / 流式 / 工具调用、LangGraph 三工具动态选择、混合检索对比、端到端 RAG 链路。
**未验证**：Docker 部署、容器内访问宿主机 Ollama、真实 PDF/DOCX 解析、前端业务页面。

## 隐私与数据流向

| 数据 | 位置 | 是否离开本机 |
| --- | --- | --- |
| 原始文档 | 本机磁盘 | 否 |
| 文本块、向量与向量化计算 | 本机 SQLite / ChromaDB / Ollama | 否 |
| **检索片段与问题** | **发送至 DeepSeek API** | **是** |

**本系统不是完全本地化的**。与问题相关的检索片段会被发送至 DeepSeek API。密钥只存后端（`SecretStr`），前端绝不持有；日志自动脱敏；默认只监听 `127.0.0.1`。禁止上传他人隐私信息、商业秘密、未授权教材或任何不希望出现在第三方 API 日志中的内容。

## 团队与文档

三人团队：队长（架构 / 后端 / RAG / 智能体）、队员 B（解析 / 数据）、队员 C（前端）。
| 文档 | 用途 |
| --- | --- |
| [AGENTS.md](./AGENTS.md) | AI 编程助手入口与开发约束 |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | 分支策略、提交规范、PR 流程 |
| [docs/architecture/](./docs/architecture/) | 架构、数据库、RAG、智能体、接口设计 |
| [docs/contracts/openapi.yaml](./docs/contracts/openapi.yaml) | 接口契约唯一真相源 |
| [docs/planning/](./docs/planning/) | 排期、任务清单、验收标准 |
| [docs/ai-records/](./docs/ai-records/) | AI 辅助编程记录（已脱敏） |

**许可证**：尚未确定，未包含 LICENSE 文件，不代表采用任何开源许可证。

**本项目为软件创新大赛参赛作品，处于开发阶段，所有"设计目标"功能均未完成。**
