/**
 * 阶段七统一集成 · 真实浏览器联调。
 *
 * 前置由执行者显式启动：真实 FastAPI + 真实 React（VITE_USE_MOCK=false）+
 * 隔离 SQLite/storage/Chroma + 真实本地 qwen3-embedding:0.6b Ollama +
 * 明确标识的 localhost 受控 LLM 替身（不是 DeepSeek、不产生付费调用）。
 * 未设置 XUEMAI_REAL_BASE_URL 时不运行；不得用 Mock 结果代替本组结果。
 */

import fs from 'node:fs';
import path from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import {
  acknowledgePrivacyIfNeeded,
  expectNoHorizontalOverflow,
  saveStage07Screenshot,
} from './helpers';

const BASE_URL = process.env.XUEMAI_REAL_BASE_URL ?? '';
const EVIDENCE_DIR =
  process.env.XUEMAI_REAL_OUTPUT_DIR ?? path.resolve(process.cwd(), 'test-results-stage07-real');

test.skip(!BASE_URL, '需要显式设置 XUEMAI_REAL_BASE_URL 指向真实前端（禁止 Mock 回退）');
test.describe.configure({ mode: 'serial' });

function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  return errors;
}

async function assertRealMode(page: Page): Promise<void> {
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);
  await acknowledgePrivacyIfNeeded(page);
}

async function sendQuestion(page: Page, question: string): Promise<string> {
  const input = page.getByRole('textbox', { name: '输入学习问题' });
  await input.fill(question);
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes('/api/v1/chat/stream') && response.request().method() === 'POST',
    { timeout: 30_000 },
  );
  await page.getByRole('button', { name: '发送' }).click();
  const response = await responsePromise;
  expect(response.status(), '真实 SSE 必须返回 200').toBe(200);
  return await response.text();
}

interface ParsedSse {
  event: string;
  data: Record<string, unknown>;
}

