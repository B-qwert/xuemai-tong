# 10 开发规范（Development Standards）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[09 工程结构](./09-project-structure.md)
> 下游：[11 测试评估](./11-testing-evaluation.md)、[12 技术风险](./12-technical-risks.md)
> 本文档 §7 为 **API 密钥与敏感信息管理规范**，是全项目安全协作的权威来源。

---

## 1. 适用范围与执行原则

| 项 | 说明 |
| --- | --- |
| 适用对象 | 全体 3 名成员，包括 AI 辅助生成的代码 |
| 执行方式 | 自我约束 + PR 评审 + CI 自动检查 |
| 冲突处理 | 本规范与个人习惯冲突时，以本规范为准 |
| 修改流程 | 修改本规范需队长确认，并在 PR 中说明理由 |

**核心原则**：

1. **可读性优先于技巧性**：两名队员无编程基础，代码要能被读懂。
2. **一致性优先于个人偏好**：格式问题交给工具，不做人工争论。
3. **安全优先于便利**：密钥、隐私、数据安全零妥协。
4. **小步提交**：每次 PR 聚焦一个任务，便于评审与回滚。

---

## 2. Git 分支规范

### 2.1 分支模型（简化 Git Flow）

| 分支 | 用途 | 生命周期 | 保护 |
| --- | --- | --- | --- |
| `main` | 可演示、可交付的稳定版本 | 永久 | ✅ 禁止直接 push |
| `develop` | 集成分支，日常合并目标 | 永久 | ✅ 禁止直接 push |
| `feature/<task-id>-<slug>` | 功能开发 | 合并后删除 | ❌ |
| `fix/<task-id>-<slug>` | 缺陷修复 | 合并后删除 | ❌ |
| `docs/<slug>` | 文档修改 | 合并后删除 | ❌ |
| `experiment/<slug>` | 实验性代码（可不合并） | 长期或删除 | ❌ |

### 2.2 分支命名示例

```
feature/T-021-document-upload
feature/T-045-agent-trace-panel
fix/T-058-citation-page-offset
docs/api-contract-sse-events
experiment/chunk-size-comparison
```

**规则**：
- `<task-id>` 对应 [task-backlog.md](../planning/task-backlog.md) 中的编号。
- `<slug>` 使用小写英文与连字符，2~5 个单词。
- 禁止使用中文分支名、禁止使用 `master`。

### 2.3 分支操作流程

```bash
# 1. 从 develop 拉新分支
git checkout develop
git pull origin develop
git checkout -b feature/T-021-document-upload

# 2. 开发、提交（小步多次）
git add <具体文件>          # 禁止 git add .
git commit -m "feat(doc): 实现文档上传接口"

# 3. 推送
git push -u origin feature/T-021-document-upload

# 4. 在 GitHub 创建 PR → develop
# 5. 评审通过后合并（Squash merge）
# 6. 删除远程分支
```

### 2.4 合并策略

| 目标 | 策略 | 理由 |
| --- | --- | --- |
| `feature/*` → `develop` | **Squash merge** | 保持 develop 历史线性、一个 PR 一个提交 |
| `develop` → `main` | **Merge commit** | 保留发布节点 |
| `hotfix/*` → `main` + `develop` | Merge commit | 同步修复 |

---

## 3. Commit Message 规范

### 3.1 格式（Conventional Commits）

```
<type>(<scope>): <subject>

[optional body]

[optional footer]
```

### 3.2 Type 取值

| Type | 含义 | 示例 |
| --- | --- | --- |
| `feat` | 新功能 | `feat(chat): 支持 SSE 流式回答` |
| `fix` | 缺陷修复 | `fix(rag): 修复页码偏移 1 位的问题` |
| `docs` | 文档变更 | `docs(api): 补充 SSE 事件说明` |
| `style` | 格式调整（不影响逻辑） | `style(frontend): 统一引号风格` |
| `refactor` | 重构（不改功能） | `refactor(agent): 抽取工具基类` |
| `test` | 测试相关 | `test(chunker): 增加边界用例` |
| `chore` | 构建/依赖/配置 | `chore(deps): 升级 fastapi 到 0.115` |
| `perf` | 性能优化 | `perf(retrieval): 批量查询父块` |
| `ci` | CI 配置 | `ci: 增加前端产物密钥扫描` |

### 3.3 Scope 取值

`api` / `agent` / `rag` / `kg` / `frontend` / `doc` / `chat` / `graph` / `db` / `deps` / `ci` / `docs` / `eval`

### 3.4 Subject 规则

- 中文描述，动词开头（"实现"、"修复"、"补充"）。
- 不超过 50 个字符。
- 结尾不加句号。
- 不使用"更新代码"、"修改"等无信息量的描述。

### 3.5 示例

```
feat(rag): 实现 BM25 与向量的 RRF 融合检索
fix(api): 修复文档删除后引用未标记失效
docs(arch): 补充跨学期检索的技术差异论证
test(agent): 增加工具选择正确率的评估用例
chore(deps): 锁定 chromadb 版本到 0.5.x
```

