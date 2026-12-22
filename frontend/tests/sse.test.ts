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
