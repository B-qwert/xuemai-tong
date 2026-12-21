# 后端接口现状说明（给队员 C）

> 文档状态：阶段六新增（2026-12-20）
> 面向对象：队员 C（前端负责人）
> 契约唯一真相源：`docs/contracts/openapi.yaml`（本文档不改变任何公共契约）
> 基地址：`http://127.0.0.1:8000/api/v1`（默认仅监听 `127.0.0.1`）

---

## 1. 一句话结论

**可以联调的接口**：健康检查、系统统计、系统配置、学期 CRUD、课程 CRUD、
资料列表/上传/详情/更新/删除、版本列表/上传、文件下载（支持 Range）、文本块列表、
重新索引、任务查询、文档任务列表。

**还不能联调的接口**：检索、问答（SSE）、会话、引用、知识图谱、版本对比、认证。
这些**契约已定义**，但后端**未实现**——调用会返回 **404**（路径不存在），
不会返回伪造数据。请继续用 `docs/contracts/mock/` 下的 Mock 数据开发这些页面。

---

## 2. 已实现接口清单（16 条路径）

| 方法 | 路径 | 说明 | 状态码 |
| --- | --- | --- | --- |
| GET | `/health` | 健康检查 | 200 |
| GET | `/system/stats` | 统计概览 | 200 |
| GET | `/system/settings` | 配置状态（**脱敏**） | 200 |
| GET | `/semesters` | 学期列表 | 200 |
| POST | `/semesters` | 创建学期 | 201 |
| GET | `/semesters/{id}` | 学期详情 | 200 / 404 |
| PATCH | `/semesters/{id}` | 更新学期 | 200 / 400 / 404 / 409 |
| DELETE | `/semesters/{id}` | 删除学期 | 204 / 404 / 409 |
| GET | `/courses` | 课程列表 | 200 |
| POST | `/courses` | 创建课程 | 201 / 404 |
| GET | `/courses/{id}` | 课程详情 | 200 / 404 |
| PATCH | `/courses/{id}` | 更新课程 | 200 / 400 / 404 / 409 |
| DELETE | `/courses/{id}` | 删除课程 | 204 / 404 / 409 |
| GET | `/documents` | 资料列表 | 200 |
| POST | `/documents/upload` | 上传资料 | **201 / 200** / 400 / 404 / 413 / 415 |
| GET | `/documents/{id}` | 资料详情（含版本） | 200 / 404 |
| PATCH | `/documents/{id}` | 更新资料元数据 | 200 / 400 / 404 |
| DELETE | `/documents/{id}` | 删除资料 | 204 / 404 |
| GET | `/documents/{id}/versions` | 版本列表 | 200 / 404 |
| POST | `/documents/{id}/versions` | 上传新版本 | 201 / 404 / 409 / 413 / 415 |
| GET | `/documents/{id}/versions/{vid}/file` | 下载/预览 | 200 / **206** / 404 / **410** |
| GET | `/documents/{id}/chunks` | 文本块列表 | 200 / 400 / 404 |
| POST | `/documents/{id}/reindex` | 重新索引 | **202** / 404 / 409 |
| GET | `/documents/{id}/tasks` | 文档任务列表 | 200 / 404 |
| GET | `/tasks/{task_id}` | 任务详情 | 200 / 404 |

---

## 3. 前端必须注意的 8 个行为

### 3.1 上传有**两个**成功状态码

```
201 Created  → 新文件。响应 task 非空，需要轮询任务进度
200 OK       → 哈希重复（内容已存在）。duplicate=true，task=null，不要轮询
```

**前端判断依据**：看 `duplicate` 字段，不要只看 HTTP 状态码。
重复时给出提示"该文件已存在于文档库中"，并跳转到已有文档，**不要**新建上传进度条。

### 3.2 参数校验错误是 **400**，不是 422

后端统一把 FastAPI 的 422 转成 400，错误码 `VALIDATION_ERROR`。
**不要**按 422 写分支。

### 3.3 错误响应结构（唯一格式）

```json
{
  "error": {
    "code": "SEMESTER_NAME_EXISTS",
    "message": "该学期名称已存在",
    "details": { "name": "2024-2025学年第一学期" },
    "request_id": "req_01HQ..."
  }
}
```

