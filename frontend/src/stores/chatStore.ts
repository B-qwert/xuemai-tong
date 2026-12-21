/**
 * 智能问答状态机。只保存当前会话的消息与流式视图，不持久化对话内容。
 * 用递增序号与 AbortController 防止旧请求/旧会话覆盖新状态。
 */

import { create } from 'zustand';

import { getAgentRun } from '@/api/agent';
import { streamChat } from '@/api/chat';
import { isAbortedError, toApiError, type ApiError } from '@/api/client';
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
  RetrievalInfo,
  SessionSummary,
  StreamErrorNotice,
  StreamStatus,
  TypedSseEvent,
} from '@/types/chat';
import { AGENT_INTENT_LABEL, DEGRADED_REASON_LABEL, TOOL_LABEL } from '@/utils/labels';

interface SendOptions {
  appendUser?: boolean;
}

interface ChatState {
  sessions: SessionSummary[];
  sessionsLoading: boolean;
  sessionsError: ApiError | null;
  activeSessionId: string | null;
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
  lastQuestion: string | null;
  lastFilters: ChatFilters | null;
  trace: AgentRun | null;
  traceLoading: boolean;
  traceError: ApiError | null;
  fetchSessions: (options?: { silent?: boolean }) => Promise<void>;
  loadSession: (id: string) => Promise<void>;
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
  lastQuestion: null as string | null,
  lastFilters: null as ChatFilters | null,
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

function asApiError(error: unknown): ApiError {
  return toApiError(error) as ApiError;
}

function messageStatusFromDone(status: string): MessageStatus {
  if (status === 'succeeded') return 'completed';
  if (status === 'failed') return 'failed';
  return 'degraded';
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

  loadSession: async (id) => {
    if (get().streaming) get().stopStreaming();
    ++sessionLoadSeq;
    ++traceSeq;
    const seq = sessionLoadSeq;
    const controller = new AbortController();
    loadSessionAbort?.abort();
    loadSessionAbort = controller;
    set({
      activeSessionId: id,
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
      lastQuestion: null,
      lastFilters: null,
      trace: null,
      traceLoading: false,
      traceError: null,
    });
    try {
      const detail = await getSession(id, { signal: controller.signal, messageLimit: 200 });
      if (seq !== sessionLoadSeq) return;
      set({ messages: detail.messages ?? [], messagesLoading: false, messagesError: null });
      const lastAssistant = [...(detail.messages ?? [])]
        .reverse()
        .find((m) => m.role === 'assistant' && m.agent_run_id);
      if (lastAssistant?.agent_run_id) {
        await get().loadTrace(lastAssistant.agent_run_id);
      }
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
    const seq = ++traceSeq;
    set({ traceLoading: true, traceError: null });
    try {
      const run = await getAgentRun(runId);
      if (seq !== traceSeq) return;
      set({ trace: run, traceLoading: false, traceError: null });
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
      lastQuestion: null,
      lastFilters: null,
      trace: null,
      traceLoading: false,
      traceError: null,
    });
  },

  sendMessage: async (question, filters, options) => {
    if (get().streaming) return;
    const trimmed = question.trim();
    if (!trimmed || trimmed.length > 1000) return;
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
      citations: [],
      retrievalInfo: null,
      graphHighlightIds: [],
      currentRunId: null,
      trace: null,
      traceLoading: false,
      traceError: null,
      lastQuestion: trimmed,
      lastFilters: filters ?? null,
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
        set({ streaming: false, streamStatus: 'idle', stopped: true });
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
    };
    set((state) => ({
      activeAssistantId: assistantId,
      messages:
        options?.appendUser === false
          ? [...state.messages, assistantMessage]
          : [...state.messages, userMessage, assistantMessage],
    }));

    const sessionId = sid;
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

    const handleEvent = (event: TypedSseEvent): void => {
      if (seq !== streamSeq) return;
      switch (event.event) {
        case 'agent_start': {
          const data = event.data;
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
            },
          });
          return;
        }
        case 'plan_ready': {
          const data = event.data;
          upsertStep({
            step_index: 0,
            step_type: 'node',
            node_name: 'plan',
            node_label: '制定检索计划',
            status: 'succeeded',
            summary: `识别意图：${AGENT_INTENT_LABEL[data.intent] ?? data.intent}；计划调用 ${data.plan.length} 个工具`,
            input_json: null,
            output_summary: null,
            latency_ms: null,
          });
          set((state) => (state.trace ? { trace: { ...state.trace, intent: data.intent } } : {}));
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
          set({ retrievalInfo: event.data });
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
          const finalStatus = messageStatusFromDone(data.status);
          const trust = trustFieldsFromDone(data);
          const citations = current.citations;
          const degradedReason =
            finalStatus === 'degraded'
              ? (data.degraded_reason && DEGRADED_REASON_LABEL[data.degraded_reason]) ||
                data.degraded_reason ||
                current.streamError?.message ||
                '后端返回安全降级结果，请结合提示核对引用与证据。'
              : null;
          set((state) => ({
            messages: state.messages.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    id: data.message_id,
                    content: assistant?.content ?? message.content,
                    status: finalStatus,
                    agent_run_id: data.run_id,
                    token_count: data.total_tokens,
                    latency_ms: data.total_latency_ms,
                    citations,
                    degraded_reason: data.degraded_reason ?? null,
                    ...trust,
                  }
                : message,
            ),
            activeAssistantId: null,
            currentRunId: data.run_id,
            streamStatus:
              finalStatus === 'completed'
                ? 'completed'
                : finalStatus === 'degraded'
                  ? 'degraded'
                  : 'error',
            stopped: finalStatus === 'failed' ? false : state.stopped,
            degradedReason,
            streamError:
              finalStatus === 'failed' && !state.streamError
                ? { code: 'CHAT_FAILED', message: '本次回答生成失败，请重试。', recoverable: true }
                : state.streamError,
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
                }
              : state.trace,
          }));
          return;
        }
      }
    };

    const requestFilters = {
      semester_ids: filters?.semester_ids?.length ? filters.semester_ids : null,
      course_ids: filters?.course_ids?.length ? filters.course_ids : null,
      doc_types: filters?.doc_types?.length ? filters.doc_types : null,
    };

    try {
      await streamChat(
        { session_id: sessionId, question: trimmed, ...requestFilters, stream: true },
        handleEvent,
        controller.signal,
      );
    } catch (error) {
      if (seq !== streamSeq) return;
      const apiError = asApiError(error);
      const aborted = apiError.code === 'ABORTED' || get().stopped;
      set((state) => ({
        messages: state.messages.map((message) =>
          message.id === assistantId && message.status === 'streaming'
            ? { ...message, status: 'failed' }
            : message,
        ),
        streamStatus: aborted ? 'idle' : 'error',
        stopped: aborted,
        streamError: aborted
          ? null
          : { code: apiError.code, message: apiError.message, error: apiError },
        trace: state.trace
          ? {
              ...state.trace,
              status: 'failed',
              finished_at: new Date().toISOString(),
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
      streamStatus: 'idle',
      stopped: true,
      streamError: null,
      activeAssistantId: null,
      messages: state.messages.map((message) =>
        message.id === assistantId && message.status === 'streaming'
          ? { ...message, status: 'failed' }
          : message,
      ),
      trace: state.trace
        ? { ...state.trace, status: 'failed', finished_at: new Date().toISOString() }
        : state.trace,
    }));
  },

  retryLast: async () => {
    if (get().streaming) return;
    const question = get().lastQuestion;
    if (!question) return;
    const messages = [...get().messages];
    const last = messages[messages.length - 1];
    if (last?.role === 'assistant' && last.status !== 'completed') messages.pop();
    const trailing = messages[messages.length - 1];
    const hasUserMessage = trailing?.role === 'user' && trailing.content === question;
    set({ messages });
    await get().sendMessage(question, get().lastFilters ?? undefined, {
      appendUser: !hasUserMessage,
    });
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
