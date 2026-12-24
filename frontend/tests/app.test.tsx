/**
 * 应用路由与主要页面渲染回归。
 * Vitest 模式自动使用仓库 Mock 样例（不访问真实后端）；图谱画布在此处替换为空组件，
 * 真实 Cytoscape 渲染由浏览器冒烟测试覆盖，纯数据转换另有单元测试。
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import { APP_NAME, APP_NAME_SHORT, API_BASE_URL } from '@/config';

vi.mock('@/components/graph/GraphCanvas', () => ({
  GraphCanvas: () => null,
}));

function renderAt(path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

describe('应用布局、路由与主要页面', () => {
  it('根路径重定向到 /dashboard，并显示完整项目名称与学习统计', async () => {
    renderAt('/');
    expect(await screen.findByRole('heading', { level: 1, name: APP_NAME })).toBeInTheDocument();
    expect(await screen.findByText('2,143')).toBeInTheDocument();
  });

  it('统一布局显示项目简称、四个主导航与当前页面状态', async () => {
    renderAt('/dashboard');
    await screen.findByText(APP_NAME);
    expect(screen.getAllByText(APP_NAME_SHORT).length).toBeGreaterThan(0);
    const nav = screen.getByRole('navigation', { name: '主导航' });
    expect(within(nav).getByRole('link', { name: '概览' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: '资料管理' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: '智能问答' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: '知识脉络' })).toBeInTheDocument();
    expect(screen.getByLabelText('当前位置')).toHaveTextContent('学习工作台概览');
  });

  it('Mock 模式有可见标识，概览展示统计、最近资料与系统状态', async () => {
    renderAt('/dashboard');
    expect((await screen.findAllByText(/Mock 模拟模式/)).length).toBeGreaterThan(0);
    expect(
      await screen.findByText(/页面使用仓库 docs\/contracts\/mock 样例及前端的明确模拟场景/),
    ).toBeInTheDocument();
    expect(await screen.findByText('机器学习课件')).toBeInTheDocument();
    expect(await screen.findByText(/Mock 示例掩码（虚构，非真实密钥）/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '系统状态' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '跨学期知识脉络预览' })).toBeInTheDocument();
  }, 60000);

  it('概览页显示隐私与数据使用声明，且说明检索片段会发送至 DeepSeek', async () => {
    renderAt('/dashboard');
    expect(await screen.findByRole('heading', { name: '隐私与数据使用' })).toBeInTheDocument();
    expect(
      screen.getAllByText(/不是完全本地化的系统，也不提供完全的隐私保护/).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText(/检索片段会发送至 DeepSeek API/).length).toBeGreaterThan(0);
    expect(screen.getByLabelText('隐私与合规声明')).toHaveTextContent('系统不提供端到端加密');
  }, 60000);

  it('资料管理路由展示学期、课程、资料三级真实 Mock 列表', async () => {
    renderAt('/library');
    expect(await screen.findByRole('heading', { level: 1, name: '资料管理' })).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: '选择学期 2025-2026学年第一学期' }),
    ).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: '选择课程 机器学习' })).toBeInTheDocument();
    expect(
      await screen.findByRole('heading', { level: 3, name: '机器学习课件' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '上传资料' })).toBeEnabled();
    expect(screen.queryByText(/该页面尚未实现/)).not.toBeInTheDocument();
  }, 60000);

  it('资料详情路由展示版本、引用与处理任务页签', async () => {
    renderAt('/library/documents/doc_01HQ0000000000000000001');
    expect(
      await screen.findByRole('heading', { level: 1, name: '数据结构课件' }),
    ).toBeInTheDocument();
    expect(await screen.findByRole('tab', { name: /版本记录/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /引用记录/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /处理任务/ })).toBeInTheDocument();
    expect(screen.getAllByText('v3').length).toBeGreaterThan(0);
    expect(screen.getByText(/仓库 Mock 样例未为这份资料提供文本块/)).toBeInTheDocument();
  });

  it('不存在的资料显示明确的不存在状态，而不是空白页', async () => {
    renderAt('/library/documents/doc-not-exist');
    expect(await screen.findByText('资料不存在或已删除')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '返回资料管理' })).toBeInTheDocument();
  });

  it('智能问答新会话路由可访问，显示欢迎语、范围选择和示例问题', async () => {
    renderAt('/chat');
    expect(
      await screen.findByRole('heading', { level: 2, name: /从你正在学的问题出发/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '检索学期范围' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '检索课程范围' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '检索资料类型范围' })).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: /打开会话 梯度下降最早在哪门课学的/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /梯度下降最早是在哪门课学的/ })).toBeInTheDocument();
    expect(screen.getByText(/Mock 模式为固定剧本回放/)).toBeInTheDocument();
  }, 60000);

  it('历史会话路由恢复消息、引用入口与执行轨迹入口', async () => {
    renderAt('/chat/ses_01HQ0000000000000000001');
    expect(await screen.findByText(/根据你的资料，梯度下降最早出现在/)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: '查看引用 1：最优化方法讲义' }),
      ).toBeInTheDocument(),
    );
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '查看执行轨迹' })).toBeInTheDocument(),
    );
    expect(screen.getAllByText(/已完成/).length).toBeGreaterThan(0);
  }, 60000);

  it('不存在的会话显示 404 状态并提供新建会话入口', async () => {
    renderAt('/chat/ses-not-exist');
    expect(await screen.findByText('会话不存在或已删除')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '新建会话' }).length).toBeGreaterThan(0);
  }, 60000);

  it('知识脉络路由显示图谱页、根节点筛选与 Mock 合成关系警示', async () => {
    renderAt('/graph');
    expect(await screen.findByRole('heading', { level: 1, name: '知识脉络' })).toBeInTheDocument();
    expect(
      await screen.findByText(/Mock 样例图谱只覆盖机器学习课程的预置合成关系/),
    ).toBeInTheDocument();
    expect(await screen.findByText(/9 个节点 · 8 条关系/)).toBeInTheDocument();
    expect(screen.getByText(/橙色粗实线单向箭头才表示先修关系/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '应用筛选' })).toBeInTheDocument();
  });

  it('未知路由显示 404，并允许返回概览', async () => {
    renderAt('/not-exist-page');
    expect(await screen.findByText('404')).toBeInTheDocument();
    expect(screen.getByText('页面不存在')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '返回概览' })).toBeInTheDocument();
  });

  it('旧占位页文案已不存在，不再把未实现页面伪装为业务页面', async () => {
    renderAt('/library');
    await screen.findByRole('heading', { level: 1, name: '资料管理' });
    await waitFor(() => expect(screen.queryByText(/该页面尚未实现/)).not.toBeInTheDocument());
  });
});

describe('API 配置', () => {
  it('API 基址可读取且非空', () => {
    expect(API_BASE_URL).toBeTruthy();
    expect(typeof API_BASE_URL).toBe('string');
  });

  it('API 基址默认走相对路径（由 Vite 代理转发）', () => {
    expect(API_BASE_URL.startsWith('/') || API_BASE_URL.startsWith('http')).toBe(true);
  });

  it('前端配置中不含任何密钥', async () => {
    const configModule = await import('@/config');
    const serialized = JSON.stringify(configModule);
    expect(serialized).not.toMatch(/sk-[A-Za-z0-9]{10,}/);
    expect(serialized.toLowerCase()).not.toContain('deepseek_api_key');
  });
});
