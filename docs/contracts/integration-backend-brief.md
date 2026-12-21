# 真实后端接口状态 · 供队员 C 使用

> 日期：2026-12-20
> 依据：`backend/app/api/v1/*.py` 实际路由 + 运行时 `app.openapi()` 导出
> 契约真相源：`docs/contracts/openapi.yaml`（34 路径，**已实现 16 个**）

---

## 0. 一句话总结

**可以开始对接 16 个已实现接口**（学期、课程、资料、上传、下载、任务、健康、统计、设置）。
**另外 18 个契约路径尚未实现，调用会返回 404**——请先用 Mock 占位，不要按契约写死。

---

## 1. 全局约定（所有接口通用）

| 项 | 值 |
| --- | --- |
| Base URL | `http://127.0.0.1:8000/api/v1` |
| 认证 | **无**（P0 本地单用户，不传 token） |
| 内容类型 | 请求 `application/json`（上传除外，用 `multipart/form-data`） |
| 时间格式 | UTC ISO 8601，带 `Z`，如 `2026-12-20T08:27:00.134651Z` |
| ID 格式 | UUID 字符串（TEXT） |
| 分页 | `page`（1 基，默认 1）、`page_size`（默认 20，最大 100） |

### 1.1 统一响应头

| 头 | 说明 |
| --- | --- |
| `X-Request-ID` | 请求追踪 ID，排障时请带上 |
| `X-Process-Time-Ms` | 服务端处理耗时（毫秒） |

### 1.2 统一错误结构

```json
{
  "error": {
    "code": "DOCUMENT_NOT_FOUND",
    "message": "资料不存在",
    "details": null,
    "request_id": "..."
  }
}
```

### 1.3 关键状态码语义

| 码 | 含义 | 前端应做什么 |
| --- | --- | --- |
| 200 | 成功 | — |
| 201 | 创建成功 | — |
| 202 | 已接受（异步任务） | 轮询任务状态 |
| 204 | 删除成功（无响应体） | — |
| **400** | **参数校验失败**（`VALIDATION_ERROR`） | 展示字段错误 |
| 404 | 资源不存在**或不属于当前用户** | 展示"不存在"，**不要**区分 403 |
| 409 | 冲突（重名/有子资源/任务进行中） | 展示具体冲突原因 |
| 410 | 文件已丢失（`FILE_MISSING`） | 提示"文件不可用，请重新上传" |
| 413 | 文件过大 | 提示上限 50 MB |
| 415 | 格式不支持 / 魔数不符 | 提示支持的格式 |
| 422 | 解析失败（`PARSE_*`） | 展示解析错误原因 |
| 501 | 功能未实现（`PARSER_UNAVAILABLE`） | 提示"解析模块未就绪" |

> ⚠️ **重要**：参数校验失败返回 **400**，**不是 422**。
> 契约中 422 仅用于"文档解析失败"，不要混淆。

### 1.4 跨用户行为

跨用户访问一律返回 **404**（不是 403）。
这是**故意的**——不泄露"该资源是否存在"。

---

## 2. 已实现的 16 个接口（可立即对接）

### 2.1 健康检查

#### `GET /health` → 200

```json
{
  "status": "ok | degraded",
  "version": "0.1.0",
  "timestamp": "2026-12-20T08:27:00.134651Z",
  "components": {
    "database": {
      "status": "ok",
      "latency_ms": 19,
      "tables": 18,
      "initialized": true,
      "expected_tables": 6,
      "missing_tables": []
    },
    "vector_store": {
      "status": "degraded",
      "latency_ms": 1,
      "count": 0,
      "collection_exists": false
    },
    "embedding_model": {
      "status": "error",
      "latency_ms": 3006,
      "device": null,
      "model": "qwen3-embedding:0.6b",
      "dim": null,
      "provider": "ollama",
      "service_reachable": false,
      "model_present": null,
      "verified": null,
      "verified_at": null,
      "error": "ollama_unreachable",
      "note": "service_unavailable"
    },
    "llm": {
      "status": "error",
      "latency_ms": null,
      "configured": false,
      "error": "DEEPSEEK_API_KEY not set",
      "verified": false,
      "model": "deepseek-flash",
      "last_verified_at": null,
      "note": null
    }
  }
}
```

