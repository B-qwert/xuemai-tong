# 阶段六 · 队员 C 前端实际契约与后端兼容性只读核对

> 生成日期：2026-12-20
> 依据：当前 `frontend/src` 源码、当前 `frontend/src/mock/data` 副本、共享 `docs/contracts/mock`、`frontend/package.json`、`frontend/package-lock.json`、已安装依赖、以及队长本次提供的“当前真实后端能力”报告。
> 性质：只读核对与交接文档；**没有调用真实后端、没有重新运行测试/构建/E2E/截图**。文中的“已实现能力”是队长报告中的能力描述，不是本轮独立实测结论；Mock 模式通过的前端测试不代表正式前后端联调通过。

## 0. 结论摘要

- 当前分支 `feature/frontend-workspace`，HEAD `1a02b01a54da22e1674bbc824d57f57fd40551b8`，未修改业务源码、测试、Mock、公共契约、依赖或截图；本次只新增本交接文档。
- 前端共有 **38 个端点专用的请求函数**：37 个 REST 函数（`apiRequest` 封装，含非流式 `sendChat`）+ 1 个 SSE 函数 `streamChat`；另有通用 `apiRequest/request` 与 `versionFileUrl` URL 构造器。完整清单见 §1。
- 按队长报告，**资料库（LibraryPage）可优先立即开展真实接口联调**；Dashboard 除图谱预览外可先联调（`GET /graph` 当前会进入独立的 `graphError` 状态）。**DocumentDetailPage 当前会被尚未实现的 `/documents/{id}/citations` 阻塞**（除非先做 §16 的最小兼容调整）。**ChatPage、GraphPage 必须等待阶段七**（会话、流式问答、引用详情、AgentRun、图谱/概念/关系/时间线尚未完成）。
- 最需要先确认的契约口径：`Task` ↔ `TaskBrief`、`GET /documents/{id}` 是否带 `versions`、引用详情 `CitationDetail` 字段、SSE `page_no`/`done.degraded_reason`/fallback 状态、`semantic_support` 等阶段 5.5 字段。详见 §3、§6、§12、§16。
- **纠偏（本次只读核对发现）**：此前验收报告/旧 AI 记录把 Mock 高亮不匹配写成 `cpt_9f3a2b1c`、`doc_010`、`doc_025` 等，这是不准确的转述；实际 `sse-events.json` 中两个文档 ID 是完整的、与 `graph.json` 一致，**仅概念 ID 的 1 个（`cpt_9f3a2b1c` → 应为 `cpt_9f3a2b1c4d5e6f70`）不匹配**。详见 §10。
- `rel_e007` 的边方向与证据文本方向疑似相反（`反向传播 → 梯度下降`，但证据称理解反向传播前先掌握梯度下降）。前端按返回数据展示、不反转、不修正，需队长处理 Mock 或确认语义。详见 §11。

## 1. 全部已实现 REST 请求函数

### 1.1 统一客户端与约定

- `API_BASE_URL` 默认 `/api/v1`（`VITE_API_BASE_URL` 可覆盖，`src/config.ts:9`）。
- `http` 是 Axios 实例，`baseURL: API_BASE_URL`，默认超时 30 s（`src/api/client.ts:94-113`）。调用方传入的 URL 都是**相对 API 前缀**的路径（例如 `/semesters`，最终为 `/api/v1/semesters`）。
- 请求方法只允许 `GET | POST | PATCH | DELETE`（`RequestOptions`，没有 PUT）。
- 除 `uploadDocument` 的 FormData 外，`apiRequest` 对带请求体的 JSON 请求设置 `Content-Type: application/json`；FormData 不手写 Content-Type，由浏览器生成 multipart boundary。没有认证头，没有 API Key。
- `apiRequest` 的 `mode` 参数默认 `getApiMode()`；测试可显式传 `'real'` 验证真实分支。真实模式网络失败直接抛出 `ApiError`，不回落 Mock；Mock 分支动态导入 `src/mock/mockApi.ts`。

实际通用定义（`src/api/client.ts:18-25, 131-179`）：

```ts
export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  params?: Record<string, unknown>;
  data?: unknown;
  signal?: AbortSignal;
  timeout?: number;
  onUploadProgress?: (event: { loaded: number; total?: number }) => void;
}
export async function apiRequest<T>(
  options: RequestOptions & { url: string },
  mode: ApiMode = getApiMode(),
): Promise<T>;
export function request<T>(options: Omit<RequestOptions, 'method'> & { url: string }): Promise<T>; // 固定 GET
```

### 1.2 System（3 个）

| 函数签名（实际源码） | 方法与相对 URL | 请求字段 | 响应类型 |
| --- | --- | --- | --- |
| `fetchHealth(signal?: AbortSignal): Promise<HealthResponse>` | GET `/health` | 无 | `HealthResponse` |
| `fetchStats(signal?: AbortSignal): Promise<SystemStats>` | GET `/system/stats` | 无 | `SystemStats` |
| `fetchSettings(signal?: AbortSignal): Promise<SystemSettings>` | GET `/system/settings` | 无 | `SystemSettings` |

### 1.3 Semesters（5 个，`src/api/semesters.ts`）

| 函数签名 | 方法与 URL | 请求字段 | 响应类型 |
| --- | --- | --- | --- |
| `listSemesters(params: SemesterListParams = {}, signal?: AbortSignal)` | GET `/semesters` | query：`keyword?`, `page?`, `page_size?` | `Promise<Paginated<Semester>>` |
| `getSemester(id: string, signal?: AbortSignal)` | GET `/semesters/{id}` | path `id`（`encodeURIComponent`） | `Promise<Semester>` |
| `createSemester(payload: SemesterCreate, signal?: AbortSignal)` | POST `/semesters` | JSON `SemesterCreate`：`name,academic_year,term_no` 必填，`start_date?,end_date?,note?` | `Promise<Semester>` |
| `updateSemester(id: string, payload: SemesterUpdate, signal?: AbortSignal)` | PATCH `/semesters/{id}` | JSON `SemesterUpdate`：`name?,start_date?,end_date?,note?`（不允许改学年/学期序号） | `Promise<Semester>` |
| `deleteSemester(id: string, signal?: AbortSignal)` | DELETE `/semesters/{id}` | path `id` | `Promise<void>` |

### 1.4 Courses（5 个，`src/api/courses.ts`）

| 函数签名 | 方法与 URL | 请求字段 | 响应类型 |
| --- | --- | --- | --- |
| `listCourses(params: CourseListParams = {}, signal?: AbortSignal)` | GET `/courses` | query：`semester_id?`, `keyword?`, `page?`, `page_size?` | `Promise<Paginated<Course>>` |
| `getCourse(id: string, signal?: AbortSignal)` | GET `/courses/{id}` | path `id` | `Promise<Course>` |
| `createCourse(payload: CourseCreate, signal?: AbortSignal)` | POST `/courses` | JSON `CourseCreate`：`semester_id,name` 必填，`code?,teacher?,credit?,sort_order?,description?` | `Promise<Course>` |
| `updateCourse(id: string, payload: CourseUpdate, signal?: AbortSignal)` | PATCH `/courses/{id}` | JSON `CourseUpdate`：`name?,code?,teacher?,credit?,sort_order?,description?`（不含 `semester_id`） | `Promise<Course>` |
| `deleteCourse(id: string, signal?: AbortSignal)` | DELETE `/courses/{id}` | path `id` | `Promise<void>` |

### 1.5 Documents / Upload / Task（9 个请求函数 + 1 个 URL 函数，`src/api/documents.ts`、`src/api/tasks.ts`）

| 函数签名 | 方法与 URL | 请求字段 | 响应类型 |
| --- | --- | --- | --- |
| `listDocuments(params: DocumentQuery = {}, signal?: AbortSignal)` | GET `/documents` | query：`semester_id?,course_id?,doc_type?,status?,keyword?,include_deleted?,sort?,page?,page_size?` | `Promise<Paginated<DocumentListItem>>` |
| `getDocument(id: string, signal?: AbortSignal)` | GET `/documents/{id}` | path `id` | `Promise<DocumentDetail>` |
| `uploadDocument(file: File, meta: UploadMeta, onProgress?: (percent:number)=>void, signal?: AbortSignal)` | POST `/documents/upload` | multipart：`file`, `course_id` 必填；`title?`, `doc_type?`, `description?`；`timeout:120000`；`UploadMeta` 使用前端 camelCase `courseId`，发送时转成 `course_id` | `Promise<UploadResponse>` |
| `listDocumentVersions(documentId: string, params: {page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/documents/{documentId}/versions` | query 分页 | `Promise<Paginated<DocumentVersionSummary>>` |
| `listDocumentChunks(documentId: string, params: {version_id?:string;chunk_type?:'parent'\|'child';page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/documents/{documentId}/chunks` | query 可选 `version_id,chunk_type,page,page_size` | `Promise<Paginated<Chunk>>` |
| `listDocumentTasks(documentId: string, params: {page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/documents/{documentId}/tasks` | query 分页 | `Promise<Paginated<Task>>` |
| `listDocumentCitations(documentId: string, params: {valid_only?:boolean;page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/documents/{documentId}/citations` | query 可选 `valid_only`、分页 | `Promise<Paginated<DocumentCitationItem>>` |
| `reindexDocument(documentId: string, versionId?: string): Promise<ReindexResponse>` | POST `/documents/{documentId}/reindex` | JSON：`versionId ? {version_id} : {}` | `Promise<ReindexResponse>` |
| `deleteDocument(documentId: string): Promise<void>` | DELETE `/documents/{documentId}` | path `documentId` | `Promise<void>` |
| `getTask(taskId: string, signal?: AbortSignal): Promise<Task>`（`src/api/tasks.ts`） | GET `/tasks/{taskId}` | path `taskId` | `Promise<Task>` |
| **非请求函数** `versionFileUrl(documentId: string, versionId: string): string` | 返回 `${API_BASE_URL去掉尾斜杠}/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/file` | 无 | `string`（文件 URL，不是 Axios 调用） |

> `deleteDocument` 与 `listDocumentVersions` 当前 API 层已实现，但在页面/组件中没有调用点（见 §13）；`DocumentDetailPage` 使用 `getDocument` 返回的 `doc.versions`，不会主动调用版本列表接口。

### 1.6 Sessions / Citations / Agent / Chat REST（9 个）

| 函数签名 | 方法与 URL | 请求字段 | 响应类型 |
| --- | --- | --- | --- |
| `listSessions(params: {keyword?:string;page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/sessions` | query 可选 `keyword`、分页 | `Promise<Paginated<SessionSummary>>` |
| `createSession(title?: string, signal?: AbortSignal)` | POST `/sessions` | JSON：有非空 title 时 `{title}`，否则 `{}` | `Promise<SessionSummary>` |
| `getSession(id: string, options: {signal?:AbortSignal;messageLimit?:number}={})` | GET `/sessions/{id}` | query：`include_messages:true`、`message_limit: options.messageLimit ?? 200` | `Promise<SessionDetail>` |
| `renameSession(id: string, title: string)` | PATCH `/sessions/{id}` | JSON `{title}` | `Promise<SessionSummary>` |
| `deleteSession(id: string)` | DELETE `/sessions/{id}` | 无 | `Promise<void>` |
| `listSessionMessages(id: string, params: {order?:'asc'\|'desc';page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/sessions/{id}/messages` | query `order?,page?,page_size?` | `Promise<Paginated<ChatMessage>>` |
| `getCitation(citationId: string, signal?: AbortSignal)`（`src/api/citations.ts`） | GET `/citations/{citationId}` | path `citationId` | `Promise<CitationDetail>` |
| `getAgentRun(runId: string, signal?: AbortSignal)`（`src/api/agent.ts`） | GET `/agent/runs/{runId}` | path `runId` | `Promise<AgentRun>` |
| `sendChat(request: ChatRequest, signal?: AbortSignal): Promise<ChatResponse>`（`src/api/chat.ts`） | POST `/chat` | JSON `{...request, stream:false}`；`timeout:120000`；**当前 UI 未调用** | `Promise<ChatResponse>` |

### 1.7 Graph（5 个，`src/api/graph.ts`）

| 函数签名 | 方法与 URL | 请求字段 | 响应类型 |
| --- | --- | --- | --- |
| `getGraph(query: GraphQuery, signal?: AbortSignal)` | GET `/graph` | query `GraphQuery`：`root_type,root_id` 必填；`depth?,relation_types?: string（逗号分隔）,min_confidence?,max_nodes?,max_edges?,include_structural?` | `Promise<GraphResponse>` |
| `listConcepts(params: {keyword?:string;category?:string;semester_id?:string;page?:number;page_size?:number}={}, signal?: AbortSignal)` | GET `/graph/concepts` | query 可选字段 | `Promise<Paginated<Concept>>` |
| `getConcept(conceptId: string, signal?: AbortSignal)` | GET `/graph/concepts/{conceptId}` | path `conceptId` | `Promise<ConceptDetail>` |
| `getConceptTimeline(conceptId: string, signal?: AbortSignal)` | GET `/graph/concepts/{conceptId}/timeline` | path `conceptId` | `Promise<ConceptTimeline>` |
| `getRelation(relationId: string, signal?: AbortSignal)` | GET `/graph/relations/{relationId}` | path `relationId` | `Promise<RelationDetail>` |

### 1.8 统一错误处理（实际 `src/api/client.ts`）

```ts
export interface ApiError {
  code: string;
  message: string;
  status?: number;
  details?: Record<string, unknown> | null;
  request_id?: string;
}
```

- `toApiError` 识别 Axios 错误中的 `{error:{code,message,details?,request_id?}}`，保留 `status`；无信封时 `HTTP_{status}` / `HTTP_ERROR`；`ECONNABORTED|ETIMEDOUT` → `TIMEOUT`；`ERR_NETWORK` → `NETWORK_ERROR`；取消 → `ABORTED`；非 Axios 错误 `UNKNOWN`。
- REST 响应拦截器会 `console.error('[API] code: message')`（不打印响应体），再拒绝 Promise；组件/状态层将 `ApiError` 显示出来，**不会自动改用 Mock**。
- `apiRequest` 的真实路径只有 HTTP 2xx 正常返回 `response.data`；页面依赖后端真实的 400/404/409/410/413/415/500/503 等错误码文本与 `message`。

