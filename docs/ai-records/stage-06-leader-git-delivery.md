# 阶段六 · Git 成果交付记录

> 日期：2026-12-20
> 项目：学脉通——跨学期个人资料的RAG知识脉络引擎
> 仓库：https://github.com/B-qwert/xuemai-tong
> 性质：**Git 提交与推送**（Draft PR 因缺少认证凭据未创建，见 §6）

---

## 1. 操作前后的分支与 HEAD

| 时点 | 分支 | HEAD |
| --- | --- | --- |
| **操作前** | `feature/leader-core-backend` | `1a02b01a54da22e1674bbc824d57f57fd40551b8` |
| **操作后** | `feature/leader-core-backend` | `519a0ebd64ab1af387bd7fc7012638482ff3cbad` |

- 分支**未切换**
- 预期 HEAD 与实际一致 ✅
- 阶段六此前全部成果完整保留 ✅

---

## 2. 提交前检查结果

### 2.1 基线核对

| 项 | 结果 |
| --- | --- |
| 工作目录 | `D:\Softwareinnovation\software_project\xuemai-tong` ✅ |
| 分支 | `feature/leader-core-backend` ✅ |
| HEAD | `1a02b01a54da22e1674bbc824d57f57fd40551b8` ✅ 与预期一致 |
| origin | `https://github.com/B-qwert/xuemai-tong.git` ✅ |
| 提交前暂存区 | **空** ✅ |
| 提交前已跟踪修改 | 13 项 |
| 提交前未跟踪文件 | 91 项（完整展开，非目录聚合） |

### 2.2 未跟踪文件完整展开（91 项）

**按类别统计**：

| 类别 | 数量 |
| --- | --- |
| `backend/app/`（源码） | 57 |
| `backend/tests/`（测试） | 31 |
| `docs/`（文档） | 15 |
| `scripts/`（脚本） | 2 |
| **合计** | **105**（含 13 项已跟踪修改 → 最终暂存 105 项） |

> 说明：未跟踪的 91 项 + 已跟踪修改的 13 项 + 目录展开的 1 项
> （`migrations/` 展开为 2 个文件，比目录计数多 1）= 105 项暂存。

**目录型未跟踪项已展开核对**：

```
backend/app/core/migrations/__init__.py
backend/app/core/migrations/round3.py
```

### 2.3 验收结果核对（提交前重新执行）

```
pytest -p no:warnings -q -o addopts=""
→ 1373 passed, 13 skipped in 179.28s

ruff check .
→ All checks passed!

ruff format --check .
→ 133 files already formatted

scripts/validate_contracts.py
→ 7 项通过, 0 项失败, 共 7 项
```

**与报告一致** ✅

### 2.4 空白与格式检查

```
git diff --check
→ 无输出（exit 0）✅
```

关键新增文件行尾空白抽查：全部 OK。

---

## 3. 敏感信息检查结果

### 3.1 扫描范围

对**全部 105 个待提交文件**（工作区内容）与**暂存内容**（`git diff --cached`）双重扫描。

### 3.2 检查项与结果

| # | 检查项 | 模式 | 结果 |
| --- | --- | --- | --- |
| 1 | 绝对个人路径 | `D:\\<项目父目录>`、`C:\\Users\\<用户名>` | ✅ **无命中** |
| 2 | DeepSeek API Key | `sk-[A-Za-z0-9]{20,}` | ✅ **无命中** |
| 3 | 硬编码密钥赋值 | `DEEPSEEK_API_KEY = "sk..."` | ✅ **无命中** |
| 4 | 密码赋值 | `password = "..."` | ✅ **无命中** |
| 5 | 私钥文件 | `BEGIN RSA/OPENSSH PRIVATE KEY` | ✅ **无命中** |
| 6 | 数据库文件 | `*.db`、`*.sqlite` | ✅ **无命中** |
| 7 | 日志文件 | `*.log` | ✅ **无命中** |
| 8 | 字节码 | `*.pyc` | ✅ **无命中** |
| 9 | 压缩包 | `*.zip` | ✅ **无命中** |
| 10 | 模型权重 | `*.safetensors`、`*.pt`、`*.onnx` | ✅ **无命中** |
| 11 | 真实资料 | `*.pdf`、`*.docx`、`*.png`、`*.jpg` | ✅ **无命中** |
| 12 | `.env` 文件 | `*.env` | ✅ **无命中** |

