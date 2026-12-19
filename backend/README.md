# 学脉通 · 后端服务

> 学脉通——跨学期个人资料的RAG知识脉络引擎 · FastAPI 后端

## 当前状态

**阶段五：AI 核心技术可行性验证已完成**。本目录包含：

| 类别 | 内容 | 状态 |
| --- | --- | --- |
| 工程配置 | `pyproject.toml`、`uv.lock`、`.python-version` | ✅ |
| 应用骨架 | FastAPI 工厂、统一启动入口 `app.launch`、日志脱敏 | ✅ |
| 健康检查 | 四组件状态机（H-01 ~ H-06） | ✅ |
| Embedding | `EmbeddingProvider` 抽象 + Ollama 实现 | ✅ 已验证 |
| 检索 | BM25（jieba）+ RRF 融合 | ✅ 已验证 |
| 智能体 | LangGraph 最小状态图 + 3 个工具原型 | ✅ 已验证 |
| 向量库 | ChromaDB 持久化、元数据过滤、用户隔离 | ✅ 已验证 |
| LLM | DeepSeek 适配（对话 / 流式 / 工具调用） | ✅ 已验证 |

**尚未实现**：数据库表结构、文档入库流水线、完整 API 路由、知识图谱业务、登录注册。

---

## 环境要求

| 项 | 版本 | 说明 |
| --- | --- | --- |
| Python | **3.12**（不支持 3.13+） | `requires-python = ">=3.12,<3.13"` |
| uv | ≥ 0.5 | 实测 0.14.0 |
| Ollama | ≥ 0.40 | 实测 0.40.22，用于 Embedding |
| 模型 | `qwen3-embedding:0.6b` | 实测向量维度 **1024**，已 L2 归一化 |

**GPU 非必需**：实测在 RTX 4060 Laptop（8 GB）上以 100% GPU 推理，
但 Ollama 会自动回退到 CPU。本项目**不安装** PyTorch / CUDA 工具包。

---

## 安装

### 默认安装（阶段五标准，推荐）

```powershell
cd backend
uv sync --extra dev --extra ai
```

`--extra ai` 包含：`chromadb`、`langchain-core`、`langgraph`、`langchain-openai`。
**不包含** `torch` / `transformers` / `sentence-transformers`。

### 依赖分组说明

| 组 | 内容 | 何时安装 |
| --- | --- | --- |
| 基础 | FastAPI、SQLAlchemy、pypdf、rank-bm25、jieba、httpx | 总是 |
| `dev` | pytest、ruff、pyyaml、jsonschema | 开发与 CI |
| `ai` | chromadb、langchain-core、langgraph、langchain-openai | 阶段五起默认 |
| `embedding-local` | **torch、transformers、sentence-transformers** | **仅当 Ollama 不可用时**，需队长批准 |
| `auth` | pyjwt、argon2-cffi | P1 阶段 |

> ⚠️ `embedding-local` 会下载约 2~3 GB 依赖 + 模型权重。
> **不要**在未确认 Ollama 方案失败前安装。

---

## 配置

### 环境变量

复制项目根目录 `.env.example` 为 `backend/.env`（**已被 Git 忽略**）。

```powershell
Copy-Item ..\.env.example .env
# 然后编辑 .env，填入 DEEPSEEK_API_KEY
```

### 关键配置项

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | **默认仅本机**，改 `0.0.0.0` 需显式授权 |
| `PORT` | `8000` | |
| `DEEPSEEK_API_KEY` | 空 | 留空时服务仍可启动，健康检查显示 `not_configured` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | |
| `DEEPSEEK_MODEL` | `deepseek-flash` | 2026-12-19 实测可用模型 |
| `DEEPSEEK_THINKING_ENABLED` | `false` | **默认关闭**思考模式，控成本并稳定工具调用 |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | |
| `EMBEDDING_MODEL` | `qwen3-embedding:0.6b` | |
| `EMBEDDING_PROVIDER` | `ollama` | 备用方案 `sentence-transformers` 未实现 |

> **关于 `deepseek-chat`**：该模型名已不在 DeepSeek 官方可用列表中。
> 2026-12-19 实测 `GET /models` 只返回 `deepseek-flash` 与 `deepseek-v4-pro`。

---

## 启动

```powershell
uv run python -m app.launch --reload
```

访问 <http://127.0.0.1:8000/api/v1/health>

### ⚠️ 为什么必须用 `app.launch`

`app.launch` 在调用 uvicorn 前**校验监听地址**：

| 场景 | 行为 |
| --- | --- |
| 默认 `127.0.0.1` | 正常启动 |
| `0.0.0.0` 且未授权 | **拒绝启动，退出码 2** |
| `0.0.0.0` + `ALLOW_LAN_ACCESS=true` | 允许启动（显式授权） |
| `0.0.0.0` + `--allow-non-loopback` | 允许启动（命令行授权） |

