import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, type Page } from '@playwright/test';

const e2eDir = path.dirname(fileURLToPath(import.meta.url));

/** 截图默认保存在仓库外，避免未经队长授权把大量截图提交进仓库。 */
export const SCREENSHOT_DIR =
  process.env.XUEMAI_SCREENSHOT_DIR ??
  path.resolve(e2eDir, '..', '..', '..', 'stage-06-screenshots');

/** 阶段七只把经过挑选的代表性 Mock 验收截图保存到独立目录，不复用阶段六目录。 */
export const STAGE07_SCREENSHOT_DIR =
  process.env.XUEMAI_AI_SCREENSHOT_DIR ??
  path.resolve(e2eDir, '..', '..', '..', 'stage-07-frontend-screenshots');

/** 阶段八四份报告与截图都保留在仓库外工作目录。 */
export const STAGE08_WORK_DIR =
  process.env.XUEMAI_STAGE08_WORK_DIR ??
  path.resolve(e2eDir, '..', '..', '..', 'stage-08-member-c-work', 'round-01');
export const STAGE08_SCREENSHOT_DIR = path.join(STAGE08_WORK_DIR, 'screenshots');

export async function saveScreenshot(page: Page, name: string, fullPage = false): Promise<void> {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, `${name}.png`), fullPage });
}

export async function saveStage07Screenshot(
  page: Page,
  name: string,
  fullPage = false,
): Promise<void> {
  fs.mkdirSync(STAGE07_SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(STAGE07_SCREENSHOT_DIR, `${name}.png`), fullPage });
}

export async function saveStage08Screenshot(
  page: Page,
  name: string,
  fullPage = false,
): Promise<void> {
  fs.mkdirSync(STAGE08_SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({
    path: path.join(STAGE08_SCREENSHOT_DIR, `${name}.png`),
    fullPage,
  });
}

/** 阶段八第二轮：最终契约 Mock 截图与报告统一保留在仓库外 round-02。 */
export const STAGE08_ROUND02_WORK_DIR =
  process.env.XUEMAI_STAGE08_ROUND02_WORK_DIR ??
  path.resolve(e2eDir, '..', '..', '..', 'stage-08-member-c-work', 'round-02');
export const STAGE08_ROUND02_SCREENSHOT_DIR = path.join(STAGE08_ROUND02_WORK_DIR, 'screenshots');

export async function saveStage08Round02Screenshot(
  page: Page,
  name: string,
  fullPage = false,
): Promise<void> {
  fs.mkdirSync(STAGE08_ROUND02_SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({
    path: path.join(STAGE08_ROUND02_SCREENSHOT_DIR, `${name}.png`),
    fullPage,
  });
}

export async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    bodyScrollWidth: document.body.scrollWidth,
  }));
  expect(metrics.scrollWidth, JSON.stringify(metrics)).toBeLessThanOrEqual(metrics.clientWidth + 1);
  expect(metrics.bodyScrollWidth, JSON.stringify(metrics)).toBeLessThanOrEqual(
    metrics.clientWidth + 1,
  );
}

/** Chat 首次进入会弹出数据使用提示；只在它可见时点击确认。 */
export async function acknowledgePrivacyIfNeeded(page: Page): Promise<void> {
  const acknowledge = page.getByRole('button', { name: '我已了解，开始提问' });
  // 首屏懒加载在 CI 上可能慢于旧版固定 250ms；等提示真正出现后再点击。
  await acknowledge.waitFor({ state: 'visible', timeout: 1500 }).catch(() => undefined);
  if (await acknowledge.isVisible().catch(() => false)) {
    await acknowledge.click();
    await acknowledge.waitFor({ state: 'hidden', timeout: 5000 }).catch(() => undefined);
  }
}

export async function expectNoPageErrors(errors: string[]): Promise<void> {
  expect(errors, `页面未捕获错误：\n${errors.join('\n')}`).toEqual([]);
}
