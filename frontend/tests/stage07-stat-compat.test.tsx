/** 第二轮统计兼容：统计请求失败不拖垮概览，真实 0 与未知值分开显示。 */

import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import * as systemApi from '@/api/system';
import { formatStatCount, UNAVAILABLE_STAT_LABEL } from '@/utils/stats';

function renderDashboard(): void {
  render(
    <MemoryRouter initialEntries={['/dashboard']}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

describe('第二轮 · 统计不可用与真实零值', () => {
  it('formatStatCount 保留真实 0，并将 null/缺失/非数显示为暂不可用', () => {
    expect(formatStatCount(0)).toBe('0');
    expect(formatStatCount(2143)).toBe('2,143');
    expect(formatStatCount(null)).toBe(UNAVAILABLE_STAT_LABEL);
    expect(formatStatCount(undefined)).toBe(UNAVAILABLE_STAT_LABEL);
    expect(formatStatCount(Number.NaN)).toBe(UNAVAILABLE_STAT_LABEL);
  });

  it('统计接口失败时首页其余内容继续展示，不显示统计概览且不报加载失败', async () => {
    const statsSpy = vi
      .spyOn(systemApi, 'fetchStats')
      .mockRejectedValueOnce({ code: 'STATS_UNAVAILABLE', message: '统计暂不可用' });
    renderDashboard();

    expect(await screen.findByText('机器学习课件')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '最近资料' })).toBeInTheDocument();
    expect(screen.queryByLabelText('学习资料概览')).not.toBeInTheDocument();
    expect(screen.queryByText('首页加载失败')).not.toBeInTheDocument();
    expect(statsSpy).toHaveBeenCalledTimes(1);
    statsSpy.mockRestore();
  }, 60000);

  it('统计成功时 0 显示为 0，null/undefined 字段显示暂不可用，不将其转换为 0', async () => {
    const statsSpy = vi.spyOn(systemApi, 'fetchStats').mockResolvedValueOnce({
      semesters: 0,
      courses: null,
      documents: 0,
      concepts: undefined,
      storage: { vector_count: 0 },
      today: { llm_calls: null, total_tokens: undefined },
    });
    renderDashboard();

    const overview = await screen.findByLabelText('学习资料概览');
    expect(overview).toHaveTextContent(/暂不可用\s*门课程/);
    expect(overview).toHaveTextContent(/0\s*份资料/);
    expect(overview).toHaveTextContent(/暂不可用\s*个知识点/);
    expect(within(overview).getAllByText(UNAVAILABLE_STAT_LABEL)).toHaveLength(2);
    expect(screen.queryByText('首页加载失败')).not.toBeInTheDocument();
    statsSpy.mockRestore();
  }, 60000);
});
