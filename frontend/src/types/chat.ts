import type { ApiError, ISODateTime } from '@/types/api';
import type { HistoryScope, RequestFilters, RunScopeView } from '@/types/history';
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

/** 引用/证据检查字段；字段缺失或为 null 时不能推断为通过或语义已核验。 */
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
  page_end?: number | null;
  location_precision?: PdfLocationPrecision;
  location_reason?: string | null;
  highlight_complete?: boolean;
  section_path?: string | null;
  quote?: string | null;
  relevance?: Relevance | null;
  chunk_id?: string | null;
  document_id?: string | null;
  version_id?: string | null;
  /** citation 事件与详情接口均提供；缺失时按待核对/未核验处理。 */
  is_valid?: boolean | null;
  file_available?: boolean | null;
  semantic_support?: string | null;
  /** 引用摘要顶层字段（新契约）；缺失/null 都表示无法确认。 */
  is_current?: boolean | null;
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
    /** 权威读取时角色：true 当前、false 历史、null/缺失未知（不按版本号推断）。 */
    is_current?: boolean | null;
  } | null;
  semester?: { id: string; name: string } | null;
  course?: { id: string; name: string } | null;
  page_no?: number | null;
  page_end?: number | null;
  location_precision?: PdfLocationPrecision;
  location_reason?: string | null;
  highlight_complete?: boolean;
  highlight_segments?: PdfHighlightSegment[];
  section_path?: string | null;
  quote: string;
  char_offset_start?: number | null;
  char_offset_end?: number | null;
  relevance?: Relevance | null;
  is_valid: boolean;
  /** OpenAPI 未列为 required；缺省/ null 时按“未提供可用状态”处理。 */
  file_available?: boolean | null;
  file_url?: string | null;
  created_at?: ISODateTime;
  /** 后端当前实现已返回的不可变标题快照。 */
  document_title?: string | null;
}

export type PdfLocationPrecision =
  | 'exact_page'
  | 'page_range'
  | 'ambiguous'
  | 'chunk_start_fallback'
  | 'snapshot_only'
  | 'unavailable'
  | 'not_applicable';

export interface PdfHighlightSegment {
  page_no: number;
  text: string;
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
  /** 仅前端展示视图：来自本地 SSE 或 assistant.agent_run_id 对应的权威 AgentRun。 */
  run_scope?: RunScopeView | null;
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
  /** 以下字段为最终契约 §3.5：新 run 非 null；旧 run 可缺失或 null。 */
  requested_scope?: HistoryScope | null;
  requested_filters?: RequestFilters | null;
  scope?: HistoryScope | null;
  retrieved_version_ids?: string[] | null;
  /** 前端归一化时记录的契约异常；不来自后端。 */
  scope_validation_warning?: string | null;
  /** 历史模式的部分公开能力标记；最终契约历史 trace_knowledge 为 scoped_retrieval_only。 */
  history_mode?: string | null;
  /** 仅本次浏览器会话从 SSE plan_ready 汇总的公开摘要，不来自后端执行记录。 */
  public_plan?: PlanItem[];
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
  include_history?: boolean;
  version_ids?: string[] | null;
}

export interface ChatResponse {
  run_id: string;
  session_id: string;
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  citations: CitationDetail[];
  agent_run: AgentRun;
  steps: AgentStep[];
  /** 非流式新响应的可信执行范围；旧服务可缺失。 */
  scope?: HistoryScope | null;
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
  /** 本次工具调用实际采用的执行范围；旧事件缺失或 null 为未知。 */
  scope?: HistoryScope | null;
  /** 本次工具调用实际返回证据的 distinct version IDs；[] 是明确无命中。 */
  retrieved_version_ids?: string[] | null;
  /** 若后端公开 history_mode，用它显示历史范围能力限制；不自行构造历史图谱。 */
  history_mode?: string | null;
}

export interface SseEventMap {
  agent_start: {
    run_id: string;
    session_id: string;
    user_message_id: string;
    degraded_mode: boolean;
    /** 启动阶段后端可信范围；不是终态确认。 */
    scope?: HistoryScope | null;
  };
  plan_ready: { intent: AgentIntent; plan: PlanItem[] };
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
  error: {
    code: string;
    message: string;
    recoverable: boolean;
  };
  done: {
    run_id: string;
    message_id: string;
    /** 真实接口契约：仅 succeeded / failed / degraded；fallback_* 只出现在降级原因。 */
    status: 'succeeded' | 'failed' | 'degraded';
    total_latency_ms: number;
    total_tokens: number;
    tool_call_count: number;
    degraded: boolean;
    degraded_reason?: string | null;
    /** 终态可信执行范围；不表示任务成功，状态仍以 done.status 为准。 */
    scope?: HistoryScope | null;
  } & AnswerTrustFields;
}

export type SseEventName = keyof SseEventMap;
export type DoneStatus = SseEventMap['done']['status'];

export type TypedSseEvent = {
  [K in SseEventName]: { event: K; data: SseEventMap[K] };
}[SseEventName];

export type StreamStatus =
  'idle' | 'connecting' | 'streaming' | 'completed' | 'degraded' | 'canceled' | 'error';

export interface StreamErrorNotice {
  code: string;
  message: string;
  recoverable?: boolean;
  error?: ApiError;
}
