/** 问答 SSE 客户端。普通会话 CRUD 在 sessions.ts；轨迹与引用详情分别见 agent.ts / citations.ts。 */

import { API_BASE_URL, USE_MOCK } from '@/config';
import { apiRequest, toApiError } from '@/api/client';
import {
  consumeSseStream,
  sseAbortError,
  sseProtocolError,
  streamSse,
  type SseMessage,
} from '@/api/sse';
import type { ApiError, ApiMode } from '@/types/api';
import { isRecord } from '@/types/api';
import type { HistoryScope } from '@/types/history';
import {
  normalizeAgentRunScopes,
  normalizeRequestedHistoryScope,
  parseHistoryScopeValue,
  parseRetrievedVersionIdsValue,
} from '@/utils/historyScope';
import type {
  AgentIntent,
  ChatRequest,
  ChatResponse,
  CitationSummary,
  DoneStatus,
  PlanItem,
  Relevance,
  RetrievalInfo,
  SseEventMap,
  SseEventName,
  TypedSseEvent,
} from '@/types/chat';

const CHAT_EVENT_NAMES: SseEventName[] = [
  'agent_start',
  'plan_ready',
  'tool_start',
  'tool_result',
  'retrieval_result',
  'citation',
  'graph_update',
  'answer_delta',
  'error',
  'done',
];
const CHAT_EVENTS: ReadonlySet<string> = new Set<string>(CHAT_EVENT_NAMES);
const AGENT_INTENTS: ReadonlySet<string> = new Set<AgentIntent>([
  'search',
  'trace',
  'compare',
  'locate',
  'apply',
  'chat',
]);
const RELEVANCES: ReadonlySet<string> = new Set<Relevance>(['high', 'medium', 'low']);
const CITATION_STATUSES: ReadonlySet<string> = new Set(['none', 'valid', 'invalid', 'mixed']);
const DONE_STATUSES: ReadonlySet<string> = new Set<DoneStatus>(['succeeded', 'failed', 'degraded']);

function fieldError(event: string, field: string, expected: string): never {
  throw sseProtocolError(`SSE ${event} 事件字段 ${field} 不合法（需要${expected}）。`);
}

function requireString(
  data: Record<string, unknown>,
  event: string,
  field: string,
  nonEmpty = false,
): string {
  const value = data[field];
  if (typeof value !== 'string' || (nonEmpty && value.trim().length === 0)) {
    fieldError(event, field, '非空字符串');
  }
  return value;
}

function optionalNullableString(
  data: Record<string, unknown>,
  event: string,
  field: string,
): string | null | undefined {
  const value = data[field];
  if (value === undefined) return undefined;
  if (value === null || typeof value === 'string') return value;
  fieldError(event, field, '字符串或 null');
}

function optionalBoolean(
  data: Record<string, unknown>,
  event: string,
  field: string,
): boolean | undefined {
  const value = data[field];
  if (value === undefined) return undefined;
  if (typeof value !== 'boolean') fieldError(event, field, '布尔值');
  return value;
}

function optionalNullableBoolean(
  data: Record<string, unknown>,
  event: string,
  field: string,
): boolean | null | undefined {
  const value = data[field];
  if (value === undefined) return undefined;
  if (value === null || typeof value === 'boolean') return value;
  fieldError(event, field, '布尔值或 null');
}

function requireNumber(
  data: Record<string, unknown>,
  event: string,
  field: string,
  options: { integer?: boolean; min?: number; max?: number } = {},
): number {
  const value = data[field];
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    fieldError(event, field, '有限数字');
  }
  if (options.integer && !Number.isInteger(value)) fieldError(event, field, '整数');
  if (options.min !== undefined && value < options.min) {
    fieldError(event, field, `不小于 ${options.min} 的数字`);
  }
  if (options.max !== undefined && value > options.max) {
    fieldError(event, field, `不大于 ${options.max} 的数字`);
  }
  return value;
}

function optionalNumberOrNull(
  data: Record<string, unknown>,
  event: string,
  field: string,
  min?: number,
): number | null | undefined {
  const value = data[field];
  if (value === undefined) return undefined;
  if (value === null) return null;
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    fieldError(event, field, '有限数字或 null');
  }
  if (min !== undefined && value < min) fieldError(event, field, `不小于 ${min} 的数字或 null`);
  return value;
}

function requireArray(data: Record<string, unknown>, event: string, field: string): unknown[] {
  const value = data[field];
  if (!Array.isArray(value)) fieldError(event, field, '数组');
  return value;
}

