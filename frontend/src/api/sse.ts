/**
 * 可复用的 Fetch + ReadableStream SSE 客户端。
 * 仅负责按 SSE 规范分帧（支持多行 data）；聊天事件 JSON 校验见 api/chat.ts。
 */

import type { ApiError } from '@/types/api';
import { isRecord } from '@/types/api';

export interface SseMessage {
  event: string;
  data: string;
  id?: string;
}

export interface SseParser {
  push(chunk: string): void;
  finish(): void;
}

export function sseAbortError(): ApiError {
  return { code: 'ABORTED', message: '已停止生成。' };
}

export function sseProtocolError(message: string): ApiError {
  return { code: 'SSE_PROTOCOL_ERROR', message };
}

/**
 * 增量 SSE 解析器：处理分片、CRLF/LF/CR、注释心跳、多行 data 与多个事件。
 * 网络层可以一次传入任意长度的解码文本；不完整事件留在缓冲区。
 */
export function createSseParser(onEvent: (message: SseMessage) => void): SseParser {
  let buffer = '';
  let eventName = 'message';
  let messageId: string | undefined;
  const dataLines: string[] = [];

  function resetEvent(): void {
    eventName = 'message';
    messageId = undefined;
    dataLines.length = 0;
  }

  function dispatch(): void {
    if (dataLines.length > 0) {
      const message: SseMessage = { event: eventName || 'message', data: dataLines.join('\n') };
      if (messageId !== undefined) message.id = messageId;
      resetEvent();
      onEvent(message);
      return;
    }
    resetEvent();
  }

  function processLine(line: string): void {
    // 空行是事件边界；注释与心跳不产生业务事件。
    if (line === '') {
      dispatch();
      return;
    }
    if (line.startsWith(':')) return;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') eventName = value || 'message';
    else if (field === 'data') dataLines.push(value);
    else if (field === 'id' && !value.includes('\0')) messageId = value;
  }

  /**
   * 逐行消费 buffer。只在已看到完整换行符后处理行；末尾单独的 CR 留到下一个
   * 网络块，避免把分片的 CRLF 误认为两个行结束符。finish() 时才丢弃未完成的
   * 尾部，并按历史兼容行为把已收集的 data 作为最后一个事件交付。
   */
  function drain(final: boolean): void {
    let cursor = 0;
    while (cursor < buffer.length) {
      const tail = buffer.slice(cursor);
      const cr = tail.indexOf('\r');
      const lf = tail.indexOf('\n');
      if (cr < 0 && lf < 0) break;

      let end: number;
      let separatorLength: number;
      if (cr >= 0 && (lf < 0 || cr < lf)) {
        // 块末单独的 CR 可能只是 CRLF 的前一半；非 finish 时等待下一块。
        if (cr === tail.length - 1 && !final) break;
        end = cr;
        separatorLength = tail[cr + 1] === '\n' ? 2 : 1;
      } else {
        end = lf;
        separatorLength = 1;
      }

      const line = tail.slice(0, end);
      cursor += end + separatorLength;
      processLine(line);
    }
    buffer = buffer.slice(cursor);
    if (final) {
      if (buffer.length > 0) {
        processLine(buffer);
        buffer = '';
      }
      // 服务端遗漏末尾空行时仍兼容交付已完整的 data，但不替代业务 done 校验。
      dispatch();
    }
  }

  return {
    push(chunk: string): void {
      if (!chunk) return;
      buffer += chunk;
      drain(false);
    },
    finish(): void {
      drain(true);
    },
  };
}

function isAbortError(error: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  if (typeof error === 'object' && error !== null) {
    const candidate = error as { name?: unknown };
    return candidate.name === 'AbortError';
  }
  return false;
}

/** 消费任意 ReadableStream<Uint8Array>，做 UTF-8 增量解码并交给 SSE 解析器。 */
export async function consumeSseStream(
  body: ReadableStream<Uint8Array>,
  onMessage: (message: SseMessage) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (signal?.aborted) throw sseAbortError();
  const reader = body.getReader();
  const decoder = new TextDecoder('utf-8');
  const parser = createSseParser(onMessage);
  const cancelOnAbort = (): void => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener('abort', cancelOnAbort, { once: true });

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value) parser.push(decoder.decode(value, { stream: true }));
    }
    if (signal?.aborted) throw sseAbortError();
    parser.push(decoder.decode());
    parser.finish();
  } catch (error) {
    if (signal?.aborted || isAbortError(error)) throw sseAbortError();
    if (isRecord(error) && error.code === 'SSE_PROTOCOL_ERROR') throw error;
    throw {
      code: 'SSE_NETWORK_ERROR',
      message: '流式连接中断，已保留已接收内容，请重试。',
    } satisfies ApiError;
  } finally {
    signal?.removeEventListener('abort', cancelOnAbort);
    try {
      reader.releaseLock();
    } catch {
      // 读取器在取消过程中可能已经被释放，清理不应覆盖业务异常。
    }
  }
}

export interface SseStreamOptions {
  url: string;
  body?: string;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  onMessage: (message: SseMessage) => void;
  /** 便于单元测试注入 fetch；默认使用浏览器原生 fetch。 */
  fetchImpl?: typeof fetch;
}

function httpErrorFromText(text: string, status: number): ApiError {
  try {
    const data: unknown = JSON.parse(text);
    if (isRecord(data) && isRecord(data.error)) {
      const inner = data.error;
      if (typeof inner.code === 'string' && typeof inner.message === 'string') {
        const error: ApiError = { code: inner.code, message: inner.message, status };
        if (isRecord(inner.details) || inner.details === null) error.details = inner.details;
        if (typeof inner.request_id === 'string') error.request_id = inner.request_id;
        return error;
      }
    }
  } catch {
    // 非 JSON 错误响应使用通用提示，不展示 HTML 或内部路径。
  }
  return { code: `HTTP_${status}`, message: `流式问答请求失败（HTTP ${status}）。`, status };
}

/**
 * 发起 POST SSE 请求。注意：取消只中止本地请求，不代表后端已停止生成或已撤销落库。
 */
export async function streamSse(options: SseStreamOptions): Promise<void> {
  if (options.signal?.aborted) throw sseAbortError();
  const doFetch = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await doFetch(options.url, {
      method: 'POST',
      headers: {
        Accept: 'text/event-stream',
        'Content-Type': 'application/json',
        ...options.headers,
      },
      body: options.body ?? '',
      signal: options.signal,
    });
  } catch (error) {
    if (isAbortError(error, options.signal)) throw sseAbortError();
    throw {
      code: 'SSE_NETWORK_ERROR',
      message: '无法建立流式连接，请检查后端服务或网络后重试。',
    } satisfies ApiError;
  }

  if (!response.ok) {
    let responseText = '';
    try {
      responseText = await response.text();
    } catch {
      // 忽略错误响应读取失败，下面返回通用 HTTP 错误。
    }
    throw httpErrorFromText(responseText, response.status);
  }
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType && !contentType.toLowerCase().includes('text/event-stream')) {
    throw sseProtocolError('服务端返回的不是 SSE 事件流（Content-Type 不匹配）。');
  }
  if (!response.body) throw sseProtocolError('流式响应缺少可读取的响应体。');
  await consumeSseStream(response.body, options.onMessage, options.signal);
}
