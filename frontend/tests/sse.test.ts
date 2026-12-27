/** SSE 基础设施：分片/UTF-8/多事件/注释心跳、错误、取消、正常结束与 Mock 剧本回放。 */

import { describe, expect, it, vi } from 'vitest';

import { decodeChatSseMessage, streamChat } from '@/api/chat';
import { getAgentRun } from '@/api/agent';
import { getSession } from '@/api/sessions';
import { consumeSseStream, createSseParser, streamSse, type SseMessage } from '@/api/sse';
import type { TypedSseEvent } from '@/types/chat';

const SESSION_ID = 'ses_01HQ0000000000000000001';

function streamFromBytes(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
}

function fakeResponse(text: string, status = 200, contentType = 'text/event-stream'): Response {
  const bytes = new TextEncoder().encode(text);
  const chunks: Uint8Array[] = [];
  for (let offset = 0; offset < bytes.length; offset += 7) {
    chunks.push(bytes.slice(offset, offset + 7));
  }
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {
      get: (name: string) => (name.toLowerCase() === 'content-type' ? contentType : null),
    },
    body: streamFromBytes(chunks),
    text: async () => text,
  } as unknown as Response;
}

describe('createSseParser 增量解析', () => {
  it('处理不完整事件、CRLF、多事件、多行 data 与注释心跳', () => {
    const messages: SseMessage[] = [];
    const parser = createSseParser((message) => messages.push(message));
    parser.push(': heartbeat\r\n\r\nevent: answer_delta\r\ndata: {"delta":"你');
    expect(messages).toHaveLength(0);
    parser.push('好"}\r\n\r\nevent: done\ndata: {"status":"succeeded"}\n\n');
    parser.push(': keep-alive\n\nevent: custom\ndata: line1\ndata: line2\n\n');
    parser.push('event: tail\ndata: last');
    parser.finish();
    expect(messages).toEqual([
      { event: 'answer_delta', data: '{"delta":"你好"}' },
      { event: 'done', data: '{"status":"succeeded"}' },
      { event: 'custom', data: 'line1\nline2' },
      { event: 'tail', data: 'last' },
    ]);
  });

  it('默认事件名为 message，id 字段被保留', () => {
    const messages: SseMessage[] = [];
    const parser = createSseParser((message) => messages.push(message));
    parser.push('id: 7\ndata: hello\n\n');
    expect(messages).toEqual([{ event: 'message', data: 'hello', id: '7' }]);
  });
});

describe('consumeSseStream 字节分片与 UTF-8 增量解码', () => {
  it('在任意单字节边界切开中文 JSON，事件仍能完整解析', async () => {
    const text =
      'event: answer_delta\ndata: {"delta":"梯度下降最早出现在最优化方法①"}\n\n' +
      'event: citation\ndata: {"citation_index":1,"document_title":"讲义"}\n\n' +
      'event: done\ndata: {"status":"succeeded"}\n\n';
    const bytes = new TextEncoder().encode(text);
    // 故意逐字节送入；每个多字节中文字符都会被拆开，由 TextDecoder(stream:true) 合并。
    const chunks = Array.from(bytes, (byte) => Uint8Array.from([byte]));
    const messages: SseMessage[] = [];
    await consumeSseStream(streamFromBytes(chunks), (message) => messages.push(message));
    expect(messages.map((item) => item.event)).toEqual(['answer_delta', 'citation', 'done']);
    expect(JSON.parse(messages[0]?.data ?? '{}')).toEqual({
      delta: '梯度下降最早出现在最优化方法①',
    });
    expect(JSON.parse(messages[1]?.data ?? '{}')).toEqual({
      citation_index: 1,
      document_title: '讲义',
    });
  });

  it('已经取消的 signal 立即结束且不消费流', async () => {
    const controller = new AbortController();
    controller.abort();
    const onMessage = vi.fn();
    await expect(
      consumeSseStream(streamFromBytes([new Uint8Array([1, 2, 3])]), onMessage, controller.signal),
    ).rejects.toMatchObject({ code: 'ABORTED' });
    expect(onMessage).not.toHaveBeenCalled();
  });
});

