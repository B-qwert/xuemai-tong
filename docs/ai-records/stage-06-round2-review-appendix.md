
---

# 附录：阶段六第二轮专项复核与质量加固（2026-12-20）

> 性质：**只做复核、必要修复、接口协调、质量加固**。不重做已完成功能，不扩范围，不进入阶段七。
> 基线（复核开始前）：`1a02b01a54da22e1674bbc824d57f57fd40551b8`，62 项变更（6 修改 + 56 未跟踪），714 passed / 12 skipped。
> 复核结束后：7 项已跟踪修改 + 69 项未跟踪，**1165 passed / 12 skipped / 6 xfailed**。

---

## A. 四项队长决策的执行结果

### 决策一：`chunks.document_version_id` → `version_id`

**结论：确认为列名错误修复，不是遗漏字段。**

三方交叉验证：

| 来源 | 实际值 |
| --- | --- |
| 设计文档 `03-database-design.md` §3.5 | `version_id` |
| `app/models/chunk.py` | `version_id` |
| SQLite 实际表结构（`PRAGMA table_info`） | `version_id`（17 列，**无** `document_version_id`） |

结论：第一轮的"修复"是正确的。设计文档、模型、实际表结构三者一致。

### 决策二：18 张表完整结构检查

新增 `app/core/schema_check.py`（约 520 行），实现四层检查：

| 层 | 内容 | 失败后果 |
| --- | --- | --- |
| L1 | 服务存活（进程可响应） | 503 |
| L2 | 六张核心表（`semesters`/`courses`/`documents`/`document_versions`/`chunks`/`processing_tasks`） | 503 |
| L3 | 全部 18 张表 | 503 |
| L4 | AI 依赖（DeepSeek / Ollama）**独立判定** | 降级，不影响 L1–L3 |

**未修改 `/health` 公开响应字段**（等队长批准）。四层检查结果通过 `run_startup_checks()` 写入启动日志与内部状态。

### 决策三：`AUTO_RETRY_ON_STARTUP` 默认 `false`

已验证默认值为 `false`，并**发现并修复了一个无限重试缺陷**（见 C.2）。

### 决策四：解析器候选接口

见下方 E 节完整说明。

---

## B. 八项专项复核结果

| # | 复核项 | 结果 | 新增测试 |
| --- | --- | --- | --- |
| 一 | 数据库结构 | 18/18 表字段与设计**完全一致** | 111 + 40 |
| 二 | API 契约 | 16 路径 / 25 operation 全在契约内，无契约外路径 | 30 |
| 三 | 用户数据隔离 | 8 个落点全部 404，**发现 1 个跨用户泄露缺陷** | 35 |
| 四 | 文件安全 | 路径穿越/魔数/Range/删除访问全覆盖，**修复 1 个文件名缺陷** | 65 |
| 五 | 数据库与文件一致性 | 补偿机制到位，**明确声明无原子事务** | 21 |
| 六 | 任务状态机 | 状态转换穷举 + 并发 + 级联计数，**修复 1 个已删资料可重建缺陷** | 39 |
| 七 | 密钥与付费隔离 | **发现并修复 2 个真实缺陷**（见 C.3、C.4） | 42 |
| 八 | 阶段五回归 | 14 项能力全部完好，无回归 | 49 |

### B.1 复核一补充：解析脚本误报已排除

`knowledge_relations` 曾误报"缺 8 字段"，实为取证脚本把设计文档中"关系类型对照表"的行首（`related_to`/`prerequisite_of`/`applies_in` 等）误当成字段名。**已核实为脚本缺陷，非实现缺陷**。

### B.2 复核二补充：契约字段名易错点（已写入测试注释）

| 易错点 | 正确写法 |
| --- | --- |
| `Task` 的类型字段 | `task_type`，**不是** `type` |
| `DocumentListItem` 顶层状态 | **没有** `status`；版本状态在 `current_version.status` |
| `DocumentListItem` 的块数 | 在 `current_version.chunk_count` 内 |

未实现路径（`/search`、`/sessions`、`/graph/*`、`/documents/{id}/diff`、`/agent/runs/{id}`）返回 **404**，不返回伪造数据（真实服务冒烟已验证）。

---

## C. 本轮发现并修复的真实缺陷（共 6 个）

### C.1 `IntegrityReport.ok` 假阴性（`app/core/schema_check.py`）

