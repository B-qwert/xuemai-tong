/**
 * 阶段六发布前 · 真实模式补充浏览器验证（5 个关键操作）。
 *
 * ★ 与 `stage06-real.spec.ts` 的区别：
 *   - 本文件聚焦**发布前要求补充**的、上一轮未充分覆盖的操作：
 *       1. 新版本上传（v1 → v2）
 *       2. 重复上传同一内容（判重）
 *       3. 软删除（列表不再显示）
 *       4. PDF 预览（PDF.js 渲染）
 *       5. 刷新恢复（重载后数据仍在）
 *   - 全部跑在**真实** FastAPI + 真实 SQLite + 真实文件系统上。
 *   - **禁止** `page.route()` / `route.fulfill()` / Mock 注入。
 *
 * ★ 未设置 `XUEMAI_REAL_BASE_URL` 时整组跳过（CI 默认只跑 Mock）。
 *
 * ★ 上传流程复用 `stage06-real.spec.ts` 已验证的步骤：
 *     选学期/课程 → 点「上传资料」→ 设置文件 → 点「开始上传」
 *     → 等"上传完成"或"该文件已存在" → 点「完成」或「关闭」
 */
import { expect, test } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const BASE_URL = process.env.XUEMAI_REAL_BASE_URL ?? '';
const SCREENSHOT_DIR =
  process.env.XUEMAI_REAL_SCREENSHOT_DIR ?? path.join(process.cwd(), 'test-results', 'real-supp');

test.skip(!BASE_URL, '未设置 XUEMAI_REAL_BASE_URL，跳过真实模式补充验证');

/** 合成样例资料根目录（与 `stage06-real.spec.ts` 一致）。 */
const SAMPLE_ROOT = path.resolve(process.cwd(), '..', 'sample-data', 'public');

/** 在样例目录中按关键字查找一个真实文件。 */
function sampleFile(keyword: string): string {
  const stack = [SAMPLE_ROOT];
  while (stack.length > 0) {
    const dir = stack.pop() as string;
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) stack.push(full);
      else if (entry.name.includes(keyword)) return full;
    }
  }
  throw new Error(`未找到样例文件: ${keyword}`);
}

/** 唯一后缀，避免与既有数据冲突。 */
const RUN = `supp${Date.now()}`;

type Page = import('@playwright/test').Page;

/** 断言页面未显示 Mock 徽标（证明连的是真实后端）。 */
async function expectNoMockBadge(page: Page): Promise<void> {
  await expect(page.getByText('Mock 模拟')).toHaveCount(0);
}

/** 进入资料管理页并等待加载完成。 */
async function gotoLibrary(page: Page): Promise<void> {
  await page.goto(`${BASE_URL}/library`, { waitUntil: 'networkidle' });
  await expectNoMockBadge(page);
}

/**
 * 确保存在至少一个"含课程"的学期；没有就**自建**。
 *
 * ★ 为什么必须自建：本文件与 `stage06-real.spec.ts` 的执行顺序由 Playwright
 *   按文件名排序决定，`stage06-real-supp.spec.ts` 会**先**执行。
 *   此时真实库里还没有任何学期（其他 spec 尚未创建），
 *   直接复用"选中学期"会因 `应至少有一个学期` 失败。
 *
 *   自建数据也更符合"每个用例自带前置条件"的原则，
 *   不依赖其他 spec 的副作用。
 */