describe('streamSse Fetch 客户端', () => {
  it('正常读取多个事件，直到响应结束', async () => {
    const fetchImpl = vi.fn(async () =>
      fakeResponse('event: a\ndata: {"n":1}\n\nevent: b\ndata: {"n":2}\n\n'),
    ) as unknown as typeof fetch;
    const messages: SseMessage[] = [];
    await streamSse({
      url: '/api/v1/chat/stream',
      body: '{"question":"test"}',
      fetchImpl,
      onMessage: (message) => messages.push(message),
    });
    expect(messages.map((item) => item.event)).toEqual(['a', 'b']);
    expect(fetchImpl).toHaveBeenCalledWith(
      '/api/v1/chat/stream',
      expect.objectContaining({ method: 'POST', body: '{"question":"test"}' }),
    );
  });

  it('HTTP 400 透传后端统一错误码，不把错误当成流', async () => {
    const response = {
      ok: false,
      status: 400,
      headers: { get: () => 'application/json' },
      body: null,
      text: async () =>
        JSON.stringify({
          error: { code: 'VALIDATION_ERROR', message: '请求参数校验失败', request_id: 'req_test' },
        }),
    } as unknown as Response;
    const fetchImpl = vi.fn(async () => response) as unknown as typeof fetch;
    await expect(
      streamSse({ url: '/api/v1/chat/stream', body: '{}', fetchImpl, onMessage: vi.fn() }),
    ).rejects.toMatchObject({ code: 'VALIDATION_ERROR', message: '请求参数校验失败', status: 400 });
  });

  it('网络断开给出可重试提示', async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    }) as unknown as typeof fetch;
    await expect(
      streamSse({ url: '/api/v1/chat/stream', body: '{}', fetchImpl, onMessage: vi.fn() }),
    ).rejects.toMatchObject({ code: 'SSE_NETWORK_ERROR' });
  });

  it('AbortController 取消会中止等待中的读取并返回 ABORTED', async () => {
    const encoder = new TextEncoder();
    const neverFinishingBody = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('event: agent_start\ndata: {"run_id":"r1"}\n\n'));
        // 不调用 controller.close()，模拟服务端继续生成/网络悬挂。
      },
    });
    const response = {
      ok: true,
      status: 200,
      headers: { get: () => 'text/event-stream' },
      body: neverFinishingBody,
    } as unknown as Response;
    const fetchImpl = vi.fn(async () => response) as unknown as typeof fetch;
    const controller = new AbortController();
    const received: SseMessage[] = [];
    const promise = streamSse({
      url: '/api/v1/chat/stream',
      body: '{}',
      fetchImpl,
      signal: controller.signal,
      onMessage: (message) => {
        received.push(message);
        controller.abort();
      },
    });
    await expect(promise).rejects.toMatchObject({ code: 'ABORTED' });
    expect(received).toHaveLength(1);
    expect(received[0]?.event).toBe('agent_start');
  });

  it('非 event-stream 的 200 响应与非法 JSON 被识别为协议错误', async () => {
    const htmlFetch = vi.fn(async () =>
      fakeResponse('<html>not sse</html>', 200, 'text/html'),
    ) as unknown as typeof fetch;
    await expect(
      streamSse({
        url: '/api/v1/chat/stream',
        body: '{}',
        fetchImpl: htmlFetch,
        onMessage: vi.fn(),
      }),
    ).rejects.toMatchObject({ code: 'SSE_PROTOCOL_ERROR' });
    expect(() => decodeChatSseMessage({ event: 'answer_delta', data: '{broken' })).toThrow(
      expect.objectContaining({ code: 'SSE_PROTOCOL_ERROR' }),
    );
    expect(decodeChatSseMessage({ event: 'future_event', data: '{}' })).toBeNull();
  });
});