**问题**：`checked=False`（数据库损坏导致检查无法执行）时 `ok` 仍返回 `True`，把"无法检查"报告成"检查通过"。

**修复**：`ok` 属性首行 `if not self.checked: return False`。

### C.2 启动自动重试无上限 → 任务风暴（`app/services/task_service.py`）

**问题**：`AUTO_RETRY_ON_STARTUP=true` 且解析器持续不可用时，"重启→新建任务→再中断→再新建"无限增长。

**修复**：新增 `C.MAX_AUTO_RETRY_ATTEMPTS = 3`，超限时记 WARNING 并跳过。手动重试不受此限（用户仍可主动重试）。

### C.3 空 API Key 穿透到 httpx（`app/llm/deepseek_client.py`）

**问题**：`_api_key()` 只判断 `key is None`。当 `.env` 写 `DEEPSEEK_API_KEY=`（空值）或环境变量被置空时，`SecretStr` 是**空字符串而非 `None`**，空 Key 一路穿透到 httpx，最终抛出与"未配置"无关的 `LocalProtocolError`，掩盖真实原因。

**修复**：改用 `settings.has_deepseek_key`（该属性已正确用 `.strip()` 判空），并在返回前 `.strip()`。

**实测证据**：修复前 `client.chat(...)` 抛 `LocalProtocolError`；修复后抛 `UpstreamCallError("DEEPSEEK_API_KEY 未配置，无法发起请求")`。

### C.4 ★ 测试静默写真实数据库（`tests/conftest.py`）—— 本轮最严重的发现

**问题链**：

1. `app/core/config.py` 末尾是 `settings = get_settings()`——模块级**冻结引用**。
2. 各业务模块写 `from app.core.config import settings`，绑定的是**那个特定对象**。
3. 原 `conftest.py` 在 `_isolate_env` fixture 里改环境变量后调用 `get_settings.cache_clear()`。
4. `cache_clear()` 只让 `get_settings()` 下次返回**新对象**，**已导入模块手里的 `settings` 仍是旧对象**。

**实测证据**：

```
导入 app 后 cache_clear() + 改环境变量：
    settings.SQLITE_PATH        → backend/data/xuemai.db   ← 旧，真实库！
    get_settings().SQLITE_PATH  → 临时路径                  ← 新
    settings is get_settings()  → False
```

**后果**：全量测试时 `settings` 指向 `backend/data/xuemai.db`、`backend/storage/documents`、`backend/logs`——测试会**静默写真实业务数据库**。

**修复**：把所有隔离环境变量提到 `conftest.py` **模块级**，用 `tempfile.mkdtemp()` 在导入时立即建临时根目录，保证第一次 `Settings()` 构造就读到临时路径。session fixture 改为只做**硬断言校验**（若指向真实目录则立刻中止整个会话）与收尾恢复。

**修复后实测**：

```
测试前后 backend/data/xuemai.db 的 LastWriteTime：完全不变
```

### C.5 已软删除的资料仍可重新索引（`app/services/document_service.py`）

**问题**：`reindex_document()` 调 `_get_owned_document()` 时用默认 `include_deleted=True`，导致已软删除的资料仍可入队重建——会让已删内容重新进入解析流水线，产生"已删但可检索"状态（违反设计 §9.7）。

**修复**：改为 `include_deleted=False`，已删除资料统一返回 404（不泄露其曾经存在）。

### C.6 文件名尾部点/空格未清理（`app/utils/files.py`）

**问题**：Windows 不允许文件名以点或空格结尾，系统会静默截断，导致下载时展示名与实际保存名不一致。

**修复**：`sanitize_filename()` 在保留名处理后增加 `cleaned.rstrip(". ")`。

---

## D. 已知缺陷（未修复，需队长架构决策）

### D.1 跨用户同哈希上传泄露他人 `document_id`

**现象**：`_find_version_by_sha()` **不区分用户**（`sha256` 设计为全局唯一）。用户 B 上传与用户 A 内容相同的文件时，`_duplicate_response()` 直接返回 **A 的 `document_id`、标题、`course_id`**，且 `duplicate=true`、`task=null`——B 的资料**根本没有入库**。

**双重后果**：

1. 跨用户信息泄露（B 看到 A 的文档 ID 与标题）。
2. 功能缺陷（B 以为自己上传成功，实际课程下没有该文档）。

