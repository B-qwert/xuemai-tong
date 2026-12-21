# 阶段六：队长核心后端开发记录

> 文档状态：阶段六核心后端开发记录（2026-12-20）
> 分支：`feature/leader-core-backend`（从 `origin/develop` 创建）
> 起始 HEAD：`1a02b01a54da22e1674bbc824d57f57fd40551b8`
> 性质：**新增业务基础设施与业务 API**，不修改阶段五已有的 RAG / 智能体 / 预算代码
> 脱敏说明：本文档不含任何真实密钥、本机绝对路径或未脱敏的原始对话。

---

## 1. 任务背景与范围

阶段五已完成 AI 技术可行性验证，但**业务功能为零**。阶段六三人并行：
队长做核心后端，队员 B 做解析，队员 C 做前端。

本次任务边界（严格遵守）：

| 项 | 范围 |
| --- | --- |
| **做** | 数据库基础设施、18 张表模型、本地用户隔离、学期/课程/资料管理、安全上传、处理任务状态机、系统统计与配置状态、RAG/智能体预留读接口、测试 |
| **不做** | 检索 API、问答 SSE、会话管理、引用查询、知识图谱 API、版本对比 API、认证、解析实现、切分实现、向量化实现 |
| **不改** | `app/parsers/`、`rag/chunking/`、`sample-data/`、`evaluation/`、`frontend/`、`pyproject.toml`、`uv.lock`、`package-lock.json`、`docs/contracts/openapi.yaml` |
| **Git** | **未做任何 commit / push / PR / merge**（未获授权） |

---

## 2. 环境与工具

| 项 | 值 |
| --- | --- |
| 使用工具 | DeepSeek Harness（DSH）Web GUI 编码智能体 |
| 实际驱动模型 | `deepseek-v4.1-flash`（本次会话所用模型标识） |
| OS | Windows 10.0.26300（Build 26100） |
| Python | 3.12.10 |
| uv | 0.14.0 |
| Node / npm | v24.16.0 / 11.17.0 |
| Git | 2.54.0.windows.1 |
| 关键依赖 | fastapi 0.168.3、sqlalchemy 2.0.59、pydantic 2.14.4 |

**统一运行方式**：`uv run --no-sync ...`（`--no-sync` 避免改动依赖环境）。

---

## 3. 队长决策（本次任务）

| # | 决策项 | 决定 | 理由 |
| --- | --- | --- | --- |
| 1 | 数据归属过滤 | **P0 单用户也必须带 `user_id`** | 与旧设计相反；为 P1 多用户留出正确结构，避免后期大改 |
| 2 | 跨用户访问语义 | 返回 **404**，不是 403 | 403 会泄露"资源存在"这一信息 |
| 3 | 公共契约 | **不修改** `openapi.yaml` | 实现严格对齐既有契约；发现不一致只记录不改 |
| 4 | 解析能力 | 提供 `DocumentParserPort` + **明确的未实现适配器** | 不冒充已实现解析；队员 B 交付后直接替换 |
| 5 | RAG/智能体接口 | 只提供**只读查询**，不实现检索 | 不把"候选集查询"说成"检索已完成" |
| 6 | 语义核验 | 引用一律标 `semantic_support="not_checked"` | 引用 ID 合法 ≠ 内容受证据支持 |
| 7 | 图谱数据 | 概念/关系表为空时**如实返回空** | 禁止把阶段五合成图谱当真实抽取结果 |
| 8 | 真实 DeepSeek 请求 | **0 次** | 本阶段不涉及 LLM 业务流 |
| 9 | Git 写入 | **无** | 未获授权 |
| 10 | 健康检查列名错误 | **修正** `chunks.document_version_id` → `version_id` | 见 §7.1；这是假阴性缺陷，会误报数据库未初始化 |

---

## 4. 人工决策与人工修改

本次任务由 AI 生成全部代码，**队长（用户）在以下节点做了人工决策**：

| 节点 | 人工输入 |
| --- | --- |
| 任务下达 | 明确"只做队长核心后端"、列出 26 项验收要求、明确禁止事项 |
| 契约边界 | 明确"不得擅自改公共契约；如必须改需输出影响分析并暂停" |
| 数据隔离 | 明确 P0 也必须做 `user_id` 过滤（与旧设计相反） |
| 验收方式 | 要求真实执行命令并如实汇报 passed/skipped/failed |

**AI 自主完成的判断**（已记录理由，供队长复核）：

