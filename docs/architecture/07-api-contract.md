# 07 前后端 API 契约设计（API Contract）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[03 数据库设计](./03-database-design.md)、[05 智能体设计](./05-agent-design.md)、[06 知识脉络设计](./06-knowledge-graph-design.md)
> 下游：[08 前端设计](./08-frontend-design.md)、[openapi.yaml](../contracts/openapi.yaml)
> **机器可读契约以 [openapi.yaml](../contracts/openapi.yaml) 为准**；本文档提供说明、示例与设计理由。二者冲突时，需同步修正并在 `ai-records` 记录。

---

## 1. 全局约定

### 1.1 基础信息

| 项 | 值 |
| --- | --- |
| Base URL | `http://localhost:8000` |
| API 前缀 | `/api/v1` |
| 内容类型 | `application/json; charset=utf-8`（上传为 `multipart/form-data`；SSE 为 `text/event-stream`） |
| 字符编码 | UTF-8 |
| API 版本 | 路径版本 `/v1`；破坏性变更升 `/v2` |

### 1.2 统一响应结构

**成功（单资源）**：直接返回资源对象

```json
{
  "id": "sem_01HQ...",
  "name": "2024-2025学年第一学期",
  "academic_year": "2024-2025",
  "term_no": 1,
  "start_date": "2024-09-02",
  "end_date": "2025-01-15",
  "created_at": "2026-12-19T05:21:59Z",
  "updated_at": "2026-12-19T05:21:59Z"
}
```