**为什么本轮不修**：修复需要修改 `document_versions.sha256` 的**全局唯一约束**（设计文档 §3.4 明确要求 `ux_versions_sha UNIQUE(sha256)`），属于架构变更，超出本轮"不重做、不扩范围"的授权。

**当前处理**：用 `@pytest.mark.xfail(strict=True)` 固定该行为（`tests/unit/test_dedup_cross_user.py`，6 项），**不计入 passed**，在报告中单独列为已知缺陷。`strict=True` 保证一旦修复，测试会变红提醒更新。

**建议方案**（待批准）：把唯一约束改为 `UNIQUE(user_id, sha256)`，但 `document_versions` 表没有 `user_id` 列，需二选一：

- 方案 A：给 `document_versions` 加 `user_id` 冗余列 + `UNIQUE(user_id, sha256)`。
- 方案 B：去重查询改为 `JOIN documents WHERE documents.user_id = ?`，保留全局唯一约束但**跨用户时新建版本**（需先放宽约束）。

两方案都涉及表结构变更与迁移脚本，必须队长决策。

### D.2 `citations.document_id` 外键与"引用是历史事实"的张力

设计声明引用不随资料删除，但外键声明为 CASCADE。当前实现：软删除保留引用（`is_valid=0`）；硬删除（`hard=true`）会显式删除引用记录。**与设计外键声明一致**，但需队长确认硬删除是否应保留引用。

### D.3 `concept_aliases` 缺 `user_id` 索引

唯一缺该索引的表（访问路径为 `concept_id → alias`，影响小）。已在 `test_documents_lacking_user_index` 中显式记录，未来补索引会使该断言失败并提醒同步。

---

## E. 决策四：解析器候选接口（候选，非最终）

> ★ 以下为**候选接口**，不是最终定稿。需队员 B 确认或提出修改。

### E.1 契约位置

`backend/app/services/parsing_port.py`（**服务层**，不进入 `app/parsers/`）
说明文档：`docs/contracts/parser-interface.md`

### E.2 函数签名

```python
def parse(self, source_path: Path, *, ext: str) -> ParsedDocument: ...
```

- `source_path`：文件**绝对路径**，只读，不得修改或移动。
- `ext`：规范扩展名，仅 `pdf` / `docx` / `md` / `txt`（`.markdown` 已归一化为 `md`）。

### E.3 `ParsedDocument` 完整字段

| 字段 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `paragraphs` | `list[ParsedParagraph]` | 是 | `[]` | 按 `para_index` 升序 |
| `page_count` | `int \| None` | 是 | `None` | PDF 有效；其他格式为 `None` |
| `parser_version` | `str` | 是 | `"unknown"` | 如 `pdf-pypdf-v1`；**逻辑变化必须更新**（影响 reindex 判定） |
| `char_count` | `int` | 是 | `0` | 清洗后总字符数 |
| `warnings` | `list[str]` | 是 | `[]` | 非致命告警，如 `layout_risk` |

另有只读属性 `is_empty`：无任何有效文本（空文件/扫描件）时为 `True`。

### E.4 `ParsedParagraph` 完整字段

| 字段 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `text` | `str` | 是 | — | 段落文本，已做基础清洗（不含控制字符） |
| `page_no` | `int \| None` | 是 | — | **1 基**；DOCX/MD/TXT 为 `None` |
| `section_path` | `str \| None` | 是 | — | 章节路径，如 `第3章 树 > 3.2 二叉树` |
| `para_index` | `int` | 是 | — | **0 基**，全文严格递增，从 0 开始 |
| `is_atomic` | `bool` | 否 | `False` | 代码块/表格：不可被切分 |

### E.5 来源定位规则

| 格式 | `page_no` | `section_path` |
| --- | --- | --- |
| PDF | 必须给出真实页码（1 基） | 可选（有书签时填） |
| DOCX | `None` | 建议填（按标题层级） |
| MD | `None` | 建议填（按 `#` 层级） |
| TXT | `None` | `None` |

**硬要求**：`para_index` 必须从 0 开始、严格递增、无跳号。这是切分与引用定位的基础。

### E.6 异常类型

| 异常 | 触发条件 | HTTP |
| --- | --- | --- |
| `EncryptedDocumentError` | 文件已加密 | 422 |
| `NoTextLayerError` | 无文本层（疑似扫描件） | 422 |
| `EncodingError` | 文本编码无法识别 | 422 |
| `ParseError` | 其他解析失败 | 422 |
| `ParserUnavailableError` | 解析模块尚未接入（**当前默认行为**） | 501 |

