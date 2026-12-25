/** 阶段八 CI 缺陷回归：新建会话的重置不能被旧路由代次或旧异步响应写回。 */

import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ChatRequest } from '@/types/chat';

interface Gate {
  promise: Promise<void>;
  resolve: () => void;
}

const isolation = vi.hoisted(() => ({
  sessionGates: new Map<string, Gate>(),
  runGates: new Map<string, Gate>(),
  enteredSessions: new Set<string>(),
  enteredRuns: new Set<string>(),
  streamRequests: [] as ChatRequest[],
}));

vi.mock('@/api/sessions', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/sessions')>();
  return {
    ...actual,
    getSession: async (...args: Parameters<typeof actual.getSession>) => {
      const [id] = args;
      const response = await actual.getSession(...args);
      const gate = isolation.sessionGates.get(id);
      if (gate) {
        isolation.sessionGates.delete(id);
        isolation.enteredSessions.add(id);
        await gate.promise;
      }
      return response;
    },
  };
});

vi.mock('@/api/agent', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/agent')>();
  return {
    ...actual,
    getAgentRun: async (...args: Parameters<typeof actual.getAgentRun>) => {
      const [runId] = args;
      const response = await actual.getAgentRun(...args);
      const gate = isolation.runGates.get(runId);
      if (gate) {
        isolation.runGates.delete(runId);
        isolation.enteredRuns.add(runId);
        await gate.promise;
      }
      return response;
    },
  };
});

vi.mock('@/api/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/chat')>();
  return {
    ...actual,
    streamChat: (...args: Parameters<typeof actual.streamChat>) => {
      isolation.streamRequests.push(args[0]);
      return actual.streamChat(...args);
    },
  };
});

const V1 = 'ver_01HQ0000000000000000001';
const V2 = 'ver_01HQ0000000000000000002';

let useChatStore: typeof import('@/stores/chatStore').useChatStore;
let resetMockDatabase: typeof import('@/mock/mockDatabase').resetMockDatabase;

beforeAll(async () => {
  vi.resetModules();
  ({ useChatStore } = await import('@/stores/chatStore'));
  ({ resetMockDatabase } = await import('@/mock/mockDatabase'));
});

beforeEach(() => {
  resetMockDatabase();
  isolation.sessionGates.clear();
  isolation.runGates.clear();
  isolation.enteredSessions.clear();
  isolation.enteredRuns.clear();
  isolation.streamRequests.length = 0;
  useChatStore.getState().reset();
});

