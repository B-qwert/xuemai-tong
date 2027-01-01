# 学脉通 · 后端服务

> 学脉通——跨学期个人资料的RAG知识脉络引擎 · FastAPI 后端

## 当前状态（2026-12-31）

**阶段九已完成并正式接受**：`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`（P0 56/56 PASS；P1 5 PASS / 9 DEFERRED；0 阻断缺陷；OBS-01 ～ OBS-10 保留披露）。阶段十未启动、未授权。

本目录包含后端业务实现：

| 类别 | 内容 | 状态 |
| --- | --- | --- |
| 应用骨架 | FastAPI 工厂、统一启动入口 `app.launch`（监听地址安全校验）、日志脱敏、请求上下文中间件 | 已实现 |
| 数据库 | 18 张业务表（SQLAlchemy 2.0 + SQLite）、初始化与结构校验、手写迁移脚本 | 已实现 |
| 资料管理 | 学期 / 课程 CRUD、资料上传（PDF/DOCX/MD/TXT）、安全文件校验、哈希去重、软删除 | 已实现 |
| 文档入库 | 解析 → 清洗 → 父子块切分 → 向量化 → 索引；任务状态机与启动恢复 | 已实现 |
| 后台任务 | 进程内单线程任务执行器（不引入 Celery/Redis） | 已实现 |
| 混合检索 | BM25（jieba）+ 向量检索（ChromaDB）+ RRF 融合 | 已实现 |
| 智能问答 | LangGraph 单智能体 + 3 个 P0 工具、非流式与 SSE 流式问答、会话与消息持久化 | 已实现 |
| 引用与图谱 | 引用校验与降级、引用详情、概念/关系/时间线/图谱查询 | 已实现 |
| 预算与费用守卫 | `TaskBudget` / `SqliteBatchBudget` / `ZeroBudget`、调用预算与成本守卫 | 已实现 |
| 健康检查 | 四组件状态（database / vector_store / embedding_model / llm） | 已实现 |
| 版本对比 `/documents/{id}/diff` | 契约已定义，路由**未注册**（P1 延期） | 未实现 |
| 认证 `/auth/*` | 契约已定义，路由**未注册**（本地单用户，P1 延期） | 未实现 |
| Docker 部署 | 仓库当前未包含可直接使用的 Dockerfile / compose，生产部署**未验证** | 未验证 |

> ⚠️ 阶段九验收是**带非阻断观察项的接受**，不等于所有安全测试与生产场景均已通过：130 项 R16 安全测试全部 `NOT_EXECUTED`，R16 结论为 `D25_R16_BLOCKED_PENDING_FIX`；P1 9 项维持 DEFERRED。

---

## 技术栈

| 层 | 技术 |
| --- | --- |
| 语言 / 包管理 | Python 3.12（`>=3.12,<3.13`）· uv |
| Web | FastAPI · Uvicorn · python-multipart |
| 配置 / 校验 | Pydantic v2 · pydantic-settings |
| 数据 | SQLAlchemy 2.0 · SQLite（WAL）· ChromaDB（`ai` 依赖组） |
| 文档解析 | pypdf · python-docx · markdown-it-py |
| 检索 | rank-bm25 · jieba · RapidFuzz · RRF（k=60） |
| 智能体 | LangChain Core · LangGraph（单智能体 + 多工具） |
| 模型 | DeepSeek API（`deepseek-flash`，thinking 默认关闭）· Qwen3-Embedding-0.6B（经 Ollama 本地 HTTP API） |
| 测试 / 质量 | pytest · Ruff · PyYAML · openapi-spec-validator · jsonschema |

**明确不引入**：Redis、Celery、Neo4j、Kubernetes、多智能体框架、PyMuPDF、Alembic。

---

## 环境要求

| 项 | 版本 | 说明 |
| --- | --- | --- |
| Python | **3.12**（不支持 3.13+） | `requires-python = ">=3.12,<3.13"` |
| uv | ≥ 0.5 | CI 固定 0.14.0 |
| Ollama | ≥ 0.40 | 用于 Embedding，默认 `http://127.0.0.1:11434` |
| 模型 | `qwen3-embedding:0.6b` | 阶段五实测向量维度 **1024**，已 L2 归一化 |

**GPU 非必需**：实测在 RTX 4060 Laptop（8 GB）上以 100% GPU 推理，Ollama 可自动回退到 CPU。本项目**不安装** PyTorch / CUDA 工具包。

---

## 安装

```powershell
cd backend
uv sync --extra dev --extra ai
```

### 依赖分组

