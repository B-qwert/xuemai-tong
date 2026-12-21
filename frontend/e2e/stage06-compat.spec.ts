import { expect, test } from '@playwright/test';

import { expectNoHorizontalOverflow, expectNoPageErrors, saveScreenshot } from './helpers';

test.describe('阶段六 · 接口兼容性修复（Mock 构建）', () => {
  test('概览不冒充全局图谱；详情独立版本、编辑、新版本上传与软删除确认', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));

    await page.goto('/dashboard');
    await expect(
      page.getByRole('heading', { level: 1, name: /学脉通——跨学期个人资料的RAG知识脉络引擎/ }),
    ).toBeVisible();
    await expect(page.getByText('全局知识脉络概览尚待接口确认')).toBeVisible();
    await expect(page.locator('[role="img"][aria-label*="跨学期知识脉络预览"] canvas')).toHaveCount(
      0,
    );
    await expectNoHorizontalOverflow(page);
    await saveScreenshot(page, 'compat-dashboard-overview-1366x768', true);

    await page.goto('/library/documents/doc_01HQ0000000000000000001');
    await expect(page.getByRole('heading', { level: 1, name: '数据结构课件' })).toBeVisible();
    await page.getByRole('tab', { name: /版本记录/ }).click();
    await expect(page.getByText('v3', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('v2', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('v1', { exact: true }).first()).toBeVisible();
    await expect(page.getByRole('button', { name: '编辑信息' })).toBeVisible();
    await expect(page.getByRole('button', { name: '上传新版本' })).toBeVisible();
    await expect(page.getByRole('button', { name: '删除资料' })).toBeVisible();

    await page.getByRole('button', { name: '编辑信息' }).click();
    const editDialog = page.getByRole('dialog').filter({ hasText: '编辑资料信息' });
    await expect(editDialog).toBeVisible();
    await editDialog.getByLabel('资料标题').fill('数据结构课件（兼容性验证）');
    await editDialog.getByLabel(/资料说明/).fill('兼容性修复验证说明');
    await editDialog.getByRole('button', { name: '保存修改' }).click();
    await expect(editDialog).toBeHidden();
    await expect(
      page.getByRole('heading', { level: 1, name: '数据结构课件（兼容性验证）' }),
    ).toBeVisible();
    await expect(page.getByText(/兼容性修复验证说明/).first()).toBeVisible();

    await page.getByRole('tab', { name: /版本记录/ }).click();
    await expect(page.getByText('v3', { exact: true }).first()).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await saveScreenshot(page, 'compat-document-detail-actions-1366x768', true);

    await page.getByRole('button', { name: '上传新版本' }).click();
    const uploadDialog = page.getByRole('dialog').filter({ hasText: '上传新版本' });
    await expect(uploadDialog).toBeVisible();
    await expect(uploadDialog.getByText(/新版本由后端纳入版本列表/)).toBeVisible();
    await expect(uploadDialog.getByLabel('资料标题')).toHaveCount(0);
    await uploadDialog
      .locator('input[type="file"]')
      .first()
      .setInputFiles({
        name: '数据结构兼容性补充.md',
        mimeType: 'text/markdown',
        buffer: Buffer.from('# 兼容性补充\n\n用于验证真实的新版本上传入口。'),
      });
    await expect(uploadDialog.getByText('数据结构兼容性补充.md').first()).toBeVisible();
    await page.waitForTimeout(350);
    await saveScreenshot(page, 'compat-document-version-upload-1366x768', false);
    await uploadDialog.getByRole('button', { name: /开始上传/ }).click();
    await expect(uploadDialog.getByText('上传完成：新版本已创建，开始后端处理')).toBeVisible({
      timeout: 15_000,
    });
    await expect(uploadDialog.getByText('模拟处理完成：索引状态为可检索')).toBeVisible({
      timeout: 30_000,
    });
    await uploadDialog.getByRole('button', { name: '完成' }).click();
    await expect(uploadDialog).toBeHidden();
    await page.getByRole('tab', { name: /版本记录/ }).click();
    await expect(page.getByText('v4', { exact: true }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('数据结构兼容性补充.md', { exact: true }).first()).toBeVisible();

    await page.getByRole('button', { name: '删除资料' }).click();
    const confirmTitle = page.getByText(/确认删除资料“数据结构课件（兼容性验证）”/);
    await expect(confirmTitle).toBeVisible();
    await page
      .getByRole('button', { name: /取\s*消/ })
      .last()
      .click();
    await expect(
      page.getByRole('heading', { level: 1, name: '数据结构课件（兼容性验证）' }),
    ).toBeVisible();

    await page.getByRole('button', { name: '删除资料' }).click();
    await page.getByRole('button', { name: '确认删除' }).click();
    await expect(page).toHaveURL(/\/library$/);
    await expect(page.getByRole('heading', { level: 1, name: '资料管理' })).toBeVisible();
    await expectNoPageErrors(pageErrors);
  });
});