function requireRecord(
  data: Record<string, unknown>,
  event: string,
  field: string,
): Record<string, unknown> {
  const value = data[field];
  if (!isRecord(value)) fieldError(event, field, 'JSON 对象');
  return value;
}

function decodeAgentStart(data: Record<string, unknown>): SseEventMap['agent_start'] {
  const result: SseEventMap['agent_start'] = {
    run_id: requireString(data, 'agent_start', 'run_id', true),
    session_id: requireString(data, 'agent_start', 'session_id', true),
    user_message_id: requireString(data, 'agent_start', 'user_message_id', true),
    degraded_mode: optionalBoolean(data, 'agent_start', 'degraded_mode') ?? false,
  };
  if ('scope' in data) result.scope = decodeScopeField(data.scope, 'agent_start', 'scope');
  return result;
}

function decodePlanReady(data: Record<string, unknown>): SseEventMap['plan_ready'] {
  const intent = requireString(data, 'plan_ready', 'intent', true);
  if (!AGENT_INTENTS.has(intent)) fieldError('plan_ready', 'intent', '已定义的意图枚举');
  const plan = requireArray(data, 'plan_ready', 'plan').map((item, index): PlanItem => {
    if (!isRecord(item)) fieldError('plan_ready', `plan[${index}]`, 'JSON 对象');
    if (typeof item.step !== 'number' || !Number.isInteger(item.step) || item.step < 1) {
      fieldError('plan_ready', `plan[${index}].step`, '不小于 1 的整数');
    }
    if (typeof item.tool !== 'string' || item.tool.trim().length === 0) {
      fieldError('plan_ready', `plan[${index}].tool`, '非空字符串');
    }
    if (typeof item.args_summary !== 'string') {
      fieldError('plan_ready', `plan[${index}].args_summary`, '字符串');
    }
    return {
      step: item.step,
      tool: item.tool,
      args_summary: item.args_summary,
    };
  });
  return {
    intent: intent as AgentIntent,
    plan,
  };
}

function decodeToolStart(data: Record<string, unknown>): SseEventMap['tool_start'] {
  return {
    step: requireNumber(data, 'tool_start', 'step', { integer: true, min: 1 }),
    tool: requireString(data, 'tool_start', 'tool', true),
    args_summary: requireString(data, 'tool_start', 'args_summary'),
  };
}

function decodeToolResult(data: Record<string, unknown>): SseEventMap['tool_result'] {
  const count = optionalNumberOrNull(data, 'tool_result', 'count', 0);
  return {
    step: requireNumber(data, 'tool_result', 'step', { integer: true, min: 1 }),
    tool: requireString(data, 'tool_result', 'tool', true),
    ok: (() => {
      const value = data.ok;
      if (typeof value !== 'boolean') fieldError('tool_result', 'ok', '布尔值');
      return value;
    })(),
    summary: requireString(data, 'tool_result', 'summary'),
    latency_ms: requireNumber(data, 'tool_result', 'latency_ms', { min: 0 }),
    ...(typeof count === 'number' ? { count } : {}),
  };
}

function decodeRetrievalResult(data: Record<string, unknown>): RetrievalInfo {
  const result: RetrievalInfo = {
    total: requireNumber(data, 'retrieval_result', 'total', { integer: true, min: 0 }),
    top_k: requireNumber(data, 'retrieval_result', 'top_k', { integer: true, min: 0 }),
    filters: requireRecord(data, 'retrieval_result', 'filters'),
  };
  if ('scope' in data) result.scope = decodeScopeField(data.scope, 'retrieval_result', 'scope');
  const historyMode = optionalNullableString(data, 'retrieval_result', 'history_mode');
  if (historyMode !== undefined) result.history_mode = historyMode;
  if ('retrieved_version_ids' in data) {
    if (data.retrieved_version_ids === null) {
      result.retrieved_version_ids = null;
    } else {
      const parsed = parseRetrievedVersionIdsValue(data.retrieved_version_ids);
      if (parsed === null) {
        fieldError(
          'retrieval_result',
          'retrieved_version_ids',
          '字符串数组或 null（空数组表示实际无命中版本）',
        );
      }
      result.retrieved_version_ids = parsed;
    }
  }
  return result;
}

/** 最终契约：只接受 scope:{include_history,version_ids:string[]} 或 null；不再接受第一轮别名。 */
function decodeScopeField(
  value: unknown,
  event: 'agent_start' | 'retrieval_result' | 'done',
  field: string,
): HistoryScope | null {
  if (value === null) return null;
  const parsed = parseHistoryScopeValue(value);
  if (!parsed) {
    fieldError(event, field, '{include_history, version_ids: string[]} 或 null');
  }
  return parsed;
}

