/** 模式标识、空/错误状态与资料页删除确认（包含接口失败时不静默成功）。 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

import { ModeBadge } from '@/components/common/ModeBadge';
import { ModeBanner } from '@/components/common/ModeBanner';
import { EmptyState, ErrorState } from '@/components/common/StateViews';
import { LibraryPage } from '@/pages/LibraryPage';

describe('Mock 与真实模式的可见区分', () => {
  it('ModeBadge 明确显示 Mock 模拟模式与真实 API 模式', () => {
    const { rerender } = render(<ModeBadge mode="mock" />);
    expect(screen.getByTestId('api-mode-badge')).toHaveAttribute('data-mode', 'mock');
    expect(screen.getByTestId('api-mode-badge')).toHaveTextContent('Mock 模拟模式');
    rerender(<ModeBadge mode="real" />);
    expect(screen.getByTestId('api-mode-badge')).toHaveAttribute('data-mode', 'real');
    expect(screen.getByTestId('api-mode-badge')).toHaveTextContent('真实 API 模式');
  });

  it('ModeBanner 只在 Mock 模式出现，并说明不是真实后端结果', () => {
    const { rerender, container } = render(<ModeBanner mode="mock" />);
    expect(screen.getByText('当前为 Mock 模拟模式')).toBeInTheDocument();
    expect(screen.getByText(/不是真实后端结果，也没有调用 DeepSeek/)).toBeInTheDocument();
    rerender(<ModeBanner mode="real" />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('通用空状态与错误状态', () => {
  it('EmptyState 提供文字引导与下一步动作', () => {
    render(
      <EmptyState
        title="还没有资料"
        description="上传第一份资料"
        action={<button type="button">去上传</button>}
      />,
    );
    expect(screen.getByText('还没有资料')).toBeInTheDocument();
    expect(screen.getByText('上传第一份资料')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '去上传' })).toBeInTheDocument();
  });

  it('ErrorState 同时展示错误码、文字原因与重试操作', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <ErrorState
        error={{ code: 'NETWORK_ERROR', message: '无法连接后端服务。' }}
        title="加载失败"
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('NETWORK_ERROR');
    expect(screen.getByText(/无法连接后端服务/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe('资料管理删除确认', () => {
  it('取消确认不调用删除；确认删除有课程的学期返回 409 并显示失败，保留原列表', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <LibraryPage />
      </MemoryRouter>,
    );
    const name = '2025-2026学年第一学期';
    const deleteSeed = await screen.findByRole(
      'button',
      { name: `删除学期 ${name}` },
      { timeout: 8000 },
    );
    await user.click(deleteSeed);
    expect(await screen.findByText(`确认删除学期“${name}”？`)).toBeInTheDocument();
    expect(screen.getByText(/仅当学期下没有课程时可删除/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /取\s*消/ }));
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: '确认删除' })).not.toBeInTheDocument(),
    );
    expect(screen.getByRole('button', { name: `选择学期 ${name}` })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: `删除学期 ${name}` }));
    await user.click(await screen.findByRole('button', { name: '确认删除' }));
    expect(await screen.findByText('操作失败，数据未变更')).toBeInTheDocument();
    expect(screen.getByText(/SEMESTER_HAS_COURSES/)).toBeInTheDocument();
    expect(screen.getByText(/该学期下仍有课程，请先删除课程/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: `选择学期 ${name}` })).toBeInTheDocument();

  }, 60000);
});