function parseSse(raw: string): ParsedSse[] {
  const items: ParsedSse[] = [];
  let currentEvent = 'message';
  let dataLines: string[] = [];
  const flush = (): void => {
    if (dataLines.length === 0) return;
    items.push({
      event: currentEvent,
      data: JSON.parse(dataLines.join('\n')) as Record<string, unknown>,
    });
    currentEvent = 'message';
    dataLines = [];
  };
  for (const line of raw.replace(/\r\n/g, '\n').split('\n')) {
    if (line === '') {
      flush();
    } else if (line.startsWith('event:')) {
      currentEvent = line.slice(6).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  flush();
  return items;
}

async function refreshNewSession(page: Page): Promise<void> {
  await page.getByRole('button', { name: '新建会话' }).click();
  await expect(page.getByRole('textbox', { name: '输入学习问题' })).toBeVisible();
}

test('真实整合：多工具 SSE、引用/状态、历史恢复与双分辨率', async ({ page, context }) => {
  test.setTimeout(150_000);
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  const pageErrors = collectPageErrors(page);
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  let streamRequestId = '';
  let streamDataChunks = 0;
  cdp.on('Network.requestWillBeSent', (event) => {
    if (event.request.url.includes('/api/v1/chat/stream')) streamRequestId = event.requestId;
  });
  cdp.on('Network.dataReceived', (event) => {
    if (event.requestId === streamRequestId) streamDataChunks += 1;
  });

  await page.goto('/chat', { waitUntil: 'networkidle' });
  await assertRealMode(page);
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);

  const rawSse = await sendQuestion(
    page,
    '多工具：请结合检索结果回答二叉搜索树查找复杂度与 B+ 树范围查询。',
  );
  const parsed = parseSse(rawSse);
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'sse-multitool.txt'), rawSse, 'utf-8');
  const names = parsed.map((item) => item.event);
  const toolStarts = parsed.filter((item) => item.event === 'tool_start');
  const toolResults = parsed.filter((item) => item.event === 'tool_result');
  const done = parsed.filter((item) => item.event === 'done');
  expect(names[0], 'agent_start 必须首个').toBe('agent_start');
  expect(names.at(-1), 'done 必须唯一终点').toBe('done');
  expect(done).toHaveLength(1);
  expect(toolStarts).toHaveLength(2);
  expect(toolResults).toHaveLength(2);
  expect(toolStarts.map((item) => item.data.step)).toEqual([1, 2]);
  expect(names.filter((name) => name === 'plan_ready').length).toBeGreaterThanOrEqual(1);
  expect(names).toContain('retrieval_result');
  expect(names).toContain('citation');
  expect(names.filter((name) => name === 'answer_delta').length).toBeGreaterThanOrEqual(2);
  expect(done[0]?.data.status, '真实回答必须完成').toBe('succeeded');
  expect(done[0]?.data.semantic_support, '合法引用不等于语义已核验').toBe('not_checked');
  expect(streamDataChunks, '浏览器网络至少分多次收到 SSE 字节').toBeGreaterThan(1);

  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log).toContainText('B+ 树非叶子节点存键和指针', { timeout: 30_000 });
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 30_000 });
  await expect(page.getByText('语义未核验', { exact: true }).first()).toBeVisible();

  const rightPanel = page.locator('aside[aria-label="引用与知识脉络"]');
  await expect(rightPanel.getByText('引用合法', { exact: true }).first()).toBeVisible();
  await expect(rightPanel.getByText('来源文件可访问', { exact: true }).first()).toBeVisible();

  await page.getByRole('button', { name: /^执行轨迹/ }).click();
  await expect(page.getByText('公开执行计划', { exact: true })).toBeVisible();
  await expect(page.getByText('search_knowledge：B+ 树 非叶子节点 范围查询').first()).toBeVisible();
  await expect(page.getByText('search_knowledge：冒泡排序 时间复杂度').first()).toBeVisible();
  await expect(page.getByText('不展示模型隐藏推理、完整提示词或完整上下文').first()).toBeVisible();

  await expectNoHorizontalOverflow(page);
  await saveStage07Screenshot(page, 'stage07-real-multitool-1366x768');
  await page.setViewportSize({ width: 1920, height: 1080 });
  await expectNoHorizontalOverflow(page);
  await saveStage07Screenshot(page, 'stage07-real-multitool-1920x1080');
  await page.setViewportSize({ width: 1366, height: 768 });

  // 真实会话/消息历史来自 SQLite，刷新后仍可恢复，不得依赖 Mock sessionStorage。
  await page.reload({ waitUntil: 'networkidle' });
  await assertRealMode(page);
  await expect(page.getByRole('log', { name: '对话消息' })).toContainText(
    'B+ 树非叶子节点存键和指针',
    { timeout: 30_000 },
  );
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden();
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, 'sse-multitool-summary.json'),
    JSON.stringify(
      {
        names,
        done: done[0]?.data,
        toolSteps: toolStarts.map((item) => item.data.step),
        dataChunks: streamDataChunks,
      },
      null,
      2,
    ),
    'utf-8',
  );
});