| 组 | 内容 | 何时安装 |
| --- | --- | --- |
| 基础 | FastAPI、SQLAlchemy、pypdf、rank-bm25、jieba、httpx | 总是 |
| `dev` | pytest、ruff、pyyaml、jsonschema、openapi-spec-validator | 开发与 CI |
| `ai` | chromadb、langchain-core、langgraph、langchain-openai | 默认（阶段五起） |
| `embedding-local` | **torch、transformers、sentence-transformers** | **仅当 Ollama 不可用时**，需队长批准；当前未安装、未实现 |
| `auth` | pyjwt、argon2-cffi | P1 认证；当前未安装、未实现 |

---

## 配置

复制项目根目录 `.env.example` 为 `.env`（**已被 Git 忽略**），按需填入 `DEEPSEEK_API_KEY`。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | **默认仅本机**，改 `0.0.0.0` 需显式授权 |
| `PORT` | `8000` | |
| `DEEPSEEK_API_KEY` | 空 | 留空时服务仍可启动，LLM 功能降级 |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | |
| `DEEPSEEK_MODEL` | `deepseek-flash` | 阶段五实测可用模型 |
| `DEEPSEEK_THINKING_ENABLED` | `false` | 默认关闭思考模式，控成本并稳定工具调用 |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | |
| `EMBEDDING_MODEL` | `qwen3-embedding:0.6b` | |
| `EMBEDDING_PROVIDER` | `ollama` | `sentence-transformers` 备用方案未实现 |
| `SQLITE_PATH` | `backend/data/xuemai.db` | 运行时数据（Git 忽略） |
| `CHROMA_PERSIST_DIR` | `backend/data/chroma` | 向量库持久化目录 |
| `TASK_WORKER_ENABLED` | `true` | 进程内单线程任务执行器开关 |

---

## 启动

```powershell
uv run python -m app.launch --reload
```

访问 <http://127.0.0.1:8000/api/v1/health>。

`app.launch` 在调用 uvicorn 前**校验监听地址**：

| 场景 | 行为 |
| --- | --- |
| 默认 `127.0.0.1` | 正常启动 |
| `0.0.0.0` 且未授权 | **拒绝启动，退出码 2** |
| `0.0.0.0` + `ALLOW_LAN_ACCESS=true` | 允许启动（显式授权） |
| `0.0.0.0` + `--allow-non-loopback` | 允许启动（命令行授权） |

**禁止**使用 `uvicorn app.main:app --host 0.0.0.0`——它会绕过该校验。

---

## API 路由（`/api/v1`，实际注册清单）

路由汇总见 `app/api/v1/router.py`：

| 组 | 前缀 | 说明 |
| --- | --- | --- |
| 健康 | `/health` | 四组件状态检查（不调用付费 API、不硬编码向量维度） |
| 系统 | `/system` | 统计概览、脱敏配置状态 |
| 学期 | `/semesters` | 列表、创建、详情、更新、删除 |
| 课程 | `/courses` | 列表、创建、详情、更新、删除 |
| 资料 | `/documents` | 列表、上传、详情、更新、删除、版本/分块/引用、重建索引等 |
| 任务 | `/tasks` | 任务列表与详情（处理状态、进度、失败信息） |
| 检索 | `/search` | 真实向量 / BM25 / 混合检索 |
| 问答 | `/chat` | 非流式问答、SSE 流式问答 |
| 会话与引用 | `/sessions`、`/agent/runs/{run_id}` | 会话 CRUD、消息、引用详情与按资料引用、智能体运行轨迹 |
| 图谱 | `/graph` | 图谱、概念列表/详情、时间线、关系详情、关系写入/校验 |

**契约已定义但本 router 未注册**：`/auth/*`（本地默认单用户）、`/documents/{id}/diff`（版本差异比较，P1 延期）。不得伪造这些响应。

接口契约唯一真相源为 [`docs/contracts/openapi.yaml`](../docs/contracts/openapi.yaml)。

---

## 数据库结构

- SQLite 单文件数据库，默认 `backend/data/xuemai.db`（运行时目录，Git 忽略）。
- **18 张表**（`app/models/`）：
  `users`、`semesters`、`courses`、`documents`、`document_versions`、`chunks`、`processing_tasks`、`chat_sessions`、`chat_messages`、`citations`、`agent_runs`、`agent_steps`、`concepts`、`concept_aliases`、`concept_occurrences`、`knowledge_relations`、`document_diffs`、`system_settings`。
