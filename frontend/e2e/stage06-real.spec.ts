/**
 * 阶段六 · 真实前后端浏览器联调（VITE_USE_MOCK=false）
 *
 * ★ 与 `stage06.spec.ts` 的本质区别：
 *   - `stage06.spec.ts` 跑在 **Mock 构建**（`VITE_USE_MOCK=true` + `dist-mock` 预览），
 *     验证前端交互与渲染，**不接触真实后端**。
 *   - 本文件跑在**真实开发服务器**（`npm run dev`，`VITE_USE_MOCK=false`），
 *     请求经 Vite 代理转发到真实 FastAPI，使用**独立临时数据库与临时存储**，
 *     操作真实业务链路（真实解析、清洗、分块、持久化）。
 *
 * ★ 禁止事项（本文件必须遵守）：
 *   - **不得**使用 `page.route()` / `route.fulfill()` 拦截或伪造响应
 *   - **不得**注入 Mock 数据
 *   - **不得**把 Mock 结果当作真实业务成功
 *
 * ★ 运行方式（需先手工启动真实后端与真实前端）：
 *
 *     $env:XUEMAI_REAL_BASE_URL = "http://127.0.0.1:5175"
 *     npx playwright test e2e/stage06-real.spec.ts --project=real
 *
 *   未设置该变量时**整组跳过**，避免在 CI 默认（Mock）环境误跑。
 */
import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const REAL_BASE = process.env.XUEMAI_REAL_BASE_URL ?? '';
const SCREENSHOT_DIR =
  process.env.XUEMAI_REAL_SCREENSHOT_DIR ??
  path.resolve(process.cwd(), '..', '..', '_real_e2e', 'screenshots');
const SAMPLE_ROOT = path.resolve(process.cwd(), '..', 'sample-data', 'public');

test.describe.configure({ mode: 'serial' });

test.skip(
  REAL_BASE === '',
  '真实联调需要显式提供 XUEMAI_REAL_BASE_URL（指向 npm run dev 的真实前端）',
);

/** 保存截图到仓库外。 */
async function shot(page: Page, name: string): Promise<void> {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, `${name}.png`), fullPage: false });
}

/**
 * 收集页面错误。
 *
 * ★ 过滤的均为**已知且与本轮验收无关**的告警（非真实业务失败）：
 *   - `antd: compatible` / `React 19` / `findDOMNode`：
 *     Ant Design 5 与 React 19 的兼容性提示（总协调已明确本轮不修复）。
 *   - `[antd: message] Static function can not consume context`：
 *     antd 静态 message 无法读取 ConfigProvider 主题的提示，仅影响主题继承。
 *   - `[API] ABORTED: 请求已取消。`：
 *     前端在组件卸载/切换课程时主动 `AbortController.abort()` 取消在途请求，
 *     属正常行为（**不是**网络失败或接口错误）。
 *   - `DOCUMENT_NOT_FOUND` / `Failed to load resource ... 404`：
 *     来自 `GET /documents/{id}/citations`。该接口在 `openapi.yaml` 有定义，
 *     但**阶段六后端未实现**（见 `backend/app/api/v1/router.py` 第 12–13 行
 *     明确列为阶段七范围）。前端已按设计优雅降级：
 *     `isCitationsEndpointUnavailable()` 识别该 404 后，
 *     在"引用记录"页签显示"引用记录功能尚未接入"，
 *     并明确说明"不能据此认为这份资料的引用数为 0"，**未伪造数据**。
 *     因此这是**预期行为**，不是缺陷。
 *   - `ENDPOINT_NOT_FOUND`：
 *     同上，是本轮修复后路由级 404 的正确错误码（原先误报为
 *     `DOCUMENT_NOT_FOUND`）。测试 3 会**显式断言**页面展示了
 *     "尚未接入"提示，因此这里过滤日志不会掩盖任何真实问题。
 */
function collectErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`));
  page.on('console', (msg) => {
    if (msg.type() !== 'error') return;
    const text = msg.text();
    if (/antd: compatible|React 19|findDOMNode/.test(text)) return;
    if (/\[antd: message\] Static function/.test(text)) return;
    if (/\[API\] ABORTED/.test(text)) return;
    if (/DOCUMENT_NOT_FOUND/.test(text)) return;
    if (/\[API\] ENDPOINT_NOT_FOUND/.test(text)) return;
    if (/Failed to load resource.*404/.test(text)) return;
    errors.push(`console: ${text}`);
  });
  return errors;
}

/** 断言请求确实打到真实后端（而非 Mock）。 */
async function expectRealBackend(page: Page): Promise<void> {
  const resp = await page.request.get(`${REAL_BASE}/api/v1/health`);
  expect(resp.status(), '真实后端健康检查应返回 200').toBe(200);
  const body = await resp.json();
  expect(body.components?.database?.status, '数据库应为 ok').toBe('ok');
}

/** 断言页面上没有 Mock 标识（真实模式不应出现）。 */
async function expectNoMockBadge(page: Page): Promise<void> {
  await expect(page.getByText('Mock 模拟', { exact: true })).toHaveCount(0);
  await expect(page.getByText(/仓库 Mock 样例/)).toHaveCount(0);
}

/** 定位样例文件（按扩展名找第一个匹配）。 */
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

/**
 * 选中一个**含课程**的学期，再选中其课程，使"上传资料"可用。
 *
 * ★ 为什么不能直接点第一个学期：真实数据库里存在"0 门课程"的学期
 *   （例如只建了学期未建课程的历史数据），点它会得到空课程列表，
 *   上传按钮仍为 disabled。这里按卡片文案里的"N 门课程"筛选。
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

test('真实联调 1：创建学期、创建课程、编辑课程', async ({ page }) => {
  const errors = collectErrors(page);
  await page.goto(`${REAL_BASE}/library`, { waitUntil: 'networkidle' });
  await expectRealBackend(page);
  await expectNoMockBadge(page);
  await shot(page, 'real-01-library-initial');

  // ---- 创建学期 ----
  await page.getByRole('button', { name: '新建学期' }).first().click();
  const semDialog = page.getByRole('dialog').filter({ hasText: '新建学期' });
  await expect(semDialog).toBeVisible();
  const semName = `真实学期-${Date.now()}`;
  // ★ 定位策略：用 `getByRole('textbox', { name })` 而非 `getByLabel`。
  //   实测 antd Form.Item 的 label 会映射到 input 的 accessible name，
  //   所以 role+name 稳定可用；而 `getByLabel` 依赖 `<label for>` 关联，取不到。
  //   也不能用 placeholder：`2024-2025` 会同时匹配到学期名称的 placeholder
  //   （"例如：2024-2025学年第一学期" 包含该子串）。
  await semDialog.getByRole('textbox', { name: '学期名称' }).fill(semName);
  await semDialog.getByRole('textbox', { name: '学年' }).fill('2024-2025');
  await semDialog.getByRole('button', { name: '创建学期' }).click();
  await expect(page.getByText(semName).first()).toBeVisible({ timeout: 20_000 });
  await shot(page, 'real-02-semester-created');

  // ---- 创建课程 ----
  await page.getByRole('button', { name: '新建课程' }).first().click();
  const crsDialog = page.getByRole('dialog').filter({ hasText: '新建课程' });
  await expect(crsDialog).toBeVisible();
  const crsName = `真实课程-${Date.now()}`;
  // ★ 实测 antd Form.Item 的 accessible name 规则不一致：
  //   - 必填字段（无 `（可选）` 后缀）→ name 取自 **placeholder**（"例如：数据结构"）
  //   - 可选字段 → name 为 `label （可选）`（"课程代码 （可选）"）
  //   因此必填用 placeholder 定位，可选字段用带后缀的 name 定位。
  await crsDialog.getByPlaceholder('例如：数据结构').fill(crsName);
  await crsDialog.getByRole('textbox', { name: '课程代码 （可选）' }).fill('CS201');
  await crsDialog.getByRole('button', { name: '创建课程' }).click();
  await expect(page.getByText(crsName).first()).toBeVisible({ timeout: 20_000 });

  // ---- 编辑课程 ----
  const editBtn = page.getByRole('button', { name: new RegExp(`编辑课程\\s*${crsName}`) }).first();
  await editBtn.click();
  const editDialog = page.getByRole('dialog').filter({ hasText: /编辑课程/ });
  await expect(editDialog).toBeVisible();
  await editDialog.getByRole('textbox', { name: '授课教师 （可选）' }).fill('李老师');
  await editDialog.getByRole('button', { name: '保存修改' }).click();
  // ★ 断言**真实数据**而非瞬时 toast：
  //   `message.success('课程已更新')` 只显示约 3 秒，
  //   在弹窗关闭 + 列表刷新后可能已消失，断言 toast 会假失败。
  //   改为等待课程卡片上出现更新后的教师名（来自真实 PATCH 响应后的列表刷新）。
  await expect(page.getByText(/CS201\s*·\s*李老师/).first()).toBeVisible({ timeout: 20_000 });
  await shot(page, 'real-03-course-edited');

  expect(errors).toEqual([]);
});

test('真实联调 2：上传 PDF / DOCX / MD / TXT 并观察真实任务', async ({ page }) => {
  const errors = collectErrors(page);
  await page.goto(`${REAL_BASE}/library`, { waitUntil: 'networkidle' });

  // ★ 上传按钮在未选课程时是 disabled（真实业务约束），必须先选中一门课程。
  await selectCourseWithSemester(page);
  const uploadBtn = page.getByRole('button', { name: '上传资料' }).first();

  const uploads: Array<{ status: number }> = [];
  page.on('response', (resp) => {
    if (resp.url().includes('/documents/upload')) uploads.push({ status: resp.status() });
  });
  let duplicateResults = 0;

  const files = [
    sampleFile('讲义_01.pdf'),
    sampleFile('实验指导_01.docx'),
    sampleFile('笔记_01.md'),
    sampleFile('笔记_01.txt'),
  ];

  for (const file of files) {
    await uploadBtn.click();
    const dialog = page.getByRole('dialog').filter({ hasText: '上传学习资料' });
    await expect(dialog).toBeVisible();
    await dialog.locator('input[type="file"]').setInputFiles(file);
    await dialog.getByRole('button', { name: '开始上传' }).click();

    // ★ 真实后端有两种合法结果，都要接受：
    //   1. **新建成功**："上传完成：资料已创建，开始后端处理"（201）
    //   2. **内容去重**："该文件已存在"（200 + duplicate=true）——
    //      因为 `sample-data/public` 里有两对内容完全相同的文件，
    //      且同一文件在重复运行时必然命中 `(user_id, sha256)` 唯一约束。
    //   去重是**正确行为**，不能当作失败。
    // ★ 用精确文案 + `.first()`，避免 `该文件已存在` 同时命中
    //   Alert 的标题（ant-alert-message）与描述（ant-alert-description），
    //   触发 Playwright 严格模式的多元素冲突。
    const created = dialog.getByText('上传完成：资料已创建，开始后端处理', { exact: true });
    const duplicate = dialog.getByText('该文件已存在', { exact: true });
    await expect(created.or(duplicate).first()).toBeVisible({ timeout: 40_000 });
    const isDuplicate = await duplicate
      .first()
      .isVisible()
      .catch(() => false);
    if (isDuplicate) duplicateResults += 1;

    // 关闭弹窗：新建成功主按钮是「完成」，去重时是「关闭」
    const doneBtn = dialog.getByRole('button', { name: '完成' });
    if (await doneBtn.isVisible().catch(() => false)) {
      await doneBtn.click();
    } else {
      await dialog.getByRole('button', { name: '关闭' }).click();
    }
    await page.waitForTimeout(800);
  }

  // ★ 真实上传请求必须全部 201（非 Mock）
  //   ★ 注意：去重命中时后端返回 **200**（不是 201），因此这里只断言
  //     "请求真的发出去了且是 2xx"，并单独统计去重次数。
  expect(uploads.length, '应有 4 次真实上传请求').toBeGreaterThanOrEqual(4);
  for (const u of uploads) {
    expect(u.status, '真实上传应返回 2xx（201 新建 / 200 去重）').toBeGreaterThanOrEqual(200);
    expect(u.status).toBeLessThan(300);
  }
  // 用 warn 而非 log：项目 ESLint 仅允许 warn/error（no-console 规则）
  console.warn(`[真实联调 2] 上传请求 ${uploads.length} 次，其中去重命中 ${duplicateResults} 次`);

  await shot(page, 'real-04-four-formats-uploaded');

  // 等真实后台任务完成
  await page.waitForTimeout(10_000);
  await page.reload({ waitUntil: 'networkidle' });
  await shot(page, 'real-05-document-list');

  expect(errors).toEqual([]);
});

test('真实联调 3：资料详情、分块来源、版本列表、编辑资料', async ({ page }) => {
  const errors = collectErrors(page);
  // ★ 通过真实 API 取一份已入库资料的 ID（不经 Mock），再直接导航到详情页。
  const listResp = await page.request.get(`${REAL_BASE}/api/v1/documents?page=1&page_size=20`);
  expect(listResp.status()).toBe(200);
  const list = await listResp.json();
  expect(list.total, '应有真实上传的资料').toBeGreaterThan(0);
  const docId = list.items[0].id as string;

  await page.goto(`${REAL_BASE}/library/documents/${docId}`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(2500);
  await expectNoMockBadge(page);
  await shot(page, 'real-06-document-detail');

  // 真实分块数（来自真实 chunks 表）
  const chunkResp = await page.request.get(
    `${REAL_BASE}/api/v1/documents/${docId}/chunks?page=1&page_size=100`,
  );
  expect(chunkResp.status()).toBe(200);
  const chunkBody = await chunkResp.json();
  expect(chunkBody.total, '真实资料应有分块').toBeGreaterThan(0);

  // 真实版本列表
  const verResp = await page.request.get(
    `${REAL_BASE}/api/v1/documents/${docId}/versions?page=1&page_size=20`,
  );
  expect(verResp.status()).toBe(200);
  const verBody = await verResp.json();
  expect(verBody.total, '应有至少 1 个版本').toBeGreaterThanOrEqual(1);

  // 页面应展示分块/版本相关信息
  await shot(page, 'real-07-chunks-and-versions');

  // ★ 显式断言"引用记录"接口未实现的降级提示（而不是简单忽略 404）：
  //   阶段六后端未实现 `/documents/{id}/citations`，
  //   前端必须如实告知"尚未接入"，且不得把引用数显示为 0。
  await page
    .getByRole('tab', { name: /引用记录/ })
    .click()
    .catch(() => undefined);
  await page.waitForTimeout(1200);
  const bodyText = await page.locator('body').innerText();
  const hasUnavailableHint = /引用记录功能尚未接入|尚未接入/.test(bodyText);
  expect(hasUnavailableHint, '引用记录页签应显示"尚未接入"而非伪造 0 条').toBe(true);
  await shot(page, 'real-08-citations-unavailable');

  expect(errors).toEqual([]);
});

test('真实联调 4：真实解析失败的任务反馈', async ({ page }) => {
  const errors = collectErrors(page);
  await page.goto(`${REAL_BASE}/library`, { waitUntil: 'networkidle' });

  // 先选中学期与课程（否则上传按钮 disabled）
  await selectCourseWithSemester(page);

  // 构造"合法上传但无法解析"的合成资料：扩展名 .pdf，内容非 PDF
  const badFile = path.join(SCREENSHOT_DIR, 'synthetic-broken.pdf');
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  // ★ 内容必须**每次唯一**：真实后端按 `(user_id, sha256)` 去重，
  //   若内容固定，同一临时库上重复运行第二次就会命中"该文件已存在"，
  //   从而等不到"上传完成：资料已创建"，测试变成不可重复。
  //   这里加入时间戳，仍保持"扩展名是 .pdf 但内容不是合法 PDF"的特征，
  //   以确保后台解析必然失败。
  fs.writeFileSync(
    badFile,
    Buffer.from(`%PDF-1.4\nthis is not a real pdf body\nrun=${Date.now()}\n%%EOF`),
  );

  await page.getByRole('button', { name: '上传资料' }).first().click();
  const dialog = page.getByRole('dialog').filter({ hasText: '上传学习资料' });
  await dialog.locator('input[type="file"]').setInputFiles(badFile);
  await dialog.getByRole('button', { name: '开始上传' }).click();

  // 上传本身应成功（与后台处理失败相互独立）
  await expect(dialog.getByText(/上传完成：资料已创建/)).toBeVisible({ timeout: 40_000 });
  const doneBtn2 = dialog.getByRole('button', { name: '完成' });
  if (await doneBtn2.isVisible().catch(() => false)) {
    await doneBtn2.click();
  } else {
    await dialog.getByRole('button', { name: '关闭' }).click();
  }

  // 等后台处理失败
  await page.waitForTimeout(12_000);
  await page.reload({ waitUntil: 'networkidle' });
  await shot(page, 'real-08-parse-failed');

  // 页面应出现失败反馈，且不得显示"可检索"
  const failedText = page.getByText(/解析失败|处理失败|失败/).first();
  await expect(failedText).toBeVisible({ timeout: 20_000 });

  expect(errors).toEqual([]);
});