### 3.3 `.gitignore` 保护验证

```
git check-ignore -v backend/.env
→ .gitignore:19:.env    backend/.env          ✅ 已忽略

git check-ignore -v backend/data/xuemai.db
→ .gitignore:110:/backend/data/    backend/data/xuemai.db    ✅ 已忽略

git check-ignore -v backend/storage/documents
→ .gitignore:112:/backend/storage/    backend/storage/documents    ✅ 已忽略
```

**真实 `.env`（含真实 Key）、真实数据库、真实资料目录均被正确忽略，未进入提交。**

### 3.4 AI 交互记录文档检查

本次提交了 6 份阶段六 AI 记录文档：

| 文件 | 大小 | 内容性质 |
| --- | --- | --- |
| `stage-06-leader-backend-summary.md` | 18.6 KB | 脱敏项目总结 |
| `stage-06-leader-compatibility-summary.md` | 41.5 KB | 脱敏项目总结 |
| `stage-06-leader-integration-contract.md` | 67.3 KB | 脱敏接口交接文档 |
| `stage-06-round2-review-appendix.md` | 22.5 KB | 脱敏评审记录 |
| `stage-06-round3-acceptance.md` | 17.9 KB | 脱敏验收记录 |
| `stage-06-round3-fix-summary.md` | 45 KB | 脱敏修复总结 |

**检查结果**：全部 6 份文档中**无** `sk-` 密钥、**无**绝对个人路径、**无**真实私人资料。

**结论**：符合"可提交脱敏项目总结，不提交含真实密钥或私人信息的原始交互记录"的要求 ✅

---

## 4. 实际提交文件列表（105 项）

### 4.1 `backend/app/`（57 项）

**API 层（6）**
```
backend/app/api/deps.py
backend/app/api/v1/courses.py
backend/app/api/v1/documents.py
backend/app/api/v1/router.py            [M]
backend/app/api/v1/semesters.py
backend/app/api/v1/system.py
backend/app/api/v1/tasks.py
```

**Core 层（14）**
```
backend/app/core/config.py              [M]
backend/app/core/constants.py
backend/app/core/database.py
backend/app/core/error_handlers.py
backend/app/core/exceptions.py
backend/app/core/middleware.py
backend/app/core/migrations/__init__.py
backend/app/core/migrations/round3.py
backend/app/core/request_context.py
backend/app/core/schema_check.py
backend/app/core/schema_init.py
backend/app/core/security.py
backend/app/core/startup.py
```

**Models 层（15）**
```
backend/app/models/__init__.py          [M]
backend/app/models/agent.py
backend/app/models/base.py
backend/app/models/chat.py
backend/app/models/chunk.py
backend/app/models/citation.py
backend/app/models/concept.py
backend/app/models/course.py
backend/app/models/diff.py
backend/app/models/document.py
backend/app/models/relation.py
backend/app/models/semester.py
backend/app/models/settings.py
backend/app/models/task.py
backend/app/models/user.py
```

**Schemas 层（5）**
```
backend/app/schemas/common.py
backend/app/schemas/course.py
backend/app/schemas/document.py
backend/app/schemas/semester.py
backend/app/schemas/task.py
```

**Services 层（12）**
```
backend/app/services/course_service.py
backend/app/services/deferred_cleanup.py      ★ 本轮新增
backend/app/services/document_service.py
backend/app/services/health_service.py        [M]
backend/app/services/ingest_service.py        ★ 本轮新增
backend/app/services/knowledge_ports.py
backend/app/services/parser_adapter.py        ★ 本轮新增
backend/app/services/parsing_port.py
backend/app/services/semester_service.py
backend/app/services/system_service.py
backend/app/services/task_service.py
backend/app/services/task_worker.py           ★ 本轮新增
```