## 2. 实际 TypeScript 定义（公共 / 学期 / 课程 / 资料 / 版本 / 上传 / 任务 / 分页 / 错误 / 统计）

以下代码块由当前源码逐字嵌入（未重新按 OpenAPI 生成，未省略字段）：

### 2.1 `frontend/src/types/api.ts`

```ts
/** 通用 API 类型。字段命名与 docs/contracts/openapi.yaml 保持一致（snake_case）。 */

export type ISODate = string;
export type ISODateTime = string;

export interface PageMeta {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface Paginated<T> extends PageMeta {
  items: T[];
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown> | null;
    request_id?: string;
  };
}

/** 前端统一错误形状。由 Axios 错误、SSE HTTP 错误与 Mock 错误归一化得到。 */
export interface ApiError {
  code: string;
  message: string;
  status?: number;
  details?: Record<string, unknown> | null;
  request_id?: string;
}

/** mock：仓库样例数据内存模拟；real：经 Axios / Fetch 访问正式后端。 */
export type ApiMode = 'mock' | 'real';

export type SortDirection = 'asc' | 'desc';

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
```

### 2.2 `frontend/src/types/library.ts`

```ts
import type { ISODate, ISODateTime, Paginated } from '@/types/api';

export type TermNo = 1 | 2 | 3;
export type DocType = 'slide' | 'note' | 'paper' | 'exercise' | 'other';
export type DocumentStatus = 'pending' | 'parsing' | 'chunking' | 'embedding' | 'ready' | 'failed';
export type TaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled';
export type TaskType = 'ingest' | 'reindex' | 'concept_extract' | 'graph_build';
export type TaskStage = 'parse' | 'clean' | 'chunk' | 'embed' | 'persist';

export interface Semester {
  id: string;
  name: string;
  academic_year: string;
  term_no: TermNo;
  start_date: ISODate | null;
  end_date: ISODate | null;
  note: string | null;
  course_count: number;
  document_count: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface SemesterCreate {
  name: string;
  academic_year: string;
  term_no: TermNo;
  start_date?: ISODate;
  end_date?: ISODate;
  note?: string;
}

/** OpenAPI 的 SemesterUpdate 只允许修改名称、日期和备注；学年与学期序号不可改。 */
export type SemesterUpdate = Partial<Pick<Semester, 'name' | 'start_date' | 'end_date' | 'note'>>;

export interface Course {
  id: string;
  semester_id: string;
  semester_name?: string | null;
  name: string;
  code?: string | null;
  teacher?: string | null;
  credit?: number | null;
  sort_order: number;
  description?: string | null;
  document_count?: number;
  concept_count?: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface CourseCreate {
  semester_id: string;
  name: string;
  code?: string;
  teacher?: string;
  credit?: number;
  sort_order?: number;
  description?: string;
}

export type CourseUpdate = Partial<Omit<CourseCreate, 'semester_id'>>;

export interface DocumentVersionSummary {
  id: string;
  version_no: number;
  file_name: string;
  file_ext: 'pdf' | 'docx' | 'md' | 'txt';
  file_size: number;
  sha256?: string;
  status: DocumentStatus;
  page_count?: number | null;
  chunk_count: number;
  parent_chunk_count?: number;
  char_count?: number | null;
  parser_version?: string | null;
  error_message?: string | null;
  created_at: ISODateTime;
  ready_at?: ISODateTime | null;
}

export interface DocumentListItem {
  id: string;
  course_id: string;
  course_name?: string;
  semester_id?: string;
  semester_name?: string;
  title: string;
  doc_type: DocType;
  description?: string | null;
  version_count: number;
  current_version?: DocumentVersionSummary | null;
  deleted_at?: ISODateTime | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface DocumentDetail extends DocumentListItem {
  current_version_id?: string | null;
  versions?: DocumentVersionSummary[];
  concept_count?: number;
  citation_count?: number;
}

export interface Chunk {
  id: string;
  chunk_index: number;
  chunk_type: 'parent' | 'child';
  parent_id?: string | null;
  content: string;
  char_count: number;
  page_start?: number | null;
  page_end?: number | null;
  para_start?: number | null;
  para_end?: number | null;
  section_path?: string | null;
}

export interface TaskBrief {
  id: string;
  status: TaskStatus;
  stage?: TaskStage | null;
  progress: number;
}

export interface Task extends TaskBrief {
  version_id: string;
  document_id?: string;
  task_type: TaskType;
  attempt: number;
  error_code?: string | null;
  error_message?: string | null;
  meta?: Record<string, unknown> | null;
  created_at: ISODateTime;
  started_at?: ISODateTime | null;
  finished_at?: ISODateTime | null;
}

export interface UploadResponse {
  document: {
    id: string;
    title: string;
    course_id: string;
    doc_type: DocType;
    version_count: number;
  };
  version: DocumentVersionSummary;
  task: TaskBrief | null;
  duplicate: boolean;
  message?: string;
}

export interface ReindexResponse {
  task: TaskBrief;
  version_id: string;
}

export interface UploadMeta {
  courseId: string;
  title?: string;
  doc_type?: DocType;
  description?: string;
}

export interface DocumentQuery {
  semester_id?: string;
  course_id?: string;
  doc_type?: DocType;
  status?: DocumentStatus;
  keyword?: string;
  include_deleted?: boolean;
  sort?: string;
  page?: number;
  page_size?: number;
}

export interface DocumentCitationItem {
  citation_id: string;
  message_id: string;
  session_id: string;
  citation_index: number;
  quote: string;
  page_no?: number | null;
  is_valid: boolean;
  created_at?: ISODateTime;
}

export type Page<T> = Paginated<T>;
```

### 2.3 `frontend/src/types/system.ts`

```ts
import type { HealthResponse } from '@/types/health';

export interface SystemStats {
  semesters: number;
  courses: number;
  documents: number;
  document_versions: number;
  chunks: number;
  concepts: number;
  relations: number;
  sessions: number;
  messages: number;
  storage?: {
    documents_bytes?: number;
    vector_count?: number;
  };
  today?: {
    llm_calls?: number;
    total_tokens?: number;
  };
}

export interface SystemSettings {
  app_env?: 'development' | 'production';
  deepseek?: {
    configured?: boolean;
    key_masked?: string;
    base_url?: string;
    model?: string;
    timeout_seconds?: number;
    max_retries?: number;
  };
  embedding?: {
    model?: string;
    device?: 'cuda' | 'cpu';
    batch_size?: number;
    dim?: number;
  };
  retrieval?: {
    top_k_vector?: number;
    top_k_bm25?: number;
    top_n?: number;
    rrf_k?: number;
  };
  agent?: {
    max_tool_calls?: number;
    max_retries?: number;
    toolcall_mode?: 'auto' | 'native' | 'json' | 'rule';
  };
  limits?: {
    max_upload_mb?: number;
    daily_call_limit?: number;
  };
}

export type { HealthResponse };
```

### 2.4 `frontend/src/types/health.ts`

```ts
/**
 * 后端契约类型定义。
 *
 * 唯一真相源：docs/contracts/openapi.yaml
 * 本文件只包含**阶段四已实现**的接口类型（健康检查）。
 * 其余接口类型将在对应功能开发时按契约补充。
 */

/** 组件状态枚举（与契约 ComponentStatus.status 一致） */
export type ComponentState = 'ok' | 'degraded' | 'error';

/** 整体状态枚举（与契约 HealthResponse.status 一致） */
export type OverallState = 'ok' | 'degraded';

/** 单个组件状态基类 */
export interface ComponentStatus {
  status: ComponentState;
  latency_ms: number | null;
}

/** 数据库组件状态 */
export interface DatabaseStatus extends ComponentStatus {
  tables?: number | null;
  initialized?: boolean;
}

/** 向量库组件状态 */
export interface VectorStoreStatus extends ComponentStatus {
  count?: number | null;
}

/** 向量模型组件状态 */
export interface EmbeddingModelStatus extends ComponentStatus {
  device?: string | null;
  model?: string | null;
  /** 向量维度：未实测时为 null，禁止前端假设为 1024 */
  dim?: number | null;
  provider?: string | null;
}

/** LLM 组件状态 */
export interface LLMStatus extends ComponentStatus {
  configured: boolean;
  /** 错误描述，不含密钥 */
  error?: string | null;
}

/** 健康检查响应（对应 GET /api/v1/health） */
export interface HealthResponse {
  status: OverallState;
  version: string;
  timestamp: string;
  components: {
    database: DatabaseStatus;
    vector_store: VectorStoreStatus;
    embedding_model: EmbeddingModelStatus;
    llm: LLMStatus;
  };
}
```

## 3. 与队长后端约定的逐字段差异表

> “前端实际”列以当前 TypeScript 与消费它的 UI 为准；“队长约定”列为本次队长消息的文字，不等同于最终 OpenAPI 契约。判定“一致”只表示前端适配所需形态一致，**不表示本轮已联调**。

| # | 队长约定 | 前端实际实现 | 差异 / 注意事项 |
| --- | --- | --- | --- |
| 1 | 资料状态取 `current_version.status` | `DocumentListItem.current_version?: DocumentVersionSummary \| null`；`DocumentVersionSummary.status: DocumentStatus = 'pending'\|'parsing'\|'chunking'\|'embedding'\|'ready'\|'failed'`；列表/详情优先读 `doc.current_version?.status`；`DocumentQuery.status` 用于 GET `/documents?status=` | **方向一致**。`current_version` 在 TS 可选；资料列表缺版本时会回退显示 `pending`，对于真实后端应确保正常资料都有 `current_version`。详情页的 `current_status` 也回退 `pending`。Mock 任务推进复用同一字段。 |
| 2 | 文本块数量取 `current_version.chunk_count` | `DocumentVersionSummary.chunk_count: number`（必填）；资料卡片/详情/上传结果均读 `current_version.chunk_count` 或 `chunks.total`；`Chunk.char_count` 是单块字符数，不是资料块数 | **一致**。前端不用 `chunk_count` 推导任务进度；`chunks.total` 来自分页接口。 |
| 3 | 课程学分字段 `credit` | `Course.credit?: number \| null`；`CourseCreate.credit?: number`；`CourseUpdate` 继承可选 `credit`；表单用 `InputNumber(step=.5, precision=1)`，允许 0<credit≤20 校验；清空时不发送该字段（JSON 中 undefined 被省略） | **字段名一致**。如果真实后端语义允许 `credit=null` 清空，需队长确认；前端目前编辑清空不会发送 `credit:null`，会保留旧值（这是契约缺空值语义的限制，不是字段名不匹配）。 |
| 4 | 完整任务类型字段 `task_type` | `Task extends TaskBrief`，新增 `version_id,task_type: TaskType,attempt,error_code?,error_message?,meta?,created_at,started_at?,finished_at?`；`TaskBrief` 仅 `id,status,stage?,progress`；`TaskType = 'ingest'\|'reindex'\|'concept_extract'\|'graph_build'`；`TASK_TYPE_LABEL` 覆盖四种 | **一致**。`task_type` 只在完整 `Task` 上；`UploadModal` 对联合类型 `Task\|TaskBrief` 做 `'task_type' in task` 收窄，用 `fullTask?.error_code/error_message` 展示失败；任务列表/详情在完整 `Task` 上展示 `task_type` 中文标签。 |
| 5 | 上传任务可能返回精简 `TaskBrief` | `UploadResponse.task: TaskBrief \| null`；`ReindexResponse.task: TaskBrief`；`TaskProgress` 接受 `Task \| TaskBrief`；轮询 `getTask` 声明返回 `Task` | **适配一致**。上传响应 task 只保证 `id/status/stage?/progress`；成功后只使用 `task.id` 轮询，轮询响应按完整 Task 读取；若真实后端轮询失败响应缺 `task_type`，UploadModal 的 `fullTask` 会是 null 而不显示 `error_code/error_message` 的具体文本，仅有通用失败提示——建议按 §16 做安全字段读取。 |
| 6 | 统计资料数量字段 `documents` | `SystemStats.documents: number`；Dashboard 使用 `data.stats.documents` 显示“资料”；同对象还有 `semesters,courses,document_versions,chunks,concepts,relations,sessions,messages,storage?,today?` | **一致**。`stats.json` Mock 值为 187，与 `documents.json` 8 条不是同一集合（Mock 样例特性），真实联调应以 `/system/stats` 返回值为准，不能与列表长度硬比对。 |
| 7 | 重复上传 HTTP 200，`duplicate=true` | `UploadResponse.duplicate: boolean`；`UploadModal` 检查 `response.duplicate === true`，重复时展示“该文件已存在（模拟哈希去重）/查看已有资料”且不再轮询；Axios 对 200 正常返回 | **一致**。前端不读取/不计算真实 sha256，也不强制要求 HTTP 状态是 201/200 才成功；真正分支依据 `duplicate`。真实哈希去重必须由后端返回正确标志；Mock 仅以同名同大小模拟，不等同真实哈希。 |
| 8 | 新文件上传 HTTP 201 | `UploadResponse.duplicate=false` 预期 201、返回 `document/version/task`；UI 展示上传完成 → 处理中 → 任务终态；“上传完成”与“可检索”分开 | **一致**。若新文件返回 200 且 `duplicate=false`，前端仍会按新文件处理；若 201 的 `task` 为 null，则仅刷新列表不轮询（不会伪造可检索）。 |
| 9 | 参数校验失败 HTTP 400 | `toApiError` 解析统一错误信封，保留 status 并优先展示后端 `message`；表单弹窗保存失败在弹窗内 `Alert` 显示 `code · message`；资料库删除/创建错误显示内联或 message；不静默成功 | **一致**。前端不自行编造 400 错误码；若后端返回非信封 HTML/纯文本 400，则 `message` 退化为 Axios 原始错误。 |
| 10 | 文件丢失 HTTP 410 | PDF 预览 `classifyPdfError({status:410}) → 'file_missing'`，文案“数据库中存在记录，但原始文件已缺失（410）。”；REST 410 按统一 `ApiError` 展示 | **PDF.js 路径可分类 410**。普通 `GET /documents/{id}` 的 410 会走通用错误态。版本的“打开原文件”是非 PDF 的 `<a href target=_blank>` 浏览器直开，不拦截 410（会显示浏览器/后端响应，不会出现应用内提示）；真实非 PDF 文件丢失体验需确认。 |
| 11 | 软删除后下载 HTTP 404 | `classifyPdfError({status:404}) → 'not_found'`；统一错误码通用处理；但 `deleteDocument` API 目前没有页面调用，当前 UI 无删除资料按钮，无法从前端触发软删除；`CitationDetail.is_valid=false/file_available=false` 有引用失效快照态 | **部分适配**。如果在别处软删后打开资料路由：`GET /documents/{id}` 404 → `DocumentDetailPage`“资料不存在或已删除”；PDF 文件 404 可显示“未找到来源文件（404）”；但当前 UI 未接资料删除操作，需确认是否纳入阶段七；不能把本阶段描述为完成资料删除流程。 |
| 12 | PDF Range 请求 HTTP 206 | `PdfViewer` 调 `pdfjsLib.getDocument({url: absoluteUrl})`；没有自定义 Range 头、没有禁用 Range/禁用流式加载；同源相对 URL 由浏览器自动携带 Range；`vite.config.ts` 仅对 dev `server.proxy['/api']` 转发到 `VITE_PROXY_TARGET ?? http://127.0.0.1:8000` | **依赖后端/代理正确支持 Range；前端未自测真实 206**。`vite preview` 和任意静态服务器并不自带 `/api` 代理；联调时需使用 dev proxy 或真实同源反向代理，或配置完整 `VITE_API_BASE_URL`。PDF.js 的 200 整文件回退由库处理；前端单独识别的错误状态是 403/404/410 等，未显式判断 206。 |
| 13 | 重建索引 HTTP 202 | `reindexDocument` 返回 `Promise<ReindexResponse>`；调用不检查响应 HTTP 是否为 202（Axios 接受任何 2xx）；`ReindexResponse.task: TaskBrief`、`version_id`；UI 用 `result.task.id` 轮询；请求体空时发送 `{}`，有版本时 `{version_id}` | **一致**：202 会被 Axios 当成功响应；建议真实后端保持 202 + `ReindexResponse`。前端不会因为不是 201 而拒绝。 |
| 14 | 上传成功不代表解析成功，异步失败通过 task 状态/error_code 表达 | 上传响应完成只设置 `uploaded=true` 并显示“上传完成，开始后端处理”；随后独立轮询 `GET /tasks/{id}`；`TaskProgress` 展示 `task.progress/stage/status`；失败时 UploadModal 显示 `error_code/error_message` 与“重新索引（重试）”，资料详情任务页签显示失败原因；“可检索/模拟处理完成”只在 task.status === succeeded 或资料 current_version.status ready 时展示 | **一致**。UI 不会把 201 当解析成功；但任务失败提示的具体错误文本依赖 `Task` 的 `error_code/error_message` 字段（见 #4/#5）。没有接入真实解析器时，任务 `failed` 应在列表中/任务查询如实返回，不能返回成功。 |
| 15 | `current_version.chunk_count` / status 基于当前版本 | `DocumentDetailPage` 以 `doc.current_version_id` 或 `doc.current_version.id` 标当前版本；引用 `file_url` 为后端原始 URL；`listDocumentChunks` 传 `chunk_type:'child'` 不传 version_id，默认当前版本 | **字段一致**；版本列表 UI 使用 `doc.versions`，不会调用 `listDocumentVersions`。如果 `getDocument` 真实响应不携带 `versions` 数组，只显示当前版本（需要确认真实响应或后续接线）。 |