**禁止**：
- `update`、`fix bug`、`修改`、`123`、`.` 等无意义消息。
- 一次提交包含多个不相关改动。

### 3.6 AI 辅助提交标注

使用 AI 生成或大幅修改的代码，在 commit body 中标注：

```
feat(kg): 实现概念同义合并

AI-assisted: 使用 AI 生成初版，人工修改合并阈值与边界处理
Reviewed-by: <队长姓名>
```

---

## 4. Pull Request 规范

### 4.1 PR 标题

与 commit message 格式一致：`<type>(<scope>): <subject>`

### 4.2 PR 描述模板

```markdown
## 关联任务
- Closes #<issue-number>
- 任务编号：T-021

## 变更内容
- 新增文档上传接口
- 实现 SHA-256 去重
- 增加处理任务状态查询

## 变更类型
- [ ] 新功能
- [ ] 缺陷修复
- [ ] 重构
- [ ] 文档
- [ ] 测试
- [ ] 配置/依赖

## 自测情况
- [ ] 本地单元测试通过（`pytest`）
- [ ] 本地前端检查通过（`npm run lint && npm run typecheck`）
- [ ] 手动验证核心路径（描述步骤）
- [ ] 无新增 lint 警告

## 影响范围
- 影响的模块：`backend/app/api/v1/documents.py`、`backend/app/services/ingestion_service.py`
- 是否影响 API 契约：是 / 否（若是，附 `openapi.yaml` diff）
- 是否影响数据库结构：是 / 否（若是，说明迁移方式）

## 安全自查
- [ ] 未提交任何真实密钥、`.env`、个人资料
- [ ] 未在日志中输出敏感信息
- [ ] 新增的外部调用有超时与重试

## 截图/录屏（UI 变更必填）
```

### 4.3 评审规则

| 规则 | 说明 |
| --- | --- |
| 最小评审人数 | 1 人（队长） |
| 评审时限 | 24 小时内响应 |
| 必须通过的检查 | CI 全绿 |
| 禁止自审自合 | 作者不能批准自己的 PR（队长也一样，需另一人 LGTM，或记录"紧急自合并"原因） |
| 评审关注点 | 正确性 > 安全 > 可读性 > 性能 > 风格 |
| 评论分级 | `[blocking]` 必须改；`[suggestion]` 建议改；`[nit]` 可选 |

### 4.4 合并前检查清单

- [ ] CI 全部通过
- [ ] 至少 1 人 approve
- [ ] 无未解决的 `[blocking]` 评论
- [ ] 无冲突
- [ ] PR 描述完整
- [ ] 若涉及 API 变更，`openapi.yaml` 已同步
- [ ] 若涉及数据库变更，已说明迁移方案

### 4.5 紧急合并（Hotfix）

演示前 24 小时内，允许队长直接向 `main` 提交修复，但必须：
1. 在 PR 中标注 `[EMERGENCY]`。
2. 事后 24 小时内补评审记录。
3. 同步到 `develop`。

---

## 5. 文件命名规范

