/**
 * 可复用的 Fetch + ReadableStream SSE 客户端。
 * 仅接收单行 JSON 的 data 负载（与后端 text/event-stream 契约一致）。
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

  function processBlock(block: string): void {
    let eventName = 'message';
    let id: string | undefined;
    const dataLines: string[] = [];
    const lines = block.split(/\r\n|\r|\n/);
    for (const line of lines) {
      if (!line || line.startsWith(':')) continue;
      const colon = line.indexOf(':');
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? '' : line.slice(colon + 1);
      if (value.startsWith(' ')) value = value.slice(1);
      if (field === 'event') eventName = value || 'message';
      else if (field === 'data') dataLines.push(value);
      else if (field === 'id' && !value.includes('\0')) id = value;
    }
    if (dataLines.length === 0) return;
    const message: SseMessage = { event: eventName, data: dataLines.join('\n') };
    if (id !== undefined) message.id = id;
    onEvent(message);
  }

  return {
    push(chunk: string): void {
      buffer += chunk;
      // SSE 空行分派事件；兼容服务端使用 CRLF 或 LF。
      let match = /\r\n\r\n|\n\n|\r\r/.exec(buffer);
      while (match) {
        const index = match.index;
        const block = buffer.slice(0, index);
        buffer = buffer.slice(index + match[0].length);
        processBlock(block);
        match = /\r\n\r\n|\n\n|\r\r/.exec(buffer);
      }
    },
    finish(): void {
      if (buffer.length > 0) processBlock(buffer);
      buffer = '';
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