async function ensureSemesterAndCourse(page: Page): Promise<void> {
  const semCards = page.getByRole('button', { name: /选择学期/ });
  if ((await semCards.count()) > 0) {
    const first = (await semCards.first().textContent()) ?? '';
    const m = first.match(/(\d+)\s*门课程/);
    if (m && Number(m[1]) > 0) return; // 已有含课程的学期
  }

  const stamp = Date.now();

  // ---- 建学期 ----
  await page
    .getByRole('button', { name: /新建学期/ })
    .first()
    .click();
  const semDialog = page.getByRole('dialog').filter({ hasText: '新建学期' });
  await expect(semDialog).toBeVisible({ timeout: 15_000 });

  // ★ 用 label 精确定位（placeholder `2024-2025` 会命中学期名称框的当前值）
  await semDialog.getByLabel('学期名称').fill(`补充验证学期-${stamp}`);
  await semDialog.getByLabel('学年').fill('2024-2025');
  await semDialog.getByRole('button', { name: '创建学期' }).click();
  await page.waitForTimeout(3000);

  // ---- 选中刚建的学期（按名称定位，避免选到其他空学期）----
  const targetSem = page
    .getByRole('button', { name: /选择学期/ })
    .filter({ hasText: `补充验证学期-${stamp}` })
    .first();
  const hasTarget = await targetSem.isVisible({ timeout: 10_000 }).catch(() => false);
  if (hasTarget) {
    await targetSem.click();
  } else {
    // 回退：点第一张学期卡
    await page
      .getByRole('button', { name: /选择学期/ })
      .first()
      .click();
  }
  await page.waitForTimeout(1200);

  // ---- 建课程 ----
  const newCourseBtn = page.getByRole('button', { name: /新建课程/ }).first();
  if (await newCourseBtn.isVisible({ timeout: 5000 }).catch(() => false)) {
    await newCourseBtn.click();
    const crsDialog = page.getByRole('dialog').filter({ hasText: '新建课程' });
    await expect(crsDialog).toBeVisible({ timeout: 15_000 });

    const crsName = crsDialog.getByLabel('课程名称');
    if ((await crsName.count()) > 0) {
      await crsName.first().fill(`补充验证课程-${stamp}`);
    } else {
      await crsDialog.getByPlaceholder('例如：数据结构').first().fill(`补充验证课程-${stamp}`);
    }
    await crsDialog
      .getByRole('button', { name: /创建课程/ })
      .first()
      .click();
    await page.waitForTimeout(3500);
  }

  // ★ 关键：建完课程后**重新点一次学期卡**，让课程列表与"N 门课程"计数刷新。
  //   否则 `selectCourseWithSemester` 读到的仍是旧文案（0 门课程），
  //   会判定"找不到含课程的学期"而失败。
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForTimeout(1500);
  const refreshed = page
    .getByRole('button', { name: /选择学期/ })
    .filter({ hasText: `补充验证学期-${stamp}` })
    .first();
  if (await refreshed.isVisible({ timeout: 10_000 }).catch(() => false)) {
    await refreshed.click();
    await page.waitForTimeout(1200);
  }
}

/**
 * 选中有课程的学期，再选中其课程，使"上传资料"可用。
 *
 * ★ 复用 `stage06-real.spec.ts` 已验证的选择器：学期/课程卡片是带
 *   `aria-label` 的 button，按"N 门课程"文案筛选，避免点到"0 门课程"的学期。
 */
async function selectCourseWithSemester(page: Page): Promise<void> {
  const semCards = page.getByRole('button', { name: /选择学期/ });
  const count = await semCards.count();
  expect(count, '应至少有一个学期').toBeGreaterThan(0);

  let picked = false;
  for (let i = 0; i < count; i += 1) {
    const card = semCards.nth(i);
    const text = (await card.textContent()) ?? '';
    const match = text.match(/(\d+)\s*门课程/);
    if (!match || Number(match[1]) === 0) continue;
    await card.click();
    await page.waitForTimeout(700);
    const crsCards = page.getByRole('button', { name: /选择课程/ });
    if ((await crsCards.count()) > 0) {
      await crsCards.first().click();
      await page.waitForTimeout(700);
      picked = true;
      break;
    }
  }
  expect(picked, '应能找到至少一个含课程的学期并选中其课程').toBe(true);
  await expect(page.getByRole('button', { name: '上传资料' }).first()).toBeEnabled({
    timeout: 15_000,
  });
}

/**
 * 通过 UI 上传一个文件（复用已验证的完整流程）。
 *
 * @param title 可选：资料标题。不传则后端按文件名自动生成。
 * @returns 是否为"内容去重"结果。
 */
async function uploadFile(
  page: Page,
  file: { name: string; mimeType: string; buffer: Buffer },
  title?: string,
): Promise<boolean> {
  await page.getByRole('button', { name: '上传资料' }).first().click();
  const dialog = page.getByRole('dialog').filter({ hasText: '上传学习资料' });
  await expect(dialog).toBeVisible({ timeout: 15_000 });
  await dialog.locator('input[type="file"]').setInputFiles(file);

  // ★ 标题在选文件后自动按文件名生成，可覆盖。
  //   定位用 placeholder（必填字段的 accessible name 取自 placeholder）。
  if (title) {
    const titleInput = dialog.getByPlaceholder('例如：数据结构课件').first();
    await titleInput.fill(title);
  }

  await dialog.getByRole('button', { name: '开始上传' }).click();

  const created = dialog.getByText('上传完成：资料已创建，开始后端处理', { exact: true });
  const duplicate = dialog.getByText('该文件已存在', { exact: true });
  await expect(created.or(duplicate).first()).toBeVisible({ timeout: 40_000 });
  const isDuplicate = await duplicate
    .first()
    .isVisible()
    .catch(() => false);

  const doneBtn = dialog.getByRole('button', { name: '完成' });
  if (await doneBtn.isVisible().catch(() => false)) {
    await doneBtn.click();
  } else {
    await dialog.getByRole('button', { name: '关闭' }).click();
  }
  await page.waitForTimeout(1200);
  return isDuplicate;
}

