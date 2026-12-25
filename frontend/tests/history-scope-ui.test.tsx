/** 阶段八 AI 工作区集成：主动启用、选择历史版本、发送、回显、历史引用与新会话清理。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';

import { AppRoutes } from '@/App';
import { useChatStore } from '@/stores/chatStore';

function renderAppAt(path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

describe('阶段八 · 历史版本范围交互（临时 Mock）', () => {
  it('默认 current-only；启用后读取真实接口候选、空选禁发、选择后发送并展示回显与历史引用', async () => {
    const user = userEvent.setup();
    renderAppAt('/chat');
    await screen.findByRole('heading', { level: 2, name: /从你正在学的问题出发/ });
    expect(screen.getByText('仅当前版本 · 不发送历史字段')).toBeInTheDocument();
    expect(screen.queryByText(/显式历史范围/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '选择版本范围' }));
    let drawer = await screen.findByRole('dialog', {}, { timeout: 5000 });
    expect(within(drawer).getByText('当前请求范围：默认仅当前版本')).toBeInTheDocument();
    expect(within(drawer).queryByRole('checkbox')).not.toBeInTheDocument();

    await user.click(within(drawer).getByRole('switch', { name: '启用历史版本范围' }));
    const oldVersion = await within(drawer).findByRole('checkbox', {
      name: /选择 数据结构课件 v1（历史版本）/,
    });
    const currentVersion = within(drawer).getByRole('checkbox', {
      name: /选择 数据结构课件 v3（当前版本）/,
    });
    expect(oldVersion).toBeEnabled();
    expect(currentVersion).toBeEnabled();
    expect(within(drawer).getByText('数据结构-第1版.pdf')).toBeInTheDocument();
    expect(
      within(drawer).getByText('课程：数据结构 · 学期：2024-2025学年第一学期'),
    ).toBeInTheDocument();
    expect(within(drawer).getAllByText(/就绪时间：/).length).toBeGreaterThanOrEqual(3);
    expect(within(drawer).getByText(/不会自动加入所有历史版本/)).toBeInTheDocument();
    expect(within(drawer).getByText(/临时 Mock：仅验证范围字段与回显/)).toBeInTheDocument();

    await user.click(within(drawer).getByRole('button', { name: /完\s*成/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.getByText('尚未选择版本 · 禁止发送')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled();
    await user.type(screen.getByRole('textbox', { name: '输入学习问题' }), '不会发送的问题{Enter}');
    expect(useChatStore.getState().messages).toEqual([]);
    expect(useChatStore.getState().streaming).toBe(false);

    await user.click(screen.getByRole('button', { name: '选择版本范围' }));
    drawer = await screen.findByRole('dialog', {}, { timeout: 5000 });
    const oldVersionAgain = await within(drawer).findByRole('checkbox', {
      name: /选择 数据结构课件 v1（历史版本）/,
    });
    await user.click(oldVersionAgain);
    await user.click(within(drawer).getByRole('button', { name: /完\s*成/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.getByText('已选 1 个版本：', { exact: false })).toBeInTheDocument();
    expect(screen.getByText(/数据结构课件 v1/)).toBeInTheDocument();

    const question = '请解释这个历史版本的范围';
    const input = screen.getByRole('textbox', { name: '输入学习问题' });
    await user.clear(input);
    await user.type(input, `${question}{Enter}`);
    const log = await screen.findByRole('log', { name: '对话消息' });
    await waitFor(() => expect(useChatStore.getState().streaming).toBe(false), {
      timeout: 8000,
    });
    expect(useChatStore.getState().streamStatus).toBe('completed');
    expect(useChatStore.getState().streamError).toBeNull();
    expect(await within(log).findByText(/临时 Mock 历史范围回显/)).toBeInTheDocument();
    await waitFor(
      () => expect(screen.queryByRole('button', { name: '停止生成' })).not.toBeInTheDocument(),
      { timeout: 8000 },
    );
    expect(within(log).getAllByText('请求范围').length).toBeGreaterThan(0);
    expect(within(log).getAllByText('终态执行').length).toBeGreaterThan(0);
    expect(within(log).getAllByText('实际命中').length).toBeGreaterThan(0);
    expect(within(log).getAllByText('最终引用').length).toBeGreaterThan(0);
    expect(
      within(log).getByText(/显式版本范围（1 个版本）：数据结构课件 v1（与请求一致）/),
    ).toBeInTheDocument();
    expect(within(log).getByText(/1 个：数据结构课件 v1/)).toBeInTheDocument();
    expect(within(log).getByText(/回答正文中提到的版本只是模型表述/)).toBeInTheDocument();
    expect(within(log).getByText(/不代表真实检索或模型生成/)).toBeInTheDocument();
    expect(useChatStore.getState().trace?.scope?.include_history).toBe(true);

    const panel = screen.getByRole('complementary', { name: '引用与知识脉络' });
    await waitFor(
      () => {
        expect(panel).toHaveTextContent('历史版本');
        expect(panel).toHaveTextContent('来源文件不可用');
        expect(panel).toHaveTextContent('引用合法');
        expect(panel).toHaveTextContent('语义未核验');
        expect(panel).toHaveTextContent('历史范围：图谱关系不可用（scoped_retrieval_only）');
      },
      { timeout: 5000 },
    );
    expect(
      within(panel).queryByRole('link', { name: /打开图谱查看高亮|浏览知识脉络/ }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '新建会话' }));
    expect(await screen.findByText('仅当前版本 · 不发送历史字段')).toBeInTheDocument();
    expect(useChatStore.getState().confirmedHistoryScope).toBeNull();
    expect(useChatStore.getState().messages).toEqual([]);
    expect(useChatStore.getState().streaming).toBe(false);
  }, 60_000);
});