**前端注意**：
- **顶层 `status` 只有 `ok` / `degraded` 两个值**（`OverallState` 枚举），
  没有 `error`。组件级 `status` 才有 `ok`/`degraded`/`error`。
- 顶层为 `degraded` 是**正常状态**（未配 Key / 无 Ollama 时）。
- `components.*` 的字段是**可选**的，不同组件结构不同。
- 首次调用可能耗时数秒（向量组件 3 秒超时），建议**不要**在页面加载时同步阻塞。

---

### 2.2 系统设置 / 统计

#### `GET /system/settings` → 200

返回配置状态（**已脱敏，绝不含 Key**）。

#### `GET /system/stats` → 200

```json
{
  "semesters": 1,
  "courses": 1,
  "documents": 1,
  "document_versions": 1,
  "chunks": 0,
  "concepts": 0,
  "relations": 0,
  "sessions": 0,
  "messages": 0,
  "storage": {
    "documents_bytes": 69,
    "vector_count": 0
  },
  "today": {
    "llm_calls": 0,
    "total_tokens": 0
  }
}
```

**前端注意**：
- 字段名是 `semesters` / `documents`（**复数**），不是 `semester_count`。
- `storage.documents_bytes` 是**嵌套**字段。
- 注意区分：`/system/stats` 顶层是 `documents`；
  而 `SemesterOut` / `CourseOut` 里的统计字段**确实**叫 `document_count`（单数）。
  两者不冲突，别混用。
- `vector_count`、`llm_calls`、`total_tokens` 当前**恒为 0**（无向量流水线与 LLM 业务流），
  **不是**"已统计但为 0"。

---

### 2.3 学期（5 个接口）

| 方法 | 路径 | 成功码 | 说明 |
| --- | --- | --- | --- |
| GET | `/semesters` | 200 | 分页列表 |
| POST | `/semesters` | 201 | 创建 |
| GET | `/semesters/{id}` | 200 | 详情 |
| PATCH | `/semesters/{id}` | 200 | 更新 |
| DELETE | `/semesters/{id}` | 204 | 删除（有课程时 409） |

**`SemesterOut` 字段**：

```json
{
  "id": "uuid",
  "name": "2024-2025 第一学期",
  "academic_year": "2024-2025",
  "term_no": 1,
  "start_date": "2024-09-01",
  "end_date": "2025-01-15",
  "note": null,
  "course_count": 3,
  "document_count": 12,
  "created_at": "2026-12-20T08:00:00Z",
  "updated_at": "2026-12-20T08:00:00Z"
}
```

**创建请求**：

```json
{
  "name": "2024-2025 第一学期",
  "academic_year": "2024-2025",
  "term_no": 1,
  "start_date": "2024-09-01",
  "end_date": "2025-01-15",
  "note": null
}
```

**必填字段**：`name`（≤100 字符）、`academic_year`、`term_no`。
**`PATCH` 更新**：所有字段可选（`SemesterUpdate`），但 `academic_year`/`term_no` 不可改。

**错误**：
- 400 `VALIDATION_ERROR` — 字段校验失败
- 409 `SEMESTER_NAME_EXISTS` — 同学年同学期序号重名
- 409 `SEMESTER_HAS_COURSES` — 删除时仍有课程
- 404 `SEMESTER_NOT_FOUND`

---

### 2.4 课程（5 个接口）

| 方法 | 路径 | 成功码 | 说明 |
| --- | --- | --- | --- |
| GET | `/courses` | 200 | 分页列表（支持 `semester_id` 过滤） |
| POST | `/courses` | 201 | 创建 |
| GET | `/courses/{id}` | 200 | 详情 |
| PATCH | `/courses/{id}` | 200 | 更新 |
| DELETE | `/courses/{id}` | 204 | 删除（有资料时 409） |

**`CourseOut` 字段**：