function decodeCitation(data: Record<string, unknown>): CitationSummary {
  const index = requireNumber(data, 'citation', 'citation_index', { integer: true, min: 1 });
  const result: CitationSummary = {
    citation_index: index,
    citation_id: requireString(data, 'citation', 'citation_id', true),
    document_title: requireString(data, 'citation', 'document_title', true),
  };
  const semesterName = optionalNullableString(data, 'citation', 'semester_name');
  if (semesterName !== undefined) result.semester_name = semesterName;
  const courseName = optionalNullableString(data, 'citation', 'course_name');
  if (courseName !== undefined) result.course_name = courseName;
  const sectionPath = optionalNullableString(data, 'citation', 'section_path');
  if (sectionPath !== undefined) result.section_path = sectionPath;
  const pageNo = optionalNumberOrNull(data, 'citation', 'page_no', 1);
  if (pageNo !== undefined) {
    if (pageNo !== null && !Number.isInteger(pageNo)) {
      fieldError('citation', 'page_no', '整数或 null');
    }
    result.page_no = pageNo;
  }
  const quote = optionalNullableString(data, 'citation', 'quote');
  if (quote !== undefined) result.quote = quote;
  const chunkId = optionalNullableString(data, 'citation', 'chunk_id');
  if (chunkId !== undefined) result.chunk_id = chunkId;
  const documentId = optionalNullableString(data, 'citation', 'document_id');
  if (documentId !== undefined) result.document_id = documentId;
  const versionId = optionalNullableString(data, 'citation', 'version_id');
  if (versionId !== undefined) result.version_id = versionId;
  const relevance = data.relevance;
  if (relevance !== undefined) {
    if (relevance !== null && (typeof relevance !== 'string' || !RELEVANCES.has(relevance))) {
      fieldError('citation', 'relevance', 'high/medium/low 或 null');
    }
    result.relevance = relevance as Relevance | null;
  }
  const isValid = optionalNullableBoolean(data, 'citation', 'is_valid');
  if (isValid !== undefined) result.is_valid = isValid;
  const fileAvailable = optionalNullableBoolean(data, 'citation', 'file_available');
  if (fileAvailable !== undefined) result.file_available = fileAvailable;
  const semanticSupport = optionalNullableString(data, 'citation', 'semantic_support');
  if (semanticSupport !== undefined) result.semantic_support = semanticSupport;
  const isCurrent = optionalNullableBoolean(data, 'citation', 'is_current');
  if (isCurrent !== undefined) result.is_current = isCurrent;
  return result;
}

function decodeGraphUpdate(data: Record<string, unknown>): SseEventMap['graph_update'] {
  const ids = requireArray(data, 'graph_update', 'highlight_ids');
  if (!ids.every((item): item is string => typeof item === 'string')) {
    fieldError('graph_update', 'highlight_ids', '字符串数组');
  }
  const mode = data.mode;
  if (mode !== 'highlight' && mode !== 'replace') {
    fieldError('graph_update', 'mode', 'highlight 或 replace');
  }
  return { highlight_ids: ids, mode };
}

/**
 * 真实接口契约是扁平 {code,message,recoverable}。
 * 同时容忍旧 OpenAPI 示例的 error 信封（没有 recoverable 时按不可恢复），
 * 归一化结果始终只保留扁平三字段，不把旧结构当作当前后端格式。
 */
function decodeError(data: Record<string, unknown>): SseEventMap['error'] {
  let source: Record<string, unknown> = data;
  const nested = data.error;
  if (nested !== undefined) {
    if (!isRecord(nested)) fieldError('error', 'error', '统一错误信封对象');
    source = nested;
  }
  const code = requireString(source, 'error', 'code', true);
  const message = requireString(source, 'error', 'message', true);
  const recoverable = optionalBoolean(data, 'error', 'recoverable') ?? false;
  return { code, message, recoverable };
}