**禁止**：把异常吞掉返回空 `ParsedDocument`。空结果必须能被上层区分（用 `is_empty`）。

### E.7 调用示例

```python
from pathlib import Path
from app.services.parsing_port import ParsedDocument, ParsedParagraph

def demo_parse(parser, path: Path) -> ParsedDocument:
    result = parser.parse(path, ext="pdf")
    assert result.paragraphs[0].para_index == 0
    return result
```

### E.8 当前实际行为（必须如实说明）

`get_parser_adapter()` 的解析顺序：

1. 尝试 `from app.parsers.registry import get_parser`（队员 B 完成后自动生效）。
2. 导入失败 → 返回 `NullParserAdapter`。

`NullParserAdapter` 的 `version = "unimplemented-null-parser"`，`parse()` **永远抛 `ParserUnavailableError`（501）**。

**这意味着：当前上传的资料会停在 `pending` 状态，任务以 `PARSER_UNAVAILABLE` 失败。这是刻意设计——绝不把空内容当作"解析成功"入库。**

### E.9 候选与最终接口的区别

| 项 | 候选（当前） | 最终（待定） |
| --- | --- | --- |
| 位置 | `app/services/parsing_port.py` | 可能迁至 `app/parsers/base.py` |
| 注册方式 | `app.parsers.registry.get_parser()` | 待队员 B 确认 |
| 是否支持流式 | 否（一次性返回） | 待定（大文件可能需要） |
| 表格结构 | 仅 `is_atomic=True` 标记 | 可能需要保留表格结构 |
| 图片/公式 | 不处理 | 待定 |

### E.10 需队员 B 反馈的问题

1. `app.parsers.registry.get_parser()` 的签名与返回值是否与上述一致？
2. `para_index` 是否能在所有格式下保证严格递增无跳号？
3. 大文件（接近 50 MB）是否需要流式解析接口？
4. 表格是否需要保留结构化信息（行/列），还是只需 `is_atomic` 标记？
5. 扫描件检测的判定标准（字符数阈值？页均字符数？）由谁定？
6. `parser_version` 的命名规范是否统一为 `{format}-{lib}-v{n}`？

---

## F. 本轮新增/修改文件

### F.1 新增源码（1）

| 文件 | 行数 | 说明 |
| --- | --- | --- |
| `backend/app/core/schema_check.py` | ~520 | 四层结构检查 + `check_integrity` |

### F.2 修改源码（4）

| 文件 | 修改内容 |
| --- | --- |
| `backend/app/services/health_service.py` | `REQUIRED_TABLES = CORE_TABLES`（单一来源，防漂移） |
| `backend/app/core/constants.py` | 新增 `MAX_AUTO_RETRY_ATTEMPTS = 3` |
| `backend/app/services/task_service.py` | `auto_retry` 路径加重试上限 |
| `backend/app/services/document_service.py` | `reindex_document` 排除已删除资料（C.5） |
| `backend/app/utils/files.py` | 清理文件名尾部点/空格（C.6） |
| `backend/app/llm/deepseek_client.py` | `_api_key` 用 `has_deepseek_key` 判空（C.3） |

### F.3 修改测试基础设施（1）

| 文件 | 修改内容 |
| --- | --- |
| `backend/tests/conftest.py` | 隔离环境变量提到模块级（C.4） |

### F.4 新增测试（7 个文件，254 passed + 6 xfailed）

| 文件 | 结果 | 覆盖 |
| --- | --- | --- |
| `tests/unit/test_isolation_comprehensive.py` | 35 passed | 版本/下载/块/任务/更新/删除/重建/统计的跨用户隔离 + 静态审计 |
| `tests/unit/test_dedup_cross_user.py` | 3 passed, 6 xfailed | 跨用户哈希去重（已知缺陷 D.1） |
| `tests/api/test_file_security.py` | 65 passed | 路径穿越/文件名/魔数/大小/Range/删除访问/响应头 |
| `tests/unit/test_db_file_consistency.py` | 21 passed | 上传失败/提交失败/删除失败/重复竞争/崩溃恢复/非原子性证据 |
| `tests/unit/test_task_concurrency.py` | 39 passed | 状态机穷举/并发领取/重试上限/级联计数/事务边界 |
| `tests/unit/test_secret_isolation.py` | 42 passed | 单例时机/收集阶段/dotenv 优先级/子进程/预算/无真实库写入 |
| `tests/unit/test_stage5_regression.py` | 49 passed | 阶段五 14 项能力回归 |