```json
{
  "id": "uuid",
  "semester_id": "uuid",
  "semester_name": "2024-2025 第一学期",
  "name": "数据结构",
  "code": "CS101",
  "teacher": "张老师",
  "credit": 3.0,
  "sort_order": 0,
  "description": null,
  "document_count": 5,
  "concept_count": 0,
  "created_at": "2026-12-20T08:00:00Z",
  "updated_at": "2026-12-20T08:00:00Z"
}
```

**★ 字段名注意**：
- 是 **`credit`**（单数），**不是** `credits`。
- `semester_name`、`code`、`teacher`、`credit`、`description` 均可为 `null`。

**错误**：
- 409 `COURSE_NAME_EXISTS`
- 409 `COURSE_HAS_DOCUMENTS`
- 404 `COURSE_NOT_FOUND` / `SEMESTER_NOT_FOUND`

**创建请求（`CourseCreate`）**：

```json
{
  "semester_id": "uuid",
  "name": "数据结构",
  "code": "CS101",
  "teacher": "张老师",
  "credit": 3.0,
  "sort_order": 0,
  "description": null
}
```

**必填**：`semester_id`、`name`（≤100 字符）。其余可选。

---

### 2.5 资料（10 个接口）

| 方法 | 路径 | 成功码 | 说明 |
| --- | --- | --- | --- |
| GET | `/documents` | 200 | 分页列表（`course_id`、`include_deleted`） |
| POST | `/documents/upload` | **201 / 200** | 上传（新文件 201，重复 200） |
| GET | `/documents/{id}` | 200 | 详情（含 `versions`） |
| PATCH | `/documents/{id}` | 200 | 更新标题/描述/类型 |
| DELETE | `/documents/{id}` | 204 | 软删除 |
| GET | `/documents/{id}/versions` | 200 | 版本列表 |
| POST | `/documents/{id}/versions` | 201 | 上传新版本 |
| GET | `/documents/{id}/versions/{vid}/file` | **200 / 206 / 404 / 410** | 下载 |
| GET | `/documents/{id}/chunks` | 200 | 文本块列表 |
| POST | `/documents/{id}/reindex` | 202 | 重建索引 |
| GET | `/documents/{id}/tasks` | 200 | 该资料的任務列表 |

#### 2.5.1 上传 —— **最需要注意的接口**

```
POST /api/v1/documents/upload
Content-Type: multipart/form-data

字段：
  file:       文件（必填）
  course_id:  所属课程 UUID（必填）
  title:      标题（可选，默认取文件名去扩展名）
  doc_type:   slide|note|paper|exercise|other（可选，默认 other）
```

**响应（201 新文件 / 200 重复）**：

```json
{
  "document": {
    "id": "uuid",
    "title": "第3章 树",
    "course_id": "uuid",
    "doc_type": "note",
    "version_count": 1
  },
  "version": {
    "id": "uuid",
    "version_no": 1,
    "file_name": "第3章 树.pdf",
    "file_ext": "pdf",
    "file_size": 1234567,
    "sha256": "abc...",
    "status": "pending",
    "page_count": null,
    "chunk_count": 0,
    "parent_chunk_count": 0,
    "char_count": null,
    "parser_version": null,
    "error_message": null,
    "created_at": "2026-12-20T08:00:00Z",
    "ready_at": null
  },
  "task": {
    "id": "task_01MA98...",
    "status": "queued",
    "stage": null,
    "progress": 0
  },
  "duplicate": false,
  "message": null
}
```

**★ 前端必须注意的 6 点**：

0. **`document` 是精简结构**（`UploadDocumentBrief`），**只有 5 个字段**：
   `id` / `title` / `course_id` / `doc_type` / `version_count`。
   **没有** `course_name`、`semester_name`、`created_at`、`current_version`。
   需要完整信息请调 `GET /documents/{id}`。

1. **同一用户重复上传同内容 → 200 + `duplicate=true` + `task=null`**
   - 这不是错误，是**去重命中**。请提示"该文件已存在"，并跳转到已有文档。
   - `document.id` 是**已存在的**文档 ID。

2. **不同用户上传同内容 → 各自独立成功**（201 + `duplicate=false`）
   - 物理文件共享，但逻辑记录独立。前端无需感知。