function deferred(): Gate {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function latestRunId(): string {
  const assistant = [...useChatStore.getState().messages]
    .reverse()
    .find((message) => message.role === 'assistant' && message.agent_run_id);
  const runId = assistant?.agent_run_id;
  if (!runId) throw new Error('未找到已完成的 AgentRun');
  return runId;
}

async function sendHistorical(question: string, versionIds: string[]): Promise<string> {
  await useChatStore.getState().sendMessage(question, undefined, {
    history: { include_history: true, version_ids: versionIds, versions: [] },
  });
  const sessionId = useChatStore.getState().activeSessionId;
  if (!sessionId) throw new Error('未创建会话');
  return sessionId;
}

describe('历史范围跨会话生命周期隔离', () => {
  it('历史会话切到新建会话时同步清空 requested/confirmed/hit/trace 等旧范围状态', async () => {
    await sendHistorical('历史会话 A', [V1]);
    expect(useChatStore.getState().confirmedHistoryScope).toEqual({
      include_history: true,
      version_ids: [V1],
    });

    useChatStore.getState().resetForNewChat();
    const state = useChatStore.getState();
    expect(state.activeSessionId).toBeNull();
    expect(state.messages).toEqual([]);
    expect(state.confirmedHistoryScope).toBeNull();
    expect(state.historyScopeNotice).toBeNull();
    expect(state.retrievedVersionIds).toBeNull();
    expect(state.lastHistoryScope).toBeNull();
    expect(state.lastFilters).toBeNull();
    expect(state.lastQuestion).toBeNull();
    expect(state.lastRequestScopeKnown).toBe(false);
    expect(state.trace).toBeNull();
    expect(state.streaming).toBe(false);
  });

  it('旧会话 AgentRun 迟到的响应在新建会话完成后返回，不得覆盖新会话范围或请求历史', async () => {
    const oldSessionId = await sendHistorical('旧历史会话', [V1]);
    const oldRunId = latestRunId();
    const gate = deferred();
    isolation.runGates.set(oldRunId, gate);
    const oldLoad = useChatStore.getState().loadSession(oldSessionId);
    await vi.waitFor(() => expect(isolation.enteredRuns.has(oldRunId)).toBe(true));

    useChatStore.getState().resetForNewChat();
    const requestCountBeforeNewSend = isolation.streamRequests.length;
    await useChatStore.getState().sendMessage('新建会话的首次问题', undefined);

    const newSessionId = useChatStore.getState().activeSessionId;
    expect(newSessionId).toBeTruthy();
    expect(newSessionId).not.toBe(oldSessionId);
    const requestAfterReset = isolation.streamRequests[requestCountBeforeNewSend];
    expect(requestAfterReset).toBeDefined();
    expect(requestAfterReset && 'include_history' in requestAfterReset).toBe(false);
    expect(requestAfterReset && 'version_ids' in requestAfterReset).toBe(false);
    expect(useChatStore.getState().confirmedHistoryScope).toEqual({
      include_history: false,
      version_ids: [],
    });

    gate.resolve();
    await oldLoad;
    const state = useChatStore.getState();
    expect(state.activeSessionId).toBe(newSessionId);
    expect(state.lastQuestion).toBe('新建会话的首次问题');
    expect(state.confirmedHistoryScope).toEqual({ include_history: false, version_ids: [] });
    expect(state.lastHistoryScope).toEqual({ include_history: false, version_ids: [] });
    expect(state.messages.some((message) => message.content.includes('旧历史会话'))).toBe(false);
    expect(state.trace?.id).not.toBe(oldRunId);
  });

  it('新建会话重置后，带旧 conversationEpoch 的延迟加载在启动前即被拒绝；同代次正常重开仍恢复真实历史范围', async () => {
    const oldSessionId = await sendHistorical('可正常重开的历史会话', [V1]);
    const staleEpoch = useChatStore.getState().conversationEpoch;

    useChatStore.getState().resetForNewChat();
    await useChatStore.getState().loadSession(oldSessionId, staleEpoch);
    let state = useChatStore.getState();
    expect(state.activeSessionId).toBeNull();
    expect(state.messages).toEqual([]);
    expect(state.confirmedHistoryScope).toBeNull();
    expect(state.lastQuestion).toBeNull();
    expect(state.messagesLoading).toBe(false);

    const currentEpoch = state.conversationEpoch;
    await useChatStore.getState().loadSession(oldSessionId, currentEpoch);
    state = useChatStore.getState();
    expect(state.activeSessionId).toBe(oldSessionId);
    expect(state.lastQuestion).toBe('可正常重开的历史会话');
    expect(state.confirmedHistoryScope).toEqual({ include_history: true, version_ids: [V1] });
    expect(state.lastHistoryScope).toEqual({ include_history: true, version_ids: [V1] });
    expect(state.historyScopeNotice).toBeNull();
    expect(state.messages.length).toBeGreaterThan(0);
  });

  it('快速切换两个历史会话，较晚返回的旧会话响应不得覆盖当前会话范围', async () => {
    const sessionA = await sendHistorical('历史会话 A 的问题', [V1]);
    const runA = latestRunId();
    useChatStore.getState().resetForNewChat();
    const sessionB = await sendHistorical('历史会话 B 的问题', [V2]);
    const runB = latestRunId();
    expect(sessionA).not.toBe(sessionB);
    expect(useChatStore.getState().confirmedHistoryScope).toEqual({
      include_history: true,
      version_ids: [V2],
    });

    const gateA = deferred();
    isolation.runGates.set(runA, gateA);
    const loadA = useChatStore.getState().loadSession(sessionA);
    await vi.waitFor(() => expect(isolation.enteredRuns.has(runA)).toBe(true));

    await useChatStore.getState().loadSession(sessionB);
    let state = useChatStore.getState();
    expect(state.activeSessionId).toBe(sessionB);
    expect(state.lastQuestion).toBe('历史会话 B 的问题');
    expect(state.confirmedHistoryScope).toEqual({ include_history: true, version_ids: [V2] });
    expect(latestRunId()).toBe(runB);

    gateA.resolve();
    await loadA;
    state = useChatStore.getState();
    expect(state.activeSessionId).toBe(sessionB);
    expect(state.lastQuestion).toBe('历史会话 B 的问题');
    expect(state.confirmedHistoryScope).toEqual({ include_history: true, version_ids: [V2] });
    expect(state.lastHistoryScope).toEqual({ include_history: true, version_ids: [V2] });
    expect(latestRunId()).toBe(runB);
    expect(state.messages.some((message) => message.content.includes('历史会话 A'))).toBe(false);
  });
});