1. 把 `health_service.REQUIRED_TABLES["chunks"]` 的列名从 `document_version_id` 改为 `version_id`（详见 §7.1）。
2. 把 `tests/conftest.py` 的环境变量设置从 fixture 内部**上移到模块级**（详见 §7.2）。
3. 为 `tests/unit/test_health_checks.py` 增加 autouse 还原 fixture（详见 §7.3）。
4. 新增 `app/services/knowledge_ports.py` 而不是塞进 `document_service.py`，让 INV-3 候选集只有一个来源。
5. 新增 `app/core/startup.py` 把启动自检从 `main.py` 拆出，便于单测。

---

## 5. 交付物清单

### 5.1 新增文件（后端源码，44 个）

| 目录 | 文件 | 职责 |
| --- | --- | --- |
| `app/utils/` | `time.py` | UTC ISO 时间（带 `Z`）、解析 |
| | `ids.py` | UUID / ULID / 确定性 `chunk_id` |
| | `files.py` | 扩展名归一、文件名清洗、魔数校验、内容寻址存储、路径穿越防护 |
| `app/core/` | `constants.py` | 全部枚举、状态转换表、错误码、默认用户 |
| | `exceptions.py` | `AppError` 体系（400/404/409/410/413/415/422/501/503） |
| | `request_context.py` | ContextVar 保存 `request_id` |
| | `database.py` | Engine（逐连接 PRAGMA）、会话工厂、`get_db`、`session_scope` |
| | `schema_init.py` | 建表、默认用户、结构漂移检测 |
| | `security.py` | `resolve_current_user`（P1 唯一替换点） |
| | `error_handlers.py` | 统一错误响应（校验错误 400 而非 422） |
| | `middleware.py` | 纯 ASGI 请求上下文中间件（不破坏 SSE） |
| | `startup.py` | 启动自检编排（建表 → 漂移检测 → 任务恢复 → 临时文件清理） |
| `app/models/` | `base.py` 等 14 个 | 18 张表的 ORM 定义（`lazy="raise"` 禁 N+1） |
| `app/schemas/` | `common.py`、`semester.py`、`course.py`、`document.py`、`task.py` | 请求/响应模型 |
| `app/services/` | `semester_service.py`、`course_service.py` | 学期/课程 CRUD（全部带 `user_id`） |
| | `document_service.py` | 上传、去重、版本、下载、删除、重建 |
| | `task_service.py` | 任务状态机、重试、重启恢复 |
| | `parsing_port.py` | 解析端口 + **明确未实现**的适配器 |
| | `knowledge_ports.py` | INV-3 候选集、块引用、引用快照、图谱只读入口 |
| | `system_service.py` | 统计概览、配置状态（脱敏） |
| `app/api/` | `deps.py` | 依赖注入（当前用户、分页） |
| `app/api/v1/` | `semesters.py`、`courses.py`、`documents.py`、`tasks.py`、`system.py` | 业务路由 |

### 5.2 修改文件（6 个）

| 文件 | 改动 |
| --- | --- |
| `app/api/v1/router.py` | 挂载 6 个路由模块 |
| `app/main.py` | 中间件、异常处理器、lifespan 启动自检、描述文案 |
| `app/models/__init__.py` | 作为唯一模型注册点，导出 18 张表 |
| `app/services/health_service.py` | **修正** `REQUIRED_TABLES["chunks"]` 列名（§7.1） |
| `tests/conftest.py` | 模块级环境隔离 + 新增 4 个 fixture（§7.2） |
| `tests/unit/test_health_checks.py` | 新增 autouse 还原 fixture（§7.3） |

### 5.3 新增测试（9 个文件，261 个用例）

| 文件 | 用例数 | 覆盖 |
| --- | --- | --- |
| `tests/unit/test_database_infrastructure.py` | 26 | 建表、外键、约束、事务、WAL、漂移 |
| `tests/unit/test_user_isolation.py` | 19 | 双用户隔离、跨用户 404、检索过滤 |
| `tests/unit/test_task_state_machine.py` | 26 | 状态转换、重试、重启恢复、幂等 |
| `tests/unit/test_knowledge_ports.py` | 32 | INV-3、引用快照、图谱空态 |
| `tests/unit/test_utils_and_ports.py` | 35 | ID、时间、文件名、解析端口 |
| `tests/api/test_semesters_courses_api.py` | 37 | CRUD、分页、校验、409/404 |
| `tests/api/test_documents_api.py` | 57 | 上传、415/413/400、穿越、去重、下载、删除 |
| `tests/api/test_system_api.py` | 8 | 统计、配置脱敏 |
| `tests/api/test_contract_consistency.py` | 21 | 路径/方法/错误码/枚举/分页对齐契约 |
| `tests/conftest.py` | — | 新增 `db_engine`、`db_session`、`api_client`、`second_user` |