function decodeDone(data: Record<string, unknown>): SseEventMap['done'] {
  const status = requireString(data, 'done', 'status', true);
  if (!DONE_STATUSES.has(status)) fieldError('done', 'status', '已定义的终态枚举');
  const result: SseEventMap['done'] = {
    run_id: requireString(data, 'done', 'run_id', true),
    message_id: requireString(data, 'done', 'message_id', true),
    status: status as DoneStatus,
    total_latency_ms: requireNumber(data, 'done', 'total_latency_ms', { min: 0 }),
    total_tokens: requireNumber(data, 'done', 'total_tokens', { integer: true, min: 0 }),
    tool_call_count: requireNumber(data, 'done', 'tool_call_count', { integer: true, min: 0 }),
    degraded: optionalBoolean(data, 'done', 'degraded') ?? status !== 'succeeded',
  };
  const degradedReason = optionalNullableString(data, 'done', 'degraded_reason');
  if (degradedReason !== undefined) result.degraded_reason = degradedReason;
  const citationStatus = data.citation_status;
  if (citationStatus !== undefined) {
    if (
      citationStatus !== null &&
      (typeof citationStatus !== 'string' || !CITATION_STATUSES.has(citationStatus))
    ) {
      fieldError('done', 'citation_status', 'none/valid/invalid/mixed 或 null');
    }
    result.citation_status = citationStatus as AnswerTrustValue;
  }
  const evidenceSupported = optionalNullableBoolean(data, 'done', 'evidence_supported');
  if (evidenceSupported !== undefined) result.evidence_supported = evidenceSupported;
  const semanticSupport = optionalNullableString(data, 'done', 'semantic_support');
  if (semanticSupport !== undefined) result.semantic_support = semanticSupport;
  if (data.invalid_citations !== undefined) {
    const invalid = requireArray(data, 'done', 'invalid_citations');
    if (!invalid.every((item): item is string => typeof item === 'string')) {
      fieldError('done', 'invalid_citations', '字符串数组');
    }
    result.invalid_citations = invalid;
  }
  if ('scope' in data) result.scope = decodeScopeField(data.scope, 'done', 'scope');
  return result;
}

type AnswerTrustValue = SseEventMap['done']['citation_status'];

/** 解析并校验单条聊天 SSE 事件；未知事件返回 null 以兼容未来扩展。 */
export function decodeChatSseMessage(message: SseMessage): TypedSseEvent | null {
  if (!CHAT_EVENTS.has(message.event)) return null;
  let raw: unknown;
  try {
    raw = JSON.parse(message.data);
  } catch {
    throw sseProtocolError(`SSE ${message.event} 事件的数据不是合法 JSON。`);
  }
  if (!isRecord(raw)) throw sseProtocolError(`SSE ${message.event} 事件的数据不是 JSON 对象。`);
  switch (message.event) {
    case 'agent_start':
      return { event: 'agent_start', data: decodeAgentStart(raw) };
    case 'plan_ready':
      return { event: 'plan_ready', data: decodePlanReady(raw) };
    case 'tool_start':
      return { event: 'tool_start', data: decodeToolStart(raw) };
    case 'tool_result':
      return { event: 'tool_result', data: decodeToolResult(raw) };
    case 'retrieval_result':
      return { event: 'retrieval_result', data: decodeRetrievalResult(raw) };
    case 'citation':
      return { event: 'citation', data: decodeCitation(raw) };
    case 'graph_update':
      return { event: 'graph_update', data: decodeGraphUpdate(raw) };
    case 'answer_delta':
      return {
        event: 'answer_delta',
        data: { delta: requireString(raw, 'answer_delta', 'delta') },
      };
    case 'error':
      return { event: 'error', data: decodeError(raw) };
    case 'done':
      return { event: 'done', data: decodeDone(raw) };
  }
  return null;
}

function historyFieldsForRequest(request: ChatRequest): Partial<ChatRequest> {
  const include = request.include_history;
  const rawIds = request.version_ids;
  if (include === undefined) {
    if (rawIds == null || (Array.isArray(rawIds) && rawIds.length === 0)) return {};
    throw {
      code: 'CLIENT_HISTORY_SCOPE_INVALID',
      message: '未启用历史模式时不能携带 version_ids，未发送请求。',
    } satisfies ApiError;
  }
  if (typeof include !== 'boolean') {
    throw {
      code: 'CLIENT_HISTORY_SCOPE_INVALID',
      message: 'include_history 必须为布尔值，未发送请求。',
    } satisfies ApiError;
  }
  if (!include) {
    if (rawIds == null) return {};
    if (!Array.isArray(rawIds)) {
      throw {
        code: 'CLIENT_HISTORY_SCOPE_INVALID',
        message: '版本列表必须为数组或 null，未发送请求。',
      } satisfies ApiError;
    }
    if (rawIds.length === 0) return {};
    throw {
      code: 'CLIENT_HISTORY_SCOPE_INVALID',
      message: '未启用历史模式时不能携带 version_ids，未发送请求。',
    } satisfies ApiError;
  }
  const normalized = normalizeRequestedHistoryScope({
    include_history: true,
    version_ids: rawIds as string[],
  });
  if (!normalized.ok || !normalized.scope) {
    throw {
      code: 'CLIENT_HISTORY_SCOPE_INVALID',
      message: normalized.ok ? '显式历史请求缺少有效 version_ids，未发送请求。' : normalized.error,
    } satisfies ApiError;
  }
  return {
    include_history: true,
    version_ids: [...normalized.scope.version_ids],
  };
}