3. **`task` 是精简摘要**（`id` / `status` / `stage` / `progress`），
   **不含 `task_type`**。要拿完整任务信息，需调 `GET /tasks/{id}`。

4. **上传成功不代表解析完成**。当前解析器未接入：
   任务会从 `queued` 转为 `failed`，`error_code=PARSER_UNAVAILABLE`。

5. **`status` 在 `version` 里，不在顶层**。
   `DocumentListItem` **没有**顶层 `status` 字段。

#### 2.5.2 资料列表 `GET /documents`

```json
{
  "items": [
    {
      "id": "uuid",
      "course_id": "uuid",
      "course_name": "数据结构",
      "semester_id": "uuid",
      "semester_name": "2024-2025 第一学期",
      "title": "第3章 树",
      "doc_type": "note",
      "description": null,
      "version_count": 1,
      "current_version": {
        "id": "uuid",
        "version_no": 1,
        "file_name": "第3章 树.pdf",
        "file_ext": "pdf",
        "file_size": 1234567,
        "sha256": "abc...",
        "status": "ready",
        "page_count": 42,
        "chunk_count": 128,
        "parent_chunk_count": 16,
        "char_count": 52340,
        "parser_version": "pdf-pypdf-v1",
        "error_message": null,
        "created_at": "2026-12-20T08:00:00Z",
        "ready_at": "2026-12-20T08:00:30Z"
      },
      "deleted_at": null,
      "created_at": "2026-12-20T08:00:00Z",
      "updated_at": "2026-12-20T08:00:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

**查询参数**：
- `course_id` — 按课程过滤
- `include_deleted` — `true` 时包含已软删除的资料（默认 `false`）
- `page` / `page_size`

**★ 关键**：
- `chunk_count` 在 `current_version` **内部**，不是顶层。
- `current_version` 可能为 `null`（上传失败或版本被清理时）。

#### 2.5.3 下载 `GET /documents/{id}/versions/{vid}/file`

| 场景 | 状态码 | 说明 |
| --- | --- | --- |
| 正常 | **200** | 完整文件 |
| 带 `Range` 头 | **206** | 部分内容，支持 PDF.js 分段加载 |
| 资料已软删除 | **404** | `DOCUMENT_NOT_FOUND` |
| 资料已硬删除 | **404** | `DOCUMENT_NOT_FOUND` |
| 数据库有记录但文件丢失 | **410** | `FILE_MISSING` |
| 版本不属于该资料 | **404** | `VERSION_NOT_FOUND` |

**响应头**：

```
content-type: application/pdf
content-disposition: inline; filename="chapter3.pdf"   ← ASCII 安全
content-length: 1234567
accept-ranges: bytes
content-range: bytes 0-9/69                            ← 仅 206 时
```

**★ 软删除后下载返回 404（第三轮收紧）**：
- 设计文档**未授权**"软删除后仍可普通下载"。
- 历史引用的可核验性由**快照字段**（`quote`/`document_title`/`page_no`）保证，
  不需要重新打开原文件。
- 管理/恢复路径可通过后端 `include_deleted=True` 显式放开（**前端暂无此入口**）。

**PDF.js 建议**：用 `Range` 请求，不要一次下载整个文件。

#### 2.5.4 文本块 `GET /documents/{id}/chunks`

```json
{
  "items": [
    {
      "id": "a1b2c3d4_00003_child",
      "chunk_index": 3,
      "chunk_type": "child",
      "parent_id": "a1b2c3d4_00001_parent",
      "content": "文本内容...",
      "char_count": 512,
      "page_start": 12,
      "page_end": 12,
      "para_start": 45,
      "para_end": 47,
      "section_path": "第3章 树 > 3.2 二叉树"
    }
  ],
  "total": 128,
  "page": 1,
  "page_size": 20,
  "total_pages": 7
}
```

**★ 当前返回空列表**（`items: []`），因为解析器未接入。
**这不是"已切分但内容为空"**，而是"尚未切分"。

#### 2.5.5 重建索引 `POST /documents/{id}/reindex`

```json
// 请求（整个 body 可选；字段为 version_id，不是 force）
{ "version_id": "uuid 或 null" }