**此外与后端报告有关的前端状态**：

- `DocumentStatus` 只有 `pending/parsing/chunking/embedding/ready/failed`；`TaskStatus` 只有 `queued/running/succeeded/failed/canceled`。前端不把 task 进度直接写回文档状态，除了 Mock 适配器的模拟状态机；真实模式依赖刷新 `GET /documents/...`。
- 上传/轮询不使用 `Task.status` 以外的业务假设；`task_type` 用于中文标签，不用于控制流。
- `Task.stage` 与 `Task.progress` 都是可选/数值展示字段；真实后端若不提供精确 progress，界面会按 `task.progress` 原值显示，不自行生成百分比（`TaskProgress` 显示数字 + Progress；这是既有契约中 progress 为必填的假设，见 §16 待确认）。

## 4. 上传 multipart、重复上传、轮询、终止、失败重试与重建索引的实际逻辑

### 4.1 multipart 上传

实际代码：`src/api/documents.ts:32-57`、`src/components/library/UploadModal.tsx`、`src/utils/upload.ts`。

- `uploadDocument(file, meta, onProgress?, signal?)` 构造 `FormData`，只发送以下字段：

| 字段 | 实际来源 / 规则 |
| --- | --- |
| `file` | 用户选择的 `File`，必填 |
| `course_id` | `meta.courseId`（当前选中学期/课程/Empty 时由 `UploadModal` 阻止上传） |
| `title` | `meta.title.trim()` 非空才 append；UI 自动从文件名去扩展名，最长 200，提交前校验必填/≤200；`normalizeTitleFromFile` 截断 200 |
| `doc_type` | 有值时 append；`UploadMeta.doc_type?: 'slide'\|'note'\|'paper'\|'exercise'\|'other'`，UI 默认 `'other'`，可改 |
| `description` | `meta.description.trim()` 非空才 append；表单 `Input.TextArea maxLength=1000`，提交前 `trim()` |

- **没有** `as_new_version_of` 或类似字段；当前 UI 上传都是新文档 `POST /documents/upload`，没有调用新版本上传 `POST /documents/{id}/versions`（API 层也未封装该 POST）。
- 文件前端校验（仅体验，不能替代后端安全校验）：允许扩展名 `pdf/docx/md/txt`；不允许空文件（`size <= 0`）；大于 `maxUploadMb * 1024 * 1024` 拒绝。`maxUploadMb` 从 `fetchSettings()` 的 `limits.max_upload_mb` 读取，失败/缺省使用 50 MB。`accept=".pdf,.docx,.md,.txt"`。
- 上传超时 120000 ms（与普通 REST 30 s 不同）。`onUploadProgress` 只在 `total > 0` 时计算 `Math.min(100, Math.round(loaded / total * 100))`，没有可用的总字节数时显示“正在上传，尚未收到可用的字节进度”，不伪造百分比。上传请求一经发出，关闭/卸载 `UploadModal` 会 abort 控制器；`handleClose` 与 effect cleanup 都调用 `abortActive()`。上传响应完成后 UI 的“上传进度”为 100% 是请求已返回的状态，不是处理完成。
- UI 上传状态：`uploading`（按钮 loading）、`uploaded`（HTTP 响应到达）、`uploadedResponse`（UploadResponse）、`task`（TaskBrief 或后续 Task）、`polling`、`retrying`、`uploadError`（上传请求失败）、`taskError`（轮询任务失败）。**上传完成只代表请求已成功返回，不等于解析/索引成功**；成功/失败由后续任务状态与 `current_version.status` 呈现。

### 4.2 重复上传 / 新文件的实际判断

- 前端**不计算文件哈希，不发送客户端哈希，不按 HTTP 状态硬编码判断重复**。`UploadResponse.duplicate` 是唯一分支依据：

```ts
setUploadedResponse(response);
await onCompleted();
if (response.duplicate) return;          // 显示“该文件已存在（模拟哈希去重）”，不再轮询
if (response.task) {
  setTask(response.task);
  await pollTask(response.task.id, controller);
} else {
  await onCompleted();
}
```

- 按 OpenAPI/队长约定，重复上传应该 HTTP 200 + `duplicate=true` + `task=null`；前端 Axios 接受 200；若 201 新文件 `duplicate=false` + `task` 非空，则进入轮询。若后端把重复返回成 201 但 `duplicate=true`，前端仍会按重复态显示（不强制状态码）；反之若 200 但 `duplicate=false`，会按新文件处理。**联调验收应直接断言：200 / `duplicate=true`、201 / `duplicate=false`。**
- 重复时 UI：Alert 标题“该文件已存在（模拟哈希去重）”，描述使用 `response.message`（如有）及已有文档标题；按钮“查看已有资料”导航到 `/library/documents/{id}`。
- Mock 适配器去重逻辑：`MockDatabase.uploadDocument` 以 `file.name` + `file.size` 与现有未删除文档当前版本匹配来**模拟**哈希去重；不是内容哈希，也不代表后端正式算法。Mock 新上传任务由内存状态机推进；真实模式无任何本地回退。

### 4.3 任务轮询间隔与终止条件

- 全局 `TASK_POLL_INTERVAL = 2_000` ms（`src/config.ts:39`）。真实模式固定使用 2 s；只有 Vitest 的 `tests/upload.test.tsx` 通过 `vi.mock('@/config', ...TASK_POLL_INTERVAL: 5...)` 缩短测试时间。
- **UploadModal 内部轮询**（`pollTask`，`UploadModal.tsx:148-183`）：
  - 进入时 `polling=true`；每次先 `wait(2000, signal)`，再 `getTask(taskId, signal)`；用当前上传的同一个 `AbortController.signal`。
  - 终止/成功：`next.status === 'succeeded' || 'failed' || 'canceled'` → `polling=false`，`await onCompleted()` 刷新资料列表，return。任何终态都不会被 UI 当成可检索（成功态仅 `succeeded` 显示成功提示；失败态显示错误；取消态显示取消提示）。
  - 最大循环：`for (let attempt = 0; attempt < 150; attempt += 1)`，每次间隔 2 s，因此最长 **150 次 GET / 约 300 秒（5 分钟）**；循环耗尽且未 abort → `POLL_TIMEOUT`（“任务在 5 分钟内仍未完成，请稍后在资料详情中查看最新状态。”）。
  - 请求异常/网络错误：捕获后 `polling=false`、`taskError=toApiError(error)`；**不会自动再次轮询**，需用户点击“重试查询”。
  - Abort：`signal.aborted` / `isAbortedError` 直接返回；关闭/切换课程 effect cleanup abort；不更新已卸载组件的后续数据（有 signal 检查）。
- **`useTaskPolling` hook**（`src/hooks/useTaskPolling.ts`，用于 LibraryPage 的 TaskWatcher 和 DocumentDetailPage）：`interval = options.intervalMs ?? 2000`，`maxAttempts = 150`，`timer=setTimeout(tick, interval)`，每个 tick GET `/tasks/{id}`，`succeeded|failed|canceled` → `onSettled(task)` 并停止；达到 150 次仍未终态 → `onError({code:'POLL_TIMEOUT',...})` 并停止；GET 抛错且非 abort → `onError(error)` 并停止（不自动重试）；卸载/`taskId`/`interval`/`maxAttempts`/`retryToken` 变化 → `controller.abort()` + `clearTimeout`。`retryToken` 允许同一个 taskId 由用户点击后重启；DocumentDetailPage 的“刷新并重试”会递增它。
- **资料列表静默刷新**（`LibraryPage.tsx:151-160`）：当前选中课程下存在 `isProcessingStatus(current_version.status)`（pending/parsing/chunking/embedding）的文档时，每 **5 s** `fetchDocuments(selectedCourseId,{silent:true})`；离开/全部 ready 或 failed 后停止。它是列表刷新，不直接推进真实后端任务。
- **DocumentDetailPage 轮询**（`DocumentDetailPage.tsx:139-180`）：
  - `activeTask = tasks.find(status === 'queued' || 'running') ?? null`；`pollingTaskId = watchedTaskId ?? activeTask?.id ?? null`；`useTaskPolling(pollingTaskId,{retryToken,...})` 2 s 间隔、150 次上限。
  - `onSettled` 清 `pollError`、清 watchedTaskId（如匹配）、`reloadTick` 增加以重取详情、任务、引用、分块。
  - `onError` 设置 `pollError` 并显示错误 Alert；用户“刷新并重试”同时 `setPollError(null)`、`setPollRetryToken(v+1)`、`setReloadTick(v+1)`。
  - 文档仍为 `pending/parsing/chunking/embedding`、无 activeTask 且无 pollingTaskId 时，每 5 s 重新加载详情/任务（`processingWithoutTask` 的 `setInterval(...,5000)`）；这是无任务记录时的状态刷新兜底。

### 4.4 失败重试 / 重新索引的实际入口

| 位置 | 触发条件 | 实际调用 | 行为 |
| --- | --- | --- | --- |
| UploadModal `retryFailedTask` | `taskError` 存在且 `(!task || task.status !== 'failed')`（轮询失败/超时） | 不调用 reindex；`pollTask(task?.id ?? response.task?.id ?? '', new Controller)` | 继续查询**同一个任务**，不创建重复 reindex 任务 |
| UploadModal `retryFailedTask` | 任务 `status==='failed'` | `reindexDocument(response.document.id, response.version.id)` | POST `/documents/{document.id}/reindex` with `{version_id: response.version.id}`；将新 `result.task` 设为 TaskBrief 并重新 2 s 轮询（新的控制器）；成功后刷新列表 |
| UploadModal `taskCanceled` | 任务 `status==='canceled'` | **无直接重试按钮** | 显示“处理任务已取消，资料尚未完成索引，可稍后重新索引”；需关闭后从资料详情/列表重试（或后端支持再次 reindex） |
| LibraryPage 资料卡片“重试索引” | `current_version.status === 'failed'` | `reindexDocument(doc.id)`（不传 versionId，后端 default 当前版本） | 返回 task.id 加入 `watchedTasks`；`TaskWatcher` 2 s 轮询；成功/失败/取消消息 + `refreshAll()`；`handleTaskError` 移除监听并 message.error，再 `refreshAll()` |
| DocumentDetailPage 页头“重新索引” | 有当前版本即可（不要求 failed） | `reindexDocument(documentId, doc?.current_version?.id)` | 成功显示“已提交重新索引任务，正在等待后端处理”，记录 task.id，reload；失败 message.error；失败时 `reindexing` 复位 |
| DocumentDetailPage 任务失败 Alert 的“重试索引” | 任务 `status==='failed'` | 同上（`handleReindex`） | 同上；失败/取消 Alert 中展示后端 `error_code/error_message`（如果存在） |

- `ReindexResponse` 的 `task` 按 `TaskBrief` 处理（`id/status/stage?/progress`）；轮询再读完整 `Task`；UI 不根据 `result.task.status` 自己改成 ready，而是等轮询结果并刷新。
- 没有在真实模式中让前端直接触发“解析完成”；没有隐藏的重试回退到 Mock。

## 5. SSE 请求、事件全集、done、降级、取消与错误处理

