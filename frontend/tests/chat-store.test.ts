/** 阶段七状态机：取消、旧流隔离、流式中轨迹保护、历史重试字段与拒绝终态。 */

import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import type { TypedSseEvent } from '@/types/chat';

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

/** 模拟一个等待手动推送事件的可取消流。 */
async function startPendingStream(question = '梯度下降的本质是什么？'): Promise<{
  sendPromise: Promise<void>;
  onEvent: (event: TypedSseEvent) => void;
  finish: (event?: TypedSseEvent) => void;
}> {
  const pending = deferred();
  let capturedOnEvent: ((event: TypedSseEvent) => void) | null = null;
  streamMock.mockImplementationOnce(
    (
      _request: unknown,
      onEvent: (event: TypedSseEvent) => void,
      signal?: AbortSignal,
    ): Promise<void> => {
      capturedOnEvent = onEvent;
      signal?.addEventListener(
        'abort',
        () => pending.reject({ code: 'ABORTED', message: '请求已取消。' }),
        { once: true },
      );
      return pending.promise;
    },
  );
  const sendPromise = useChatStore.getState().sendMessage(question);
  await vi.waitFor(() => expect(streamMock).toHaveBeenCalledTimes(1));
  await vi.waitFor(() => expect(useChatStore.getState().activeAssistantId).not.toBeNull());
  return {
    sendPromise,
    onEvent: (event) => capturedOnEvent?.(event),
    finish: (event = doneEvent()) => {
      capturedOnEvent?.(event);
      pending.resolve();
    },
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