### F.5 新增辅助模块（1）

| 文件 | 说明 |
| --- | --- |
| `tests/unit/_audit_helpers.py` | AST 静态审计：找出缺少 `user_id` 过滤的查询函数 |

---

## G. 本轮实际执行的验证命令与结果

### G.1 全量测试

```
cd backend
.\.venv\Scripts\python.exe -m pytest -p no:warnings
→ 1165 passed, 12 skipped, 6 xfailed in 107.55s
```

**12 skipped** 全部是 `tests/integration/` 中需要本地 Ollama 的集成测试（`XUEMAI_TEST_OLLAMA` 未设置）。与本轮改动无关，**不计为通过**。

**6 xfailed** 是 D.1 已知缺陷的守护用例，**不计为通过**。

### G.2 Lint 与格式

```
.\.venv\Scripts\python.exe -m ruff check .
→ All checks passed!

.\.venv\Scripts\python.exe -m ruff format --check .
→ 119 files already formatted
```

### G.3 契约校验

```
cd backend
.\.venv\Scripts\python.exe ..\scripts\validate_contracts.py
→ 7 项通过, 0 项失败, 共 7 项
```

（7 项：YAML 语法、OpenAPI 规范、内部 `$ref` 可解析、Mock JSON 语法、Mock 与 Schema 一致性、实现路径与契约一致性、无非法 nullable 关键字）

### G.4 真实服务冒烟（非 TestClient）

用真实 `uvicorn` 在 `127.0.0.1:18765` 启动，临时 SQLite + 临时存储目录：

```
.\.venv\Scripts\python.exe <tmp>/smoke_real_server.py
→ 冒烟结果: 36/36 通过
```

覆盖：健康检查、系统设置、学期/课程 CRUD、上传、下载、Range(206)、版本列表、块列表、任务查询、统计、404、400 校验、未实现接口 404、软删除、删除后健康检查。

关键验证点：

- 上传返回 201，`version.status = "pending"`，`task` 非空
- 下载 `content-type: application/pdf`，`content-disposition: inline; filename="p.pdf"`（ASCII）
- Range `bytes=0-9` → 206，`content-range: bytes 0-9/69`
- 任务响应含 `task_type` 字段（不是 `type`）
- 未实现路径 `/search`、`/graph/concepts`、`/sessions` → **404**
- 参数校验失败 → **400** `VALIDATION_ERROR`（契约规定，不是 422）

### G.5 真实数据库未被污染

```
测试前后 backend/data/xuemai.db 的 LastWriteTime：
    before: 12/20/2026 13:28:21
    after:  12/20/2026 13:28:21
    → UNCHANGED (good)
```

### G.6 Git 状态

```
分支：feature/leader-core-backend
HEAD：1a02b01a54da22e1674bbc824d57f57fd40551b8
git status --porcelain：76 项 = 7 个已跟踪修改 + 69 个未跟踪
git diff --stat：7 files changed, 441 insertions(+), 56 deletions(-)
git diff --check：无输出（exit 0）
提交/推送/PR/合并：无（未获授权）
```

---

## H. 能力边界（必须如实说明）

| 项 | 状态 |
| --- | --- |
| 文档解析 | **未实现**。`NullParserAdapter` 永远抛 501。上传后任务以 `PARSER_UNAVAILABLE` 失败 |
| 文本切分 | **未实现**（`rag/chunking/` 为空） |
| 向量化 | **未实现**（无 ChromaDB 集成） |
| 向量检索 | **未实现**。`app/rag/` 只有 embedding 抽象、BM25、RRF |
| 检索 API `/search` | **未实现**（404） |
| 问答 SSE `/sessions` | **未实现**（404） |
| 知识图谱 API `/graph/*` | **未实现**（404） |
| 版本对比 `/documents/{id}/diff` | **未实现**（404） |
| 智能体运行 `/agent/runs/{id}` | **未实现**（404） |
| 真实 DeepSeek 调用 | 测试中**强制禁止**（Key 置空 + 默认 `ZeroBudget`） |
| 认证 | **未实现**（P0 单用户，`DEFAULT_USER_ID` 固定） |