**Utils 层（3）**
```
backend/app/utils/files.py
backend/app/utils/ids.py
backend/app/utils/time.py
```

**其他（2）**
```
backend/app/llm/deepseek_client.py      [M]
backend/app/main.py                     [M]
```

### 4.2 `backend/tests/`（31 项）

**API 测试（6）**
```
backend/tests/api/test_contract_consistency.py
backend/tests/api/test_contract_operations.py
backend/tests/api/test_documents_api.py
backend/tests/api/test_file_security.py
backend/tests/api/test_semesters_courses_api.py
backend/tests/api/test_system_api.py
```

**单元测试（25）**
```
backend/tests/conftest.py                              [M]
backend/tests/unit/_audit_helpers.py
backend/tests/unit/test_citation_history.py
backend/tests/unit/test_cleanup_orphans.py
backend/tests/unit/test_contamination_investigation.py
backend/tests/unit/test_database_infrastructure.py
backend/tests/unit/test_db_file_consistency.py
backend/tests/unit/test_dedup_cross_user.py
backend/tests/unit/test_env_isolation_evidence.py
backend/tests/unit/test_file_lifecycle.py
backend/tests/unit/test_health_checks.py               [M]
backend/tests/unit/test_isolation_comprehensive.py
backend/tests/unit/test_knowledge_ports.py
backend/tests/unit/test_migration_round3.py
backend/tests/unit/test_parser_adapter.py              ★ 本轮新增
backend/tests/unit/test_schema_design_parity.py
backend/tests/unit/test_schema_layers.py
backend/tests/unit/test_secret_isolation.py
backend/tests/unit/test_stage5_regression.py
backend/tests/unit/test_startup_retry.py
backend/tests/unit/test_task_concurrency.py
backend/tests/unit/test_task_state_machine.py
backend/tests/unit/test_task_worker.py                 ★ 本轮新增
backend/tests/unit/test_user_isolation.py
backend/tests/unit/test_utils_and_ports.py
```

### 4.3 `docs/`（15 项）

**AI 记录（6）**
```
docs/ai-records/stage-06-leader-backend-summary.md
docs/ai-records/stage-06-leader-compatibility-summary.md
docs/ai-records/stage-06-leader-integration-contract.md
docs/ai-records/stage-06-round2-review-appendix.md
docs/ai-records/stage-06-round3-acceptance.md
docs/ai-records/stage-06-round3-fix-summary.md
```

**契约文档（5）**
```
docs/contracts/openapi.yaml                    [M]
docs/contracts/frontend-api-status.md
docs/contracts/integration-backend-brief.md
docs/contracts/integration-parser-brief.md
docs/contracts/parser-interface.md
```

**共享 Mock（3）**
```
docs/contracts/mock/graph.json                 [M]
docs/contracts/mock/graph-concepts.json        [M]
docs/contracts/mock/sse-events.json            [M]
```

**架构文档（1）**
```
docs/architecture/03-database-design.md        [M]
```

### 4.4 `scripts/`（2 项）

```
scripts/cleanup_orphans.py
scripts/migrate_round3.py
```

> `[M]` 表示已跟踪文件的修改；`★` 表示本轮（兼容性修复）新增。

### 4.5 提交统计

```
105 files changed, 34849 insertions(+), 83 deletions(-)
```

---

## 5. Commit SHA

```
519a0ebd64ab1af387bd7fc7012638482ff3cbad
```

| 项 | 值 |
| --- | --- |
| 提交信息 | `feat(ingest): implement stage 6 backend infrastructure and task pipeline` |
| 作者 | `B-qwert <2649852887@qq.com>` |
| 时间 | `2026-12-20 21:46:12 +0800` |
| 父提交 | `1a02b01a54da22e1674bbc824d57f57fd40551b8` |

