/**
 * 智能问答状态机。只保存当前会话的消息与流式视图，不持久化对话内容。
 * 用递增序号与 AbortController 防止旧请求/旧会话覆盖新状态。
 */

import { create } from 'zustand';

import { getAgentRun } from '@/api/agent';
import { streamChat } from '@/api/chat';
import { isAbortedError, toApiError, type ApiError } from '@/api/client';
import { loadHistoryVersionCatalog } from '@/api/historyVersions';
import {
  createSession,
  deleteSession as deleteSessionApi,
  getSession,
  listSessions,
  renameSession as renameSessionApi,
} from '@/api/sessions';
import type {
  AgentRun,
  AgentRunStatus,
  AgentStep,
  AnswerTrustFields,
  ChatFilters,
  ChatMessage,
  CitationSummary,
  MessageStatus,
  PlanItem,
  RetrievalInfo,
  SessionSummary,
  StreamErrorNotice,
  StreamStatus,
  TypedSseEvent,
} from '@/types/chat';
import type {
  HistoryScope,
  RequestFilters,
  RequestedHistoryScope,
  RunScopeView,
} from '@/types/history';
import { deriveFinalMessageOutcome } from '@/utils/chatTrust';
import {
  assessRunScopeTrust,
  buildRequestedHistoryScope,
  chatFiltersFromRequestFilters,
  cloneHistoryScope,
  findScopeEvidenceViolations,
  historyScopeProblem,
  initialRunScopeView,
  normalizeRequestFilters,
  normalizeRequestedHistoryScope,
  runScopeViewFromRun,
  scopeEvidenceProblem,
  scopeMatches,
} from '@/utils/historyScope';
import { DEGRADED_REASON_LABEL, TOOL_LABEL } from '@/utils/labels';

interface SendOptions {
  appendUser?: boolean;
  /** 用户明确选定的历史范围；普通请求不传，store 也不会自行推断或生成。 */
  history?: RequestedHistoryScope | null;
}

interface ChatState {
  sessions: SessionSummary[];
  sessionsLoading: boolean;
  sessionsError: ApiError | null;
  activeSessionId: string | null;
  /** 每次真正切换/新建会话时递增；页面据此重置检索范围与历史版本选择。 */
  conversationEpoch: number;
  messages: ChatMessage[];
  messagesLoading: boolean;
  messagesError: ApiError | null;
  sessionNotFound: boolean;
  streaming: boolean;
  streamStatus: StreamStatus;
  stopped: boolean;
  activeAssistantId: string | null;
  currentRunId: string | null;
  citations: CitationSummary[];
  retrievalInfo: RetrievalInfo | null;
  graphHighlightIds: string[];
  degradedReason: string | null;
  streamError: StreamErrorNotice | null;
  confirmedHistoryScope: HistoryScope | null;
  historyScopeNotice: string | null;
  /** 本轮检索事件累计的实际命中版本；null=未知，[]=明确无命中。 */
  retrievedVersionIds: string[] | null;
  /** 原请求范围失效/旧记录缺失等导致不能原样重试时的用户可见提示。 */
  retryBlockedNotice: string | null;
  lastQuestion: string | null;
  lastFilters: RequestFilters | null;
  lastHistoryScope: HistoryScope | null;
  /** 页面刷新后的旧消息可能没有请求范围记录；此时禁止自动重试，避免静默改回 current-only。 */
  lastRequestScopeKnown: boolean;
  trace: AgentRun | null;
  traceLoading: boolean;
  traceError: ApiError | null;
  fetchSessions: (options?: { silent?: boolean }) => Promise<void>;
  loadSession: (id: string, expectedConversationEpoch?: number) => Promise<void>;
  loadTrace: (runId: string) => Promise<void>;
  resetForNewChat: () => void;
  sendMessage: (question: string, filters?: ChatFilters, options?: SendOptions) => Promise<void>;
  stopStreaming: () => void;
  retryLast: () => Promise<void>;
  renameSession: (id: string, title: string) => Promise<void>;
  deleteSession: (id: string) => Promise<void>;
  reset: () => void;
}

const initialState = {
  sessions: [] as SessionSummary[],
  sessionsLoading: false,
  sessionsError: null as ApiError | null,
  activeSessionId: null as string | null,
  conversationEpoch: 0,
  messages: [] as ChatMessage[],
  messagesLoading: false,
  messagesError: null as ApiError | null,
  sessionNotFound: false,
  streaming: false,
  streamStatus: 'idle' as StreamStatus,
  stopped: false,
  activeAssistantId: null as string | null,
  currentRunId: null as string | null,
  citations: [] as CitationSummary[],
  retrievalInfo: null as RetrievalInfo | null,
  graphHighlightIds: [] as string[],
  degradedReason: null as string | null,
  streamError: null as StreamErrorNotice | null,
  confirmedHistoryScope: null as HistoryScope | null,
  historyScopeNotice: null as string | null,
  retrievedVersionIds: null as string[] | null,
  retryBlockedNotice: null as string | null,
  lastQuestion: null as string | null,
  lastFilters: null as RequestFilters | null,
  lastHistoryScope: null as HistoryScope | null,
  lastRequestScopeKnown: false,
  trace: null as AgentRun | null,
  traceLoading: false,
  traceError: null as ApiError | null,
};