function withoutHistoryFields(request: ChatRequest): ChatRequest {
  const { include_history: _includeHistory, version_ids: _versionIds, ...rest } = request;
  void _includeHistory;
  void _versionIds;
  return { ...rest, ...historyFieldsForRequest(request) };
}

/** 非流式问答（保留给测试或不支持 SSE 的场景）。 */
export async function sendChat(request: ChatRequest, signal?: AbortSignal): Promise<ChatResponse> {
  const response = await apiRequest<ChatResponse>({
    url: '/chat',
    method: 'POST',
    data: { ...withoutHistoryFields(request), stream: false },
    signal,
    timeout: 120_000,
  });
  const normalized: ChatResponse = {
    ...response,
    ...(response.scope !== undefined
      ? { scope: response.scope === null ? null : parseHistoryScopeValue(response.scope) }
      : {}),
    ...(response.agent_run ? { agent_run: normalizeAgentRunScopes(response.agent_run) } : {}),
  };
  return normalized;
}

export interface StreamChatOptions {
  /** 仅供测试显式验证两条传输路径；业务调用不传，由 VITE_USE_MOCK 唯一决定。 */
  mode?: ApiMode;
  fetchImpl?: typeof fetch;
}

/**
 * 发起流式问答。真实模式只用 Fetch + ReadableStream；Mock 模式用明确标记的剧本回放。
 * 两条路径共用 SSE 解析器和运行时事件校验。done 必须出现、后面不能再有已知业务事件；
 * 流在连接关闭前不把 done 当作已完整交付，因此 done 后的断流/额外事件会按失败处理。
 */
export async function streamChat(
  request: ChatRequest,
  onEvent: (event: TypedSseEvent) => void,
  signal?: AbortSignal,
  options: StreamChatOptions = {},
): Promise<void> {
  let firstEventSeen = false;
  let startedRunId: string | null = null;
  let doneSeen = false;
  let pendingDone: Extract<TypedSseEvent, { event: 'done' }> | null = null;

  const handleMessage = (message: SseMessage): void => {
    const event = decodeChatSseMessage(message);
    if (!event) return;
    if (doneSeen) {
      throw sseProtocolError('SSE 流在收到 done 之后仍出现已知业务事件，不能视为完整回答。');
    }
    if (firstEventSeen && event.event === 'agent_start') {
      throw sseProtocolError('SSE 流重复出现 agent_start 事件，无法确认唯一次执行。');
    }
    if (!firstEventSeen) {
      if (event.event !== 'agent_start') {
        throw sseProtocolError('SSE 流必须以 agent_start 事件开始。');
      }
      firstEventSeen = true;
      startedRunId = event.data.run_id;
    }
    if (event.event === 'done') {
      if (startedRunId !== null && event.data.run_id !== startedRunId) {
        throw sseProtocolError('SSE done.run_id 与 agent_start.run_id 不一致。');
      }
      pendingDone = event;
      doneSeen = true;
      return;
    }
    onEvent(event);
  };

  const mode: ApiMode = options.mode ?? (USE_MOCK ? 'mock' : 'real');
  const normalizedRequest = withoutHistoryFields(request);
  const payload = JSON.stringify({ ...normalizedRequest, stream: true });
  try {
    if (mode === 'mock') {
      const { createMockChatStream } = await import('@/mock/mockSse');
      const body = createMockChatStream({ ...normalizedRequest, stream: true }, signal);
      await consumeSseStream(body, handleMessage, signal);
    } else {
      const base = API_BASE_URL.replace(/\/$/, '');
      await streamSse({
        url: `${base}/chat/stream`,
        body: payload,
        signal,
        onMessage: handleMessage,
        fetchImpl: options.fetchImpl,
      });
    }
  } catch (error) {
    throw toApiError(error);
  }
  if (signal?.aborted) throw sseAbortError();
  if (!doneSeen || !pendingDone) {
    throw sseProtocolError('SSE 流在收到 done 事件前已结束，回答可能不完整。');
  }
  onEvent(pendingDone);
}