- `code` 是**稳定**的机器可读标识，用它做分支判断，**不要**匹配 `message`。
- `request_id` 请在错误提示中展示（便于排查），同时它也在响应头 `X-Request-ID` 里。
- `details` 可能为 `null`。

### 3.4 分页信封是**扁平**的

```json
{ "items": [...], "total": 42, "page": 1, "page_size": 20, "total_pages": 3 }
```

**没有** `{ "data": { ... } }` 这一层。`page_size` 上限 **100**，超出返回 400。

### 3.5 文件下载支持 Range，必须用对

- `GET /documents/{id}/versions/{vid}/file` 返回 `Content-Disposition: inline`。
- 支持 `Range: bytes=0-1023`，命中返回 **206** 与 `Content-Range`。
- **PDF.js 直接用这个 URL**，不要在前端把整个文件读成 blob 再喂给 PDF.js。
- 数据库有记录但磁盘文件丢失时返回 **410 `FILE_MISSING`**——请提示"原始文件已丢失，
  引用仍可查看"，而不是当成普通错误。

### 3.6 删除是软删除

- `DELETE /documents/{id}` 默认软删除，返回 204。
- 列表默认不含已删除项；`?include_deleted=true` 才返回（`deleted_at` 非空）。
- 引用记录**不会**被删除——历史答案仍可查看原文片段。这是产品特性，不是 bug。

### 3.7 重新索引可能是 409

若该版本已有进行中的任务，`POST /documents/{id}/reindex` 返回 **409 `TASK_CONFLICT`**。
前端应提示"该资料正在处理中，请稍后再试"，**不要**自动重试。

### 3.8 请求追踪头

每个响应都带：

| 响应头 | 含义 |
| --- | --- |
| `X-Request-ID` | 请求 ID。前端可传 `X-Request-ID` 自定义（只允许字母数字与 `-_.`，≤64 字符），后端会沿用合法值 |
| `X-Process-Time-Ms` | 服务端处理耗时（毫秒） |

---

## 4. 关键字段说明

### 4.1 资料对象（`DocumentListItem`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | string | 文档 ID |
| `title` | string | 标题（默认取文件名去扩展名） |
| `doc_type` | enum | `slide` / `note` / `paper` / `exercise` / `other` |
| `course_id` | string | 所属课程 |
| `course_name` | string | 冗余，直接用于展示 |
| `semester_name` | string | 冗余，直接用于展示 |
| `status` | enum | 当前版本状态：`pending`/`parsing`/`chunking`/`embedding`/`ready`/`failed` |
| `version_count` | int | 版本数 |
| `chunk_count` | int | 文本块数（未解析时为 0） |
| `created_at` | string | UTC ISO，带 `Z` |
| `deleted_at` | string \| null | 软删除时间 |

### 4.2 任务对象（`TaskOut`）

| 字段 | 说明 |
| --- | --- |
| `id` | 任务 ID |
| `document_id` | 文档 ID（**由版本反查得出**，DB 表本身没有这一列） |
| `version_id` | 版本 ID |
| `type` | `ingest` / `reindex` / `concept_extract` / `graph_build` |
| `status` | `queued` / `running` / `succeeded` / `failed` / `canceled` |
| `stage` | `parse` / `clean` / `chunk` / `embed` / `persist` |
| `progress` | 0~100 |
| `error_code` / `error_message` | 失败时才有 |

**状态机**：`queued → running → succeeded | failed`；`queued/running → canceled`。终态不可回退。

### 4.3 时间格式

所有时间都是 **UTC ISO 8601 带 `Z`**，例如 `2026-12-20T05:49:38Z`。
前端展示时转成本地时区，**不要**把 `Z` 去掉再解析。

---

## 5. 尚不可用的接口（请继续用 Mock）

| 路径 | 状态 | 前端应对 |
| --- | --- | --- |
| `GET /search` | 未实现 | 用 `docs/contracts/mock/` |
| `POST /chat`、`GET /chat/stream` | 未实现 | 用 Mock；SSE 客户端可先写好 |
| `GET /sessions`、`/sessions/{id}`、`/sessions/{id}/messages` | 未实现 | 用 Mock |
| `GET /citations/{id}`、`POST /citations/{id}/verify` | 未实现 | 用 Mock |
| `GET /graph/*` | 未实现 | 用 Mock；Cytoscape 可先接静态数据 |
| `GET /documents/{id}/diff` | 未实现 | 用 Mock |
| `GET /documents/{id}/citations` | 未实现 | 用 Mock |
| `GET /agent/runs/{id}` | 未实现 | 用 Mock |
| `/auth/*` | **P0 不实现** | 不需要登录页 |

