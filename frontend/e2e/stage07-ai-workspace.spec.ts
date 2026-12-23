/**
 * 阶段七 · AI 工作空间 Mock 验收（VITE_USE_MOCK=true，dist-mock + 系统 Edge）。
 * 这里验证的是真实浏览器中的前端交互与明确标记的 Mock 事件，不是真实 AI 后端联调。
 */

import { expect, test, type Page } from '@playwright/test';

import {
  acknowledgePrivacyIfNeeded,
  expectNoHorizontalOverflow,
  expectNoPageErrors,
  saveStage07Screenshot,
} from './helpers';

async function chooseOption(
  page: Page,
  comboboxName: string,
  optionPattern: RegExp,
): Promise<void> {
  const combobox = page.getByRole('combobox', { name: comboboxName, exact: true });
  // Ant Design 的选中项文字会拦截 input 点击；用键盘打开下拉层，避免依赖滚动位置。
  await combobox.focus();
  await combobox.press('Enter');
  await expect(
    page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)').last(),
  ).toBeVisible();
  await page
    .locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
    .filter({ hasText: optionPattern })
    .first()
    .click();
}

async function sendQuestion(page: Page, question: string): Promise<void> {
  const input = page.getByRole('textbox', { name: '输入学习问题' });
  await input.fill(question);
  await page.getByRole('button', { name: '发送' }).click();
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 15_000 });
}

