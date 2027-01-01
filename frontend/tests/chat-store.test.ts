/** 阶段七状态机：取消、旧流隔离、流式中轨迹保护、历史重试字段与拒绝终态。 */

import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ChatFilters, ChatRequest, TypedSseEvent } from '@/types/chat';
import type { HistoryScope, RequestedHistoryScope } from '@/types/history';

const streamMock = vi.hoisted(() => vi.fn());

vi.mock('@/api/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/chat')>();
  return { ...actual, streamChat: streamMock };
});

const SESSION_ID = 'ses_01HQ0000000000000000001';
let useChatStore: typeof import('@/stores/chatStore').useChatStore;
let resetChatMockDatabase: typeof import('@/mock/mockDatabase').resetMockDatabase;

beforeAll(async () => {
  // setup.ts 已载入默认 store；这里重置模块注册表后动态载入，让 store 使用本文件的 streamChat mock。
  vi.resetModules();
  ({ useChatStore } = await import('@/stores/chatStore'));
  ({ resetMockDatabase: resetChatMockDatabase } = await import('@/mock/mockDatabase'));
});

function deferred(): {
  promise: Promise<void>;
  resolve: () => void;
  reject: (reason?: unknown) => void;
} {
  let resolve!: () => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function startEvent(runId = 'run_new', sessionId = 'ses_new'): TypedSseEvent {
  return {
    event: 'agent_start',
    data: {
      run_id: runId,
      session_id: sessionId,
      user_message_id: 'msg_user_new',
      degraded_mode: false,
    },
  };
}

function doneEvent(overrides: Record<string, unknown> = {}): TypedSseEvent {
  return {
    event: 'done',
    data: {
      run_id: 'run_new',
      message_id: 'msg_assistant_new',
      status: 'succeeded',
      total_latency_ms: 120,
      total_tokens: 42,
      tool_call_count: 0,
      degraded: false,
      ...overrides,
    } as Extract<TypedSseEvent, { event: 'done' }>['data'],
  };
}

function deltaEvent(delta: string): TypedSseEvent {
  return { event: 'answer_delta', data: { delta } };
}

function startEventWithScope(scope: HistoryScope, runId = 'run_new'): TypedSseEvent {
  return {
    event: 'agent_start',
    data: {
      run_id: runId,
      session_id: 'ses_new',
      user_message_id: 'msg_user_new',
      degraded_mode: false,
      scope,
    },
  };
}

function retrievalEvent(
  scope: HistoryScope,
  retrievedVersionIds: string[] | null | undefined,
): TypedSseEvent {
  return {
    event: 'retrieval_result',
    data: {
      total: 1,
      top_k: 10,
      filters: {},
      scope,
      ...(retrievedVersionIds !== undefined ? { retrieved_version_ids: retrievedVersionIds } : {}),
    },
  };
}

/** 模拟一个等待手动推送事件的可取消流。 */
async function startPendingStream(
  question = '梯度下降的本质是什么？',
  options?: {
    appendUser?: boolean;
    history?: RequestedHistoryScope | null;
    filters?: ChatFilters;
  },
): Promise<{
  sendPromise: Promise<void>;
  onEvent: (event: TypedSseEvent) => void;
  finish: (event?: TypedSseEvent) => void;
  capturedRequest: () => ChatRequest | null;
}> {
  const pending = deferred();
  let capturedOnEvent: ((event: TypedSseEvent) => void) | null = null;
  let capturedRequest: ChatRequest | null = null;
  streamMock.mockImplementationOnce(
    (
      request: ChatRequest,
      onEvent: (event: TypedSseEvent) => void,
      signal?: AbortSignal,
    ): Promise<void> => {
      capturedRequest = request;
      capturedOnEvent = onEvent;
      signal?.addEventListener(
        'abort',
        () => pending.reject({ code: 'ABORTED', message: '请求已取消。' }),
        { once: true },
      );
      return pending.promise;
    },
  );
  const sendPromise = useChatStore.getState().sendMessage(question, options?.filters, options);
  await vi.waitFor(() => expect(streamMock).toHaveBeenCalledTimes(1));
  await vi.waitFor(() => expect(useChatStore.getState().activeAssistantId).not.toBeNull());
  return {
    sendPromise,
    onEvent: (event) => capturedOnEvent?.(event),
    finish: (event = doneEvent()) => {
      capturedOnEvent?.(event);
      pending.resolve();
    },
    capturedRequest: () => capturedRequest,
  };
}

beforeEach(() => {
  resetChatMockDatabase();
  useChatStore.getState().reset();
  streamMock.mockReset();
});

describe('chatStore 阶段七请求生命周期', () => {
  it('流式期间忽略重复提交；用户取消与网络失败区分，并保留已接收内容', async () => {
    const stream = await startPendingStream('请解释梯度下降');
    stream.onEvent(startEvent());
    stream.onEvent({
      event: 'citation',
      data: { citation_index: 1, citation_id: 'cit_partial', document_title: '部分回答来源' },
    });
    stream.onEvent(deltaEvent('已经接收的部分回答'));
    expect(useChatStore.getState().messages.at(-1)?.content).toBe('已经接收的部分回答');

    await useChatStore.getState().sendMessage('重复问题');
    expect(streamMock).toHaveBeenCalledTimes(1);
    expect(
      useChatStore.getState().messages.filter((message) => message.role === 'user'),
    ).toHaveLength(1);

    useChatStore.getState().stopStreaming();
    await stream.sendPromise;

    const stopped = useChatStore.getState();
    expect(stopped.streaming).toBe(false);
    expect(stopped.streamStatus).toBe('canceled');
    expect(stopped.stopped).toBe(true);
    expect(stopped.streamError).toBeNull();
    expect(stopped.messages.at(-1)).toMatchObject({
      content: '已经接收的部分回答',
      status: 'failed',
    });
    expect(stopped.messages.at(-1)?.citations).toEqual([
      { citation_index: 1, citation_id: 'cit_partial', document_title: '部分回答来源' },
    ]);

    // 模拟网络层在本地取消后仍送来旧事件：序号隔离，不得再改动已保留的回答。
    stream.onEvent(deltaEvent('旧请求迟到污染'));
    stream.onEvent(doneEvent());
    expect(useChatStore.getState().messages.at(-1)?.content).toBe('已经接收的部分回答');
    expect(useChatStore.getState().streamStatus).toBe('canceled');
  });

  it('切换会话时取消旧流，旧请求的迟到事件不污染新加载的历史消息', async () => {
    const stream = await startPendingStream('旧请求的问题');
    stream.onEvent(startEvent());
    stream.onEvent(deltaEvent('旧请求正文'));
    const oldSessionId = useChatStore.getState().activeSessionId;
    expect(oldSessionId).toBeTruthy();

    await Promise.all([stream.sendPromise, useChatStore.getState().loadSession(SESSION_ID)]);
    await vi.waitFor(() => expect(useChatStore.getState().messages.length).toBeGreaterThan(0));
    expect(useChatStore.getState().activeSessionId).toBe(SESSION_ID);
    expect(useChatStore.getState().streamStatus).toBe('idle');

    stream.onEvent(deltaEvent('旧请求在新会话里出现就不应存在'));
    stream.onEvent(doneEvent());
    const loaded = useChatStore.getState();
    expect(loaded.activeSessionId).toBe(SESSION_ID);
    expect(loaded.messages.some((message) => message.content.includes('旧请求'))).toBe(false);
    expect(loaded.messages.some((message) => message.status === 'streaming')).toBe(false);
    expect(loaded.lastQuestion).toContain('梯度下降');
  });

  it('流式期间拒绝历史轨迹覆盖 live trace，公开计划与工具状态来自当前事件', async () => {
    const stream = await startPendingStream('请追踪梯度下降');
    stream.onEvent(startEvent('run_live'));
    stream.onEvent({
      event: 'plan_ready',
      data: {
        intent: 'trace',
        plan: [
          { step: 1, tool: 'trace_knowledge', args_summary: '概念: 梯度下降' },
          { step: 2, tool: 'locate_source', args_summary: '定位: 最早证据' },
        ],
      },
    });
    stream.onEvent({
      event: 'tool_start',
      data: { step: 1, tool: 'trace_knowledge', args_summary: '概念: 梯度下降' },
    });

    expect(useChatStore.getState().trace?.id).toBe('run_live');
    await useChatStore.getState().loadTrace('run_01HQ0000000000000000001');
    expect(useChatStore.getState().trace?.id).toBe('run_live');
    expect(useChatStore.getState().trace?.public_plan).toHaveLength(2);
    expect(
      useChatStore.getState().trace?.steps?.find((step) => step.step_index === 1)?.status,
    ).toBe('running');

    stream.onEvent({
      event: 'tool_result',
      data: {
        step: 1,
        tool: 'trace_knowledge',
        ok: true,
        summary: '找到 2 个学期、3 门课程',
        latency_ms: 320,
        count: 3,
      },
    });
    stream.onEvent(deltaEvent('根据资料，梯度下降在不同学期均有出现。'));
    stream.finish(doneEvent({ run_id: 'run_live', total_tokens: 120, tool_call_count: 1 }));
    await stream.sendPromise;

    const trace = useChatStore.getState().trace;
    expect(trace?.id).toBe('run_live');
    expect(trace?.status).toBe('succeeded');
    expect(trace?.steps?.find((step) => step.step_index === 1)).toMatchObject({
      status: 'succeeded',
      count: 3,
      latency_ms: 320,
    });
    expect(useChatStore.getState().messages.at(-1)?.status).toBe('completed');
  });

  it('可恢复 error 后收到 succeeded done 仍降级并保留错误提示；非恢复 error 终态失败', async () => {
    let stream = await startPendingStream('先遇到可恢复错误');
    stream.onEvent(startEvent());
    stream.onEvent(deltaEvent('有正文但发生过错误'));
    stream.onEvent({
      event: 'error',
      data: { code: 'LLM_UNAVAILABLE', message: '模型服务暂不可用', recoverable: true },
    });
    stream.finish();
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('degraded');
    expect(state.messages.at(-1)?.content).toBe('有正文但发生过错误');
    expect(state.streamError?.code).toBe('LLM_UNAVAILABLE');
    expect(state.degradedReason).toContain('模型服务暂不可用');

    streamMock.mockReset();
    stream = await startPendingStream('再遇到不可恢复错误');
    stream.onEvent(startEvent('run_fatal'));
    stream.onEvent(deltaEvent('不应作为完整成功展示'));
    stream.onEvent({
      event: 'error',
      data: { code: 'EMBEDDING_MODEL_UNAVAILABLE', message: '检索模型不可用', recoverable: false },
    });
    stream.finish(doneEvent({ run_id: 'run_fatal', status: 'succeeded' }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('failed');
    expect(state.streamStatus).toBe('error');
    expect(state.streamError?.code).toBe('EMBEDDING_MODEL_UNAVAILABLE');
  });

  it('fallback_invalid_citations 拒绝的正文与引用不保留；空回答不标记 completed', async () => {
    let stream = await startPendingStream('演示全部引用非法');
    stream.onEvent(startEvent());
    stream.onEvent({
      event: 'citation',
      data: {
        citation_index: 1,
        citation_id: 'cit_bad',
        document_title: '已失效资料',
        is_valid: false,
      },
    });
    stream.onEvent(deltaEvent('包含非法引用的正文[1]'));
    stream.finish(
      doneEvent({
        status: 'degraded',
        degraded: true,
        degraded_reason: 'fallback_invalid_citations',
        citation_status: 'invalid',
        evidence_supported: false,
        semantic_support: 'not_checked',
      }),
    );
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({
      content: '',
      status: 'degraded',
      citation_status: 'invalid',
      citations: [],
    });
    expect(state.degradedReason).toContain('引用');

    streamMock.mockReset();
    stream = await startPendingStream('演示空回答');
    stream.onEvent(startEvent('run_empty'));
    stream.finish(doneEvent({ run_id: 'run_empty', message_id: 'msg_empty', total_tokens: 0 }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('failed');
    expect(state.streamError?.code).toBe('EMPTY_ANSWER');
    expect(state.streamStatus).toBe('error');
  });

  it('多工具与同一工具重复调用按完整步骤实例保留，不按工具名覆盖，失败结果如实呈现', async () => {
    const stream = await startPendingStream('请先检索两次再跨学期追踪');
    stream.onEvent(startEvent('run_multi'));
    stream.onEvent({
      event: 'plan_ready',
      data: {
        intent: 'apply',
        plan: [
          { step: 1, tool: 'search_knowledge', args_summary: '查询: 最短路径' },
          { step: 2, tool: 'search_knowledge', args_summary: '查询: Dijkstra 应用' },
          { step: 3, tool: 'trace_knowledge', args_summary: '概念: 最短路径' },
        ],
      },
    });
    for (const [step, tool, args] of [
      [1, 'search_knowledge', '查询: 最短路径'],
      [2, 'search_knowledge', '查询: Dijkstra 应用'],
      [3, 'trace_knowledge', '概念: 最短路径'],
    ] as const) {
      stream.onEvent({
        event: 'tool_start',
        data: { step, tool, args_summary: args },
      });
    }
    stream.onEvent({
      event: 'tool_result',
      data: {
        step: 1,
        tool: 'search_knowledge',
        ok: true,
        summary: '召回 4 条片段',
        latency_ms: 120,
        count: 4,
      },
    });
    stream.onEvent({
      event: 'tool_result',
      data: {
        step: 2,
        tool: 'search_knowledge',
        ok: false,
        summary: '第二次检索失败',
        latency_ms: 300,
        count: 0,
      },
    });
    stream.onEvent({
      event: 'tool_result',
      data: {
        step: 3,
        tool: 'trace_knowledge',
        ok: true,
        summary: '脉络结果 5 条',
        latency_ms: 260,
        count: 5,
      },
    });
    stream.onEvent(deltaEvent('工具有一项失败，回答按降级展示。'));
    stream.finish(
      doneEvent({
        run_id: 'run_multi',
        status: 'degraded',
        degraded: true,
        degraded_reason: 'tool_failed',
        tool_call_count: 3,
        total_tokens: 88,
      }),
    );
    await stream.sendPromise;

    const state = useChatStore.getState();
    const steps = state.trace?.steps ?? [];
    const toolSteps = steps.filter((step) => step.step_type === 'tool');
    expect(toolSteps).toHaveLength(3);
    expect(toolSteps.map((step) => step.step_index)).toEqual([1, 2, 3]);
    expect(
      toolSteps
        .filter((step) => step.tool_name === 'search_knowledge')
        .map((step) => step.step_index),
    ).toEqual([1, 2]);
    expect(toolSteps[0]).toMatchObject({ status: 'succeeded', count: 4 });
    expect(toolSteps[1]).toMatchObject({
      status: 'failed',
      count: 0,
      error_message: '第二次检索失败',
    });
    expect(toolSteps[2]).toMatchObject({
      tool_name: 'trace_knowledge',
      status: 'succeeded',
      count: 5,
    });
    expect(state.trace?.tool_call_count).toBe(3);
    expect(state.trace?.status).toBe('degraded');
    expect(state.messages.at(-1)?.status).toBe('degraded');
  });

  it('无工具轮次、工具执行中断与非连续引用编号均不被补造或重编号', async () => {
    let stream = await startPendingStream('不需要工具的普通回答');
    stream.onEvent(startEvent('run_no_tool'));
    stream.onEvent({ event: 'plan_ready', data: { intent: 'chat', plan: [] } });
    stream.onEvent(deltaEvent('不调用工具的直接回答'));
    stream.finish(doneEvent({ run_id: 'run_no_tool', tool_call_count: 0 }));
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({
      content: '不调用工具的直接回答',
      status: 'completed',
    });
    expect(state.trace?.tool_call_count).toBe(0);
    expect(state.trace?.steps?.filter((step) => step.step_type === 'tool')).toEqual([]);
    expect(state.trace?.steps?.[0]?.summary).toContain('不调用工具');

    streamMock.mockReset();
    stream = await startPendingStream('工具开始后流中断');
    stream.onEvent(startEvent('run_interrupted'));
    stream.onEvent({
      event: 'plan_ready',
      data: {
        intent: 'locate',
        plan: [{ step: 1, tool: 'locate_source', args_summary: '定位: 证据' }],
      },
    });
    stream.onEvent({
      event: 'tool_start',
      data: { step: 1, tool: 'locate_source', args_summary: '定位: 证据' },
    });
    stream.onEvent(deltaEvent('已经返回的一部分内容'));
    useChatStore.getState().stopStreaming();
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('failed');
    expect(state.trace?.status).toBe('failed');
    expect(state.trace?.steps?.find((step) => step.step_index === 1)?.status).toBe('running');

    streamMock.mockReset();
    stream = await startPendingStream('非连续引用编号');
    stream.onEvent(startEvent('run_sparse_citations'));
    for (const [index, id, title] of [
      [5, 'cit_5', '资料五'],
      [2, 'cit_2', '资料二'],
    ] as const) {
      stream.onEvent({
        event: 'citation',
        data: { citation_index: index, citation_id: id, document_title: title, relevance: null },
      });
    }
    stream.onEvent(deltaEvent('只引用后端给出的 [2] 与 [5]。'));
    stream.finish(
      doneEvent({
        run_id: 'run_sparse_citations',
        citation_status: 'valid',
        semantic_support: 'not_checked',
        evidence_supported: true,
      }),
    );
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.content).toBe('只引用后端给出的 [2] 与 [5]。');
    expect(state.messages.at(-1)?.citations?.map((item) => item.citation_index)).toEqual([2, 5]);
    expect(state.citations.map((item) => item.citation_index)).toEqual([2, 5]);
  });
});

function fixtureHistoryScope(versionIds: string[]): RequestedHistoryScope {
  return {
    include_history: true,
    version_ids: versionIds,
    versions: versionIds.map((versionId, index) => ({
      version_id: versionId,
      document_id: 'doc_fixture',
      document_title: '测试资料',
      course_name: '数据结构',
      semester_name: '2026-2027学年第一学期',
      version_no: index + 1,
      file_name: `测试资料-v${index + 1}.pdf`,
      file_ext: 'pdf',
      created_at: '2026-12-24T08:00:00Z',
      ready_at: '2026-12-24T08:05:00Z',
    })),
  };
}

describe('chatStore 阶段八第二轮最终 scope 与恢复', () => {
  const V1 = 'ver_01HQ0000000000000000001';
  const V2 = 'ver_01HQ0000000000000000002';
  const STRUCTURE_DOC_ID = 'doc_01HQ0000000000000000001';
  const STRUCTURE_COURSE_ID = 'crs_01HQ0000000000000000001';
  const DEFAULT_SCOPE: HistoryScope = { include_history: false, version_ids: [] };

  it('默认请求不带历史字段；显式请求发送去重后的实际选择，终态 scope/命中/最终引用分别保存', async () => {
    let stream = await startPendingStream('普通问题', { filters: { doc_types: ['note'] } });
    const plainRequest = stream.capturedRequest();
    expect(plainRequest).not.toBeNull();
    expect(plainRequest && 'include_history' in plainRequest).toBe(false);
    expect(plainRequest && 'version_ids' in plainRequest).toBe(false);
    stream.onEvent(startEventWithScope(DEFAULT_SCOPE, 'run_plain'));
    stream.onEvent(deltaEvent('普通回答'));
    stream.finish(doneEvent({ run_id: 'run_plain', scope: DEFAULT_SCOPE }));
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({
      status: 'completed',
      run_scope: {
        requested_scope: DEFAULT_SCOPE,
        requested_filters: { semester_ids: [], course_ids: [], doc_types: ['note'] },
        scope: DEFAULT_SCOPE,
        retrieved_version_ids: [],
        state: 'loaded',
        source: 'sse',
        warning: null,
      },
    });
    expect(state.confirmedHistoryScope).toEqual(DEFAULT_SCOPE);
    expect(state.historyScopeNotice).toBeNull();
    expect(state.lastFilters).toEqual({
      semester_ids: [],
      course_ids: [],
      doc_types: ['note'],
    });

    streamMock.mockReset();
    const requested = fixtureHistoryScope([V1, V2]);
    requested.version_ids = [V1, V2, V1];
    stream = await startPendingStream('比较这两个版本', {
      history: requested,
      filters: { course_ids: [STRUCTURE_COURSE_ID], doc_types: ['slide'] },
    });
    expect(stream.capturedRequest()).toMatchObject({
      question: '比较这两个版本',
      include_history: true,
      version_ids: [V1, V2],
      course_ids: [STRUCTURE_COURSE_ID],
      doc_types: ['slide'],
      semester_ids: null,
    });
    expect(useChatStore.getState().lastHistoryScope).toEqual({
      include_history: true,
      version_ids: [V1, V2],
    });

    const scope: HistoryScope = { include_history: true, version_ids: [V1, V2] };
    stream.onEvent(startEventWithScope(scope, 'run_history'));
    expect(useChatStore.getState().confirmedHistoryScope).toBeNull();
    stream.onEvent(retrievalEvent(scope, [V1, V2]));
    stream.onEvent({
      event: 'citation',
      data: {
        citation_index: 1,
        citation_id: 'cit_fixture_v1',
        document_title: '测试资料',
        document_id: STRUCTURE_DOC_ID,
        version_id: V1,
        is_current: false,
        is_valid: true,
        file_available: false,
        semantic_support: 'not_checked',
      },
    });
    stream.onEvent(deltaEvent('只命中并引用了 v1。'));
    stream.finish(doneEvent({ run_id: 'run_history', scope }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({
      status: 'completed',
      run_scope: {
        requested_scope: { include_history: true, version_ids: [V1, V2] },
        requested_filters: {
          semester_ids: [],
          course_ids: [STRUCTURE_COURSE_ID],
          doc_types: ['slide'],
        },
        scope,
        retrieved_version_ids: [V1, V2],
        state: 'loaded',
        source: 'sse',
        warning: null,
      },
    });
    expect(state.messages.at(-1)?.run_scope?.requested_scope?.versions).toHaveLength(2);
    expect(state.messages.at(-1)?.citations?.map((item) => item.version_id)).toEqual([V1]);
    expect(state.confirmedHistoryScope).toEqual(scope);
    expect(state.retrievedVersionIds).toEqual([V1, V2]);
    expect(state.historyScopeNotice).toBeNull();
    expect(streamMock).toHaveBeenCalledTimes(1);
  });

  it('显式空/非法历史范围在 store 即拒绝；关闭历史且 version_ids=[] 正常发送 current-only', async () => {
    await useChatStore.getState().sendMessage('空历史列表', undefined, {
      history: { include_history: true, version_ids: [], versions: [] },
    });
    expect(streamMock).not.toHaveBeenCalled();
    expect(useChatStore.getState().streamError?.code).toBe('CLIENT_HISTORY_SCOPE_INVALID');
    expect(useChatStore.getState().streamError?.message).toContain('至少一个有效');
    expect(useChatStore.getState().messages).toEqual([]);

    await useChatStore.getState().sendMessage('错误携带版本', undefined, {
      history: { include_history: false, version_ids: [V1], versions: [] },
    });
    expect(streamMock).not.toHaveBeenCalled();
    expect(useChatStore.getState().streamError?.message).toContain('历史模式已关闭');
    expect(useChatStore.getState().messages).toEqual([]);

    const stream = await startPendingStream('关闭且空数组', {
      history: { include_history: false, version_ids: [], versions: [] },
    });
    const request = stream.capturedRequest();
    expect(request && 'include_history' in request).toBe(false);
    expect(request && 'version_ids' in request).toBe(false);
    stream.onEvent(startEventWithScope(DEFAULT_SCOPE, 'run_disabled_empty'));
    stream.onEvent(deltaEvent('关闭历史后的普通回答。'));
    stream.finish(doneEvent({ run_id: 'run_disabled_empty', scope: DEFAULT_SCOPE }));
    await stream.sendPromise;
    expect(useChatStore.getState().messages.at(-1)?.status).toBe('completed');
  });

  it('显式历史只有启动 scope 不能代替终态确认；current-only 旧响应缺 scope 仍未知但不强制降级', async () => {
    const intended: HistoryScope = { include_history: true, version_ids: [V1] };
    const requested = fixtureHistoryScope([V1]);
    let stream = await startPendingStream('历史请求没有 done.scope', { history: requested });
    stream.onEvent(startEventWithScope(intended, 'run_no_final'));
    stream.onEvent(deltaEvent('正文仍可阅读，但不能视为历史范围的结果。'));
    stream.finish(doneEvent({ run_id: 'run_no_final' }));
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('degraded');
    expect(state.messages.at(-1)?.content).toContain('正文仍可阅读');
    expect(state.messages.at(-1)?.run_scope).toMatchObject({
      scope: null,
      startup_scope: intended,
      retrieved_version_ids: null,
      source: 'sse',
    });
    expect(state.messages.at(-1)?.run_scope?.warning).toContain('无法确认这次回答使用了哪些资料');
    expect(state.historyScopeNotice).toContain('无法确认这次回答使用了哪些资料');
    expect(state.confirmedHistoryScope).toBeNull();
    expect(streamMock).toHaveBeenCalledTimes(1);
    expect(stream.capturedRequest()).toMatchObject({
      include_history: true,
      version_ids: [V1],
    });

    streamMock.mockReset();
    stream = await startPendingStream('默认旧服务无 scope');
    stream.onEvent(startEvent('run_old_plain'));
    stream.onEvent(deltaEvent('旧服务普通回答。'));
    stream.finish(doneEvent({ run_id: 'run_old_plain' }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({
      status: 'completed',
      run_scope: {
        requested_scope: DEFAULT_SCOPE,
        scope: null,
        retrieved_version_ids: null,
        warning: null,
      },
    });
    expect(state.confirmedHistoryScope).toBeNull();
    expect(state.historyScopeNotice).toBeNull();
  });

  it('done scope 与请求不一致、start/done 冲突或检索事件 scope 冲突时授权异常并安全降级', async () => {
    const requested = fixtureHistoryScope([V1, V2]);
    const requestedScope: HistoryScope = { include_history: true, version_ids: [V1, V2] };
    let stream = await startPendingStream('done 范围不一致', { history: requested });
    stream.onEvent(startEventWithScope(requestedScope, 'run_mismatch'));
    stream.onEvent(deltaEvent('后端返回了范围不同的结果。'));
    stream.finish(
      doneEvent({
        run_id: 'run_mismatch',
        scope: { include_history: true, version_ids: [V1] },
      }),
    );
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({ status: 'degraded' });
    expect(state.messages.at(-1)?.run_scope?.requested_scope).toMatchObject({
      version_ids: [V1, V2],
    });
    expect(state.messages.at(-1)?.run_scope?.scope).toEqual({
      include_history: true,
      version_ids: [V1],
    });
    expect(state.messages.at(-1)?.run_scope?.warning).toContain('不一致');
    expect(state.historyScopeNotice).toContain('不一致');
    expect(state.confirmedHistoryScope).toEqual({ include_history: true, version_ids: [V1] });
    expect(streamMock).toHaveBeenCalledTimes(1);

    streamMock.mockReset();
    stream = await startPendingStream('启动与终态不同', { history: requested });
    stream.onEvent(
      startEventWithScope({ include_history: true, version_ids: [V1] }, 'run_start_conflict'),
    );
    stream.onEvent(deltaEvent('启动与终态范围不同。'));
    stream.finish(doneEvent({ run_id: 'run_start_conflict', scope: requestedScope }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('degraded');
    expect(state.messages.at(-1)?.run_scope?.warning).toContain(
      '这次回答使用的资料范围与预期不一致',
    );
    expect(state.messages.at(-1)?.run_scope?.warning).not.toContain('agent_start.scope');
    expect(state.messages.at(-1)?.run_scope?.scope).toEqual(requestedScope);

    streamMock.mockReset();
    stream = await startPendingStream('检索事件范围不同', { history: requested });
    stream.onEvent(startEventWithScope(requestedScope, 'run_retrieval_conflict'));
    stream.onEvent(retrievalEvent({ include_history: true, version_ids: [V1] }, [V1]));
    stream.onEvent(deltaEvent('检索事件与终态范围不一致。'));
    stream.finish(doneEvent({ run_id: 'run_retrieval_conflict', scope: requestedScope }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('degraded');
    expect(state.messages.at(-1)?.run_scope?.warning).toContain(
      '这次查找的资料范围与所选范围不一致',
    );
    expect(state.messages.at(-1)?.run_scope?.warning).not.toContain('retrieval_result.scope');
  });

  it('done.scope 存在不代表成功：degraded/failed 终态独立按 done.status 处理', async () => {
    const requested = fixtureHistoryScope([V1]);
    const scope: HistoryScope = { include_history: true, version_ids: [V1] };
    let stream = await startPendingStream('已确认范围但安全降级', { history: requested });
    stream.onEvent(startEventWithScope(scope, 'run_degraded'));
    stream.onEvent(deltaEvent('安全降级但范围已确认。'));
    stream.finish(
      doneEvent({
        run_id: 'run_degraded',
        status: 'degraded',
        degraded: true,
        degraded_reason: 'fallback_uncited_answer',
        scope,
      }),
    );
    await stream.sendPromise;
    let state = useChatStore.getState();
    expect(state.messages.at(-1)).toMatchObject({
      status: 'degraded',
      run_scope: { scope, warning: null },
    });
    expect(state.confirmedHistoryScope).toEqual(scope);
    expect(state.historyScopeNotice).toBeNull();

    streamMock.mockReset();
    stream = await startPendingStream('有 scope 但失败', { history: requested });
    stream.onEvent(startEventWithScope(scope, 'run_failed'));
    stream.onEvent(deltaEvent('失败终态下不能显示成功。'));
    stream.finish(doneEvent({ run_id: 'run_failed', status: 'failed', scope }));
    await stream.sendPromise;
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.status).toBe('failed');
    expect(state.messages.at(-1)?.run_scope?.scope).toEqual(scope);
    expect(state.streamStatus).toBe('error');
  });

  it('多次检索累计 distinct 实际命中版本；缺 retrieved_version_ids 为未知而非 0', async () => {
    const requested = fixtureHistoryScope([V1, V2]);
    const scope: HistoryScope = { include_history: true, version_ids: [V1, V2] };
    let stream = await startPendingStream('多工具命中聚合', { history: requested });
    stream.onEvent(startEventWithScope(scope, 'run_hit_union'));
    stream.onEvent(retrievalEvent(scope, [V1]));
    stream.onEvent(retrievalEvent(scope, [V2, V1]));
    expect(useChatStore.getState().retrievedVersionIds).toEqual([V1, V2]);
    stream.onEvent(deltaEvent('多次工具结果。'));
    stream.finish(doneEvent({ run_id: 'run_hit_union', scope }));
    await stream.sendPromise;
    expect(useChatStore.getState().messages.at(-1)?.run_scope?.retrieved_version_ids).toEqual([
      V1,
      V2,
    ]);

    streamMock.mockReset();
    stream = await startPendingStream('命中字段缺失', { history: requested });
    stream.onEvent(startEventWithScope(scope, 'run_hits_unknown'));
    stream.onEvent(retrievalEvent(scope, undefined));
    stream.onEvent(deltaEvent('无法知道实际命中了哪些版本。'));
    stream.finish(doneEvent({ run_id: 'run_hits_unknown', scope }));
    await stream.sendPromise;
    expect(useChatStore.getState().messages.at(-1)?.run_scope?.retrieved_version_ids).toBeNull();
  });

  it('后端以最终错误码拒绝时不回退；手动重试保留原始范围与过滤器', async () => {
    const requested = fixtureHistoryScope([V1]);
    const filters = { course_ids: [STRUCTURE_COURSE_ID], doc_types: ['slide' as const] };
    streamMock.mockRejectedValueOnce({
      code: 'VALIDATION_ERROR',
      message: '所选版本超出当前检索范围',
      status: 400,
      details: { field: 'version_ids', reason_code: 'version_out_of_scope' },
    });
    await useChatStore.getState().sendMessage('无法执行的历史请求', filters, {
      history: requested,
    });
    let state = useChatStore.getState();
    expect(streamMock).toHaveBeenCalledTimes(1);
    expect(streamMock.mock.calls[0]?.[0]).toMatchObject({
      include_history: true,
      version_ids: [V1],
      course_ids: [STRUCTURE_COURSE_ID],
      doc_types: ['slide'],
      semester_ids: null,
    });
    expect(state.messages.at(-1)).toMatchObject({
      status: 'failed',
      run_scope: {
        requested_scope: { include_history: true, version_ids: [V1] },
        scope: null,
        state: 'error',
      },
    });
    expect(state.streamError?.code).toBe('VALIDATION_ERROR');
    expect(state.streamError?.error?.details).toMatchObject({
      reason_code: 'version_out_of_scope',
    });
    expect(state.historyScopeNotice).toContain('未自动改用当前版本');
    expect(state.lastRequestScopeKnown).toBe(true);
    expect(state.lastFilters).toEqual({
      semester_ids: [],
      course_ids: [STRUCTURE_COURSE_ID],
      doc_types: ['slide'],
    });

    const retryPending = deferred();
    let retryRequest: ChatRequest | null = null;
    streamMock.mockReset();
    streamMock.mockImplementationOnce(
      (request: ChatRequest, _onEvent: (event: TypedSseEvent) => void, signal?: AbortSignal) => {
        retryRequest = request;
        signal?.addEventListener(
          'abort',
          () => retryPending.reject({ code: 'ABORTED', message: '请求已取消。' }),
          { once: true },
        );
        return retryPending.promise;
      },
    );
    const retryPromise = useChatStore.getState().retryLast();
    await vi.waitFor(() => expect(streamMock).toHaveBeenCalledTimes(1), { timeout: 5000 });
    expect(retryRequest).toMatchObject({
      question: '无法执行的历史请求',
      include_history: true,
      version_ids: [V1],
      course_ids: [STRUCTURE_COURSE_ID],
      doc_types: ['slide'],
      semester_ids: null,
    });
    expect(useChatStore.getState().messages.filter((item) => item.role === 'user')).toHaveLength(1);
    expect(
      useChatStore.getState().messages.at(-1)?.run_scope?.requested_scope?.versions,
    ).toHaveLength(1);
    useChatStore.getState().stopStreaming();
    await retryPromise;
    state = useChatStore.getState();
    expect(state.lastHistoryScope?.version_ids).toEqual([V1]);
    expect(state.lastFilters?.course_ids).toEqual([STRUCTURE_COURSE_ID]);
  });

  it('原请求版本已失效时阻止自动重试并要求重新确认范围，不退化为 current-only', async () => {
    const requested = fixtureHistoryScope([V1]);
    streamMock.mockRejectedValueOnce({
      code: 'VERSION_NOT_FOUND',
      message: '历史版本不存在或不可访问',
      status: 404,
      details: { reason_code: 'version_not_found' },
    });
    await useChatStore.getState().sendMessage('版本随后被删除', undefined, {
      history: requested,
    });
    const { deleteDocument } = await import('@/api/documents');
    await deleteDocument(STRUCTURE_DOC_ID);
    streamMock.mockReset();
    await useChatStore.getState().retryLast();
    const state = useChatStore.getState();
    expect(streamMock).not.toHaveBeenCalled();
    expect(state.retryBlockedNotice).toContain('上次选择的旧版本已不可用');
    expect(state.retryBlockedNotice).toContain('重新选择版本');
    expect(state.lastRequestScopeKnown).toBe(false);
    expect(state.messages.at(-1)?.status).toBe('failed');
  });

  it('旧 AgentRun 缺范围字段加载为 legacy 未知并禁用重试；执行记录请求失败有独立 traceError', async () => {
    await useChatStore.getState().loadSession(SESSION_ID);
    let state = useChatStore.getState();
    const assistant = state.messages.find((item) => item.role === 'assistant');
    expect(assistant?.run_scope).toMatchObject({
      state: 'loaded',
      source: 'agent_run',
      legacy: true,
      requested_scope: null,
      requested_filters: null,
      scope: null,
      retrieved_version_ids: null,
    });
    expect(assistant?.run_scope?.warning).toContain('旧执行记录未提供');
    expect(state.lastRequestScopeKnown).toBe(false);
    expect(state.lastHistoryScope).toBeNull();
    expect(state.lastFilters).toBeNull();
    await useChatStore.getState().retryLast();
    expect(streamMock).not.toHaveBeenCalled();
    expect(useChatStore.getState().retryBlockedNotice).toContain('找不到上次提问时使用的资料范围');

    const messagesBefore = useChatStore.getState().messages;
    await useChatStore.getState().loadTrace('run_missing_fixture');
    state = useChatStore.getState();
    expect(state.trace).toBeNull();
    expect(state.traceError?.code).toBe('RUN_NOT_FOUND');
    expect(state.messages).toBe(messagesBefore);
    expect(state.lastRequestScopeKnown).toBe(false);
  });

  it('显式历史实际命中或最终引用超出可信 scope 白名单时安全降级并清空引用，不当作可信来源', async () => {
    const requested = fixtureHistoryScope([V1]);
    const scope: HistoryScope = { include_history: true, version_ids: [V1] };
    const stream = await startPendingStream('越界范围证据', { history: requested });
    stream.onEvent(startEventWithScope(scope, 'run_scope_violation'));
    stream.onEvent(retrievalEvent(scope, [V1, V2]));
    stream.onEvent({
      event: 'citation',
      data: {
        citation_index: 1,
        citation_id: 'cit_in_scope',
        document_title: '范围内容器',
        document_id: STRUCTURE_DOC_ID,
        version_id: V1,
        is_current: false,
        is_valid: true,
        file_available: false,
        semantic_support: 'not_checked',
      },
    });
    stream.onEvent({
      event: 'citation',
      data: {
        citation_index: 2,
        citation_id: 'cit_out_of_scope',
        document_title: '越界容器',
        document_id: STRUCTURE_DOC_ID,
        version_id: V2,
        is_current: true,
        is_valid: true,
        file_available: false,
        semantic_support: 'not_checked',
      },
    });
    stream.onEvent(deltaEvent('越界引用正文[1][2]。'));
    stream.finish(
      doneEvent({
        run_id: 'run_scope_violation',
        scope,
        status: 'succeeded',
        citation_status: 'valid',
        evidence_supported: true,
        semantic_support: 'not_checked',
      }),
    );
    await stream.sendPromise;
    const state = useChatStore.getState();
    const message = state.messages.at(-1);
    expect(message?.status).toBe('degraded');
    expect(message?.degraded_reason).toBe('scope_mismatch');
    expect(message?.content).toContain('越界引用正文');
    expect(message?.citations).toEqual([]);
    expect(state.citations).toEqual([]);
    expect(message?.run_scope?.scope).toEqual(scope);
    expect(message?.run_scope?.retrieved_version_ids).toEqual([V1, V2]);
    expect(message?.run_scope?.warning).toContain('实际命中版本超出可信执行范围');
    expect(message?.run_scope?.warning).toContain('最终引用 [2]');
    expect(message?.run_scope?.warning).toContain('不能作为可信来源');
    expect(state.historyScopeNotice).toContain('不能作为可信来源');
    expect(state.degradedReason).toContain('实际命中版本超出可信执行范围');
    expect(state.streamStatus).toBe('degraded');
    expect(streamMock).toHaveBeenCalledTimes(1);
  });

  it('显式历史引用缺少 version_id 无法验证白名单时同样降级并撤回可信引用展示', async () => {
    const requested = fixtureHistoryScope([V1]);
    const scope: HistoryScope = { include_history: true, version_ids: [V1] };
    const stream = await startPendingStream('缺少引用版本', { history: requested });
    stream.onEvent(startEventWithScope(scope, 'run_citation_missing_version'));
    stream.onEvent(retrievalEvent(scope, [V1]));
    stream.onEvent({
      event: 'citation',
      data: {
        citation_index: 1,
        citation_id: 'cit_missing_version',
        document_title: '版本未知引用',
        document_id: STRUCTURE_DOC_ID,
        is_valid: true,
        file_available: false,
        semantic_support: 'not_checked',
      },
    });
    stream.onEvent(deltaEvent('引用版本缺失的正文[1]。'));
    stream.finish(
      doneEvent({
        run_id: 'run_citation_missing_version',
        scope,
        status: 'succeeded',
        citation_status: 'valid',
        evidence_supported: true,
      }),
    );
    await stream.sendPromise;
    const state = useChatStore.getState();
    const message = state.messages.at(-1);
    expect(message?.status).toBe('degraded');
    expect(message?.citations).toEqual([]);
    expect(state.citations).toEqual([]);
    expect(message?.run_scope?.warning).toContain('最终引用 [1] 未提供 version_id');
    expect(state.historyScopeNotice).toContain('不能作为可信来源');
  });

  it('current-only 的 scope.version_ids=[] 不是白名单：普通当前版本命中/引用仍为 completed', async () => {
    const stream = await startPendingStream('当前版本正常命中');
    stream.onEvent(startEventWithScope(DEFAULT_SCOPE, 'run_current_only_ok'));
    stream.onEvent(retrievalEvent(DEFAULT_SCOPE, [V1, V2]));
    stream.onEvent({
      event: 'citation',
      data: {
        citation_index: 1,
        citation_id: 'cit_current_ok',
        document_title: '当前版本引用',
        document_id: STRUCTURE_DOC_ID,
        version_id: V1,
        is_current: true,
        is_valid: true,
        file_available: true,
        semantic_support: 'not_checked',
      },
    });
    stream.onEvent(deltaEvent('普通当前版本回答[1]。'));
    stream.finish(
      doneEvent({
        run_id: 'run_current_only_ok',
        scope: DEFAULT_SCOPE,
        status: 'succeeded',
        citation_status: 'valid',
        evidence_supported: true,
      }),
    );
    await stream.sendPromise;
    const state = useChatStore.getState();
    const message = state.messages.at(-1);
    expect(message?.status).toBe('completed');
    expect(message?.citations).toHaveLength(1);
    expect(message?.run_scope?.warning).toBeNull();
    expect(message?.run_scope?.retrieved_version_ids).toEqual([V1, V2]);
  });
});