**提交信息正文包含**：
- 主要成果分类（数据库、资料管理、解析适配器、后台任务、公共契约、共享 Mock）
- 三项关键修复（chunk_id 截断、硬删除文件安全、get_parser 校验）
- 验证结果（1373 passed / 13 skipped / Ruff / 契约 7/7）
- 未完成事项与语义说明（解析分块完成 ≠ ready ≠ 可检索）

---

## 6. Push 结果

### 6.1 是否成功

**✅ 成功**

```
git push -u origin feature/leader-core-backend

branch 'feature/leader-core-backend' set up to track 'origin/feature/leader-core-backend'.
To https://github.com/B-qwert/xuemai-tong.git
 * [new branch]      feature/leader-core-backend -> feature/leader-core-backend
```

> 注：命令输出的 stderr 中包含 GitHub 的 PR 创建提示
> （`remote: Create a pull request ...`），这是正常信息，
> 不代表推送失败。

### 6.2 远程分支 SHA

```
519a0ebd64ab1af387bd7fc7012638482ff3cbad    refs/heads/feature/leader-core-backend
```

**本地与远程一致性**：

| 位置 | SHA |
| --- | --- |
| 本地 `HEAD` | `519a0ebd64ab1af387bd7fc7012638482ff3cbad` |
| 远程 `origin/feature/leader-core-backend` | `519a0ebd64ab1af387bd7fc7012638482ff3cbad` |

**一致 ✅**

### 6.3 与 develop 的关系

```
origin/develop = 1a02b01a54da22e1674bbc824d57f57fd40551b8
领先提交数：1
```

---

## 7. Draft PR

### 7.1 状态：**未创建**

**原因**：当前环境**无 GitHub 认证凭据**。

| 检查项 | 结果 |
| --- | --- |
| `gh` CLI | ❌ **未安装**（不在 PATH） |
| `GH_TOKEN` 环境变量 | ❌ 未设置 |
| `GITHUB_TOKEN` 环境变量 | ❌ 未设置 |
| `GITHUB_PAT` 环境变量 | ❌ 未设置 |
| `git credential.helper` | `manager`（有配置，但读取需交互，且会把 token 暴露到日志） |
| 未认证 API 创建 PR | ❌ HTTP **401** |

**决策**：**不尝试提取 Git Credential Manager 中存储的凭据**。
理由：提取操作会将 token 明文输出到命令日志，违反"禁止输出真实密钥"的安全红线。
按预案"如果无法创建 Draft PR，保留已推送的分支并提供 GitHub 创建 PR 的链接"处理。

### 7.2 创建链接

**直接创建 PR**（推荐，`develop` ← `feature/leader-core-backend`）：

```
https://github.com/B-qwert/xuemai-tong/compare/develop...feature/leader-core-backend?expand=1
```

**GitHub 在推送时给出的链接**：

```
https://github.com/B-qwert/xuemai-tong/pull/new/feature/leader-core-backend
```

> ⚠️ 使用第二个链接时，需**手动将目标分支改为 `develop`**（默认可能是 `main`）。

### 7.3 PR 编号 / URL / 目标分支

| 项 | 值 |
| --- | --- |
| PR 编号 | **无**（未创建） |
| PR URL | **无**（未创建） |
| 目标分支 | `develop`（计划） |
| 源分支 | `feature/leader-core-backend` |

### 7.4 已准备好的 PR 内容

PR 标题与描述已撰写完成，可直接粘贴使用：

**建议标题**：

```
feat: stage 6 core backend and ingestion infrastructure
```

**描述内容**（完整版见下节 §7.5，包含 8 个必需部分）：
1. 阶段六后端主要成果
2. 数据库、资料管理、解析适配器、后台任务、公共契约和共享 Mock 修改
3. 实际测试结果与跳过原因
4. 尚未接入真实 B 解析器和 C 前端
5. 真实端到端联调尚未完成
6. 6 项待集成问题
7. 阶段六解析分块完成不代表资料 ready 或可检索
8. 明确标注本 PR 尚不可合并

### 7.5 PR 描述要点（供粘贴）