test.describe('阶段七 · AI 知识工作空间（Mock 构建）', () => {
  test('范围筛选、流式回答、公开计划、引用卡片与抽屉、刷新恢复及双分辨率', async ({ page }) => {
    test.setTimeout(120_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);

    await chooseOption(page, '检索资料类型范围', /^笔记$/);
    await page.keyboard.press('Escape');
    await expect(
      page.locator('.ant-select-selection-item').filter({ hasText: '笔记' }),
    ).toHaveCount(1);
    await expect(page.getByText(/后续提问只检索所选范围/)).toBeAttached();

    await page.getByRole('button', { name: '梯度下降最早是在哪门课学的？', exact: true }).click();
    await page.getByRole('button', { name: '发送' }).click();
    await expect(page.getByRole('button', { name: '停止生成' })).toBeVisible();
    const log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('这次侧重学习率的工程选择策略', { timeout: 15_000 });
    await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 15_000 });

    const rightPanel = page.locator('aside[aria-label="引用与知识脉络"]');
    await expect(rightPanel.getByText('引用合法', { exact: true }).first()).toBeVisible({
      timeout: 8000,
    });
    await expect(rightPanel.getByText('来源文件可访问', { exact: true }).first()).toBeVisible();
    await expect(rightPanel.getByText('语义未核验', { exact: true }).first()).toBeVisible();

    await page.waitForTimeout(250);
    await expectNoHorizontalOverflow(page);
    await saveStage07Screenshot(page, 'stage07-ai-workspace-1366x768');

    // 1366 截图先展示完整可读回答；展开轨迹后改在 1920 截图记录公开计划。
    await page.getByRole('button', { name: /^执行轨迹/ }).click();
    await expect(page.getByText('公开执行计划', { exact: true })).toBeVisible();
    await expect(page.getByText('脉络结果数量：10').first()).toBeVisible();
    await expect(page.getByText(/doc_types=note/).first()).toBeVisible();
    await expect(
      page.getByText('不展示模型隐藏推理、完整提示词或完整上下文').first(),
    ).toBeVisible();
    await page.setViewportSize({ width: 1920, height: 1080 });
    await expectNoHorizontalOverflow(page);
    await page.waitForTimeout(250);
    await saveStage07Screenshot(page, 'stage07-ai-workspace-1920x1080');
    await page.setViewportSize({ width: 1366, height: 768 });

    await log.getByRole('button', { name: '查看引用 1：最优化方法讲义' }).click();
    const citationDrawer = page.locator('.ant-drawer-content');
    await expect(citationDrawer.getByText('引用来源', { exact: true })).toBeVisible();
    await expect(citationDrawer.getByText('PDF 第 18 页', { exact: true })).toBeVisible();
    await expect(citationDrawer.getByText('引用合法（来源仍可用）')).toBeVisible();
    await expect(citationDrawer.getByText('来源文件可访问', { exact: true })).toBeVisible();
    await expect(citationDrawer.getByText('语义支持：语义未核验')).toBeVisible();
    await expect(citationDrawer.getByText(/梯度下降法是最基础的一阶迭代优化方法/)).toBeVisible();
    await page.waitForTimeout(400);
    await saveStage07Screenshot(page, 'stage07-citation-trust-1366x768');

    await citationDrawer
      .getByRole('button', { name: '打开 PDF.js 演示样张（非引用原文）' })
      .click();
    await expect(citationDrawer.locator('canvas')).toBeVisible({ timeout: 15_000 });
    await expect(citationDrawer.getByText(/内置 PDF.js 演示样张 · 非引用原文/)).toBeVisible();
    await citationDrawer.getByRole('button', { name: /Close|关闭/ }).click();
    await expect(citationDrawer).toBeHidden();

    // Mock 会话只在当前标签页 sessionStorage 恢复；这不是真实后端落库。
    await expect(page).toHaveURL(/\/chat\/ses_/);
    await page.reload();
    await acknowledgePrivacyIfNeeded(page);
    await expect(page.getByRole('log', { name: '对话消息' })).toContainText(
      '这次侧重学习率的工程选择策略',
      { timeout: 15_000 },
    );
    await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden();
    await expect(rightPanel.getByText('引用合法', { exact: true }).first()).toBeVisible({
      timeout: 8000,
    });
    await expect(page.getByText(/Mock 模拟模式/).first()).toBeVisible();
    await expectNoPageErrors(pageErrors);
  });

  test('混合引用：正文警告、安全降级、右侧卡片核对与失效引用抽屉快照', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);
    await sendQuestion(page, '请演示历史引用失效');
    const log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('已经失效的操作系统实验指导');
    await expect(log.getByText('安全降级', { exact: true })).toBeVisible();
    await expect(log.getByText(/citation_status=mixed/)).toBeVisible();
    await expect(log.getByRole('button', { name: '查看引用 2：操作系统实验指导' })).toBeVisible();

    const rightPanel = page.locator('aside[aria-label="引用与知识脉络"]');
    await expect(rightPanel.getByText('引用校验警告')).toBeVisible();
    await expect(rightPanel.getByText(/citation_status=mixed/)).toBeVisible();
    const invalidCard = rightPanel.getByRole('button', {
      name: '打开引用 2：操作系统实验指导',
    });
    await expect(invalidCard).toContainText('引用失效', { timeout: 8000 });
    await expect(invalidCard).toContainText('来源文件不可用');
    await expect(invalidCard).toContainText('语义未核验');
    await page.waitForTimeout(200);
    await expectNoHorizontalOverflow(page);
    await saveStage07Screenshot(page, 'stage07-mixed-citation-1366x768');

    await invalidCard.click();
    const drawer = page.locator('.ant-drawer-content');
    await expect(drawer.getByText('引用已失效', { exact: true })).toBeVisible();
    await expect(drawer.getByText('引用已失效（仅保留快照）')).toBeVisible();
    await expect(drawer.getByText('来源文件不可用')).toBeVisible();
    await expect(drawer.getByText('语义支持：语义未核验')).toBeVisible();
    await expect(drawer.getByText(/时间片轮转调度中/)).toBeVisible();
    await expect(drawer.getByRole('button', { name: /打开 PDF\.js 演示样张/ })).toHaveCount(0);
    await page.waitForTimeout(400);
    await saveStage07Screenshot(page, 'stage07-invalid-citation-drawer-1366x768');
    await expectNoPageErrors(pageErrors);
  });

  test('无充分资料降级与本地停止生成：零证据、安全降级与取消语义区分', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);
    await sendQuestion(page, '请演示无充分资料');
    let log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('没有找到足够证据回答这个问题');
    await expect(log.getByText('安全降级', { exact: true })).toBeVisible();
    await expect(page.getByText('回答已安全降级', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: /^执行轨迹/ }).click();
    await expect(page.getByText('公开执行计划', { exact: true })).toBeVisible();
    await expect(page.getByText('检索命中数量：0').first()).toBeVisible();
    await expect(page.getByText('返回 0 条').first()).toBeVisible();
    await page.waitForTimeout(200);
    await saveStage07Screenshot(page, 'stage07-no-evidence-degraded-1366x768');

    await page.getByRole('button', { name: '新建会话' }).click();
    await expect(
      page.getByRole('heading', { level: 2, name: /从你正在学的问题出发/ }),
    ).toBeVisible();
    await page.getByRole('button', { name: '梯度下降最早是在哪门课学的？', exact: true }).click();
    await page.getByRole('button', { name: '发送' }).click();
    log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('根据你的资料', { timeout: 8000 });
    await page.getByRole('button', { name: '停止生成' }).click();
    await expect(page.getByText('已停止生成', { exact: true }).first()).toBeVisible();
    await expect(
      page.getByText(/停止操作只终止本地接收，不代表后端已停止生成或撤销已保存的消息/).first(),
    ).toBeVisible();
    await expect(log).toContainText('根据你的资料');
    await expect(log.getByText('未完成', { exact: true }).first()).toBeVisible();
    await expect(log.getByRole('button', { name: '查看引用 1：最优化方法讲义' })).toBeVisible();
    await expect(
      page
        .locator('aside[aria-label="引用与知识脉络"]')
        .getByRole('button', { name: '打开引用 1：最优化方法讲义' }),
    ).toBeVisible({ timeout: 5000 });
    await expect(page.getByText('回答生成失败')).toHaveCount(0);
    await page.waitForTimeout(200);
    await expectNoHorizontalOverflow(page);
    await saveStage07Screenshot(page, 'stage07-cancelled-stream-1366x768');
    await expectNoPageErrors(pageErrors);
  });

  test('图谱全局概览、概念搜索、课程/学期范围、空图谱、完整证据与跨学期时间线', async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/graph');
    const canvas = page.locator('[role="img"][aria-label^="知识脉络图谱"] canvas').first();
    await canvas.waitFor({ state: 'visible' });
    await expect(page.getByText(/9 个节点 · 8 条关系 · 范围：全局概览/)).toBeVisible();
    await expect(page.getByRole('combobox', { name: '根节点', exact: true })).toHaveCount(0);
    await expect(page.getByText(/Mock 样例图谱只覆盖机器学习课程/)).toBeVisible();

    const conceptSearch = page.getByLabel('搜索当前图谱概念');
    await conceptSearch.fill('梯度下降');
    await page.getByRole('button', { name: /梯度下降.*定位节点/ }).click();
    const detailPanel = page.getByRole('complementary', { name: '节点与关系详情' });
    await expect(detailPanel.getByText('概念类别')).toBeVisible();
    await expect(detailPanel.getByText('一种一阶迭代优化算法')).toBeVisible();
    await page.waitForTimeout(300);
    await expectNoHorizontalOverflow(page);
    await saveStage07Screenshot(page, 'stage07-graph-overview-1366x768', true);
    await page.setViewportSize({ width: 1920, height: 1080 });
    await expectNoHorizontalOverflow(page);
    await page.waitForTimeout(250);
    await saveStage07Screenshot(page, 'stage07-graph-overview-1920x1080', true);
    await page.setViewportSize({ width: 1366, height: 768 });

    // 课程范围：通过 OpenAPI 的 root_type=course + 完整 root_id 展开。
    await chooseOption(page, '根节点类型', /^课程$/);
    await chooseOption(page, '根节点', /机器学习 ·/);
    await page.getByRole('button', { name: '应用筛选' }).click();
    await expect(page.getByText(/范围：机器学习 · 2025-2026学年第一学期/)).toBeVisible();
    await expect(page.getByText(/9 个节点 · 8 条关系/)).toBeVisible();

    // 学期范围：该 Mock 样例没有对应子图，必须真实空状态而不是补造学期节点。
    await chooseOption(page, '根节点类型', /^学期$/);
    await chooseOption(page, '根节点', /^2025-2026学年第一学期$/);
    await page.getByRole('button', { name: '应用筛选' }).click();
    await expect(page.getByText('该范围暂无知识脉络')).toBeVisible();
    await expect(page.getByText(/Mock 样例只包含机器学习课程范围内的示例图谱/)).toBeVisible();

    await page.getByRole('button', { name: '查看全局概览' }).click();
    await canvas.waitFor({ state: 'visible' });
    await expect(page.getByText(/9 个节点 · 8 条关系 · 范围：全局概览/)).toBeVisible();

    await page.getByLabel('搜索当前图谱概念').fill('梯度下降');
    await page.getByRole('button', { name: /梯度下降.*定位节点/ }).click();
    await detailPanel.getByRole('button', { name: '查看跨学期时间线（含关联资料）' }).click();
    const drawer = page.locator('.ant-drawer-content');
    await expect(drawer.getByText('跨学期时间线 · 梯度下降', { exact: true })).toBeVisible();
    await expect(drawer.getByText('当前查询概念：')).toBeVisible();
    await expect(drawer.getByText('当前查询范围内最早证据')).toBeVisible();
    await expect(drawer.getByText(/“最早出现”仅指/)).toBeVisible();
    await expect(drawer.getByText(/后端报告共/)).toBeVisible();
    await expect(drawer.getByText(/当前时间线响应列出/)).toBeVisible();
    await expect(drawer.getByText(/只表示概念在不同学期、课程与资料中的/)).toBeVisible();
    await expect(drawer.getByRole('heading', { level: 4 })).toHaveText([
      '2024-2025学年第一学期',
      '2025-2026学年第一学期',
    ]);
    await page.waitForTimeout(400);
    await saveStage07Screenshot(page, 'stage07-graph-timeline-1366x768');
    await drawer.getByRole('button', { name: /Close|关闭/ }).click();
    await expect(drawer).toBeHidden();

    const textGraph = page.locator('details').filter({ hasText: '文字版图谱' });
    await textGraph.locator('summary').click();
    await expect(
      textGraph.getByRole('button', { name: /^梯度下降\s*→\s*最优化方法讲义\s*出现于/ }),
    ).toBeVisible();
    await expect(
      textGraph.getByRole('button', { name: /^梯度下降\s*—\s*学习率\s*普通相关（无向）/ }),
    ).toBeVisible();
    await textGraph
      .getByRole('button', { name: /^梯度下降\s*→\s*反向传播\s*先修（有向）/ })
      .click();
    await expect(detailPanel.getByText('有方向的先修关系')).toBeVisible();
    await expect(detailPanel.getByText('证据块 ID（完整）：')).toBeVisible();
    await expect(detailPanel).toContainText('b2c3d4e5-0000-4000-8000-000000000031_00031_child');
    await expect(
      detailPanel.getByText(/在理解反向传播之前，需要先掌握梯度下降的基本原理与链式法则/),
    ).toBeVisible();
    await page.evaluate(() => window.scrollTo({ top: 0 }));
    await page.waitForTimeout(200);
    await saveStage07Screenshot(page, 'stage07-graph-edge-evidence-1366x768', true);
    await expectNoHorizontalOverflow(page);
    await expectNoPageErrors(pageErrors);
  });
});
