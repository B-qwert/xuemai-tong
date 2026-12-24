/** 第二轮统计兼容：统计请求失败不拖垮概览，真实 0 与未知值分开显示。 */

import { render, screen } from '@testing-library/react';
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

  it('统计接口失败时概览其余内容继续展示，统计卡显示暂不可用并可重试', async () => {
    const statsSpy = vi
      .spyOn(systemApi, 'fetchStats')
      .mockRejectedValueOnce({ code: 'STATS_UNAVAILABLE', message: '统计暂不可用' });
    renderDashboard();

    expect(await screen.findByText('学习数据统计暂不可用')).toBeInTheDocument();
    expect(await screen.findByText('机器学习课件')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '系统状态' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '重试统计' })).toBeInTheDocument();
    expect(screen.getAllByText(UNAVAILABLE_STAT_LABEL)).toHaveLength(4);
    expect(screen.queryByText('概览加载失败')).not.toBeInTheDocument();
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

    expect(
      await screen.findByText(/向量记录 0 · 今日模型调用 暂不可用 · 今日 tokens 暂不可用/),
    ).toBeInTheDocument();
    const semesterCard = screen.getByText('学期').closest('article');
    const courseCard = screen.getByText('课程').closest('article');
    const documentCard = screen.getByText('资料').closest('article');
    expect(semesterCard).toHaveTextContent('0');
    expect(courseCard).toHaveTextContent(UNAVAILABLE_STAT_LABEL);
    expect(documentCard).toHaveTextContent('0');
    expect(screen.getAllByText(UNAVAILABLE_STAT_LABEL).length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText('学习数据统计暂不可用')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '系统状态' })).toBeInTheDocument();
    statsSpy.mockRestore();
  }, 60000);
});