### 5.1 请求签名与真实/Mock 路径

```ts
export async function streamChat(
  request: ChatRequest,
  onEvent: (event: TypedSseEvent) => void,
  signal?: AbortSignal,
): Promise<void>;
```

- 真实模式 URL：`${API_BASE_URL.replace(/\/$/, '')}/chat/stream`；`fetch` POST；body `JSON.stringify({...request, stream: true})`；请求头 `Accept: text/event-stream`、`Content-Type: application/json`（由 `streamSse` 合并）；没有自定义认证头。
- 请求 `ChatRequest`：`session_id?: string|null`, `question: string`, `semester_ids?: string[]|null`, `course_ids?: string[]|null`, `doc_types?: DocType[]|null`, `stream?: boolean`（前端强制覆盖 `stream:true`）。当前 chatStore 在真实模式发送前会用 `createSession` 先建会话，再传 `session_id`；新会话的 `question` 截前 30 字作为 `createSession` 标题。
- Mock 模式：`createMockChatStream({...request,stream:true}, signal)` 回放 `sse-events.json` 剧本，经同一个 `consumeSseStream` 解析；不访问网络。Mock 剧本用固定回答，不随问题实时检索；仅用于交互演示。
- 真实 `/chat/stream` 按队长报告尚未实现，ChatPage 目前不能正式联调；本轮没有向真实后端发起任何请求。

### 5.2 事件全集（`SseEventMap` 的实际字段）

| 事件 | `data` 字段（实际 TS） |
| --- | --- |
| `agent_start` | `run_id: string; session_id: string; user_message_id: string; degraded_mode: boolean` |
| `plan_ready` | `intent: AgentIntent; confidence: number; plan: PlanItem[]`，`PlanItem={step:number;tool:string;args_summary:string}` |
| `tool_start` | `step: number; tool: string; args_summary: string` |
| `tool_result` | `step: number; tool: string; ok: boolean; summary: string; latency_ms: number; count?: number` |
| `retrieval_result` | `RetrievalInfo={total:number;top_k:number;filters:Record<string,unknown>}` |
| `citation` | `CitationSummary`（见 §6） |
| `graph_update` | `highlight_ids: string[]; mode: 'highlight' \| 'replace'` |
| `answer_delta` | `delta: string` |
| `error` | `code: string; message: string; recoverable: boolean` |
| `done` | `run_id: string; message_id: string; status: 'succeeded'\|'failed'\|'degraded'\|CitationOutcome; total_latency_ms: number; total_tokens: number; tool_call_count: number; degraded: boolean; degraded_reason?: string \| null;` **并交叉** `AnswerTrustFields`（`citation_status?`, `evidence_supported?`, `semantic_support?`, `invalid_citations?`，均可选） |

`CitationOutcome` = `fallback_mixed_citations | fallback_invalid_citations | fallback_uncited_answer | fallback_no_evidence`（当前只在 TS 类型及 Mock SSE 的降级识别中出现；真实后端尚未实现）。

### 5.3 流解析与终止的实际行为

- `streamSse`：`fetch` 失败 → `SSE_NETWORK_ERROR`（取消时为 `ABORTED`）；HTTP 非 2xx → 尝试读取文本并解析 `{error:{code,message,details,request_id}}`，否则 `HTTP_{status}`；`Content-Type` 不是 `text/event-stream` → `SSE_PROTOCOL_ERROR`；缺少 body → `SSE_PROTOCOL_ERROR`。
- `consumeSseStream`：`TextDecoder` 增量 `decode(value,{stream:true})`；读结束补 `decode()`；解析器处理 `\r\n\r\n`/`\n\n`/`\r\r` 空行，多行 `data:` 以 `\n` 合并，忽略 `:` 开头注释心跳；未完整事件留缓冲区；`finish()` 处理尾包；读取异常非 abort → `SSE_NETWORK_ERROR`（“已保留已接收内容，请重试”）；取消/AbortError → `ABORTED`；`finally` 移除 abort 监听并 releaseLock。
- `streamChat`：
  - 未知事件名：`decodeChatSseMessage` 返回 `null`，忽略（向前兼容）。
  - 已知事件 JSON 不是对象 → `SSE_PROTOCOL_ERROR`。
  - 第一个**已知**事件不是 `agent_start` → `SSE_PROTOCOL_ERROR`。
  - 收到 `done` 之后的后续事件被忽略（`if (doneSeen) return`；但底层读取器继续读到流结束）。
  - 流结束（含正常 EOF）但没收到 `done` → `SSE_PROTOCOL_ERROR`（“回答可能不完整”）。
  - 不检查 `agent_start`/`done` 的完整字段 shape 或 `message_id` 唯一性；类型转换是编译期断言，运行时只做 `JSON.parse` + 对象判断；这是一项真实边界，联调阶段需以契约保证或补运行时校验。
- **`error` 事件不直接终止流**：`chatStore` 的 `case 'error'` 只存 `streamError={code,message,recoverable}`；继续等后续事件与 `done`。`done` 到达后：

```ts
function messageStatusFromDone(status: string): MessageStatus {
  if (status === 'succeeded') return 'completed';
  if (status === 'failed') return 'failed';
  return 'degraded';       // 'degraded' 及任何 fallback_*（或未知状态）均按降级
}
```

  - `done.status==='succeeded'` → `ChatMessage.status='completed'`、`streamStatus='completed'`；
  - `done.status==='failed'` → `ChatMessage.status='failed'`、`streamStatus='error'`；若此前无 error 事件则补 `CHAT_FAILED` 通用错误；
  - 其它字符串（`degraded` 或 `fallback_*`）→ `ChatMessage.status='degraded'`、`streamStatus='degraded'`；`degradedReason` 先查 `DEGRADED_REASON_LABEL[data.degraded_reason]`（已知 `llm_timeout,llm_unavailable,no_api_key,budget_exceeded` 有中文），否则用原始 `degraded_reason`，再否则用最后 `streamError.message` 或通用“后端返回安全降级结果…”。
  - `done` 的 `run_id` 覆盖当前 trace 的 id；更新 tool_call_count、tokens、total_latency_ms、degraded_reason、finished_at；消息 id 改为 `done.message_id`，内容为已累积的 `answer_delta` 文本，附 citations 与可信字段。
  - 到达 `done` 后未收到流关闭前 `streaming` 仍为 true，`sendMessage` 的 `finally` 才设置 `streaming=false` 并静默刷新会话列表；期间 ChatInput 仍显示“停止生成”。若 streamChat 返回后没有 done，它已经先抛出 `SSE_PROTOCOL_ERROR`。
  - 若 `streamChat` 抛异常（网络/协议/HTTP/取消）：`chatStore.sendMessage` 的 catch 将仍在 streaming 的助手消息改 `failed`，`streamStatus = aborted ? 'idle' : 'error'`；停止态 `stopped=true`、`streamError=null`；其它错误保留 `streamError`；trace 标记 failed；`finally` 清 streaming/activeAssistantId（仅当前请求序号）。
- **取消**：
  - `stopStreaming()` 仅调用本地 `AbortController.abort()`，同时 `++streamSeq` 使旧回调/旧 Promise 失效；立刻把 `streaming=false`、`streamStatus='idle'`、`stopped=true`、`activeAssistantId=null`，将正在 streaming 的助手消息改 `failed`，trace 标 failed。
  - 注释与 UI 明确“只终止本地接收，不代表后端已停止生成或撤销已保存的消息”；不会自动重试或重连。
  - `sendMessage` 在 `streaming` 时直接 return（防重复提交）；用递增 `streamSeq` 防旧请求覆盖新会话；`stopStreaming`/reset/loading 会话等也会使序号失效。
  - `retryLast`：`streaming` 时不动；取 `lastQuestion` 与 `lastFilters`（包括学期/课程范围）；若最后一条是非 completed 助手消息则移除；保留已有用户消息，重新 `sendMessage(question,lastFilters,{appendUser:!hasUserMessage})`。它重新发 HTTP SSE，不是断点续传。
- **Mock SSE 剧本**：`sse-events.json` 有 `events`（trace/两引用）、`scenario_degraded`（error→citation→delta→degraded done）、`scenario_multi_tool`（含 P1 `analyze_application`）；Mock 选择规则：问题包含“降级”或 `LLM` → degraded，包含 `Dijkstra` 或“课设” → multi_tool，其余 → trace。Mock 把事件补齐为新 run/message/session id，切片送入同一个流解析器；完成后写入内存会话与 run。界面始终标注“Mock 固定剧本回放/模拟数据”。
- `sendChat` 非流式 REST 函数也按 `ChatResponse` 类型定义（§6），但当前没有页面调用；`/chat` 真实实现按队长报告尚未完成。

## 6. CitationDetail、AgentRun、引用可信度、页码与来源定位实际类型

### 6.1 `frontend/src/types/chat.ts` 实际原文

```ts
import type { ApiError, ISODateTime } from '@/types/api';
import type { DocType } from '@/types/library';

export type AgentIntent = 'search' | 'trace' | 'compare' | 'locate' | 'apply' | 'chat';
export type MessageRole = 'user' | 'assistant' | 'system';
export type MessageStatus = 'streaming' | 'completed' | 'failed' | 'degraded';
export type AgentRunStatus = 'running' | 'succeeded' | 'failed' | 'degraded';
export type StepType = 'node' | 'tool' | 'llm' | 'retrieval';
export type StepStatus = 'running' | 'succeeded' | 'failed' | 'skipped';
export type Relevance = 'high' | 'medium' | 'low';
export type CitationStatus = 'none' | 'valid' | 'invalid' | 'mixed';
export type CitationOutcome =
  | 'fallback_mixed_citations'
  | 'fallback_invalid_citations'
  | 'fallback_uncited_answer'
  | 'fallback_no_evidence';

/**
 * 阶段 5.5 安全降级字段。它们尚未写入 OpenAPI / 08 设计，
 * 前端只在响应中观察到这些可选字段时展示，不据此宣称语义已核验。
 */
export interface AnswerTrustFields {
  citation_status?: CitationStatus | null;
  evidence_supported?: boolean | null;
  semantic_support?: string | null;
  invalid_citations?: string[];
}

export interface CitationSummary {
  citation_index: number;
  citation_id: string;
  document_title: string;
  semester_name?: string | null;
  course_name?: string | null;
  page_no?: number | null;
  quote?: string | null;
  relevance?: Relevance | null;
}

export interface CitationDetail extends AnswerTrustFields {
  id: string;
  message_id?: string;
  citation_index: number;
  chunk_id?: string | null;
  document?: {
    id: string;
    title: string;
    doc_type?: DocType;
  } | null;
  version?: {
    id: string;
    version_no: number;
    file_ext?: string;
  } | null;
  semester?: { id: string; name: string } | null;
  course?: { id: string; name: string } | null;
  page_no?: number | null;
  section_path?: string | null;
  quote: string;
  char_offset_start?: number | null;
  char_offset_end?: number | null;
  relevance?: Relevance | null;
  is_valid: boolean;
  file_available: boolean;
  file_url?: string | null;
  created_at?: ISODateTime;
}

export interface ChatMessage extends AnswerTrustFields {
  id: string;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  agent_run_id?: string | null;
  token_count?: number | null;
  latency_ms?: number | null;
  created_at: ISODateTime;
  citations?: CitationSummary[];
  degraded_reason?: string | null;
}

export interface AgentStep {
  step_index: number;
  step_type: StepType;
  node_name?: string | null;
  node_label?: string | null;
  tool_name?: string | null;
  tool_label?: string | null;
  input_json?: Record<string, unknown> | null;
  output_summary?: string | null;
  status: StepStatus;
  latency_ms?: number | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  summary?: string | null;
  error_message?: string | null;
  /** 仅来自 SSE tool_result，用于展示“证据数量”。不写入正式 AgentStep 类型。 */
  count?: number | null;
}

export interface AgentRun {
  id: string;
  session_id: string;
  user_message_id?: string | null;
  assistant_message_id?: string | null;
  intent?: AgentIntent | null;
  status: AgentRunStatus;
  tool_call_count: number;
  retry_count: number;
  llm_call_count: number;
  total_tokens: number;
  total_latency_ms?: number | null;
  degraded_reason?: string | null;
  created_at: ISODateTime;
  finished_at?: ISODateTime | null;
  steps?: AgentStep[];
}

export interface SessionSummary {
  id: string;
  title: string;
  message_count: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface SessionDetail extends SessionSummary {
  messages?: ChatMessage[];
}

export interface ChatRequest {
  session_id?: string | null;
  question: string;
  semester_ids?: string[] | null;
  course_ids?: string[] | null;
  doc_types?: DocType[] | null;
  stream?: boolean;
}

export interface ChatResponse {
  run_id: string;
  session_id: string;
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  citations: CitationDetail[];
  agent_run: AgentRun;
  steps: AgentStep[];
}

export interface ChatFilters {
  semester_ids?: string[];
  course_ids?: string[];
  doc_types?: DocType[];
}

export interface PlanItem {
  step: number;
  tool: string;
  args_summary: string;
}

export interface RetrievalInfo {
  total: number;
  top_k: number;
  filters: Record<string, unknown>;
}

export interface SseEventMap {
  agent_start: {
    run_id: string;
    session_id: string;
    user_message_id: string;
    degraded_mode: boolean;
  };
  plan_ready: { intent: AgentIntent; confidence: number; plan: PlanItem[] };
  tool_start: { step: number; tool: string; args_summary: string };
  tool_result: {
    step: number;
    tool: string;
    ok: boolean;
    summary: string;
    latency_ms: number;
    count?: number;
  };
  retrieval_result: RetrievalInfo;
  citation: CitationSummary;
  graph_update: { highlight_ids: string[]; mode: 'highlight' | 'replace' };
  answer_delta: { delta: string };
  error: { code: string; message: string; recoverable: boolean };
  done: {
    run_id: string;
    message_id: string;
    /** OpenAPI 为 succeeded/failed/degraded；阶段 5.5 可能扩展 fallback_* 状态。 */
    status: 'succeeded' | 'failed' | 'degraded' | CitationOutcome;
    total_latency_ms: number;
    total_tokens: number;
    tool_call_count: number;
    degraded: boolean;
    degraded_reason?: string | null;
  } & AnswerTrustFields;
}

export type SseEventName = keyof SseEventMap;

export type TypedSseEvent = {
  [K in SseEventName]: { event: K; data: SseEventMap[K] };
}[SseEventName];

export type StreamStatus = 'idle' | 'connecting' | 'streaming' | 'completed' | 'degraded' | 'error';

export interface StreamErrorNotice {
  code: string;
  message: string;
  recoverable?: boolean;
  error?: ApiError;
}
```