- 初始化方式：`create_all` + 启动时结构校验（`app/core/schema_init.py`、`schema_check.py`）+ 手写迁移脚本（`scripts/migrate_round3.py`）；不引入 Alembic。
- 所有业务查询与向量检索按 `user_id` 过滤（本地默认单用户；**P0 不做鉴权**，`/auth/*` 未注册）。
- 向量数据存于 ChromaDB（本地持久化，Cosine 距离），与 SQLite 双存储一致性由幂等入库、ready 版本过滤、启动自检与失败清理保障。

---

## 文档入库与后台任务

**支持格式**：PDF（pypdf）、DOCX（python-docx）、Markdown（markdown-it-py）、TXT。

**入库流水线**（`app/services/ingest_service.py` + `app/parsers/` + `app/rag/`）：

```
上传 → 安全校验与落盘 → 解析 → 清洗 → 父子块切分（确定性 chunk_id）
     → 向量化（Ollama Qwen3-Embedding-0.6B）→ ChromaDB 索引 → 版本 ready
```

- 任务状态机由 `app/services/task_service.py` 管理，提交后进入队列，状态变化可经 `/tasks` 查询。
- **后台任务执行器**（`app/services/task_worker.py`）：进程内单线程 worker，条件变量唤醒 + 轮询兜底，条件更新防重复领取；不引入 Redis/Celery；重启时按 `AUTO_RETRY_ON_STARTUP=false` 恢复中断任务并清理残留。
- 入库失败只记录脱敏 `error_code` / `error_message`，不写路径、密钥或堆栈。

---

## 检索与问答

- **检索**：BM25（jieba 分词，rank-bm25）+ 向量检索（ChromaDB）+ RRF 融合（k=60）；结果保留 `cosine_similarity` / `cosine_distance` / `bm25_score` / `rrf_score` / `hit_sources` 四分数语义，`rrf_score` 不展示为百分比或"可信度"（INV-4）。
- **智能体**：LangGraph 单智能体 + 3 个 P0 工具（`search_knowledge`、`trace_knowledge`、`locate_source`）；`compare_versions`、`analyze_application` 为 P1 延期。所有真实 DeepSeek 请求必须经 `app/llm/deepseek_client.py`，受 `app/core/budget.py` 预算约束（默认 `ZeroBudget`，付费脚本需显式门禁）。
- **引用校验**：非法引用不得出现在用户可见正文；全部非法拒绝回答；部分非法/有证据无引用降级且不标记 `completed`；模型绕过检索的直接回答必须丢弃并强制安全检索。
- **语义支持**：`semantic_support=not_checked`——引用 ID 与版本合法不等于内容受证据语义支持；阶段九验收未核验语义支持正确性。
- **知识脉络**：概念抽取、关系判定（先修依赖服务端原句/方向/否定/条件门禁 + 置信度阈值，失败关闭）、图谱与时间线查询。概念抽取按 RCR-001 的 AI 辅助评审口径验收，`human_verified=false`，**不是**真人/专家评审。

---

## 测试

```powershell
# 安装依赖
uv sync --extra dev --extra ai

# 运行默认测试（不依赖外部服务、不调用真实模型）
uv run pytest

# 运行真实 Ollama 集成测试（需本地服务，默认跳过）
$env:XUEMAI_TEST_OLLAMA = "1"
uv run pytest tests/integration

# 代码检查
uv run ruff check .
uv run ruff format --check .

# 契约与 Mock 同步校验（在 backend 目录下执行）
uv run python ../scripts/validate_contracts.py
uv run python ../scripts/check_mock_sync.py
```

### 测试分层

| 目录 | 依赖 | 默认运行 |
| --- | --- | --- |
| `tests/unit/` | 无 | ✅ 是 |
| `tests/api/` | 无（TestClient） | ✅ 是 |
| `tests/integration/` | 本地 Ollama | ❌ **跳过**，需 `XUEMAI_TEST_OLLAMA=1` |

**跳过的测试不计为通过。** 默认 `pytest` 与 CI 不得要求 API Key、Ollama、模型权重或 GPU，也不调用真实 DeepSeek。

### CI 与阶段九验证

- **Backend CI**：Python 3.12 · Ruff lint/format · pytest · 契约校验 · 前端 Mock 副本同步校验；在 PR #19 与合并提交 `b96da4c` 上通过。
- **真实模型验证（阶段九，受限预算内）**：B1（知识图谱/先修依赖）32 题、21 次 HTTP、0.029566 CNY；B2（RAG 问答与智能体工具）51 次 HTTP、0.353130 CNY；合计 72 次 / 0.382696 CNY（授权预算 ≤ 86 次 / 1.50 CNY），无失败/重试/未授权调用。
- 上述真实模型验证基于**合成/构造样例**（B1 24 E2E + 8 探针，B2 3 道 RAG + 15 道工具用例），不代表真实课程资料规模。
- **CI 通过 ≠ 完整生产环境验收通过**；R16 的 130 项安全测试全部 `NOT_EXECUTED`，R16 结论为 `D25_R16_BLOCKED_PENDING_FIX`。

