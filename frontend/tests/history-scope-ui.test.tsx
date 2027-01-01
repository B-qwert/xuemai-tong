/** 阶段八 AI 工作区集成：筛选抽屉内主动启用、选择历史版本、发送、回显、历史引用与新会话清理。 */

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

async function getTopDialog(): Promise<HTMLElement> {
  let dialogs: HTMLElement[] = [];
  await waitFor(() => {
    dialogs = screen.getAllByRole('dialog');
    expect(dialogs.length).toBeGreaterThan(0);
  });
  return dialogs[dialogs.length - 1] as HTMLElement;
}

describe('阶段八 · 历史版本范围交互（演示模式）', () => {
  it('默认 current-only；启用后读取真实接口候选、空选禁发、选择后发送并展示回显与历史引用', async () => {
    const user = userEvent.setup();
    renderAppAt('/chat');
    await screen.findByRole('heading', { level: 2, name: /想问什么，就从这里开始/ });
    const scopeBar = screen.getByRole('region', { name: '查找范围' });
    expect(within(scopeBar).getByText('全部资料')).toBeInTheDocument();
    expect(within(scopeBar).queryByText('含旧版本')).not.toBeInTheDocument();

    await user.click(within(scopeBar).getByRole('button', { name: /筛\s*选/ }));
    const filterDrawer = await getTopDialog();
    expect(within(filterDrawer).getByText('筛选查找范围')).toBeInTheDocument();
    expect(within(filterDrawer).getByText('只查最新版本')).toBeInTheDocument();

    await user.click(within(filterDrawer).getByRole('button', { name: '选择版本范围' }));
    await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(2));
    const picker = await getTopDialog();
    expect(within(picker).getByText('当前只查找最新版本')).toBeInTheDocument();
    expect(within(picker).queryByRole('checkbox')).not.toBeInTheDocument();

    await user.click(within(picker).getByRole('switch', { name: '查找旧版本' }));
    const oldVersion = await within(picker).findByRole('checkbox', {
      name: /选择 数据结构课件 v1（历史版本）/,
    });
    const currentVersion = within(picker).getByRole('checkbox', {
      name: /选择 数据结构课件 v3（当前版本）/,
    });
    expect(oldVersion).toBeEnabled();
    expect(currentVersion).toBeEnabled();
    expect(within(picker).getByText('数据结构-第1版.pdf')).toBeInTheDocument();
    expect(within(picker).getByText('数据结构 · 2024-2025学年第一学期')).toBeInTheDocument();
    expect(within(picker).getAllByText(/就绪时间：/).length).toBeGreaterThanOrEqual(3);
    expect(
      within(picker).getByText(/默认只查找每份资料的最新版本。开启后，可以指定要查找的旧版本。/),
    ).toBeInTheDocument();
    expect(within(picker).getByText(/这里的版本来自演示数据/)).toBeInTheDocument();

    await user.click(within(picker).getByRole('button', { name: /完\s*成/ }));
    await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(1));
    expect(within(filterDrawer).getByText('请选择要查找的版本')).toBeInTheDocument();

    await user.click(within(filterDrawer).getByRole('button', { name: /完\s*成/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(
      screen.getByText('请先在「筛选」里选择至少一个版本，或关闭“查找旧版本”。'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled();
    await user.type(screen.getByRole('textbox', { name: '输入学习问题' }), '不会发送的问题{Enter}');
    expect(useChatStore.getState().messages).toEqual([]);
    expect(useChatStore.getState().streaming).toBe(false);

    await user.click(within(scopeBar).getByRole('button', { name: /筛\s*选/ }));
    const filterDrawerAgain = await getTopDialog();
    await user.click(within(filterDrawerAgain).getByRole('button', { name: '选择版本范围' }));
    await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(2));
    const pickerAgain = await getTopDialog();
    const oldVersionAgain = await within(pickerAgain).findByRole('checkbox', {
      name: /选择 数据结构课件 v1（历史版本）/,
    });
    await user.click(oldVersionAgain);
    expect(within(pickerAgain).getByText('将在所选的 1 个版本中查找。')).toBeInTheDocument();
    await user.click(within(pickerAgain).getByRole('button', { name: /完\s*成/ }));
    await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(1));
    expect(within(filterDrawerAgain).getByText('已选 1 个版本')).toBeInTheDocument();
    await user.click(within(filterDrawerAgain).getByRole('button', { name: /完\s*成/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(within(scopeBar).getByText('含旧版本')).toBeInTheDocument();
    expect(screen.getByText('将在所选旧版本中查找（已选 1 个版本）。')).toBeInTheDocument();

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
    expect(within(log).getByText(/不代表真实检索或模型生成/)).toBeInTheDocument();
    expect(useChatStore.getState().trace?.scope?.include_history).toBe(true);

    const panel = screen.getByRole('complementary', { name: '回答出处' });
    await waitFor(
      () => {
        expect(panel).toHaveTextContent('内容尚未核验');
        expect(panel).toHaveTextContent('原文暂不可用');
        expect(panel).toHaveTextContent('这次查找的是旧版本资料，因此不展示当前的知识关系图。');
      },
      { timeout: 5000 },
    );
    expect(
      within(panel).queryByRole('link', { name: /查看相关知识点|浏览知识脉络/ }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '新建会话' }));
    await waitFor(() =>
      expect(within(scopeBar).queryByText('含旧版本')).not.toBeInTheDocument(),
    );
    expect(within(scopeBar).getByText('全部资料')).toBeInTheDocument();
    expect(useChatStore.getState().confirmedHistoryScope).toBeNull();
    expect(useChatStore.getState().messages).toEqual([]);
    expect(useChatStore.getState().streaming).toBe(false);
  }, 60_000);
});
