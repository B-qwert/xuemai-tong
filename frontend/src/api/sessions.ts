import { apiRequest } from '@/api/client';
import type { ApiMode, Paginated } from '@/types/api';
import type { ChatMessage, SessionDetail, SessionSummary } from '@/types/chat';

export function listSessions(
  params: { keyword?: string; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<Paginated<SessionSummary>> {
  return apiRequest<Paginated<SessionSummary>>({ url: '/sessions', params: { ...params }, signal });
}

export function createSession(title?: string, signal?: AbortSignal): Promise<SessionSummary> {
  return apiRequest<SessionSummary>({
    url: '/sessions',
    method: 'POST',
    data: title ? { title } : {},
    signal,
  });
}

export function getSession(
  id: string,
  options: { signal?: AbortSignal; messageLimit?: number } = {},
): Promise<SessionDetail> {
  return apiRequest<SessionDetail>({
    url: `/sessions/${encodeURIComponent(id)}`,
    params: { include_messages: true, message_limit: options.messageLimit ?? 200 },
    signal: options.signal,
  });
}

export function renameSession(id: string, title: string): Promise<SessionSummary> {
  return apiRequest<SessionSummary>({
    url: `/sessions/${encodeURIComponent(id)}`,
    method: 'PATCH',
    data: { title },
  });
}

export function deleteSession(id: string): Promise<void> {
  return apiRequest<void>({ url: `/sessions/${encodeURIComponent(id)}`, method: 'DELETE' });
}

export function listSessionMessages(
  id: string,
  params: { order?: 'asc' | 'desc'; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
  mode?: ApiMode,
): Promise<Paginated<ChatMessage>> {
  return apiRequest<Paginated<ChatMessage>>(
    {
      url: `/sessions/${encodeURIComponent(id)}/messages`,
      params: { ...params },
      signal,
    },
    mode,
  );
}