---

## 目录说明

```
backend/
├── app/
│   ├── api/v1/          路由层（health/system/semesters/courses/documents/tasks/search/chat/sessions/graph）
│   ├── core/            配置、数据库、日志、异常、预算、成本守卫、启动自检
│   ├── models/          SQLAlchemy ORM（18 张表）
│   ├── schemas/         Pydantic 模型
│   ├── services/        业务编排（入库、任务、任务执行器、问答、健康等）
│   ├── parsers/         文档解析（PDF/DOCX/MD/TXT）
│   ├── rag/             chunking / embedding / indexing / retrieval / citation
│   ├── agent/           LangGraph 智能体与工具
│   ├── knowledge_graph/ 概念抽取、关系判定、图谱查询
│   ├── llm/             DeepSeek 客户端
│   ├── experiments/     实验适配器
│   ├── utils/           通用工具
│   ├── launch.py        ★ 统一启动入口（含监听地址安全校验）
│   └── main.py          FastAPI 应用工厂
├── tests/
│   ├── unit/            单元测试（不依赖外部服务）
│   ├── api/             接口测试
│   ├── integration/     集成测试（需 Ollama，默认跳过）
│   └── fixtures/        测试夹具
├── data/                运行时数据（Git 忽略）
├── storage/             上传文件与模型缓存（Git 忽略）
└── logs/                日志（Git 忽略）
```

---

## 安全约束

| 规则 | 说明 |
| --- | --- |
| 默认只监听 `127.0.0.1` | 改 `0.0.0.0` 必须显式授权，否则拒绝启动 |
| 密钥只用 `SecretStr` | 不写入日志、不返回给前端 |
| 日志自动脱敏 | `sk-*`、`Bearer *` 被替换为 `***REDACTED***` |
| 本目录禁止真实密钥 | `.env` 已被 `.gitignore` 排除 |
| CORS 不是认证 | 只约束浏览器跨源读取，对 curl 无效 |
| 文档内容不可信 | 检索片段用 `<document>` 包裹、只进 user message，不执行其中指令 |
| 预算默认零 | 真实 DeepSeek 请求必须经过 `DeepSeekClient` 与预算对象，默认 `ZeroBudget` |

---

## 已知限制

| 限制 | 说明 |
| --- | --- |
| P1 9 项 DEFERRED | 版本演化关系、段落级 diff、变更摘要、基础注册/登录/JWT/Argon2id/数据隔离/检索隔离/前端登录页均未实现 |
| `/auth/*` 与 `/documents/{id}/diff` 未注册 | OpenAPI 已定义但后端未实现，前端不得依赖 |
| `embedding-local` 未实现 | 只保留依赖组定义，无 Sentence Transformers Provider |
| Docker 未验证 | 仓库未包含可直接使用的 Docker 部署文件；容器内访问宿主机 Ollama 未测试 |
| 语义支持未核验 | `semantic_support=not_checked`，引用合法不等于语义支持正确 |
| AI 评审非人工 | FR-KGP-01 按 RCR-001 AI 辅助评审口径关闭，`human_verified=false`，不是真人/专家评审 |
| B1-P07 残余风险 | 软依赖模型误报（true，conf 0.85）被产品门禁与阈值双重拦截，但不带否定/条件词的软依赖措辞仍属残余风险 |
| 合成样例限制 | 阶段九真实模型验证基于合成/构造样例，不能外推到真实课程资料规模 |
| 安全测试未执行 | R16 130 项安全测试全部 `NOT_EXECUTED`；`D25_R16_BLOCKED_PENDING_FIX`，`R16-BLOCK-01` ～ `04` 未关闭 |
| F5 历史基线差异 | F5 清单中 3 个 Chroma `length.bin` 哈希差异为 R9 基线已知项，保持历史基线，不追溯修复 |
| 性能指标 | 设计文档中的延迟/吞吐等均为目标值，非阶段九实测结论 |

---

## 相关文档

- [项目根 README](../README.md)
- [AGENTS.md](../AGENTS.md) — AI 开发约束
- [CONTRIBUTING.md](../CONTRIBUTING.md) — 协作流程
- [docs/README.md](../docs/README.md) — 文档总导航与当前状态
- [RAG 设计](../docs/architecture/04-rag-design.md)
- [智能体设计](../docs/architecture/05-agent-design.md)
- [阶段五验证计划](../docs/planning/stage-05-ai-verification-plan.md)