### 6.2 实际消费语义与字段

- `CitationSummary`（SSE `citation` 与消息内 citations）使用 `citation_index, citation_id, document_title`；可选 `semester_name,course_name,page_no,quote,relevance`。
- `CitationDetail`（`GET /citations/{id}`）使用 `id`（不是 `citation_id`）、`message_id?`、`citation_index`、可选嵌套 `document{id,title,doc_type?}`、`version{id,version_no,file_ext?}`、`semester{id,name}`、`course{id,name}`、`chunk_id?`、`page_no?`、`section_path?`、`quote`、`char_offset_start?`、`char_offset_end?`、`relevance?'high'|'medium'|'low'|null`、`is_valid`、`file_available`、`file_url?`、`created_at?`，并可选继承 `AnswerTrustFields`。
- `AgentRun`：`id, session_id, user_message_id?, assistant_message_id?, intent?, status: 'running'|'succeeded'|'failed'|'degraded', tool_call_count, retry_count, llm_call_count, total_tokens, total_latency_ms?, degraded_reason?: string|null, created_at, finished_at?, steps?: AgentStep[]`。`AgentStep`：`step_index, step_type:'node'|'tool'|'llm'|'retrieval', node_name?, node_label?, tool_name?, tool_label?, input_json?, output_summary?, status:'running'|'succeeded'|'failed'|'skipped', latency_ms?, prompt_tokens?, completion_tokens?, summary?, error_message?, count?`。`count` 注释为仅来自 SSE `tool_result`，不是正式 AgentStep 字段，但当前类型放进了可选字段；真实 `/agent/runs/{id}` 返回若不含 count，轨迹仅不显示数量，不补造。
- `ChatMessage`：`id, role:'user'|'assistant'|'system', content, status:'streaming'|'completed'|'failed'|'degraded', agent_run_id?, token_count?, latency_ms?, created_at, citations?: CitationSummary[], degraded_reason?,` 并可选 `AnswerTrustFields`。
- `SessionSummary/SessionDetail`：见代码；`SessionDetail.messages?`。`listSessionMessages` 当前 UI 未调用，历史会话恢复用 `getSession(include_messages:true, message_limit:200)`。
- 相关度只显示 `RELEVANCE_LABEL`（相关度高/中/低），没有百分比/可信度进度条；`CitationDrawer` 对 `relevance` 缺失显示“后端未提供相关度档位”。没有使用 `rrf_score` 等检索分数作为引用相关度。
- **页码字段实际使用**：

| 类型/位置 | 页码字段 |
| --- | --- |
| `CitationSummary`（SSE citation / 消息摘要） | `page_no?: number \| null` |
| `CitationDetail`（引用详情，PDF 初始页） | `page_no?: number \| null` |
| `DocumentCitationItem`（资料引用记录） | `page_no?: number \| null` |
| `Graph` 的 `ConceptOccurrence` | `page?: number \| null` |
| `Graph` 的 `RelationEvidence` | `page?: number \| null` |

  `CitationDrawer` 用 `detail.page_no` 传 `PdfViewer initialPage`，显示“第 N 页”或“未提供可靠页码（页级定位不可用）”；`ConceptTimelineDrawer`/关系证据使用 `occurrence.page`/`evidence.page` 展示“第 N 页”；**没有坐标/bbox 字段**，不计算文本坐标、不伪造精确高亮，仅显示后端 `quote` 与章节/文本偏移（char_offset 是文本偏移，不是 PDF 坐标）。

### 6.3 语义可信/降级字段的实际实现（第 12 项详述）

`AnswerTrustFields` 定义见上；所有字段均 **可选**，只在后端响应中实际出现时展示。`semantic_support` 是 `string | null`（不是闭枚举），当前 UI 对 `'not_checked'`/缺失都显示“未核验”，其它值显示“后端返回：X（页面未独立核验）”。详见 §12。

## 7. PDF 文件 URL 生成、Range 配置与错误处理

### 7.1 URL 生成与来源预览入口

1. **版本原文件**（`DocumentDetailPage` 版本记录/PDF 预览）：`versionFileUrl(documentId, versionId)` 生成 `${API_BASE_URL.replace(/\/$/, '')}/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/file`。默认基址为 `/api/v1`，即同源 `/api/v1/documents/.../versions/.../file`。真实模式版本列表：
   - PDF：按钮“PDF 预览”打开抽屉，`PdfViewer fileUrl={versionFileUrl(doc.id, version.id)} initialPage={1}`；
   - 任意可下载版本：“打开原文件”是 `<a href={versionFileUrl(...)} target="_blank" rel="noopener noreferrer">`；浏览器直接请求，**不经过 Axios，不能捕获 404/410 做应用内提示**；
   - Mock 模式：不请求真实文件；PDF 版本按钮“打开 PDF.js 演示样张”加载本地 `/mock-preview.pdf`，明确标注非本资料原文；非 PDF 显示“Mock 不提供原始文件”。
2. **引用来源**（`CitationDrawer` + `PdfViewer`）：
   - `getCitation(citation_id)` → `CitationDetail.file_url`；`hasPreview = detail.is_valid && detail.file_available && detail.file_url`。真实模式下，仅 `isPdf` 为 `version.file_ext.toLowerCase()==='pdf'` 时把 `fileUrl` 传给 PdfViewer，`initialPage={detail.page_no ?? 1}`；否则展示“非 PDF 资料…仅展示后端返回的章节/段落与来源文本摘要”及“打开来源文件”链接，不伪造高亮。
   - `file_url` 缺失（尽管 `file_available=true`）→ Alert“来源文件地址缺失”；`file_available=false` → “来源文件当前不可用”；`is_valid=false` → “引用已失效”（保留 quote 快照）；Mock 有效引用显示“Mock 模式：文件预览接口未连接”，并提供独立演示样张。
   - `resolvePreviewUrl(fileUrl, origin?)`（`src/utils/pdf.ts:59-70`）：
     - `http(s)://` 绝对 URL 原样使用；
     - 如果未显式传 `origin`、`fileUrl.startsWith('/api/')` 且 `API_BASE_URL` 是绝对 `http(s)://…`，用 `new URL(fileUrl, API_BASE_URL)`（指向 API origin，不误指向前端站点）；
     - 其他相对路径用 `new URL(fileUrl, origin 或 window.location.origin)`；不重复拼 `/api/v1`。Mock 演示样张 `/mock-preview.pdf` 是同源静态资源。
3. **PDF.js worker**：`import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'`；`pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl`（`PdfViewer.tsx:9-27`）；不依赖 CDN，不由 PDF.js 默认 CDN 加载 worker。包版本为 `pdfjs-dist 4.10.38`（现有锁文件）。

### 7.2 Range 请求相关配置（实际）

- `PdfViewer` 只执行 `pdfjsLib.getDocument({ url: absoluteUrl })`（`PdfViewer.tsx:80-81`）。**前端没有手动设置 `Range`/`If-Range` 头，没有 `disableRange`/`disableStreaming` 选项，没有自定义 fetch/HTTP header 或认证 token**；Range 分片由 PDF.js 内部网络层按服务器支持情况发起，成功响应可能是 206 或 200（库自身处理范围请求回退）。
- `frontend/vite.config.ts:23-34`：仅 `server.proxy['/api']` 将 `/api` 转到 `process.env.VITE_PROXY_TARGET ?? 'http://127.0.0.1:8000'`，`changeOrigin:true`，不重写路径。`preview` 配置只设置 127.0.0.1:4173，**没有 proxy**；因此实际联调 PDF Range 不能只靠 `vite preview` 静态预览，需用 dev 服务代理或真实同源反向代理/配置可达的 API base。本轮没有运行真实后端，**206 未实测**；前端不硬编码判断 206，也未见对 Range 的额外适配缺口（若后端/代理正确转发）。
- `src/api/documents.ts:112-125` 的 `reindexDocument`/`deleteDocument` 不涉及文件 Range；文件下载由浏览器/PDF.js 发起，不是 Axios。

### 7.3 错误映射与清理

- `utils/pdf.ts:27-57`：`PdfErrorKind = 'not_found'|'forbidden'|'file_missing'|'password'|'invalid'|'network'|'unknown'`。`classifyPdfError` 先看 `status`：404→`not_found`、403→`forbidden`、410→`file_missing`；`PasswordException`→`password`，`InvalidPDFException`→`invalid`，`MissingPDFException`/`UnexpectedResponseException`→`not_found`；消息含 `failed to fetch`/`networkerror`→`network`；否则 `unknown`。
- `PDF_ERROR_TEXT` 对应 UI：“未找到来源文件（404）……”/“没有读取该来源文件的权限（403）……”/“数据库中存在记录，但原始文件已缺失（410）……”/密码保护/文件损坏/网络/通用；Alert 还提供“重试加载”按钮（`reloadKey` 改变重新 getDocument）。
- 初始页：`clampPage(initialPage ?? 1, doc.numPages)`；请求页大于总页数时提示“请求页码 X 超出文档总页数，已显示第 N 页”；页码输入只允许数字，空/非法提示请输入整数；上一页/下一页/缩放/100% 适配容器等不会伪造页码。
- 卸载/文件变化 cleanup：`cancelled=true`、取消当前 `RenderTask`、`loadingTask.destroy()`、当前 PDFDocument `destroy()`；若 loading 完成时已 cancelled 则立即销毁 doc；配置图片缩放像素比不超过 2；`useEffect` 对旧渲染任务取消避免旧页覆盖新页（`PdfViewer.tsx:66-173`）。
- 真实模式与 Mock 路径：`CitationDrawer` 中 `mode === 'real'` 才请求引用 PDF，`mode==='mock'` 按钮只打演示样张；`DocumentDetailPage` 在真实模式用 `versionFileUrl`，Mock 同样只打演示样张。已做的 E2E 只用 Mock 演示样张（非真实来源），不能表述为真实 PDF 联调通过。

## 8. 图谱节点、边、证据、root 与时间线的实际类型及调用

### 8.1 `frontend/src/types/graph.ts` 与 `graph-shared.ts` 实际原文

**`types/graph.ts`：**

```ts
import type { ISODate, ISODateTime } from '@/types/api';
import type { ConceptCategory } from '@/types/graph-shared';

export type { ConceptCategory };

export type GraphNodeType = 'semester' | 'course' | 'document' | 'concept';
export type RelationType =
  | 'belongs_to_semester'
  | 'belongs_to_course'
  | 'appears_in'
  | 'related_to'
  | 'prerequisite_of'
  | 'applied_in'
  | 'evolves_to'
  | 'part_of';
export type JudgeMethod = 'cooccurrence' | 'embedding' | 'llm' | 'rule' | 'manual';
export type Category = ConceptCategory;
export type GraphRootType = GraphNodeType;

export interface GraphNodeData {
  id: string;
  label: string;
  type: GraphNodeType;
  category?: Category | null;
  importance?: number | null;
  semester_span?: number | null;
  document_count?: number | null;
  semester_id?: string | null;
  semester_name?: string | null;
  color: string;
  size: number;
}

export interface GraphEdgeData {
  id: string;
  source: string;
  target: string;
  label?: string;
  type: RelationType;
  confidence: number;
  judge_method?: JudgeMethod;
  has_evidence?: boolean;
  cross_semester?: boolean;
  cross_course?: boolean;
  line_style: 'solid' | 'dashed' | 'dotted';
  line_width?: number;
  color?: string;
}

export interface GraphResponse {
  elements: {
    nodes: Array<{ data: GraphNodeData }>;
    edges: Array<{ data: GraphEdgeData }>;
  };
  meta: {
    root_type: GraphRootType;
    root_id: string;
    depth: number;
    node_count: number;
    edge_count: number;
    truncated: boolean;
    generated_at?: ISODateTime;
  };
}

export interface GraphQuery {
  root_type: GraphRootType;
  root_id: string;
  depth?: number;
  relation_types?: string;
  min_confidence?: number;
  max_nodes?: number;
  max_edges?: number;
  include_structural?: boolean;
}

export interface Concept {
  id: string;
  name: string;
  normalized_name: string;
  category?: Category | null;
  description?: string | null;
  semester_span?: number;
  document_count?: number;
  occurrence_count?: number;
  importance?: number;
  aliases?: string[];
}

export interface ConceptRelated {
  id: string;
  name: string;
  relation_type: RelationType;
  confidence?: number;
  direction?: 'in' | 'out';
}

export interface ConceptDetail extends Concept {
  semesters?: Array<{ id: string; name: string }>;
  related_concepts?: ConceptRelated[];
  created_at?: ISODateTime;
  updated_at?: ISODateTime;
}

export interface ConceptOccurrence {
  chunk_id: string;
  page?: number | null;
  section?: string | null;
  quote: string;
}

export interface TimelineDocument {
  document: { id: string; title: string };
  occurrences: ConceptOccurrence[];
}

export interface TimelineCourse {
  course: { id: string; name: string };
  documents: TimelineDocument[];
}

export interface TimelineSemester {
  semester: { id: string; name: string; start_date?: ISODate | null };
  courses: TimelineCourse[];
}

export interface ConceptTimeline {
  concept: { id: string; name: string };
  cross_semester: boolean;
  timeline: TimelineSemester[];
  total_occurrences: number;
}

export interface RelationEvidence {
  chunk_id?: string;
  quote: string;
  document?: { id: string; title: string } | null;
  semester?: { id: string; name: string } | null;
  course?: { id: string; name: string } | null;
  page?: number | null;
}

export interface RelationDetail {
  id: string;
  source: { id: string; name: string; type?: string };
  target: { id: string; name: string; type?: string };
  relation_type: RelationType;
  confidence: number;
  judge_method: JudgeMethod;
  cross_semester?: boolean;
  cross_course?: boolean;
  evidence?: RelationEvidence | null;
  created_at?: ISODateTime;
}
```

**`types/graph-shared.ts`：**

```ts
/** 供 graph.ts 与 mock fixture 共用，避免类型模块循环。 */
export type ConceptCategory = 'algorithm' | 'concept' | 'theorem' | 'tool' | 'other';
```

