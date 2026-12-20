/**
 * 前端 Mock 模式读取 src/mock/data 下的只读样例副本。
 * 副本于 2026-12-20 从 docs/contracts/mock（develop@1a02b01）逐字节复制，
 * 仅作为前端开发/演示 fixture，不是正式后端契约；运行时状态只保存在浏览器内存。
 * 共享 Mock 仍以 docs/contracts/mock 为准，本目录不修改共享文件。
 */

import agentRunRaw from './data/agent-run.json?raw';
import chatResponseRaw from './data/chat-response.json?raw';
import citationsRaw from './data/citations.json?raw';
import coursesRaw from './data/courses.json?raw';
import documentDetailRaw from './data/document-detail.json?raw';
import documentsRaw from './data/documents.json?raw';
import graphConceptsRaw from './data/graph-concepts.json?raw';
import graphRaw from './data/graph.json?raw';
import healthRaw from './data/health.json?raw';
import semestersRaw from './data/semesters.json?raw';
import sessionDetailRaw from './data/session-detail.json?raw';
import sessionsRaw from './data/sessions.json?raw';
import settingsRaw from './data/settings.json?raw';
import sseEventsRaw from './data/sse-events.json?raw';
import statsRaw from './data/stats.json?raw';
import tasksRaw from './data/tasks.json?raw';
import uploadResponseRaw from './data/upload-response.json?raw';

import type { Paginated } from '@/types/api';
import type {
  AgentRun,
  ChatMessage,
  CitationDetail,
  SessionDetail,
  SessionSummary,
  SseEventName,
} from '@/types/chat';
import type {
  Concept,
  ConceptDetail,
  ConceptTimeline,
  GraphResponse,
  RelationDetail,
} from '@/types/graph';
import type { HealthResponse } from '@/types/health';
import type {
  Course,
  DocumentCitationItem,
  DocumentDetail,
  DocumentListItem,
  Semester,
  Task,
  UploadResponse,
} from '@/types/library';
import type { SystemSettings, SystemStats } from '@/types/system';

export interface SseFixtureEvent {
  delay_ms?: number;
  event: SseEventName;
  data: unknown;
}

export interface SseFixtureScenario {
  description?: string;
  events: SseFixtureEvent[];
}

interface GraphFixture extends GraphResponse {
  empty_variant: GraphResponse;
}

interface UploadFixture {
  new_document: UploadResponse;
  duplicate: UploadResponse;
}

interface TasksFixture {
  queued: Task;
  parsing: Task;
  chunking: Task;
  embedding: Task;
  succeeded: Task;
  failed_no_text_layer: Task;
  failed_embedding_unavailable: Task;
}

interface CitationsFixture {
  detail: CitationDetail;
  invalid_variant: CitationDetail;
  document_citations: Paginated<DocumentCitationItem>;
}

interface GraphConceptsFixture {
  concepts: Paginated<Concept>;
  concept_detail: ConceptDetail;
  timeline: ConceptTimeline;
  relation_detail: RelationDetail;
}

interface AgentRunFixture {
  run: AgentRun;
  run_with_retry: AgentRun;
  run_degraded: AgentRun;
}

interface ChatResponseFixture {
  run_id: string;
  session_id: string;
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  citations: CitationDetail[];
  agent_run: AgentRun;
}

interface HealthFixture {
  ok: HealthResponse;
  degraded_no_key: HealthResponse;
  degraded_model_loading: HealthResponse;
}

interface SseEventsFixture {
  events: SseFixtureEvent[];
  scenario_degraded: SseFixtureScenario;
  scenario_multi_tool: SseFixtureScenario;
}

function parseRaw<T>(raw: string, name: string): T {
  try {
    return JSON.parse(raw) as T;
  } catch {
    throw new Error(`Mock 样例 ${name} 不是合法 JSON，无法进入 Mock 模式。`);
  }
}

export const fixtures = {
  health: parseRaw<HealthFixture>(healthRaw, 'health.json'),
  stats: parseRaw<SystemStats>(statsRaw, 'stats.json'),
  settings: parseRaw<SystemSettings>(settingsRaw, 'settings.json'),
  semesters: parseRaw<Paginated<Semester>>(semestersRaw, 'semesters.json'),
  courses: parseRaw<Paginated<Course>>(coursesRaw, 'courses.json'),
  documents: parseRaw<Paginated<DocumentListItem>>(documentsRaw, 'documents.json'),
  documentDetail: parseRaw<DocumentDetail>(documentDetailRaw, 'document-detail.json'),
  upload: parseRaw<UploadFixture>(uploadResponseRaw, 'upload-response.json'),
  tasks: parseRaw<TasksFixture>(tasksRaw, 'tasks.json'),
  sessions: parseRaw<Paginated<SessionSummary>>(sessionsRaw, 'sessions.json'),
  sessionDetail: parseRaw<SessionDetail>(sessionDetailRaw, 'session-detail.json'),
  citations: parseRaw<CitationsFixture>(citationsRaw, 'citations.json'),
  graph: parseRaw<GraphFixture>(graphRaw, 'graph.json'),
  graphConcepts: parseRaw<GraphConceptsFixture>(graphConceptsRaw, 'graph-concepts.json'),
  agentRuns: parseRaw<AgentRunFixture>(agentRunRaw, 'agent-run.json'),
  sse: parseRaw<SseEventsFixture>(sseEventsRaw, 'sse-events.json'),
  chatResponse: parseRaw<ChatResponseFixture>(chatResponseRaw, 'chat-response.json'),
};