// 响应 202
{
  "task": { "id": "task_...", "status": "queued", "stage": null, "progress": 0 },
  "version_id": "uuid"
}
```

**说明**：`version_id` 为 `null` 时重建当前版本。
**没有** `force` 字段。

**错误**：409 `TASK_CONFLICT`（已有活跃任务）

---

### 2.6 任务（2 个接口）

| 方法 | 路径 | 成功码 |
| --- | --- | --- |
| GET | `/tasks/{task_id}` | 200 |
| GET | `/documents/{document_id}/tasks` | 200 |

**`TaskOut` 完整字段**：

```json
{
  "id": "task_01MA98ZCB6MN06CC1S9NE7F7RF",
  "status": "queued | running | succeeded | failed | canceled",
  "stage": "parsing | chunking | embedding | null",
  "progress": 0,
  "version_id": "uuid",
  "document_id": "uuid",
  "task_type": "parse | reindex",
  "attempt": 0,
  "error_code": null,
  "error_message": null,
  "meta": null,
  "created_at": "2026-12-20T08:00:00Z",
  "started_at": null,
  "finished_at": null
}
```

**★ 关键**：
- 字段是 **`task_type`**，**不是** `type`。
- 状态机：`queued → running | failed | canceled`；`running → succeeded | failed | canceled`。
- 终态（`succeeded`/`failed`/`canceled`）**不会**再变。
- 轮询建议：`queued`/`running` 时每 1~2 秒查一次；终态后停止。

**`TaskBrief`（上传/重建响应里的精简版）**：

```json
{ "id": "task_...", "status": "queued", "stage": null, "progress": 0 }
```

**没有** `task_type`、`version_id`、`document_id`。

---

## 3. 尚未实现的 18 个契约路径（调用返回 404）

| 路径 | 方法 | 功能 | 预计阶段 |
| --- | --- | --- | --- |
| `/auth/register` | POST | 注册 | P1（P0 无认证） |
| `/auth/login` | POST | 登录 | P1 |
| `/auth/me` | GET | 当前用户 | P1 |
| `/search` | POST | 检索 | 阶段七+ |
| `/chat` | POST | 问答 | 阶段七+ |
| `/chat/stream` | POST | 流式问答（SSE） | 阶段七+ |
| `/sessions` | GET, POST | 会话列表/创建 | 阶段七+ |
| `/sessions/{id}` | GET, PATCH, DELETE | 会话详情/改名/删除 | 阶段七+ |
| `/sessions/{id}/messages` | GET | 会话消息 | 阶段七+ |
| `/citations/{id}` | GET | 引用详情 | 阶段七+ |
| `/documents/{id}/citations` | GET | 资料引用列表 | 阶段七+ |
| `/documents/{id}/diff` | GET | 版本对比 | 阶段七+ |
| `/graph` | GET | 图谱总览 | 阶段七+ |
| `/graph/concepts` | GET | 概念列表 | 阶段七+ |
| `/graph/concepts/{id}` | GET | 概念详情 | 阶段七+ |
| `/graph/concepts/{id}/timeline` | GET | 概念时间线 | 阶段七+ |
| `/graph/relations/{id}` | GET | 关系详情 | 阶段七+ |
| `/agent/runs/{id}` | GET | 智能体运行详情 | 阶段七+ |

**前端应对策略**：
- 用 `VITE_USE_MOCK=true` + `docs/contracts/mock/` 的 20 个 Mock 文件开发这些页面。
- **不要**按契约写死"接口一定返回数据"——当前返回 404。
- 页面应能优雅处理 404（显示"功能即将上线"）。

---

## 4. 仍需队员 B / C 共同确认的事项

| # | 事项 | 涉及方 | 为什么需要确认 |
| --- | --- | --- | --- |
| 1 | **块列表的展示粒度** | B + C | 父块/子块是否都展示？`chunk_type` 如何区分 UI？ |
| 2 | **页码定位的精度** | B + C | PDF 用 `page_start`/`page_end`；DOCX/MD/TXT 无页码，前端如何定位？ |
| 3 | **`section_path` 的展示形式** | B + C | 用 ` > ` 分隔，前端是面包屑还是标题层级？ |
| 4 | **解析失败的 UI 提示** | B + C | 422 的 4 种 `PARSE_*` 错误码，前端文案如何区分？ |
| 5 | **`warnings` 的展示** | B + C | 是否需要在资料详情页展示"排版风险"等提示？ |
| 6 | **任务进度粒度** | C + 队长 | `progress` 是 0-100 整数，当前解析器未接入时如何展示？ |
| 7 | **重复上传的跳转逻辑** | C | `duplicate=true` 时跳转到已有文档还是提示？ |
| 8 | **软删除资料的恢复入口** | C | 后端支持 `include_deleted=true`，但无"恢复"接口，UI 如何设计？ |

---

## 5. 三人集成前必须解决的兼容性问题

> **本节只列问题，不实施集成。**

### 5.1 阻塞级（不解决无法联调）

| # | 问题 | 现状 | 建议方案 |
| --- | --- | --- | --- |
| **A1** | **解析器未接入** | 上传后任务必失败（501） | 队员 B 实现 `parsers/registry.py`；在此之前前端只能演示"上传成功但解析未就绪" |
| **A2** | **分块未实现** | `/chunks` 恒返回空列表 | 队员 B 完成解析后，队长接入 `rag/chunking/` |
| **A3** | **18 个契约路径未实现** | 调用返回 404 | 前端用 Mock 开发；阶段七再实现 |
| **A4** | **无认证** | 所有接口无 token | P0 设计如此；P1 再加，前端不要预埋 token 逻辑 |
| **A5** | **数据库未迁移** | 真实库仍是旧结构（无 `user_id`） | **集成前必须备份并执行迁移**（见 §5.4） |

### 5.2 一致性级（不阻塞但会产生错误数据）

| # | 问题 | 风险 | 建议方案 |
| --- | --- | --- | --- |
| **B1** | `DocumentListItem` 无顶层 `status` | 前端若读 `item.status` 会得到 `undefined` | 读 `item.current_version?.status` |
| **B2** | 参数校验失败是 **400** 不是 422 | 前端若只处理 422 会漏掉校验错误 | 同时处理 400 与 422，语义不同 |
| **B3** | 上传响应的 `task` 无 `task_type` | 前端若读 `task.task_type` 会 `undefined` | 需要时调 `GET /tasks/{id}` |
| **B4** | 统计字段是 `semesters`/`documents`（复数） | 前端若写 `semester_count` 会 `undefined` | 按 §2.2 的字段名 |
| **B5** | `chunk_count` 在 `current_version` 内 | 前端若读顶层会 `undefined` | 读 `item.current_version?.chunk_count` |
| **B6** | 软删除后下载 **404** | 前端若缓存了文件 URL 会失效 | 删除后清缓存；捕获 404 提示"已删除" |
| **B7** | 文件丢失返回 **410** | 前端若只处理 404 会显示通用错误 | 单独处理 410，提示"文件不可用，请重新上传" |
| **B8** | 健康检查首次调用可能耗时数秒 | 页面加载卡顿 | 异步加载，不阻塞首屏 |

### 5.3 契约级（需要更新 `openapi.yaml`）

| # | 问题 | 说明 | 谁来决定 |
| --- | --- | --- | --- |
| **C1** | 软删除后下载 404 未写入契约 | 当前是**实现层收紧**，契约未声明 | **队长**决定是否补进契约（建议补） |
| **C2** | 上传的 `task` 精简结构未在契约中明确 | 契约可能描述为完整 `Task` | 队长核对契约 |
| **C3** | `410 FILE_MISSING` 是否已在契约中 | 需核对 | 队长核对 |

> **本轮未修改 `openapi.yaml`**。以上三项需在集成前由队长确认并补契约。

### 5.4 数据库迁移（集成前必做）

| 项 | 内容 |
| --- | --- |
| 现状 | 真实库 `backend/data/xuemai.db` 仍是**旧结构**（`document_versions` 无 `user_id`） |
| 影响 | 新代码的跨用户去重、复合外键**无法工作** |
| 迁移脚本 | `scripts/migrate_round3.py`（已完成，27 项测试通过） |
| 执行前提 | **必须先备份**（脚本强制要求 `--backup-dir`） |
| 建议流程 | ① 停服务 ② 备份 ③ 演练 `--dry-run` ④ 正式执行 ⑤ 验证 `foreign_key_check` ⑥ 起服务 |
| 当前授权 | **未授权执行**（队长决策三：后续集成时备份后统一执行） |

**迁移命令（待授权后执行）**：

```powershell
cd backend

