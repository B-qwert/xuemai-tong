/** 阶段八流程收尾：离开问答页时中止本地 SSE，并拒绝卸载后的迟到事件。 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeAll, describe, expect, it, vi } from 'vitest';

import type { ChatRequest, TypedSseEvent } from '@/types/chat';

const streamMock = vi.hoisted(() => vi.fn());

vi.mock('@/api/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/chat')>();
  return { ...actual, streamChat: streamMock };
});

let AppRoutes: typeof import('@/App').AppRoutes;
let useChatStore: typeof import('@/stores/chatStore').useChatStore;
let resetChatMockDatabase: typeof import('@/mock/mockDatabase').resetMockDatabase;

beforeAll(async () => {
  vi.resetModules();
  ({ AppRoutes } = await import('@/App'));
  ({ useChatStore } = await import('@/stores/chatStore'));
  ({ resetMockDatabase: resetChatMockDatabase } = await import('@/mock/mockDatabase'));
});

describe('ChatPage 卸载清理', () => {
  it('组件卸载会 abort 当前流式请求，取消状态保留，旧回调迟到事件不能污染', async () => {
    resetChatMockDatabase();
    useChatStore.getState().reset();
    streamMock.mockReset();
    const user = userEvent.setup();
    let capturedSignal: AbortSignal | undefined;
    let capturedEvent: ((event: TypedSseEvent) => void) | undefined;
    let capturedRequest: ChatRequest | undefined;
    streamMock.mockImplementationOnce(
      (request: ChatRequest, onEvent: (event: TypedSseEvent) => void, signal?: AbortSignal) => {
        capturedRequest = request;
        capturedEvent = onEvent;
        capturedSignal = signal;
        return new Promise<void>((_resolve, reject) => {
          signal?.addEventListener(
            'abort',
            () => reject({ code: 'ABORTED', message: '已停止生成。' }),
            { once: true },
          );
        });
      },
    );

    const view = render(
      <MemoryRouter initialEntries={['/chat']}>
        <AppRoutes />
      </MemoryRouter>,
    );
    await screen.findByRole('heading', { level: 2, name: /想问什么，就从这里开始/ });
    const questionInput = screen.getByRole('textbox', { name: '输入学习问题' });
    await waitFor(() => expect(questionInput).toBeEnabled(), { timeout: 15_000 });
    fireEvent.change(questionInput, { target: { value: '卸载时仍在等待' } });
    expect(questionInput).toHaveValue('卸载时仍在等待');
    const sendButton = screen.getByRole('button', { name: '发送' });
    await waitFor(() => expect(sendButton).toBeEnabled(), { timeout: 15_000 });
    await user.click(sendButton);
    await waitFor(() => expect(streamMock).toHaveBeenCalledTimes(1), { timeout: 15_000 });
    expect(capturedRequest?.include_history).toBeUndefined();
    expect(capturedSignal?.aborted).toBe(false);

    capturedEvent?.({
      event: 'agent_start',
      data: {
        run_id: 'run_unmount',
        session_id: 'ses_unmount',
        user_message_id: 'msg_unmount',
        degraded_mode: false,
      },
    });
    capturedEvent?.({ event: 'answer_delta', data: { delta: '未完成的片段' } });
    expect(useChatStore.getState().messages.at(-1)?.content).toBe('未完成的片段');

    view.unmount();
    await waitFor(() => expect(capturedSignal?.aborted).toBe(true), { timeout: 5000 });
    let state = useChatStore.getState();
    expect(state.streaming).toBe(false);
    expect(state.streamStatus).toBe('canceled');
    expect(state.messages.at(-1)).toMatchObject({
      content: '未完成的片段',
      status: 'failed',
    });

    // 模拟网络层在 unmount/abort 后仍送达旧数据：序号隔离，不能再改状态。
    capturedEvent?.({ event: 'answer_delta', data: { delta: '卸载后的迟到内容' } });
    capturedEvent?.({
      event: 'done',
      data: {
        run_id: 'run_unmount',
        message_id: 'msg_unmount_done',
        status: 'succeeded',
        total_latency_ms: 1,
        total_tokens: 1,
        tool_call_count: 0,
        degraded: false,
      },
    });
    state = useChatStore.getState();
    expect(state.messages.at(-1)?.content).toBe('未完成的片段');
    expect(state.streamStatus).toBe('canceled');
    expect(streamMock).toHaveBeenCalledTimes(1);
  }, 60_000);
});