> 完整描述已写入 `_tmp_pr/pr-body.md`（本地临时文件，未提交）。
> 以下为必须包含的核心内容摘要。

**主要成果**：18 张表 ORM、16 个 REST 路径、安全上传与跨用户去重、解析适配器与异常分级、进程内任务执行器与阶段六流水线、提交后文件清理、12 处契约修订、3 处 Mock 修复。

**测试结果**：1373 passed / 13 skipped / 0 failed；Ruff 通过；契约 7/7。

**跳过原因**：12 项需本地 Ollama（`XUEMAI_TEST_OLLAMA` 未设）；1 项需符号链接权限（Windows 不支持）。**跳过不等于通过**。

**未接入**：B 的解析器与分块器（9 个文件）、C 的前端，均未进入本分支。

**6 项待集成问题**：
1. `get_parser` 入口冲突（服务层与 B 的 registry 两层）
2. 无扩展名文件解析（需 B 确认 `parse_file` 不依赖扩展名）
3. 来源偏移坐标系（B 的段内偏移 vs `chunks` 的全文偏移）
4. 文件删除并发风险（commit 后仍有理论时间窗）
5. 共享 Mock 同步（含 `_comment`/`*_variant` 契约外字段）
6. 引用可空类型（`CitationSnapshot` 类型注解仍非 Optional）

**语义声明**：阶段六解析分块完成 ≠ 资料 `ready` ≠ 可检索。版本状态为 `chunking`，`meta.searchable=false`，向量嵌入属阶段七。

**不可合并**：明确标注本 PR 尚不可合并。

---

## 8. CI 当前状态

### 8.1 状态：**等待中（尚未触发）**

| 项 | 结果 |
| --- | --- |
| 该提交的 check-runs | **0** |
| 该提交的 workflow runs | **0** |
| 结论 | **尚无 CI 记录，不能声称通过** |

### 8.2 原因分析

**`backend-ci.yml` 的触发条件**：

```yaml
on:
  push:
    branches: [main, develop]        # ← 只在这两个分支的 push 时运行
    paths: [backend/**, docs/contracts/**, ...]
  pull_request:
    branches: [main, develop]        # ← PR 创建后会运行
    paths: [backend/**, docs/contracts/**, ...]
```

**当前情况**：
- 推送到 `feature/leader-core-backend` → **不触发** `push` 事件（不在 `[main, develop]` 列表）
- PR **尚未创建** → 未触发 `pull_request` 事件

**结论**：CI 未运行是**预期行为**，不是失败。**PR 创建后 CI 会自动触发**。

### 8.3 重要声明

**本轮不虚报 CI 状态。**
- ❌ 不能声称"CI 通过"
- ❌ 不能声称"CI 失败"
- ✅ 准确表述：**CI 尚未触发，等待 PR 创建**

---

## 9. 剩余工作区及暂存区状态

### 9.1 工作区

```
git status --porcelain
→ 无输出
```

**工作区干净 ✅**

### 9.2 暂存区

```
git diff --cached --name-only
→ 空
```

**暂存区为空 ✅**

### 9.3 分支同步状态

```
## feature/leader-core-backend...origin/feature/leader-core-backend
```

**本地与远程同步，无 ahead/behind ✅**

### 9.4 最终状态汇总

| 项 | 值 |
| --- | --- |
| 分支 | `feature/leader-core-backend`（未切换） |
| HEAD | `519a0ebd64ab1af387bd7fc7012638482ff3cbad` |
| 远程分支 | `origin/feature/leader-core-backend` @ 同一 SHA |
| 工作区 | 干净 |
| 暂存区 | 空 |
| 未跟踪文件 | 0 |

---

## 10. 尚未解决的集成问题

### 10.1 阻塞真实集成（等待 B/C 代码）