let sessionsSeq = 0;
let sessionLoadSeq = 0;
let traceSeq = 0;
let streamSeq = 0;
let activeAbort: AbortController | null = null;
let loadSessionAbort: AbortController | null = null;
let retryInProgress = false;

function asApiError(error: unknown): ApiError {
  return toApiError(error) as ApiError;
}

function runStatusFromMessage(status: MessageStatus): AgentRunStatus {
  if (status === 'completed') return 'succeeded';
  if (status === 'failed') return 'failed';
  return 'degraded';
}

function trustFieldsFromDone(data: {
  citation_status?: AnswerTrustFields['citation_status'];
  evidence_supported?: boolean | null;
  semantic_support?: string | null;
  invalid_citations?: string[];
}): AnswerTrustFields {
  const fields: AnswerTrustFields = {};
  if (data.citation_status !== undefined) fields.citation_status = data.citation_status;
  if (data.evidence_supported !== undefined) fields.evidence_supported = data.evidence_supported;
  if (data.semantic_support !== undefined) fields.semantic_support = data.semantic_support;
  if (data.invalid_citations !== undefined) fields.invalid_citations = data.invalid_citations;
  return fields;
}

function mergeRetrievedVersionIds(current: string[] | null, next: string[]): string[] {
  const merged = current ? [...current] : [];
  for (const id of next) {
    if (!merged.includes(id)) merged.push(id);
  }
  return merged;
}

function errorRunScopeView(error: ApiError): RunScopeView {
  return {
    requested_scope: null,
    requested_filters: null,
    scope: null,
    retrieved_version_ids: null,
    state: 'error',
    source: 'agent_run',
    warning: null,
    error: `${error.code} · ${error.message}`,
    legacy: false,
  };
}

/**
 * 给已恢复的 assistant 挂上经安全复核的 AgentRun 范围。
 * 显式历史请求未确认、范围不一致或实际命中/引用超白名单时：
 * - 保留回答正文，但 completed → degraded；
 * - 清空最终引用，避免重载后再次把异常引用显示为可信来源；
 * - warning 记录范围/证据异常，旧记录 legacy 说明仍保留。
 */
function attachRunScopeToMessage(
  message: ChatMessage,
  run: AgentRun,
): { message: ChatMessage; scopeProblem: string | null } {
  const view = runScopeViewFromRun(run);
  const assessment = assessRunScopeTrust(
    view.requested_scope,
    view.scope,
    view.retrieved_version_ids,
    message.citations ?? [],
  );
  const warnings = [
    ...new Set(
      [message.run_scope?.warning, view.warning, assessment.problem].filter(
        (value): value is string => Boolean(value),
      ),
    ),
  ];
  const warning = warnings.length > 0 ? warnings.join(' ') : null;
  const safeMessage: ChatMessage = {
    ...message,
    run_scope: { ...view, warning },
    ...(assessment.problem
      ? {
          status: message.status === 'completed' ? 'degraded' : message.status,
          degraded_reason: message.degraded_reason ?? assessment.reasonCode,
          citations: [],
        }
      : {}),
  };
  return { message: safeMessage, scopeProblem: assessment.problem };
}

