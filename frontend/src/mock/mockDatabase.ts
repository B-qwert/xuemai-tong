/**
 * 前端 Mock 内存数据库（仅开发/演示/测试）。
 *
 * 初始数据全部来自 docs/contracts/mock 的只读样例。新增、编辑、删除、上传与任务推进
 * 只影响当前页面内存，清楚标记为“模拟”，不会伪装成真实后端已处理。
 */

import { fixtures } from '@/mock/fixtures';
import type { ApiError, Paginated } from '@/types/api';
import type {
  AgentRun,
  ChatRequest,
  ChatMessage,
  CitationDetail,
  CitationSummary,
  SessionDetail,
  SessionSummary,
} from '@/types/chat';
import type { HistoryScope } from '@/types/history';
import type {
  Concept,
  ConceptDetail,
  ConceptTimeline,
  GraphResponse,
  GraphRootType,
  RelationDetail,
} from '@/types/graph';
import type { HealthResponse } from '@/types/health';
import type {
  Chunk,
  Course,
  DocType,
  DocumentCitationItem,
  DocumentDetail,
  DocumentListItem,
  DocumentStatus,
  DocumentVersionSummary,
  ReindexResponse,
  Semester,
  Task,
  UploadResponse,
} from '@/types/library';
import type { SystemSettings, SystemStats } from '@/types/system';
import { STRUCTURAL_RELATIONS } from '@/utils/graph';
import {
  getFileExtension,
  isAllowedUploadExt,
  normalizeTitleFromFile,
  validateUploadFile,
} from '@/utils/upload';

export interface MockRequest {
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  url: string;
  params?: Record<string, unknown>;
  data?: unknown;
  signal?: AbortSignal;
  timeout?: number;
  onUploadProgress?: (event: { loaded: number; total?: number }) => void;
}

export interface MockStreamRecord {
  sessionId: string;
  userMessage: ChatMessage;
  assistantMessage: ChatMessage;
  run: AgentRun;
  citations?: CitationDetail[];
}

export interface MockSelectedHistoryVersion {
  document_id: string;
  document_title: string;
  course_id: string;
  course_name: string | null;
  semester_id: string | null;
  semester_name: string | null;
  doc_type: DocType;
  version_id: string;
  version_no: number;
  file_name: string;
  file_ext: string;
  created_at: string | null;
  ready_at: string | null;
  is_current: boolean;
}

const DOC_TYPES: DocType[] = ['slide', 'note', 'paper', 'exercise', 'other'];
const ROOT_TYPES: GraphRootType[] = ['semester', 'course', 'document', 'concept', 'overview'];
const MOCK_CHAT_STORAGE_KEY = 'xuemai-mock-chat-runtime-v1';

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function fail(
  status: number,
  code: string,
  message: string,
  details?: Record<string, unknown>,
): never {
  const error: ApiError = { code, message, status };
  if (details) error.details = details;
  throw error;
}

function abortError(): ApiError {
  return { code: 'ABORTED', message: '请求已取消。' };
}

function queryString(params: Record<string, unknown> | undefined, key: string): string | undefined {
  const value = params?.[key];
  if (typeof value === 'string' && value.length > 0) return value;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return undefined;
}

function queryNumber(params: Record<string, unknown> | undefined, key: string): number | undefined {
  const value = params?.[key];
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return undefined;
}

function queryBoolean(
  params: Record<string, unknown> | undefined,
  key: string,
): boolean | undefined {
  const value = params?.[key];
  if (typeof value === 'boolean') return value;
  if (value === 'true') return true;
  if (value === 'false') return false;
  return undefined;
}

function pageParams(params: Record<string, unknown> | undefined): {
  page: number;
  pageSize: number;
} {
  const rawPage = queryNumber(params, 'page') ?? 1;
  const rawSize = queryNumber(params, 'page_size') ?? 20;
  return {
    page: Math.max(1, Math.trunc(rawPage)),
    pageSize: Math.max(1, Math.min(100, Math.trunc(rawSize) || 20)),
  };
}

