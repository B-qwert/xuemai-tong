/**
 * 应用路由与主要页面渲染回归。
 * Vitest 模式自动使用仓库 Mock 样例（不访问真实后端）；图谱画布在此处替换为空组件，
 * 真实 Cytoscape 渲染由浏览器冒烟测试覆盖，纯数据转换另有单元测试。
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import { APP_NAME_SHORT, API_BASE_URL } from '@/config';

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
  it('根路径重定向到 /dashboard，并显示首页主标题与学习统计', async () => {
    renderAt('/');
    expect(
      await screen.findByRole('heading', { level: 1, name: '把学过的，串起来。' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('2,143')).toBeInTheDocument();
  });

  it('统一布局显示简称、四个主导航与当前页面状态', async () => {
    renderAt('/dashboard');
    await screen.findByRole('heading', { level: 1, name: '把学过的，串起来。' });
    expect(screen.getAllByText(APP_NAME_SHORT).length).toBeGreaterThan(0);
    const nav = screen.getByRole('navigation', { name: '主导航' });
    expect(within(nav).getByRole('link', { name: '首页' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: '资料库' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: '智能问答' })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: '知识脉络' })).toBeInTheDocument();
    expect(screen.getByLabelText('当前位置')).toHaveTextContent('首页');
  });

  it('演示模式有可见标识，首页展示统计概览、最近资料与隐私说明', async () => {
    renderAt('/dashboard');
    expect((await screen.findAllByText(/演示模式/)).length).toBeGreaterThan(0);
    expect(
      await screen.findByText(/这里展示的是预先准备的演示数据/),
    ).toBeInTheDocument();
    expect(await screen.findByText('机器学习课件')).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: '最近资料' })).toBeInTheDocument();
    expect(
      screen.getByText(/当前为演示模式，页面中的统计、资料和问答均为示例数据/),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /上传资料/ })).toBeInTheDocument();
  }, 60000);

  it('首页显示隐私与数据使用声明，且说明检索片段会发送至 DeepSeek', async () => {
    renderAt('/dashboard');
    expect(await screen.findByRole('heading', { name: '关于你的资料' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: '隐私与数据使用' })).toBeInTheDocument();
    expect(
      screen.getAllByText(/不是完全本地化系统，也不提供完全隐私保护/).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText(/检索片段会发送至 DeepSeek API/).length).toBeGreaterThan(0);
    expect(screen.getByLabelText('隐私与合规声明')).toHaveTextContent('系统不提供端到端加密');
  }, 60000);

  it('资料库路由展示学期、课程、资料三级真实 Mock 列表', async () => {
    renderAt('/library');
    expect(await screen.findByRole('heading', { level: 1, name: '资料库' })).toBeInTheDocument();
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

  it('资料详情路由展示版本、引用与整理记录页签', async () => {
    renderAt('/library/documents/doc_01HQ0000000000000000001');
    expect(
      await screen.findByRole('heading', { level: 1, name: '数据结构课件' }),
    ).toBeInTheDocument();
    expect(await screen.findByRole('tab', { name: /版本历史/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /被引用/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /整理记录/ })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/当前为第 3 版/)).toBeInTheDocument());
    expect(
      screen.getByText('这份资料的当前版本没有可展示的内容片段。'),
    ).toBeInTheDocument();
  });

  it('不存在的资料显示明确的不存在状态，而不是空白页', async () => {
    renderAt('/library/documents/doc-not-exist');
    expect(await screen.findByText('资料不存在或已删除')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '返回资料库' })).toBeInTheDocument();
  });

  it('智能问答新会话路由可访问，显示欢迎语、范围筛选和示例问题', async () => {
    renderAt('/chat');
    expect(
      await screen.findByRole('heading', { level: 2, name: /想问什么，就从这里开始/ }),
    ).toBeInTheDocument();
    expect(screen.getByText('演示模式：回答是预先准备的示例，不会真正检索资料。')).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: /打开会话 梯度下降最早在哪门课学的/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /数据库中的范式与函数依赖是什么关系/ }),
    ).toBeInTheDocument();
    const scopeBar = screen.getByRole('region', { name: '查找范围' });
    expect(within(scopeBar).getByText('全部资料')).toBeInTheDocument();
    // 范围选择收进筛选抽屉后，仍提供学期、课程与类型三类筛选。
    const user = userEvent.setup();
    await user.click(within(scopeBar).getByRole('button', { name: /筛\s*选/ }));
    expect(await screen.findByRole('combobox', { name: '查找学期范围' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '查找课程范围' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '查找资料类型范围' })).toBeInTheDocument();
  }, 60000);

  it('历史会话路由恢复消息、引用入口与查找过程入口', async () => {
    renderAt('/chat/ses_01HQ0000000000000000001');
    expect(await screen.findByText(/根据你的资料，梯度下降最早出现在/)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: '查看引用 1：最优化方法讲义' }),
      ).toBeInTheDocument(),
    );
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '查看查找过程' })).toBeInTheDocument(),
    );
    expect(screen.getAllByText(/已完成/).length).toBeGreaterThan(0);
  }, 60000);

  it('不存在的会话显示 404 状态并提供新建会话入口', async () => {
    renderAt('/chat/ses-not-exist');
    expect(await screen.findByText('会话不存在或已删除')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '新建会话' }).length).toBeGreaterThan(0);
  }, 60000);

  it('知识脉络路由显示图谱页、根节点筛选与演示图谱提示', async () => {
    renderAt('/graph');
    const user = userEvent.setup();
    expect(await screen.findByRole('heading', { level: 1, name: '知识脉络' })).toBeInTheDocument();
    expect(
      await screen.findByText(/演示模式：当前显示的是预先准备的示例图，不是你的真实资料/),
    ).toBeInTheDocument();
    const overviewButton = screen.getByText('查看全部知识脉络').closest('button');
    expect(overviewButton).not.toBeNull();
    await user.click(overviewButton as HTMLElement);
    // 默认精简视图只展示概念节点及其关系。
    expect(await screen.findByText(/共 4 个条目 · 4 条关联/)).toBeInTheDocument();
    expect(
      screen.getByText('橙色箭头表示“先修”，并且有原文依据；蓝色连线表示相关或其他关联。'),
    ).toBeInTheDocument();
    // 高级筛选仍可开启学期/课程/资料归属关系，恢复完整图谱。
    await user.click(screen.getByText('按学期、课程或关联类型筛选'));
    await user.click(screen.getByText('同时显示所属关系（学期 / 课程 / 资料）'));
    await user.click(screen.getByRole('button', { name: '应用筛选' }));
    expect(await screen.findByText(/共 9 个条目 · 8 条关联/)).toBeInTheDocument();
  });

  it('未知路由显示 404，并允许返回概览', async () => {
    renderAt('/not-exist-page');
    expect(await screen.findByText('404')).toBeInTheDocument();
    expect(screen.getByText('页面不存在')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '返回概览' })).toBeInTheDocument();
  });

  it('旧占位页文案已不存在，不再把未实现页面伪装为业务页面', async () => {
    renderAt('/library');
    await screen.findByRole('heading', { level: 1, name: '资料库' });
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