test('真实引用：PDF 返回页的真实 PDF.js 页级定位，不是演示样张或高亮伪造', async ({ page }) => {
  test.setTimeout(120_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/chat', { waitUntil: 'networkidle' });
  await assertRealMode(page);
  await refreshNewSession(page);

  const rawSse = await sendQuestion(
    page,
    'PDF引用：数据结构课程中快速排序的平均和最坏时间复杂度是多少？',
  );
  const parsed = parseSse(rawSse);
  const citationEvents = parsed.filter((item) => item.event === 'citation');
  expect(citationEvents.length, '必须有一个真实 citation 事件').toBeGreaterThanOrEqual(1);
  expect(citationEvents[0]?.data.citation_index).toBe(1);
  expect(citationEvents[0]?.data.semantic_support).toBe('not_checked');

  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log).toContainText('快速排序平均时间复杂度', { timeout: 30_000 });
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 30_000 });
  const citationButton = log.getByRole('button', { name: /查看引用 1：/ }).first();
  await expect(citationButton).toBeVisible();
  await citationButton.click();

  const drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText('引用来源', { exact: true })).toBeVisible();
  await expect(drawer.getByText(/PDF 第 \d+ 页/).first()).toBeVisible();
  await expect(drawer.getByText(/定位到后端返回的第 \d+ 页/).first()).toBeVisible();
  await expect(drawer.getByText('语义支持：语义未核验')).toBeVisible();
  await expect(drawer.getByText('来源文件可访问', { exact: true })).toBeVisible();
  await expect(page.getByText('Mock 模式：文件预览接口未连接')).toHaveCount(0);

  const canvas = drawer.locator('canvas').first();
  await expect(canvas, '真实 PDF.js 必须从后端原文件渲染 canvas').toBeVisible({
    timeout: 40_000,
  });
  const box = await canvas.boundingBox();
  expect(box?.width ?? 0, 'PDF canvas 宽应来自真实页面渲染').toBeGreaterThan(100);
  expect(box?.height ?? 0, 'PDF canvas 高应来自真实页面渲染').toBeGreaterThan(100);
  await saveStage07Screenshot(page, 'stage07-real-pdf-citation-1366x768');

  await drawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(drawer).toBeHidden();
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实版本：资料详情显示已建立的 v1→v2 当前/历史版本记录', async ({ page }) => {
  test.setTimeout(60_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/library', { waitUntil: 'networkidle' });
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);
  const listResponse = await page.request.get(`${BASE_URL}/api/v1/documents?page=1&page_size=100`);
  expect(listResponse.status()).toBe(200);
  const list = (await listResponse.json()) as {
    items: Array<{ id: string; title: string; version_count: number }>;
  };
  const target = list.items.find((item) => item.title === '数据库原理笔记');
  expect(target, '真实版本验证需要 D06/D07 逻辑文档').toBeTruthy();
  expect(target?.version_count).toBe(2);

  await page.goto(`${BASE_URL}/library/documents/${target?.id}`, { waitUntil: 'networkidle' });
  await expect(page.getByText('数据库原理笔记').first()).toBeVisible();
  await page.getByRole('tab', { name: /版本记录/ }).click();
  const versionPanel = page.getByRole('tabpanel', { name: '版本记录' });
  await expect(versionPanel).toBeVisible({ timeout: 15_000 });
  const currentVersion = versionPanel.locator('article').filter({ hasText: '当前版本' }).first();
  await expect(currentVersion).toContainText('v2');
  await expect(currentVersion).toContainText('可检索');
  const historyVersion = versionPanel.locator('article').filter({ hasText: 'v1' }).first();
  await expect(historyVersion).toContainText('2025-2026-1_数据库原理_笔记_01.md');
  await expect(historyVersion).not.toContainText('当前版本');
  await expect(historyVersion.getByRole('link', { name: '打开原文件' })).toHaveAttribute(
    'href',
    /versions\/.*\/file/,
  );
  await saveStage07Screenshot(page, 'stage07-real-version-history-1366x768');
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实引用与删除：非 PDF 只按章节定位；真实删除后引用失效且不可下载', async ({ page }) => {
  test.setTimeout(180_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/chat', { waitUntil: 'networkidle' });
  await assertRealMode(page);
  await refreshNewSession(page);

  const rawSse = await sendQuestion(
    page,
    '非PDF引用：数据库原理笔记第2版第4章讲了哪些索引结构和查询优化知识？',
  );
  const citation = parseSse(rawSse).find((item) => item.event === 'citation');
  expect(citation?.data.document_title).toBe('数据库原理笔记');
  expect(citation?.data.page_no).toBeNull();
  expect(citation?.data.semantic_support ?? 'not_checked').toBe('not_checked');

  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log).toContainText('数据库原理笔记第2版介绍了 B+ 树结构', { timeout: 30_000 });
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 30_000 });
  await log
    .getByRole('button', { name: /查看引用 1：/ })
    .first()
    .click();
  let drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText(/该引用来自非 PDF 资料（MD）/)).toBeVisible();
  await expect(
    drawer.getByText(/仅按后端返回的章节\/段落与原文摘录定位，不虚构页码、PDF 坐标或高亮矩形/),
  ).toBeVisible();
  await expect(drawer.getByText('来源位置').locator('..')).not.toContainText('PDF 第');
  await expect(drawer.locator('canvas')).toHaveCount(0);
  // Ant Design renders a link-styled Button with href as an anchor (role=link).
  await expect(drawer.getByRole('link', { name: '打开来源文件' })).toBeVisible();
  await saveStage07Screenshot(page, 'stage07-real-nonpdf-citation-1366x768');
  await drawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(drawer).toBeHidden();

  // Use the real documented DELETE API from the browser context, then prove the
  // UI keeps only an invalid snapshot and exposes no file/PDF download entry.
  const listResponse = await page.request.get(`${BASE_URL}/api/v1/documents?page=1&page_size=100`);
  expect(listResponse.status()).toBe(200);
  const list = (await listResponse.json()) as { items: Array<{ id: string; title: string }> };
  const target = list.items.find((item) => item.title === '数据库原理笔记');
  expect(target, '真实资料库中应有数据库原理笔记').toBeTruthy();
  const deleted = await page.request.delete(`${BASE_URL}/api/v1/documents/${target?.id}`);
  expect(deleted.status()).toBe(204);

  await page.reload({ waitUntil: 'networkidle' });
  await assertRealMode(page);
  await expect(log).toContainText('数据库原理笔记第2版介绍了 B+ 树结构', { timeout: 30_000 });
  await log
    .getByRole('button', { name: /查看引用 1：/ })
    .first()
    .click();
  drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText('引用已失效', { exact: true }).first()).toBeVisible();
  await expect(drawer.getByText('引用已失效（仅保留快照）')).toBeVisible();
  await expect(drawer.getByText('来源文件不可用').first()).toBeVisible();
  await expect(drawer.getByText('语义支持：语义未核验')).toBeVisible();
  await expect(drawer.getByRole('link', { name: '打开来源文件' })).toHaveCount(0);
  await expect(drawer.locator('canvas')).toHaveCount(0);
  await expect(drawer.locator('a[href*="/file"]')).toHaveCount(0);
  await saveStage07Screenshot(page, 'stage07-real-deleted-citation-invalid-1366x768');
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实无答案：零证据时明确拒答，不伪造引用或成功状态', async ({ page }) => {
  test.setTimeout(120_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/chat', { waitUntil: 'networkidle' });
  await assertRealMode(page);
  await refreshNewSession(page);

  const rawSse = await sendQuestion(
    page,
    '无答案测试：当前资料是否详细说明了量子纠缠的实验装置和测量方法？',
  );
  const parsed = parseSse(rawSse);
  const done = parsed.find((item) => item.event === 'done');
  expect(done?.data.status, '无证据只能是降级，不是 succeeded').toBe('degraded');
  expect(done?.data.citation_status).toBe('none');
  expect(done?.data.evidence_supported).toBe(false);
  expect(done?.data.semantic_support).toBe('not_checked');
  expect(parsed.some((item) => item.event === 'citation')).toBe(false);

  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log).toContainText('当前资料不足以回答该问题', { timeout: 30_000 });
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 30_000 });
  await expect(page.getByText('安全降级', { exact: true }).first()).toBeVisible();
  await expect(log.getByRole('button', { name: /查看引用/ })).toHaveCount(0);
  await saveStage07Screenshot(page, 'stage07-real-no-answer-degraded-1366x768');
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实取消与切换：停止本地接收保留未完成状态，旧请求迟到内容不泄漏到新会话', async ({
  page,
}) => {
  test.setTimeout(120_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/chat', { waitUntil: 'networkidle' });
  await assertRealMode(page);
  await refreshNewSession(page);
  const input = page.getByRole('textbox', { name: '输入学习问题' });
  await input.fill('取消测试：请稍后给出一个回答。');
  await page.getByRole('button', { name: '发送' }).click();
  await expect(page.getByRole('button', { name: '停止生成' })).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: '停止生成' }).click();
  await expect(page.getByText('已停止生成', { exact: true }).first()).toBeVisible();
  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log.getByText('未完成', { exact: true }).first()).toBeVisible();
  await expect(
    page.getByText(/停止操作只终止本地接收，不代表后端已停止生成或撤销已保存的消息/).first(),
  ).toBeVisible();

  // The controlled stand-in deliberately waits 3s before its first response.
  // After switching sessions, a late backend completion must not bleed here.
  await refreshNewSession(page);
  await page.waitForTimeout(4200);
  await expect(page.getByText('取消后不应显示这段迟到回答')).toHaveCount(0);
  await expect(page.getByRole('button', { name: '停止生成' })).toHaveCount(0);
  await saveStage07Screenshot(page, 'stage07-real-cancel-switch-1366x768');
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实异常断流：实际 SSE 在 done 前被截断时必须标记失败并保留部分证据，不视为完成', async ({
  page,
}) => {
  test.setTimeout(150_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/chat', { waitUntil: 'networkidle' });
  await assertRealMode(page);
  await refreshNewSession(page);

  let truncatedEventCount = 0;
  let originalDoneCount = 0;
  await page.route('**/api/v1/chat/stream', async (route) => {
    const original = await route.fetch();
    const body = await original.text();
    originalDoneCount = parseSse(body).filter((item) => item.event === 'done').length;
    const doneMarker = body.indexOf('event: done');
    const withoutDone = doneMarker >= 0 ? body.slice(0, doneMarker) : body;
    truncatedEventCount = parseSse(withoutDone).length;
    await route.fulfill({
      status: original.status(),
      headers: {
        ...original.headers(),
        'content-type': 'text/event-stream; charset=utf-8',
        'cache-control': 'no-cache',
      },
      body: withoutDone,
    });
  });

  const raw = await sendQuestion(page, '断流测试：请给出一个用于验证 SSE 异常断流的回答。');
  const parsed = parseSse(raw);
  expect(originalDoneCount, '真实后端原始流确有唯一 done').toBe(1);
  expect(parsed.some((item) => item.event === 'done')).toBe(false);
  expect(parsed.some((item) => item.event === 'agent_start')).toBe(true);
  expect(truncatedEventCount).toBeGreaterThan(2);

  await expect(page.getByText(/SSE_PROTOCOL_ERROR/).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/SSE 流在收到 done 事件前已结束/).first()).toBeVisible();
  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log.getByText('未完成', { exact: true }).first()).toBeVisible();
  // The answer itself arrived only after it had been validated/persisted; the
  // truncated transport still lacks done, so this is not a successful run.
  await expect(log).toContainText('这是用于验证 SSE 异常断流处理的受控回答');
  await expect(page.getByRole('button', { name: '停止生成' })).toHaveCount(0);
  await saveStage07Screenshot(page, 'stage07-real-sse-truncated-1366x768');
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实图谱/时间线：自动入库后的真实概念、关系和时间线只声明当前资料范围', async ({ page }) => {
  test.setTimeout(130_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/graph', { waitUntil: 'networkidle' });
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);
  await expect(page.getByText('Mock 样例图谱只覆盖机器学习课程')).toHaveCount(0);
  const canvas = page.locator('[role="img"][aria-label^="知识脉络图谱"] canvas').first();
  await expect(canvas).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/个节点 · \d+ 条关系 · 范围：/)).toBeVisible();

  await page.getByLabel('搜索当前图谱概念').fill('二叉搜索树');
  const locateNode = page.getByRole('button', { name: /二叉搜索树.*定位节点/ }).first();
  await expect(locateNode).toBeVisible({ timeout: 15_000 });
  await locateNode.click();
  const detail = page.getByRole('complementary', { name: '节点与关系详情' });
  await expect(detail.getByText('概念类别')).toBeVisible();
  await expect(detail.getByText('二叉搜索树').first()).toBeVisible();
  await detail.getByRole('button', { name: '查看跨学期时间线（含关联资料）' }).click();

  const drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText('跨学期时间线 · 二叉搜索树', { exact: true })).toBeVisible();
  await expect(drawer.getByText(/当前资料库与当前查询范围/).first()).toBeVisible();
  await expect(drawer.getByText(/Mock 时间线样例/)).toHaveCount(0);
  await expect(drawer.getByText(/2024-2025|2025-2026/).first()).toBeVisible();
  await saveStage07Screenshot(page, 'stage07-real-graph-timeline-1366x768');
  await drawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(drawer).toBeHidden();
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});