---

## 6. 关键实现说明

### 6.1 数据隔离（P0 也必须过滤）

`security.resolve_current_user()` 是唯一身份来源，返回固定的默认本地用户；
**不读取任何客户端传入的 `user_id`**。所有 service 函数的第一个业务参数都是 `user_id`，
所有查询都带 `user_id` 条件。跨用户访问统一抛 `*NotFoundError`（404）。

`knowledge_ports.eligible_versions_statement()` 是检索候选集的**唯一合法来源**，
把 INV-3 的四层条件（ready / 未删 / 当前版本 / 有块）集中到一处，
避免检索链路各处重复实现（也就避免漏加 `user_id`）。

### 6.2 上传安全

| 防护 | 实现 |
| --- | --- |
| 扩展名白名单 | `pdf/docx/md/txt`（`.markdown` → `md`） |
| 魔数校验 | PDF `%PDF`、DOCX `PK\x03\x04`；**改名伪装被拦截** |
| 大小限制 | 流式读取，超限即中止并删除临时文件（413） |
| 空文件 | 拒绝（400 `FILE_EMPTY`） |
| 路径穿越 | 存储名用 `{sha256}.{ext}`，与用户文件名无关；展示名经 `sanitize_filename` 清洗；`resolve_storage_path` 用 `is_relative_to` 兜底防人工改库 |
| 去重 | `sha256` 全局唯一；新文件 201、重复 200 + `duplicate=true` + `task=null` |
| 失败清理 | 任何异常都删除 `.part` 临时文件 |

### 6.3 任务状态机

```
queued → running → succeeded
                 ↘ failed → (retry 新建任务, attempt+1)
       ↘ canceled（用户取消 / 文档删除）
```

- 非法转换抛 `TaskConflictError`（409），终态不可回退。
- 同一版本并发去重：service 层检查 + 数据库部分唯一索引 `ux_tasks_active_version` 双保险。
- 重启恢复：把 `queued/running` 的僵尸任务标记 `failed`（`error_code=TASK_INTERRUPTED`），
  同时清理该版本残留文本块、把版本标记 `failed`；`AUTO_RETRY_ON_STARTUP=true` 时才自动重试。

### 6.4 启动自检顺序

1. 建表 + 默认用户（失败 → **抛异常阻止启动**）
2. 结构漂移检测（缺表/缺列写入日志）
3. 重启恢复（失败 → 记录 ERROR 但不阻止启动）
4. 上传临时目录清理（失败 → WARNING）

---

## 7. 发现的问题与修复

### 7.1 健康检查列名与设计不一致（已修正）

| 项 | 内容 |
| --- | --- |
| **现象** | 建好 18 张表后，`GET /health` 仍返回 `database.initialized=false` |
| **根因** | `health_service.REQUIRED_TABLES["chunks"]` 写的是 `document_version_id`，而设计（03 §3.5）与模型（`models/chunk.py`）用的是 `version_id` |
| **影响** | 假阴性：健康检查会一直报告数据库未初始化，掩盖真实故障 |
| **修复** | 改为 `version_id`，并加注释说明 |
| **验证** | 冒烟测试 `数据库已初始化 → initialized: True`；`tests/unit/test_health_checks.py` 与 `tests/api/test_health.py` 全部通过 |
| **回归风险** | `test_health_checks.py` 用自建表验证，不依赖具体列名集合，无回归 |

### 7.2 测试环境污染：`.env` 中的真实 Key 被读进测试进程（已修正）

| 项 | 内容 |
| --- | --- |
| **现象** | 单独跑 `tests/api/test_system_api.py` 通过；与 `test_agent_safety.py` 等一起跑时 `configured` 变成 `True` |
| **根因** | `app/core/config.py` 在**导入时**执行 `settings = get_settings()`，把 `backend/.env` 里的真实 Key 读进单例。pytest 先导入 `conftest.py` 再收集测试，而 `conftest.py` 当时把置空逻辑放在 **fixture 内部**——fixture 执行时单例早已建好 |
| **影响** | 测试进程内持有真实 Key；虽然测试用 `MockTransport` 不会真发请求，但这是明确的密钥泄露面 |
| **修复** | 把 `os.environ["DEEPSEEK_API_KEY"] = ""` 提到 `conftest.py` **模块级**（早于任何 `app.*` 导入） |
| **验证** | `test_agent_safety.py + test_system_api.py` 一起跑通过；全量 714 passed |
| **额外收益** | 即使有人误写真实请求，`DeepSeekClient` 也会因 Key 为空直接拒绝 |