### 8.2 节点 / 边 / 证据 / root 的实际 API 与查询

| 内容 | 实际调用/参数 |
| --- | --- |
| 图谱根与筛选 | `graphStore.fetchGraph`（`src/stores/graphStore.ts:69-118`）构造 `GraphQuery`：`root_type: filters.rootType`, `root_id: filters.rootId`, `depth`,`relation_types: filters.relationTypes.join(',')`, `min_confidence: filters.minConfidence`, `max_nodes:300`, `max_edges:800`, `include_structural: filters.includeStructural` → `getGraph(query)` GET `/graph` |
| 默认筛选 | `GraphFilters`：`rootType:'course', rootId:'', depth:2, minConfidence:0.4, relationTypes:[related_to,prerequisite_of,applied_in,evolves_to,part_of], includeStructural:true`。无 `rootId` 或 `relationTypes.length===0` 时直接不请求、data=null；不发送有歧义的无参/空关系筛选 |
| 根节点选项 | `GraphPage` 初始并行 `listSemesters({page_size:100})`, `listCourses({page_size:100})`, `listConcepts({page_size:100})`, `listDocuments({page_size:100})`（`GraphPage.tsx:123-128`），全部成功后才设置 options；URL `root_type/root_id` 有效优先，其次持久化 filter，再首选有资料课程/第一课程/第一学期；无根则不请求图谱 |
| Dashboard 预览 | `DashboardPage` 先并行取 stats/docs/settings/health/semesters/courses；单独 try `getGraph`：优先第一课程（否则第一学期），`depth:1,min_confidence:0.4,max_nodes:40,max_edges:80,include_structural:true`；`getGraph` 失败只写 `graphError`，不阻塞概览其余数据 |
| 节点详情 | 选中概念节点 → `getConcept(id)`（`GraphPage.tsx:219`）；非概念节点直接用图谱节点字段；概念关系与描述来自 `/graph/concepts/{id}` |
| 边详情 | 选中边 → `getRelation(edgeId)`（`GraphPage.tsx:244`）；404 时保留边的字段并说明该 Mock/后端样例没有关系证据详情；非 404 显示错误+重试；不推断证据 |
| 证据 | `RelationDetail.evidence?: {chunk_id?,quote,document?,semester?,course?,page?}|null`；页面展示 `quote`、资料标题/页码/学期/课程，若有 document.id 链接 `/library/documents/{id}`；无 evidence 明确说明未绑定原文证据；`prerequisite_of` 缺证据在转换层不展示为有向先修 |
| 时间线 | `ConceptTimelineDrawer` 打开且 conceptId 存在时 `getConceptTimeline(id)`；显示 `concept.name,cross_semester,total_occurrences,timeline[] → semester(semester{...}) → courses[].course → documents[].document → occurrences[]{chunk_id,page,section,quote}`；代码按后端数组 `map` 顺序渲染（不重新排序）；文案承诺“按学期升序展示”但排序责任在后端契约；第一项标“记录中的首次出现”；资料链接 `/library/documents/{id}` |
| 图谱布尔方向 | `adaptGraphResponse` / `relationDirection`：`related_to`、`belongs_to_semester`、`belongs_to_course` 无向；`prerequisite_of` 仅 `has_evidence===true` 为 directed，否则 `invalid` 并被丢弃；`appears_in/applied_in/evolves_to/part_of` 为 directed；无 `graph_update` 子图替代，`graph_update` 仅存 `highlight_ids` |

### 8.3 实际图谱转换与样式边界

- `adaptGraphResponse(graph)`（`src/utils/graph.ts:167-216`）：按 `id` 去重节点；给节点补齐默认颜色/尺寸（尺寸 clamp 34–84）；忽略无端点边并记录 `droppedDanglingEdgeIds`；去掉无证据 `prerequisite_of` 并记录 `droppedUnevidencedPrerequisiteIds`；输出 `warnings`；不新增概念/边。
- 边 `line_style`：先修关系统一 `solid`、宽 3、颜色 `#d46b08`；普通相关保留后端 `line_style`/color（无向）；其它关系保留后端线型/颜色，宽度 clamp 1–5；方向由 `relationDirection` 决定，`classes` 含 `edge-directed` / `edge-undirected`。
- 图谱节点/关系是 Cytoscape 数据；`GraphCanvas` 有真实拖动/滚轮缩放/缩放按钮/适应画布/选中高亮，并处理 cleanup；大画布自动 fit 上限 1.45（紧凑预览 1.05），手动仍可到 maxZoom 3。
- **图谱接口当前均未由队长报告为已实现**：`GET /graph`、`/graph/concepts`、`/graph/concepts/{id}`、`/{id}/timeline`、`/graph/relations/{id}` 都未完成；因此 GraphPage 根选项因为 `Promise.all` 包含 `listConcepts` 会整体失败（加载错误），必须等阶段七；Dashboard 仅图谱预览会显示错误，其他部分可按报告先联调。

## 9. 17 份 Mock 副本的清单、来源与同步方式

### 9.1 清单（`frontend/src/mock/data/`）

`agent-run.json`、`chat-response.json`、`citations.json`、`courses.json`、`document-detail.json`、`documents.json`、`graph.json`、`graph-concepts.json`、`health.json`、`semesters.json`、`session-detail.json`、`sessions.json`、`settings.json`、`sse-events.json`、`stats.json`、`tasks.json`、`upload-response.json`。

未复制到前端的共享目录文件：`diff.json`、`errors.json`、`search-response.json`（阶段六未消费）。`docs/contracts/mock` 还有其他共享说明/index 文件，不属于这 17 份 JSON 副本。

### 9.2 来源与当前校验

- 来源注释：`frontend/src/mock/fixtures.ts:1-6` — “副本于 2026-12-20 从 docs/contracts/mock（develop@1a02b01）逐字节复制…共享 Mock 仍以 docs/contracts/mock 为准，本目录不修改共享文件”。
- 本次只读核对使用 `Get-FileHash -Algorithm SHA256` 比较上述 17 个文件与 `docs/contracts/mock/` 同名文件：**17/17 全部一致（equal=True）**。读取时的哈希证据：

```text
agent-run.json  bc61298fc3043fa50d719f127371690b3795d5d239009a5342057732890fc057  equal=true
chat-response.json  b8377baa9eaad1befc2ca7fd5498931f1a1b4aee351c9bb31248354838df272f  equal=true
citations.json  7588b31eea832ff4401e5dde01e0007a826d5f9d65cdb420987a5e70046948f6  equal=true
courses.json  4138efdca719c927b8a7df07d3e5d3eaa2dcd24264b12ed7a0f2ed91a965f517  equal=true
document-detail.json  4bf89ad2fc2a5a0f916cb3bc8c1dedd7339e402b901411b1b3bf0a1b2988c1f9  equal=true
documents.json  e028340e31ab672a3e8215545da3a5bd4486bc4ed845081fc30ffcc6b2418a3b  equal=true
graph-concepts.json  a42177d1e3a03e15405746296f55a6a984415352a950482c21bc1d23cfc4b2d2  equal=true
graph.json  faf83c5e261f05b2913301953bc51ef459627e6cc655d2f216d0814f76814dbd  equal=true
health.json  0e4be322c05fe896c5939687e8a69d5e0f2e7311bbc066619d2c0b51af7cd70e  equal=true
semesters.json  d64dfd37c90a01b1c46cdf169d4d070eb7c05717e095436c13f6cebcc8a517c2  equal=true
session-detail.json  e246f5181167fc347143968446db98debb3dcbf6c35b44cfe6db8bc8e0ac267b  equal=true
sessions.json  7d0723af6306d62909cd588df8cbc69ef2e0a538ef5ce8ea7f440940753015c7  equal=true
settings.json  7e04938068b0efe7695ac4f1741d3d2cd5bec028afce84268fcffda4d3f495be  equal=true
sse-events.json  c4596652eb0d7a78930d1c7550275318fca657bc22f4ab9d6943c3f1e50fb13f  equal=true
stats.json  7e18c0e47d993dcfb372f17f98d9fb5eb3498eac5102b590efe6503ddb8d76f6  equal=true
tasks.json  5aceed93a11dc668d0f1b7c26ba15b55488dbeaa65d1f366ecf1d584f7492301  equal=true
upload-response.json  84da43a50175b84d9d3da8e440ebbdc8835a345a7ad21d33475e24129d582eb5  equal=true
```

- `fixtures.ts:8-24` 用 17 个 `./data/*.json?raw` 静态导入并 `JSON.parse`；`MockDatabase` 构造时 `clone` fixtures，运行时修改只在 `src/mock` 内存对象。`frontend/src/mock/data/*` 是前端只读 fixture 副本，不是正式后端契约，未经队长统一审查不修改共享 `docs/contracts/mock`。

### 9.3 同步方式

- **没有自动生成/同步脚本、没有 npm script、没有符号链接、没有运行时读取 `docs/contracts/mock`**（因为 Vitest 拒绝 frontend 外 `?raw` 路径；见旧开发记录）。当前是手工复制 + 哈希一致性检查的静态副本。
- 如果队长以后更新共享 Mock 或修改契约：需要队长/授权后重新复制这 17 份文件（或批准更正式的 fixture 同步脚本/构建配置），再更新引用它们的测试；本阶段未做任何修改。改动副本不会自动更新 `docs/contracts/mock`，反之亦然。
- 现有 `frontend/README.md`、旧 AI 记录和 `fixtures.ts` 注释均说明该来源与手动同步风险。

## 10. Mock 高亮 ID 与图谱节点 ID 不一致的实际证据（含对旧记录的纠偏）

### 10.1 实际文件行号

- `frontend/src/mock/data/sse-events.json:64-75`（与共享源文件 `docs/contracts/mock/sse-events.json` 哈希一致）：

```json
"event": "graph_update",
"data": {
  "highlight_ids": [
    "cpt_9f3a2b1c",
    "doc_01HQ0000000000000000010",
    "doc_01HQ0000000000000000025"
  ],
  "mode": "highlight"
}
```

- `frontend/src/mock/data/graph.json:29`：概念节点实际 `id: "cpt_9f3a2b1c4d5e6f70"`（label 梯度下降）；`:81` 文档节点 `doc_01HQ0000000000000000010`；`:90` 文档节点 `doc_01HQ0000000000000000025`。
- 因此：

| 高亮 ID | 图谱是否存在 | 结果 |
| --- | --- | --- |
| `cpt_9f3a2b1c` | 否（真实节点为 `cpt_9f3a2b1c4d5e6f70`；只是前缀） | **不匹配** |
| `doc_01HQ0000000000000000010` | 是（graph.json:81） | 匹配 |
| `doc_01HQ0000000000000000025` | 是（graph.json:90） | 匹配 |

**实际是 2/3 匹配，不是 0/3。**

### 10.2 前端实际行为

- `GraphPage.tsx:274-278`：`const ids = new Set(data.elements.nodes.map(item => item.data.id)); return highlightIds.filter(id => ids.has(id));` → 只精确匹配当前图数据。
- `GraphPage.tsx:849-855` 提示“后端要求高亮 N 个…其中 M 个精确匹配…未匹配不伪造节点”；`GraphCanvas` 只收 `matchedHighlights`（`:913`）。
- 问答右栏 `KnowledgePanel` 直接展示收到的 `graphHighlightIds` 数量；点击“打开图谱查看高亮”带 `?highlight=...` URL。**不会做前缀/模糊匹配**；该 ID 不会被高亮。
- **对旧记录的纠偏**：`docs/ai-records/stage-06-frontend-summary.md:69` 写的是“使用 cpt_9f3a2b1c、doc_010、doc_025”并称文档 ID 也不匹配；这是此前错误概括。实际当前 fixture 的两个文档 ID 完整且匹配，只有 `cpt_9f3a2b1c` 不匹配。本交接文档以当前只读实际源码为准；旧 summary 未修改（本轮只允许生成本文档）。
- 建议（待授权，不在本轮改）：统一共享 `sse-events.json` 的 ID 为 `cpt_9f3a2b1c4d5e6f70` 或让契约/Mock 生成器统一 ID；同步前端副本并更新测试。前端精确匹配逻辑应保留，不应添加模糊映射来掩盖 fixture 错误。

## 11. `rel_e007` 先修方向与证据文案是否一致的实际证据

### 11.1 实际数据

- `frontend/src/mock/data/graph.json:210-225`（共享同哈希）：
  - `id: rel_e007`
  - `source: cpt_5a6b7c8d9e0f1a2b`（反向传播）
  - `target: cpt_9f3a2b1c4d5e6f70`（梯度下降）
  - `type: prerequisite_of`, `label: 前置知识`, `confidence: 0.85`, `judge_method: llm`, `has_evidence: true`
- `frontend/src/mock/data/graph-concepts.json:155-173` 的 `relation_detail`：
  - 同样 `source` = 反向传播、`target` = 梯度下降、`relation_type` = `prerequisite_of`
  - `evidence.chunk_id: b2c3d4e5_00031_child`, `page: 31`, document `doc_01HQ0000000000000000060`（深度学习导论课件）
  - `evidence.quote`（`:166`）：“**在理解反向传播之前，需要先掌握梯度下降的基本原理与链式法则。**”
- 还可见 `graph.json:228-242` 有反向的 `rel_e008`：`source=梯度下降 → target=反向传播`，`type=applied_in`，`has_evidence: true`。`graph-concepts.json:76` 的相关概念写“反向传播 relation_type prerequisite_of direction in”。

### 11.2 判定

- **若约定 `source --prerequisite_of--> target` 表示“source 是 target 的先修”，则 `rel_e007` 声称“反向传播是梯度下降的先修”；但证据原文说“理解反向传播前先掌握梯度下降”，语义上是“梯度下降 → 反向传播”（或至少不支持现有方向）。二者不一致/方向疑似相反。**
- 当前前端（`GraphCanvas` / `adaptGraphResponse`）按后端 `source→target` 原样绘制橙色箭头，并在边详情同时展示 `has_evidence/quote`，**不会自行反转**，也不会靠规则重新推断先修；`prerequisite_of` 有 `has_evidence=true` 才展示。`rel_e008` 是独立 `applied_in` 边，不用于纠正 `rel_e007`。
- 待队长确认：应修 `rel_e007` 的端点方向，还是修证据 quote，或该语料本身有歧义；修共享 Mock 后复制到前端副本并调整相关测试。本轮没有改任何 Mock/UI。

