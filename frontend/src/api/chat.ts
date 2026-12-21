/** 问答 SSE 客户端。普通会话 CRUD 在 sessions.ts；轨迹与引用详情分别见 agent.ts / citations.ts。 */

import { API_BASE_URL, USE_MOCK } from '@/config';
import { apiRequest, toApiError } from '@/api/client';
import { consumeSseStream, sseProtocolError, streamSse, type SseMessage } from '@/api/sse';
import type {
  ChatRequest,
  ChatResponse,
  SseEventMap,
  SseEventName,
  TypedSseEvent,
} from '@/types/chat';
import { isRecord } from '@/types/api';

const CHAT_EVENTS: ReadonlySet<string> = new Set<SseEventName>([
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
]);

/** 解析单条 SSE 事件为强类型事件；未知事件返回 null 以兼容未来扩展。 */
export function decodeChatSseMessage(message: SseMessage): TypedSseEvent | null {
  if (!CHAT_EVENTS.has(message.event)) return null;
  let data: unknown;
  try {
    data = JSON.parse(message.data);
  } catch {
    throw sseProtocolError(`SSE ${message.event} 事件的数据不是合法 JSON。`);
  }
  if (!isRecord(data)) throw sseProtocolError(`SSE ${message.event} 事件的数据不是 JSON 对象。`);
  return {
    event: message.event as SseEventName,
    data: data as unknown as SseEventMap[SseEventName],
  } as TypedSseEvent;
}

/** 非流式问答（保留给测试或不支持 SSE 的场景）。 */
export function sendChat(request: ChatRequest, signal?: AbortSignal): Promise<ChatResponse> {
  return apiRequest<ChatResponse>({
    url: '/chat',
    method: 'POST',
    data: { ...request, stream: false },
    signal,
    timeout: 120_000,
  });
}

/**
 * 发起流式问答。真实模式用 Fetch + ReadableStream；Mock 模式用带明确标记的剧本回放。
 * 两者共用同一个 SSE 解析器与事件类型。返回表示流已正常结束（已收到 done）。
 */
export async function streamChat(
  request: ChatRequest,
  onEvent: (event: TypedSseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let firstEventSeen = false;
  let doneSeen = false;
  const handleMessage = (message: SseMessage): void => {
    const event = decodeChatSseMessage(message);
    if (!event) return;
    if (!firstEventSeen) {
      if (event.event !== 'agent_start') {
        throw sseProtocolError('SSE 流必须以 agent_start 事件开始。');
      }
      firstEventSeen = true;
    }
    if (doneSeen) return;
    onEvent(event);
    if (event.event === 'done') doneSeen = true;
  };

  const payload = JSON.stringify({ ...request, stream: true });
  try {
    if (USE_MOCK) {
      const { createMockChatStream } = await import('@/mock/mockSse');
      const body = createMockChatStream({ ...request, stream: true }, signal);
      await consumeSseStream(body, handleMessage, signal);
    } else {
      const base = API_BASE_URL.replace(/\/$/, '');
      await streamSse({
        url: `${base}/chat/stream`,
        body: payload,
        signal,
        onMessage: handleMessage,
      });
    }
  } catch (error) {
    throw toApiError(error);
  }
  if (!doneSeen) {
    throw sseProtocolError('SSE 流在收到 done 事件前已结束，回答可能不完整。');
  }
}