test('真实上传、解析、向量索引与 READY：通过浏览器上传并检索到新资料', async ({ page }) => {
  test.setTimeout(200_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/library', { waitUntil: 'networkidle' });
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);

  // 选一个真实已有课程的学期，再选课程（上传按钮在未选课程时是真实的业务禁用态）。
  const semCards = page.getByRole('button', { name: /选择学期/ });
  const semCount = await semCards.count();
  expect(semCount, '隔离真实库应已有合成学期').toBeGreaterThan(0);
  let chosen = false;
  for (let index = 0; index < semCount; index += 1) {
    const card = semCards.nth(index);
    const text = (await card.textContent()) ?? '';
    const countMatch = text.match(/(\d+)\s*门课程/);
    if (!countMatch || Number(countMatch[1]) === 0) continue;
    await card.click();
    await page.waitForTimeout(600);
    const courses = page.getByRole('button', { name: /选择课程/ });
    if ((await courses.count()) === 0) continue;
    await courses.first().click();
    await page.waitForTimeout(500);
    chosen = true;
    break;
  }
  expect(chosen, '必须能选中一门真实课程').toBe(true);
  const uploadButton = page.getByRole('button', { name: '上传资料' }).first();
  await expect(uploadButton).toBeEnabled({ timeout: 15_000 });

  const unique = `zxqvstage${Date.now()}`;
  const title = `阶段七真实上传 ${unique}`;
  const content = `学脉通真实浏览器上传唯一标识 ${unique}。这是一份用于验证真实解析、向量化和索引 READY 的合成文本。`;
  await uploadButton.click();
  const dialog = page.getByRole('dialog').filter({ hasText: '上传学习资料' });
  await expect(dialog).toBeVisible({ timeout: 15_000 });
  await dialog.locator('input[type="file"]').setInputFiles({
    name: `${unique}.txt`,
    mimeType: 'text/plain',
    buffer: Buffer.from(content, 'utf-8'),
  });
  await dialog.getByPlaceholder('例如：数据结构课件').first().fill(title);
  const uploadResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes('/api/v1/documents/upload') && response.request().method() === 'POST',
    { timeout: 30_000 },
  );
  await dialog.getByRole('button', { name: '开始上传' }).click();
  const uploadResponse = await uploadResponsePromise;
  expect(uploadResponse.status(), '唯一内容应真实新建 201').toBe(201);
  const uploaded = (await uploadResponse.json()) as {
    document: { id: string };
    version: { id: string };
  };
  expect(uploaded.document.id).toBeTruthy();

  await expect(dialog.getByText('上传完成：资料已创建，开始后端处理', { exact: true })).toBeVisible(
    {
      timeout: 30_000,
    },
  );
  // 真实解析 + 真实 Ollama 向量化 + Chroma 写入 + SQLite READY 必须全部完成。
  await expect(dialog.getByText('处理完成：索引状态为可检索', { exact: true })).toBeVisible({
    timeout: 120_000,
  });
  await saveStage07Screenshot(page, 'stage07-real-upload-index-ready-1366x768');
  const doneButton = dialog.getByRole('button', { name: '完成' });
  if (await doneButton.isVisible().catch(() => false)) await doneButton.click();
  else await dialog.getByRole('button', { name: '关闭' }).click();
  await expect(dialog).toBeHidden();

  const detailResponse = await page.request.get(
    `${BASE_URL}/api/v1/documents/${uploaded.document.id}`,
  );
  expect(detailResponse.status()).toBe(200);
  const detail = (await detailResponse.json()) as {
    current_version: { id: string; status: string };
    version_count: number;
  };
  expect(detail.current_version.id).toBe(uploaded.version.id);
  expect(detail.current_version.status).toBe('ready');
  expect(detail.version_count).toBe(1);

  await page.reload({ waitUntil: 'networkidle' });
  const card = page.locator('article[class*="_docCard_"]').filter({ hasText: unique }).first();
  await expect(card).toBeVisible({ timeout: 25_000 });

  // 本段用真实 hybrid（真实 Ollama 查询向量 + BM25）确认新资料已经进入可检索索引。
  const searchResponse = await page.request.post(`${BASE_URL}/api/v1/search`, {
    data: { query: unique, mode: 'hybrid', top_n: 5 },
  });
  expect(searchResponse.status()).toBe(200);
  const search = (await searchResponse.json()) as {
    results: Array<{ document?: { id?: string; title?: string } }>;
    timing: Record<string, unknown>;
  };
  expect(search.results.length).toBeGreaterThan(0);
  expect(search.results[0]?.document?.id).toBe(uploaded.document.id);
  expect(search.timing).toBeTruthy();
  expect(pageErrors, `页面未捕获错误：\n${pageErrors.join('\n')}`).toEqual([]);
});