## 12. 阶段 5.5 引用可信度/降级字段的实际实现

### 12.1 当前类型与出现位置

- `src/types/chat.ts:11-27` 定义：

```ts
export type CitationStatus = 'none' | 'valid' | 'invalid' | 'mixed';
export type CitationOutcome =
  | 'fallback_mixed_citations'
  | 'fallback_invalid_citations'
  | 'fallback_uncited_answer'
  | 'fallback_no_evidence';
export interface AnswerTrustFields {
  citation_status?: CitationStatus | null;
  evidence_supported?: boolean | null;
  semantic_support?: string | null;
  invalid_citations?: string[];
}
```

- 继承/使用点：`CitationDetail extends AnswerTrustFields`（`:40`）、`ChatMessage extends AnswerTrustFields`（`:69`）、`SseEventMap.done` 的交叉类型 `& AnswerTrustFields`（`:200`）；`CitationSummary` 不含这些字段，`AgentRun` 不含这些字段；`CitationOutcome` 只出现在 `done.status` 联合类型。
- 这些字段**没有出现在当前 `frontend/src/mock/data/*.json`**（grep 无命中），也没有在任何 OpenAPI 当前可读文件中被确认（此前说明）；因此 Mock 数据的正常 UI 会走“未提供 semantic_support 字段”的未核验分支。只有真实/额外测试响应或未来新增的 Mock 字段才会触发相应展示。

### 12.2 实际消费行为

| 字段 | 实际使用 |
| --- | --- |
| `semantic_support` | `CitationDrawer.tsx:76-81`：缺失/null → “未核验（后端未提供 semantic_support 字段）”；`'not_checked'` → “未核验（semantic_support=not_checked）”；其他值 → “后端返回：X（页面未独立核验）”。**从不映射为“已通过事实核验”**。`MessageList.tsx:84-89` 只要有字段或 citation_status 也显示“语义事实核验：未核验”。 |
| `evidence_supported` | `CitationDrawer.tsx:24-30`：`true`→“后端标记：引用合法性检查通过”；`false`→“后端标记：证据或引用未通过检查”；否则“后端未提供证据支持标记”。`MessageList.tsx:73-74` 同样加“后端标记引用证据检查通过/未通过”。它**不等于语义事实核验通过**；文案保持“语义事实核验：未核验”。 |
| `citation_status` | `MessageList.tsx:62-71`：`valid`→“引用编号均合法”；`mixed`→“引用部分非法，后端已标记降级”；`invalid`→“引用非法”；`none`→“未提供引用”；未知值→原样 `citation_status=...`。`CitationDrawer.tsx:220-227` 若存在则显示 `citation_status` 和非法引用数量。 |
| `invalid_citations` | 仅在 `CitationDrawer` 有非空时显示“非法引用 N 个”；`trustFieldsFromDone` 会把 done 中该数组原样复制到消息。当前没有对 invalid_citations 做来源/可点击展示；若未来需要逐条核对需补设计。 |
| `fallback_*` | `done.status` 联合类型有四个 fallback 名称；`messageStatusFromDone` 将 `succeeded`→`completed`、`failed`→`failed`、其余（含 `degraded`/fallback/未知）→`degraded`；`mockSse.ts:204-208` 仅 Mock 回放识别 `status.startsWith('fallback_')`。UI 显示“安全降级”/`degradedReason`，不把 fallback 当 completed；`AgentRunStatus` 仍只有 `running/succeeded/failed/degraded`，trace 的 status 由消息状态映射。 |
| `done.degraded_reason` | 类型 `string|null` 可选（不是闭枚举）；`DEGRADED_REASON_LABEL` 仅覆盖 `llm_timeout/llm_unavailable/no_api_key/budget_exceeded`，未知字符串直接显示。`done.degraded=true` 但不含原因时使用 `streamError.message` 或通用“后端返回安全降级结果…”。 |

### 12.3 接收/保存链路

- SSE `done` → `chatStore` `case 'done'`：`trustFieldsFromDone` 仅当字段 `!== undefined` 时复制到 `ChatMessage`；随后 `...trust` 写入消息。`citation` 事件（`CitationSummary`）本身没有 trust 字段；`CitationDetail` 若从 `GET /citations/{id}` 返回可选字段则 `CitationDrawer` 直接读取。没有前端推导/补造 trust 值。
- `mockSse.ts:247-262` 只有在 Mock 剧本 `done` 中实际带这些字段时才写入消息（当前 fixture 未带）；普通 Mock 场景不伪造默认 `semantic_support='not_checked'` 到数据中，只是在 UI 缺失时按未核验显示。
- `AnswerTrustFields` 是**可选字段**；真实后端若返回不同名/不同层级，前端不会显示。需要队长将字段、类型/枚举、挂载层级（done/消息/citation）补入统一契约（此前已提交团长问题，本轮不修改契约）。

## 13. 已实现真实 API / 未实现 API 与页面依赖、可立即联调范围

> 以下“已具备”完全依据队长本次报告的能力范围（16 条契约路径的精确清单未逐条给出，最终以队长为准）；**本轮没有发真实请求**，不声称已联调。

### 13.1 页面 → API 依赖

| 页面 / 路由 | 实际调用（通过页面/状态/组件） | 按报告判断 | 当前结论 |
| --- | --- | --- | --- |
| `/dashboard` | `fetchStats`, `fetchSettings`, `fetchHealth`, `listDocuments(page_size:8,sort:created_at:desc)`, `listSemesters(page_size:100)`, `listCourses(page_size:100)` 全部在 `Promise.all` 先执行；之后单独 try `getGraph(root_type:course/semester, depth:1, max_nodes:40, max_edges:80)` | 前六项属队长已实现能力；`GET /graph` 未实现 | **可优先联调统计/健康/资料/系统设置和学期/课程选择**。`getGraph` 失败会进入独立 `graphError`（“图谱预览加载失败”+重试），不会阻断概览主体；需要确认 `/system/settings`、`/system/stats` 等六项均在已实现清单 |
| `/library` | `listSemesters`, `listCourses`, `listDocuments`；`create/update/delete` semesters/courses；`fetchSettings`（上传大小上限）；`reindexDocument`；TaskWatcher `useTaskPolling`→`getTask`；UploadModal→`uploadDocument`,`getTask`,`reindexDocument` | 队长报告中学期/课程/资料/上传/任务/系统设置/重索引具备；但真实解析器未接入，上传任务会走失败/处理中真实状态 | **可立即开展真实接口联调（优先）**。注意：新上传/重建索引后的任务失败必须由真实任务/资料 API 如实显示；前端不会把上传 201 当解析成功。当前 UploadModal 错误文本假设轮询 Task 含 `error_code/error_message`（见 §16）。 |
| `/library/documents/:documentId` | `getDocument`、`listDocumentTasks(page_size:50)`、`listDocumentCitations(page_size:100)` 在 `loadDetail` 的 `Promise.all`；`listDocumentChunks(chunk_type:'child',page_size:20)` 独立；`reindexDocument`（页头/任务失败按钮）；`useTaskPolling`→`getTask`；`versionFileUrl`（PDF/anchor 下载）；`PdfViewer`→文件 URL（PDF.js fetch） | `getDocument`, tasks, chunks, reindex, getTask, 文件下载具备；**citations 未实现**；`doc.versions` 是否在真实详情中返回需确认（版本列表接口存在但前端未调用）；真实解析器未接入 | **当前会被 `/documents/{id}/citations` 阻塞**：`Promise.all` 中只要 citations 404，整个 `loadDetail` 失败并显示“资料详情加载失败”，即使 document/tasks 可用。需先做 §16-A/B 的最小兼容调整后又或等待后端 citations；调整后可联调详情/版本/文本块/任务/文件下载，引用记录页签显示“未接入/暂无”。 |
| `/chat`、`/chat/:sessionId` | 范围选项 `listSemesters/listCourses`（已具备）；history `listSessions`,`createSession`,`getSession`,`renameSession`,`deleteSession`；`loadTrace`→`getAgentRun`；`CitationDrawer`→`getCitation`；`streamChat`→`POST /chat/stream`；`fetch` SSE；`graph_update` highlight → `/graph`（未实现） | 会话/SSE/AgentRun/CitationDetail/Graph 均未由报告列为完成；只有 semesters/courses 范围选项可用 | **必须等阶段七**才能正式问答联调。当前真实模式发送会报网络/404/实际错误并显示；不存在静默 Mock 回退。`ChatSidebar` 的 `listSessions` 失败会显示“历史会话加载失败”。 |
| `/graph` | 初始 `listSemesters`,`listCourses`,`listConcepts`,`listDocuments` 在 `Promise.all`；`getGraph`；`getConcept`；`getRelation`；`getConceptTimeline`；`getGraph` from Dashboard | 仅 semester/course/document 列表能力具备；所有 graph/concept/relation/timeline 未实现 | **必须等阶段七**。由于 `listConcepts` 在根选项 `Promise.all` 中，当前真实 GraphPage 会直接根选项加载失败，无法进入可用图谱状态；不能在现阶段描述为可联调。 |
| `*` 404 | 无 API | — | 无联调依赖 |

### 13.2 当前 API 函数调用点缺口

- **前端 API 已定义但页面未调用**：`getSemester`、`getCourse`、`listDocumentVersions`、`deleteDocument`、`listSessionMessages`、`sendChat`。其中 `listDocumentVersions` 虽然后端报告有版本列表，但详情页用 `getDocument().versions`；`deleteDocument` 当前无资料删除 UI，软删除约定无法从前端触发。
- **后端报告已具备但前端未封装/未调用**：`POST /documents/{documentId}/versions`（上传新版本）在前端 API 层没有对应函数；当前 UI 只做新文档上传。若需要利用该真实能力，需要后续授权后新增 API 封装和前端入口（属于新工作，不在本轮修改）。
- **未实现且被前端直接依赖**：`/chat/stream`（以及 `/chat`）、`/sessions*`、`/citations/{id}`、`/agent/runs/{id}`、`/graph`、`/graph/concepts*`、`/graph/relations/{id}`、`/documents/{id}/citations`。这些页面/页签现阶段不能正式联调。

## 14. AntD 兼容性警告的现有证据（未修改依赖）

- 现有锁定依赖：`frontend/package.json` 声明 `antd: ^5.22.0`、`react: ^19.3.1`；`package-lock.json` 与 `node_modules` 实际：`antd@5.29.3`、`react@19.3.1`、`react-dom@19.3.1`。`node_modules/antd` 的 `UnstableContext.js`（`antd/lib/config-provider/UnstableContext.js:20`、`antd/es/...:13`）在开发 warning 中包含：

  `antd v5 support React is 16 ~ 18. see https://u.ant.design/v5-for-19 for compatible.`
- 上一轮真实 Edge 验证（未在本轮重跑，因限制禁止重新构建/截图/测试）的旧 AI 记录明确记载 AntD 5 + React 19 控制台兼容性警告：`docs/ai-records/stage-06-frontend-summary.md:73,169,187`；旧 `npm` 构建记录仍保留（本次只读核对未重新构建）。本轮只读通过依赖实际版本与 AntD 源码确认 warning 触发条件存在；不把旧警告说成“本轮再次复现”。
- `node_modules/@ant-design` 下没有 `v5-patch-for-react-19` 等已安装 patch 目录；前端没有引入 patch 依赖；`main.tsx:22-46` 只有 locale/theme/button config。没有修改依赖或锁定文件。
- 处理建议：本轮不修改；留待队长决定是否批准官方兼容 patch 或升级 AntD。前端可在不改变依赖的前提下继续保持明显运行；不宣称警告已消失。

## 15. 完整工作区文件清单与统计口径（只读 Git）

### 15.1 当前身份与统计

- 分支 `feature/frontend-workspace`，HEAD `1a02b01a54da22e1674bbc824d57f57fd40551b8`。
- 本交接文档写入**前**（本轮开始只读命令）：
  - `git --no-optional-locks status --short --branch`：`M=16`、`D=3`、`??=53`，共 **72 条状态记录**；
  - `git ls-files --others --exclude-standard`：**116 个未跟踪文件**（当时包含已有的 `docs/ai-records/stage-06-frontend-summary.md`，不含本交接文档）。
- **53 与 116 为何不同**：`git status --short` 会把一个完全未跟踪的目录折叠成一条 `?? 目录/`，`-uall`/`git ls-files --others --exclude-standard` 才是逐文件展开数。写入本文档前：72 条状态记录 = 16 修改 + 3 删除 + 53 条未跟踪记录（42 个直接文件 + 11 个折叠目录）；这 11 个目录在 `-uall` 中展开为 74 个文件，所以未跟踪逐文件数为 42 + 74 = 116，记录差为 116 - 53 = 63（11 个目录条目各吃掉了其内部的多个文件）。11 个折叠目录是 `frontend/e2e/`（2 文件）、`src/components/chat/`（12）、`src/components/citations/`（4）、`src/components/common/`（13）、`src/components/graph/`（6）、`src/components/layout/`（4）、`src/components/library/`（5）、`src/hooks/`（1）、`src/mock/`（21）、`src/styles/`（1）、`src/utils/`（5）。**本交接文档写入后**：`docs/ai-records/` 原本已有跟踪文件，不是完全未跟踪目录，所以新增本文档使 `??` 直接文件记录 +1（42→43），默认 status 变为 **73 条**（`??=54`：43 直接文件 + 11 目录）；`-uall` 的未跟踪逐文件数为 **117**（43 + 74），`-uall` 共 **136 行**（16 M + 3 D + 117 ??）。
- 已跟踪改动（19 个文件，`git diff --stat`）：`19 files changed, 3368 insertions(+), 830 deletions(-)`（不含未跟踪文件）。`frontend/package.json`、`frontend/package-lock.json` 无改动；`backend`、`docs/contracts`、`docs/architecture`、`docs/planning`、`sample-data`、`evaluation`、`.github` 无改动。
- 本轮仅在本交接文档中写入内容；没有改源码/测试/Mock/风格配置，未运行测试/构建，也没有重建截图。

### 15.2 逐文件展开的最终工作区状态（写入本文档后重新只读采集）