describe('streamChat 使用 Mock 剧本回放也经过同一 SSE 解析器', () => {
  it('正常结束：agent_start 为首、done 为尾，合并 delta 并收到两个引用', async () => {
    const events: TypedSseEvent[] = [];
    await streamChat(
      { session_id: SESSION_ID, question: '梯度下降最早是在哪门课学的？' },
      (event) => events.push(event),
    );
    expect(events[0]?.event).toBe('agent_start');
    expect(events[events.length - 1]?.event).toBe('done');
    const names = events.map((event) => event.event);
    expect(names).toContain('plan_ready');
    expect(names).toContain('tool_start');
    expect(names).toContain('tool_result');
    expect(names).toContain('retrieval_result');
    expect(names).toContain('citation');
    expect(names).toContain('answer_delta');
    const answer = events
      .filter(
        (event): event is Extract<TypedSseEvent, { event: 'answer_delta' }> =>
          event.event === 'answer_delta',
      )
      .map((event) => event.data.delta)
      .join('');
    expect(answer).toContain('最优化方法');
    expect(answer).toContain('[1]');
    const citations = events.filter(
      (event): event is Extract<TypedSseEvent, { event: 'citation' }> => event.event === 'citation',
    );
    expect(citations.map((item) => item.data.citation_index)).toEqual([1, 2]);
    const done = events[events.length - 1];
    expect(done?.event === 'done' && done.data.status).toBe('succeeded');

    const saved = await getSession(SESSION_ID);
    const assistant = saved.messages?.[saved.messages.length - 1];
    expect(assistant?.role).toBe('assistant');
    expect(assistant?.content).toBe(answer);
    expect(assistant?.citations).toHaveLength(2);
    expect(assistant?.agent_run_id).toBe(done?.event === 'done' ? done.data.run_id : null);
    const run = await getAgentRun(done?.event === 'done' ? done.data.run_id : '');
    expect(run.steps?.length).toBeGreaterThan(0);
  });

  it('无引用安全降级场景不伪造 error，以唯一 degraded done 结束并持久化对应状态', async () => {
    const events: TypedSseEvent[] = [];
    await streamChat({ session_id: SESSION_ID, question: '请演示降级' }, (event) =>
      events.push(event),
    );
    const names = events.map((event) => event.event);
    const doneIndex = names.indexOf('done');
    expect(names).not.toContain('error');
    expect(doneIndex).toBeGreaterThan(0);
    expect(names.filter((name) => name === 'done')).toHaveLength(1);
    const done = events[doneIndex];
    expect(done?.event === 'done' && done.data.status).toBe('degraded');
    expect(done?.event === 'done' && done.data.degraded_reason).toBe('fallback_uncited_answer');
    const saved = await getSession(SESSION_ID);
    const assistant = saved.messages?.[saved.messages.length - 1];
    expect(assistant?.status).toBe('degraded');
    expect(assistant?.content).toContain('模型未在回答中标注证据编号');
    expect(assistant?.degraded_reason).toBe('fallback_uncited_answer');
  });
});

const AGENT_START = JSON.stringify({
  run_id: 'run_test',
  session_id: 'ses_test',
  user_message_id: 'msg_user',
  degraded_mode: false,
});
const DONE_OK = JSON.stringify({
  run_id: 'run_test',
  message_id: 'msg_assistant',
  status: 'succeeded',
  total_latency_ms: 12,
  total_tokens: 5,
  tool_call_count: 0,
  degraded: false,
});
const eventBlock = (event: string, data: string): string => `event: ${event}\ndata: ${data}\n\n`;

