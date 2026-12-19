# 学脉通 · 后端服务

> 学脉通——跨学期个人资料的RAG知识脉络引擎 · FastAPI 后端

## 当前状态

**阶段四：工程初始化**。本目录目前只包含：

- ✅ 工程配置（`pyproject.toml`、`uv.lock`、`.python-version`）
- ✅ FastAPI 应用骨架与健康检查接口
- ✅ 配置模块（Pydantic Settings）
- ✅ 基础测试

**尚未实现**：数据库表、文档入库、RAG 检索、智能体、知识图谱、登录注册。

## 环境要求

| 项 | 版本 |
| --- | --- |
| Python | **3.12**（不支持 3.13+） |
| uv | ≥ 0.5 |
| Ollama | ≥ 0.40（阶段五启用，用于 Embedding） |

## 快速开始

```powershell
cd backend
uv sync --extra dev
uv run python -m app.launch --reload
```

访问 http://127.0.0.1:8000/api/v1/health

## 常用命令

```powershell
# 安装依赖
uv sync --extra dev

# 运行测试
uv run pytest -q

# 代码检查
uv run ruff check .
uv run ruff format --check .

# 启动开发服务器
uv run python -m app.launch --reload
```

## 目录说明

```
backend/
├── app/
│   ├── api/v1/          路由层
│   ├── core/            配置、数据库、日志、异常、依赖
│   ├── models/          SQLAlchemy ORM
│   ├── schemas/         Pydantic 模型
│   ├── services/        业务编排
│   ├── parsers/         文档解析（队员 B）
│   ├── rag/             检索核心（队长）
│   ├── agent/           LangGraph 智能体（队长）
│   ├── knowledge_graph/ 概念与图谱
│   ├── llm/             DeepSeek 客户端
│   └── main.py          应用入口
├── tests/               pytest
├── data/                运行时数据（gitignore）
├── storage/             上传文件与模型（gitignore）
└── logs/                日志（gitignore）
```

## 环境变量

复制项目根目录的 `.env.example` 为 `.env`。**未配置 `DEEPSEEK_API_KEY` 时服务仍可启动**，健康检查会如实显示 `llm: not_configured`。

## 安全约束

- 默认只监听 `127.0.0.1`
- 密钥只用 `SecretStr`，不写入日志
- 本目录**禁止**出现任何真实密钥

## 依赖说明

| 阶段 | 依赖 |
| --- | --- |
| 阶段四（当前） | FastAPI、SQLAlchemy、pypdf、rank-bm25、jieba、httpx |
| 阶段五（未安装） | torch、transformers、chromadb、langchain、langgraph（`--extra ai`） |
| P1（未安装） | pyjwt、argon2-cffi（`--extra auth`） |

详见项目根目录 `docs/architecture/09-project-structure.md`。