**重要**：这些接口现在调用会返回 **404**（路径不存在），不是 501、也不是空数据。
请用 `VITE_USE_MOCK=true` 开发这些页面，不要依赖后端占位响应。

---

## 6. 统计接口的真实语义（避免误解）

`GET /system/stats` 返回：

```json
{
  "semesters": 1, "courses": 2, "documents": 5, "document_versions": 6,
  "chunks": 0, "concepts": 0, "relations": 0,
  "sessions": 0, "messages": 0,
  "storage": { "documents_bytes": 1234567, "vector_count": 0 },
  "today": { "llm_calls": 0, "total_tokens": 0 }
}
```

| 字段 | 当前真实性 |
| --- | --- |
| `semesters`/`courses`/`documents`/`document_versions` | ✅ 真实计数（按用户过滤） |
| `storage.documents_bytes` | ✅ 真实（所有版本文件字节和） |
| `chunks` | ✅ 真实（但解析未实现，所以实际为 0） |
| `concepts`/`relations` | ✅ 真实（概念抽取未实现，所以为 0） |
| `storage.vector_count` | ⚠️ **恒为 0**（向量流水线未接入） |
| `today.llm_calls`/`total_tokens` | ⚠️ **恒为 0**（LLM 业务流未接入） |

前端展示时建议：对后两项加"待接入"标注，不要把它们当成"用户今天真的没调用"。

---

## 7. 配置接口的安全约定

`GET /system/settings` 返回的 `deepseek` 分组：

```json
{
  "configured": false,
  "key_masked": "",
  "base_url": "https://api.deepseek.com",
  "model": "deepseek-flash"
}
```

- **绝不**返回密钥明文。`key_masked` 只显示末 4 位（未配置时为空串）。
- 该接口**只读**，没有 `POST`/`PATCH`/`PUT`（返回 405）。
- 前端**不得**设计"在页面里填 API Key"的功能——Key 只从服务端环境变量读取。

---

## 8. CORS 与联调

- 后端默认监听 `127.0.0.1:8000`，**不接受**局域网访问。
- CORS 白名单在 `backend/.env` 的 `CORS_ORIGINS`（默认含 `http://localhost:5173`）。
- **CORS 不是认证**：它只约束浏览器跨源读取，不能替代身份认证，也不能阻止 curl 直接访问。
- 前端**绝不**持有任何 API Key，**绝不**直连 `api.deepseek.com`。

---

## 9. 联调建议顺序

1. `GET /health` → 确认后端活着（`status` 可能是 `degraded`，因为 Ollama/LLM 未配置，这是**正常**的）
2. `GET /semesters` → 确认数据库通
3. 建学期 → 建课程 → 上传资料 → 轮询任务
4. 资料列表 / 详情 / 删除
5. 文件下载 + PDF.js 预览（验证 Range）
6. 其余页面继续用 Mock

---

## 10. 遇到问题时的排查线索

| 现象 | 可能原因 |
| --- | --- |
| 返回 404 且 `code` 是 `*_NOT_FOUND` | 资源不存在**或**属于其他用户（P0 只有单用户，通常是不存在） |
| 返回 404 且响应体是 FastAPI 默认格式 | 该路径**未实现**（见 §5） |
| 上传返回 415 | 扩展名不在白名单，或**文件内容与扩展名不符**（有魔数校验） |
| 上传返回 413 | 超过 50 MB |
| 上传返回 400 `FILE_EMPTY` | 空文件 |
| 下载返回 410 | 数据库有记录但磁盘文件丢失 |
| 健康检查 `degraded` | Ollama / DeepSeek 未配置。**不影响**资料管理功能 |
| 统计 `chunks` 为 0 | 解析未实现（不是 bug） |

请在报问题时附上 `X-Request-ID`，后端日志可据此定位。