### H.1 必须声明的技术事实

**SQLite、文件系统、ChromaDB 三者之间没有天然原子事务。**

- SQLite 事务可回滚数据库改动，**不能回滚已写入磁盘的文件**。
- 上传失败时删除 `.part` 临时文件、不写数据库。
- 数据库提交失败会残留"孤儿文件"，但因**内容寻址**（文件名即哈希）而不占额外空间、不会被任何记录引用，下次同内容上传会直接复用。
- 硬删除先删文件再删记录，删文件失败只记 WARNING 并继续——可能残留孤儿文件，但**不会**残留"指向空文件的记录"。
- 向量删除失败后的孤儿向量需靠 INV-3 后置过滤兜底（阶段七实现）。

**不得对外宣称"数据与文件强一致"或"完全本地化"。检索片段会发送至 DeepSeek API。**

---

## I. 技术债

| # | 项 | 影响 | 建议 |
| --- | --- | --- | --- |
| 1 | 跨用户哈希去重泄露（D.1） | **安全 + 功能** | 需架构决策（见 D.1 两方案） |
| 2 | `citations.document_id` 外键语义（D.2） | 数据保留策略 | 确认硬删除是否保留引用 |
| 3 | `concept_aliases` 缺 `user_id` 索引（D.3） | 性能（影响小） | 阶段七补索引 |
| 4 | `settings` 模块级冻结引用 | **测试隔离脆弱** | 建议后续改为 `get_settings()` 函数调用，或加 `reload_settings()` |
| 5 | 解析器未接入 | 上传资料无法处理 | 等队员 B |
| 6 | 向量层未实现 | 语义检索不可用 | 阶段七 |
| 7 | `AUTO_RETRY_ON_STARTUP` 上限为硬编码 3 | 不可配置 | 可考虑移到配置项 |

---

## J. 待队长确认的决策

1. **D.1 跨用户哈希去重**：选方案 A（加 `user_id` 冗余列）还是方案 B（改去重查询 + 放宽约束）？涉及表结构变更与迁移脚本。
2. **D.2 硬删除是否保留引用记录**？设计声明"引用是历史事实"，但外键是 CASCADE。
3. **是否把四层结构检查结果暴露到 `/health` 公开响应**？（当前只写日志与内部状态）
4. **`settings` 冻结引用**是否要重构为函数调用？（影响所有 `from app.core.config import settings` 的模块）
5. **解析器候选接口**（E 节）是否可作为最终契约发给队员 B？

---

## K. 本轮重要交互摘录（脱敏）

| 轮次 | 队长要求 | 处理 |
| --- | --- | --- |
| 1 | 四项决策：列名、18 表检查、默认 false、解析器接口 | 逐项核实；发现并修复无限重试缺陷；接口整理见 E 节 |
| 2 | 八项专项复核，只做复核与必要修复 | 全部完成；发现 6 个真实缺陷并修复 5 个，1 个待架构决策 |
| 3 | 强调"不得把未运行的模型测试描述为通过" | 12 skipped 单独列出并说明原因；6 xfailed 单独列为已知缺陷 |
| 4 | 强调"必须声明 SQLite/文件/ChromaDB 无原子事务" | 见 H.1；并写了 3 个测试固定该事实（`test_files_are_not_rolled_back` 等） |
| 5 | 强调"不得擅自改公共契约" | 未改 `openapi.yaml`；4 处契约/设计张力只记录不修改 |

---

## L. 本轮 Git 状态（复核结束时）

```
分支：feature/leader-core-backend
HEAD：1a02b01a54da22e1674bbc824d57f57fd40551b8
已跟踪修改：7 个
未跟踪新增：69 个（后端源码 45 + 测试 21 + 文档 3）
git diff --check：无输出（exit 0）
提交：无
推送：无
PR：无
合并：无
```

**未触碰的禁区**（已逐一确认）：

- `app/parsers/`、`rag/chunking/`、`sample-data/`、`evaluation/`、`frontend/` — 未修改
- `docs/contracts/openapi.yaml`、`pyproject.toml`、`uv.lock`、`package-lock.json` — 未修改
- `backend/.env` — 未读取、未输出、未复制
- 无新依赖、无真实 DeepSeek 调用、无 Docker、无模型下载
