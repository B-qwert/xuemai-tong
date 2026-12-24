import { expect, test } from '@playwright/test';

import {
  acknowledgePrivacyIfNeeded,
  expectNoHorizontalOverflow,
  expectNoPageErrors,
  saveScreenshot,
} from './helpers';

const VIEWPORTS = [
  { width: 1366, height: 768, label: '1366x768' },
  { width: 1920, height: 1080, label: '1920x1080' },
];

test.describe('阶段六 · 真实浏览器验证（Mock 构建）', () => {
  test('两种桌面分辨率：主要页面无横向溢出并保存真实截图', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    for (const viewport of VIEWPORTS) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });

      await page.goto('/dashboard');
      await expect(
        page.getByRole('heading', { level: 1, name: /学脉通——跨学期个人资料的RAG知识脉络引擎/ }),
      ).toBeVisible();
      await expect(page.getByText('2,143')).toBeVisible();
      await expect(page.getByText('全局知识脉络概览尚待接口确认')).toBeVisible();
      await expect(page.getByText('Mock 模拟模式').first()).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await saveScreenshot(page, `dashboard-${viewport.label}`, true);

      await page.goto('/library');
      await expect(page.getByRole('heading', { level: 1, name: '资料管理' })).toBeVisible();
      await expect(
        page.getByRole('button', { name: '选择学期 2025-2026学年第一学期' }),
      ).toBeVisible();
      await expect(page.getByRole('button', { name: '选择课程 机器学习' })).toBeVisible();
      await expect(page.getByRole('heading', { level: 3, name: '机器学习课件' })).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await saveScreenshot(page, `library-${viewport.label}`, true);

      await page.goto('/library/documents/doc_01HQ0000000000000000010');
      await expect(page.getByRole('heading', { level: 1, name: '最优化方法讲义' })).toBeVisible();
      await expect(page.getByText(/梯度下降法是最基础的一阶迭代优化方法/).first()).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await saveScreenshot(page, `document-detail-${viewport.label}`, true);

      await page.goto('/graph');
      await expect(page.getByRole('heading', { level: 1, name: '知识脉络' })).toBeVisible();
      await page
        .locator('[role="img"][aria-label^="知识脉络图谱"] canvas')
        .first()
        .waitFor({ state: 'visible' });
      await expect(page.getByText(/9 个节点 · 8 条关系/)).toBeVisible();
      await page.waitForTimeout(350);
      await expectNoHorizontalOverflow(page);
      await saveScreenshot(page, `graph-${viewport.label}`, true);

      await page.goto('/chat');
      await acknowledgePrivacyIfNeeded(page);
      await expect(
        page.getByRole('heading', { level: 2, name: /从你正在学的问题出发/ }),
      ).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await saveScreenshot(page, `chat-welcome-${viewport.label}`, false);
      await page.getByRole('button', { name: '梯度下降最早是在哪门课学的？', exact: true }).click();
      await page.getByRole('button', { name: '发送' }).click();
      const log = page.getByRole('log', { name: '对话消息' });
      await expect(log).toContainText('这次侧重学习率的工程选择策略', { timeout: 15_000 });
      await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 15_000 });
      // Mock 现在会在当前标签页恢复会话；同一测试的第二轮视口可能已有同名历史会话，
      // 用当前会话按钮（aria-current=page）验证新发送的会话，避免依赖旧的内存重置假设。
      const currentSessionButton = page.locator('aside button[aria-current="page"]');
      await expect(currentSessionButton).toContainText('梯度下降最早是在哪门课学的？');
      await expect(currentSessionButton).toContainText('2 条消息');
      await page.waitForTimeout(300);
      await expectNoHorizontalOverflow(page);
      await saveScreenshot(page, `chat-${viewport.label}`, false);
    }

    await expectNoPageErrors(pageErrors);
  });

  test('资料管理：表单校验、删除确认、失败反馈与模拟上传到可检索', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/library');
    await expect(page.getByRole('button', { name: '选择课程 机器学习' })).toBeVisible();

    await page.getByRole('button', { name: '新建学期' }).first().click();
    const semesterDialog = page.getByRole('dialog').filter({ hasText: '新建学期' });
    await expect(semesterDialog).toBeVisible();
    await semesterDialog.getByRole('button', { name: '创建学期' }).click();
    await expect(semesterDialog.getByText('请输入学期名称')).toBeVisible();
    await expect(semesterDialog.getByText('请输入学年，例如 2024-2025')).toBeVisible();
    await semesterDialog.getByLabel('学期名称').fill('2026-2027学年第一学期 E2E');
    await semesterDialog.getByLabel('学年').fill('2026-2027');
    await semesterDialog.getByRole('button', { name: '创建学期' }).click();
    await expect(semesterDialog).toBeHidden();
    await expect(
      page.getByRole('button', { name: '选择学期 2026-2027学年第一学期 E2E' }),
    ).toBeVisible();

    await page.getByRole('button', { name: '新建课程' }).first().click();
    const courseDialog = page.getByRole('dialog').filter({ hasText: '新建课程' });
    await expect(courseDialog).toBeVisible();
    await courseDialog.getByRole('button', { name: '创建课程' }).click();
    await expect(courseDialog.getByText('请输入课程名称')).toBeVisible();
    await courseDialog.getByPlaceholder('例如：数据结构').fill('编译原理 E2E');
    await courseDialog.getByRole('button', { name: '创建课程' }).click();
    await expect(courseDialog).toBeHidden();
    await expect(page.getByRole('button', { name: '选择课程 编译原理 E2E' })).toBeVisible();

    await page.getByRole('button', { name: '上传资料' }).click();
    const uploadDialog = page.getByRole('dialog').filter({ hasText: '上传学习资料' });
    await expect(uploadDialog).toBeVisible();
    await uploadDialog.locator('input[type="file"]').setInputFiles({
      name: 'e2e-notes.md',
      mimeType: 'text/markdown',
      buffer: Buffer.from('# E2E 学习笔记\n\n这是自制的浏览器测试资料，不含真实个人信息。', 'utf8'),
    });
    await uploadDialog.getByLabel('资料标题').fill('E2E 自制笔记');
    await uploadDialog.getByRole('button', { name: '开始上传' }).click();
    await expect(uploadDialog.getByText('上传完成：资料已创建，开始后端处理')).toBeVisible({
      timeout: 8000,
    });
    await expect(uploadDialog.getByText(/模拟处理完成：索引状态为可检索/)).toBeVisible({
      timeout: 15_000,
    });
    await expect(uploadDialog.getByText(/没有真正解析或索引文件/)).toBeVisible();
    await saveScreenshot(page, 'library-upload-complete-1366x768', false);
    await uploadDialog.getByRole('button', { name: '完成' }).click();
    await expect(uploadDialog).toBeHidden();
    await expect(page.getByRole('heading', { level: 3, name: 'E2E 自制笔记' })).toBeVisible();

    await page.getByRole('button', { name: '删除课程 编译原理 E2E' }).click();
    const courseConfirm = page
      .getByRole('tooltip')
      .filter({ hasText: '确认删除课程“编译原理 E2E”？' });
    await expect(courseConfirm).toBeVisible();
    await courseConfirm.getByRole('button', { name: '取消' }).click();
    await expect(page.getByRole('button', { name: '选择课程 编译原理 E2E' })).toBeVisible();

    await page.getByRole('button', { name: '删除学期 2026-2027学年第一学期 E2E' }).click();
    const semesterConfirm = page
      .getByRole('tooltip')
      .filter({ hasText: '确认删除学期“2026-2027学年第一学期 E2E”？' });
    await expect(semesterConfirm).toBeVisible();
    await semesterConfirm.getByRole('button', { name: '确认删除' }).click();
    await expect(page.getByText('操作失败，数据未变更')).toBeVisible();
    await expect(page.getByText(/SEMESTER_HAS_COURSES/).first()).toBeVisible();
    await expect(
      page.getByRole('button', { name: '选择学期 2026-2027学年第一学期 E2E' }),
    ).toBeVisible();
    await saveScreenshot(page, 'library-delete-blocked-1366x768', false);

    await expectNoHorizontalOverflow(page);
    await expectNoPageErrors(pageErrors);
  });

  test('智能问答：范围选择、流式回答、公开轨迹、引用抽屉与 PDF.js 演示样张', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);

    const semesterSelect = page.getByRole('combobox', { name: '检索学期范围' });
    await semesterSelect.click();
    // 选择可见下拉层中的实际选项（role=option 可能同时命中虚拟列表中的隐藏测量节点）。
    await page
      .locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
      .filter({ hasText: '2025-2026学年第一学期' })
      .click();
    await expect(
      page.locator('.ant-select-selection-item').filter({ hasText: '2025-2026学年第一学期' }),
    ).toHaveCount(1);

    const courseSelect = page.getByRole('combobox', { name: '检索课程范围' });
    await courseSelect.click();
    await page
      .locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
      .filter({ hasText: '机器学习 ·' })
      .click();
    await expect(
      page.locator('.ant-select-selection-item').filter({ hasText: '机器学习 ·' }),
    ).toHaveCount(1);
    // 1366 像素宽度下为给范围选择器留出完整可选文字，说明文字在视觉上隐藏（仍保留在 DOM 中）。
    await expect(page.getByText(/后续提问只检索所选范围/)).toBeAttached();

    await page.getByRole('button', { name: '梯度下降最早是在哪门课学的？', exact: true }).click();
    await page.getByRole('button', { name: '发送' }).click();
    await expect(page.getByRole('button', { name: '停止生成' })).toBeVisible();
    const log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('梯度下降最早是在哪门课学的？');
    await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 15_000 });
    await expect(log).toContainText('这次侧重学习率的工程选择策略');
    await expect(log.getByRole('button', { name: '查看引用 1：最优化方法讲义' })).toBeVisible();

    await page.getByRole('button', { name: /^执行轨迹/ }).click();
    await expect(page.getByText('找到 2 个学期、3 门课程的 10 次出现').first()).toBeVisible();
    await expect(page.getByText('脉络结果数量：10').first()).toBeVisible();
    await expect(
      page.getByText('不展示模型隐藏推理、完整提示词或完整上下文').first(),
    ).toBeVisible();
    await saveScreenshot(page, 'chat-trace-1366x768', false);

    await log.getByRole('button', { name: '查看引用 1：最优化方法讲义' }).click();
    const drawer = page.locator('.ant-drawer-content');
    await expect(drawer.getByText('引用来源', { exact: true })).toBeVisible();
    await expect(drawer.getByText(/语义支持：语义未核验/)).toBeVisible();
    await expect(drawer.getByText(/梯度下降法是最基础的一阶迭代优化方法/)).toBeVisible();
    await expect(drawer.getByText('PDF 第 18 页', { exact: true })).toBeVisible();
    await saveScreenshot(page, 'chat-citation-1366x768', false);

    await drawer.getByRole('button', { name: '打开 PDF.js 演示样张（非引用原文）' }).click();
    await expect(drawer.locator('canvas')).toBeVisible({ timeout: 15_000 });
    const pageInput = drawer.getByLabel('当前页码');
    await expect(pageInput).toHaveValue('1');
    await drawer.getByRole('button', { name: '下一页' }).click();
    await expect(pageInput).toHaveValue('2');
    await pageInput.fill('4');
    await pageInput.press('Enter');
    await expect(pageInput).toHaveValue('4');
    await drawer.getByRole('button', { name: '放大 PDF' }).click();
    await expect(drawer.getByText('125%')).toBeVisible();
    await expect(drawer.getByText(/内置 PDF.js 演示样张 · 非引用原文/)).toBeVisible();
    await saveScreenshot(page, 'chat-pdf-demo-1366x768', false);

    await drawer.getByRole('button', { name: /Close|关闭/ }).click();
    await expect(drawer).toBeHidden();
    await expectNoHorizontalOverflow(page);
    await expectNoPageErrors(pageErrors);
  });

  test('智能问答：停止生成保留已接收内容，重新生成后可完成', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.goto('/chat');
    await acknowledgePrivacyIfNeeded(page);
    await page.getByRole('button', { name: '梯度下降最早是在哪门课学的？', exact: true }).click();
    await page.getByRole('button', { name: '发送' }).click();
    const log = page.getByRole('log', { name: '对话消息' });
    await expect(log).toContainText('根据你的资料', { timeout: 8000 });
    await page.getByRole('button', { name: '停止生成' }).click();
    await expect(page.getByText('已停止生成').first()).toBeVisible();
    await expect(page.getByText(/已保留已接收到的内容/).first()).toBeVisible();
    await expect(
      page.getByText('停止操作只终止本地接收，不代表后端已停止生成或撤销已保存的消息').first(),
    ).toBeVisible();
    await expect(log).toContainText('根据你的资料');
    await saveScreenshot(page, 'chat-stopped-1366x768', false);

    await page.getByRole('button', { name: '重新生成' }).first().click();
    await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 15_000 });
    await expect(log).toContainText('这次侧重学习率的工程选择策略');
    await expect(log.getByText(/已完成 ·/).first()).toBeVisible();
    await expectNoPageErrors(pageErrors);
  });

  test('知识脉络：缩放、文字版节点、先修证据、普通相关无向与跨学期时间线', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.goto('/graph');
    const graphCanvas = page.locator('[role="img"][aria-label^="知识脉络图谱"] canvas').first();
    await graphCanvas.waitFor({ state: 'visible' });

    const zoomText = page.locator(
      '[role="toolbar"][aria-label="图谱缩放控制"] [aria-live="polite"]',
    );
    const zoomBefore = await zoomText.textContent();
    await page.getByRole('button', { name: '放大图谱' }).click();
    await expect(zoomText).not.toHaveText(zoomBefore ?? '');
    await page.getByRole('button', { name: '缩小图谱' }).click();
    await page.getByRole('button', { name: '适应图谱画布' }).click();

    const textGraph = page.locator('details').filter({ hasText: '文字版图谱' });
    await textGraph.locator('summary').click();
    await textGraph.getByRole('button', { name: /^梯度下降.*知识概念$/ }).click();
    const detailPanel = page.getByRole('complementary', { name: '节点与关系详情' });
    await expect(detailPanel.getByText('概念类别')).toBeVisible();
    await expect(detailPanel.getByText('跨学期出现')).toBeVisible();
    await expect(detailPanel.getByText('一种一阶迭代优化算法')).toBeVisible();
    await detailPanel.getByRole('button', { name: '查看跨学期时间线（含关联资料）' }).click();

    const timelineDrawer = page.locator('.ant-drawer-content');
    await expect(
      timelineDrawer.getByText('跨学期时间线 · 梯度下降', { exact: true }),
    ).toBeVisible();
    await expect(timelineDrawer.getByText('跨学期出现', { exact: true })).toBeVisible();
    await expect(timelineDrawer.getByRole('heading', { level: 4 })).toHaveText([
      '2024-2025学年第一学期',
      '2025-2026学年第一学期',
    ]);
    await expect(timelineDrawer.getByText('当前查询范围内最早证据')).toBeVisible();
    await expect(
      timelineDrawer.getByText(/在训练神经网络时，我们通常使用梯度下降的变体/),
    ).toBeVisible();
    await expect(timelineDrawer.getByText(/Mock 时间线样例/)).toBeVisible();
    await saveScreenshot(page, 'graph-timeline-1366x768', false);
    await timelineDrawer.getByRole('button', { name: /Close|关闭/ }).click();
    await expect(timelineDrawer).toBeHidden();

    // ★ 方向必须与证据原文一致：引文是"在理解反向传播之前，需要先掌握梯度下降"，
    //   因此 prerequisite_of 是 `梯度下降 → 反向传播`（前置 → 后继）。
    //   原断言写成 `反向传播 → 梯度下降`，与同一用例下方校验的引文自相矛盾，
    //   属于共享 Mock 方向错误被测试继承（已在集成时修正 Mock 并同步此断言）。
    // ★ 注意：修正方向后 `梯度下降 → 反向传播` 会同时匹配两条边
    //   （`先修（有向）` 与 `应用场景`），必须用关系类型限定到先修边，
    //   否则 Playwright 严格模式会因匹配到 2 个元素而失败。
    await textGraph.getByRole('button', { name: /^梯度下降\s*→\s*反向传播\s*先修/ }).click();
    await expect(detailPanel.getByText('有方向的先修关系')).toBeVisible();
    await expect(detailPanel.getByText('有证据')).toBeVisible();
    await expect(
      detailPanel.getByText(/在理解反向传播之前，需要先掌握梯度下降的基本原理与链式法则/),
    ).toBeVisible();
    await saveScreenshot(page, 'graph-edge-evidence-1366x768', false);

    await textGraph.getByRole('button', { name: /^梯度下降\s*—\s*学习率/ }).click();
    await expect(detailPanel.getByText('普通相关关系（无向）')).toBeVisible();
    await expect(detailPanel.getByText(/无向（不画箭头，不表示先修）/)).toBeVisible();
    await saveScreenshot(page, 'graph-related-edge-1366x768', false);

    await expectNoHorizontalOverflow(page);
    await expectNoPageErrors(pageErrors);
  });
});