describe('阶段七 · SSE 分帧与运行时协议边界', () => {
  it('CRLF 在块边界被拆开、混合换行、多行 data 与多个事件在同一块中均正确', () => {
    const messages: SseMessage[] = [];
    const parser = createSseParser((message) => messages.push(message));
    parser.push('event: first\r');
    expect(messages).toHaveLength(0);
    parser.push('\ndata: {"n":1}\r\n\r');
    expect(messages).toHaveLength(0);
    parser.push(
      '\nevent: second\ndata: line1\r\ndata: line2\n\r: heartbeat\n\nevent: third\ndata: {"n":3}\n\n',
    );
    expect(messages).toEqual([
      { event: 'first', data: '{"n":1}' },
      { event: 'second', data: 'line1\nline2' },
      { event: 'third', data: '{"n":3}' },
    ]);
  });

  it.each([
    ['agent_start', { session_id: 's', user_message_id: 'u' }],
    ['plan_ready', { intent: 'trace', plan: [{ step: '1', tool: 'x', args_summary: '' }] }],
    ['tool_start', { step: 0, tool: 'search_knowledge', args_summary: '' }],
    ['tool_result', { step: 1, tool: 'search_knowledge', ok: 'yes', summary: '', latency_ms: 0 }],
    ['retrieval_result', { total: '8', top_k: 8, filters: {} }],
    ['graph_update', { highlight_ids: ['id'], mode: 'merge' }],
    ['citation', { citation_index: 0, citation_id: 'cit_1', document_title: '资料' }],
    [
      'citation',
      {
        citation_index: 2,
        citation_id: 'cit_2',
        document_title: '资料',
        relevance: 'unspecified',
      },
    ],
    ['answer_delta', { delta: null }],
    ['error', { code: 'LLM_UNAVAILABLE' }],
    [
      'done',
      {
        run_id: 'r',
        message_id: 'm',
        status: 'success',
        total_latency_ms: 1,
        total_tokens: 0,
        tool_call_count: 0,
        degraded: false,
      },
    ],
    [
      'done',
      {
        run_id: 'r',
        message_id: 'm',
        status: 'fallback_invalid_citations',
        total_latency_ms: 1,
        total_tokens: 0,
        tool_call_count: 0,
        degraded: true,
      },
    ],
  ])('已知事件 %s 的非法负载被拒绝为 SSE_PROTOCOL_ERROR', (event, data) => {
    expect(() => decodeChatSseMessage({ event, data: JSON.stringify(data) })).toThrow(
      expect.objectContaining({ code: 'SSE_PROTOCOL_ERROR' }),
    );
  });

  it('plan_ready 按真实契约不要求 confidence，旧样例多余字段不会被写入事件类型', () => {
    const withoutConfidence = decodeChatSseMessage({
      event: 'plan_ready',
      data: JSON.stringify({
        intent: 'trace',
        plan: [{ step: 1, tool: 'trace_knowledge', args_summary: '概念: 梯度下降' }],
      }),
    });
    expect(withoutConfidence).toEqual({
      event: 'plan_ready',
      data: {
        intent: 'trace',
        plan: [{ step: 1, tool: 'trace_knowledge', args_summary: '概念: 梯度下降' }],
      },
    });
    expect(
      withoutConfidence?.event === 'plan_ready' && 'confidence' in withoutConfidence.data,
    ).toBe(false);

    const legacyExtra = decodeChatSseMessage({
      event: 'plan_ready',
      data: JSON.stringify({
        intent: 'search',
        confidence: 0.9,
        plan: [{ step: 1, tool: 'search_knowledge', args_summary: '查询: 资料' }],
      }),
    });
    expect(legacyExtra?.event === 'plan_ready' && 'confidence' in legacyExtra.data).toBe(false);
  });

  it('citation 保留非连续编号、null relevance 与新完整性字段，不重编号或补默认档位', () => {
    const citation = {
      citation_index: 5,
      citation_id: 'cit_5',
      document_title: '资料标题',
      semester_name: null,
      course_name: null,
      page_no: null,
      section_path: '第2章 > 2.1',
      quote: '真实子块原文',
      relevance: null,
      chunk_id: 'chunk_full_identifier_0001',
      document_id: 'doc_full_identifier',
      version_id: 'ver_full_identifier',
      is_valid: false,
      file_available: false,
      semantic_support: 'not_checked',
    };
    expect(decodeChatSseMessage({ event: 'citation', data: JSON.stringify(citation) })).toEqual({
      event: 'citation',
      data: citation,
    });
  });

  it('error 以扁平 code/message/recoverable 为准，仍容错旧 OpenAPI 信封但不带出旧扩展字段', () => {
    expect(
      decodeChatSseMessage({
        event: 'error',
        data: JSON.stringify({ code: 'LLM_UNAVAILABLE', message: '模型不可用', recoverable: true }),
      }),
    ).toEqual({
      event: 'error',
      data: { code: 'LLM_UNAVAILABLE', message: '模型不可用', recoverable: true },
    });
    expect(
      decodeChatSseMessage({
        event: 'error',
        data: JSON.stringify({
          error: {
            code: 'EMBEDDING_MODEL_UNAVAILABLE',
            message: '向量模型不可用',
            request_id: 'req_1',
          },
        }),
      }),
    ).toEqual({
      event: 'error',
      data: {
        code: 'EMBEDDING_MODEL_UNAVAILABLE',
        message: '向量模型不可用',
        recoverable: false,
      },
    });
  });

  it('真实传输：未知事件被忽略，error 后仍可收到 done', async () => {
    const text =
      eventBlock('future_event', '{"ignored":true}') +
      eventBlock('agent_start', AGENT_START) +
      eventBlock(
        'error',
        JSON.stringify({ code: 'LLM_UNAVAILABLE', message: '服务不可用', recoverable: true }),
      ) +
      eventBlock(
        'done',
        JSON.stringify({ ...JSON.parse(DONE_OK), status: 'degraded', degraded: true }),
      );
    const fetchImpl = vi.fn(async () => fakeResponse(text)) as unknown as typeof fetch;
    const events: TypedSseEvent[] = [];
    await streamChat(
      { session_id: 'ses_test', question: '测试' },
      (event) => events.push(event),
      undefined,
      { mode: 'real', fetchImpl },
    );
    expect(events.map((event) => event.event)).toEqual(['agent_start', 'error', 'done']);
    expect(events[2]?.event === 'done' && events[2].data.status).toBe('degraded');
  });

  it('真实传输缺少 done、done 后额外业务事件或重复 done 都拒绝，不把回答交付为完整成功', async () => {
    const missing = eventBlock('agent_start', AGENT_START);
    const fetchMissing = vi.fn(async () => fakeResponse(missing)) as unknown as typeof fetch;
    const noDoneEvents: TypedSseEvent[] = [];
    await expect(
      streamChat(
        { session_id: 'ses_test', question: '测试' },
        (event) => noDoneEvents.push(event),
        undefined,
        { mode: 'real', fetchImpl: fetchMissing },
      ),
    ).rejects.toMatchObject({ code: 'SSE_PROTOCOL_ERROR' });
    expect(noDoneEvents.some((event) => event.event === 'done')).toBe(false);

    const extra =
      eventBlock('agent_start', AGENT_START) +
      eventBlock('done', DONE_OK) +
      eventBlock('answer_delta', '{"delta":"迟到内容"}');
    const fetchExtra = vi.fn(async () => fakeResponse(extra)) as unknown as typeof fetch;
    const extraEvents: TypedSseEvent[] = [];
    await expect(
      streamChat(
        { session_id: 'ses_test', question: '测试' },
        (event) => extraEvents.push(event),
        undefined,
        { mode: 'real', fetchImpl: fetchExtra },
      ),
    ).rejects.toMatchObject({ code: 'SSE_PROTOCOL_ERROR' });
    expect(extraEvents.some((event) => event.event === 'done')).toBe(false);
    expect(extraEvents.some((event) => event.event === 'answer_delta')).toBe(false);

    const duplicate =
      eventBlock('agent_start', AGENT_START) +
      eventBlock('done', DONE_OK) +
      eventBlock('done', DONE_OK);
    const fetchDuplicate = vi.fn(async () => fakeResponse(duplicate)) as unknown as typeof fetch;
    await expect(
      streamChat({ session_id: 'ses_test', question: '测试' }, vi.fn(), undefined, {
        mode: 'real',
        fetchImpl: fetchDuplicate,
      }),
    ).rejects.toMatchObject({ code: 'SSE_PROTOCOL_ERROR' });
  });

  it('重复 agent_start 或 done.run_id 与开始事件不一致时拒绝整条流', async () => {
    const duplicateStart =
      eventBlock('agent_start', AGENT_START) +
      eventBlock('agent_start', AGENT_START) +
      eventBlock('done', DONE_OK);
    const fetchStart = vi.fn(async () => fakeResponse(duplicateStart)) as unknown as typeof fetch;
    await expect(
      streamChat({ session_id: 'ses_test', question: '测试' }, vi.fn(), undefined, {
        mode: 'real',
        fetchImpl: fetchStart,
      }),
    ).rejects.toMatchObject({ code: 'SSE_PROTOCOL_ERROR' });

    const mismatchedDone = JSON.stringify({ ...JSON.parse(DONE_OK), run_id: 'run_other' });
    const mismatch = eventBlock('agent_start', AGENT_START) + eventBlock('done', mismatchedDone);
    const fetchMismatch = vi.fn(async () => fakeResponse(mismatch)) as unknown as typeof fetch;
    const events: TypedSseEvent[] = [];
    await expect(
      streamChat(
        { session_id: 'ses_test', question: '测试' },
        (event) => events.push(event),
        undefined,
        { mode: 'real', fetchImpl: fetchMismatch },
      ),
    ).rejects.toMatchObject({ code: 'SSE_PROTOCOL_ERROR' });
    expect(events.some((event) => event.event === 'done')).toBe(false);
  });

  it('真实模式网络失败只报错，不产生任何 Mock 回退事件', async () => {
    const onEvent = vi.fn();
    const fetchImpl = vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    }) as unknown as typeof fetch;
    await expect(
      streamChat({ session_id: 'ses_test', question: '测试' }, onEvent, undefined, {
        mode: 'real',
        fetchImpl,
      }),
    ).rejects.toMatchObject({ code: 'SSE_NETWORK_ERROR' });
    expect(onEvent).not.toHaveBeenCalled();
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(String(vi.mocked(fetchImpl).mock.calls[0]?.[0])).toContain('/chat/stream');
  });
});