# ① 演练（只检测）
.\.venv\Scripts\python.exe ..\scripts\migrate_round3.py --db data\xuemai.db

# ② 正式迁移（强制备份）
.\.venv\Scripts\python.exe ..\scripts\migrate_round3.py `
    --db data\xuemai.db --execute --backup-dir data\backups
```

---

## 6. 前端对接检查清单

### 6.1 立即可做

- [ ] 学期 CRUD 页面（5 接口）
- [ ] 课程 CRUD 页面（5 接口）
- [ ] 资料列表 / 详情 / 上传 / 删除（10 接口）
- [ ] 文件下载 + PDF.js 分段加载（Range 206）
- [ ] 任务状态轮询（1 接口）
- [ ] 健康检查 / 系统设置 / 统计（3 接口）

### 6.2 必须处理的状态

- [ ] 上传返回 **200 + `duplicate=true`** 时跳转到已有文档
- [ ] 上传返回 **201** 时展示"解析中"，并轮询任务
- [ ] 任务 `failed` + `error_code=PARSER_UNAVAILABLE` 时提示"解析模块未就绪"
- [ ] 下载 **404**（已删除）与 **410**（文件丢失）分别处理
- [ ] 参数校验 **400** 时展示字段级错误
- [ ] 跨用户资源 **404** 时不提示"无权限"（会泄露存在性）

