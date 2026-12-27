/**
 * 阶段八 · 历史版本范围 Mock 验收（VITE_USE_MOCK=true，dist-mock + Edge）。
 * 范围候选、SSE 回显与历史引用仅验证前端交互和临时 Mock；不是真实后端联调。
 */

import { expect, test, type Page } from '@playwright/test';

import {
  acknowledgePrivacyIfNeeded,
  expectNoHorizontalOverflow,
  expectNoPageErrors,
  saveStage08Round02Screenshot,
} from './helpers';

async function chooseOption(
  page: Page,
  comboboxName: string,
  optionPattern: RegExp,
): Promise<void> {
  const combobox = page.getByRole('combobox', { name: comboboxName, exact: true });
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

function scopeDrawer(page: Page) {
  return page.locator('.ant-drawer-content').filter({ hasText: '启用历史版本范围' }).last();
}

async function finishScopeDrawer(page: Page): Promise<void> {
  const drawer = scopeDrawer(page);
  await drawer.getByRole('button', { name: /^完\s*成$/ }).click();
  await expect(drawer).toBeHidden();
}

test.describe('阶段八 · 历史版本范围（Mock 构建）', () => {
  test('1366/1920 布局：默认 current-only、真实接口候选、空选禁发、显式回显、历史引用与刷新恢复', async ({
    page,
  }) => {
    test.setTimeout(180_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);

    const scopeRegion = page.getByRole('region', { name: '检索范围' });
    await expect(scopeRegion.getByText('仅当前版本 · 不发送历史字段')).toBeVisible();
    await expect(scopeRegion.getByText('显式历史范围', { exact: true })).toHaveCount(0);

    await scopeRegion.getByRole('button', { name: '选择版本范围' }).click();
    let drawer = scopeDrawer(page);
    await expect(drawer).toBeVisible();
    await expect(drawer.getByText('当前请求范围：默认仅当前版本')).toBeVisible();
    await expect(drawer.getByRole('checkbox')).toHaveCount(0);

    await drawer.getByRole('switch', { name: '启用历史版本范围' }).click();
    const oldV1 = drawer.getByRole('checkbox', {
      name: '选择 数据结构课件 v1（历史版本）',
    });
    await expect(oldV1).toBeVisible();
    await expect(
      drawer.getByRole('checkbox', { name: '选择 数据结构课件 v3（当前版本）' }),
    ).toBeEnabled();
    await expect(
      drawer.getByRole('checkbox', { name: '选择 数据结构课件 v2（历史版本）' }),
    ).toBeEnabled();
    await expect(
      drawer.getByRole('checkbox', { name: '选择 机器学习论文综述 v1（当前版本）' }),
    ).toBeDisabled();
    const structureGroup = drawer.getByRole('region', { name: '数据结构课件 的版本' });
    await expect(structureGroup.getByText('数据结构-第1版.pdf')).toBeVisible();
    await expect(
      structureGroup.getByText('课程：数据结构 · 学期：2024-2025学年第一学期'),
    ).toBeVisible();
    await expect(structureGroup.getByText(/就绪时间：/)).toHaveCount(3);
    await expect(structureGroup.getByText('当前版本', { exact: true })).toBeVisible();
    await expect(structureGroup.getByText('历史版本', { exact: true })).toHaveCount(2);
    await expect(drawer.getByText(/临时 Mock：仅验证范围字段与回显/)).toBeVisible();
    await expect(drawer.getByText(/不会自动加入所有历史版本/)).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await saveStage08Round02Screenshot(page, 'stage08-version-scope-drawer-1366x768');

    await finishScopeDrawer(page);
    await expect(scopeRegion.getByText('尚未选择版本 · 禁止发送')).toBeVisible();
    const sendButton = page.getByRole('button', { name: '发送' });
    await expect(sendButton).toBeDisabled();
    const input = page.getByRole('textbox', { name: '输入学习问题' });
    await input.fill('空选择不会发送');
    await input.press('Enter');
    await page.waitForTimeout(150);
    await expect(page.getByRole('log', { name: '对话消息' })).toHaveCount(0);
    await saveStage08Round02Screenshot(page, 'stage08-empty-history-blocked-1366x768');

    await scopeRegion.getByRole('button', { name: '选择版本范围' }).click();
    drawer = scopeDrawer(page);
    await drawer.getByRole('checkbox', { name: '选择 数据结构课件 v1（历史版本）' }).check();
    await drawer.getByRole('checkbox', { name: '选择 数据结构课件 v3（当前版本）' }).check();
    await finishScopeDrawer(page);
    await expect(
      scopeRegion.getByText('已选 2 个版本：数据结构课件 v1、数据结构课件 v3', { exact: true }),
    ).toBeVisible();

    const question = '请比较我选中的版本范围';
    await input.fill(question);
    await sendButton.click();
    const log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('【临时 Mock 历史范围回显】', { timeout: 15_000 });
    await expect(log).toContainText('数据结构课件 v1（历史版本）');
    await expect(log).toContainText('数据结构课件 v3（当前版本）');
    await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden();
    await expect(log.getByText('请求范围', { exact: true }).first()).toBeVisible();
    await expect(log.getByText('终态执行', { exact: true }).first()).toBeVisible();
    await expect(log.getByText('实际命中', { exact: true }).first()).toBeVisible();
    await expect(log.getByText('最终引用', { exact: true }).first()).toBeVisible();
    await expect(
      log.getByText(/显式版本范围（2 个版本）：数据结构课件 v1、数据结构课件 v3（与请求一致）/),
    ).toBeVisible();
    await expect(log.getByText(/2 个：数据结构课件 v1、数据结构课件 v3/)).toBeVisible();
    await expect(log.getByText(/回答正文中提到的版本只是模型表述/)).toBeVisible();

    const rightPanel = page.locator('aside[aria-label="引用与知识脉络"]');
    await expect(
      rightPanel.getByText('历史范围：图谱关系不可用（scoped_retrieval_only）'),
    ).toBeVisible();
    await expect(rightPanel.getByText(/不使用当前版本图谱关系替代历史关系/)).toBeVisible();
    await expect(rightPanel.getByText('历史版本', { exact: true })).toBeVisible({
      timeout: 8000,
    });
    await expect(rightPanel.getByText('引用合法', { exact: true })).toBeVisible();
    await expect(rightPanel.getByText('来源文件不可用', { exact: true })).toBeVisible();
    await expect(rightPanel.getByText('语义未核验', { exact: true })).toBeVisible();
    await page.waitForTimeout(250);
    await expectNoHorizontalOverflow(page);
    await saveStage08Round02Screenshot(page, 'stage08-history-answer-1366x768');
    // 在 1366 宽度下额外保留从用户问题到终态范围的顶部视角，避免自动滚到底部只露出后几行。
    await log.evaluate((element) => {
      element.scrollTop = 0;
    });
    await page.waitForTimeout(180);
    await expectNoHorizontalOverflow(page);
    await saveStage08Round02Screenshot(page, 'stage08-history-scope-summary-1366x768');

    await page.setViewportSize({ width: 1920, height: 1080 });
    await expectNoHorizontalOverflow(page);
    const traceToggle = page.getByRole('button', { name: /^执行轨迹/ });
    await expect(traceToggle).toHaveAttribute('aria-expanded', 'false');
    await traceToggle.click();
    await expect(traceToggle).toHaveAttribute('aria-expanded', 'true');
    await expect(page.getByText('公开执行计划', { exact: true })).toBeVisible();
    await expect(page.getByText('历史范围能力限制：scoped_retrieval_only')).toBeVisible();
    await expect(page.getByText('AgentRun 执行范围记录', { exact: true })).toBeVisible();
    await expect(page.getByText(/实际命中版本：2 个：/)).toBeVisible();
    await expect(page.getByText(/include_history=true/).first()).toBeVisible();
    await expect(
      page.getByText(/version_ids=ver_01HQ0000000000000000001\/ver_01HQ0000000000000000003/),
    ).toBeVisible();
    await page.waitForTimeout(300);
    await saveStage08Round02Screenshot(page, 'stage08-history-scope-trace-1920x1080');
    await page.setViewportSize({ width: 1366, height: 768 });

    await rightPanel.getByRole('button', { name: '打开引用 1：数据结构课件' }).click();
    const citationDrawer = page
      .locator('.ant-drawer-content')
      .filter({ hasText: '引用来源' })
      .last();
    await expect(citationDrawer).toBeVisible();
    await expect(citationDrawer.getByText('来源文件当前不可用')).toBeVisible();
    await expect(citationDrawer.getByText('历史版本', { exact: true }).first()).toBeVisible();
    await expect(citationDrawer.getByText('引用合法（来源仍可用）')).toBeVisible();
    await expect(citationDrawer.getByText('来源文件不可用', { exact: true }).first()).toBeVisible();
    await expect(citationDrawer.getByText('语义支持：语义未核验')).toBeVisible();
    await expect(citationDrawer.getByText('Mock 历史范围演示（非真实定位）')).toBeVisible();
    await expect(citationDrawer.getByRole('button', { name: /打开 PDF\.js 演示样张/ })).toHaveCount(
      0,
    );
    await page.waitForTimeout(350);
    await saveStage08Round02Screenshot(page, 'stage08-history-citation-1366x768');
    await citationDrawer.getByRole('button', { name: /Close|关闭/ }).click();
    await expect(citationDrawer).toBeHidden();

    // Mock 会话/AgentRun/引用在标签页 sessionStorage 恢复；选择器本身重置为默认关闭。
    await page.reload();
    await acknowledgePrivacyIfNeeded(page);
    await expect(log).toContainText('【临时 Mock 历史范围回显】', { timeout: 15_000 });
    await expect(
      log.getByText(
        /显式版本范围（2 个版本）：version_id=ver_01HQ0000000000000000001、version_id=ver_01HQ0000000000000000003（与请求一致）/,
      ),
    ).toBeVisible();
    await expect(
      log.getByText(
        /2 个：version_id=ver_01HQ0000000000000000001、version_id=ver_01HQ0000000000000000003/,
      ),
    ).toBeVisible();
    await expect(log.getByText(/未限定（学期\/课程\/资料类型均为空数组）/)).toBeVisible();
    await expect(scopeRegion.getByText('仅当前版本 · 不发送历史字段')).toBeVisible();
    await expect(scopeRegion.getByRole('button', { name: '选择版本范围' })).toBeVisible();
    await expect(rightPanel.getByText('历史版本', { exact: true })).toBeVisible({
      timeout: 8000,
    });
    await expect(rightPanel.getByText(/引用详情读取失败/)).toHaveCount(0);
    await page.waitForTimeout(250);
    await expectNoHorizontalOverflow(page);
    await saveStage08Round02Screenshot(page, 'stage08-history-refresh-1366x768');
    await expectNoPageErrors(pageErrors);
  });

  test('关闭历史模式、改变资料范围和切换会话都清除历史选择；历史请求不沿用不可信范围', async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);
    const scopeRegion = page.getByRole('region', { name: '检索范围' });

    // 主动启用并选一个历史版本，再用开关关闭：选项和摘要立即恢复默认。
    await scopeRegion.getByRole('button', { name: '选择版本范围' }).click();
    let drawer = scopeDrawer(page);
    await drawer.getByRole('switch', { name: '启用历史版本范围' }).click();
    await drawer.getByRole('checkbox', { name: '选择 数据结构课件 v1（历史版本）' }).check();
    await drawer.getByRole('switch', { name: '启用历史版本范围' }).click();
    await expect(drawer.getByRole('checkbox')).toHaveCount(0);
    await expect(drawer.getByText('当前请求范围：默认仅当前版本')).toBeVisible();
    await finishScopeDrawer(page);
    await expect(scopeRegion.getByText('仅当前版本 · 不发送历史字段')).toBeVisible();
    await expect(
      scopeRegion.getByText('已关闭历史版本范围并清空版本选择，恢复默认仅当前版本。'),
    ).toBeVisible();

    // 再选择一次，然后改变课程范围：历史模式关闭、选择清空，新范围不沿用旧版本。
    await scopeRegion.getByRole('button', { name: '选择版本范围' }).click();
    drawer = scopeDrawer(page);
    await drawer.getByRole('switch', { name: '启用历史版本范围' }).click();
    await drawer.getByRole('checkbox', { name: '选择 数据结构课件 v1（历史版本）' }).check();
    await finishScopeDrawer(page);
    await expect(scopeRegion.getByText(/已选 1 个版本：数据结构课件 v1/)).toBeVisible();
    await chooseOption(page, '检索课程范围', /^数据结构 · /);
    await page.keyboard.press('Escape');
    await expect(page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')).toHaveCount(
      0,
    );
    await expect(scopeRegion.getByText('仅当前版本 · 不发送历史字段')).toBeVisible();
    await expect(
      scopeRegion.getByText('检索课程范围已变化，已关闭历史版本范围并清空版本选择。'),
    ).toBeVisible();
    await saveStage08Round02Screenshot(page, 'stage08-scope-cleared-by-filter-1366x768');

    // 在课程范围内重新选择版本，然后切换会话：范围、提示与选择都不得残留。
    await scopeRegion.getByRole('button', { name: '选择版本范围' }).click();
    drawer = scopeDrawer(page);
    await drawer.getByRole('switch', { name: '启用历史版本范围' }).click();
    await expect(
      drawer.getByRole('checkbox', { name: '选择 数据结构课件 v1（历史版本）' }),
    ).toBeEnabled();
    await drawer.getByRole('checkbox', { name: '选择 数据结构课件 v1（历史版本）' }).check();
    await finishScopeDrawer(page);
    await expect(scopeRegion.getByText(/已选 1 个版本：数据结构课件 v1/)).toBeVisible();

    await page.getByRole('button', { name: '打开会话 梯度下降最早在哪门课学的' }).click();
    await expect(page).toHaveURL(/\/chat\/ses_01HQ0000000000000000001$/);
    await expect(scopeRegion.getByText('仅当前版本 · 不发送历史字段')).toBeVisible();
    await expect(scopeRegion.getByText('尚未选择版本 · 禁止发送')).toHaveCount(0);
    await expect(scopeRegion.getByText(/已选 1 个版本/)).toHaveCount(0);
    await expect(page.getByRole('log', { name: '对话消息' })).toContainText('梯度下降最早出现在', {
      timeout: 15_000,
    });
    await expectNoPageErrors(pageErrors);
  });

  test('资料详情引用记录独立显示版本角色标签，1366/1920 无横向溢出', async ({ page }) => {
    test.setTimeout(120_000);
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.goto('/library/documents/doc_01HQ0000000000000000001');
    await acknowledgePrivacyIfNeeded(page);
    await expect(page.getByRole('heading', { level: 1, name: '数据结构课件' })).toBeVisible();
    await page.getByRole('tab', { name: /引用记录/ }).click();
    const citationQuote = page.getByText(/学习率的选择直接影响收敛性与稳定性/).first();
    await expect(citationQuote).toBeVisible({ timeout: 10_000 });
    const citationCard = page.locator('article').filter({ hasText: '学习率的选择' }).first();
    await expect(citationCard.getByText('引用有效', { exact: true })).toBeVisible();
    await expect(citationCard.getByText('版本角色未知', { exact: true })).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await saveStage08Round02Screenshot(page, 'stage08-document-citation-role-1366x768');

    await page.setViewportSize({ width: 1920, height: 1080 });
    await expectNoHorizontalOverflow(page);
    await saveStage08Round02Screenshot(page, 'stage08-document-citation-role-1920x1080');
    await expectNoPageErrors(pageErrors);
  });
});