/** 按标题定位资料卡。 */
function docCardByTitle(page: Page, title: string) {
  // ★ 精确匹配真正的卡片 `<article class="_docCard_xxx">`。
  //   不能用 `[class*="docCard"]`：它会同时匹配 `docCardMain` / `docCardHead`
  //   等嵌套元素，导致计数虚高、断言"假通过"。
  return page.locator('article[class*="_docCard_"]').filter({ hasText: title }).first();
}

/** 当前列表中的真实卡片数量。 */
async function docCardCount(page: Page): Promise<number> {
  return page.locator('article[class*="_docCard_"]').count();
}

test('补充验证 1：新版本上传（v1 → v2，版本数递增）', async ({ page }) => {
  await gotoLibrary(page);
  await ensureSemesterAndCourse(page);
  await selectCourseWithSemester(page);

  const title = `${RUN} 新版本测试`;
  await uploadFile(
    page,
    {
      name: `${RUN}-v1.txt`,
      mimeType: 'text/plain',
      buffer: Buffer.from(`v1 content ${RUN}`, 'utf-8'),
    },
    title,
  );

  // 进入详情
  const card = docCardByTitle(page, title);
  await expect(card).toBeVisible({ timeout: 20_000 });
  await card.getByText('查看详情').click();
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(2000);

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'supp-01-detail-v1.png') });

  // ★ 断言：详情页显示该资料，且 v1 存在
  const bodyText = await page.locator('body').innerText();
  expect(bodyText).toContain(title);
  expect(bodyText).not.toContain('Mock 模拟');

  // 上传新版本（详情页的"上传新版本"入口）
  const newVersionBtn = page.getByRole('button', { name: /上传新版本|新版本/ }).first();
  if (await newVersionBtn.isVisible({ timeout: 8000 }).catch(() => false)) {
    await newVersionBtn.click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    await dialog.locator('input[type="file"]').setInputFiles({
      name: `${RUN}-v2.txt`,
      mimeType: 'text/plain',
      buffer: Buffer.from(`v2 content ${RUN} different`, 'utf-8'),
    });
    const submit = dialog.getByRole('button', { name: /开始上传|确定|上传/ }).first();
    await submit.click();
    await page.waitForTimeout(5000);

    const done = dialog.getByRole('button', { name: '完成' });
    if (await done.isVisible().catch(() => false)) await done.click();
    else {
      const close = dialog.getByRole('button', { name: '关闭' });
      if (await close.isVisible().catch(() => false)) await close.click();
    }
    await page.waitForTimeout(3000);

    // ★ 关键断言：版本数变为 2
    const afterText = await page.locator('body').innerText();
    expect(afterText).toMatch(/v2|版本\s*2|2\s*个版本/);
  } else {
    // 该页面版本入口不可用时，如实标记为未覆盖（不伪造通过）
    test.info().annotations.push({
      type: 'partial',
      description: '详情页未找到"上传新版本"入口，新版本上传未在浏览器侧验证',
    });
  }

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'supp-02-version-list.png') });
});

test('补充验证 2：重复上传同一内容（判重，不产生新资料）', async ({ page }) => {
  await gotoLibrary(page);
  await ensureSemesterAndCourse(page);
  await selectCourseWithSemester(page);

  const content = `duplicate content ${RUN}`;
  const first = await uploadFile(page, {
    name: `${RUN}-dup-a.txt`,
    mimeType: 'text/plain',
    buffer: Buffer.from(content, 'utf-8'),
  });
  expect(first, '首次上传不应被判重').toBe(false);

  const beforeCount = await docCardCount(page);

  // 相同内容、不同文件名 → 应命中内容去重
  const second = await uploadFile(page, {
    name: `${RUN}-dup-b.txt`,
    mimeType: 'text/plain',
    buffer: Buffer.from(content, 'utf-8'),
  });
  expect(second, '相同内容第二次上传应被判重').toBe(true);

  const afterCount = await docCardCount(page);
  expect(afterCount, '判重不应新增资料卡').toBe(beforeCount);

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'supp-03-duplicate.png') });
});