| # | 问题 | 等待方 | 影响 |
| --- | --- | --- | --- |
| 1 | 队员 B 的 9 个解析器文件未进入本分支 | 队员 B | 真实解析无法运行 |
| 2 | 队员 B 的分块器 `app/rag/chunking/chunker.py` 未进入 | 队员 B | 真实分块无法运行 |
| 3 | 队员 C 的前端未进入本分支 | 队员 C | 无法联调 |
| 4 | 真实端到端联调未执行 | 三方 | 流水线正确性仅经测试替身验证 |
| 5 | 真实数据库迁移未执行 | 队长授权 | 生产库仍为旧结构 |

### 10.2 待三方确认的技术问题（6 项）

| # | 问题 | 详细说明 | 建议处理时机 |
| --- | --- | --- | --- |
| **1** | **`get_parser` 入口冲突** | 服务层有 `get_parser_adapter()`，B 的 `registry.py` 有 `get_parser()`。两层命名相近，易混淆。需确认 B 的实现是否也导出同名函数、是否会被误调用。 | B 代码合并时 |
| **2** | **无扩展名文件解析** | 内容寻址存储路径形如 `documents/cf/cfa318...ec6`（无扩展名）。适配器优先调 `parse_file`（内容嗅探），需 B 确认该入口确实不依赖扩展名；若不支持，需改用 `parse_bytes` 并显式传文件名。 | B 代码合并时 |
| **3** | **来源偏移坐标系** | B 的 `char_offset_start/end` 是**段内**偏移，`offset_map` 是"清洗后段内 → 清洗前段内"。而 `chunks.char_offset_start/end` 需要**全文**偏移。本轮用服务层按 `full_text` 拼接口径重算，可能与 B 的预期不一致，导致引用高亮位置偏移。 | B 代码合并时 |
| **4** | **文件删除并发风险** | 已做三层保护（事务内引用检查、提交后二次查询、活跃任务检查），但 commit 后、删文件前仍有理论时间窗。极端情况下可能产生"记录指向已删文件"，表现为 410（可检测，但不可自动恢复）。 | 集成验证时评估 |
| **5** | **共享 Mock 同步** | `docs/contracts/mock/` 是唯一来源（前端无副本）。但 Mock 含契约外字段 `_comment`（20 个文件）与 `*_variant`（7 个文件），消费时需剥离，否则会与契约不符。 | C 联调前 |
| **6** | **引用可空类型** | 契约已将 `CitationDetail.document`/`version` 改为可空，但 `knowledge_ports.CitationSnapshot.document_id`/`version_id` 的**类型注解仍为非 Optional** `str`。硬删除后实际值为 `None`，若阶段七直接调用 `.upper()` 等会崩溃。 | 阶段七开工前 |

### 10.3 其他已知限制（非阻塞）

| # | 限制 | 说明 |
| --- | --- | --- |
| 1 | 单线程 worker | 一次只处理一个任务；单用户场景足够 |
| 2 | 无 worker 心跳 | 若未来多进程部署，`recover_interrupted_tasks` 会误判活跃任务 |
| 3 | 同步解析无法强制超时 | `TASK_WORKER_TIMEOUT_SECONDS` 是协作式的，只能拒绝新任务 |
| 4 | 422 契约声明与实际 400 不符 | 有意保留（项目要求"不盲目全局删除 422"） |
| 5 | `credit=null` 清空语义未统一 | 需与 C 确认：`None` 是"不修改"还是"清空" |

---

## 11. 操作合规性核对

### 11.1 允许的操作（已执行）

| 操作 | 状态 |
| --- | --- |
| `git add`（精确文件，未用 `.`/`-A`） | ✅ 已执行 |
| `git commit` | ✅ 已执行 |
| `git push` 到 `feature/leader-core-backend` | ✅ 已执行 |
| `git fetch` | ✅ 已执行 |
| 只读 Git 检查 | ✅ 已执行 |
| 创建 Draft PR | ❌ 未执行（无认证凭据） |

### 11.2 禁止的操作（未执行）