### 6.3 用 Mock 开发的部分

- [ ] 检索 / 问答 / SSE
- [ ] 会话管理
- [ ] 引用详情
- [ ] 知识图谱
- [ ] 版本对比
- [ ] 智能体运行详情

---

## 7. 验证方式（你可以自己跑）

### 7.1 启动真实后端

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.launch
```

访问 `http://127.0.0.1:8000/docs` 查看自动生成的交互文档。

### 7.2 快速验证接口是否真的实现

```powershell
# 已实现 → 200
curl http://127.0.0.1:8000/api/v1/health

# 未实现 → 404
curl http://127.0.0.1:8000/api/v1/search
```

### 7.3 契约校验

```powershell
cd backend
.\.venv\Scripts\python.exe ..\scripts\validate_contracts.py
```

输出 `7 项通过` 说明契约与实现一致。

---

## 8. 当前状态（如实说明）

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 学期/课程/资料 CRUD | ✅ 已实现 | 真实读写 SQLite |
| 安全上传与去重 | ✅ 已实现 | 真实落盘、魔数校验、用户范围去重 |
| 文件下载 + Range | ✅ 已实现 | 支持 206 |
| 任务状态机 | ✅ 已实现 | 真实状态转换 |
| 健康检查 / 统计 / 设置 | ✅ 已实现 | 真实读取 |
| **文档解析** | ❌ **未实现** | `NullParserAdapter` 抛 501 |
| **切分 / 向量化** | ❌ **未实现** | `/chunks` 返回空列表 |
| **检索 / 问答 / SSE** | ❌ **未实现** | 返回 404 |
| **知识图谱 / 版本对比** | ❌ **未实现** | 返回 404 |
| **认证** | ❌ 未实现（P0 设计如此） | 固定本地单用户 |

**特别声明**：
- `/chunks` 返回空列表是"尚未切分"，**不是**"已切分但内容为空"。
- `/system/stats` 的 `vector_count`/`llm_calls`/`total_tokens` 恒为 0，
  因为**没有**向量流水线与 LLM 业务流，**不是**"已统计但为 0"。
- 上传后任务会失败（501），**不是**上传失败——文件已正确入库。