```text
 M frontend/.env.example
 M frontend/README.md
 M frontend/src/App.tsx
 M frontend/src/api/client.ts
 M frontend/src/api/system.ts
 D frontend/src/components/HealthCard.tsx
 M frontend/src/config.ts
 M frontend/src/index.css
 M frontend/src/layouts/MainLayout.tsx
 M frontend/src/main.tsx
 M frontend/src/pages/ChatPage.tsx
 M frontend/src/pages/DashboardPage.tsx
 M frontend/src/pages/GraphPage.tsx
 M frontend/src/pages/LibraryPage.tsx
 D frontend/src/pages/PlaceholderPage.tsx
 D frontend/src/stores/healthStore.ts
 M frontend/tests/app.test.tsx
 M frontend/tests/setup.ts
 M frontend/vite.config.ts
?? docs/ai-records/stage-06-frontend-actual-contract.md
?? docs/ai-records/stage-06-frontend-summary.md
?? frontend/.gitignore
?? frontend/e2e/helpers.ts
?? frontend/e2e/stage06.spec.ts
?? frontend/playwright.config.ts
?? frontend/public/mock-preview.pdf
?? frontend/src/api/agent.ts
?? frontend/src/api/chat.ts
?? frontend/src/api/citations.ts
?? frontend/src/api/courses.ts
?? frontend/src/api/documents.ts
?? frontend/src/api/graph.ts
?? frontend/src/api/semesters.ts
?? frontend/src/api/sessions.ts
?? frontend/src/api/sse.ts
?? frontend/src/api/tasks.ts
?? frontend/src/components/chat/AgentTracePanel.module.css
?? frontend/src/components/chat/AgentTracePanel.tsx
?? frontend/src/components/chat/ChatInput.module.css
?? frontend/src/components/chat/ChatInput.tsx
?? frontend/src/components/chat/ChatSidebar.module.css
?? frontend/src/components/chat/ChatSidebar.tsx
?? frontend/src/components/chat/KnowledgePanel.module.css
?? frontend/src/components/chat/KnowledgePanel.tsx
?? frontend/src/components/chat/MarkdownRenderer.module.css
?? frontend/src/components/chat/MarkdownRenderer.tsx
?? frontend/src/components/chat/MessageList.module.css
?? frontend/src/components/chat/MessageList.tsx
?? frontend/src/components/citations/CitationDrawer.module.css
?? frontend/src/components/citations/CitationDrawer.tsx
?? frontend/src/components/citations/PdfViewer.module.css
?? frontend/src/components/citations/PdfViewer.tsx
?? frontend/src/components/common/AppErrorBoundary.tsx
?? frontend/src/components/common/ModeBadge.module.css
?? frontend/src/components/common/ModeBadge.tsx
?? frontend/src/components/common/ModeBanner.module.css
?? frontend/src/components/common/ModeBanner.tsx
?? frontend/src/components/common/PrivacyNotice.module.css
?? frontend/src/components/common/PrivacyNotice.tsx
?? frontend/src/components/common/StateViews.module.css
?? frontend/src/components/common/StateViews.tsx
?? frontend/src/components/common/StatusBadge.module.css
?? frontend/src/components/common/StatusBadge.tsx
?? frontend/src/components/common/TaskProgress.module.css
?? frontend/src/components/common/TaskProgress.tsx
?? frontend/src/components/graph/ConceptTimelineDrawer.module.css
?? frontend/src/components/graph/ConceptTimelineDrawer.tsx
?? frontend/src/components/graph/GraphCanvas.module.css
?? frontend/src/components/graph/GraphCanvas.tsx
?? frontend/src/components/graph/GraphLegend.module.css
?? frontend/src/components/graph/GraphLegend.tsx
?? frontend/src/components/layout/Brand.module.css
?? frontend/src/components/layout/Brand.tsx
?? frontend/src/components/layout/PrivacyFooter.module.css
?? frontend/src/components/layout/PrivacyFooter.tsx
?? frontend/src/components/library/CourseFormModal.tsx
?? frontend/src/components/library/FormModal.module.css
?? frontend/src/components/library/SemesterFormModal.tsx
?? frontend/src/components/library/UploadModal.module.css
?? frontend/src/components/library/UploadModal.tsx
?? frontend/src/hooks/useTaskPolling.ts
?? frontend/src/layouts/ChatLayout.module.css
?? frontend/src/layouts/ChatLayout.tsx
?? frontend/src/layouts/MainLayout.module.css
?? frontend/src/mock/data/agent-run.json
?? frontend/src/mock/data/chat-response.json
?? frontend/src/mock/data/citations.json
?? frontend/src/mock/data/courses.json
?? frontend/src/mock/data/document-detail.json
?? frontend/src/mock/data/documents.json
?? frontend/src/mock/data/graph-concepts.json
?? frontend/src/mock/data/graph.json
?? frontend/src/mock/data/health.json
?? frontend/src/mock/data/semesters.json
?? frontend/src/mock/data/session-detail.json
?? frontend/src/mock/data/sessions.json
?? frontend/src/mock/data/settings.json
?? frontend/src/mock/data/sse-events.json
?? frontend/src/mock/data/stats.json
?? frontend/src/mock/data/tasks.json
?? frontend/src/mock/data/upload-response.json
?? frontend/src/mock/fixtures.ts
?? frontend/src/mock/mockApi.ts
?? frontend/src/mock/mockDatabase.ts
?? frontend/src/mock/mockSse.ts
?? frontend/src/pages/ChatPage.module.css
?? frontend/src/pages/DashboardPage.module.css
?? frontend/src/pages/DocumentDetailPage.module.css
?? frontend/src/pages/DocumentDetailPage.tsx
?? frontend/src/pages/GraphPage.module.css
?? frontend/src/pages/LibraryPage.module.css
?? frontend/src/stores/appStore.ts
?? frontend/src/stores/chatStore.ts
?? frontend/src/stores/graphStore.ts
?? frontend/src/stores/libraryStore.ts
?? frontend/src/styles/shared.module.css
?? frontend/src/types/api.ts
?? frontend/src/types/chat.ts
?? frontend/src/types/graph-shared.ts
?? frontend/src/types/graph.ts
?? frontend/src/types/library.ts
?? frontend/src/types/system.ts
?? frontend/src/utils/format.ts
?? frontend/src/utils/graph.ts
?? frontend/src/utils/labels.ts
?? frontend/src/utils/pdf.ts
?? frontend/src/utils/upload.ts
?? frontend/tests/chat.test.tsx
?? frontend/tests/graph.test.tsx
?? frontend/tests/library-forms.test.tsx
?? frontend/tests/markdown.test.tsx
?? frontend/tests/mock-api.test.ts
?? frontend/tests/pdf-viewer.test.tsx
?? frontend/tests/sse.test.ts
?? frontend/tests/ui-states.test.tsx
?? frontend/tests/upload.test.tsx
```

> 写入本交接文档后的实际计数：`git status --porcelain=v1 -uall` 共 136 行（`M=16`、`D=3`、`??=117`）；默认 `git status --porcelain=v1` 共 73 条记录（`M=16`、`D=3`、`??=54`：43 个直接文件 + 11 个折叠目录）。


## 16. 最小兼容性修改建议（均未实施，待队长统一授权）

> 原则：不改现有 UI 视觉、交互、Mock 说明和测试结论；只做真实接口接入必需的局部适配，先确认后端返回形状再获批修改；阶段七/队长统一决定。

| 优先级 | 建议（最小改动） | 原因 / 影响 |
| --- | --- | --- |
| **A（立即联调前必须讨论）** | `DocumentDetailPage.loadDetail` 把 `listDocumentCitations` 从 `Promise.all` 拆出，单独 try/catch；404 仅将引用列表设为空并显示“引用记录接口尚未接入”，保留文档/任务/文本块/版本页面 | `/documents/{id}/citations` 队长当前未实现；当前 `Promise.all` 会让整个详情页失败，影响已具备的详情/文件下载联调。此改动不改变其他 UI。 |
| **B（联调前确认）** | 确认真实 `GET /documents/{id}` 是否包含完整 `versions` 数组。若不包含，在 `DocumentDetailPage` 用已存在的 `listDocumentVersions` 补充（或在 API 适配层合并，兼容无分页返回）；不要改页面版式 | `DocumentDetailPage` 当前仅用 `doc.versions ?? [current]`；真实后端即使有 `/versions` 接口，未调用会只显示当前版本。这是数据缺口，不是 UI 重设计。 |
| **C（任务失败提示稳健性）** | `UploadModal` 对 `Task \| TaskBrief` 使用安全的字段读取（如 `'error_code' in task`）展示失败原因；或确认 `GET /tasks/{id}` 始终返回完整 Task 并包含 `task_type,error_code,error_message` | 现只在 `'task_type' in task` 时读错误字段；若精简 TaskBrief 终态失败则具体原因丢失。该建议不改变 `Task`/`TaskBrief` 模型。 |
| **D（联调确认项，不必改代码）** | 验证上传 201/duplicate 200/duplicate 标志、400 错误信封、202 reindex、tasks 列表/详情形状、`current_version.status/chunk_count/credit/task_type/documents` | 这些前端均已按队长约定适配；若真实返回中 `TaskBrief`/`Task`、`Paginated` 或字段 nullability 不同，优先在后端保持契约或在 API 层适配，不在组件散落修补。 |
| **E（PDF 真实联调条件）** | 用 dev proxy 或真实同源反向代理正确转发 Range；确认真实 PDF 的 200/206、403/404/410、文件尺寸正常；`vite preview` 不能作为 API 代理 | 前端不手动设 Range，使用 PDF.js 内部 Range；若代理不转发 Range 后端会退化为整文件/失败，非前端 types 能解决。 |
| **F（待阶段七）** | 后端提供 `/chat/stream` 等 SSE、sessions、citations、agent runs、graph 接口时，按现有 `types/chat.ts`/`types/graph.ts` 和 `streamChat` 接入；保留 `done` 后置、`page_no`、可选 trust 字段 | 不要用 `/chat` 非流式替代核心流程；`sendChat` 保留为备用。未实现前 Chat/Graph 不可宣称联调。 |
| **G（Mock 修复，需共享 Mock 授权）** | 把共享 `docs/contracts/mock/sse-events.json` 的 `cpt_9f3a2b1c` 统一为 `cpt_9f3a2b1c4d5e6f70`（两处同步后重算哈希）；明确 `rel_e007` 端点方向或证据 quote 哪个正确并修共享 Mock；同步复制到 `frontend/src/mock/data` | 目前造成 Mock 高亮 2/3 匹配和先修证据语义冲突；前端精确匹配/直接展示逻辑正确，不应通过 fuzzy 匹配或反转方向掩盖。改共享文件需队长/授权。 |
| **H（兼容性依赖风险）** | 由队长决定是否批准 AntD 官方 React 19 兼容 patch 或升级；未批准前不改依赖 | 当前运行时 warning 仍存在；不阻断上一轮功能/测试，但正式集成时需统一验证。 |
| **I（版本上传差距）** | 若队长希望前端使用已具备的版本上传能力，后续授权后增加 API 封装和 UI 入口；当前阶段不改 | 前端目前只有版本列表 API 包装（且未调用）与只读版本展示，没有 `POST /documents/{id}/versions` 调用/UI。 |

## 17. 待队长确认事项

1. **`GET /documents/{id}` 的 `versions` 是否随详情返回**（以及详情真实 `current_version_id` 是否等于 `current_version.id`）；如不带，批准在下一轮做 §16-B 的最小接线。
2. **`/documents/{id}/citations` 是否确定未实现/何时可用**；是否批准 §16-A 先把它做可选降级以先联调详情、版本、chunks、任务和文件下载。
3. **`GET /tasks/{id}` 的完整 Task 是否总有 `task_type,error_code,error_message,attempt,created_at`；上传 TaskBrief 是否只有 `id,status,stage?,progress`**；确认 §16-C 的读取兼容处理。
4. **16 条已实现契约路径的逐条清单与 HTTP 状态**（队长报告未逐条列出）；确认 `/system/settings`、`/documents/{id}/tasks`、`/documents/{id}/reindex`、`/documents/{id}/versions`、文件下载端点均在已实现范围。
5. **阶段 5.5 字段**：`semantic_support` 当前在真实响应中挂在哪个对象/哪个字段？`citation_status/evidence_supported/invalid_citations` 是否进入 `/chat/stream` done、`GET /citations/{id}`、`ChatMessage`？请正式补契约后，再判断是否需要前端适配（当前均为可选读取）。
6. **Mock 高亮/先修语义**：是否统一 `cpt_...` ID、如何修 `rel_e007`；此问题已确认只影响 Mock/示例数据，但影响演示真实性。另请确认旧 summary 的“doc id 不匹配”表述以本文件为准（旧文件本轮未改）。
7. **PDF Range**：真实文件端点是否按契约支持 206 与 404/410；真实联调时用哪个 dev 代理/同源部署地址；`VITE_API_BASE_URL` 是相对 `/api/v1` 还是完整 origin（前端两种均能生成 URL，但 PDF 的代理需正确配置）。
8. **上传任务失败/取消后的 UX**：UploadModal 取消任务只提示“可稍后重新索引”而无直接重试按钮；是否需要阶段七补入口（非本轮）。
9. **新版本上传**：后端已有 `POST /documents/{id}/versions`，前端没有调用/入口；是否属于下一轮范围。
10. **AntD 5 + React 19** 是否批准依赖级兼容处理（未批准前保持不变）。

## 18. Git 状态与操作声明

- `git branch --show-current` → `feature/frontend-workspace`；`git rev-parse HEAD` → `1a02b01a54da22e1674bbc824d57f57fd40551b8`。
- 本轮未运行 `git add/commit/push/merge/rebase/reset/restore/stash/clean`、未切换/删除分支、未建 PR；只运行只读 `git branch/rev-parse/status/diff/ls-files`（带 `--no-optional-locks` 时避免状态锁），以及读取源码/哈希/版本。
- 本轮未修改前端业务代码、页面、样式、测试、Mock、公共契约、依赖、package*.json、后端或其他成员文件；未构建/重跑测试/生成截图。**唯一写入文件是本交接文档**（`docs/ai-records/stage-06-frontend-actual-contract.md`）。
- 前一轮（初步验收前）的 97 项 Vitest、5 项 Playwright、生产构建结果来自旧记录；**本轮没有重新执行**，不把它们描述为本轮新验证。真实后端/联调状态以队长后续统一安排为准。