| 禁止项 | 状态 |
| --- | --- |
| 合并任何 PR | ✅ 未执行 |
| 推送 `develop` 或 `main` | ✅ 未执行 |
| 切换分支 | ✅ 未执行 |
| `rebase` / `reset` / `stash` / `clean` | ✅ 未执行 |
| 强制推送 | ✅ 未执行 |
| 删除分支 | ✅ 未执行 |
| 修改其他成员代码 | ✅ 未执行 |
| 修改依赖及锁文件 | ✅ 未执行（`pyproject.toml`/`uv.lock`/`package-lock.json` 均未变） |
| 真实数据库迁移 | ✅ 未执行 |
| 调用真实付费 DeepSeek API | ✅ 未执行 |
| 下载模型 / 启动 Docker | ✅ 未执行 |
| 进入阶段七 | ✅ 未执行 |
| 创建模拟实现解决未汇合接口 | ✅ 未执行 |
| 使用 `git add .` / `git add -A` | ✅ 未使用 |

### 11.3 异常情况处理

| 检查项 | 结果 |
| --- | --- |
| 敏感文件 | ✅ 未发现 |
| 异常暂存内容 | ✅ 未发现 |
| 远程分支冲突 | ✅ 无（`origin/feature/leader-core-backend` 为新分支） |
| 是否需停止并报告 | ✅ 无需（无无法安全处理的问题） |

**唯一异常**：无法创建 Draft PR（缺少认证凭据）。已按预案处理——保留已推送分支 + 提供创建链接。

---

## 12. 后续操作建议（供项目总协调决策）

| # | 事项 | 建议 |
| --- | --- | --- |
| 1 | **创建 Draft PR** | 使用 §7.2 的链接手动创建，目标分支选 `develop`，标题与描述见 §7.4 |
| 2 | PR 创建后 CI | `backend-ci.yml` 会自动触发（`pull_request` 事件），需等待结果，**不得预设通过** |
| 3 | 是否合并 | ❌ **暂不合并**——B/C 代码未汇合，真实端到端未验证 |
| 4 | 下一步 | 等待 B 提交解析器/分块器、C 提交前端，然后统一集成验证 |
| 5 | 6 项待集成问题 | 建议在 B/C 代码合并时逐项确认，特别是偏移坐标系（问题 3） |
| 6 | 阶段七开工前 | 修正 `CitationSnapshot` 类型注解（问题 6） |

---

## 13. 附：关键命令与输出留档

### 13.1 提交前检查

```powershell
git rev-parse --abbrev-ref HEAD   # feature/leader-core-backend
git rev-parse HEAD                # 1a02b01a54da22e1674bbc824d57f57fd40551b8
git remote -v                     # origin https://github.com/B-qwert/xuemai-tong.git
git diff --cached --name-only     # （空）
git status --porcelain            # 104 项（13 M + 91 ??）
```

### 13.2 暂存与校验

```powershell
# 按类别精确暂存（未使用 . 或 -A）
git add <57 个 app 文件> <31 个 tests 文件> <15 个 docs 文件> <2 个 scripts 文件>
git add <13 个已跟踪修改文件>

git diff --cached --check         # 无输出（exit 0）
git diff --cached --stat          # 105 files changed, 34849 insertions(+), 83 deletions(-)
```

### 13.3 提交与推送

```powershell
git commit -m "feat(ingest): implement stage 6 backend infrastructure and task pipeline" -m "..."
# → 519a0ebd64ab1af387bd7fc7012638482ff3cbad

git push -u origin feature/leader-core-backend
# → * [new branch] feature/leader-core-backend -> feature/leader-core-backend

git ls-remote --heads origin feature/leader-core-backend
# → 519a0ebd64ab1af387bd7fc7012638482ff3cbad refs/heads/feature/leader-core-backend
```

### 13.4 最终状态

```powershell
git status --porcelain            # （空，工作区干净）
git diff --cached --name-only     # （空，暂存区空）
git status -sb                    # ## feature/leader-core-backend...origin/feature/leader-core-backend
```

---

**交付状态：提交与推送已完成，工作区干净，本地与远程一致。Draft PR 因缺少 GitHub 认证凭据未创建，已提供创建链接与完整 PR 内容。**

**本轮操作结束，等待项目总协调下一轮指令。**