### 7.3 健康测试污染全局配置（已修正）

| 项 | 内容 |
| --- | --- |
| **现象** | 单独跑 `test_health_checks.py` 后紧接着跑 `test_health.py`，后者全部 ERROR：`unable to open database file` |
| **根因** | `test_health_checks.py` 直接给 `health_service.settings.SQLITE_PATH` / `CHROMA_PERSIST_DIR` 赋临时路径且不还原；临时目录随测试结束被删除 |
| **影响** | 测试顺序敏感；`pytest -k` 局部运行会失败 |
| **修复** | 加 autouse fixture 保存并还原这两个配置项 |
| **验证** | 两个文件单独跑、一起跑均通过 |

### 7.4 重启恢复的块计数偏低（已修正）

| 项 | 内容 |
| --- | --- |
| **现象** | 单元测试断言 `cleaned_chunks == 2`，实际得到 `1` |
| **根因** | 用 `DELETE` 的 `rowcount` 统计，但 `chunks.parent_id` 自引用外键会级联删除子块，`rowcount` 不含级联部分 |
| **修复** | 先 `COUNT` 再 `DELETE` |
| **验证** | `test_recovery_cleans_residual_chunks` 通过 |

---

## 8. 实际执行的验证命令与结果

全部命令在 `backend/` 目录执行，均为**真实执行**。

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `uv run --no-sync pytest -p no:warnings` | **714 passed, 12 skipped**（82 s） |
| 2 | `uv run --no-sync ruff check .` | **All checks passed!** |
| 3 | `uv run --no-sync ruff format --check .` | **106 files already formatted** |
| 4 | `uv run --no-sync python ..\scripts\validate_contracts.py` | **7 项通过，0 失败** |
| 5 | 端到端冒烟（真实 uvicorn + 真实 SQLite + 真实文件） | **42/42 通过** |

### 8.1 测试数量变化

| 阶段 | passed | skipped | 说明 |
| --- | --- | --- | --- |
| 阶段五基线 | 453 | 12 | 本次改动前实测 |
| 阶段六 | **714** | **12** | 新增 261 个用例，**skip 数量未增加** |

12 个 skipped 全部是需要本地 Ollama 的集成测试（`XUEMAI_TEST_OLLAMA=1` 才启用），
与本次改动无关，**不计入通过**。

### 8.2 冒烟测试覆盖的 42 个断言

健康检查 200 / 数据库 initialized=True / 18 张表 / 未配置 Key / settings 不含密钥 /
创建学期 201 / 学期重名 409 / 创建课程 201 / 课程含 semester_name / 上传 201 /
标题取文件名 / sha256 正确 / 内容寻址落盘 / 重复上传 200 / duplicate=true / task=null /
非法格式 415 / 伪装 PDF 415 / 穿越文件名不报错 / 穿越文件名被清洗 / 未在存储根外建目录 /
任务查询 200 / 任务初始 queued / 任务含 document_id / 下载 200 / Range 206 /
文本块空列表 / 活跃任务时重建 409 / 统计 semesters=1 / 统计 documents=2 /
storage 字节>0 / X-Request-ID / X-Process-Time-Ms / 参数校验 400 / 删除 204 /
删除后列表为空 / include_deleted 可见 / 删除后任务被取消 / 有课程时删学期 409 /
404 结构正确 / OpenAPI 可获取 / 路径数 16。

---

## 9. 能力边界（必须如实说明）