export const useChatStore = create<ChatState>((set, get) => ({
  ...initialState,

  fetchSessions: async (options) => {
    const seq = ++sessionsSeq;
    if (!options?.silent) set({ sessionsLoading: true, sessionsError: null });
    try {
      const page = await listSessions({ page_size: 100 });
      if (seq !== sessionsSeq) return;
      set({ sessions: page.items, sessionsLoading: false, sessionsError: null });
    } catch (error) {
      if (seq !== sessionsSeq || isAbortedError(error)) return;
      set({ sessionsLoading: false, sessionsError: asApiError(error) });
    }
  },

  loadSession: async (id, expectedConversationEpoch) => {
    // 路由 effect 在创建时捕获 conversationEpoch；若期间已新建会话/重置，
    // 旧 effect 在重置之后才启动也必须被拒绝，不能靠事后的 Abort 才阻止旧范围写回。
    if (
      expectedConversationEpoch !== undefined &&
      get().conversationEpoch !== expectedConversationEpoch
    ) {
      return;
    }
    if (get().streaming) get().stopStreaming();
    ++sessionLoadSeq;
    ++traceSeq;
    const seq = sessionLoadSeq;
    const controller = new AbortController();
    loadSessionAbort?.abort();
    loadSessionAbort = controller;
    set({
      activeSessionId: id,
      conversationEpoch: get().conversationEpoch + 1,
      messages: [],
      messagesLoading: true,
      messagesError: null,
      sessionNotFound: false,
      streaming: false,
      streamStatus: 'idle',
      stopped: false,
      activeAssistantId: null,
      currentRunId: null,
      citations: [],
      retrievalInfo: null,
      graphHighlightIds: [],
      degradedReason: null,
      streamError: null,
      confirmedHistoryScope: null,
      historyScopeNotice: null,
      retrievedVersionIds: null,
      retryBlockedNotice: null,
      lastQuestion: null,
      lastFilters: null,
      lastHistoryScope: null,
      lastRequestScopeKnown: false,
      trace: null,
      traceLoading: false,
      traceError: null,
    });
    try {
      const detail = await getSession(id, { signal: controller.signal, messageLimit: 200 });
      if (seq !== sessionLoadSeq || controller.signal.aborted) return;
      const sessionMessages = detail.messages ?? [];
      const lastUserForRetry = [...sessionMessages]
        .reverse()
        .find((message) => message.role === 'user');
      const pendingMessages = sessionMessages.map((message): ChatMessage =>
        message.role === 'assistant' && message.agent_run_id
          ? {
              ...message,
              run_scope: {
                requested_scope: null,
                requested_filters: null,
                scope: null,
                retrieved_version_ids: null,
                state: 'pending',
                source: 'agent_run',
              },
            }
          : message,
      );
      set({
        messages: pendingMessages,
        messagesLoading: false,
        messagesError: null,
        lastQuestion: lastUserForRetry?.content ?? null,
      });

      // 最终契约：消息本身不含范围；通过 assistant.agent_run_id 读取权威 AgentRun。
      const runIds = [
        ...new Set(
          sessionMessages
            .filter((message) => message.role === 'assistant' && message.agent_run_id)
            .map((message) => message.agent_run_id as string),
        ),
      ];
      const results = new Map<string, { run?: AgentRun; error?: ApiError }>();
      for (let offset = 0; offset < runIds.length; offset += 4) {
        if (seq !== sessionLoadSeq || controller.signal.aborted) return;
        const batch = runIds.slice(offset, offset + 4);
        const settled = await Promise.allSettled(
          batch.map((runId) => getAgentRun(runId, controller.signal)),
        );
        if (seq !== sessionLoadSeq || controller.signal.aborted) return;
        for (let index = 0; index < batch.length; index += 1) {
          const runId = batch[index];
          const result = settled[index];
          if (!runId || !result) continue;
          if (result.status === 'fulfilled') {
            results.set(runId, { run: result.value });
          } else {
            const apiError = asApiError(result.reason);
            if (apiError.code === 'ABORTED') return;
            results.set(runId, { error: apiError });
          }
        }
      }

      const hydratedMessages = sessionMessages.map((message): ChatMessage => {
        if (message.role !== 'assistant' || !message.agent_run_id) return message;
        const result = results.get(message.agent_run_id);
        if (result?.run) return attachRunScopeToMessage(message, result.run).message;
        return {
          ...message,
          run_scope: result?.error
            ? errorRunScopeView(result.error)
            : {
                requested_scope: null,
                requested_filters: null,
                scope: null,
                retrieved_version_ids: null,
                state: 'error',
                source: 'agent_run',
                warning: null,
                legacy: false,
                error: 'RUN_NOT_LOADED · 未取得该消息的关联执行记录。',
              },
        };
      });
      const lastAssistant = [...hydratedMessages]
        .reverse()
        .find((message) => message.role === 'assistant' && message.agent_run_id);
      const lastRunResult = lastAssistant?.agent_run_id
        ? results.get(lastAssistant.agent_run_id)
        : undefined;
      const lastRun = lastRunResult?.run;
      const lastRunError = lastRunResult?.error;
      const lastOriginalMessage = sessionMessages.find(
        (message) => message.id === lastAssistant?.id,
      );
      const lastScopeAssessment = lastRun
        ? assessRunScopeTrust(
            lastRun.requested_scope,
            lastRun.scope,
            lastRun.retrieved_version_ids,
            lastOriginalMessage?.citations ?? [],
          )
        : null;
      const lastMessage = hydratedMessages.at(-1);
      const canRetry =
        Boolean(lastRun?.requested_scope && lastRun.requested_filters) &&
        lastMessage?.role === 'assistant' &&
        lastMessage.id === lastAssistant?.id;
      set({
        messages: hydratedMessages,
        messagesLoading: false,
        lastQuestion: lastUserForRetry?.content ?? null,
        lastFilters: lastRun?.requested_filters ?? null,
        lastHistoryScope: lastRun?.requested_scope ?? null,
        lastRequestScopeKnown: canRetry,
        trace: lastRun
          ? {
              ...lastRun,
              scope_validation_warning:
                lastScopeAssessment?.problem ?? lastRun.scope_validation_warning ?? null,
            }
          : null,
        traceLoading: false,
        traceError: lastRunError ?? null,
        confirmedHistoryScope: lastRun?.scope ?? null,
        historyScopeNotice: lastScopeAssessment?.problem ?? null,
        retrievedVersionIds: lastRun?.retrieved_version_ids ?? null,
      });
    } catch (error) {
      if (seq !== sessionLoadSeq || isAbortedError(error)) return;
      const apiError = asApiError(error);
      set({
        messagesLoading: false,
        messagesError: apiError,
        sessionNotFound: apiError.status === 404 || apiError.code === 'SESSION_NOT_FOUND',
      });
    }
  },

  loadTrace: async (runId) => {
    // 流式执行期间轨迹由当前 SSE 独占；历史入口被禁用，store 再兜底拒绝覆盖。
    if (get().streaming) return;
    const seq = ++traceSeq;
    set({ trace: null, traceLoading: true, traceError: null });
    try {
      const run = await getAgentRun(runId);
      if (seq !== traceSeq) return;
      const target = get().messages.find((message) => message.agent_run_id === runId);
      const attached = target ? attachRunScopeToMessage(target, run) : null;
      const traceWarning = attached?.scopeProblem ?? run.scope_validation_warning ?? null;
      set((state) => {
        const lastMessage = state.messages.at(-1);
        const isLastRun = lastMessage?.role === 'assistant' && lastMessage.agent_run_id === runId;
        return {
          trace: traceWarning ? { ...run, scope_validation_warning: traceWarning } : run,
          traceLoading: false,
          traceError: null,
          messages: state.messages.map((message) =>
            message.agent_run_id === runId
              ? attachRunScopeToMessage(message, run).message
              : message,
          ),
          ...(isLastRun
            ? {
                lastHistoryScope: run.requested_scope ?? null,
                lastFilters: run.requested_filters ?? null,
                lastRequestScopeKnown: Boolean(run.requested_scope && run.requested_filters),
                confirmedHistoryScope: run.scope ?? null,
                historyScopeNotice: attached?.scopeProblem ?? state.historyScopeNotice ?? null,
                retrievedVersionIds: run.retrieved_version_ids ?? null,
              }
            : {}),
        };
      });
    } catch (error) {
      if (seq !== traceSeq || isAbortedError(error)) return;
      set({ trace: null, traceLoading: false, traceError: asApiError(error) });
    }
  },

  resetForNewChat: () => {
    get().stopStreaming();
    loadSessionAbort?.abort();
    loadSessionAbort = null;
    ++sessionLoadSeq;
    ++traceSeq;
    set({
      activeSessionId: null,
      conversationEpoch: get().conversationEpoch + 1,
      messages: [],
      messagesLoading: false,
      messagesError: null,
      sessionNotFound: false,
      streaming: false,
      streamStatus: 'idle',
      stopped: false,
      activeAssistantId: null,
      currentRunId: null,
      citations: [],
      retrievalInfo: null,
      graphHighlightIds: [],
      degradedReason: null,
      streamError: null,
      confirmedHistoryScope: null,
      historyScopeNotice: null,
      retrievedVersionIds: null,
      retryBlockedNotice: null,
      lastQuestion: null,
      lastFilters: null,
      lastHistoryScope: null,
      lastRequestScopeKnown: false,
      trace: null,
      traceLoading: false,
      traceError: null,
    });
  },

  sendMessage: async (question, filters, options) => {
    if (get().streaming) return;
    const trimmed = question.trim();
    if (!trimmed || trimmed.length > 1000) return;
    const history = normalizeRequestedHistoryScope(options?.history);
    if (!history.ok) {
      set({
        streamStatus: 'error',
        streamError: {
          code: 'CLIENT_HISTORY_SCOPE_INVALID',
          message: history.error,
          recoverable: true,
        },
      });
      return;
    }
    const requestedScope: RequestedHistoryScope = history.scope ?? {
      include_history: false,
      version_ids: [],
      versions: [],
    };
    const requestedFilters = normalizeRequestFilters(filters ?? undefined);
    const seq = ++streamSeq;
    ++sessionLoadSeq;
    loadSessionAbort?.abort();
    loadSessionAbort = null;
    ++traceSeq;
    const controller = new AbortController();
    activeAbort = controller;
    set({
      streaming: true,
      streamStatus: 'connecting',
      stopped: false,
      streamError: null,
      degradedReason: null,
      confirmedHistoryScope: null,
      historyScopeNotice: null,
      retrievedVersionIds: null,
      retryBlockedNotice: null,
      citations: [],
      retrievalInfo: null,
      graphHighlightIds: [],
      currentRunId: null,
      trace: null,
      traceLoading: false,
      traceError: null,
      lastQuestion: trimmed,
      lastFilters: requestedFilters,
      lastHistoryScope: {
        include_history: requestedScope.include_history,
        version_ids: [...requestedScope.version_ids],
      },
      lastRequestScopeKnown: true,
    });

    let sid = get().activeSessionId;
    try {
      if (!sid) {
        const summary = await createSession(trimmed.slice(0, 30), controller.signal);
        if (seq !== streamSeq) return;
        sid = summary.id;
        set((state) => ({
          activeSessionId: summary.id,
          sessions: [summary, ...state.sessions.filter((item) => item.id !== summary.id)],
        }));
      }
    } catch (error) {
      if (seq !== streamSeq) return;
      const apiError = asApiError(error);
      if (apiError.code === 'ABORTED') {
        set({ streaming: false, streamStatus: 'canceled', stopped: true });
      } else {
        set({
          streaming: false,
          streamStatus: 'error',
          streamError: { code: apiError.code, message: apiError.message, error: apiError },
        });
      }
      activeAbort = null;
      return;
    }

    if (seq !== streamSeq || !sid) return;
    const now = new Date().toISOString();
    const assistantId = `local_assistant_${seq}`;
    const userMessage: ChatMessage = {
      id: `local_user_${seq}`,
      role: 'user',
      content: trimmed,
      status: 'completed',
      agent_run_id: null,
      created_at: now,
    };
    const assistantMessage: ChatMessage = {
      id: assistantId,
      role: 'assistant',
      content: '',
      status: 'streaming',
      agent_run_id: null,
      created_at: now,
      citations: [],
      run_scope: initialRunScopeView(requestedScope, requestedFilters),
    };
    set((state) => ({
      activeAssistantId: assistantId,
      messages:
        options?.appendUser === false
          ? [...state.messages, assistantMessage]
          : [...state.messages, userMessage, assistantMessage],
    }));

    const sessionId = sid;
    let startupScope: HistoryScope | null = null;
    let retrievedVersionIds: string[] = [];
    let retrievalFieldKnown = false;
    let retrievalFieldMissing = false;
    const retrievalScopes: HistoryScope[] = [];
    const updateAssistantScope = (patch: Partial<RunScopeView>): void => {
      set((state) => ({
        messages: state.messages.map((message) =>
          message.id === assistantId && message.run_scope
            ? { ...message, run_scope: { ...message.run_scope, ...patch } }
            : message,
        ),
      }));
    };
    const upsertStep = (step: AgentStep): void => {
      set((state) => {
        const trace = state.trace;
        if (!trace) return {};
        const steps = [...(trace.steps ?? [])];
        const index = steps.findIndex((item) => item.step_index === step.step_index);
        if (index >= 0) {
          const existing = steps[index];
          if (existing) steps[index] = { ...existing, ...step };
        } else {
          steps.push(step);
        }
        steps.sort((a, b) => a.step_index - b.step_index);
        return {
          trace: {
            ...trace,
            steps,
            tool_call_count: steps.filter((item) => item.step_type === 'tool').length,
          },
        };
      });
    };
    const liveRetrieved = (): string[] | null =>
      retrievalFieldMissing ? null : retrievalFieldKnown ? [...retrievedVersionIds] : null;

    const handleEvent = (event: TypedSseEvent): void => {
      if (seq !== streamSeq) return;
      switch (event.event) {
        case 'agent_start': {
          const data = event.data;
          startupScope = data.scope ?? null;
          set({
            currentRunId: data.run_id,
            streamStatus: 'streaming',
            trace: {
              id: data.run_id,
              session_id: data.session_id,
              user_message_id: data.user_message_id,
              assistant_message_id: null,
              intent: null,
              status: 'running',
              tool_call_count: 0,
              retry_count: 0,
              llm_call_count: 0,
              total_tokens: 0,
              total_latency_ms: null,
              degraded_reason: data.degraded_mode
                ? '后端已进入降级模式，将优先返回可用的检索结果。'
                : null,
              created_at: new Date().toISOString(),
              finished_at: null,
              steps: [],
              requested_scope: cloneHistoryScope(requestedScope),
              requested_filters: { ...requestedFilters },
              scope: null,
              retrieved_version_ids: null,
            },
            messages: get().messages.map((message) =>
              message.id === assistantId && message.run_scope
                ? {
                    ...message,
                    run_scope: {
                      ...message.run_scope,
                      startup_scope: startupScope,
                      source: 'sse',
                    },
                  }
                : message,
            ),
          });
          return;
        }
        case 'plan_ready': {
          const data = event.data;
          const planSummary = data.plan
            .map((item) => `${TOOL_LABEL[item.tool] ?? item.tool}（${item.args_summary}）`)
            .join(' → ');
          upsertStep({
            step_index: -1,
            step_type: 'node',
            node_name: 'plan',
            node_label: '制定检索计划',
            status: 'succeeded',
            summary: `公开计划：${planSummary || '不调用工具'}；共 ${data.plan.length} 项`,
            input_json: null,
            output_summary: null,
            latency_ms: null,
          });
          set((state) =>
            state.trace
              ? {
                  trace: {
                    ...state.trace,
                    intent: data.intent,
                    public_plan: data.plan.map((item: PlanItem) => ({ ...item })),
                  },
                }
              : {},
          );
          return;
        }
        case 'tool_start': {
          const data = event.data;
          upsertStep({
            step_index: data.step,
            step_type: 'tool',
            tool_name: data.tool,
            tool_label: TOOL_LABEL[data.tool] ?? data.tool,
            input_json: { args_summary: data.args_summary },
            output_summary: null,
            status: 'running',
            latency_ms: null,
            summary: null,
            error_message: null,
          });
          return;
        }
        case 'tool_result': {
          const data = event.data;
          upsertStep({
            step_index: data.step,
            step_type: 'tool',
            tool_name: data.tool,
            tool_label: TOOL_LABEL[data.tool] ?? data.tool,
            status: data.ok ? 'succeeded' : 'failed',
            output_summary: data.summary,
            summary: data.summary,
            latency_ms: data.latency_ms,
            count: data.count ?? null,
            error_message: data.ok ? null : data.summary,
          });
          return;
        }
        case 'retrieval_result': {
          const data = event.data;
          if (data.scope !== undefined && data.scope !== null) retrievalScopes.push(data.scope);
          if (data.retrieved_version_ids === undefined || data.retrieved_version_ids === null) {
            retrievalFieldMissing = true;
          } else {
            retrievalFieldKnown = true;
            retrievedVersionIds = mergeRetrievedVersionIds(
              retrievedVersionIds,
              data.retrieved_version_ids,
            );
          }
          const aggregated = liveRetrieved();
          updateAssistantScope({ retrieved_version_ids: aggregated });
          set({
            retrievalInfo: data,
            retrievedVersionIds: aggregated,
            trace: get().trace
              ? { ...(get().trace as AgentRun), retrieved_version_ids: aggregated }
              : get().trace,
          });
          return;
        }
        case 'citation': {
          const citation = event.data;
          set((state) => ({
            citations: [
              ...state.citations.filter((item) => item.citation_index !== citation.citation_index),
              citation,
            ].sort((a, b) => a.citation_index - b.citation_index),
          }));
          return;
        }
        case 'graph_update': {
          const data = event.data;
          set((state) => ({
            graphHighlightIds:
              data.mode === 'replace'
                ? [...data.highlight_ids]
                : [...new Set([...state.graphHighlightIds, ...data.highlight_ids])],
          }));
          return;
        }
        case 'answer_delta': {
          const delta = event.data.delta;
          set((state) => ({
            messages: state.messages.map((message) =>
              message.id === assistantId
                ? { ...message, content: message.content + delta }
                : message,
            ),
          }));
          return;
        }
        case 'error': {
          const data = event.data;
          set({
            streamError: {
              code: data.code,
              message: data.message,
              recoverable: data.recoverable,
            },
          });
          return;
        }
        case 'done': {
          const data = event.data;
          const current = get();
          const assistant = current.messages.find((item) => item.id === assistantId);
          const trust = trustFieldsFromDone(data);
          const rejected = trust.citation_status === 'invalid';
          const finalContent = rejected ? '' : (assistant?.content ?? '');
          const observedCitations = rejected ? [] : current.citations;
          const finalScope = data.scope ?? null;
          const doneScopeProvided = data.scope !== undefined && data.scope !== null;
          const retrievalScopeProblem = retrievalScopes.some(
            (scope) =>
              !scopeMatches(scope, requestedScope) ||
              (finalScope !== null && !scopeMatches(scope, finalScope)),
          );
          const startupVsDone =
            startupScope !== null && finalScope !== null && !scopeMatches(startupScope, finalScope);
          const startupWithoutDone = startupScope !== null && finalScope === null;
          let scopeProblem: string | null = null;
          let scopeReasonCode: 'scope_unconfirmed' | 'scope_mismatch' | null = null;
          if (startupVsDone) {
            scopeProblem =
              'agent_start.scope 与终态 done.scope 不一致，存在契约异常，不能信任最终执行范围。';
            scopeReasonCode = 'scope_mismatch';
          } else if (startupWithoutDone) {
            scopeProblem =
              'agent_start.scope 已提供但终态 done.scope 缺失或为 null，不能确认最终执行范围。';
            scopeReasonCode = 'scope_unconfirmed';
          } else if (retrievalScopeProblem) {
            scopeProblem =
              'retrieval_result.scope 与请求或终态 scope 不一致，存在契约异常，不能确认实际执行范围。';
            scopeReasonCode = 'scope_mismatch';
          } else {
            scopeProblem = historyScopeProblem(requestedScope, finalScope);
            if (scopeProblem) {
              scopeReasonCode = finalScope === null ? 'scope_unconfirmed' : 'scope_mismatch';
            }
          }
          const finalRetrieved = retrievalFieldMissing
            ? null
            : retrievalFieldKnown
              ? [...retrievedVersionIds]
              : doneScopeProvided
                ? []
                : null;
          // 显式历史的可信 scope 是严格白名单：实际命中、最终引用越界或引用缺少
          // version_id 而无法核实时，不能继续把这些引用当作可信来源展示。
          // current-only 的 scope.version_ids=[] 不是空白名单，不能参与该限制。
          const evidenceViolations = findScopeEvidenceViolations(
            finalScope,
            finalRetrieved,
            observedCitations,
          );
          const evidenceProblem = scopeEvidenceProblem(evidenceViolations);
          if (evidenceProblem) {
            scopeProblem = scopeProblem ? `${scopeProblem} ${evidenceProblem}` : evidenceProblem;
            scopeReasonCode = 'scope_mismatch';
          }
          // 范围未确认/不一致/证据越界时保留可见回答，但降级并清空最终引用列表，
          // 避免“引用合法”标签、引用抽屉或高亮被误读为可信来源。
          const citations = scopeProblem ? [] : observedCitations;
          const outcome = deriveFinalMessageOutcome({
            status: data.status,
            degraded: data.degraded || Boolean(data.degraded_reason),
            content: finalContent,
            trust,
            streamError: current.streamError,
            scopeProblem,
          });
          const finalStatus = outcome.status;
          const finalRunScope: RunScopeView = {
            requested_scope: structuredClone(requestedScope),
            requested_filters: structuredClone(requestedFilters),
            startup_scope: startupScope === null ? null : cloneHistoryScope(startupScope),
            scope: finalScope === null ? null : cloneHistoryScope(finalScope),
            retrieved_version_ids: finalRetrieved === null ? null : [...finalRetrieved],
            state: 'loaded',
            source: 'sse',
            warning: scopeProblem,
            error: null,
            legacy: false,
          };
          const degradedReason =
            finalStatus === 'degraded'
              ? scopeProblem ||
                (data.degraded_reason && DEGRADED_REASON_LABEL[data.degraded_reason]) ||
                data.degraded_reason ||
                outcome.degradedReasonHint ||
                current.streamError?.message ||
                '后端返回安全降级结果，请结合提示核对引用与证据。'
              : null;
          const nextStreamError =
            outcome.notice ??
            (finalStatus === 'failed' && !current.streamError
              ? { code: 'CHAT_FAILED', message: '本次回答生成失败，请重试。', recoverable: true }
              : current.streamError);
          set((state) => ({
            messages: state.messages.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    id: data.message_id,
                    content: finalContent,
                    status: finalStatus,
                    agent_run_id: data.run_id,
                    token_count: data.total_tokens,
                    latency_ms: data.total_latency_ms,
                    citations,
                    degraded_reason: data.degraded_reason ?? scopeReasonCode,
                    run_scope: finalRunScope,
                    ...trust,
                  }
                : message,
            ),
            activeAssistantId: null,
            currentRunId: data.run_id,
            citations,
            streamStatus:
              finalStatus === 'completed'
                ? 'completed'
                : finalStatus === 'degraded'
                  ? 'degraded'
                  : 'error',
            stopped: finalStatus === 'failed' ? false : state.stopped,
            degradedReason,
            streamError: nextStreamError,
            confirmedHistoryScope: finalScope === null ? null : cloneHistoryScope(finalScope),
            historyScopeNotice: scopeProblem,
            retrievedVersionIds: finalRetrieved === null ? null : [...finalRetrieved],
            trace: state.trace
              ? {
                  ...state.trace,
                  id: data.run_id,
                  status: runStatusFromMessage(finalStatus),
                  tool_call_count: data.tool_call_count,
                  total_tokens: data.total_tokens,
                  total_latency_ms: data.total_latency_ms,
                  degraded_reason: data.degraded_reason ?? state.trace.degraded_reason,
                  finished_at: new Date().toISOString(),
                  requested_scope: cloneHistoryScope(requestedScope),
                  requested_filters: { ...requestedFilters },
                  scope: finalScope === null ? null : cloneHistoryScope(finalScope),
                  retrieved_version_ids: finalRetrieved === null ? null : [...finalRetrieved],
                  scope_validation_warning: scopeProblem,
                }
              : state.trace,
          }));
          return;
        }
      }
    };

    const requestFilters = {
      semester_ids: requestedFilters.semester_ids.length ? requestedFilters.semester_ids : null,
      course_ids: requestedFilters.course_ids.length ? requestedFilters.course_ids : null,
      doc_types: requestedFilters.doc_types.length ? requestedFilters.doc_types : null,
    };

    try {
      await streamChat(
        {
          session_id: sessionId,
          question: trimmed,
          ...requestFilters,
          ...(requestedScope.include_history
            ? {
                include_history: true,
                version_ids: [...requestedScope.version_ids],
              }
            : {}),
          stream: true,
        },
        handleEvent,
        controller.signal,
      );
    } catch (error) {
      if (seq !== streamSeq) return;
      const apiError = asApiError(error);
      const aborted = apiError.code === 'ABORTED' || get().stopped;
      const previousError = get().streamError;
      const scopeIssue = historyScopeProblem(requestedScope, get().confirmedHistoryScope);
      const explicitFailureNotice = requestedScope.include_history
        ? `${scopeIssue ?? '本次显式历史请求未获得成功终态。'} 本次历史请求未自动改用当前版本重试。`
        : scopeIssue;
      const notice: StreamErrorNotice | null = aborted
        ? null
        : previousError && apiError.code === 'SSE_PROTOCOL_ERROR'
          ? {
              code: apiError.code,
              message: `${previousError.code}：${previousError.message}；${apiError.message}`,
              recoverable: false,
              error: apiError,
            }
          : { code: apiError.code, message: apiError.message, error: apiError };
      const errorText = `${apiError.code} · ${apiError.message}`;
      set((state) => ({
        messages: state.messages.map((message) => {
          if (message.id !== assistantId || message.status !== 'streaming') return message;
          const existing =
            message.run_scope ?? initialRunScopeView(requestedScope, requestedFilters);
          return {
            ...message,
            status: 'failed',
            // 流未收到 done 时也要保留已到达的引用，供用户核对部分回答。
            citations: state.citations.map((citation) => ({ ...citation })),
            run_scope: {
              ...existing,
              state: 'error',
              error: errorText,
              warning: scopeIssue ?? existing.warning ?? null,
            },
          };
        }),
        streamStatus: aborted ? 'canceled' : 'error',
        stopped: aborted,
        streamError: notice,
        historyScopeNotice: aborted ? null : explicitFailureNotice,
        trace: state.trace
          ? {
              ...state.trace,
              status: 'failed',
              finished_at: new Date().toISOString(),
              scope_validation_warning: scopeIssue ?? state.trace.scope_validation_warning ?? null,
            }
          : state.trace,
      }));
    } finally {
      if (seq === streamSeq) {
        set({ streaming: false, activeAssistantId: null });
        activeAbort = null;
        void get().fetchSessions({ silent: true });
      }
    }
  },

  stopStreaming: () => {
    const controller = activeAbort;
    if (!controller && !get().streaming) return;
    ++streamSeq;
    controller?.abort();
    activeAbort = null;
    const assistantId = get().activeAssistantId;
    set((state) => ({
      streaming: false,
      streamStatus: 'canceled',
      stopped: true,
      streamError: null,
      historyScopeNotice: null,
      activeAssistantId: null,
      messages: state.messages.map((message) =>
        message.id === assistantId && message.status === 'streaming'
          ? {
              ...message,
              status: 'failed',
              citations: state.citations.map((citation) => ({ ...citation })),
              run_scope: message.run_scope
                ? {
                    ...message.run_scope,
                    state: 'error' as const,
                    error: 'CANCELED · 用户已停止本地接收；未收到 done.scope。',
                    warning:
                      message.run_scope.warning ??
                      '用户已停止本地接收，未获得 done.scope 终态执行范围确认。',
                  }
                : message.run_scope,
            }
          : message,
      ),
      trace: state.trace
        ? {
            ...state.trace,
            status: 'failed',
            finished_at: new Date().toISOString(),
            scope_validation_warning:
              state.trace.scope_validation_warning ??
              '用户已停止本地接收；未收到 done.scope，终态执行范围未确认。',
          }
        : state.trace,
    }));
  },

  retryLast: async () => {
    if (get().streaming || retryInProgress) return;
    const snapshot = get();
    const question = snapshot.lastQuestion;
    const requestedScope = snapshot.lastHistoryScope;
    const requestedFilters = snapshot.lastFilters;
    if (!question) return;
    if (!snapshot.lastRequestScopeKnown || requestedScope === null || requestedFilters === null) {
      set({
        retryBlockedNotice:
          '原始请求范围或过滤器未记录（可能是旧 AgentRun），无法自动重试；请重新选择范围后再提问。',
      });
      return;
    }
    const expectedEpoch = snapshot.conversationEpoch;
    const expectedSessionId = snapshot.activeSessionId;
    retryInProgress = true;
    try {
      set({ retryBlockedNotice: null });
      let historyForRetry: RequestedHistoryScope | undefined;
      if (requestedScope.include_history) {
        let catalog;
        try {
          catalog = await loadHistoryVersionCatalog(
            chatFiltersFromRequestFilters(requestedFilters),
          );
        } catch (error) {
          if (get().conversationEpoch !== expectedEpoch) return;
          const apiError = asApiError(error);
          set({
            retryBlockedNotice: `无法核验原请求的版本范围（${apiError.code}）；已阻止自动重试，请重新选择范围后再发送。`,
          });
          return;
        }
        if (
          get().conversationEpoch !== expectedEpoch ||
          get().activeSessionId !== expectedSessionId ||
          get().streaming
        ) {
          return;
        }
        const selected = buildRequestedHistoryScope(catalog.options, requestedScope.version_ids);
        if (!selected) {
          set({
            lastRequestScopeKnown: false,
            retryBlockedNotice:
              '原请求的历史版本已失效、不可用或不在原检索范围内；已阻止自动重试。请重新选择版本范围后手动发送。',
          });
          return;
        }
        historyForRetry = selected;
      }
      if (
        get().conversationEpoch !== expectedEpoch ||
        get().activeSessionId !== expectedSessionId ||
        get().streaming
      ) {
        return;
      }
      const messages = [...get().messages];
      const last = messages[messages.length - 1];
      if (last?.role === 'assistant' && last.status !== 'completed') messages.pop();
      const trailing = messages[messages.length - 1];
      const hasUserMessage = trailing?.role === 'user' && trailing.content === question;
      set({ messages });
      await get().sendMessage(question, chatFiltersFromRequestFilters(requestedFilters), {
        appendUser: !hasUserMessage,
        history: historyForRetry,
      });
    } finally {
      retryInProgress = false;
    }
  },

  renameSession: async (id, title) => {
    const updated = await renameSessionApi(id, title.trim());
    set((state) => ({
      sessions: state.sessions.map((item) => (item.id === id ? updated : item)),
    }));
  },

  deleteSession: async (id) => {
    await deleteSessionApi(id);
    if (get().activeSessionId === id) {
      if (get().streaming) get().stopStreaming();
      get().resetForNewChat();
    }
    set((state) => ({ sessions: state.sessions.filter((item) => item.id !== id) }));
  },

  reset: () => {
    activeAbort?.abort();
    activeAbort = null;
    loadSessionAbort?.abort();
    loadSessionAbort = null;
    ++streamSeq;
    ++sessionLoadSeq;
    ++traceSeq;
    ++sessionsSeq;
    set({ ...initialState });
  },
}));
