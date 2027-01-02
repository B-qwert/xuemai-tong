import type { ISODate, ISODateTime, Paginated } from '@/types/api';

export type TermNo = 1 | 2 | 3;
export type DocType = 'slide' | 'note' | 'paper' | 'exercise' | 'other';
export type DocumentStatus = 'pending' | 'parsing' | 'chunking' | 'embedding' | 'ready' | 'failed';
export type TaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled';
export type TaskType = 'ingest' | 'reindex' | 'concept_extract' | 'graph_build';
/**
 * 已知契约阶段 + 安全兜底 `unknown`。
 * 后端可能暂时返回 parsing/chunking/embedding 等别名，统一在 API/展示层归一化；
 * 尚未知的阶段不猜测含义，统一展示为“其他处理阶段”。
 */
export type TaskStage = 'parse' | 'clean' | 'chunk' | 'embed' | 'persist' | 'unknown';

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
  /**
   * 该版本**自己**当前处理任务的状态；无任务记录时为 `null`/缺失。
   *
   * ★ 阶段六发布前新增（最小兼容方案）：
   *   `status` 只描述版本所处阶段，无法区分"正在分块"与"分块已完成、
   *   等待建立索引"。阶段六不做真实 embedding，版本会停在 `chunking`，
   *   前端必须结合本字段才能正确展示（见 `docStatusDisplay()`）。
   *
   *   只反映本版本的任务，不使用其他版本的历史任务。
   */
  current_task_status?: TaskStatus | null;
  /** 可选防御字段：若后端将来返回，已删除/不可用版本不得成为历史范围候选。 */
  deleted_at?: ISODateTime | null;
  is_available?: boolean | null;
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
  /** 当前资料关联的自足式学习网页摘要；导入的“学习网页”占位资料没有 current_version。 */
  study_site?: StudySiteSummary | null;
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

/** 资料学习网页（study-sites）契约类型，对应 docs/contracts/openapi.yaml。 */
export type StudySiteOrigin = 'generated' | 'imported';
/** 预留 source_type；本期只支持 document。 */
export type StudySiteSourceType = 'document' | 'video';

export interface StudySiteSummary {
  id: string;
  document_id: string;
  title: string;
  origin: StudySiteOrigin;
  source_type: StudySiteSourceType;
  pipeline_version: string;
  source_sha256: string;
  generated_at: ISODateTime;
  section_count: number;
  knowledge_count: number;
  question_count: number;
  asset_count: number;
  /** 最初生成该页面消耗的模型调用次数；本次请求的调用次数见响应外层 llm_calls。 */
  llm_calls: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface StudySiteGenerationResponse {
  site: StudySiteSummary;
  /** 本次是否直接复用已有缓存（true 时本次 llm_calls 必为 0）。 */
  cache_hit: boolean;
  llm_calls: number;
  message: string;
}

export interface StudySiteImportResponse extends StudySiteGenerationResponse {
  /** 同一用户已有相同 源文件哈希 + 流水线版本 的页面时为 true，不重复创建。 */
  duplicate: boolean;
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
  document_id?: string | null;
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

/** OpenAPI DocumentUpdate：仅标题、类型与说明可编辑，不允许改课程/学期。 */
export interface DocumentUpdate {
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
  /** 最终契约新增：引用的版本身份与读取时版本角色。 */
  version_id?: string | null;
  is_current?: boolean | null;
}

export type Page<T> = Paginated<T>;