| 功能 | 状态 | 说明 |
| --- | --- | --- |
| 数据库与 18 张表 | ✅ 已实现 | 真实 SQLite，真实外键与约束 |
| 学期/课程/资料 CRUD | ✅ 已实现 | 真实读写 |
| 安全上传与去重 | ✅ 已实现 | 真实文件落盘 |
| 任务状态机 | ✅ 已实现 | 真实状态转换与恢复 |
| **文档解析** | ❌ **未实现** | `NullParserAdapter` 永远抛 `PARSER_UNAVAILABLE`(501)。上传后任务停在 `queued`，不会有真实切分 |
| **切分 / 向量化** | ❌ **未实现** | 属于队员 B 与后续阶段 |
| **检索（向量 + BM25 + RRF）** | ❌ **未实现** | 只提供候选集查询（`knowledge_ports`），**不提供** `/search` |
| **问答 / SSE / 会话 / 引用** | ❌ **未实现** | 契约已定义，本阶段不做 |
| **知识图谱 / 版本对比** | ❌ **未实现** | 概念/关系表为空，接口如实返回空 |
| 认证 | ❌ 未实现（P0 设计如此） | 固定本地单用户 |
| Embedding / LLM 调用 | ❌ 本阶段 0 次 | 不涉及 |

**特别声明**：

- `GET /documents/{id}/chunks` 在未解析时返回**空列表**，不是"已切分但内容为空"。
- `GET /system/stats` 的 `vector_count`、`llm_calls`、`total_tokens` 恒为 `0`，
  因为本阶段没有向量流水线与 LLM 业务流，**不是**"已统计但为 0"。
- `knowledge_ports` 里所有引用快照的 `semantic_support` 恒为 `"not_checked"`。

---

## 10. 未完成项与技术债

| # | 项 | 原因 | 建议 |
| --- | --- | --- | --- |
| 1 | 解析适配器未接真实实现 | 队员 B 未交付 | B 交付 `app/parsers/registry.py` 后，`get_parser_adapter()` 自动切换，无需改业务代码 |
| 2 | `/documents/{id}/citations`、`/documents/{id}/diff` 未实现 | 依赖引用与版本对比 | 下一阶段补齐 |
| 3 | 无数据库迁移工具 | MVP 约定用 `create_all` + 手写迁移 | 字段变更需手写脚本；`detect_schema_drift` 已能提前报警 |
| 4 | 向量删除未接入 | 无向量流水线 | 接入 Chroma 后需在删除/重建路径补 `collection.delete` |
| 5 | 任务执行器未实现 | 解析/切分未就绪 | 目前任务只会停在 `queued`；重启会被恢复为 `failed` |
| 6 | 覆盖率未测量 | 未安装 `pytest-cov`（禁止装新依赖） | 阶段七统一测量 |
| 7 | `_tmp_stage06` 探针脚本 | 临时取证用 | **已删除**（2026-12-20），不属于交付物 |

---

## 11. 待队长确认的决策

| # | 事项 | 说明 |
| --- | --- | --- |
| 1 | `health_service.REQUIRED_TABLES` 已改为 `version_id` | 属队长权限范围，本次已修正；请复核 |
| 2 | 是否需要把 `REQUIRED_TABLES` 扩到 18 张表 | 当前是 6 张关键表子集；扩到 18 张更严格但会与既有测试预期冲突 |
| 3 | 是否需要在 `GET /documents` 返回 `current_version_id` 之外的字段 | 当前按契约实现 |
| 4 | `startup` 阶段是否应默认开启 `AUTO_RETRY_ON_STARTUP` | 当前默认 `false`（避免无解析器时反复失败） |

---

## 12. 重要交互摘录（脱敏）

| 轮次 | 队长要求 | AI 响应 |
| --- | --- | --- |
| 1 | 下达阶段六任务，列出 26 项验收要求与全部禁止事项 | 先读 `AGENTS.md` 与相关设计文档，确认基线（453 passed / 12 skipped），从 `develop` 建分支 |
| 2 | 强调"不得擅自改公共契约" | 发现 4 处契约与实现的不一致，只记录不修改，在报告中列出 |
| 3 | 强调"P0 也必须做 user_id 过滤" | 所有 service 与查询均带 `user_id`；`knowledge_ports` 集中候选集，避免漏过滤 |
| 4 | 强调"不得把 Mock 说成真实功能" | 解析用 `NullParserAdapter`（永远 501）；统计中 `vector_count`/`llm_calls` 如实为 0 |
| 5 | 要求真实执行测试并如实汇报 | 实际跑出 714 passed / 12 skipped，命令与输出如实记录于 §8 |

---

## 13. 本次会话的 Git 状态

```
分支：feature/leader-core-backend
HEAD：1a02b01a54da22e1674bbc824d57f57fd40551b8
提交：无（未获授权）
推送：无
PR：无
```

未跟踪的新增文件 56 个（后端源码 44 + 测试 9 + 文档 3），
修改的已跟踪文件 6 个（见 §5.2）。
`backend/.env` 存在且被 `.gitignore` 忽略，**未被跟踪**。
