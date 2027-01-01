/** 最终契约边界：AgentRun 范围读取失败必须落到独立错误态，不猜范围也不自动重试。 */

import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import type { AgentRun } from '@/types/chat';

const getAgentRunMock = vi.hoisted(() => vi.fn());

vi.mock('@/api/agent', () => ({ getAgentRun: getAgentRunMock }));

const SESSION_ID = 'ses_01HQ0000000000000000001';
let useChatStore: typeof import('@/stores/chatStore').useChatStore;
let resetChatMockDatabase: typeof import('@/mock/mockDatabase').resetMockDatabase;

beforeAll(async () => {
  vi.resetModules();
  ({ useChatStore } = await import('@/stores/chatStore'));
  ({ resetMockDatabase: resetChatMockDatabase } = await import('@/mock/mockDatabase'));
});

beforeEach(() => {
  resetChatMockDatabase();
  getAgentRunMock.mockReset();
  useChatStore.getState().reset();
});

describe('chatStore AgentRun 恢复失败', () => {
  it('通过 agent_run_id 取范围失败时标记 run_scope=error、保留未知且不重试模型', async () => {
    getAgentRunMock.mockRejectedValueOnce({
      code: 'RUN_NOT_FOUND',
      message: '执行记录不存在或不可访问。',
      status: 404,
    });
    await useChatStore.getState().loadSession(SESSION_ID);
    const state = useChatStore.getState();
    const assistant = state.messages.find((message) => message.role === 'assistant');
    expect(getAgentRunMock).toHaveBeenCalledTimes(1);
    expect(getAgentRunMock.mock.calls[0]?.[0]).toBeTruthy();
    expect(assistant?.run_scope).toMatchObject({
      state: 'error',
      source: 'agent_run',
      requested_scope: null,
      requested_filters: null,
      scope: null,
      retrieved_version_ids: null,
      legacy: false,
    });
    expect(assistant?.run_scope?.error).toContain('RUN_NOT_FOUND');
    expect(state.messagesLoading).toBe(false);
    expect(state.trace).toBeNull();
    expect(state.traceError?.code).toBe('RUN_NOT_FOUND');
    expect(state.lastRequestScopeKnown).toBe(false);
    expect(state.lastHistoryScope).toBeNull();
    expect(state.lastFilters).toBeNull();
    expect(state.streaming).toBe(false);

    await useChatStore.getState().retryLast();
    expect(state.streaming).toBe(false);
    expect(useChatStore.getState().retryBlockedNotice).toContain('找不到上次提问时使用的资料范围');
    // 只有一次范围读取请求；不存在刷新后自动重发问答或再取范围的行为。
    expect(getAgentRunMock).toHaveBeenCalledTimes(1);
  });
});

describe('chatStore 刷新恢复的范围证据安全', () => {
  it('AgentRun 已确认显式历史 scope 但 retrieved/引用越界时，重载同样降级并收回可信引用', async () => {
    const allowedVersion = 'ver_01HQ0000000000000000010';
    const outOfScopeVersion = 'ver_01HQ0000000000000000025';
    const run: AgentRun = {
      id: 'run_01HQ0000000000000000001',
      session_id: SESSION_ID,
      status: 'succeeded',
      tool_call_count: 1,
      retry_count: 0,
      llm_call_count: 0,
      total_tokens: 10,
      total_latency_ms: 100,
      created_at: '2026-12-25T00:00:00Z',
      finished_at: '2026-12-25T00:00:01Z',
      requested_scope: { include_history: true, version_ids: [allowedVersion] },
      requested_filters: { semester_ids: [], course_ids: [], doc_types: [] },
      scope: { include_history: true, version_ids: [allowedVersion] },
      retrieved_version_ids: [allowedVersion, outOfScopeVersion],
      steps: [],
    };
    getAgentRunMock.mockResolvedValueOnce(run);
    await useChatStore.getState().loadSession(SESSION_ID);
    const state = useChatStore.getState();
    const assistant = state.messages.find((message) => message.role === 'assistant');
    expect(getAgentRunMock).toHaveBeenCalledTimes(1);
    expect(assistant?.status).toBe('degraded');
    expect(assistant?.degraded_reason).toBe('scope_mismatch');
    expect(assistant?.citations).toEqual([]);
    expect(state.citations).toEqual([]);
    expect(assistant?.run_scope?.warning).toContain('实际命中版本超出可信执行范围');
    expect(assistant?.run_scope?.warning).toContain(`最终引用 [2] 使用了可信执行范围外的版本`);
    expect(assistant?.run_scope?.scope).toEqual({
      include_history: true,
      version_ids: [allowedVersion],
    });
    expect(state.historyScopeNotice).toContain('不能作为可信来源');
    expect(state.trace?.scope_validation_warning).toContain('不能作为可信来源');
    expect(state.streaming).toBe(false);
  });
});