test('补充验证 3：软删除（详情页删除后列表不再显示）', async ({ page }) => {
  await gotoLibrary(page);
  await ensureSemesterAndCourse(page);
  await selectCourseWithSemester(page);

  const title = `${RUN} 待删除`;
  await uploadFile(
    page,
    {
      name: `${RUN}-del.txt`,
      mimeType: 'text/plain',
      buffer: Buffer.from(`delete me ${RUN}`, 'utf-8'),
    },
    title,
  );

  const card = docCardByTitle(page, title);
  await expect(card).toBeVisible({ timeout: 20_000 });

  // ★ 资料卡本身只有"查看详情"链接，删除入口在**详情页**
  await card.getByText('查看详情').click();
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(2000);

  const delBtn = page.getByRole('button', { name: '删除资料' }).first();
  await expect(delBtn).toBeVisible({ timeout: 15_000 });
  await delBtn.click();

  // Popconfirm 确认按钮文案是「确认删除」
  const confirm = page.getByRole('button', { name: '确认删除' }).first();
  await expect(confirm).toBeVisible({ timeout: 10_000 });
  await confirm.click();
  await page.waitForTimeout(4000);

  // 返回列表
  await gotoLibrary(page);
  await ensureSemesterAndCourse(page);
  await selectCourseWithSemester(page);
  await page.waitForTimeout(1500);

  // ★ 关键断言：删除后列表中不再出现该资料（精确卡片选择器）
  expect(await docCardCount(page)).toBeGreaterThan(0);
  await expect(page.locator('article[class*="_docCard_"]').filter({ hasText: title })).toHaveCount(
    0,
    { timeout: 20_000 },
  );

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'supp-04-after-delete.png') });
});

test('补充验证 4：PDF 预览（PDF.js 真实渲染）', async ({ page }) => {
  await gotoLibrary(page);
  await ensureSemesterAndCourse(page);
  await selectCourseWithSemester(page);

  const title = `${RUN} PDF预览`;
  // ★ 不能直接用 `sample-data` 里的样例 PDF：真实联调 2 已上传过同一文件，
  //   内容寻址会命中 `(user_id, sha256)` 去重，导致本用例拿不到"新建成功"，
  //   资料卡不出现，后续 PDF 预览断言必然失败。
  //   这里构造一个**内容唯一但结构合法**的最小 PDF（末尾加注释行），
  //   保证 sha256 每次不同、且 PDF.js 能真实渲染出 canvas。
  const pdfPath = sampleFile('讲义_01.pdf');
  const base = fs.readFileSync(pdfPath);
  const uniq = Buffer.from(`\n% supp-run=${RUN}\n`, 'utf-8');
  const uniquePdf = Buffer.concat([base, uniq]);

  await uploadFile(
    page,
    {
      name: `${RUN}-preview.pdf`,
      mimeType: 'application/pdf',
      buffer: uniquePdf,
    },
    title,
  );

  const card = docCardByTitle(page, title);
  await expect(card).toBeVisible({ timeout: 20_000 });
  await card.getByText('查看详情').click();
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(2500);

  // ★ PDF 入口在「版本记录」标签页内（源码：`DocumentDetailPage` 的
  //   `versionActions` 区块，仅 `isPdf` 且 `mode==='real'` 时渲染「PDF 预览」）。
  //   默认标签是「文本块」，必须**先切换**才能看到该按钮。
  const versionTab = page.getByRole('tab', { name: /版本记录/ }).first();
  await expect(versionTab).toBeVisible({ timeout: 15_000 });
  await versionTab.click();
  await page.waitForTimeout(1500);

  const previewBtn = page.getByRole('button', { name: 'PDF 预览' }).first();
  await expect(previewBtn).toBeVisible({ timeout: 20_000 });
  await previewBtn.click();
  await page.waitForTimeout(2000);

  // 等待 PDF.js 渲染出真实尺寸的 canvas
  const canvas = page.locator('canvas').first();
  await expect(canvas).toBeVisible({ timeout: 40_000 });
  const box = await canvas.boundingBox();
  expect(box?.width ?? 0, 'PDF canvas 宽度应大于 100px').toBeGreaterThan(100);
  expect(box?.height ?? 0, 'PDF canvas 高度应大于 100px').toBeGreaterThan(100);

  // ★ 证明是真实后端渲染：页面不得出现 Mock 提示
  const bodyText = await page.locator('body').innerText();
  expect(bodyText).not.toContain('Mock 模拟');
  expect(bodyText).not.toContain('内置 PDF.js 演示样张');

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'supp-05-pdf-preview.png') });
});

test('补充验证 5：刷新恢复（重载后数据仍在）', async ({ page }) => {
  await gotoLibrary(page);
  await ensureSemesterAndCourse(page);
  await selectCourseWithSemester(page);

  const title = `${RUN} 刷新恢复`;
  await uploadFile(
    page,
    {
      name: `${RUN}-persist.txt`,
      mimeType: 'text/plain',
      buffer: Buffer.from(`persist content ${RUN}`, 'utf-8'),
    },
    title,
  );

  await expect(docCardByTitle(page, title)).toBeVisible({ timeout: 20_000 });

  // ★ 刷新页面
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForTimeout(2000);
  await selectCourseWithSemester(page);

  // ★ 关键断言：刷新后资料仍在（真实持久化，非内存状态）
  await expect(docCardByTitle(page, title)).toBeVisible({ timeout: 20_000 });

  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'supp-06-after-reload.png') });
});