function paginate<T>(items: T[], params: Record<string, unknown> | undefined): Paginated<T> {
  const { page, pageSize } = pageParams(params);
  const start = (page - 1) * pageSize;
  return {
    items: clone(items.slice(start, start + pageSize)),
    total: items.length,
    page,
    page_size: pageSize,
    total_pages: Math.ceil(items.length / pageSize),
  };
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function uniqueId(prefix: string, counter: number): string {
  return `${prefix}_mock_${Date.now().toString(36)}_${counter}`;
}

export class MockDatabase {
  private semesters: Semester[];
  private courses: Course[];
  private documents: DocumentListItem[];
  private versionsByDoc = new Map<string, DocumentVersionSummary[]>();
  private documentExtras = new Map<string, { concept_count: number; citation_count: number }>();
  private dynamicTasks = new Map<string, Task>();
  private taskPolls = new Map<string, number>();
  private staticTasks: Task[];
  private sessions: SessionSummary[];
  private sessionMessages = new Map<string, ChatMessage[]>();
  private citations = new Map<string, CitationDetail>();
  private runs = new Map<string, AgentRun>();
  private documentCitations = new Map<string, DocumentCitationItem[]>();
  private chunks = new Map<string, Chunk[]>();
  private stats: SystemStats;
  private settings: SystemSettings;
  private graph: GraphResponse;
  private concepts: Paginated<Concept>;
  private conceptDetail: ConceptDetail;
  private timeline: ConceptTimeline;
  private relationDetail: RelationDetail;
  private counter = 0;

  constructor() {
    this.semesters = clone(fixtures.semesters.items);
    this.courses = clone(fixtures.courses.items);
    this.documents = clone(fixtures.documents.items);
    this.sessions = clone(fixtures.sessions.items);
    this.stats = clone(fixtures.stats);
    this.settings = clone(fixtures.settings);
    this.graph = clone({ elements: fixtures.graph.elements, meta: fixtures.graph.meta });
    this.concepts = clone(fixtures.graphConcepts.concepts);
    this.conceptDetail = clone(fixtures.graphConcepts.concept_detail);
    this.timeline = clone(fixtures.graphConcepts.timeline);
    this.relationDetail = clone(fixtures.graphConcepts.relation_detail);
    this.staticTasks = clone(Object.values(fixtures.tasks));

    for (const doc of this.documents) {
      if (doc.id === fixtures.documentDetail.id) {
        this.versionsByDoc.set(
          doc.id,
          clone(
            fixtures.documentDetail.versions ?? (doc.current_version ? [doc.current_version] : []),
          ),
        );
        this.documentExtras.set(doc.id, {
          concept_count: fixtures.documentDetail.concept_count ?? 0,
          citation_count: fixtures.documentDetail.citation_count ?? 0,
        });
      } else if (doc.current_version) {
        this.versionsByDoc.set(doc.id, [clone(doc.current_version)]);
      }
    }

    for (const session of this.sessions) {
      this.sessionMessages.set(
        session.id,
        session.id === fixtures.sessionDetail.id
          ? clone(fixtures.sessionDetail.messages ?? [])
          : [],
      );
    }

    for (const citation of fixtures.chatResponse.citations) {
      this.citations.set(citation.id, clone(citation));
    }
    this.citations.set(fixtures.citations.detail.id, clone(fixtures.citations.detail));
    this.citations.set(
      fixtures.citations.invalid_variant.id,
      clone(fixtures.citations.invalid_variant),
    );
    this.documentCitations.set(
      fixtures.documentDetail.id,
      clone(fixtures.citations.document_citations.items),
    );

    this.runs.set(fixtures.agentRuns.run.id, clone(fixtures.agentRuns.run));
    this.runs.set(fixtures.agentRuns.run_with_retry.id, clone(fixtures.agentRuns.run_with_retry));
    this.runs.set(fixtures.agentRuns.run_degraded.id, clone(fixtures.agentRuns.run_degraded));
    this.runs.set(fixtures.chatResponse.agent_run.id, clone(fixtures.chatResponse.agent_run));

    // 仅把现有时间线中已有的 chunk_id / 文本 / 页码 / 章节转为文本块视图，不新增内容。
    for (const sem of this.timeline.timeline) {
      for (const courseItem of sem.courses) {
        for (const docItem of courseItem.documents) {
          const list = this.chunks.get(docItem.document.id) ?? [];
          for (const occurrence of docItem.occurrences) {
            list.push({
              id: occurrence.chunk_id,
              chunk_index: list.length,
              chunk_type: 'child',
              parent_id: null,
              content: occurrence.quote,
              char_count: occurrence.quote.length,
              page_start: occurrence.page ?? null,
              page_end: occurrence.page ?? null,
              para_start: null,
              para_end: null,
              section_path: occurrence.section ?? null,
            });
          }
          this.chunks.set(docItem.document.id, list);
        }
      }
    }
    this.restoreMockChatState();
  }

  /**
   * 仅 Mock 模式用 sessionStorage 恢复当前标签页的模拟会话，便于验收刷新恢复。
   * 真实模式会话只走真实后端，绝不写入浏览器存储；测试模式不读写持久状态。
   */
  private restoreMockChatState(): void {
    if (
      import.meta.env.MODE === 'test' ||
      typeof window === 'undefined' ||
      typeof window.sessionStorage === 'undefined'
    ) {
      return;
    }
    try {
      const raw = window.sessionStorage.getItem(MOCK_CHAT_STORAGE_KEY);
      if (!raw) return;
      const parsed: unknown = JSON.parse(raw);
      if (!isRecord(parsed)) return;
      if (Array.isArray(parsed.sessions) && parsed.sessions.length > 0) {
        this.sessions = clone(parsed.sessions as SessionSummary[]);
      }
      if (Array.isArray(parsed.sessionMessages)) {
        this.sessionMessages = new Map(parsed.sessionMessages as Array<[string, ChatMessage[]]>);
      }
      if (Array.isArray(parsed.runs)) {
        this.runs = new Map(parsed.runs as Array<[string, AgentRun]>);
      }
      if (Array.isArray(parsed.citations)) {
        // 历史范围 Mock 场景生成的新引用也属于当前标签页的模拟会话；
        // 不持久化它会让刷新后的旧消息引用 404，看起来像真实引用失效。
        this.citations = new Map(parsed.citations as Array<[string, CitationDetail]>);
      }
      if (typeof parsed.counter === 'number' && Number.isFinite(parsed.counter)) {
        this.counter = Math.max(this.counter, Math.floor(parsed.counter));
      }
    } catch {
      // 被禁用或损坏的 Mock 持久状态不影响当前页；继续使用原始只读样例。
    }
  }

  private persistMockChatState(): void {
    if (
      import.meta.env.MODE === 'test' ||
      typeof window === 'undefined' ||
      typeof window.sessionStorage === 'undefined'
    ) {
      return;
    }
    try {
      window.sessionStorage.setItem(
        MOCK_CHAT_STORAGE_KEY,
        JSON.stringify({
          sessions: this.sessions,
          sessionMessages: Array.from(this.sessionMessages.entries()),
          runs: Array.from(this.runs.entries()),
          citations: Array.from(this.citations.entries()),
          counter: this.counter,
        }),
      );
    } catch {
      // 配额/隐私模式失败时退回纯内存 Mock；不影响真实模式。
    }
  }

  nextId(prefix: string): string {
    this.counter += 1;
    return uniqueId(prefix, this.counter);
  }

  private now(): string {
    return new Date().toISOString();
  }

  private bumpStat(
    key: 'semesters' | 'courses' | 'documents' | 'document_versions' | 'sessions' | 'messages',
    delta: number,
  ): void {
    const current = this.stats[key];
    if (typeof current === 'number') this.stats[key] = Math.max(0, current + delta);
  }

  private findSemester(id: string): Semester {
    const semester = this.semesters.find((item) => item.id === id);
    if (!semester) fail(404, 'SEMESTER_NOT_FOUND', '学期不存在。', { semester_id: id });
    return semester;
  }

  private findCourse(id: string): Course {
    const course = this.courses.find((item) => item.id === id);
    if (!course) fail(404, 'COURSE_NOT_FOUND', '课程不存在。', { course_id: id });
    return course;
  }

  private findDocument(id: string): DocumentListItem {
    const doc = this.documents.find((item) => item.id === id && !item.deleted_at);
    if (!doc) fail(404, 'DOCUMENT_NOT_FOUND', '资料不存在或已删除。', { document_id: id });
    return doc;
  }

  private findSession(id: string): SessionSummary {
    const session = this.sessions.find((item) => item.id === id);
    if (!session) fail(404, 'SESSION_NOT_FOUND', '会话不存在或已删除。', { session_id: id });
    return session;
  }

  private detailOf(doc: DocumentListItem): DocumentDetail {
    const versions =
      this.versionsByDoc.get(doc.id) ?? (doc.current_version ? [doc.current_version] : []);
    const extra = this.documentExtras.get(doc.id);
    return {
      ...clone(doc),
      current_version_id: doc.current_version?.id ?? null,
      versions: clone(versions),
      concept_count: extra?.concept_count ?? 0,
      citation_count: extra?.citation_count ?? this.documentCitations.get(doc.id)?.length ?? 0,
    };
  }

  private setVersionStatus(
    documentId: string,
    status: DocumentStatus,
    message: string | null = null,
  ): void {
    const doc = this.documents.find((item) => item.id === documentId);
    if (!doc || !doc.current_version) return;
    const now = this.now();
    doc.current_version.status = status;
    if (status === 'failed') doc.current_version.error_message = message;
    if (status === 'pending') doc.current_version.error_message = null;
    if (status === 'ready') {
      doc.current_version.error_message = null;
      doc.current_version.ready_at = now;
    }
    doc.updated_at = now;
    const versions = this.versionsByDoc.get(documentId);
    const version = versions?.find((item) => item.id === doc.current_version?.id);
    if (version) {
      version.status = status;
      if (status === 'failed') version.error_message = message;
      if (status === 'pending') version.error_message = null;
      if (status === 'ready') {
        version.error_message = null;
        version.ready_at = now;
      }
    }
  }

  private createTask(documentId: string, versionId: string, taskType: Task['task_type']): Task {
    const now = this.now();
    const task: Task = {
      id: this.nextId('task'),
      status: 'queued',
      stage: null,
      progress: 0,
      version_id: versionId,
      document_id: documentId,
      task_type: taskType,
      attempt: 1,
      error_code: null,
      error_message: null,
      meta: null,
      created_at: now,
      started_at: null,
      finished_at: null,
    };
    this.dynamicTasks.set(task.id, task);
    this.taskPolls.set(task.id, 0);
    return task;
  }

  private advanceTask(task: Task): Task {
    if (task.status === 'queued' || task.status === 'running') {
      const poll = (this.taskPolls.get(task.id) ?? 0) + 1;
      this.taskPolls.set(task.id, poll);
      const now = this.now();
      if (poll === 1) {
        task.status = 'running';
        task.stage = 'parse';
        task.progress = 20;
        task.started_at = now;
        if (task.document_id) this.setVersionStatus(task.document_id, 'parsing');
      } else if (poll === 2) {
        task.stage = 'chunk';
        task.progress = 50;
        if (task.document_id) this.setVersionStatus(task.document_id, 'chunking');
      } else if (poll === 3) {
        task.stage = 'embed';
        task.progress = 80;
        if (task.document_id) this.setVersionStatus(task.document_id, 'embedding');
      } else {
        task.status = 'succeeded';
        task.stage = 'persist';
        task.progress = 100;
        task.finished_at = now;
        task.meta = { simulated: true };
        if (task.document_id) {
          this.setVersionStatus(task.document_id, 'ready');
          const doc = this.documents.find((item) => item.id === task.document_id);
          if (doc?.current_version && doc.current_version.chunk_count === 0) {
            // Mock 任务完成仅用于展示处理状态；不把样例当作真实解析结果。
            doc.current_version.chunk_count = 0;
          }
        }
      }
    }
    return task;
  }

  // ---------------------------------------------------------------------------
  // System
  // ---------------------------------------------------------------------------

  listHealth(): HealthResponse {
    return clone(fixtures.health.ok);
  }

  getStats(): SystemStats {
    return clone(this.stats);
  }

  getSettings(): SystemSettings {
    return clone(this.settings);
  }

  // ---------------------------------------------------------------------------
  // Semesters / courses
  // ---------------------------------------------------------------------------

  listSemesters(params: Record<string, unknown> | undefined): Paginated<Semester> {
    const keyword = queryString(params, 'keyword')?.toLowerCase();
    const items = this.semesters.filter(
      (item) => !keyword || item.name.toLowerCase().includes(keyword),
    );
    return paginate(items, params);
  }

  getSemester(id: string): Semester {
    return clone(this.findSemester(id));
  }

  createSemester(payload: Record<string, unknown>): Semester {
    const name = text(payload.name);
    const academicYear = text(payload.academic_year);
    const termNo = Number(payload.term_no);
    if (!name || name.length > 100)
      fail(400, 'VALIDATION_ERROR', '学期名称不能为空且不超过 100 个字符。');
    if (!/^\d{4}-\d{4}$/.test(academicYear))
      fail(400, 'VALIDATION_ERROR', '学年格式应为 YYYY-YYYY。');
    if (![1, 2, 3].includes(termNo)) fail(400, 'VALIDATION_ERROR', '学期类型必须为 1、2 或 3。');
    if (this.semesters.some((item) => item.academic_year === academicYear && item.name === name)) {
      fail(409, 'SEMESTER_NAME_EXISTS', '同学年下已存在同名学期。', { name });
    }
    const now = this.now();
    const semester: Semester = {
      id: this.nextId('sem'),
      name,
      academic_year: academicYear,
      term_no: termNo as Semester['term_no'],
      start_date: text(payload.start_date) || null,
      end_date: text(payload.end_date) || null,
      note: text(payload.note) || null,
      course_count: 0,
      document_count: 0,
      created_at: now,
      updated_at: now,
    };
    this.semesters.unshift(semester);
    this.bumpStat('semesters', 1);
    return clone(semester);
  }

  updateSemester(id: string, payload: Record<string, unknown>): Semester {
    const semester = this.findSemester(id);
    if ('name' in payload) {
      const name = text(payload.name);
      if (!name || name.length > 100)
        fail(400, 'VALIDATION_ERROR', '学期名称不能为空且不超过 100 个字符。');
      if (
        this.semesters.some(
          (item) =>
            item.id !== id && item.academic_year === semester.academic_year && item.name === name,
        )
      ) {
        fail(409, 'SEMESTER_NAME_EXISTS', '同学年下已存在同名学期。', { name });
      }
      semester.name = name;
    }
    for (const key of ['start_date', 'end_date'] as const) {
      if (key in payload) {
        const value = text(payload[key]);
        semester[key] = value || null;
      }
    }
    if ('note' in payload) semester.note = text(payload.note) || null;
    semester.updated_at = this.now();
    return clone(semester);
  }

  deleteSemester(id: string): void {
    const semester = this.findSemester(id);
    if (semester.course_count > 0 || this.courses.some((item) => item.semester_id === id)) {
      fail(409, 'SEMESTER_HAS_COURSES', '该学期下仍有课程，请先删除课程。', {
        course_count: Math.max(
          semester.course_count,
          this.courses.filter((c) => c.semester_id === id).length,
        ),
      });
    }
    this.semesters = this.semesters.filter((item) => item.id !== id);
    this.bumpStat('semesters', -1);
  }

  listCourses(params: Record<string, unknown> | undefined): Paginated<Course> {
    const semesterId = queryString(params, 'semester_id');
    const keyword = queryString(params, 'keyword')?.toLowerCase();
    const items = this.courses.filter((item) => {
      if (semesterId && item.semester_id !== semesterId) return false;
      if (!keyword) return true;
      return (
        item.name.toLowerCase().includes(keyword) ||
        (item.teacher ?? '').toLowerCase().includes(keyword) ||
        (item.code ?? '').toLowerCase().includes(keyword)
      );
    });
    return paginate(items, params);
  }

  getCourse(id: string): Course {
    return clone(this.findCourse(id));
  }

  createCourse(payload: Record<string, unknown>): Course {
    const semester = this.findSemester(text(payload.semester_id));
    const name = text(payload.name);
    if (!name || name.length > 100)
      fail(400, 'VALIDATION_ERROR', '课程名称不能为空且不超过 100 个字符。');
    if (this.courses.some((item) => item.semester_id === semester.id && item.name === name)) {
      fail(409, 'COURSE_NAME_EXISTS', '该学期下已存在同名课程。', { name });
    }
    const credit = payload.credit;
    if (credit !== undefined && credit !== null && credit !== '') {
      const value = Number(credit);
      if (!Number.isFinite(value) || value <= 0 || value > 20) {
        fail(400, 'VALIDATION_ERROR', '学分必须大于 0 且不超过 20。');
      }
    }
    const now = this.now();
    const course: Course = {
      id: this.nextId('crs'),
      semester_id: semester.id,
      semester_name: semester.name,
      name,
      code: text(payload.code) || null,
      teacher: text(payload.teacher) || null,
      credit: credit === undefined || credit === null || credit === '' ? null : Number(credit),
      sort_order: Number.isFinite(Number(payload.sort_order)) ? Number(payload.sort_order) : 0,
      description: text(payload.description) || null,
      document_count: 0,
      concept_count: 0,
      created_at: now,
      updated_at: now,
    };
    this.courses.push(course);
    semester.course_count += 1;
    this.bumpStat('courses', 1);
    return clone(course);
  }

  updateCourse(id: string, payload: Record<string, unknown>): Course {
    const course = this.findCourse(id);
    if ('name' in payload) {
      const name = text(payload.name);
      if (!name || name.length > 100)
        fail(400, 'VALIDATION_ERROR', '课程名称不能为空且不超过 100 个字符。');
      if (
        this.courses.some(
          (item) => item.id !== id && item.semester_id === course.semester_id && item.name === name,
        )
      ) {
        fail(409, 'COURSE_NAME_EXISTS', '该学期下已存在同名课程。', { name });
      }
      course.name = name;
    }
    for (const key of ['code', 'teacher', 'description'] as const) {
      if (key in payload) course[key] = text(payload[key]) || null;
    }
    if ('credit' in payload) {
      const value = Number(payload.credit);
      if (!Number.isFinite(value) || value <= 0 || value > 20) {
        fail(400, 'VALIDATION_ERROR', '学分必须大于 0 且不超过 20。');
      }
      course.credit = value;
    }
    if ('sort_order' in payload && Number.isFinite(Number(payload.sort_order))) {
      course.sort_order = Number(payload.sort_order);
    }
    course.updated_at = this.now();
    return clone(course);
  }

  deleteCourse(id: string): void {
    const course = this.findCourse(id);
    if (course.document_count && course.document_count > 0) {
      fail(409, 'COURSE_HAS_DOCUMENTS', '该课程下仍有资料，请先删除资料。', {
        document_count: course.document_count,
      });
    }
    const hasDocs = this.documents.some((item) => item.course_id === id && !item.deleted_at);
    if (hasDocs) fail(409, 'COURSE_HAS_DOCUMENTS', '该课程下仍有资料，请先删除资料。');
    this.courses = this.courses.filter((item) => item.id !== id);
    const semester = this.semesters.find((item) => item.id === course.semester_id);
    if (semester) semester.course_count = Math.max(0, semester.course_count - 1);
    this.bumpStat('courses', -1);
  }

  // ---------------------------------------------------------------------------
  // Documents / tasks
  // ---------------------------------------------------------------------------

  listDocuments(params: Record<string, unknown> | undefined): Paginated<DocumentListItem> {
    const semesterId = queryString(params, 'semester_id');
    const courseId = queryString(params, 'course_id');
    const docType = queryString(params, 'doc_type');
    const status = queryString(params, 'status');
    const keyword = queryString(params, 'keyword')?.toLowerCase();
    const includeDeleted = queryBoolean(params, 'include_deleted') === true;
    let items = this.documents.filter((item) => {
      if (!includeDeleted && item.deleted_at) return false;
      if (semesterId && item.semester_id !== semesterId) return false;
      if (courseId && item.course_id !== courseId) return false;
      if (docType && item.doc_type !== docType) return false;
      if (status && item.current_version?.status !== status) return false;
      if (keyword) {
        const haystack =
          `${item.title} ${item.course_name ?? ''} ${item.semester_name ?? ''}`.toLowerCase();
        if (!haystack.includes(keyword)) return false;
      }
      return true;
    });
    const sort = queryString(params, 'sort') ?? 'created_at:desc';
    const [field, direction] = sort.split(':');
    if (field === 'title') {
      items = [...items].sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'));
    } else {
      const key: 'created_at' | 'updated_at' = field === 'updated_at' ? 'updated_at' : 'created_at';
      items = [...items].sort((a, b) => a[key].localeCompare(b[key]));
    }
    if (direction !== 'asc') items.reverse();
    return paginate(items, params);
  }

  getDocument(id: string): DocumentDetail {
    return this.detailOf(this.findDocument(id));
  }

  updateDocument(id: string, payload: Record<string, unknown>): DocumentListItem {
    const doc = this.findDocument(id);
    if ('title' in payload) {
      const title = text(payload.title);
      if (!title || title.length > 200)
        fail(400, 'VALIDATION_ERROR', '资料标题不能为空且不超过 200 个字符。');
      doc.title = title;
    }
    if ('doc_type' in payload) {
      const type = text(payload.doc_type);
      if (!DOC_TYPES.includes(type as DocType)) fail(400, 'VALIDATION_ERROR', '资料类型不合法。');
      doc.doc_type = type as DocType;
    }
    if ('description' in payload) {
      const description = text(payload.description);
      if (description.length > 1000) fail(400, 'VALIDATION_ERROR', '资料说明不超过 1000 个字符。');
      doc.description = description || null;
    }
    doc.updated_at = this.now();
    return clone(doc);
  }

  uploadDocument(data: unknown): UploadResponse {
    if (typeof FormData === 'undefined' || !(data instanceof FormData)) {
      fail(400, 'VALIDATION_ERROR', '上传请求必须为 multipart/form-data。');
    }
    const fileValue = data.get('file');
    if (
      !fileValue ||
      typeof fileValue === 'string' ||
      typeof (fileValue as File).name !== 'string' ||
      typeof (fileValue as File).size !== 'number'
    ) {
      fail(400, 'VALIDATION_ERROR', '请选择要上传的文件。');
    }
    const file = fileValue as File;
    const courseId = text(data.get('course_id'));
    const course = this.findCourse(courseId);
    if (!isAllowedUploadExt(getFileExtension(file.name))) {
      fail(415, 'UNSUPPORTED_FORMAT', '仅支持 pdf、docx、md、txt 格式。', {
        received_ext: getFileExtension(file.name) ?? '',
      });
    }
    const maxMb = this.settings.limits?.max_upload_mb ?? 50;
    const validation = validateUploadFile({ name: file.name, size: file.size }, maxMb);
    if (validation) {
      if (validation.includes('超过限制')) {
        fail(413, 'FILE_TOO_LARGE', validation, { max_mb: maxMb });
      }
      fail(400, 'VALIDATION_ERROR', validation);
    }
    const duplicate = this.documents.find(
      (item) =>
        !item.deleted_at &&
        item.current_version?.file_name === file.name &&
        item.current_version.file_size === file.size,
    );
    if (duplicate && duplicate.current_version) {
      return {
        document: {
          id: duplicate.id,
          title: duplicate.title,
          course_id: duplicate.course_id,
          doc_type: duplicate.doc_type,
          version_count: duplicate.version_count,
        },
        version: clone(duplicate.current_version),
        task: null,
        duplicate: true,
        message: '该文件已存在于文档库中（模拟哈希去重）。',
      };
    }
    const requestedTitle = text(data.get('title'));
    const title = (requestedTitle || normalizeTitleFromFile(file.name)).slice(0, 200);
    if (!title) fail(400, 'VALIDATION_ERROR', '资料标题不能为空。');
    const typeRaw = text(data.get('doc_type')) || 'other';
    if (!DOC_TYPES.includes(typeRaw as DocType)) fail(400, 'VALIDATION_ERROR', '资料类型不合法。');
    const description = text(data.get('description')).slice(0, 1000);
    const ext = getFileExtension(file.name) as DocumentVersionSummary['file_ext'];
    const now = this.now();
    const docId = this.nextId('doc');
    const versionId = this.nextId('ver');
    const semester = this.semesters.find((item) => item.id === course.semester_id);
    const version: DocumentVersionSummary = {
      id: versionId,
      version_no: 1,
      file_name: file.name,
      file_ext: ext,
      file_size: file.size,
      status: 'pending',
      page_count: null,
      chunk_count: 0,
      parent_chunk_count: 0,
      char_count: null,
      parser_version: null,
      error_message: null,
      created_at: now,
      ready_at: null,
    };
    const doc: DocumentListItem = {
      id: docId,
      course_id: course.id,
      course_name: course.name,
      semester_id: course.semester_id,
      semester_name: semester?.name ?? '',
      title,
      doc_type: typeRaw as DocType,
      description: description || null,
      version_count: 1,
      current_version: clone(version),
      deleted_at: null,
      created_at: now,
      updated_at: now,
    };
    this.documents.unshift(doc);
    this.versionsByDoc.set(docId, [clone(version)]);
    this.documentExtras.set(docId, { concept_count: 0, citation_count: 0 });
    this.documentCitations.set(docId, []);
    this.chunks.set(docId, []);
    course.document_count = (course.document_count ?? 0) + 1;
    if (semester) semester.document_count += 1;
    this.bumpStat('documents', 1);
    this.bumpStat('document_versions', 1);
    const task = this.createTask(docId, versionId, 'ingest');
    return {
      document: {
        id: doc.id,
        title: doc.title,
        course_id: doc.course_id,
        doc_type: doc.doc_type,
        version_count: doc.version_count,
      },
      version: clone(version),
      task: {
        id: task.id,
        status: task.status,
        stage: task.stage ?? null,
        progress: task.progress,
      },
      duplicate: false,
    };
  }

  /** Mock 上传新版本：仅接收 file；成功返回 UploadResponse（含任务），重复文件为 409。 */
  uploadDocumentVersion(id: string, data: unknown): UploadResponse {
    const doc = this.findDocument(id);
    if (typeof FormData === 'undefined' || !(data instanceof FormData)) {
      fail(400, 'VALIDATION_ERROR', '上传请求必须为 multipart/form-data。');
    }
    const fileValue = data.get('file');
    if (
      !fileValue ||
      typeof fileValue === 'string' ||
      typeof (fileValue as File).name !== 'string' ||
      typeof (fileValue as File).size !== 'number'
    ) {
      fail(400, 'VALIDATION_ERROR', '请选择要上传的文件。');
    }
    const file = fileValue as File;
    if (!isAllowedUploadExt(getFileExtension(file.name))) {
      fail(415, 'UNSUPPORTED_FORMAT', '仅支持 pdf、docx、md、txt 格式。', {
        received_ext: getFileExtension(file.name) ?? '',
      });
    }
    const maxMb = this.settings.limits?.max_upload_mb ?? 50;
    const validation = validateUploadFile({ name: file.name, size: file.size }, maxMb);
    if (validation) {
      if (validation.includes('超过限制')) {
        fail(413, 'FILE_TOO_LARGE', validation, { max_mb: maxMb });
      }
      fail(400, 'VALIDATION_ERROR', validation);
    }
    const versions = this.versionsByDoc.get(id) ?? [];
    const duplicate = versions.find(
      (item) => item.file_name === file.name && item.file_size === file.size,
    );
    if (duplicate) {
      fail(409, 'DUPLICATE_FILE', '该文件版本已存在于这份资料中（Mock 模拟去重）。', {
        existing_document_id: id,
        existing_version_id: duplicate.id,
      });
    }
    const ext = getFileExtension(file.name) as DocumentVersionSummary['file_ext'];
    const now = this.now();
    const version: DocumentVersionSummary = {
      id: this.nextId('ver'),
      version_no: Math.max(0, ...versions.map((item) => item.version_no)) + 1,
      file_name: file.name,
      file_ext: ext,
      file_size: file.size,
      status: 'pending',
      page_count: null,
      chunk_count: 0,
      parent_chunk_count: 0,
      char_count: null,
      parser_version: null,
      error_message: null,
      created_at: now,
      ready_at: null,
    };
    versions.unshift(clone(version));
    this.versionsByDoc.set(id, versions);
    doc.current_version = clone(version);
    doc.version_count = versions.length;
    doc.updated_at = now;
    this.bumpStat('document_versions', 1);
    const task = this.createTask(id, version.id, 'ingest');
    return {
      document: {
        id: doc.id,
        title: doc.title,
        course_id: doc.course_id,
        doc_type: doc.doc_type,
        version_count: doc.version_count,
      },
      version: clone(version),
      task: {
        id: task.id,
        status: task.status,
        stage: task.stage ?? null,
        progress: task.progress,
      },
      duplicate: false,
      message: 'Mock 模拟：新版本已创建，处理任务仅用于前端流程演示。',
    };
  }

  deleteDocument(id: string, params: Record<string, unknown> | undefined): void {
    const doc = this.findDocument(id);
    const now = this.now();
    doc.deleted_at = now;
    doc.updated_at = now;
    const course = this.courses.find((item) => item.id === doc.course_id);
    if (course) course.document_count = Math.max(0, (course.document_count ?? 0) - 1);
    const semester = this.semesters.find((item) => item.id === doc.semester_id);
    if (semester) semester.document_count = Math.max(0, semester.document_count - 1);
    this.bumpStat('documents', -1);
    for (const citation of this.citations.values()) {
      if (citation.document?.id === id) {
        citation.is_valid = false;
        citation.file_available = false;
        citation.file_url = null;
      }
    }
    void params;
  }

  listVersions(
    id: string,
    params: Record<string, unknown> | undefined,
  ): Paginated<DocumentVersionSummary> {
    this.findDocument(id);
    return paginate(this.versionsByDoc.get(id) ?? [], params);
  }

  listChunks(id: string, params: Record<string, unknown> | undefined): Paginated<Chunk> {
    this.findDocument(id);
    let items = this.chunks.get(id) ?? [];
    const versionId = queryString(params, 'version_id');
    if (versionId && versionId !== this.findDocument(id).current_version?.id) items = [];
    const type = queryString(params, 'chunk_type');
    if (type) items = items.filter((item) => item.chunk_type === type);
    return paginate(items, params);
  }

  listDocumentCitations(
    id: string,
    params: Record<string, unknown> | undefined,
  ): Paginated<DocumentCitationItem> {
    this.findDocument(id);
    let items = (this.documentCitations.get(id) ?? []).map((item) => {
      const detail = this.citations.get(item.citation_id);
      const versionId = item.version_id ?? detail?.version?.id ?? null;
      return {
        ...clone(item),
        version_id: versionId,
        is_current: this.citationIsCurrent(id, versionId),
      };
    });
    if (queryBoolean(params, 'valid_only')) items = items.filter((item) => item.is_valid);
    return paginate(items, params);
  }

  listDocumentTasks(id: string, params: Record<string, unknown> | undefined): Paginated<Task> {
    this.findDocument(id);
    const dynamic = [...this.dynamicTasks.values()].filter((task) => task.document_id === id);
    const fixed = this.staticTasks.filter((task) => task.document_id === id);
    const seen = new Set<string>();
    const items = [...dynamic, ...fixed]
      .filter((task) => {
        if (seen.has(task.id)) return false;
        seen.add(task.id);
        return true;
      })
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    return paginate(items, params);
  }

  reindexDocument(id: string, payload: Record<string, unknown> | undefined): ReindexResponse {
    const doc = this.findDocument(id);
    const versionId = text(payload?.version_id) || doc.current_version?.id;
    if (!versionId) fail(400, 'VALIDATION_ERROR', '当前资料没有可重建索引的版本。');
    const version = (this.versionsByDoc.get(id) ?? []).find((item) => item.id === versionId);
    if (!version) fail(404, 'VERSION_NOT_FOUND', '版本不存在。', { version_id: versionId });
    this.setVersionStatus(id, 'pending');
    const task = this.createTask(id, versionId, 'reindex');
    return {
      task: {
        id: task.id,
        status: task.status,
        stage: task.stage ?? null,
        progress: task.progress,
      },
      version_id: versionId,
    };
  }

  getTask(id: string): Task {
    const dynamic = this.dynamicTasks.get(id);
    if (dynamic) return clone(this.advanceTask(dynamic));
    const fixed = [...this.staticTasks].reverse().find((task) => task.id === id);
    if (!fixed) fail(404, 'TASK_NOT_FOUND', '处理任务不存在。', { task_id: id });
    return clone(fixed);
  }

  // ---------------------------------------------------------------------------
  // Chat / sessions / citations / agent
  // ---------------------------------------------------------------------------

  listSessions(params: Record<string, unknown> | undefined): Paginated<SessionSummary> {
    const keyword = queryString(params, 'keyword')?.toLowerCase();
    const items = this.sessions
      .filter((item) => !keyword || item.title.toLowerCase().includes(keyword))
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    return paginate(items, params);
  }

  createSession(payload: Record<string, unknown> | undefined): SessionSummary {
    const rawTitle = text(payload?.title);
    const title = rawTitle || '新会话';
    if (title.length > 200) fail(400, 'VALIDATION_ERROR', '会话标题不超过 200 个字符。');
    const now = this.now();
    const session: SessionSummary = {
      id: this.nextId('ses'),
      title,
      message_count: 0,
      created_at: now,
      updated_at: now,
    };
    this.sessions.unshift(session);
    this.sessionMessages.set(session.id, []);
    this.bumpStat('sessions', 1);
    this.persistMockChatState();
    return clone(session);
  }

  /** Mock 的 is_current **每次读取时**按当前文档版本关系计算，不缓存旧角色。 */
  private citationIsCurrent(
    documentId: string | null | undefined,
    versionId: string | null | undefined,
  ): boolean | null {
    if (!documentId || !versionId) return null;
    const doc = this.documents.find((item) => item.id === documentId);
    if (!doc) return null;
    const versions = this.versionsByDoc.get(doc.id) ?? [];
    if (!versions.some((item) => item.id === versionId)) return null;
    const currentId = doc.current_version?.id ?? null;
    return currentId ? versionId === currentId : null;
  }

  private enrichCitationDetail(citation: CitationDetail): CitationDetail {
    const result = clone(citation);
    if (result.version) {
      result.version.is_current = this.citationIsCurrent(result.document?.id, result.version.id);
    }
    return result;
  }

  private enrichCitationSummary(citation: CitationSummary): CitationSummary {
    return {
      ...clone(citation),
      is_current: this.citationIsCurrent(citation.document_id, citation.version_id),
    };
  }

  private enrichMessageCitations(message: ChatMessage): ChatMessage {
    return {
      ...clone(message),
      ...(message.citations
        ? { citations: message.citations.map((item) => this.enrichCitationSummary(item)) }
        : {}),
    };
  }

  enrichCitationEvent(citation: CitationSummary): CitationSummary {
    return this.enrichCitationSummary(citation);
  }

  getSession(id: string, params: Record<string, unknown> | undefined): SessionDetail {
    const session = clone(this.findSession(id));
    const includeMessages = queryBoolean(params, 'include_messages') !== false;
    const limit = Math.min(
      200,
      Math.max(1, Math.trunc(queryNumber(params, 'message_limit') ?? 50)),
    );
    const messages = this.sessionMessages.get(id) ?? [];
    return includeMessages
      ? {
          ...session,
          messages: messages.slice(-limit).map((message) => this.enrichMessageCitations(message)),
        }
      : session;
  }

  updateSession(id: string, payload: Record<string, unknown>): SessionSummary {
    const session = this.findSession(id);
    const title = text(payload.title);
    if (!title || title.length > 200)
      fail(400, 'VALIDATION_ERROR', '会话标题不能为空且不超过 200 个字符。');
    session.title = title;
    session.updated_at = this.now();
    this.persistMockChatState();
    return clone(session);
  }

  deleteSession(id: string): void {
    this.findSession(id);
    this.sessions = this.sessions.filter((item) => item.id !== id);
    this.sessionMessages.delete(id);
    this.bumpStat('sessions', -1);
    this.persistMockChatState();
  }

  listSessionMessages(
    id: string,
    params: Record<string, unknown> | undefined,
  ): Paginated<ChatMessage> {
    this.findSession(id);
    let messages = (this.sessionMessages.get(id) ?? []).map((message) =>
      this.enrichMessageCitations(message),
    );
    if (queryString(params, 'order') === 'desc') messages = [...messages].reverse();
    return paginate(messages, params);
  }

  getCitation(id: string): CitationDetail {
    const citation = this.citations.get(id);
    if (!citation) fail(404, 'CITATION_NOT_FOUND', '引用不存在或不可访问。', { citation_id: id });
    return this.enrichCitationDetail(citation);
  }

  getAgentRun(id: string): AgentRun {
    const run = this.runs.get(id);
    if (!run) fail(404, 'RUN_NOT_FOUND', '执行记录不存在。', { run_id: id });
    return clone(run);
  }

  /**
   * 阶段八临时 Mock 校验：只实现本轮约定的 include_history/version_ids 请求语义。
   * 真实权限与最终范围仍由后端负责，此方法只用于前端交互与失败路径验证。
   */
  resolveChatHistoryScope(
    request: ChatRequest,
  ): { scope: HistoryScope; versions: MockSelectedHistoryVersion[] } | null {
    if (request.include_history !== undefined && typeof request.include_history !== 'boolean') {
      fail(400, 'VALIDATION_ERROR', 'include_history 必须为布尔值。', {
        field: 'include_history',
        reason: 'request_validation_error',
        reason_code: 'request_validation_error',
      });
    }
    const includeHistory = request.include_history === true;
    const rawIds = request.version_ids;
    if (!includeHistory) {
      if (rawIds == null) return null;
      if (!Array.isArray(rawIds)) {
        fail(400, 'VALIDATION_ERROR', 'version_ids 必须为数组或 null。', {
          field: 'version_ids',
          reason: 'request_validation_error',
          reason_code: 'request_validation_error',
        });
      }
      if (rawIds.length === 0) return null;
      fail(400, 'VALIDATION_ERROR', '未启用历史模式时不能携带 version_ids。', {
        field: 'version_ids',
        reason: 'request_validation_error',
        reason_code: 'request_validation_error',
      });
    }
    if (!Array.isArray(rawIds) || rawIds.length === 0) {
      fail(400, 'VALIDATION_ERROR', '显式历史范围必须包含非空 version_ids。', {
        field: 'version_ids',
        reason: 'request_validation_error',
        reason_code: 'request_validation_error',
      });
    }
    const ids: string[] = [];
    for (const item of rawIds) {
      if (
        typeof item !== 'string' ||
        item.length === 0 ||
        item.length > 200 ||
        item.trim() !== item
      ) {
        fail(400, 'VALIDATION_ERROR', 'version_ids 含空白、超长项或非字符串。', {
          field: 'version_ids',
          reason: 'request_validation_error',
          reason_code: 'request_validation_error',
        });
      }
      // 最终契约：重复 ID 可接受，按首次出现顺序去重。
      if (!ids.includes(item)) ids.push(item);
    }

    for (const semesterId of request.semester_ids ?? []) {
      if (
        typeof semesterId !== 'string' ||
        !this.semesters.some((item) => item.id === semesterId)
      ) {
        fail(400, 'VALIDATION_ERROR', '检索学期范围包含无效标识。', {
          field: 'semester_ids',
          reason: 'scope_id_not_found',
          reason_code: 'scope_id_not_found',
        });
      }
    }
    for (const courseId of request.course_ids ?? []) {
      if (typeof courseId !== 'string' || !this.courses.some((item) => item.id === courseId)) {
        fail(400, 'VALIDATION_ERROR', '检索课程范围包含无效标识。', {
          field: 'course_ids',
          reason: 'scope_id_not_found',
          reason_code: 'scope_id_not_found',
        });
      }
    }
    if ((request.doc_types ?? []).some((item) => !DOC_TYPES.includes(item))) {
      fail(400, 'VALIDATION_ERROR', '检索资料类型包含无效枚举。', {
        field: 'doc_types',
        reason: 'request_validation_error',
        reason_code: 'request_validation_error',
      });
    }

    const selected: MockSelectedHistoryVersion[] = [];
    for (const versionId of ids) {
      let doc: DocumentListItem | undefined;
      let version: DocumentVersionSummary | undefined;
      for (const candidate of this.documents) {
        const found = (this.versionsByDoc.get(candidate.id) ?? []).find(
          (item) => item.id === versionId,
        );
        if (found) {
          doc = candidate;
          version = found;
          break;
        }
      }
      if (!doc || !version || doc.deleted_at) {
        fail(404, 'VERSION_NOT_FOUND', '历史版本不存在或不可访问。', {
          field: 'version_ids',
          reason: 'version_not_found',
          reason_code: 'version_not_found',
        });
      }
      if (version.status !== 'ready') {
        fail(400, 'VALIDATION_ERROR', '所选版本尚未就绪。', {
          field: 'version_ids',
          reason: 'version_not_ready',
          reason_code: 'version_not_ready',
          version_id: versionId,
        });
      }
      const semesterConflict = Boolean(
        request.semester_ids?.length &&
        (!doc.semester_id || !request.semester_ids.includes(doc.semester_id)),
      );
      const courseConflict = Boolean(
        request.course_ids?.length && !request.course_ids.includes(doc.course_id),
      );
      const typeConflict = Boolean(
        request.doc_types?.length && !request.doc_types.includes(doc.doc_type),
      );
      if (semesterConflict || courseConflict || typeConflict) {
        fail(400, 'VALIDATION_ERROR', '所选版本超出当前学期/课程/资料类型范围。', {
          field: 'version_ids',
          reason: 'version_out_of_scope',
          reason_code: 'version_out_of_scope',
          version_id: versionId,
        });
      }
      selected.push({
        document_id: doc.id,
        document_title: doc.title,
        course_id: doc.course_id,
        course_name: doc.course_name ?? null,
        semester_id: doc.semester_id ?? null,
        semester_name: doc.semester_name ?? null,
        doc_type: doc.doc_type,
        version_id: version.id,
        version_no: version.version_no,
        file_name: version.file_name,
        file_ext: version.file_ext,
        created_at: version.created_at ?? null,
        ready_at: version.ready_at ?? null,
        is_current: doc.current_version?.id === version.id,
      });
    }
    return {
      scope: { include_history: true, version_ids: ids },
      versions: selected,
    };
  }
  recordMockStream(record: MockStreamRecord): void {
    const session = this.sessions.find((item) => item.id === record.sessionId);
    const now = this.now();
    if (session) {
      session.message_count += 2;
      session.updated_at = now;
    }
    const messages = this.sessionMessages.get(record.sessionId) ?? [];
    messages.push(clone(record.userMessage), clone(record.assistantMessage));
    this.sessionMessages.set(record.sessionId, messages);
    this.runs.set(record.run.id, clone(record.run));
    for (const citation of record.citations ?? []) {
      this.citations.set(citation.id, clone(citation));
    }
    this.bumpStat('messages', 2);
    this.persistMockChatState();
  }

  // ---------------------------------------------------------------------------
  // Graph
  // ---------------------------------------------------------------------------

  getGraph(params: Record<string, unknown> | undefined): GraphResponse {
    const rootTypeRaw = queryString(params, 'root_type');
    if (!rootTypeRaw || !ROOT_TYPES.includes(rootTypeRaw as GraphRootType)) {
      fail(400, 'VALIDATION_ERROR', '查询图谱必须提供合法的 root_type。');
    }
    const rootType = rootTypeRaw as GraphRootType;
    const rootId = rootType === 'overview' ? null : queryString(params, 'root_id');
    if (rootType !== 'overview' && !rootId) {
      fail(400, 'VALIDATION_ERROR', '非 overview 的图谱范围必须提供 root_id。');
    }
    const depth = Math.min(3, Math.max(1, Math.trunc(queryNumber(params, 'depth') ?? 2)));
    const matchesFixture =
      rootType === 'overview' ||
      (rootType === this.graph.meta.root_type && rootId === this.graph.meta.root_id);
    if (!matchesFixture) {
      const empty = fixtures.graph.empty_variant;
      return {
        elements: { nodes: [], edges: [] },
        meta: {
          root_type: rootType,
          root_id: rootId ?? null,
          depth,
          node_count: 0,
          edge_count: 0,
          truncated: false,
          generated_at: empty.meta.generated_at ?? this.now(),
        },
      };
    }
    const relationRaw = queryString(params, 'relation_types');
    const allowedRelations = relationRaw
      ? new Set(relationRaw.split(',').map((item) => item.trim()))
      : null;
    const includeStructural = queryBoolean(params, 'include_structural') !== false;
    const minConfidence = queryNumber(params, 'min_confidence') ?? 0.4;
    const maxNodes = Math.max(
      1,
      Math.min(300, Math.trunc(queryNumber(params, 'max_nodes') ?? 300)),
    );
    const maxEdges = Math.max(
      1,
      Math.min(800, Math.trunc(queryNumber(params, 'max_edges') ?? 800)),
    );
    const nodes = this.graph.elements.nodes.slice(0, maxNodes);
    const nodeIds = new Set(nodes.map((item) => item.data.id));
    const edges = this.graph.elements.edges
      .filter((item) => {
        const edge = item.data;
        if (!nodeIds.has(edge.source) || !nodeIds.has(edge.target)) return false;
        const structural = STRUCTURAL_RELATIONS.includes(edge.type);
        if (structural) return includeStructural;
        if (allowedRelations && !allowedRelations.has(edge.type)) return false;
        // confidence is optional/nullable: rule/co-occurrence edges without a
        // real confidence score must not be silently dropped by this filter.
        if (edge.confidence == null) return true;
        return edge.confidence >= minConfidence;
      })
      .slice(0, maxEdges);
    const truncated =
      this.graph.meta.truncated ||
      nodes.length < this.graph.elements.nodes.length ||
      edges.length < this.graph.elements.edges.length;
    return {
      elements: clone({ nodes, edges }),
      meta: {
        root_type: rootType,
        root_id: rootType === 'overview' ? null : (rootId ?? null),
        depth,
        node_count: nodes.length,
        edge_count: edges.length,
        truncated,
        generated_at: this.now(),
      },
    };
  }

  listConcepts(params: Record<string, unknown> | undefined): Paginated<Concept> {
    const keyword = queryString(params, 'keyword')?.toLowerCase();
    const category = queryString(params, 'category');
    const items = this.concepts.items.filter((item) => {
      if (keyword && !item.name.toLowerCase().includes(keyword)) return false;
      if (category && item.category !== category) return false;
      return true;
    });
    return paginate(items, params);
  }

  getConcept(id: string): ConceptDetail {
    if (this.conceptDetail.id !== id) {
      fail(404, 'CONCEPT_NOT_FOUND', '该概念在当前 Mock 样例中没有详情。', { concept_id: id });
    }
    return clone(this.conceptDetail);
  }

  getConceptTimeline(id: string): ConceptTimeline {
    if (this.timeline.concept.id !== id) {
      fail(404, 'CONCEPT_NOT_FOUND', '该概念在当前 Mock 样例中没有时间线。', { concept_id: id });
    }
    return clone(this.timeline);
  }

  getRelation(id: string): RelationDetail {
    if (this.relationDetail.id !== id) {
      fail(404, 'NOT_FOUND', '该关系在当前 Mock 样例中没有证据详情。', { relation_id: id });
    }
    return clone(this.relationDetail);
  }

  // ---------------------------------------------------------------------------
  // Router
  // ---------------------------------------------------------------------------

  handle(req: MockRequest): unknown {
    const method = req.method.toUpperCase();
    const path = req.url.split('?')[0] ?? '';
    const params = req.params ?? {};
    const payload = isRecord(req.data) ? req.data : {};

    if (path.includes('/study-site') || path.startsWith('/study-sites/')) {
      // 学习网页必须由真实后端生成/校验并真实调用模型；Mock 模式不伪造学习页面或学习包。
      fail(
        501,
        'STUDY_SITE_MOCK_UNAVAILABLE',
        'Mock 模拟模式不会真实生成、导出或导入学习网页，请切换到真实 API 模式体验。',
      );
    }

    if (method === 'GET' && path === '/health') return this.listHealth();
    if (method === 'GET' && path === '/system/stats') return this.getStats();
    if (method === 'GET' && path === '/system/settings') return this.getSettings();

    if (path === '/semesters') {
      if (method === 'GET') return this.listSemesters(params);
      if (method === 'POST') return this.createSemester(payload);
    }
    let match = /^\/semesters\/([^/]+)$/.exec(path);
    if (match) {
      const id = decodeURIComponent(match[1] ?? '');
      if (method === 'GET') return this.getSemester(id);
      if (method === 'PATCH') return this.updateSemester(id, payload);
      if (method === 'DELETE') {
        this.deleteSemester(id);
        return undefined;
      }
    }

    if (path === '/courses') {
      if (method === 'GET') return this.listCourses(params);
      if (method === 'POST') return this.createCourse(payload);
    }
    match = /^\/courses\/([^/]+)$/.exec(path);
    if (match) {
      const id = decodeURIComponent(match[1] ?? '');
      if (method === 'GET') return this.getCourse(id);
      if (method === 'PATCH') return this.updateCourse(id, payload);
      if (method === 'DELETE') {
        this.deleteCourse(id);
        return undefined;
      }
    }

    if (method === 'GET' && path === '/documents') return this.listDocuments(params);
    if (method === 'POST' && path === '/documents/upload') return this.uploadDocument(req.data);
    match = /^\/documents\/([^/]+)$/.exec(path);
    if (match) {
      const id = decodeURIComponent(match[1] ?? '');
      if (method === 'GET') return this.getDocument(id);
      if (method === 'PATCH') return this.updateDocument(id, payload);
      if (method === 'DELETE') {
        this.deleteDocument(id, params);
        return undefined;
      }
    }
    match = /^\/documents\/([^/]+)\/versions$/.exec(path);
    if (match) {
      const id = decodeURIComponent(match[1] ?? '');
      if (method === 'GET') return this.listVersions(id, params);
      if (method === 'POST') return this.uploadDocumentVersion(id, req.data);
    }
    match = /^\/documents\/([^/]+)\/chunks$/.exec(path);
    if (match && method === 'GET')
      return this.listChunks(decodeURIComponent(match[1] ?? ''), params);
    match = /^\/documents\/([^/]+)\/citations$/.exec(path);
    if (match && method === 'GET') {
      return this.listDocumentCitations(decodeURIComponent(match[1] ?? ''), params);
    }
    match = /^\/documents\/([^/]+)\/tasks$/.exec(path);
    if (match && method === 'GET')
      return this.listDocumentTasks(decodeURIComponent(match[1] ?? ''), params);
    match = /^\/documents\/([^/]+)\/reindex$/.exec(path);
    if (match && method === 'POST')
      return this.reindexDocument(decodeURIComponent(match[1] ?? ''), payload);

    match = /^\/tasks\/([^/]+)$/.exec(path);
    if (match && method === 'GET') return this.getTask(decodeURIComponent(match[1] ?? ''));

    if (path === '/sessions') {
      if (method === 'GET') return this.listSessions(params);
      if (method === 'POST') return this.createSession(payload);
    }
    match = /^\/sessions\/([^/]+)$/.exec(path);
    if (match) {
      const id = decodeURIComponent(match[1] ?? '');
      if (method === 'GET') return this.getSession(id, params);
      if (method === 'PATCH') return this.updateSession(id, payload);
      if (method === 'DELETE') {
        this.deleteSession(id);
        return undefined;
      }
    }
    match = /^\/sessions\/([^/]+)\/messages$/.exec(path);
    if (match && method === 'GET') {
      return this.listSessionMessages(decodeURIComponent(match[1] ?? ''), params);
    }

    match = /^\/citations\/([^/]+)$/.exec(path);
    if (match && method === 'GET') return this.getCitation(decodeURIComponent(match[1] ?? ''));
    match = /^\/agent\/runs\/([^/]+)$/.exec(path);
    if (match && method === 'GET') return this.getAgentRun(decodeURIComponent(match[1] ?? ''));

    if (method === 'GET' && path === '/graph') return this.getGraph(params);
    if (method === 'GET' && path === '/graph/concepts') return this.listConcepts(params);
    match = /^\/graph\/concepts\/([^/]+)\/timeline$/.exec(path);
    if (match && method === 'GET')
      return this.getConceptTimeline(decodeURIComponent(match[1] ?? ''));
    match = /^\/graph\/concepts\/([^/]+)$/.exec(path);
    if (match && method === 'GET') return this.getConcept(decodeURIComponent(match[1] ?? ''));
    match = /^\/graph\/relations\/([^/]+)$/.exec(path);
    if (match && method === 'GET') return this.getRelation(decodeURIComponent(match[1] ?? ''));

    fail(404, 'NOT_FOUND', `Mock 适配器没有覆盖该接口：${method} ${path}`);
  }
}

let database = new MockDatabase();

export function getMockDatabase(): MockDatabase {
  return database;
}

/** 仅用于测试隔离；重置后回到仓库原始 Mock 样例。 */
export function resetMockDatabase(): void {
  database = new MockDatabase();
}

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError());
      return;
    }
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(abortError());
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

export { wait as waitForMock, abortError as mockAbortError };