describe('阶段八第二轮 · 最终 scope、命中版本与请求载荷', () => {
  const scope = { include_history: true, version_ids: ['ver_fixture_v1', 'ver_fixture_v2'] };
  const defaultScope = { include_history: false, version_ids: [] };

  it('只解码最终 scope；忽略旧 history_scope 别名和未知字段；citation.is_current 从顶层读取', () => {
    const decoded = decodeChatSseMessage({
      event: 'done',
      data: JSON.stringify({
        ...JSON.parse(DONE_OK),
        scope,
        future_event_field: { nested: true },
        future_string: 'ignored',
      }),
    });
    expect(decoded?.event === 'done' && decoded.data.scope).toEqual(scope);
    expect(decoded && 'future_event_field' in decoded.data).toBe(false);
    expect(decoded && 'future_string' in decoded.data).toBe(false);

    const started = decodeChatSseMessage({
      event: 'agent_start',
      data: JSON.stringify({
        ...JSON.parse(AGENT_START),
        scope: defaultScope,
        future_start_field: 42,
      }),
    });
    expect(started?.event === 'agent_start' && started.data.scope).toEqual(defaultScope);
    expect(started && 'future_start_field' in started.data).toBe(false);

    const legacyAliasOnly = decodeChatSseMessage({
      event: 'done',
      data: JSON.stringify({ ...JSON.parse(DONE_OK), history_scope: scope }),
    });
    expect(
      legacyAliasOnly?.event === 'done' ? legacyAliasOnly.data.scope : 'unexpected',
    ).toBeUndefined();
    expect(legacyAliasOnly && 'history_scope' in legacyAliasOnly.data).toBe(false);

    const cited = decodeChatSseMessage({
      event: 'citation',
      data: JSON.stringify({
        citation_index: 1,
        citation_id: 'cit_fixture',
        document_title: '测试资料',
        is_current: false,
      }),
    });
    expect(cited?.event === 'citation' && cited.data.is_current).toBe(false);
  });

  it('scope=null 或缺失保持未知，不当作 current-only；非法 scope 结构被拒绝', () => {
    const nullScope = decodeChatSseMessage({
      event: 'done',
      data: JSON.stringify({ ...JSON.parse(DONE_OK), scope: null, status: 'degraded' }),
    });
    expect(nullScope?.event === 'done' && nullScope.data.scope).toBeNull();
    expect(nullScope?.event === 'done' && nullScope.data.status).toBe('degraded');

    const missing = decodeChatSseMessage({ event: 'done', data: DONE_OK });
    expect(missing?.event === 'done' && 'scope' in missing.data).toBe(false);

    for (const invalidScope of [
      { include_history: true, version_ids: [] },
      { include_history: true, version_ids: null },
      { include_history: false, version_ids: ['ver_fixture_v1'] },
      { include_history: true, version_ids: 'ver_fixture_v1' },
      'not-an-object',
    ]) {
      expect(() =>
        decodeChatSseMessage({
          event: 'agent_start',
          data: JSON.stringify({ ...JSON.parse(AGENT_START), scope: invalidScope }),
        }),
      ).toThrow(expect.objectContaining({ code: 'SSE_PROTOCOL_ERROR' }));
    }
  });

  it('retrieval_result 解码本次 scope、实际 retrieved_version_ids 与可选 history_mode', () => {
    const base = { total: 2, top_k: 10, filters: { include_history: true } };
    const decoded = decodeChatSseMessage({
      event: 'retrieval_result',
      data: JSON.stringify({
        ...base,
        scope,
        retrieved_version_ids: ['ver_fixture_v2', 'ver_fixture_v1', 'ver_fixture_v2'],
        history_mode: 'scoped_retrieval_only',
      }),
    });
    expect(decoded?.event).toBe('retrieval_result');
    if (!decoded || decoded.event !== 'retrieval_result') throw new Error('缺少检索事件');
    expect(decoded.data.scope).toEqual(scope);
    expect(decoded.data.retrieved_version_ids).toEqual(['ver_fixture_v2', 'ver_fixture_v1']);
    expect(decoded.data.history_mode).toBe('scoped_retrieval_only');

    const empty = decodeChatSseMessage({
      event: 'retrieval_result',
      data: JSON.stringify({ ...base, retrieved_version_ids: [] }),
    });
    expect(empty?.event === 'retrieval_result' && empty.data.retrieved_version_ids).toEqual([]);
    const unknown = decodeChatSseMessage({
      event: 'retrieval_result',
      data: JSON.stringify({ ...base, retrieved_version_ids: null }),
    });
    expect(unknown?.event === 'retrieval_result' && unknown.data.retrieved_version_ids).toBeNull();
    const missing = decodeChatSseMessage({ event: 'retrieval_result', data: JSON.stringify(base) });
    expect(
      missing?.event === 'retrieval_result' &&
        Object.prototype.hasOwnProperty.call(missing.data, 'retrieved_version_ids'),
    ).toBe(false);
    expect(() =>
      decodeChatSseMessage({
        event: 'retrieval_result',
        data: JSON.stringify({ ...base, retrieved_version_ids: [1] }),
      }),
    ).toThrow(expect.objectContaining({ code: 'SSE_PROTOCOL_ERROR' }));
  });

  it('真实传输显式请求规范化重复 version_ids 且不带旧别名；普通请求不带历史字段', async () => {
    const responseText =
      eventBlock('agent_start', JSON.stringify({ ...JSON.parse(AGENT_START), scope })) +
      eventBlock(
        'retrieval_result',
        JSON.stringify({
          total: 1,
          top_k: 10,
          filters: {},
          scope,
          retrieved_version_ids: ['ver_fixture_v2'],
        }),
      ) +
      eventBlock('answer_delta', JSON.stringify({ delta: '仅范围演示回答[1]。' })) +
      eventBlock('done', JSON.stringify({ ...JSON.parse(DONE_OK), scope }));
    const historyFetch = vi.fn(async () => fakeResponse(responseText)) as unknown as typeof fetch;
    const historyEvents: TypedSseEvent[] = [];
    await streamChat(
      {
        session_id: 'ses_test',
        question: '显式历史测试',
        include_history: true,
        version_ids: ['ver_fixture_v1', 'ver_fixture_v2', 'ver_fixture_v1'],
      },
      (event) => historyEvents.push(event),
      undefined,
      { mode: 'real', fetchImpl: historyFetch },
    );
    const historyBody = JSON.parse(
      String(vi.mocked(historyFetch).mock.calls[0]?.[1]?.body),
    ) as Record<string, unknown>;
    expect(historyBody).toMatchObject({ ...scope, question: '显式历史测试', stream: true });
    expect(historyBody).not.toHaveProperty('history_scope');
    expect(historyBody).not.toHaveProperty('scope');
    expect(historyEvents[0]?.event === 'agent_start' && historyEvents[0].data.scope).toEqual(scope);
    expect(historyEvents.at(-1)?.event === 'done' && historyEvents.at(-1)).toBeTruthy();

    const plainFetch = vi.fn(async () =>
      fakeResponse(
        eventBlock(
          'agent_start',
          JSON.stringify({ ...JSON.parse(AGENT_START), scope: defaultScope }),
        ) + eventBlock('done', JSON.stringify({ ...JSON.parse(DONE_OK), scope: defaultScope })),
      ),
    ) as unknown as typeof fetch;
    await streamChat({ session_id: 'ses_test', question: '普通测试' }, vi.fn(), undefined, {
      mode: 'real',
      fetchImpl: plainFetch,
    });
    const plainBody = JSON.parse(String(vi.mocked(plainFetch).mock.calls[0]?.[1]?.body)) as Record<
      string,
      unknown
    >;
    expect('include_history' in plainBody).toBe(false);
    expect('version_ids' in plainBody).toBe(false);
    expect(plainBody.stream).toBe(true);

    const emptyDisabledFetch = vi.fn(async () =>
      fakeResponse(eventBlock('agent_start', AGENT_START) + eventBlock('done', DONE_OK)),
    ) as unknown as typeof fetch;
    await streamChat(
      { question: '关闭历史且空数组', include_history: false, version_ids: [] },
      vi.fn(),
      undefined,
      { mode: 'real', fetchImpl: emptyDisabledFetch },
    );
    const disabledBody = JSON.parse(
      String(vi.mocked(emptyDisabledFetch).mock.calls[0]?.[1]?.body),
    ) as Record<string, unknown>;
    expect('include_history' in disabledBody).toBe(false);
    expect('version_ids' in disabledBody).toBe(false);
  });

  it('传输层拒绝空版本、关闭历史却带版本、空白/超长 ID，并使用本地错误码而不发 fetch', async () => {
    const invalidRequests = [
      { question: '空列表', include_history: true, version_ids: [] },
      { question: '空值', include_history: true, version_ids: null },
      {
        question: '关闭历史却带版本',
        include_history: false,
        version_ids: ['ver_fixture_v1'],
      },
      { question: '空白 ID', include_history: true, version_ids: [' ver_fixture_v1'] },
      { question: '空字符串', include_history: true, version_ids: [''] },
    ];
    for (const request of invalidRequests) {
      const fetchImpl = vi.fn() as unknown as typeof fetch;
      await expect(
        streamChat(request, vi.fn(), undefined, { mode: 'real', fetchImpl }),
      ).rejects.toMatchObject({ code: 'CLIENT_HISTORY_SCOPE_INVALID' });
      expect(fetchImpl).not.toHaveBeenCalled();
    }
  });
});