见 [09 工程结构 §6](./09-project-structure.md#6-命名规范)。补充：

| 场景 | 规则 |
| --- | --- |
| 临时文件 | 放 `scripts/tmp/`（gitignore），不散落根目录 |
| 测试数据 | 放 `tests/fixtures/`，命名 `sample.<ext>` |
| 文档图片 | 放 `docs/assets/`，命名 `kebab-case.png` |
| 日志文件 | `logs/<module>-YYYYMMDD.log` |

---

## 6. API 变更流程

### 6.1 变更分级

| 级别 | 定义 | 示例 | 处理 |
| --- | --- | --- | --- |
| **PATCH** | 向后兼容 | 新增可选字段、新增接口 | 直接改，更新文档 |
| **MINOR** | 轻微不兼容 | 字段类型放宽、默认值变化 | 需前端确认 |
| **MAJOR** | 破坏性 | 删除字段、改字段名、改语义 | 需队长批准 + 版本升级 |

### 6.2 变更流程（强制）

```mermaid
flowchart TD
    A["提出变更需求"] --> B["修改 docs/contracts/openapi.yaml"]
    B --> C["更新 docs/architecture/07-api-contract.md"]
    C --> D["更新 docs/contracts/mock/*.json"]
    D --> E["更新前端类型 frontend/src/types/*.ts"]
    E --> F["在 PR 描述中附 openapi diff"]
    F --> G["队长评审"]
    G --> H["合并到 develop"]
    H --> I["后端实现 + 前端接入"]
```

**顺序要求**：**先改契约，再改实现**。禁止"先写代码后补文档"。

### 6.3 契约一致性检查

| 检查项 | 时机 | 方式 |
| --- | --- | --- |
| OpenAPI 语法 | CI | `openapi-spec-validator` |
| 后端实现与契约一致 | CI（阶段三） | FastAPI 自动生成 schema 与 `openapi.yaml` diff |
| Mock 符合 schema | CI | `ajv` 校验 |
| 前端类型与契约一致 | CI（阶段三） | `openapi-typescript` 生成后 `git diff --exit-code` |

> **本阶段状态**：后端未实现，CI 检查项为**设计规划**，尚未配置。

### 6.4 变更记录

所有 MAJOR 变更记录在 `docs/ai-records/` 下的变更日志中（或建立 `docs/CHANGELOG.md`，待定）。

---

## 7. API 密钥与敏感信息管理规范

> 本节为补充要求"API 密钥与团队协作安全规范"的落地条款，与 [02 系统架构 §9](./02-system-architecture.md#9-api-密钥与数据安全架构) 配套。

### 7.1 九条硬性规则

| 编号 | 规则 | 违反后果 |
| --- | --- | --- |
| **SEC-R1** | **DeepSeek API 统一由 FastAPI 后端调用，React 前端不得持有 API Key** | 立即吊销 Key，回滚提交 |
| **SEC-R2** | **统一通过环境变量 `DEEPSEEK_API_KEY` 读取密钥**，不得使用其他变量名或硬编码 | 立即整改 |
| **SEC-R3** | **禁止在源代码、AI 对话、日志、设计文档、测试报告中写入真实密钥** | 立即吊销 + 清理历史 |
| **SEC-R4** | 工程初始化时创建 `.env.example`，并通过 `.gitignore` 排除真实 `.env` 文件 | 立即整改 |
| **SEC-R5** | **禁止将真实 API Key、个人学习资料、本地模型权重、运行时数据库提交至 GitHub** | 立即清理仓库 |
| **SEC-R6** | 建议不同团队成员、不同用途使用独立 API Key | 建议（非强制） |
| **SEC-R7** | 设计 API 调用超时、异常处理、重试次数限制及费用控制机制 | 实现时必须包含 |
| **SEC-R8** | 本地 Qwen3-Embedding-0.6B **不需要云端 Embedding API Key** | 无需配置 |
| **SEC-R9** | 发送至 DeepSeek API 的检索上下文遵循最小必要原则；**不得宣称系统完全本地化或完全隐私保护** | 对外表述必须准确 |

### 7.2 密钥生命周期管理

| 阶段 | 操作 | 责任人 |
| --- | --- | --- |
| 申请 | 各成员在 DeepSeek 控制台自行申请独立 Key | 各成员 |
| 配置 | 写入本机 `.env`，**不通过聊天工具明文传递** | 各成员 |
| 使用 | 仅后端进程读取，前端不可见 | 队长（架构保证） |
| 轮换 | 演示前 3 天、比赛结束后各轮换一次 | 队长 |
| 吊销 | 成员离队、怀疑泄露、比赛结束 | 队长 |

### 7.3 密钥存储与传递规则

| 场景 | 允许 | 禁止 |
| --- | --- | --- |
| 本地开发 | `.env` 文件（gitignore） | 硬编码在 `.py`/`.ts` 中 |
| 团队共享 | 密码管理器（1Password/Bitwarden）或面对面 | 微信、QQ、邮件、群公告、截图 |
| CI/CD | GitHub Repository Secrets | 写入 workflow 文件 |
| 演示环境 | 演示机 `.env` | 写在 PPT、演示文稿、白板 |
| 文档 | `.env.example`（空值） | 任何真实值、任何前缀匹配的字符串 |

### 7.4 禁止提交清单（`.gitignore` 必须覆盖）

```gitignore
# 密钥与环境
.env
.env.*
!.env.example
*.pem
*.key
secrets/
credentials/

# 数据库与运行时
*.db
*.sqlite
*.sqlite3
data/
storage/
logs/
*.log

# 模型权重
storage/models/
*.safetensors
*.bin
*.pt
*.pth
*.onnx
*.gguf

# 个人资料
sample-data/private/
*.pdf
*.docx
!docs/**/*.pdf
!sample-data/public/**/*.pdf
!tests/fixtures/*.pdf
!tests/fixtures/*.docx

# 依赖与构建
.venv/
venv/
__pycache__/
*.pyc
node_modules/
dist/
build/
.pytest_cache/
.ruff_cache/
.mypy_cache/
coverage/
htmlcov/

# 编辑器
.vscode/
.idea/
*.swp
.DS_Store

# AI 工具临时文件
.cursor/
.aider*
*.aider.chat.history.md
```

> **`*.pdf` 排除规则说明**：默认排除所有 PDF（防止误传个人资料），但通过 `!` 白名单允许文档目录、样例目录与测试 fixture 中的 PDF。新增需提交的 PDF 时必须显式添加白名单，并在 PR 中说明来源。

### 7.5 泄露检测机制

| 层级 | 机制 | 时机 |
| --- | --- | --- |
| L1 本地钩子 | `scripts/scan_secrets.py` 扫描暂存区 | `pre-commit`（可选） |
| L2 CI 扫描 | 正则扫描 `sk-[a-zA-Z0-9]{20,}`、`Bearer [A-Za-z0-9]{20,}` | 每次 push |
| L3 前端产物 | `grep -r "sk-" frontend/dist/` 必须为空 | 前端构建后 |
| L4 人工评审 | PR 检查清单中的"安全自查" | 每次 PR |
| L5 定期审计 | 每月检查 Git 历史中的疑似密钥 | 每月 |

**扫描脚本规则（设计）**：

```python
PATTERNS = [
    r"sk-[a-zA-Z0-9]{20,}",                    # OpenAI 风格
    r"sk-[a-zA-Z0-9]{32,}",                    # DeepSeek 风格
    r"Bearer\s+[A-Za-z0-9\-_\.]{20,}",         # Bearer token
    r"DEEPSEEK_API_KEY\s*=\s*[^\s\"']{10,}",   # 赋值了真实值
    r"api[_-]?key\s*[:=]\s*[\"'][^\"']{16,}",  # 通用
]
```

### 7.6 泄露应急处置流程

```mermaid
flowchart TD
    A["发现疑似密钥泄露"] --> B["1. 立即在 DeepSeek 控制台吊销该 Key"]
    B --> C["2. 生成新 Key，更新本机 .env"]
    C --> D["3. 评估泄露范围：<br/>是否已 push？是否已公开？"]
    D --> E{"已 push 到 GitHub?"}
    E -- 否 --> F["本地删除并重新提交（amend 或 reset）"]
    E -- 是 --> G["4. 使用 git filter-repo 清理历史<br/>（需队长批准）"]
    G --> H["5. 强制推送并通知所有成员重新 clone"]
    H --> I["6. 检查 GitHub Secret Scanning 告警"]
    I --> J["7. 在 ai-records 记录事件（不含密钥内容）"]
    F --> J
    J --> K["8. 复盘：补充检测规则"]
```

**注意**：`git filter-repo` + 强制推送会重写历史，**必须队长批准**，且需通知所有成员。

### 7.7 日志与错误信息规范

| 规则 | 说明 |
| --- | --- |
| 禁止打印配置对象 | `logger.info(settings)` 会泄露 Key |
| 使用 `SecretStr` | `settings.DEEPSEEK_API_KEY` 类型为 `SecretStr`，`repr` 自动脱敏 |
| 异常透传前剥离敏感头 | `httpx` 异常可能含 `Authorization`，需过滤 |
| 用户可见错误不含内部细节 | "服务配置异常"而非"Key 无效: sk-xxx" |
| 前端错误展示 | 直接展示后端 `error.message`（已脱敏），不拼接请求头 |

### 7.8 AI 辅助开发中的密钥规则

| 场景 | 规则 |
| --- | --- |
| 向 AI 提问时粘贴代码 | **先删除所有密钥、真实路径、个人资料** |
| AI 生成的代码含占位 Key | 必须替换为 `os.getenv("DEEPSEEK_API_KEY")`，不得保留占位值 |
| AI 生成的 `.env` 示例 | 必须为空值，不得填入任何看起来像真实 Key 的字符串 |
| AI 对话记录提交 | 提交前检查是否含密钥、真实资料、个人信息 |
| AI 生成的测试数据 | 使用虚构数据（`测试学生`、`示例课程`），不使用真实姓名学号 |

### 7.9 数据隐私规范

| 数据类型 | 处理 |
| --- | --- |
| 真实课程资料 | 仅本地测试，**不提交**；如需演示用，自制或脱敏 |
| 个人身份信息（姓名、学号） | 不出现在代码、文档、样例数据中 |
| 对话记录 | 评估报告导出时脱敏（替换为 `[用户A]`） |
| 日志中的用户问题 | 可记录用于调试，但**不得提交到仓库** |
| 截图 | 提交前检查是否含真实文件名、路径、个人信息 |

### 7.10 安全相关配置基线

| 配置项 | 基线值 | 说明 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | 空（`.env.example`） | 真实值仅在本机 `.env` |
| `DEEPSEEK_MAX_RETRIES` | 2 | 防止费用失控 |
| `DEEPSEEK_TIMEOUT_SECONDS` | 60 | 防止挂起 |
| `AGENT_MAX_TOOL_CALLS` | 6 | 防止循环 |
| `AGENT_MAX_RETRIES` | 2 | 防止循环 |
| `MAX_UPLOAD_MB` | 50 | 防止磁盘打满 |
| `CORS_ORIGINS` | `http://localhost:5173` | 禁止 `*` |
| `LOG_LEVEL` | `INFO` | 生产不用 DEBUG（避免泄露请求体） |

---

## 8. Python 代码规范

### 8.1 工具链

| 工具 | 用途 | 配置 |
| --- | --- | --- |
| **Ruff** | Lint + Format（替代 flake8/isort/black） | `backend/pyproject.toml` |
| **pytest** | 测试 | `backend/pyproject.toml` |
| **pytest-cov** | 覆盖率 | — |

**Ruff 配置（设计）**：

```toml
[tool.ruff]
line-length = 100
target-version = "py312"
src = ["app", "tests"]

[tool.ruff.lint]
select = [
    "E",    # pycodestyle errors
    "W",    # pycodestyle warnings
    "F",    # pyflakes
    "I",    # isort
    "N",    # pep8-naming
    "UP",   # pyupgrade
    "B",    # flake8-bugbear
    "C4",   # flake8-comprehensions
    "SIM",  # flake8-simplify
    "TID",  # flake8-tidy-imports（跨层依赖检查）
    "RUF",  # ruff 自有规则
]
ignore = ["E501"]   # 行长由 formatter 处理

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]     # 允许 assert

[tool.ruff.format]
quote-style = "double"
indent-style = "space"
```

### 8.2 代码风格

| 项 | 规范 |
| --- | --- |
| 缩进 | 4 空格 |
| 行长 | ≤ 100 字符 |
| 引号 | 双引号（Ruff format 自动） |
| 类型注解 | **所有公开函数必须有**参数与返回值注解 |
| Docstring | 公开类/函数必须有，Google 风格 |
| 导入顺序 | 标准库 → 第三方 → 本项目（Ruff isort 自动） |
| 命名 | 见 09 §6.2 |
| 魔法数字 | 提取为常量或配置 |
| 异常 | 禁止裸 `except:`；捕获具体异常 |
| 可变默认参数 | 禁止 `def f(x=[])` |

### 8.3 类型注解要求

```python
# ✅ 正确
def hybrid_search(
    query: str,
    filters: SearchFilters | None = None,
    top_n: int = 8,
) -> list[SearchResult]:
    ...

# ❌ 错误（缺注解）
def hybrid_search(query, filters=None, top_n=8):
    ...
```

**允许 `Any` 的场景**：仅限 LLM 返回的原始 JSON，且需立即校验转换为具体类型。

### 8.4 异步规范

| 规则 | 说明 |
| --- | --- |
| I/O 用 async | HTTP、DB、文件读取尽量 async |
| CPU 密集用线程池 | Embedding 推理用 `asyncio.to_thread` 或 `run_in_threadpool` |
| 禁止在 async 函数中调用阻塞库 | 如 `requests`、`time.sleep` |
| DB Session | 每请求一个 session，通过依赖注入 |
| 长任务 | 用 `ThreadPoolExecutor`，不阻塞 event loop |

### 8.5 错误处理

```python
# ✅ 正确：自定义异常 + 错误码
class DocumentNotFoundError(AppError):
    code = "DOCUMENT_NOT_FOUND"
    http_status = 404

# ❌ 错误：裸抛 HTTPException 且无错误码
raise HTTPException(status_code=404, detail="not found")
```

**要求**：
- 业务异常统一继承 `AppError`，携带 `code`、`http_status`、`details`。
- 全局异常处理器转换为统一错误结构。
- 未捕获异常记录堆栈（脱敏），返回 `INTERNAL_ERROR`，**不暴露堆栈给前端**。

### 8.6 日志规范

| 规则 | 说明 |
| --- | --- |
| 使用 `logger = logging.getLogger(__name__)` | 不用 `print` |
| 结构化字段 | `logger.info("document_ingested", extra={"document_id": ..., "chunks": ...})` |
| 禁止记录全文 | 只记 ID、数量、耗时 |
| 禁止记录密钥 | 见 §7.7 |
| 级别使用 | DEBUG 调试细节；INFO 业务节点；WARNING 可恢复异常；ERROR 需人工介入 |

---

## 9. TypeScript 代码规范

### 9.1 工具链

| 工具 | 用途 | 配置 |
| --- | --- | --- |
| **TypeScript** | 类型检查 | `tsconfig.json`（`strict: true`） |
| **ESLint** | Lint | `eslint.config.js`（flat config） |
| **Prettier** | 格式化 | `.prettierrc` |
| **Vitest** | 单测 | `vite.config.ts` |
| **Playwright** | E2E | `playwright.config.ts` |

### 9.2 严格模式要求

```json
{
  "compilerOptions": {
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedIndexedAccess": true,
    "exactOptionalPropertyTypes": false,
    "jsx": "react-jsx",
    "moduleResolution": "bundler",
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"]
  }
}
```

### 9.3 代码风格

| 项 | 规范 |
| --- | --- |
| 缩进 | 2 空格 |
| 引号 | 单引号（Prettier） |
| 分号 | 有 |
| 行长 | ≤ 100 |
| 尾随逗号 | `all` |
| 组件定义 | **函数组件 + 箭头函数**，禁止 class 组件 |
| 导出 | 具名导出优先，`default` 仅用于页面与路由懒加载 |
| Props | 必须定义 `interface XxxProps` |
| 事件处理 | 命名 `handleXxx` |

### 9.4 React 规范

| 规则 | 说明 |
| --- | --- |
| Hooks 顺序 | 固定顺序，不在条件语句中调用 |
| 依赖数组 | 必须完整（ESLint 检查） |
| `useMemo`/`useCallback` | 仅在性能问题出现时使用，不滥用 |
| 副作用 | `useEffect` 中必须有清理函数（订阅、定时器） |
| 列表 key | 使用稳定 ID，禁止用 index（除非静态列表） |
| 组件大小 | 单文件 ≤ 300 行，超出拆分 |
| 状态提升 | 跨组件状态用 Zustand，不层层透传 |

### 9.5 类型规范

| 规则 | 说明 |
| --- | --- |
| 禁止 `any` | 用 `unknown` + 类型守卫 |
| 禁止 `@ts-ignore` | 用 `@ts-expect-error` 并附原因 |
| API 类型 | 集中在 `types/`，与契约对齐 |
| 联合类型 | 用字面量联合而非 `enum`（更轻量） |
| 可选字段 | 用 `?` 或 `| null`，明确区分"缺失"与"为空" |

### 9.6 导入规范

```typescript
// 1. 第三方
import { useState } from 'react';
import { Button } from 'antd';

// 2. 内部绝对路径（配置 @ 别名）
import { useChatStore } from '@/stores/chatStore';
import type { ChatMessage } from '@/types/chat';

// 3. 相对路径（同目录）
import { formatDate } from './format';
```

**规则**：
- 类型导入用 `import type`。
- 配置 `@` 别名指向 `src/`。
- 禁止深层相对路径（`../../../`）。

### 9.7 样式规范

| 规则 | 说明 |
| --- | --- |
| 优先 Ant Design 组件 | 减少自定义样式 |
| 自定义样式 | CSS Module 或内联 style（简单场景） |
| 禁止全局 CSS 污染 | 除 `global.css` 外不用全局选择器 |
| 主题 | 通过 AntD `ConfigProvider` 统一 |

---

## 10. 依赖版本锁定规范

| 项 | 规范 |
| --- | --- |
| 后端 | `pyproject.toml` 声明范围，`uv.lock` 锁定精确版本，**lock 文件必须提交** |
| 前端 | `package.json` 声明 `^x.y.z`，`package-lock.json` 锁定，**必须提交** |
| 新增依赖 | 需在 PR 中说明理由、体积影响、许可证 |
| 升级依赖 | 单独 PR，说明变更与测试结果 |
| 禁止 | `latest`、`*`、git 依赖、本地路径依赖 |
| 安全审计 | 每月执行 `uv pip list --outdated`、`npm audit` |

**允许的补充依赖**（见 [00 §8](./00-project-overview.md#8-技术栈总览已确定不得擅自替换)）：需队长批准并记录在 `ai-records`。

---

## 11. 环境变量管理规范

| 规则 | 说明 |
| --- | --- |
| 单一来源 | 所有配置经 `app/core/config.py` 的 `Settings` 读取 |
| 命名 | `UPPER_SNAKE_CASE` |
| 前缀 | 后端无前缀；前端仅 `VITE_` |
| 默认值 | 开发友好的默认值，生产必须显式配置 |
| 敏感项 | 用 `SecretStr` |
| 文档 | 每个变量在 `.env.example` 与 02 §6.2 中有说明 |
| 前端暴露 | **仅 `VITE_` 前缀**，且不得含密钥 |
| 校验 | 启动时校验必填项（除密钥外），缺失则拒绝启动 |

---

## 12. AI 辅助开发规范

### 12.1 适用场景

两名队员无编程基础，主要依赖 AI 生成代码。为避免失控，制定以下规范。

### 12.2 使用流程

```mermaid
flowchart TD
    A["领取任务卡"] --> B["阅读任务卡的输入/输出/验收标准"]
    B --> C["准备上下文：<br/>相关文档 + 已有代码片段（脱敏）"]
    C --> D["向 AI 提问，要求：<br/>1. 说明思路<br/>2. 给出完整代码<br/>3. 列出依赖"]
    D --> E["人工审查生成结果"]
    E --> F{"能看懂吗？"}
    F -- 否 --> G["要求 AI 逐行解释<br/>或简化方案"]
    G --> E
    F -- 是 --> H["本地运行验证"]
    H --> I{"通过验收标准？"}
    I -- 否 --> J["把错误信息反馈给 AI"]
    J --> H
    I -- 是 --> K["提交 PR，标注 AI-assisted"]
```

### 12.3 AI 使用红线

| 编号 | 红线 |
| --- | --- |
| AI-R1 | **禁止**把真实 API Key、真实个人资料、他人隐私粘贴给 AI |
| AI-R2 | **禁止**直接提交未经运行验证的 AI 生成代码 |
| AI-R3 | **禁止**提交自己看不懂的代码（必须能解释每一行在做什么） |
| AI-R4 | **禁止**让 AI 修改核心算法（RRF、引用校验、状态图）而不经队长评审 |
| AI-R5 | **禁止**用 AI 编造测试结果、性能数据 |
| AI-R6 | **禁止**让 AI 生成 `.env` 真实值 |
| AI-R7 | 引入新依赖必须人工确认（AI 常推荐不必要依赖） |

### 12.4 提问模板

```
【背景】
项目：学脉通（跨学期 RAG 知识脉络引擎）
技术栈：Python 3.12 / FastAPI / SQLAlchemy 2.0 / ChromaDB / LangGraph
当前模块：backend/app/rag/fusion.py

【任务】
实现 RRF 融合函数，输入两路检索结果的 chunk_id 列表，输出融合排序。

【约束】
- 只用标准库
- 函数签名：def rrf_fusion(rankings: dict[str, list[str]], k: int = 60, top_n: int = 8) -> list[tuple[str, float]]
- 需要类型注解和 docstring
- 同分时双路命中优先

【已有代码】
（粘贴相关代码，已删除密钥与真实路径）

【期望输出】
1. 先说明思路（3 行内）
2. 再给完整代码
3. 最后给 3 个测试用例
```

### 12.5 代码审查要点（针对 AI 生成代码）

| 检查项 | 说明 |
| --- | --- |
| 是否引入未批准依赖 | AI 常"顺手"引入 `numpy`、`pandas` 等 |
| 是否有硬编码 | 路径、URL、密钥、魔法数字 |
| 异常处理是否合理 | AI 常写裸 `except` 或吞异常 |
| 是否有安全漏洞 | SQL 拼接、路径穿越、命令注入 |
| 是否符合项目结构 | 文件放对位置、命名符合规范 |
| 是否有测试 | 核心逻辑必须有测试 |
| 是否有过度设计 | AI 常生成不必要的抽象层 |
| 注释是否准确 | AI 注释常与实际逻辑不符 |

### 12.6 AI 辅助记录

每次使用 AI 完成非平凡任务（> 50 行代码或涉及算法），在 `docs/ai-records/` 记录：

```markdown
## YYYY-MM-DD 任务名

- 使用工具：<AI 工具名>
- 任务：<简述>
- 输入：<提供的上下文（脱敏）>
- 输出：<生成的产物>
- 人工修改：<修改了什么，为什么>
- 验证方式：<如何验证正确性>
- 遗留问题：<未解决的点>
```

### 12.7 `AGENTS.md` 规范（★ 项目根目录的 AI 入口文件）

#### 12.7.1 定位与必要性

三名成员都大量依赖 AI 编程。若不提供统一入口，AI 会：

- 猜错技术栈（如擅自引入 Redis、Alembic）
- 违反安全约束（如把 Key 写进前端）
- 改错模块（如队员 C 的 AI 去改后端）
- 读错文档（如改检索时读了 08 前端设计）

`AGENTS.md` 的作用就是**用最少的 token 把 AI 约束在正确范围内**。

| 项 | 规定 |
| --- | --- |
| 位置 | 项目根目录（唯一一份，子目录不放） |
| 创建时机 | **阶段四工程初始化**（本阶段只设计，不创建） |
| 长度 | ≤ 200 行 |
| 语言 | 中文（技术名词与代码标识符用英文） |
| 权威性 | 与 `docs/` 冲突时，**以 `docs/` 为准**，并立即修正 `AGENTS.md` |

#### 12.7.2 必须包含的 9 个部分

详见 [09 §13.2](./09-project-structure.md#132-必须包含的-9-个部分)，摘要如下：

| # | 部分 | 关键内容 |
| --- | --- | --- |
| 1 | 固定项目名称 | 「学脉通——跨学期个人资料的RAG知识脉络引擎」，不得改名 |
| 2 | 核心技术栈 | 四层技术 + **禁止引入清单** |
| 3 | 项目目录说明 | 顶层 8 行，指向 09 完整树 |
| 4 | 长期安全约束 | 6 条红线（密钥、提交、日志、隐私声明、不可信数据） |
| 5 | Git 操作规则 | 分支命名、Commit 格式、禁止 `add .` 与 `push -f` |
| 6 | 团队模块边界 | 三人目录所有权 |
| 7 | 接口契约位置 | `openapi.yaml` 为唯一真相源，Mock 位置 |
| 8 | 测试与验收要求 | 提交前命令 + 4 条核心不变量 |
| 9 | 文档读取规则 | "做 X 先读 Y"映射表 |

#### 12.7.3 四条核心不变量（必须写入 `AGENTS.md` 第 8 节）

这四条是**任何代码都不得破坏**的硬约束，也是 AI 最容易出错的地方：

| # | 不变量 | 违反后果 |
| --- | --- | --- |
| INV-1 | 答案中的 `[n]` 必须能在 `citations` 中找到（**幻觉引用率 = 0**） | 创新点崩塌 |
| INV-2 | `prerequisite_of` 边必须有 `evidence_chunk_id` 且非空 | 知识图谱失去可信度 |
| INV-3 | 只有 `status='ready'` 的文档版本参与检索 | 用户看到半成品/已删内容 |
| INV-4 | `rrf_score` **不得**展示为百分比或"可信度" | 虚假宣传，技术表述错误 |

> **实现建议**：把 INV-1~4 写成单元测试（`tests/unit/test_invariants.py`），CI 中必须通过。

#### 12.7.4 与 `docs/` 的分工

| 内容 | `AGENTS.md` | `docs/` |
| --- | --- | --- |
| 项目名称 | ✅ | ✅ |
| 技术栈 | ✅ 精简 | ✅ 完整 + 理由 |
| 目录树 | ✅ 顶层 | ✅ 完整 |
| 安全约束 | ✅ 红线 | ✅ 完整规范（§7） |
| 接口字段 | ❌ | ✅ `openapi.yaml` |
| 算法细节 | ❌ | ✅ 04/05/06 |
| 验收标准 | ✅ 4 条不变量 | ✅ 完整表格 |

**判定原则**：`AGENTS.md` 只回答"**不能做什么**"和"**该去哪读**"，不回答"**具体怎么做**"。

#### 12.7.5 各成员使用 `AGENTS.md` 的方式

| 成员 | 使用方式 |
| --- | --- |
| 队长 | 每次让 AI 改核心模块前，把 `AGENTS.md` 全文 + 对应设计文档章节一起给 AI |
| 队员 B | 写解析器前给 AI：`AGENTS.md` + `04 §2` + `parsers/base.py` |
| 队员 C | 写页面前给 AI：`AGENTS.md` + `08` 对应章节 + Mock 数据 |

**禁止**：只给 AI 一句"帮我写个 PDF 解析器"而不给任何上下文——这是返工的主要来源。

#### 12.7.6 维护责任

| 触发条件 | 责任人 | 动作 |
| --- | --- | --- |
| 技术栈变更 | 队长 | 同步更新第 2 节 |
| 安全规范变更 | 队长 | 同步更新第 4 节 |
| 模块边界调整 | 队长 | 同步更新第 6 节 |
| 新增核心不变量 | 队长 | 同步更新第 8 节 |
| 发现 AI 反复犯同一错误 | 任何人 | 提议补充到对应章节 |

---

## 13. 模块验收规范

### 13.1 通用验收清单

每个模块合并前必须满足：

- [ ] 功能符合任务卡的验收标准
- [ ] 单元测试覆盖核心逻辑（覆盖率 ≥ 70%）
- [ ] 无 Ruff / ESLint 错误
- [ ] 类型检查通过（`mypy` 可选，`tsc --noEmit` 必须）
- [ ] 无硬编码密钥/路径
- [ ] 日志不含敏感信息
- [ ] 错误处理完整（有错误码、有降级）
- [ ] 文档已更新（如涉及 API/DB）
- [ ] PR 描述完整，含自测步骤

### 13.2 分模块专项验收

| 模块 | 专项要求 |
| --- | --- |
| 文档解析 | 四类格式各有测试用例；页码/段落定位准确 |
| 切分 | 父子块关系正确；边界用例（超长段落、代码块）通过 |
| 检索 | 固定 query + 固定库结果可复现；过滤条件生效 |
| RRF | 有单测覆盖同分、单路命中、双路命中等场景 |
| 引用 | 非法编号被剥离；quote 与原文一致 |
| 智能体 | 工具选择正确；重试上限生效；降级路径可用 |
| 图谱 | 关系类型区分正确；`prerequisite_of` 必有证据 |
| API | 与 `openapi.yaml` 一致；错误码正确 |
| 前端 | 三态（loading/empty/error）齐全；无 `any` |

### 13.3 验收记录

验收结果记录在 [acceptance-criteria.md](../planning/acceptance-criteria.md)，由队长签字确认。

---

## 14. 文档规范

| 规则 | 说明 |
| --- | --- |
| 语言 | 中文（技术名词、代码标识符用英文） |
| 格式 | Markdown，标题层级从 `#` 开始，不跳级 |
| 表格 | 用于结构化信息，避免长段落 |
| 图 | Mermaid（架构图、流程图、时序图、ER 图） |
| 链接 | 内部链接用相对路径，外部链接注明来源 |
| 更新 | 代码变更涉及设计时，同步更新文档 |
| 状态标注 | 设计稿/已评审/已实现 三态标注 |
| 禁止 | 编造数据、声称未实现的功能 |

---

## 15. 待确认事项

| 编号 | 事项 | 建议 |
| --- | --- | --- |
| Q-15 | 是否强制 pre-commit 钩子 | 建议强制（防密钥泄露），但需培训队员 |
| Q-16 | 是否引入 mypy | 建议阶段三后期引入，先保证 Ruff + pytest |
| Q-17 | 覆盖率门槛 | 建议核心模块 70%，整体 50% |
| Q-18 | 是否使用 GitHub Projects 管理任务 | 建议使用（可视化进度） |
| Q-19 | AI 辅助记录粒度 | 建议仅记录非平凡任务，避免负担过重 |

---

## 16. 相关文档

- [02 系统架构 §9](./02-system-architecture.md#9-api-密钥与数据安全架构)（安全架构）
- [09 工程结构](./09-project-structure.md)
- [11 测试评估](./11-testing-evaluation.md)
- [12 技术风险](./12-technical-risks.md)
- [任务分工](../planning/team-division.md)