**成功（列表）**：统一分页信封

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20,
  "total_pages": 0
}
```

**失败**：统一错误结构

```json
{
  "error": {
    "code": "COURSE_NOT_FOUND",
    "message": "课程不存在",
    "details": {"course_id": "crs_not_exist"},
    "request_id": "req_01HQ..."
  }
}
```

### 1.3 命名与格式

| 项 | 约定 |
| --- | --- |
| 字段命名 | `snake_case`（与 Python 一致） |
| 时间格式 | ISO 8601 UTC，带 `Z`，如 `2026-12-19T05:21:59Z` |
| 日期格式 | `YYYY-MM-DD` |
| ID 类型 | 字符串，前缀标识类型（见 03 §6.1） |
| 枚举 | 小写蛇形，如 `prerequisite_of` |
| 布尔 | `true`/`false`（JSON 原生） |
| 空值 | 使用 `null`，不使用空字符串表示"无" |
| 数字 | 分数保留 4 位小数，置信度保留 2 位 |

### 1.4 分页规则

| 参数 | 类型 | 默认 | 范围 | 说明 |
| --- | --- | --- | --- | --- |
| `page` | int | 1 | ≥1 | 页码，从 1 开始 |
| `page_size` | int | 20 | 1~100 | 每页条数 |

**响应**：`{items, total, page, page_size, total_pages}`

**排序**：通过 `sort` 参数，格式 `field:asc|desc`，如 `sort=created_at:desc`。默认排序见各接口。

### 1.5 错误码总表

| HTTP | 错误码 | 说明 |
| --- | --- | --- |
| 400 | `VALIDATION_ERROR` | 请求参数校验失败 |
| 400 | `INVALID_QUERY` | 查询参数非法（如日期区间倒置） |
| 401 | `UNAUTHORIZED` | 未授权（当前版本无鉴权，保留） |
| 403 | `FORBIDDEN` | 禁止访问 |
| 404 | `SEMESTER_NOT_FOUND` | 学期不存在 |
| 404 | `COURSE_NOT_FOUND` | 课程不存在 |
| 404 | `DOCUMENT_NOT_FOUND` | 文档不存在 |
| 404 | `VERSION_NOT_FOUND` | 版本不存在 |
| 404 | `SESSION_NOT_FOUND` | 会话不存在 |
| 404 | `MESSAGE_NOT_FOUND` | 消息不存在 |
| 404 | `CITATION_NOT_FOUND` | 引用不存在 |
| 404 | `CONCEPT_NOT_FOUND` | 概念不存在 |
| 404 | `TASK_NOT_FOUND` | 任务不存在 |
| 404 | `RUN_NOT_FOUND` | 智能体执行记录不存在 |
| 409 | `SEMESTER_NAME_EXISTS` | 学期名重复 |
| 409 | `COURSE_NAME_EXISTS` | 同 semeste 下课程名重复 |
| 409 | `SEMESTER_HAS_COURSES` | 学期下有课程，不能删除 |
| 409 | `COURSE_HAS_DOCUMENTS` | 课程下有文档，不能删除 |
| 409 | `DUPLICATE_FILE` | 文件哈希重复（非错误，返回已有文档） |
| 413 | `FILE_TOO_LARGE` | 文件超过大小限制 |
| 415 | `UNSUPPORTED_FORMAT` | 不支持的文件格式 |
| 422 | `PARSE_ENCRYPTED` | PDF 加密 |
| 422 | `PARSE_NO_TEXT_LAYER` | PDF 无文本层 |
| 422 | `PARSE_ENCODING_ERROR` | 文本编码错误 |
| 422 | `SINGLE_VERSION` | 文档只有一个版本，无法比较 |
| 429 | `RATE_LIMITED` | 请求过于频繁 |
| 500 | `INTERNAL_ERROR` | 内部错误 |
| 502 | `LLM_UNAVAILABLE` | DeepSeek 不可用（降级时返回，非 HTTP 502） |
| 503 | `EMBEDDING_MODEL_UNAVAILABLE` | 本地模型未就绪 |
| 503 | `VECTOR_STORE_ERROR` | 向量库异常 |

> **注意**：`LLM_UNAVAILABLE` 在问答流中通过 SSE `error` 事件返回，HTTP 状态仍为 200（流已建立）。

### 1.6 请求追踪

所有响应头包含：

| 头 | 值 |
| --- | --- |
| `X-Request-ID` | 服务端生成的请求 ID（若客户端提供则沿用） |
| `X-Process-Time-Ms` | 服务端处理耗时 |

### 1.7 安全相关约定

| 约定 | 说明 |
| --- | --- |
| 无鉴权 | 当前为单机单用户，不加 Token；架构预留 `get_current_user()` 桩 |
| CORS | 仅允许 `CORS_ORIGINS` 配置的来源 |
| 密钥接口 | **不存在**任何返回 API Key 的接口 |
| 设置接口 | `/system/settings` 仅返回 `deepseek_key_configured` 与掩码 |
| 日志 | 请求体中的敏感字段不写日志 |

---

## 2. 接口总表

| # | 模块 | Method | URL | 功能 | 认证 |
| --- | --- | --- | --- | --- | --- |
| 1 | 系统 | GET | `/api/v1/health` | 健康检查 | — |
| 2 | 系统 | GET | `/api/v1/system/stats` | 统计概览 | — |
| 3 | 系统 | GET | `/api/v1/system/settings` | 配置状态（脱敏） | — |
| 4 | 学期 | GET | `/api/v1/semesters` | 学期列表 | — |
| 5 | 学期 | POST | `/api/v1/semesters` | 创建学期 | — |
| 6 | 学期 | GET | `/api/v1/semesters/{semester_id}` | 学期详情 | — |
| 7 | 学期 | PATCH | `/api/v1/semesters/{semester_id}` | 更新学期 | — |
| 8 | 学期 | DELETE | `/api/v1/semesters/{semester_id}` | 删除学期 | — |
| 9 | 课程 | GET | `/api/v1/courses` | 课程列表（可按学期过滤） | — |
| 10 | 课程 | POST | `/api/v1/courses` | 创建课程 | — |
| 11 | 课程 | GET | `/api/v1/courses/{course_id}` | 课程详情 | — |
| 12 | 课程 | PATCH | `/api/v1/courses/{course_id}` | 更新课程 | — |
| 13 | 课程 | DELETE | `/api/v1/courses/{course_id}` | 删除课程 | — |
| 14 | 文档 | GET | `/api/v1/documents` | 文档列表 | — |
| 15 | 文档 | POST | `/api/v1/documents/upload` | 上传文档 | — |
| 16 | 文档 | GET | `/api/v1/documents/{document_id}` | 文档详情（含版本） | — |
| 17 | 文档 | PATCH | `/api/v1/documents/{document_id}` | 更新文档元数据 | — |
| 18 | 文档 | DELETE | `/api/v1/documents/{document_id}` | 删除文档 | — |
| 19 | 文档 | POST | `/api/v1/documents/{document_id}/versions` | 上传新版本 | — |
| 20 | 文档 | GET | `/api/v1/documents/{document_id}/versions` | 版本列表 | — |
| 21 | 文档 | POST | `/api/v1/documents/{document_id}/reindex` | 重新索引 | — |
| 22 | 文档 | GET | `/api/v1/documents/{document_id}/versions/{version_id}/file` | 下载/预览原文件 | — |
| 23 | 文档 | GET | `/api/v1/documents/{document_id}/chunks` | 查看文本块 | — |
| 24 | 任务 | GET | `/api/v1/tasks/{task_id}` | 查询处理任务状态 | — |
| 25 | 任务 | GET | `/api/v1/documents/{document_id}/tasks` | 文档的任务列表 | — |
| 26 | 检索 | POST | `/api/v1/search` | 知识检索（非智能体） | — |
| 27 | 问答 | POST | `/api/v1/chat/stream` | 智能体问答（SSE） | — |
| 28 | 问答 | POST | `/api/v1/chat` | 智能体问答（非流式） | — |
| 29 | 会话 | GET | `/api/v1/sessions` | 会话列表 | — |
| 30 | 会话 | POST | `/api/v1/sessions` | 创建会话 | — |
| 31 | 会话 | GET | `/api/v1/sessions/{session_id}` | 会话详情（含消息） | — |
| 32 | 会话 | PATCH | `/api/v1/sessions/{session_id}` | 重命名会话 | — |
| 33 | 会话 | DELETE | `/api/v1/sessions/{session_id}` | 删除会话 | — |
| 34 | 会话 | GET | `/api/v1/sessions/{session_id}/messages` | 消息列表 | — |
| 35 | 引用 | GET | `/api/v1/citations/{citation_id}` | 引用详情 | — |
| 36 | 引用 | GET | `/api/v1/documents/{document_id}/citations` | 文档被引用记录 | — |
| 37 | 图谱 | GET | `/api/v1/graph` | 图谱查询（Cytoscape 格式） | — |
| 38 | 图谱 | GET | `/api/v1/graph/concepts` | 概念列表 | — |
| 39 | 图谱 | GET | `/api/v1/graph/concepts/{concept_id}` | 概念详情 | — |
| 40 | 图谱 | GET | `/api/v1/graph/concepts/{concept_id}/timeline` | 概念时间线 | — |
| 41 | 图谱 | GET | `/api/v1/graph/relations/{relation_id}` | 关系详情（含证据） | — |
| 42 | 图谱 | POST | `/api/v1/graph/prerequisites` | 人工确认后经服务端原句/语义门禁登记先修关系（R7） | — |
| 42 | 版本 | GET | `/api/v1/documents/{document_id}/diff` | 版本对比 | — |
| 43 | 智能体 | GET | `/api/v1/agent/runs/{run_id}` | 执行轨迹 | — |

---

## 3. 详细接口定义

### 3.1 系统

#### 3.1.1 `GET /api/v1/health`

**功能**：健康检查，返回各组件状态。

**响应 200**：

```json
{
  "status": "ok",
  "version": "0.1.0",
  "timestamp": "2026-12-19T05:21:59Z",
  "components": {
    "database": {"status": "ok", "latency_ms": 2},
    "vector_store": {"status": "ok", "latency_ms": 8, "count": 40123},
    "embedding_model": {"status": "ok", "device": "cuda", "model": "Qwen3-Embedding-0.6B", "dim": 1024},
    "llm": {"status": "ok", "configured": true, "latency_ms": 320}
  }
}
```

**降级响应 200**（`status` 为 `degraded`）：

```json
{
  "status": "degraded",
  "version": "0.1.0",
  "timestamp": "2026-12-19T05:21:59Z",
  "components": {
    "database": {"status": "ok", "latency_ms": 2},
    "vector_store": {"status": "ok", "latency_ms": 8, "count": 40123},
    "embedding_model": {"status": "ok", "device": "cuda", "model": "Qwen3-Embedding-0.6B", "dim": 1024},
    "llm": {"status": "error", "configured": false, "error": "DEEPSEEK_API_KEY not set"}
  }
}
```

> `error` 字段**不得包含**任何密钥内容，仅描述状态。

---

#### 3.1.2 `GET /api/v1/system/stats`

**响应 200**：

```json
{
  "semesters": 6,
  "courses": 42,
  "documents": 187,
  "document_versions": 203,
  "chunks": 28451,
  "concepts": 2143,
  "relations": 5812,
  "sessions": 34,
  "messages": 412,
  "storage": {
    "documents_bytes": 1843200000,
    "vector_count": 28451
  },
  "today": {
    "llm_calls": 47,
    "total_tokens": 128400
  }
}
```

---

#### 3.1.3 `GET /api/v1/system/settings`

**功能**：返回配置状态（**脱敏**）。

**响应 200**：

```json
{
  "app_env": "development",
  "deepseek": {
    "configured": true,
    "key_masked": "****a1b2",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-chat",
    "timeout_seconds": 60,
    "max_retries": 2
  },
  "embedding": {
    "model": "Qwen3-Embedding-0.6B",
    "device": "cuda",
    "batch_size": 32,
    "dim": 1024
  },
  "retrieval": {
    "top_k_vector": 20,
    "top_k_bm25": 20,
    "top_n": 8,
    "rrf_k": 60
  },
  "agent": {
    "max_tool_calls": 6,
    "max_retries": 2,
    "toolcall_mode": "auto"
  },
  "limits": {
    "max_upload_mb": 50,
    "daily_call_limit": 0
  }
}
```

**安全约束**：
- **绝不返回** `api_key` 原文。
- `key_masked` 仅显示末 4 位，且当 Key 长度 < 8 时显示 `****`。
- 本接口**只读**，不支持通过 API 修改 Key（Key 只能通过服务器环境变量配置）。

---

### 3.2 学期管理

#### 3.2.1 `GET /api/v1/semesters`

**查询参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `page` | int | ❌ | 1 | 页码 |
| `page_size` | int | ❌ | 20 | 每页条数 |
| `keyword` | string | ❌ | — | 按名称模糊搜索 |

**响应 200**：

```json
{
  "items": [
    {
      "id": "sem_01HQ0000000000000000001",
      "name": "2024-2025学年第一学期",
      "academic_year": "2024-2025",
      "term_no": 1,
      "start_date": "2024-09-02",
      "end_date": "2025-01-15",
      "note": null,
      "course_count": 6,
      "document_count": 42,
      "created_at": "2026-12-19T05:21:59Z",
      "updated_at": "2026-12-19T05:21:59Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

**排序**：`start_date DESC`（默认），`term_no DESC` 次之。

---

#### 3.2.2 `POST /api/v1/semesters`

**请求体**：

```json
{
  "name": "2024-2025学年第一学期",
  "academic_year": "2024-2025",
  "term_no": 1,
  "start_date": "2024-09-02",
  "end_date": "2025-01-15",
  "note": "大二上学期"
}
```

| 字段 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `name` | string | ✅ | 1~100 字符，全局唯一 |
| `academic_year` | string | ✅ | 格式 `YYYY-YYYY` |
| `term_no` | int | ✅ | 1/2/3 |
| `start_date` | string(date) | ❌ | `YYYY-MM-DD` |
| `end_date` | string(date) | ❌ | ≥ `start_date` |
| `note` | string | ❌ | ≤ 500 字符 |

**响应 201**：返回创建的对象（同列表项结构，`course_count=0`）。

**错误**：
- `409 SEMESTER_NAME_EXISTS`
- `400 VALIDATION_ERROR`（`end_date < start_date`）

---

#### 3.2.3 `GET /api/v1/semesters/{semester_id}`

**响应 200**：返回学期对象（含 `course_count`、`document_count`）。

**错误**：`404 SEMESTER_NOT_FOUND`

---

#### 3.2.4 `PATCH /api/v1/semesters/{semester_id}`

**请求体**（全部可选，仅传需修改字段）：

```json
{
  "name": "2024-2025学年第一学期（修订）",
  "note": "调整"
}
```

**响应 200**：返回更新后对象。

**错误**：`404`、`409 SEMESTER_NAME_EXISTS`、`400 VALIDATION_ERROR`

---

#### 3.2.5 `DELETE /api/v1/semesters/{semester_id}`

**响应 204**：无内容。

**错误**：
- `404 SEMESTER_NOT_FOUND`
- `409 SEMESTER_HAS_COURSES`（`details.course_count` 给出数量）

---

### 3.3 课程管理

#### 3.3.1 `GET /api/v1/courses`

**查询参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `semester_id` | string | ❌ | — | 按学期过滤 |
| `keyword` | string | ❌ | — | 按名称/教师模糊搜索 |
| `page` | int | ❌ | 1 | — |
| `page_size` | int | ❌ | 20 | — |

**响应 200**：

```json
{
  "items": [
    {
      "id": "crs_01HQ0000000000000000001",
      "semester_id": "sem_01HQ0000000000000000001",
      "semester_name": "2024-2025学年第一学期",
      "name": "数据结构",
      "code": "CS201",
      "teacher": "张老师",
      "credit": 4.0,
      "sort_order": 1,
      "description": null,
      "document_count": 12,
      "concept_count": 86,
      "created_at": "2026-12-19T05:21:59Z",
      "updated_at": "2026-12-19T05:21:59Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

#### 3.3.2 `POST /api/v1/courses`

**请求体**：

```json
{
  "semester_id": "sem_01HQ0000000000000000001",
  "name": "数据结构",
  "code": "CS201",
  "teacher": "张老师",
  "credit": 4.0,
  "sort_order": 1,
  "description": "线性表、树、图与排序算法"
}
```

| 字段 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `semester_id` | string | ✅ | 必须存在 |
| `name` | string | ✅ | 1~100，同学期内唯一 |
| `code` | string | ❌ | ≤ 50 |
| `teacher` | string | ❌ | ≤ 50 |
| `credit` | float | ❌ | > 0，≤ 20 |
| `sort_order` | int | ❌ | 默认 0 |
| `description` | string | ❌ | ≤ 1000 |

**响应 201**：课程对象。

**错误**：`404 SEMESTER_NOT_FOUND`、`409 COURSE_NAME_EXISTS`

---

#### 3.3.3 `GET /api/v1/courses/{course_id}`

**响应 200**：课程对象（含 `document_count`、`concept_count`）。

**错误**：`404 COURSE_NOT_FOUND`

---

#### 3.3.4 `PATCH /api/v1/courses/{course_id}`

**请求体**：可选字段同上（不含 `semester_id`，不支持跨学期移动）。

**响应 200**：更新后对象。

---

#### 3.3.5 `DELETE /api/v1/courses/{course_id}`

**响应 204**。

**错误**：`404`、`409 COURSE_HAS_DOCUMENTS`（`details.document_count`）

---

### 3.4 文档管理

#### 3.4.1 `GET /api/v1/documents`

**查询参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `semester_id` | string | ❌ | — | 按学期过滤 |
| `course_id` | string | ❌ | — | 按课程过滤 |
| `doc_type` | string | ❌ | — | `slide`/`note`/`paper`/`exercise`/`other` |
| `status` | string | ❌ | — | `pending`/`parsing`/`chunking`/`embedding`/`ready`/`failed` |
| `keyword` | string | ❌ | — | 按标题模糊搜索 |
| `include_deleted` | bool | ❌ | false | 是否包含已删除 |
| `page` | int | ❌ | 1 | — |
| `page_size` | int | ❌ | 20 | — |
| `sort` | string | ❌ | `created_at:desc` | 排序 |

**响应 200**：

```json
{
  "items": [
    {
      "id": "doc_01HQ0000000000000000001",
      "course_id": "crs_01HQ0000000000000000001",
      "course_name": "数据结构",
      "semester_id": "sem_01HQ0000000000000000001",
      "semester_name": "2024-2025学年第一学期",
      "title": "数据结构课件",
      "doc_type": "slide",
      "version_count": 3,
      "current_version": {
        "id": "ver_01HQ0000000000000000003",
        "version_no": 3,
        "status": "ready",
        "file_name": "数据结构-第3版.pdf",
        "file_ext": "pdf",
        "file_size": 5242880,
        "page_count": 120,
        "chunk_count": 342,
        "created_at": "2026-11-15T08:00:00Z"
      },
      "deleted_at": null,
      "created_at": "2026-09-01T08:00:00Z",
      "updated_at": "2026-11-15T08:05:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

#### 3.4.2 `POST /api/v1/documents/upload`

**Content-Type**：`multipart/form-data`

**表单字段**：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `file` | file | ✅ | 支持 `.pdf`/`.docx`/`.md`/`.txt`，≤ 50 MB |
| `course_id` | string | ✅ | 所属课程 |
| `title` | string | ❌ | 默认取文件名去扩展名 |
| `doc_type` | string | ❌ | 默认 `other` |
| `description` | string | ❌ | — |
| `as_new_version_of` | string | ❌ | 若提供，作为该文档的新版本上传 |

**响应 201（新文档）**：

```json
{
  "document": {
    "id": "doc_01HQ0000000000000000001",
    "title": "数据结构课件",
    "course_id": "crs_01HQ0000000000000000001",
    "doc_type": "slide",
    "version_count": 1
  },
  "version": {
    "id": "ver_01HQ0000000000000000001",
    "version_no": 1,
    "file_name": "数据结构课件.pdf",
    "file_ext": "pdf",
    "file_size": 5242880,
    "sha256": "a1b2c3d4e5f6...",
    "status": "pending"
  },
  "task": {
    "id": "task_01HQ0000000000000000001",
    "status": "queued",
    "stage": null,
    "progress": 0
  },
  "duplicate": false
}
```

**响应 200（重复文件）**：

```json
{
  "document": {"id": "doc_01HQ0000000000000000001", "title": "数据结构课件", "course_id": "crs_...", "doc_type": "slide", "version_count": 1},
  "version": {"id": "ver_01HQ...", "version_no": 1, "file_name": "数据结构课件.pdf", "file_ext": "pdf", "file_size": 5242880, "sha256": "a1b2...", "status": "ready"},
  "task": null,
  "duplicate": true,
  "message": "该文件已存在于文档库中"
}
```

**错误**：
- `415 UNSUPPORTED_FORMAT`
- `413 FILE_TOO_LARGE`
- `404 COURSE_NOT_FOUND`
- `400 VALIDATION_ERROR`

---

#### 3.4.3 `GET /api/v1/documents/{document_id}`

**响应 200**：

```json
{
  "id": "doc_01HQ0000000000000000001",
  "course_id": "crs_01HQ0000000000000000001",
  "course_name": "数据结构",
  "semester_id": "sem_01HQ0000000000000000001",
  "semester_name": "2024-2025学年第一学期",
  "title": "数据结构课件",
  "doc_type": "slide",
  "description": null,
  "version_count": 3,
  "current_version_id": "ver_01HQ0000000000000000003",
  "versions": [
    {
      "id": "ver_01HQ0000000000000000003",
      "version_no": 3,
      "file_name": "数据结构-第3版.pdf",
      "file_ext": "pdf",
      "file_size": 5242880,
      "status": "ready",
      "page_count": 120,
      "chunk_count": 342,
      "parent_chunk_count": 96,
      "char_count": 182340,
      "parser_version": "pdf-v1",
      "error_message": null,
      "created_at": "2026-11-15T08:00:00Z",
      "ready_at": "2026-11-15T08:05:00Z"
    },
    {
      "id": "ver_01HQ0000000000000000001",
      "version_no": 1,
      "file_name": "数据结构-第1版.pdf",
      "file_ext": "pdf",
      "file_size": 4800000,
      "status": "ready",
      "page_count": 110,
      "chunk_count": 310,
      "parent_chunk_count": 88,
      "char_count": 168000,
      "parser_version": "pdf-v1",
      "error_message": null,
      "created_at": "2026-09-01T08:00:00Z",
      "ready_at": "2026-09-01T08:04:00Z"
    }
  ],
  "concept_count": 86,
  "citation_count": 12,
  "deleted_at": null,
  "created_at": "2026-09-01T08:00:00Z",
  "updated_at": "2026-11-15T08:05:00Z"
}
```

**错误**：`404 DOCUMENT_NOT_FOUND`

---

#### 3.4.4 `PATCH /api/v1/documents/{document_id}`

**请求体**：

```json
{
  "title": "数据结构课件（修订）",
  "doc_type": "note",
  "description": "含课后习题"
}
```

**响应 200**：文档对象。

---

#### 3.4.5 `DELETE /api/v1/documents/{document_id}`

**查询参数**：

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `hard` | bool | false | 是否物理删除（含文件） |

**响应 204**。

**行为**：
- 软删除：`deleted_at` 置值，向量删除，引用 `is_valid=0`。
- 硬删除：额外删除文件与 chunks（**需二次确认，前端弹窗**）。

---

#### 3.4.6 `POST /api/v1/documents/{document_id}/versions`

**Content-Type**：`multipart/form-data`

**表单字段**：`file`（必填）

**响应 201**：同上传接口结构，`version.version_no` 递增。

**错误**：`409 DUPLICATE_FILE`（若哈希与已有版本相同）、`404 DOCUMENT_NOT_FOUND`

---

#### 3.4.7 `GET /api/v1/documents/{document_id}/versions`

**响应 200**：

```json
{
  "items": [
    {
      "id": "ver_01HQ0000000000000000003",
      "version_no": 3,
      "file_name": "数据结构-第3版.pdf",
      "status": "ready",
      "chunk_count": 342,
      "created_at": "2026-11-15T08:00:00Z",
      "ready_at": "2026-11-15T08:05:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

#### 3.4.8 `POST /api/v1/documents/{document_id}/reindex`

**请求体**：

```json
{
  "version_id": "ver_01HQ0000000000000000003"
}
```

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `version_id` | ❌ | 不传则重建当前版本 |

**响应 202**：

```json
{
  "task": {"id": "task_01HQ0000000000000000002", "status": "queued", "progress": 0},
  "version_id": "ver_01HQ0000000000000000003"
}
```

---

#### 3.4.9 `GET /api/v1/documents/{document_id}/versions/{version_id}/file`

**功能**：返回原始文件（用于 PDF.js 预览）。

**响应 200**：
- `Content-Type`: `application/pdf` / `application/vnd.openxmlformats-officedocument.wordprocessingml.document` / `text/markdown` / `text/plain`
- `Content-Disposition`: `inline; filename="..."`

**支持 Range 请求**（PDF.js 分片加载）。

**错误**：`404 DOCUMENT_NOT_FOUND`、`404 VERSION_NOT_FOUND`、`410 FILE_MISSING`（DB 有记录但文件丢失）

---

#### 3.4.10 `GET /api/v1/documents/{document_id}/chunks`

**查询参数**：

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `version_id` | string | 当前版本 | 指定版本 |
| `chunk_type` | string | `child` | `parent`/`child` |
| `page` | int | 1 | — |
| `page_size` | int | 20 | — |

**响应 200**：

```json
{
  "items": [
    {
      "id": "c4e8a1b2_00042_child",
      "chunk_index": 42,
      "chunk_type": "child",
      "parent_id": "c4e8a1b2_00007_parent",
      "content": "梯度下降是一种一阶优化算法...",
      "char_count": 398,
      "page_start": 42,
      "page_end": 42,
      "para_start": 118,
      "para_end": 120,
      "section_path": "第5章 优化算法"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

### 3.5 任务

#### 3.5.1 `GET /api/v1/tasks/{task_id}`

**响应 200**：

```json
{
  "id": "task_01HQ0000000000000000001",
  "version_id": "ver_01HQ0000000000000000001",
  "document_id": "doc_01HQ0000000000000000001",
  "task_type": "ingest",
  "status": "running",
  "stage": "embed",
  "progress": 65,
  "attempt": 1,
  "error_code": null,
  "error_message": null,
  "meta": {"chunk_count": 342, "elapsed_ms": 42000},
  "created_at": "2026-12-19T05:20:00Z",
  "started_at": "2026-12-19T05:20:02Z",
  "finished_at": null
}
```

**状态机**：`queued → running → succeeded | failed | canceled`

**`stage` 取值**：`parse` / `clean` / `chunk` / `embed` / `persist`

---

#### 3.5.2 `GET /api/v1/documents/{document_id}/tasks`

**响应 200**：任务列表（分页），按 `created_at DESC`。

---

### 3.6 知识检索

#### 3.6.1 `POST /api/v1/search`

**功能**：纯检索接口（不调用 LLM），用于调试、前端"资料搜索"功能与评估。

**请求体**：

```json
{
  "query": "梯度下降的学习率怎么选",
  "semester_ids": ["sem_01HQ0000000000000000001"],
  "course_ids": ["crs_01HQ0000000000000000001"],
  "doc_types": ["slide"],
  "top_n": 8,
  "use_hybrid": true,
  "rrf_k": 60,
  "expand_semesters": false
}
```

| 字段 | 类型 | 必填 | 默认 | 约束 |
| --- | --- | --- | --- | --- |
| `query` | string | ✅ | — | 1~500 字符 |
| `semester_ids` | string[] | ❌ | null | — |
| `course_ids` | string[] | ❌ | null | — |
| `doc_types` | string[] | ❌ | null | — |
| `top_n` | int | ❌ | 8 | 1~20 |
| `use_hybrid` | bool | ❌ | true | 未指定 `mode` 时：false=vector；true=hybrid（兼容旧调用） |
| `mode` | string | ❌ | null | 第二轮增量：`vector`/`bm25`/`hybrid`；显式值覆盖 `use_hybrid` |
| `rrf_k` | int | ❌ | 60 | 第三轮确认：RRF 排名融合平滑常数 k，允许1–1000；不是概率/置信度/分数权重 |
| `include_history` | bool | ❌ | false | 显式历史回溯；true 必须给 `version_ids`，仍须 owned/READY/未删 |
| `version_ids` | string[] | ❌ | null | 仅在显式历史范围内生效；不启用历史时忽略，不 widen 权限 |
| `expand_semesters` | bool | ❌ | false | 本轮**未实现**；任何 true 返回 400，不悄悄回退历史 |

**响应 200**：

```json
{
  "query": "梯度下降的学习率怎么选",
  "results": [
    {
      "chunk_id": "c4e8a1b2_00042_child",
      "parent_id": "c4e8a1b2_00007_parent",
      "content": "梯度下降是一种一阶优化算法，通过沿负梯度方向迭代更新参数。学习率决定了每次更新的步长...",
      "context": "（父块完整文本，用于展示上下文）",
      "cosine_similarity": 0.7412,
      "cosine_distance": 0.2588,
      "bm25_score": 18.42,
      "rrf_score": 0.0328,
      "vector_rank": 1,
      "bm25_rank": 2,
      "hit_sources": ["vector", "bm25"],
      "semester": {"id": "sem_001", "name": "2024-2025学年第一学期"},
      "course": {"id": "crs_011", "name": "机器学习"},
      "document": {"id": "doc_025", "title": "机器学习课件_v2"},
      "version": {"id": "ver_003", "version_no": 2},
      "page": 42,
      "section": "第5章 优化算法",
      "doc_type": "slide"
    }
  ],
  "total": 8,
  "filters_applied": {
    "semester_ids": ["sem_01HQ0000000000000000001"],
    "course_ids": ["crs_01HQ0000000000000000001"],
    "doc_types": ["slide"]
  },
  "timing": {
    "preprocess_ms": 5,
    "vector_ms": 82,
    "bm25_ms": 24,
    "fusion_ms": 3,
    "total_ms": 114
  }
}
```

**分数字段语义（★ 必须严格遵守，禁止混用）**：

| 字段 | 类型 | 理论范围 | 实际范围 | 语义 | 可空 |
| --- | --- | --- | --- | --- | --- |
| `cosine_similarity` | number | [-1, 1] | [0, 1] | 余弦相似度，**不是**可信度 | ✅ 仅 BM25 命中时为 `null` |
| `cosine_distance` | number | [0, 2] | [0, 1] | Chroma 返回的余弦距离，`= 1 - similarity` | ✅ 同上 |
| `bm25_score` | number | [0, +∞) | 0~30 | BM25 分数，**无上界**，不可跨查询比较 | ✅ 仅向量命中时为 `null` |
| `rrf_score` | number | (0, Σw/(k+1)] | 0.008~0.033 | **排名融合分数**，理论上界 ≈ 0.0328（双路 rank=1） | ❌ 总有值 |

> **三条禁令**：
> 1. **禁止**存在笼统的 `score` 字段（已移除）。所有分数必须使用上表的明确字段名。
> 2. **禁止**把 `rrf_score` 解释为语义相似度、概率或答案可信度。
> 3. **禁止**在前端把任何分数字段渲染为"可信度 XX%"。

**`hit_sources` 取值**：`["vector"]` / `["bm25"]` / `["vector","bm25"]`，用于前端调试面板与证据判定（见 [05 §4.5](./05-agent-design.md#45-证据充分性判定规则)）。

**错误**：`400 INVALID_QUERY`、`503 EMBEDDING_MODEL_UNAVAILABLE`

---

### 3.7 智能体问答

#### 3.7.1 `POST /api/v1/chat/stream`（SSE）

**功能**：智能体问答，流式返回。

**请求头**：

| 头 | 值 |
| --- | --- |
| `Content-Type` | `application/json` |
| `Accept` | `text/event-stream` |

**请求体**：

```json
{
  "session_id": "ses_01HQ0000000000000000001",
  "question": "我在大三学机器学习时用到的梯度下降，最早是在哪门课学的？",
  "semester_ids": null,
  "course_ids": null,
  "doc_types": null,
  "stream": true
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `session_id` | string | ❌ | 不传则自动创建新会话 |
| `question` | string | ✅ | 1~1000 字符 |
| `semester_ids` | string[] | ❌ | 检索范围限定 |
| `course_ids` | string[] | ❌ | 同上 |
| `doc_types` | string[] | ❌ | 同上 |
| `stream` | bool | ❌ | 默认 true |

**响应 200**：`Content-Type: text/event-stream`

**SSE 事件序列**（典型）：

```
event: agent_start
data: {"run_id":"run_01HQ...","session_id":"ses_01HQ...","user_message_id":"msg_01HQ...","degraded_mode":false}

event: plan_ready
data: {"intent":"trace","confidence":0.88,"plan":[{"step":1,"tool":"trace_knowledge","args_summary":"概念: 梯度下降"}]}

event: tool_start
data: {"step":1,"tool":"trace_knowledge","args_summary":"概念: 梯度下降"}

event: tool_result
data: {"step":1,"tool":"trace_knowledge","ok":true,"summary":"找到 2 个学期、3 门课程的 10 次出现","latency_ms":620,"count":10}

event: retrieval_result
data: {"total":8,"top_k":8,"filters":{"semester_ids":null,"course_ids":null}}

event: graph_update
data: {"highlight_ids":["cpt_9f3a2b1c","doc_010","doc_025"],"mode":"highlight"}

event: citation
data: {"citation_index":1,"citation_id":"cit_01HQ...","document_title":"最优化方法讲义","semester_name":"2024-2025学年第一学期","course_name":"最优化方法","page":18,"quote":"梯度下降法是最基础的一阶迭代优化方法...","relevance":"high"}

event: answer_delta
data: {"delta":"根据你的资料，"}

event: answer_delta
data: {"delta":"梯度下降最早出现在"}

event: citation
data: {"citation_index":2,...}

event: answer_delta
data: {"delta":"2024-2025学年第一学期的《最优化方法》课程[1]..."}

event: done
data: {"run_id":"run_01HQ...","message_id":"msg_01HQ...","status":"succeeded","total_latency_ms":8420,"total_tokens":3120,"tool_call_count":1,"degraded":false}
```

**错误事件**（流已建立时）：

```
event: error
data: {"code":"LLM_TIMEOUT","message":"AI 生成超时，已降级为检索结果","recoverable":true}

event: done
data: {"status":"degraded","degraded_reason":"llm_timeout"}
```

**HTTP 层错误**（流未建立）：

| HTTP | 场景 |
| --- | --- |
| 400 | `question` 为空或超长 |
| 404 | `session_id` 不存在 |
| 503 | Embedding 模型未就绪（检索不可用） |

**SSE 协议细节**：

| 项 | 约定 |
| --- | --- |
| 心跳 | 每 15 s 发送 `: heartbeat\n\n` 注释行 |
| 事件分隔 | 空行 `\n\n` |
| 数据格式 | 单行 JSON（不含换行） |
| 编码 | UTF-8 |
| 连接关闭 | 服务端在 `done` 后关闭；客户端应处理 `EventSource` 不可用（用 `fetch` + `ReadableStream`） |

> **前端实现注意**：`EventSource` 不支持 POST，必须使用 `fetch` + `ReadableStream` 手动解析 SSE（见 08 §7.3）。

---

#### 3.7.2 `POST /api/v1/chat`（非流式）

**功能**：同步问答，一次性返回完整结果（用于测试与不支持 SSE 的场景）。

**请求体**：同 `chat/stream`，`stream` 字段忽略。

**响应 200**：

```json
{
  "run_id": "run_01HQ...",
  "session_id": "ses_01HQ...",
  "user_message": {
    "id": "msg_01HQ...",
    "role": "user",
    "content": "我在大三学机器学习时用到的梯度下降，最早是在哪门课学的？",
    "created_at": "2026-12-19T05:21:59Z"
  },
  "assistant_message": {
    "id": "msg_01HQ...",
    "role": "assistant",
    "content": "根据你的资料，梯度下降最早出现在2024-2025学年第一学期的《最优化方法》课程[1]...",
    "status": "completed",
    "created_at": "2026-12-19T05:22:07Z"
  },
  "citations": [
    {
      "citation_index": 1,
      "citation_id": "cit_01HQ...",
      "chunk_id": "a1b2c3d4_00018_child",
      "document_id": "doc_010",
      "document_title": "最优化方法讲义",
      "version_id": "ver_010",
      "version_no": 1,
      "semester_id": "sem_001",
      "semester_name": "2024-2025学年第一学期",
      "course_id": "crs_003",
      "course_name": "最优化方法",
      "page_no": 18,
      "section_path": "第2章 无约束优化",
      "quote": "梯度下降法是最基础的一阶迭代优化方法...",
      "relevance": "high",
      "is_valid": true
    }
  ],
  "agent_run": {
    "id": "run_01HQ...",
    "intent": "trace",
    "status": "succeeded",
    "tool_call_count": 1,
    "retry_count": 0,
    "llm_call_count": 2,
    "total_tokens": 3120,
    "total_latency_ms": 8420,
    "degraded_reason": null
  },
  "steps": [
    {"step_index": 0, "step_type": "node", "node_name": "analyze_intent", "status": "succeeded", "latency_ms": 820},
    {"step_index": 1, "step_type": "llm", "node_name": "analyze_intent", "prompt_tokens": 420, "completion_tokens": 86, "latency_ms": 820},
    {"step_index": 2, "step_type": "tool", "tool_name": "trace_knowledge", "input_json": {"concept_name": "梯度下降"}, "output_summary": "找到 2 个学期、3 门课程的 10 次出现", "status": "succeeded", "latency_ms": 620},
    {"step_index": 3, "step_type": "llm", "node_name": "generate_answer", "prompt_tokens": 2100, "completion_tokens": 514, "latency_ms": 6980}
  ]
}
```

**错误**：`400`、`404 SESSION_NOT_FOUND`、`503`

---

### 3.8 会话管理

#### 3.8.1 `GET /api/v1/sessions`

**查询参数**：`page`、`page_size`、`keyword`

**响应 200**：

```json
{
  "items": [
    {
      "id": "ses_01HQ0000000000000000001",
      "title": "梯度下降最早在哪门课学的",
      "message_count": 6,
      "created_at": "2026-12-19T05:00:00Z",
      "updated_at": "2026-12-19T05:22:07Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

**排序**：`updated_at DESC`

---

#### 3.8.2 `POST /api/v1/sessions`

**请求体**：

```json
{"title": "新会话"}
```

**响应 201**：会话对象。

---

#### 3.8.3 `GET /api/v1/sessions/{session_id}`

**查询参数**：`include_messages`（bool，默认 true）、`message_limit`（int，默认 50）

**响应 200**：

```json
{
  "id": "ses_01HQ0000000000000000001",
  "title": "梯度下降最早在哪门课学的",
  "message_count": 6,
  "created_at": "2026-12-19T05:00:00Z",
  "updated_at": "2026-12-19T05:22:07Z",
  "messages": [
    {
      "id": "msg_01HQ...",
      "role": "user",
      "content": "我在大三学机器学习时用到的梯度下降，最早是在哪门课学的？",
      "status": "completed",
      "agent_run_id": null,
      "created_at": "2026-12-19T05:21:59Z"
    },
    {
      "id": "msg_01HQ...",
      "role": "assistant",
      "content": "根据你的资料，梯度下降最早出现在...[1]",
      "status": "completed",
      "agent_run_id": "run_01HQ...",
      "token_count": 514,
      "latency_ms": 8420,
      "created_at": "2026-12-19T05:22:07Z",
      "citations": [
        {"citation_index": 1, "citation_id": "cit_01HQ...", "document_title": "最优化方法讲义", "page_no": 18}
      ]
    }
  ]
}
```

---

#### 3.8.4 `PATCH /api/v1/sessions/{session_id}`

**请求体**：

```json
{"title": "跨学期溯源演示"}
```

**响应 200**：会话对象。

---

#### 3.8.5 `DELETE /api/v1/sessions/{session_id}`

**响应 204**（级联删除消息、引用、执行记录）。

---

#### 3.8.6 `GET /api/v1/sessions/{session_id}/messages`

**查询参数**：`page`、`page_size`（默认 50）、`order`（`asc`/`desc`，默认 `asc`）

**响应 200**：分页消息列表（结构同上）。

---

### 3.9 引用

#### 3.9.1 `GET /api/v1/citations/{citation_id}`

**响应 200**：

```json
{
  "id": "cit_01HQ0000000000000000001",
  "message_id": "msg_01HQ...",
  "citation_index": 1,
  "chunk_id": "a1b2c3d4_00018_child",
  "document": {
    "id": "doc_010",
    "title": "最优化方法讲义",
    "doc_type": "note"
  },
  "version": {
    "id": "ver_010",
    "version_no": 1,
    "file_ext": "pdf"
  },
  "semester": {"id": "sem_001", "name": "2024-2025学年第一学期"},
  "course": {"id": "crs_003", "name": "最优化方法"},
  "page_no": 18,
  "section_path": "第2章 无约束优化",
  "quote": "梯度下降法是最基础的一阶迭代优化方法，其更新规则为 θ := θ - α∇J(θ)...",
  "char_offset_start": 1280,
  "char_offset_end": 1312,
  "relevance": "high",
  "is_valid": true,
  "file_available": true,
  "file_url": "/api/v1/documents/doc_010/versions/ver_010/file",
  "created_at": "2026-12-19T05:22:07Z"
}
```

**字段说明**：
- `file_available`：原始文件是否存在（用于前端决定是否可打开 PDF）。
- `file_url`：文件预览 URL，前端拼接 `#page=18` 跳转。

**错误**：`404 CITATION_NOT_FOUND`

---

#### 3.9.2 `GET /api/v1/documents/{document_id}/citations`

**查询参数**：`page`、`page_size`、`valid_only`（bool）

**响应 200**：

```json
{
  "items": [
    {
      "citation_id": "cit_01HQ...",
      "message_id": "msg_01HQ...",
      "session_id": "ses_01HQ...",
      "citation_index": 1,
      "quote": "梯度下降法是最基础的一阶迭代优化方法...",
      "page_no": 18,
      "is_valid": true,
      "created_at": "2026-12-19T05:22:07Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

### 3.10 知识图谱

#### 3.10.1 `GET /api/v1/graph`

**查询参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `root_type` | string | ✅ | — | `semester`/`course`/`concept`/`document` |
| `root_id` | string | ✅ | — | 根节点 ID |
| `depth` | int | ❌ | 2 | 1~3 |
| `relation_types` | string | ❌ | 全部 | 逗号分隔，如 `related_to,prerequisite_of` |
| `min_confidence` | float | ❌ | 0.4 | 0~1 |
| `max_nodes` | int | ❌ | 300 | 1~300 |
| `max_edges` | int | ❌ | 800 | 1~800 |
| `include_structural` | bool | ❌ | true | 是否包含 belongs_to/appears_in 结构边 |

**响应 200**：Cytoscape 格式（见 06 §9.1）

```json
{
  "elements": {
    "nodes": [
      {
        "data": {
          "id": "crs_011",
          "label": "机器学习",
          "type": "course",
          "semester_id": "sem_003",
          "semester_name": "2025-2026学年第一学期",
          "color": "#52c41a",
          "size": 56
        }
      },
      {
        "data": {
          "id": "cpt_9f3a2b1c",
          "label": "梯度下降",
          "type": "concept",
          "category": "algorithm",
          "importance": 0.82,
          "semester_span": 2,
          "document_count": 4,
          "color": "#1890ff",
          "size": 42
        }
      }
    ],
    "edges": [
      {
        "data": {
          "id": "rel_001",
          "source": "cpt_9f3a2b1c",
          "target": "cpt_7b2c4d5e",
          "label": "前置知识",
          "type": "prerequisite_of",
          "confidence": 0.85,
          "judge_method": "llm",
          "has_evidence": true,
          "cross_semester": true,
          "line_style": "solid",
          "line_width": 3,
          "color": "#fa8c16"
        }
      }
    ]
  },
  "meta": {
    "root_type": "course",
    "root_id": "crs_011",
    "depth": 2,
    "node_count": 2,
    "edge_count": 1,
    "truncated": false,
    "generated_at": "2026-12-19T05:21:59Z"
  }
}
```

**错误**：`404 COURSE_NOT_FOUND`/`CONCEPT_NOT_FOUND`/`SEMESTER_NOT_FOUND`、`400 INVALID_QUERY`

---

#### 3.10.2 `GET /api/v1/graph/concepts`

**查询参数**：`keyword`、`category`、`semester_id`、`min_importance`、`sort`（`importance:desc`）、`page`、`page_size`

**响应 200**：

```json
{
  "items": [
    {
      "id": "cpt_9f3a2b1c",
      "name": "梯度下降",
      "normalized_name": "梯度下降",
      "category": "algorithm",
      "description": "一种一阶迭代优化算法",
      "semester_span": 2,
      "document_count": 4,
      "occurrence_count": 10,
      "importance": 0.82,
      "aliases": ["Gradient Descent", "梯度下降法"]
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

---

#### 3.10.3 `GET /api/v1/graph/concepts/{concept_id}`

**响应 200**：

```json
{
  "id": "cpt_9f3a2b1c",
  "name": "梯度下降",
  "normalized_name": "梯度下降",
  "category": "algorithm",
  "description": "一种一阶迭代优化算法",
  "semester_span": 2,
  "document_count": 4,
  "occurrence_count": 10,
  "importance": 0.82,
  "aliases": ["Gradient Descent", "梯度下降法"],
  "semesters": [
    {"id": "sem_001", "name": "2024-2025学年第一学期"},
    {"id": "sem_003", "name": "2025-2026学年第一学期"}
  ],
  "related_concepts": [
    {"id": "cpt_7b2c4d5e", "name": "学习率", "relation_type": "related_to", "confidence": 0.82},
    {"id": "cpt_5a6b7c8d", "name": "反向传播", "relation_type": "prerequisite_of", "confidence": 0.75, "direction": "in"}
  ],
  "created_at": "2026-12-19T05:21:59Z",
  "updated_at": "2026-12-19T05:21:59Z"
}
```

**错误**：`404 CONCEPT_NOT_FOUND`

---

#### 3.10.4 `GET /api/v1/graph/concepts/{concept_id}/timeline`

**响应 200**：

```json
{
  "concept": {"id": "cpt_9f3a2b1c", "name": "梯度下降"},
  "cross_semester": true,
  "timeline": [
    {
      "semester": {"id": "sem_001", "name": "2024-2025学年第一学期", "start_date": "2024-09-02"},
      "courses": [
        {
          "course": {"id": "crs_003", "name": "最优化方法"},
          "documents": [
            {
              "document": {"id": "doc_010", "title": "最优化方法讲义"},
              "occurrences": [
                {"chunk_id": "a1b2c3d4_00018_child", "page": 18, "section": "第2章 无约束优化", "quote": "梯度下降法是最基础的一阶迭代优化方法..."}
              ]
            }
          ]
        }
      ]
    },
    {
      "semester": {"id": "sem_003", "name": "2025-2026学年第一学期", "start_date": "2025-09-01"},
      "courses": [
        {
          "course": {"id": "crs_011", "name": "机器学习"},
          "documents": [
            {
              "document": {"id": "doc_025", "title": "机器学习课件_v2"},
              "occurrences": [
                {"chunk_id": "c4e8a1b2_00042_child", "page": 42, "section": "第5章 优化算法", "quote": "在训练神经网络时，我们通常使用梯度下降..."}
              ]
            }
          ]
        }
      ]
    }
  ],
  "total_occurrences": 10
}
```

---

#### 3.10.5 `GET /api/v1/graph/relations/{relation_id}`

**响应 200**：

```json
{
  "id": "rel_001",
  "source": {"id": "cpt_5a6b7c8d", "name": "反向传播", "type": "concept"},
  "target": {"id": "cpt_9f3a2b1c", "name": "梯度下降", "type": "concept"},
  "relation_type": "prerequisite_of",
  "confidence": 0.75,
  "judge_method": "llm",
  "cross_semester": true,
  "cross_course": true,
  "evidence": {
    "chunk_id": "b2c3d4e5_00031_child",
    "quote": "在理解反向传播之前，需要先掌握梯度下降的基本原理...",
    "document": {"id": "doc_012", "title": "深度学习导论"},
    "semester": {"id": "sem_003", "name": "2025-2026学年第一学期"},
    "course": {"id": "crs_012", "name": "深度学习"},
    "page": 31
  },
  "created_at": "2026-12-19T05:21:59Z"
}
```

**错误**：`404 RELATION_NOT_FOUND`

---

### 3.11 版本比较

#### 3.11.1 `GET /api/v1/documents/{document_id}/diff`

**查询参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `base_version_id` | string | ❌ | 倒数第二版 | 基线版本 |
| `target_version_id` | string | ❌ | 最新版 | 目标版本 |
| `max_changes` | int | ❌ | 50 | 最大差异条数 |
| `with_summary` | bool | ❌ | true | 是否生成 LLM 摘要 |

**响应 200**：

```json
{
  "document": {"id": "doc_001", "title": "数据结构课件"},
  "base_version": {"id": "ver_001", "version_no": 1, "created_at": "2026-09-01T08:00:00Z"},
  "target_version": {"id": "ver_003", "version_no": 3, "created_at": "2026-11-15T08:00:00Z"},
  "stats": {"added": 12, "removed": 3, "modified": 5},
  "changes": [
    {
      "type": "added",
      "section": "第7章 图",
      "page": 88,
      "quote": "7.4 最短路径：Dijkstra 算法的时间复杂度为 O(E log V)...",
      "base_quote": null,
      "similarity": null
    },
    {
      "type": "modified",
      "section": "第3章 树",
      "page": 25,
      "quote": "二叉树的高度在最坏情况下为 O(n)，平均为 O(log n)。",
      "base_quote": "二叉树的高度为节点数的对数。",
      "similarity": 0.62
    },
    {
      "type": "removed",
      "section": "第2章 线性表",
      "page": 15,
      "quote": "（已删除的旧示例）",
      "base_quote": "顺序表的插入操作平均需要移动 n/2 个元素。",
      "similarity": null
    }
  ],
  "summary": "第 3 版新增了第 7 章图算法内容，修正了二叉树高度的表述，删除了 3 处过时示例。",
  "summary_method": "llm",
  "truncated": false,
  "computed_at": "2026-12-19T05:21:59Z"
}
```

**错误**：
- `404 DOCUMENT_NOT_FOUND` / `VERSION_NOT_FOUND`
- `422 SINGLE_VERSION`（文档只有一个版本）

---

### 3.12 智能体执行轨迹

#### 3.12.1 `GET /api/v1/agent/runs/{run_id}`

**响应 200**：

```json
{
  "id": "run_01HQ0000000000000000001",
  "session_id": "ses_01HQ...",
  "user_message_id": "msg_01HQ...",
  "assistant_message_id": "msg_01HQ...",
  "intent": "trace",
  "status": "succeeded",
  "tool_call_count": 1,
  "retry_count": 0,
  "llm_call_count": 2,
  "total_tokens": 3120,
  "total_latency_ms": 8420,
  "degraded_reason": null,
  "created_at": "2026-12-19T05:21:59Z",
  "finished_at": "2026-12-19T05:22:07Z",
  "steps": [
    {
      "step_index": 0,
      "step_type": "node",
      "node_name": "analyze_intent",
      "node_label": "分析问题意图",
      "status": "succeeded",
      "latency_ms": 820,
      "summary": null
    },
    {
      "step_index": 1,
      "step_type": "llm",
      "node_name": "analyze_intent",
      "node_label": "识别意图",
      "status": "succeeded",
      "latency_ms": 820,
      "prompt_tokens": 420,
      "completion_tokens": 86,
      "summary": "意图: trace (0.88)"
    },
    {
      "step_index": 2,
      "step_type": "tool",
      "tool_name": "trace_knowledge",
      "tool_label": "跨学期脉络追踪",
      "input_json": {"concept_name": "梯度下降"},
      "output_summary": "找到 2 个学期、3 门课程的 10 次出现",
      "status": "succeeded",
      "latency_ms": 620,
      "summary": "找到 2 个学期、3 门课程的 10 次出现"
    },
    {
      "step_index": 3,
      "step_type": "node",
      "node_name": "check_evidence",
      "node_label": "检查证据充分性",
      "status": "succeeded",
      "latency_ms": 3,
      "summary": "证据充分 (score=0.041)"
    },
    {
      "step_index": 4,
      "step_type": "llm",
      "node_name": "generate_answer",
      "node_label": "生成答案",
      "status": "succeeded",
      "latency_ms": 6980,
      "prompt_tokens": 2100,
      "completion_tokens": 514,
      "summary": null
    },
    {
      "step_index": 5,
      "step_type": "node",
      "node_name": "finalize",
      "node_label": "完成",
      "status": "succeeded",
      "latency_ms": 2,
      "summary": null
    }
  ]
}
```

**安全约束**：`steps` 中**不包含**模型隐藏推理、完整 prompt、完整上下文。`input_json` 的 `query` 已截断至 200 字符。

**错误**：`404 RUN_NOT_FOUND`

---

## 4. SSE 事件协议

### 4.1 事件总表

| 事件名 | 触发时机 | 数据字段 | 前端处理 |
| --- | --- | --- | --- |
| `agent_start` | 智能体启动 | `run_id`, `session_id`, `user_message_id`, `degraded_mode` | 创建轨迹面板，显示"正在分析" |
| `plan_ready` | 规划完成 | `intent`, `confidence`, `plan[]` | 显示意图标签与计划步骤 |
| `tool_start` | 工具调用开始 | `step`, `tool`, `args_summary` | 轨迹卡片进入 loading |
| `tool_result` | 工具调用结束 | `step`, `tool`, `ok`, `summary`, `latency_ms`, `count` | 轨迹卡片显示结果 |
| `retrieval_result` | 检索完成 | `total`, `top_k`, `filters` | 显示"召回 N 条" |
| `citation` | 引用产生 | `citation_index`, `citation_id`, `document_title`, `semester_name`, `course_name`, `page`, `quote`, **`relevance`**（`high`/`medium`/`low`，由 `cosine_similarity` 分档，**不是百分比**） | 渲染引用卡片 + 相关度标签 |
| `graph_update` | 图谱需更新 | `highlight_ids[]`, `mode`（`highlight`/`replace`） | 右侧图谱高亮节点 |
| `answer_delta` | 答案增量 | `delta` | 追加到答案区（打字机效果） |
| `error` | 发生错误 | `code`, `message`, `recoverable` | 显示错误提示条 |
| `done` | 流结束 | `run_id`, `message_id`, `status`, `total_latency_ms`, `total_tokens`, `tool_call_count`, `degraded` | 停止 loading，更新会话 |

### 4.2 事件顺序约束

```mermaid
sequenceDiagram
    participant S as Server
    participant C as Client
    S->>C: agent_start
    S->>C: plan_ready
    loop 每个工具调用
        S->>C: tool_start
        S->>C: tool_result
        opt 检索类工具
            S->>C: retrieval_result
        end
    end
    opt 图谱相关
        S->>C: graph_update
    end
    loop 流式生成
        S->>C: answer_delta
        opt 遇到引用
            S->>C: citation
        end
    end
    opt 发生错误
        S->>C: error
    end
    S->>C: done
```

**保证**：
- `agent_start` 必为首个事件。
- `done` 必为最后一个事件（即使发生错误）。
- `error` 可在任意位置出现，出现后仍会发送 `done`。
- `citation` 的 `citation_index` 在单个流内唯一且递增。
- `answer_delta` 拼接后应等于最终 `assistant_message.content`。

### 4.3 前端解析实现（fetch + ReadableStream）

```typescript
async function streamChat(body: ChatRequest, handlers: SseHandlers, signal?: AbortSignal) {
  const res = await fetch('/api/v1/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) throw new ApiError(await res.json());
  if (!res.body) throw new Error('No stream body');

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE 以 \n\n 分隔事件
    let idx: number;
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      if (raw.startsWith(':')) continue;         // 心跳
      const eventMatch = raw.match(/^event:\s*(.+)$/m);
      const dataMatch = raw.match(/^data:\s*(.+)$/m);
      if (!eventMatch || !dataMatch) continue;
      const event = eventMatch[1].trim();
      const data = JSON.parse(dataMatch[1]);
      handlers[event]?.(data);
    }
  }
}
```

### 4.4 断线重连策略

| 场景 | 处理 |
| --- | --- |
| 网络中断 | 保留已接收内容，显示"连接中断" + 重试按钮 |
| 服务端超时 | 服务端发送 `error` + `done`，前端正常结束 |
| 用户主动取消 | `AbortController.abort()`，前端标记消息为"已取消" |
| 重连 | **不自动重连**（避免重复生成与重复计费）；用户手动重试 |

---

## 5. OpenAPI 契约与 Mock 数据

### 5.1 文件位置

| 文件 | 用途 |
| --- | --- |
| [`contracts/openapi.yaml`](../contracts/openapi.yaml) | OpenAPI 3.1 完整契约（机器可读） |
| [`contracts/mock/*.json`](../contracts/mock/) | 前端 Mock 数据 |
| [`contracts/mock/index.ts`](../contracts/mock/index.ts) | Mock 数据 TypeScript 导出 |

### 5.2 Mock 数据清单

| 文件 | 内容 |
| --- | --- |
| `health.json` | 健康检查（正常 + 降级） |
| `stats.json` | 统计概览 |
| `settings.json` | 配置状态（脱敏） |
| `semesters.json` | 3 个学期 |
| `courses.json` | 6 门课程 |
| `documents.json` | 8 个文档（含不同状态） |
| `document-detail.json` | 文档详情（含 3 个版本） |
| `upload-response.json` | 上传响应（新文档 + 重复） |
| `tasks.json` | 任务状态（各阶段） |
| `search-response.json` | 检索结果 |
| `chat-response.json` | 非流式问答完整响应 |
| `sse-events.json` | SSE 事件序列（用于前端 Mock 流式回放） |
| `sessions.json` | 会话列表 |
| `session-detail.json` | 会话详情（含消息与引用） |
| `citations.json` | 引用详情 |
| `graph.json` | 图谱（Cytoscape 格式） |
| `concept-timeline.json` | 概念时间线 |
| `diff.json` | 版本对比 |
| `agent-run.json` | 执行轨迹 |
| `errors.json` | 各类错误响应样例 |

### 5.3 Mock 使用方式

前端通过环境变量 `VITE_USE_MOCK=true` 切换：

```typescript
// frontend/src/api/client.ts
const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

export async function request<T>(config: AxiosRequestConfig): Promise<T> {
  if (USE_MOCK) return mockRequest<T>(config);
  const res = await axios.request<T>(config);
  return res.data;
}
```

**Mock 延迟模拟**：`mockRequest` 默认延迟 200~600 ms（随机），可通过 `VITE_MOCK_DELAY` 配置。

**Mock 流式**：`sse-events.json` 中的事件按 `delay_ms` 字段逐条回放，供前端调试 SSE 渲染。

### 5.4 契约一致性保障

| 措施 | 说明 |
| --- | --- |
| OpenAPI 为唯一真相源 | 后端用 FastAPI 自动生成，与手写 yaml 做 CI 比对（阶段三） |
| 前端类型生成 | 从 `openapi.yaml` 生成 TypeScript 类型（`openapi-typescript`，阶段三评估） |
| Mock 与契约同步 | Mock JSON 必须符合 `openapi.yaml` 的 schema；CI 用 `ajv` 校验 |
| 变更流程 | 见 10 §6（API 变更流程） |

> **本阶段状态**：`openapi.yaml` 与 Mock 为**手工编写**，尚未与后端实现比对（后端尚未开发）。

---

## 6. 接口设计决策记录

| 编号 | 决策 | 理由 |
| --- | --- | --- |
| API-01 | 路径版本 `/api/v1` | 便于未来破坏性变更 |
| API-02 | 列表统一 `{items, total, page, page_size, total_pages}` | 前端分页组件统一 |
| API-03 | 错误统一 `{error: {code, message, details, request_id}}` | 前端统一错误处理 |
| API-04 | 上传返回 201 + task，不等待解析完成 | 避免长请求超时 |
| API-05 | 重复文件返回 200 而非 409 | 语义上是"成功但无需处理"，前端更易处理 |
| API-06 | SSE 用 POST + fetch 而非 EventSource | EventSource 不支持 POST 与自定义 body |
| API-07 | `done` 事件必须发送（即使出错） | 前端需要明确的结束信号 |
| API-08 | 引用不提供"生成"接口，只提供"查询" | 引用只能由后端在问答中产生 |
| API-09 | 不提供修改 Key 的接口 | 安全设计（见 02 §9） |
| API-10 | 图谱返回 Cytoscape 格式而非通用图格式 | 减少前端转换，但耦合 Cytoscape；若换库需适配层 |
| API-11 | `PATCH` 用于部分更新，`PUT` 不使用 | 避免全量覆盖风险 |
| API-12 | 删除文档默认软删除 | 保护引用可追溯性 |

---

## 7. 待确认事项

| 编号 | 事项 | 影响 |
| --- | --- | --- |
| Q-01 | 是否需要 `/api/v1/search` 暴露给前端（而非仅内部） | 影响前端"资料搜索"功能 |
| Q-02 | 图谱接口是否需要在 `graph_update` 中返回完整子图（而非仅 highlight_ids） | 影响右侧图谱实时更新体验 |
| Q-03 | 是否需要批量上传接口 | 影响资料导入效率 |
| Q-04 | 是否需要导出会话为 Markdown/PDF | P2 功能 |
| Q-05 | DOCX 预览方案（当前仅支持 PDF 内嵌预览） | 影响引用定位体验 |

---

## 9. 多用户扩展预留（★ P1 启用，P0 不实现）

### 9.1 P0 阶段的 API 行为

| 项 | P0 行为 |
| --- | --- |
| 认证 | **无**。所有接口可匿名访问 |
| 用户上下文 | 所有路由挂载 `Depends(get_current_user)`，但该函数永远返回默认本地用户 |
| 请求头 | 不接受 `Authorization` 头；若客户端发送则忽略 |
| 响应体 | **不包含** `user_id` 字段（避免误导前端以为支持多用户） |
| 数据隔离 | 无。单用户场景不存在跨用户访问 |

> **重要**：P0 阶段**不提供** `/auth/*` 接口，**不返回** `user_id`，**不接受** token。前端也不实现登录页。预留的是"后端内部结构"，不是"对外契约"。

### 9.2 P1 阶段新增的接口（设计预留，本期不实现）

| # | Method | 路径 | 功能 | 说明 |
| --- | --- | --- | --- | --- |
| A1 | POST | `/api/v1/auth/register` | 注册 | `{username, password, display_name?}` → `{user}` |
| A2 | POST | `/api/v1/auth/login` | 登录 | `{username, password}` → `{access_token, token_type, expires_in, user}` |
| A3 | GET | `/api/v1/auth/me` | 当前用户 | 返回 `{id, username, display_name, created_at}` |
| A4 | POST | `/api/v1/auth/logout` | 登出 | 无状态 JWT 下为客户端删除 token；服务端仅记录日志 |
| A5 | PATCH | `/api/v1/auth/password` | 修改密码 | `{old_password, new_password}` |

**不实现的接口**（明确排除）：`/auth/refresh`（无 refresh token）、`/auth/forgot-password`、`/auth/send-code`、`/auth/oauth/*`。

### 9.3 P1 的鉴权约定

| 项 | 约定 |
| --- | --- |
| 认证头 | `Authorization: Bearer <jwt>` |
| Token 载荷 | `{sub: user_id, iat, exp}` |
| 有效期 | 24 h |
| 算法 | HS256，密钥来自 `JWT_SECRET` 环境变量 |
| 失败响应 | `401 UNAUTHORIZED`（未提供/无效/过期 token） |
| 越权响应 | **`404 NOT_FOUND`**（不返回 403，避免泄露资源存在性） |

**新增错误码**：

| HTTP | 错误码 | 说明 |
| --- | --- | --- |
| 401 | `UNAUTHORIZED` | 未认证（**已在 P0 错误码表中保留占位**） |
| 409 | `USERNAME_EXISTS` | 用户名已存在（P1 新增） |
| 401 | `INVALID_CREDENTIALS` | 用户名或密码错误（P1 新增） |

> P0 阶段 `UNAUTHORIZED` 仅在错误码表中占位，实际不会返回。

### 9.4 受影响的既有接口（P1 变更清单）

| 接口 | P1 变更 |
| --- | --- |
| 所有列表接口 | 增加服务端 `user_id` 过滤 |
| 所有详情接口 | 校验资源归属，越权返回 404 |
| `POST /search`、`POST /chat/stream` | 检索候选集与 Chroma `where` 增加 `user_id` |
| 图谱接口 | 概念、关系、occurrence 全部按 `user_id` 过滤 |
| `GET /citations/{id}` | 校验 `citations.user_id` |

**契约兼容性**：P1 变更**不改变**任何请求/响应结构，只改变授权行为。因此 P0 的 Mock 数据与前端类型**无需修改**，仅需在前端增加 token 注入与 401 处理。

---

## 10. 阶段七首轮实现补充（2026-12-22）

> 本节记录实际落地后的增量。机器可读真相源仍为 `docs/contracts/openapi.yaml`；
> 字段级实现清单与未决策项见队长交付的 `stage-07-ai-interface-contract.md`。

### 10.1 已实现的新路由（17 个 operation，14 条新路径）

| 方法 | 路径 | 状态 |
| --- | --- | --- |
| POST | `/api/v1/search` | 真实 Chroma 向量 / BM25 / RRF；默认仅当前 READY 子块 |
| POST | `/api/v1/chat` | 同步问答；真实持久化 session/message/run/steps/citations |
| POST | `/api/v1/chat/stream` | SSE；首事件 `agent_start`，末事件且唯一终态 `done` |
| GET / POST | `/api/v1/sessions` | 用户范围列表 / 创建 |
| GET / PATCH / DELETE | `/api/v1/sessions/{session_id}` | 详情 / 改名 / 删除，跨用户 404 |
| GET | `/api/v1/sessions/{session_id}/messages` | 用户范围分页消息，按真实顺序 |
| GET | `/api/v1/citations/{citation_id}` | 引用快照 + 当前有效性 / 文件可用性 |
| GET | `/api/v1/documents/{document_id}/citations` | 资料的历史引用，可 `valid_only` |
| GET | `/api/v1/agent/runs/{run_id}` | 公开 run/steps，跨用户 404 |
| GET | `/api/v1/graph` | overview/semester/course/document/concept，空图合法 |
| GET | `/api/v1/graph/concepts` | 用户内词典概念列表 |
| GET | `/api/v1/graph/concepts/{concept_id}` | 概念详情、真实出现与 related 邻接 |
| GET | `/api/v1/graph/concepts/{concept_id}/timeline` | 按学期排序的真实出现时间线 |
| GET | `/api/v1/graph/relations/{relation_id}` | 关系与真实证据；不伪造置信度 |

`/api/v1/auth/*` 与 `/api/v1/documents/{document_id}/diff` 仍为契约保留、未实现，
分别返回 404，不返回假数据。P0 身份仍来自服务端依赖，忽略客户端 `user_id`。

### 10.2 请求增量与兼容语义

- `SearchRequest` 保留原字段，增量增加可选 `mode`（`vector/bm25/hybrid`）、`rrf_k`（默认60、范围1–1000）、
  `include_history`、`version_ids`。显式 `mode` 覆盖旧 `use_hybrid`；实际模式值原样传给
  `retrieve(mode=...)`，`rrf_k` 同样原样传给 RRF 融合（默认取配置值60相同）。
  `doc_types` 在请求/Agent 工具入参都按 DocType 枚举严格校验。Agent 工具传入的
  semester/course/doc_type 过滤只能收窄服务端会话范围（交集）；与绑定范围无交集时返回
  空证据，不能因为过滤为空而忽略过滤扩大检索。
- `include_history=true` 必须同时给出显式 `version_ids`；旧版本还必须 READY、
  属于当前用户且资料未删除。当前版本未 READY 时不回退旧引用。
- `expand_semesters=true` 在本轮**未实现真实自动扩展**，无论是否同时给 `semester_ids`
  一律返回 400（`VALIDATION_ERROR`，消息明确“未实现”），不悄悄扩大范围；
  显式历史请用 `include_history=true + version_ids`。
- 搜索结果 `context` 是去重且受字符预算限制的父块上下文；`content` 是真实子块原文。
  `rrf_score`、`cosine_similarity`、`bm25_score` 都不是概率或答案可信度。

### 10.3 引用与 SSE 的实际字段

- `CitationSummary` 增加 `chunk_id/document_id/version_id/is_valid/file_available/
  semantic_support`。`relevance` 仅在存在真实 cosine_similarity 时按阈值映射，
  纯 BM25/图谱时间线/历史数据为 `null`，不再硬填 `medium`。
- `CitationDetail.document_title` 是不可变快照；`document/version/...` 可为 `null`。
  `semantic_support` 仍只能是 `not_checked`；`is_valid` 仅指来源可用，不代表语义支持。
- 引用 quote 来自当前归属 READY 子块，最多 500 字符；char offset 是**块内**切片
  `[0, len(quote))`，不是全文坐标或 PDF 矩形；PDF `page_no` 为真实 1-based 页码，
  其他格式为 `null`，章节见 `section_path`。
- SSE 事件（10 类）：`agent_start`、`plan_ready`、`tool_start`、`tool_result`、
  `retrieval_result`、`citation`、`graph_update`、`answer_delta`、`error`、`done`。
  `error` 实际为扁平 `{code,message,recoverable}`；随后必有且仅有一个 `done`。
  `plan_ready` 不再携带伪造的 `confidence`。不输出隐藏思维链或完整系统提示词。
- 第二轮：`plan_ready/tool_start/tool_result/retrieval_result/graph_update` 由执行节点
  通过 worker 队列**实时**发出，不是完整跑完后的重放；多工具时可有多次计划/工具事件。
  最终 `answer_delta` 仍是整答案通过引用/来源校验并持久化后的安全缓冲分块（24 字符），
  **不是**逐 token 实时模型流，也没有暂定未核验引用；DeepSeekClient 已提供受预算约束的
  SSE 解析入口 `stream_chat`，但因无法撤回已发非法引用，未将其直接暴露给 HTTP 客户端。
- 断线时流生成器关闭会置协作取消标志；下一次 LLM/工具调用前检查并停止，不再继续调用。
  已发出的同步 HTTP 无法硬取消，不承诺硬 kill；唯一终态仍为 `done`，除正常结束外
  `sse-events.json` 另有 error→done(failed) 示例。
- **第二轮真实验证后多调用修订**：真实模型会在单个 `tool_calls` 响应提出多个工具。实现
  现在完整校验所有 proposed calls（任一非法整体拒绝），按规范化参数去重，按剩余工具
  预算截取队列，逐工具发 `tool_start`/执行/结果；不新增并行执行线程。一个 `plan_ready`
  的 `plan` 可包含多个步骤；`evaluate_step` 在队列未空且预算足够时直接进入下一工具，
  不额外调用 LLM。同一次 planner 最多消耗剩余工具额度（总≤6），全部计入 TaskBudget。
- **第三轮 P1/P4/P5 收尾**：规划调用固定 `max_tokens=450` 且不再产出最终回答；规划响应
  只决定工具或结束，最终回答唯一由 `answer_node` 的 `agent_answer` 调用生成，使用
  `max_tokens=1500`（同一 TaskBudget 的 LLM 次数/工具次数/重试/90s 超时不变）。
  `agent_answer` 或（旧调用路径兼容）最终化遇到 `finish_reason=="length"` 一律失败
  `MODEL_OUTPUT_TRUNCATED`，不标 completed、不持久化引用。`answer_delta` 只发通过
  引用核验/持久化后的已定稿文本，仍是安全分块而不是 token 流。
- **第三轮工具失败诊断**：`tool_start` 后失败也发 `tool_result{ok:false, summary, latency_ms,
  count:0}`（同一 step 可关联），并在 `AgentStep.input_json` 增加稳定
  `error_code/error_category/error_class/reason_code`、`AgentStep.error_message` 为安全
  摘要。好的同批 queued 工具继续执行；只有全部工具失败且无证据才终态 failed
  `AGENT_TOOL_FAILED`，有其它工具有效证据时最终状态 degraded
  `tool_partial_failure`（AgentRun DB reason 映射 `tool_failed`）。不记录异常原文、
  原始私有资料、提示词、Key 或隐藏思维链。`AgentRun.plan_json.trust` 保留
  `error_code/error_message/tool_failures`。
- **P5 定位上下文**：planner 证据快照展示完整 `citation_id/chunk_id/document_id/version_id`
  （不截断）；`locate_source` 工具描述/schema 区分按来源标识定位与按内容 search/trace。
  `locate_source` 返回的 `file_url` 仅当 `is_valid && file_available`；失效快照/缺失文件
  不提供可访问原文件入口；非法/跨用户 citation 或未在当前轮 sources 的真实候选被拒绝。

### 10.4 图谱字段

- `related_to` 只表示真实共现相关，无向、`judge_method=rule`、`confidence=null`；
  不从相关或学期先后自动推出 `prerequisite_of`。显式人工 prerequisite 服务入口
  需要可定位证据，本轮未新增 HTTP 写入入口。
- `GraphEdgeData.confidence` nullable；`evidence` 可为空，但如存在必须基于真实块。
  节点 `importance/size` 是结构排序展示，不是可信度。
- 结构性边按真实方向：course→semester 为 `belongs_to_semester`，document→course 为
  `belongs_to_course`；`related_to.directed=false` 且 `confidence=null`。
- `Concept.normalized_name` 为兼容既有全局 UNIQUE 约束的**用户内命名空间键**，
  展示用 `name`；不修改表结构，不将其他用户的概念并入当前用户。
  建议后续授权微迁移为 `(user_id, normalized_name)` 与用户内 alias 唯一。

### 10.5 Mock 与前端同步状态（第三轮更新）

第三轮获授权后，仅把以下 7 个**共享 JSON** 精确同步到
`frontend/src/mock/data/` 对应副本（逐字节同内容，未改任何前端 TS/React 业务代码）：
`chat-response.json`、`citations.json`、`graph-concepts.json`、`graph.json`、
`session-detail.json`、`sse-events.json`、`stats.json`。
`scripts/check_mock_sync.py` 现报告 **17/17 一致，exit 0**。共享契约结构校验 7/7 通过；
第二轮后端运行时 JSON-Schema 测试直接校验真实 API/SSE 响应与上述 Mock 示例；
第三轮新增测试额外校验 `tool_result{ok:false}` 诊断字段、`MODEL_OUTPUT_TRUNCATED` 成败
与持久化/SSE 一致性。ESLint/tsc 在首次 Draft PR CI 通过；Vitest 的过时断言在 CI 首次
失败后经下方“一次定向修正”和再次 CI 处理（未改页面/业务组件）。

**第三轮首次 CI 后的定向修正**：首次 Draft PR 的 Backend CI 通过，Frontend CI 的
ESLint/tsc 通过但 Vitest 暴露了同步 Mock 的旧断言与语义问题。一次定向修复中修正：
`graph.json` 两条 `belongs_to_course` 由错误的 course→document 改为 document→course
（与后端 build_graph 一致，使其可被按根节点遍历到 8 条）；`sse-events.json`
`scenario_degraded` 改为真实的安全降级序列（无 error、唯一 done(degraded)），
`scenario_multi_tool` 改为真实两工具顺序事件（一个 plan 两项，tool_call_count=2）；
chat/citations/graph-concepts/session-detail/sse 的 chunk_id 统一为带完整 mock
version 的完整标识（不再用 8 字符截断占位）；同一轮仅修前端 **mock 适配逻辑**
`mockDatabase.ts` 对 nullable confidence 的过滤（null 不能因 min_confidence 被丢弃）
和两处过时测试断言；未改页面组件、业务路由、前端类型或其它成员 C 业务代码。
对应前端的定向与全量测试：**16 文件 / 144 tests 全通过**（见最终交付报告）。

### 10.6 真实统计字段

`GET /system/stats` 的 `storage.vector_count/vector_records` 是当前用户 Chroma 物理记录数
（不可读时 `null + vector_count_status=unavailable`）；`storage.searchable_chunk_count`
是 SQLite owned/current READY/未删/child 的可检索子块数；`today.llm_calls/recorded_llm_calls`
是 AgentRun 记录数（含失败/重试/离线替身，**不是付费数**），`today.actual_paid_calls=null`
且状态 `unavailable`（尚无可靠按用户付费账本，不伪造 0）。所有统计仍按用户过滤。

### 10.7 阶段八第一轮：显式历史可信范围（后端增量）

- `ChatRequest` 关闭兼容新增 `include_history: bool = false` 与 `version_ids: list[str] | None = null`；
  `/chat` 与 `/chat/stream` 共用同一 schema 和验证。默认 current-only 不变。
  `include_history=true` 必须提供非空真实 version ID；false 传非空 `version_ids` 返回
  `400 VALIDATION_ERROR`。重复 ID 保持首次出现顺序去重。该规则对 `/search` 同步收紧；
  原“false 时静默忽略 version_ids”的旧行为不再保留。
- 服务端逐项验证版本属于当前用户、未删除文档、READY、存在于请求的学期/课程/资料类型范围、
  子块和 published 向量索引完整。未知/跨用户/已删除统一返回 `404 VERSION_NOT_FOUND`
  （同一脱敏消息，不暴露他人资源存在性）；请求范围冲突/未就绪/索引无效返回
  `400 VALIDATION_ERROR`，`error.details.reason` 为 `version_out_of_scope`、
  `version_not_ready` 或 `version_index_invalid`。任一 ID 失败即拒绝整个范围，
  不回退当前版本、不扩大、不部分采用。验证在任何占位消息/run 持久化前完成。
- 验证后的范围只绑定到本次 `PreparedRun.scope` / `AgentServices` 与 AgentState，
  不是全局开关、不从旧 session 消息继承。`search_knowledge` 只把绑定的范围传给
  `retrieve`；`SearchInput` 仍 `extra=forbid`，模型传 `include_history/version_ids`
  即 `AGENT_TOOL_INVALID`。`trace_knowledge` 在显式历史范围下不使用未按版本建模的
  概念图谱，只执行同范围真实 retrieval 并返回 `history_mode=scoped_retrieval_only`、
  `graph_relations_available=false`、空 axes/relations；不构造历史前置关系。
  `locate_source` 的 citation/triple 必须落在本次版本范围；历史范围允许旧版 READY，
  current-only 拒绝旧版。真实 document/version/chunk 标识保留，
  `is_valid`、`file_available`、`semantic_support="not_checked"` 仍分开。
- 兼容回显：`ChatResponse.scope`（新响应必有，旧记录可 null）、`AgentRun.scope`
  （从 `plan_json.scope` 读取，旧 run 可 null）和 SSE `agent_start.scope`/
  `retrieval_result.scope`，结构均为 `HistoryScope{include_history: bool,
  version_ids: string[]}`；current-only 回显空数组。事件名、顺序、唯一 done 和
  done 的 `succeeded/failed/degraded` 语义不变。前到后范围由后端生成，不取模型自述。
  `retrieval_result.filters` 同步增加 `include_history/version_ids/scope`。
  `run.plan_json` 持久化同一范围；`ChatMessage` 无新列，通过 `agent_run_id`
  与同一 run 的范围/终态一致。C 侧需按可选字段兼容前端类型/展示，本轮不改 `frontend/`。
- 固定的内部实验适配器是 `app.experiments.fixed_rag.run_fixed_rag`（不新增 HTTP 路由）。
  其请求/结果、预算注入、错误与失败状态见仓库外
  `stage-08-leader-work/round-01/stage-08-leader-experiment-adapter-contract.md`。
  它复用同一 `retrieve`、`app.agent.answer_prompt` 的最终回答提示约束、统一
  `DeepSeekClient` 与引用校验，默认 ZeroBudget；不给预算/受控 client 时不发 HTTP。
  `temperature=0.0`、`max_tokens=1500`、thinking 关闭，成本字段为 `null`/
  `cost_status="unavailable"`，不把估算冒充可靠账单。

### 10.8 阶段八第二轮：范围回显、引用角色与实验适配增量

权威字段定义见 [openapi.yaml](../contracts/openapi.yaml)；完整独立交付稿在仓库外
`stage-08-leader-work/round-02/stage-08-round-02-shared-contract.md`。

- **范围字段统一为 `scope`**：`ChatResponse.scope`、`AgentRun.scope`、SSE
  `agent_start.scope`、`retrieval_result.scope` 沿用第一轮结构
  `HistoryScope{include_history, version_ids}`；本轮新增 **`done.scope`**。
  新 run 的正常/降级/失败及可获得 `prepared.scope` 的 worker 异常分支都返回后端
  验证后的范围；OpenAPI 为兼容旧服务 optional。`done.scope` 只证明可信范围，
  不代表 `done.status` 成功；断线不保证收到 done。显式历史请求的终态确认应以
  `done.scope` 为准，不能仅凭 `agent_start.scope` 或 `retrieval_result.scope`。
- **三层区分**：请求 `requested_scope` / `requested_filters`，后端验证的 `scope`，
  实际工具返回证据的 `retrieved_version_ids`。`AgentRun` 本轮新增
  `requested_scope`、`requested_filters`、`retrieved_version_ids`；新 run 非 null
  （无检索为空数组），旧 run 缺字段返回 null（不推断 current-only）。持久化到
  既有 `AgentRun.plan_json`，无新增 DB 列；刷新后由 assistant message 的
  `agent_run_id` 读取 `GET /agent/runs/{id}`。普通过滤器 `RequestFilters` 使用
  空数组表示无限定；不把 `scope` 当实际命中版本或 citations。
- SSE `retrieval_result` 本轮新增 `retrieved_version_ids: string[]`（该工具实际
  返回的 distinct 版本，按首次出现顺序；search/trace 为真实命中，locate 为空）。
  `retrieval_result.top_k` 为实际有效 top_k（实验限制后）；另附
  `requested_top_n` 辅助审计。
- **引用角色**：`CitationSummary.is_current`、`CitationDetail.version.is_current`、
  `DocumentCitationItem.version_id/is_current`（均 `boolean|null`）本轮新增；
  SSE `citation` 事件复用 `CitationSummary`，因此同样返回 `is_current`。
  `is_current` 是读取时与 `Document.current_version_id` 的实际关系：能够确认是/
  不是/无法确认（null），不按 version_no、include_history 或模型文本推断；与
  `is_valid`、`file_available`、`semantic_support` 独立。历史引用与文件 URL 仍
  精确绑定实际 cited document+version，不能借当前文件。
- **错误细节**：继续使用既有码（`VALIDATION_ERROR`、`VERSION_NOT_FOUND`、
  `DOCUMENT_NOT_FOUND`、`SESSION_NOT_FOUND`、`RUN_NOT_FOUND`、`CITATION_NOT_FOUND`、
  `FILE_MISSING` 等），历史 scope 错误的 `details` 稳定包含
  `field/reason/reason_code`；Pydantic 参数错误含 `field/reason/reason_code`。
  空白/首尾空白版本 ID 本轮为 400；重复 ID 仍去重；未知/跨用户/已删版本仍同一
  404 脱敏。`/search` 也保留 reason_code。流前错误为 HTTP JSON，流内错误为
  SSE `error{code,message,recoverable}` 后唯一 done failed；不得把 degraded 当
  HTTP 错误，不得把缺失 done 当成功。C 第一轮临时 `HISTORY_*`/`VERSION_DELETED`
  等码仍不是后端错误码。
- **Agent 实验限制**：`AgentServices.retrieval_top_n_limit` 仅由实验适配器设置，
  产品默认 None 不变；本轮 P0 设 10，search 与 trace 的真实 retrieval 路径均
  截到上限、不强制取满；`trace_concepts` 新增 optional `retrieval_top_n` 默认
  行为不变。实验适配器输出每次 requested/effective top_k 和范围。
- **真实实验 Adapter**：`app.experiments.stage08_adapter.LeaderStage08Adapter`
  （`synthetic_test_only=False`，`adapter_id=leader-stage08-real-v1`），由 B 注入
  `execute_formal_plan`。它不读取 `context.qrels_by_query`/expected 字段；exp1
  vector/bm25/hybrid 共用 `retrieve` Top10；exp2 真实 Fixed/Agent（相同 scope、
  共享最终回答模板、context 预算、0.0/1500）；exp3 plain/trace 共用真实 Hybrid
  Top10 base，trace 额外证据分栏且无生成模型；exp4 P1 不实现。完整输出字段/预算/
  运行时绑定见 round-02 共享契约和适配器报告。
- **Runtime binding**：新增只读 exporter `app.services.runtime_binding`
  （`stage08-runtime-state-v1`/`stage08-runtime-eval-provenance-v1`）。固定判定
  `stage07-delivery-6cb4287151de`、collection
  `xuemai_stage07_final_delivery_v6`、embedding qwen3-embedding:0.6b/1024；
  实际 runtime qrels 68 行/34 个有 qrel 的不同 query（40 queries 中 6 个 no_answer
  无 qrel）。**B 第一轮报告的旧 v5 `stage07-final-8e9f5654bfd4` 和 qrels“40 个不同
  query”是错误契约文字**，B 需按 frozen META/真实导出修正。当前 dirty 工程包
  `git_dirty=true`/`formal_experiment_ready=false`，只作工程验证；正式运行要求
  后续获准 clean commit 后重生成/核验，不改原冻结凭证。复用原索引，不重建。
- **共享 Mock**：本轮新增字段全部为 optional/兼容，既有 17 个被 `check_mock_sync.py`
  引用/比较的共享 Mock 保持原样有效，前端 17 个副本继续 17/17 字节同步；A 另新增
  `stage08-round-02-final-fields.example.json`（共享-only，非前端引用文件）补齐
  requested/scope/retrieved、done.scope、is_current 与 reason_code 权威示例。
  C 在统一集成时再决定是否将该示例纳入前端 fixtures 并复制副本；不修改已有 C 文件。

## 10.9 统一集成工程补充（2026-12-25）

- **受控本地模型替身入口**：产品 `chat` API 仍默认返回无付费客户端。为真实前后端联调，
  `chat_service.local_standin_client_if_authorized_else_none` 新增独立工程门禁：
  仅当 `XUEMAI_ALLOW_LOCAL_STANDIN=1`、未设置 paid/formal 授权变量、已配置（可为
  假值的）Key 且 `DEEPSEEK_BASE_URL` 为 plain-HTTP loopback 时，返回经过
  `SqliteBatchBudget` 的统一 `DeepSeekClient`。它不是付费授权；正式/生产行为、
  paid 门禁与已有 `paid_client_if_authorized_else_none` 保持。替换预算状态文件由
  `XUEMAI_LOCAL_STANDIN_BUDGET_DB` 隔离，调用上限默认 40、最大 200。
- **cost guard 请求大小硬门禁**：`Stage08CostGuard` 增加 `max_request_bytes`（默认
  `max_input_tokens_per_call - 1024`，20k 假设时为 18976 bytes）与
  `reserve(..., request_size_bytes=...)`。`DeepSeekClient.chat` 在 guard 预占与
  Task/Batch 预占之前，对包含 messages/tools/thinking 等实际出站字段的紧凑 UTF-8
  JSON 序列化字节数进行上限检查；超限抛 `BudgetExceededError`，不发 HTTP、不消费
  三层额度。该字节上限是保守请求大小约束，不等价 DeepSeek tokenizer 计数；服务端
  token 数/最终账单硬上限仍需正式付费前总协调确认。
- **真实 E2E**：`frontend/e2e/stage08-history-scope-real.spec.ts` 不再是跳过占位，
  使用真实 Vite、FastAPI、隔离 runtime、Ollama embedding 与 loopback HTTP 替身。
  输出是工程结果（模型名带 local-controlled-standin），不是真实 DeepSeek/正式实验。
- **新增会话 URL 同步竞态修复**：统一集成回归发现，快速流在 URL 同步 effect 前已结束时，
  ChatPage 会把同一 `activeSessionId` 误当重新打开并 `loadSession`，覆盖刚收到的
  `requested_scope/done.scope`，使历史提示退回 current-only。现仅在目标会话与
  activeSessionId 不同才加载；真正切换仍保留 `conversationEpoch/sessionLoadSeq` 代次
  校验。`tests/history-scope-ui.test.tsx` 复测通过，C 的 4 项会话隔离确定性回归
  及 chat-lifecycle 通过。

## 10.10 正式实验前安全收尾（2026-12-26 第一批）

- **Runner 子集选择**：`formal_runner` 计划新增 optional `selected_query_ids`
  （非空字符串数组或 null；缺失/显式 null 保持完整 split）。显式选择仅允许当前
  split 的真实 ID；空数组、重复、空白、未知、跨 split 类型错误均阻断且不回退全
  split。实验三先应用原 cross_semester 过滤，再与选中集合取交集（4题计划只跑
  q001）。规范顺序为冻结 queries.jsonl 的 dataset 顺序，输入顺序不具执行语义。
  该字段进入 normalized plan 与 plan_fingerprint、manifest、恢复身份；check/dry-run/
  summary/report 输出 selected_query_ids、expected_record_count、selection_mode。
  缺失字段的旧计划不新增字段、保留原 fingerprint；显式子集改变指纹，不能复用不同
  子集状态。结果摘要标注 explicit_subset，不冒充完整 split 实验。
- **隔离 runtime 恢复复用**：B `prepare_isolated_runtime` 在输出目录写入
  `.runtime-isolated-identity.json`（export SHA+runtime 文件初始清单）。恢复时
  同一 output/exports/清单可复用已使用目录；Chroma 子树允许正常运行时改写；
  runtime.sqlite3/storage 等非 Chroma 文件仍必须与初始 SHA 一致，marker 缺失或
  被篡改仍走严格原清单校验。原 runtime 不被写入。
- **G13 故障注入（工程）**：12 场景使用真实 Runner/Adapter/DeepSeekClient/SQLite
  batch budget+cost guard+IntentJournal+RunDirectoryLock+raw+loopback HTTP 替身；
  worker 通过进程内 hook/os._exit/真实 HTTP hang/并发进程注入，不改变生产恢复语义。
  F08 的 real-mode-only `allow_retry_missing_completed=False` 分支由生产
  `QueryIntentJournal.reconcile_with_records` 直接执行后，再由真实 Runner resume。
  结果全部为 `SYNTHETIC_TEST_ONLY` 工程证据，不是真实付费/正式结果。详细见仓库外
  `stage-08-integration-work/pre-formal-safety/reports/`。

## 10.11 正式实验前最终安全复核与增量交付（2026-12-26 第二批）

- **隔离 runtime 内容完整性**：最终导出新增 `vector_content_sha256_by_chunk_id`
  与 `vector_content_fingerprint_sha256`（实际存储向量的 little-endian float32 内容摘要），
  来源绑定守卫核对摘要键集与 export child chunk 一致、格式与聚合值。部分旧绑定无此字段
  仍按历史格式只读保留；本轮新正式绑定必须带此字段。
- 恢复复用 `.runtime-isolated-identity.json` 升级为 v2，除 export SHA/文件清单外保存
  初次隔离时实际向量内容摘要。恢复前真实打开隔离 SQLite/Chroma 并验证：collection
  名及 `hnsw:space=cosine`、实际数量=SQLite child 数=export 发布数、无缺失/额外 ID、
  各向量有限且维度一致、`user_id/document_id/version_id/chunk_id/parent_id/content_hash/
  indexing_status/vector_dim` 及课程/学期/资料类型等关键 metadata 与 SQLite+映射一致、
  实际向量内容摘要与 export/marker 一致；非 Chroma 文件仍比对原始 SHA。向量替换即使
  ID/metadata/数量/维度 不变也会失败关闭。
- **正式实验 Agent 未知结果策略**：`ProductionAgent` 新增可选
  `retry_on_unknown_http_outcome=True`（普通产品聊天保持历史最多一次瞬态重试）；
  `LeaderStage08Adapter` 构造正式实验 Agent 时显式设为 `False`。正式模式对超时、
  响应中断、非法/截断 JSON（`status_code is None`）以及可能已转发后才出现的
  网关 502/504（视为未知）不自动重试；仅显式 408/429 与非网关 5xx 仍可按
  原 TaskBudget `max_retries` 限制重试一次。每次重试仍独立经过 guard/batch/task 预留，
  批量上限 16 对所有真实 HTTP 发起（含允许的重试）硬约束；B 的 32 仅预检。
  所有相关 HTTP 探针均为 loopback `SYNTHETIC_TEST_ONLY`，不是真实 DeepSeek 质检。
- **正式来源指纹实算**：`verify_source_binding` 的 formal 路径（非 fixture/engineering）
  在已有 `provenance_mode_and_export_trust` 检查中额外核对 provenance/export 的
  `source_fingerprint_sha256` 一致，并按实际 tracked 文件内容重算 source fingerprint
  比对；篡改两处标记并同步重签 package manifest 仍会失败关闭。检查总数保持 13。

## 10.12 阶段九 R4：跨版本去重指标与人工确认先修（2026-12-31）

- `POST /api/v1/graph/prerequisites`：请求体
  `{source_concept_id, target_concept_id, evidence_chunk_id, confidence}`。
  `source` 是先修、`target` 是后继；`confidence` 必须在 [0.6, 1.0]。
  证据必须是同用户、当前 READY 版本的 child chunk，且 `concept_occurrences`
  同时包含两个概念。普通 `related_to` 不会被该接口或刷新自动升级为先修。
  重复同方向登记按判定方式/置信度保留更高者；反向冲突保留高置信方向，另一条
  降级为 `related_to`。响应 `outcome` 为 `created`/`updated`/`unchanged`/
  `reverse_conflict_kept_existing`/`reverse_conflict_replaced_existing`，
  返回 `relation`、`related_relation_id` 与 `message`。
- `ConceptDetail.occurrences` 返回当前 READY 版本中该概念的真实 child 证据定位
  （`chunk_id/page/section/quote`），供前端人工选择先修证据；它不是历史图谱。
- `GraphEdgeData.cycle` 仅可能出现在先修边：当前返回图中沿先修方向可从 target
  回到 source 时为 true，前端提示人工复核；关系仍按真实证据展示。
- 检索内部信息新增 `cross_version_dedup_degraded` 与
  `near_duplicate_policy.current_authority_diagnostics`，仅用于审计：current
  指针缺失、非 READY、非候选或歧义时不做跨版本去重，保留分版本去重结果。
  对客户端既有 Search 字段语义不变。

## 10.13 阶段九 R7：先修语义门禁、概念 quote 与显式历史检索（2026-12-31）

- `POST /api/v1/graph/prerequisites`（R7 契约变更，OpenAPI 同步）：请求体为
  `{source_concept_id, target_concept_id, evidence_chunk_id, human_confirmed: true, evidence_quote?}`；
  **不接受客户端 `confidence`**（未知字段返回 400）。`source` 是先修、`target` 是后继。
  服务端要求同用户、未删除、当前 READY 版本的真实 child chunk 的 occurrence 同时包含两概念；
  在 chunk 内按句定位同时含两概念的原句，执行否定/条件/建议/普通相关/方向等确定性必要条件，
  再调用注入的 `DependencyJudge` 返回结构化 `has_dependency/direction/confidence/evidence_sentence_index/evidence_quote/reason`。
  判定器只允许从服务端通过必要条件的候选句中选；输出严格校验，不做静默夹取。
  最终置信度由服务端计算 `llm_confidence × evidence_strength`（`evidence_strength = 0.6×min(1,不同依赖标记数/2)+0.4`；标记用 RapidFuzz 做包含核验并排除概念名中的词），
  `llm_confidence ≥ 0.6` 且 `final ≥ 0.6` 才入库。所有失败均不写先修行：
  语义/证据不通过返回 **400 VALIDATION_ERROR**；判定器未配置/未授权/超时/输出无效返回 **503 LLM_UNAVAILABLE**，
  `error.details` 带 `classification`（prerequisite/related_to/unsupported）、`reason_code`、真实 chunk/document/version/course/semester 定位；
  方向相反时 `reason_code=direction_mismatch` 并给出 `suggested_source_concept_id/suggested_target_concept_id`，不自动建反向边。
  成功响应除原 `outcome/relation/related_relation_id/message` 外新增 `assessment`（分类、方向、原句与字符偏移、标记、llm/证据/最终置信度、judge 实现/模型标签、prompt/rule 版本、来源定位）。
  新登记 prerequisite 的 `judge_method=llm`、`verification_status=semantic_verified`；R4 `manual` 未核实边不再进入当前图谱/概念详情/轨迹，只在 `GET /relations/{id}` 审计可见并标 `legacy_unverified`；同方向通过校验后原地升级（ID 保留）。重复/反向冲突规则保留，但仅对已验证方向处理。
  生产判定器默认由既有 `DeepSeekClient` + ZeroBudget 构造，未授权不会发 HTTP/读 Key；本轮测试为本地注入测试 judge，不代表真实模型验证。
- `ConceptOccurrence`（R7 增量）：新增 `quote_kind`（`sentence`/`section`/`chunk_prefix`）；`quote` 优先为含该概念的原句（≤500 字符），无正文命中时明确回退章节标题或 chunk 前缀，不再把整块前缀冒充概念级证据。OpenAPI 同步。
- 检索去重 `include_history` 语义（R7 D2，OpenAPI 既有参数说明补充）：普通检索只 current READY；仅 `include_history=true` 且多个 `version_ids` 时保留同文档跨版本 exact/near 请求版本证据（版本内仍去重）；`near_duplicate_policy` 增加 `explicit_history_multi_version` 与 `requested_history_version_count` 审计字段，`cross_version_dedup_degraded` 与 Top-K 回补保留。R4 的 `>95 current 优先` 策略已移除。FR-RAG-05/04 §3.7 与验收矩阵已同步；旧 F6/M18 记录不改。
- 本轮未修改任何付费门禁/预算默认值；未新增真实模型调用；未修改数据库表/列（无迁移）。

## 11. 相关文档

- [03 数据库设计](./03-database-design.md)（字段来源）
- [05 智能体设计](./05-agent-design.md)（SSE 与工具）
- [06 知识脉络设计](./06-knowledge-graph-design.md)（图谱格式）
- [08 前端设计](./08-frontend-design.md)（类型约定与调用关系）
- [openapi.yaml](../contracts/openapi.yaml)
