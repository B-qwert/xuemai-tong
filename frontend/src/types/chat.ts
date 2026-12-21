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