**禁止**使用 `uvicorn app.main:app --host 0.0.0.0`——它会绕过该校验。

---

## 常用命令

```powershell
# 安装依赖（阶段五标准）
uv sync --extra dev --extra ai

# 运行全部测试（不依赖外部服务）
uv run pytest

# 运行真实 Ollama 集成测试（需本地服务）
$env:XUEMAI_TEST_OLLAMA = "1"
uv run pytest tests/integration

# 代码检查
uv run ruff check .
uv run ruff format --check .

# 启动开发服务器
uv run python -m app.launch --reload
```

### 测试分层

| 目录 | 依赖 | 默认运行 |
| --- | --- | --- |
| `tests/unit/` | 无 | ✅ 是 |
| `tests/api/` | 无（TestClient） | ✅ 是 |
| `tests/integration/` | 本地 Ollama | ❌ **跳过**，需 `XUEMAI_TEST_OLLAMA=1` |

**跳过的测试不计为通过。**

---

## 健康检查

`GET /api/v1/health` 返回四组件状态：

| 组件 | 状态含义 |
| --- | --- |
| `database` | `ok`（可连接）/ `error`；`initialized` 依据必要表及列是否齐全 |
| `vector_store` | `ok`（集合存在）/ `degraded`（未创建）/ `error`（不可访问） |
| `embedding_model` | `ok`（已实测出向量）/ `degraded`（服务或模型未就绪）/ `error`（服务不可达） |
| `llm` | `ok`（已验证调用）/ `degraded`（已配置未验证）/ `error`（未配置或验证失败） |

**关键设计**：

- `dim` 只在**真实推理过**后才填值，绝不硬编码
- ChromaDB 探活**只读**，不调用 `get_or_create_collection`
- **不在**健康检查中调用付费 API
- 每组件独立超时，单组件阻塞不拖垮整体

验证记录保存在 `backend/data/.embedding_verified.json` 与 `.llm_verified.json`（已 Git 忽略）。

---

## 目录说明

```
backend/
├── app/
│   ├── api/v1/          路由层（只做参数校验 + 响应组装）
│   ├── core/            配置、数据库、日志、异常
│   ├── models/          SQLAlchemy ORM（待实现）
│   ├── schemas/         Pydantic 模型
│   ├── services/        业务编排（含 health_service）
│   ├── parsers/         文档解析（队员 B）
│   ├── rag/
│   │   ├── embedding/   ★ EmbeddingProvider 抽象 + Ollama 实现
│   │   ├── retrieval/   ★ BM25 + RRF
│   │   ├── chunking/    切分（待实现）
│   │   └── citation/    引用（待实现）
│   ├── agent/           ★ LangGraph 最小智能体
│   ├── knowledge_graph/ 概念与图谱（待实现）
│   ├── llm/             DeepSeek 客户端（待实现）
│   ├── launch.py        ★ 统一启动入口（含安全校验）
│   └── main.py          FastAPI 应用工厂
├── tests/
│   ├── unit/            单元测试（不依赖外部服务）
│   ├── api/             接口测试
│   └── integration/     集成测试（需 Ollama，默认跳过）
├── data/                运行时数据（Git 忽略）
├── storage/             上传文件与模型（Git 忽略）
└── logs/                日志（Git 忽略）
```

★ = 阶段五新增

---

## 安全约束

| 规则 | 说明 |
| --- | --- |
| 默认只监听 `127.0.0.1` | 改 `0.0.0.0` 必须显式授权 |
| 密钥只用 `SecretStr` | 不写入日志、不返回给前端 |
| 日志自动脱敏 | `sk-*`、`Bearer *` 被替换为 `***REDACTED***` |
| 本目录禁止真实密钥 | `.env` 已被 `.gitignore` 排除 |
| CORS 不是认证 | 只约束浏览器跨源读取，对 curl 无效 |

---

## 已知限制

| 限制 | 说明 |
| --- | --- |
| 数据库表未实现 | 18 张业务表尚未创建，`initialized=false` 是诚实状态 |
| 文档入库未实现 | 当前只能接受直接传入的合成文本 |
| `embedding-local` 未实现 | 只保留依赖组定义，无 Sentence Transformers Provider |
| Docker 未验证 | 容器内访问宿主机 Ollama 的连通性**未测试** |

---

## 相关文档

- [项目根 README](../README.md)
- [AGENTS.md](../AGENTS.md) — AI 开发约束
- [CONTRIBUTING.md](../CONTRIBUTING.md) — 协作流程
- [RAG 设计](../docs/architecture/04-rag-design.md)
- [智能体设计](../docs/architecture/05-agent-design.md)
- [阶段五验证计划](../docs/planning/stage-05-ai-verification-plan.md)
