/**
 * 阶段八统一集成 · 真实前后端系统联调（不是 Mock 验收）。
 *
 * 前置：真实 FastAPI（隔离 SQLite/Chroma/文件存储）、真实 Vite VITE_USE_MOCK=false、
 * 本地 Ollama embedding、只监听 loopback 的受控 HTTP 模型替身。
 * 未设置 XUEMAI_REAL_BASE_URL 时整组跳过；所有模型回答均为 LOCAL-STANDIN 工程验证，
 * 不是 DeepSeek 正式结果，不产生真实付费调用。
 */

import fs from 'node:fs';
import path from 'node:path';

import { expect, test, type APIRequestContext, type Page } from '@playwright/test';

import { acknowledgePrivacyIfNeeded, expectNoHorizontalOverflow, expectNoPageErrors } from './helpers';

const BASE_URL = process.env.XUEMAI_REAL_BASE_URL ?? '';
const API_BASE_URL = process.env.XUEMAI_REAL_API_BASE_URL ?? `${BASE_URL}/api/v1`;
const API_ORIGIN = (() => {
  try {
    return new URL(API_BASE_URL).origin;
  } catch {
    return '';
  }
})();
const SCREENSHOT_DIR =
  process.env.XUEMAI_REAL_SCREENSHOT_DIR ??
  path.resolve(process.cwd(), '..', '..', 'stage-08-integration-work', 'screenshots', 'real-e2e');

test.skip(!BASE_URL, '需要显式设置 XUEMAI_REAL_BASE_URL 指向真实 Vite 前端；不得用 Mock 回退');
test.describe.configure({ mode: 'serial' });

interface HistoryScope {
  include_history: boolean;
  version_ids: string[];
}

interface RuntimeDoc {
  id: string;
  title: string;
  current_version: { id: string; version_no: number; file_name: string };
  version_count: number;
}

interface RuntimeVersion {
  id: string;
  version_no: number;
  file_name: string;
  status: string;
}

interface ParsedSse {
  event: string;
  data: Record<string, unknown>;
}

interface Capture {
  raw: string;
  requestBody: Record<string, unknown>;
  status: number;
}

interface RuntimeHistory {
  docId: string;
  title: string;
  v1: RuntimeVersion;
  v2: RuntimeVersion;
}

function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  return errors;
}

function saveRealScreenshot(page: Page, name: string): Promise<Buffer> {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  return page.screenshot({ path: path.join(SCREENSHOT_DIR, `${name}.png`), fullPage: false });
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
    if (line === '') flush();
    else if (line.startsWith('event:')) currentEvent = line.slice(6).trim();
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
  }
  flush();
  return items;
}

async function getJson<T>(context: APIRequestContext, url: string): Promise<T> {
  const response = await context.get(url);
  expect(response.status(), `GET ${url}`).toBe(200);
  return (await response.json()) as T;
}

async function getRuntimeHistory(context: APIRequestContext): Promise<RuntimeHistory> {
  const docs = await getJson<{ items: RuntimeDoc[] }>(
    context,
    `${API_BASE_URL}/documents?page_size=100`,
  );
  const doc = docs.items.find((item) => item.title === '数据库原理笔记');
  expect(doc, '隔离真实库必须存在 D06/D07 逻辑文档 数据库原理笔记').toBeTruthy();
  if (!doc) throw new Error('missing runtime doc 数据库原理笔记');
  const versions = await getJson<{ items: RuntimeVersion[] }>(
    context,
    `${API_BASE_URL}/documents/${doc.id}/versions?page_size=100`,
  );
  const v1 = versions.items.find((item) => item.version_no === 1);
  const v2 = versions.items.find((item) => item.version_no === 2);
  expect(v1, 'D06 v1 必须来自真实 runtime').toBeTruthy();
  expect(v2, 'D07 v2 必须来自真实 runtime').toBeTruthy();
  if (!v1 || !v2) throw new Error('missing runtime v1/v2');
  expect(v1.file_name).toContain('_笔记_01.md');
  expect(v2.file_name).toContain('_笔记_02.md');
  expect(doc.current_version.id).toBe(v2.id);
  return { docId: doc.id, title: doc.title, v1, v2 };
}

function scopeDrawer(page: Page) {
  return page.locator('.ant-drawer-content').filter({ hasText: '启用历史版本范围' }).last();
}

async function finishScopeDrawer(page: Page): Promise<void> {
  const drawer = scopeDrawer(page);
  await drawer.getByRole('button', { name: /^完\s*成$/ }).click();
  await expect(drawer).toBeHidden();
}

async function enableHistory(page: Page): Promise<void> {
  const drawer = scopeDrawer(page);
  await expect(drawer.getByRole('switch', { name: '启用历史版本范围' })).toBeVisible();
  await drawer.getByRole('switch', { name: '启用历史版本范围' }).click();
  await expect(drawer.getByText(/共 \d+ 个可选版本/)).toBeVisible({ timeout: 20_000 });
}

async function openHistoryDrawer(page: Page): Promise<void> {
  await page
    .getByRole('region', { name: '检索范围' })
    .getByRole('button', { name: '选择版本范围' })
    .click();
  await expect(scopeDrawer(page)).toBeVisible();
}

async function chooseHistoryVersions(
  page: Page,
  options: Array<{ label: RegExp | string }>,
): Promise<void> {
  await openHistoryDrawer(page);
  await enableHistory(page);
  const drawer = scopeDrawer(page);
  for (const option of options) {
    await drawer.getByRole('checkbox', { name: option.label }).check();
  }
  await finishScopeDrawer(page);
}

async function openFreshChat(page: Page): Promise<void> {
  await page.goto('/chat', { waitUntil: 'networkidle' });
  await acknowledgePrivacyIfNeeded(page);
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);
  await expect(page.getByRole('region', { name: '检索范围' })).toBeVisible();
}

async function startNewChat(page: Page): Promise<void> {
  await page.getByRole('button', { name: '新建会话' }).click();
  await expect(page.getByRole('textbox', { name: '输入学习问题' })).toBeVisible();
}

async function sendAndCapture(page: Page, question: string): Promise<Capture> {
  const requestPromise = page.waitForRequest(
    (request) =>
      request.url().includes('/api/v1/chat/stream') && request.method() === 'POST',
  );
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes('/api/v1/chat/stream') && response.request().method() === 'POST',
    { timeout: 60_000 },
  );
  await page.getByRole('textbox', { name: '输入学习问题' }).fill(question);
  await page.getByRole('button', { name: '发送' }).click();
  const request = await requestPromise;
  const response = await responsePromise;
  const raw = await response.text();
  const requestBody = JSON.parse(request.postData() ?? '{}') as Record<string, unknown>;
  expect(response.status(), '真实 SSE HTTP 必须是 200').toBe(200);
  await expect(page.getByRole('button', { name: '停止生成' })).toBeHidden({ timeout: 30_000 });
  await page.waitForTimeout(150);
  return { raw, requestBody, status: response.status() };
}

function expectScope(actual: unknown, expected: HistoryScope, label: string): void {
  expect(actual, `${label} scope`).toEqual(expected);
}

test('真实 q028 历史引用：请求范围、SSE、AgentRun 持久化与刷新恢复', async ({ page }) => {
  test.setTimeout(180_000);
  const pageErrors = collectPageErrors(page);
  await openFreshChat(page);
  const history = await getRuntimeHistory(page.request);
  const expected = { include_history: true, version_ids: [history.v1.id] };

  await chooseHistoryVersions(page, [{ label: '选择 数据库原理笔记 v1（历史版本）' }]);
  const scopeRegion = page.getByRole('region', { name: '检索范围' });
  await expect(scopeRegion.getByText(/已选 1 个版本：数据库原理笔记 v1/)).toBeVisible();

  const capture = await sendAndCapture(
    page,
    '数据库原理笔记第1版第4节「索引初步」对索引的描述是什么？',
  );
  expect(capture.requestBody.include_history).toBe(true);
  expect(capture.requestBody.version_ids).toEqual([history.v1.id]);
  expect(capture.requestBody.question).toBe('数据库原理笔记第1版第4节「索引初步」对索引的描述是什么？');
  const parsed = parseSse(capture.raw);
  const names = parsed.map((item) => item.event);
  expect(names[0]).toBe('agent_start');
  expect(names.at(-1)).toBe('done');
  expect(parsed.filter((item) => item.event === 'done')).toHaveLength(1);
  const start = parsed.find((item) => item.event === 'agent_start');
  const done = parsed.find((item) => item.event === 'done');
  const result = parsed.find((item) => item.event === 'retrieval_result');
  expect(start, '必须有 agent_start').toBeTruthy();
  expect(done, '必须有 done').toBeTruthy();
  expect(result, '必须有 retrieval_result').toBeTruthy();
  if (!start || !done || !result) throw new Error('missing SSE events');
  expectScope(start.data.scope, expected, 'agent_start');
  expectScope(done.data.scope, expected, 'done');
  expectScope(result.data.scope, expected, 'retrieval_result');
  expect(done.data.status).toBe('succeeded');
  expect(done.data.semantic_support).toBe('not_checked');
  expect(Array.isArray(result.data.retrieved_version_ids)).toBe(true);
  expect(result.data.retrieved_version_ids).toContain(history.v1.id);
  expect(
    (result.data.retrieved_version_ids as string[]).every((item) => expected.version_ids.includes(item)),
  ).toBe(true);

  const citation = parsed.find((item) => item.event === 'citation');
  expect(citation, '真实历史回答必须有 citation event').toBeTruthy();
  if (!citation) throw new Error('missing citation event');
  expect(citation.data.version_id).toBe(history.v1.id);
  expect(citation.data.is_current).toBe(false);
  expect(citation.data.semantic_support).toBe('not_checked');
  expect(citation.data.file_available).toBe(true);

  const log = page.getByRole('log', { name: '对话消息' });
  await expect(log).toContainText('终态执行');
  await expect(log).toContainText('实际命中');
  await expect(log).toContainText('数据库原理笔记 v1');
  await expect(log).toContainText('已完成');

  const runId = String(done.data.run_id);
  const run = await getJson<Record<string, unknown>>(page.request, `${API_BASE_URL}/agent/runs/${runId}`);
  expect(run.run_id ?? run.id).toBe(runId);
  expect(run.requested_scope).toEqual(expected);
  expect(run.requested_filters).toEqual({ semester_ids: [], course_ids: [], doc_types: [] });
  expectScope(run.scope, expected, 'AgentRun');
  expect(run.retrieved_version_ids).toEqual(result.data.retrieved_version_ids);

  // 历史引用打开自身精确版本文档；is_current=false 与 is_valid 独立。
  await log.getByRole('button', { name: /查看引用 1：数据库原理笔记/ }).first().click();
  const drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText('引用来源', { exact: true })).toBeVisible();
  await expect(drawer.getByText('历史版本', { exact: true }).first()).toBeVisible();
  await expect(drawer.getByText('引用合法（来源仍可用）')).toBeVisible();
  await expect(drawer.getByText('来源文件可访问', { exact: true }).first()).toBeVisible();
  await expect(drawer.getByText('语义支持：语义未核验')).toBeVisible();
  await expect(drawer.getByText(/该引用来自非 PDF 资料（MD）/)).toBeVisible();
  await expect(drawer.locator('canvas')).toHaveCount(0);
  const sourceLink = drawer.getByRole('link', { name: '打开来源文件' });
  await expect(sourceLink).toHaveAttribute('href', new RegExp(`/versions/${history.v1.id}/file$`));
  const fileHref = (await sourceLink.getAttribute('href')) ?? '';
  const fileResponse = await page.request.get(
    fileHref.startsWith('http') ? fileHref : API_ORIGIN + fileHref,
  );
  expect(fileResponse.status(), '历史引用源文件必须是精确 D06 v1').toBe(200);
  expect(await fileResponse.text()).toContain('索引初步');
  await saveRealScreenshot(page, 'real-history-citation-1366x768');
  await drawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(drawer).toBeHidden();

  // 刷新后 AgentRun/引用仍可恢复，但新的范围选择器回到默认 current-only。
  await page.reload({ waitUntil: 'networkidle' });
  await acknowledgePrivacyIfNeeded(page);
  await expect(page.getByRole('log', { name: '对话消息' })).toContainText('终态执行');
  await expect(page.getByRole('log', { name: '对话消息' })).toContainText(
    `version_id=${history.v1.id}`,
  );
  await expect(
    page.getByRole('region', { name: '检索范围' }).getByText('仅当前版本 · 不发送历史字段'),
  ).toBeVisible();
  await startNewChat(page);
  await expect(
    page.getByRole('region', { name: '检索范围' }).getByText('仅当前版本 · 不发送历史字段'),
  ).toBeVisible();
  await expect(page.getByRole('region', { name: '检索范围' }).getByText(/已选 1 个版本/)).toHaveCount(0);
  expectNoPageErrors(pageErrors);
});

test('真实 q014 两版本、默认 current-only 排除 D06、PDF 页码与画布', async ({ page }) => {
  test.setTimeout(210_000);
  const pageErrors = collectPageErrors(page);
  await openFreshChat(page);
  const history = await getRuntimeHistory(page.request);
  const both = [history.v1.id, history.v2.id].sort();
  const selectedScope = { include_history: true, version_ids: [history.v1.id, history.v2.id] };

  await chooseHistoryVersions(page, [
    { label: '选择 数据库原理笔记 v1（历史版本）' },
    { label: '选择 数据库原理笔记 v2（当前版本）' },
  ]);
  const q014 = '数据库原理笔记第1版与第2版在索引章节分别讲了什么？第2版新增了哪些内容？';
  const capture = await sendAndCapture(page, q014);
  expect(capture.requestBody.include_history).toBe(true);
  expect([...(capture.requestBody.version_ids as string[])].sort()).toEqual(both);
  const parsed = parseSse(capture.raw);
  const done = parsed.find((item) => item.event === 'done');
  const result = parsed.find((item) => item.event === 'retrieval_result');
  expect(done, 'q014 必须有 done').toBeTruthy();
  expect(result, 'q014 必须有 retrieval_result').toBeTruthy();
  if (!done || !result) throw new Error('missing q014 events');
  expectScope(done.data.scope, selectedScope, 'q014 done');
  expect((result.data.retrieved_version_ids as string[]).every((id) => both.includes(id))).toBe(true);

  // 同一浏览器上下文新建会话：默认请求不发送 history 字段，后端 scope 是 current-only，排除 D06。
  await startNewChat(page);
  const q028 = '数据库原理笔记第1版第4节「索引初步」对索引的描述是什么？';
  const currentCapture = await sendAndCapture(page, q028);
  expect(Boolean(currentCapture.requestBody.include_history)).toBe(false);
  expect(((currentCapture.requestBody.version_ids as string[] | undefined) ?? []).length).toBe(0);
  const currentParsed = parseSse(currentCapture.raw);
  const currentDone = currentParsed.find((item) => item.event === 'done');
  const currentResult = currentParsed.find((item) => item.event === 'retrieval_result');
  expect(currentDone && currentResult).toBeTruthy();
  if (!currentDone || !currentResult) throw new Error('missing current-only events');
  expectScope(currentDone.data.scope, { include_history: false, version_ids: [] }, 'current done');
  expect(currentDone.data.status).toBe('succeeded');
  const currentVersions = currentResult.data.retrieved_version_ids as string[];
  expect(currentVersions.length).toBeGreaterThan(0);
  expect(currentVersions).not.toContain(history.v1.id);

  // 真实 PDF 引用的页码来自后端；PDF.js 必须从本地文件实际渲染 canvas。
  await startNewChat(page);
  const pdfCapture = await sendAndCapture(page, '数据结构 栈 后进先出 线性表');
  const pdfParsed = parseSse(pdfCapture.raw);
  const pdfDone = pdfParsed.find((item) => item.event === 'done');
  const pdfCitation = pdfParsed.find((item) => item.event === 'citation');
  expect(pdfDone?.data.status).toBe('succeeded');
  expect(pdfCitation, 'PDF 问题必须有 citation').toBeTruthy();
  if (!pdfCitation) throw new Error('missing pdf citation');
  expect(pdfCitation.data.page_no).toBe(1);
  expect(pdfCitation.data.file_available).toBe(true);
  expect(pdfCitation.data.semantic_support).toBe('not_checked');
  const log = page.getByRole('log', { name: '对话消息' });
  await log.getByRole('button', { name: /查看引用 1：/ }).first().click();
  const drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText('引用来源', { exact: true })).toBeVisible();
  await expect(drawer.getByText(/PDF 第 1 页/).first()).toBeVisible();
  await expect(drawer.getByText(/v1 · PDF/).first()).toBeVisible();
  const canvas = drawer.locator('canvas').first();
  await expect(canvas).toBeVisible({ timeout: 40_000 });
  const box = await canvas.boundingBox();
  expect(box?.width ?? 0).toBeGreaterThan(100);
  expect(box?.height ?? 0).toBeGreaterThan(100);
  await saveRealScreenshot(page, 'real-pdf-citation-1366x768');
  await drawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(drawer).toBeHidden();
  expectNoPageErrors(pageErrors);
});

test('真实上传、解析、本地向量化 READY、检索引用与删除快照', async ({ page }) => {
  test.setTimeout(240_000);
  const pageErrors = collectPageErrors(page);
  await page.goto('/library', { waitUntil: 'networkidle' });
  await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);

  const semCards = page.getByRole('button', { name: /选择学期/ });
  const semCount = await semCards.count();
  expect(semCount, '隔离真实库必须有真实学期').toBeGreaterThan(0);
  let chosen = false;
  for (let index = 0; index < semCount; index += 1) {
    const card = semCards.nth(index);
    const text = (await card.textContent()) ?? '';
    const countMatch = text.match(/(\d+)\s*门课程/);
    if (!countMatch || Number(countMatch[1]) === 0) continue;
    await card.click();
    await page.waitForTimeout(400);
    const courses = page.getByRole('button', { name: /选择课程/ });
    if ((await courses.count()) === 0) continue;
    await courses.first().click();
    await page.waitForTimeout(300);
    chosen = true;
    break;
  }
  expect(chosen, '必须能选择真实学期与课程').toBe(true);
  const uploadButton = page.getByRole('button', { name: '上传资料' }).first();
  await expect(uploadButton).toBeEnabled({ timeout: 15_000 });
  const token = `zxqvintegration${Date.now()}`;
  const title = `阶段八统一集成真实上传 ${token}`;
  const content = `学脉通统一集成真实上传标识 ${token}。这是一份用于验证真实解析、向量化和索引 READY 的合成文本，不应作为正式课程资料。`;
  await uploadButton.click();
  const dialog = page.getByRole('dialog').filter({ hasText: '上传学习资料' });
  await expect(dialog).toBeVisible({ timeout: 15_000 });
  await dialog.locator('input[type="file"]').setInputFiles({
    name: `${token}.txt`,
    mimeType: 'text/plain',
    buffer: Buffer.from(content, 'utf-8'),
  });
  await dialog.getByPlaceholder('例如：数据结构课件').first().fill(title);
  const uploadPromise = page.waitForResponse(
    (response) =>
      response.url().includes('/api/v1/documents/upload') && response.request().method() === 'POST',
    { timeout: 30_000 },
  );
  await dialog.getByRole('button', { name: '开始上传' }).click();
  const uploadResponse = await uploadPromise;
  expect(uploadResponse.status(), '唯一内容应真实新建 201').toBe(201);
  const result = (await uploadResponse.json()) as {
    document: { id: string };
    version: { id: string };
  };
  expect(result.document.id).toBeTruthy();
  await expect(dialog.getByText('上传完成：资料已创建，开始后端处理', { exact: true })).toBeVisible({
    timeout: 30_000,
  });
  await expect(dialog.getByText('处理完成：索引状态为可检索', { exact: true })).toBeVisible({
    timeout: 150_000,
  });
  await saveRealScreenshot(page, 'real-upload-ready-1366x768');
  await dialog.getByRole('button', { name: '完成' }).click();
  await expect(dialog).toBeHidden();

  const detail = await getJson<RuntimeDoc>(page.request, `${API_BASE_URL}/documents/${result.document.id}`);
  expect(detail.current_version.id).toBe(result.version.id);
  expect(detail.current_version.version_no).toBe(1);
  expect(detail.version_count).toBe(1);

  const searchResponse = await page.request.post(`${API_BASE_URL}/search`, {
    data: { query: token, mode: 'hybrid', top_n: 5 },
  });
  expect(searchResponse.status()).toBe(200);
  const search = (await searchResponse.json()) as {
    results: Array<{ document?: { id?: string; title?: string } }>;
  };
  expect(search.results[0]?.document?.id).toBe(result.document.id);

  await openFreshChat(page);
  await startNewChat(page);
  const q = `阶段八统一集成真实上传标识 ${token} 的内容是什么？`;
  const capture = await sendAndCapture(page, q);
  const parsed = parseSse(capture.raw);
  const done = parsed.find((item) => item.event === 'done');
  const citation = parsed.find((item) => item.event === 'citation');
  expect(done?.data.status).toBe('succeeded');
  expect(citation, '上传资料必须产生真实 citation').toBeTruthy();
  if (!citation) throw new Error('missing upload citation');
  expect(citation.data.document_id).toBe(result.document.id);
  expect(citation.data.version_id).toBe(result.version.id);
  expect(citation.data.is_current).toBe(true);
  expect(citation.data.semantic_support).toBe('not_checked');

  const log = page.getByRole('log', { name: '对话消息' });
  await log.getByRole('button', { name: /查看引用 1：/ }).first().click();
  const drawer = page.locator('.ant-drawer-content');
  await expect(drawer.getByText('引用来源', { exact: true })).toBeVisible();
  await expect(drawer.getByText('引用合法（来源仍可用）')).toBeVisible();
  await drawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(drawer).toBeHidden();

  // 真实删除：刷新后引用保留快照但失效，不暴露任何当前版本/下载入口。
  const deleted = await page.request.delete(`${API_BASE_URL}/documents/${result.document.id}`);
  expect(deleted.status()).toBe(204);
  await page.reload({ waitUntil: 'networkidle' });
  await expect(log).toContainText('已完成', { timeout: 20_000 });
  await log.getByRole('button', { name: /查看引用 1：/ }).first().click();
  const invalidDrawer = page.locator('.ant-drawer-content');
  await expect(invalidDrawer.getByText('引用已失效', { exact: true }).first()).toBeVisible({
    timeout: 15_000,
  });
  await expect(invalidDrawer.getByText('来源文件不可用').first()).toBeVisible();
  await expect(invalidDrawer.getByRole('link', { name: '打开来源文件' })).toHaveCount(0);
  await expect(invalidDrawer.locator('a[href*="/file"]')).toHaveCount(0);
  await expect(invalidDrawer.locator('canvas')).toHaveCount(0);
  await saveRealScreenshot(page, 'real-upload-deleted-citation-invalid-1366x768');
  await invalidDrawer.getByRole('button', { name: /Close|关闭/ }).click();
  await expect(invalidDrawer).toBeHidden();
  expectNoPageErrors(pageErrors);
});

test('真实错误码、空历史范围禁发、断流未完成与取消后不污染新会话', async ({ page }) => {
  test.setTimeout(210_000);
  const pageErrors = collectPageErrors(page);
  await openFreshChat(page);
  let chatRequests = 0;
  page.on('request', (request) => {
    if (request.url().includes('/api/v1/chat/stream')) chatRequests += 1;
  });

  // 空历史范围：启用后不选任何版本，UI 禁止发送，按 Enter 也不发生请求。
  await openHistoryDrawer(page);
  await enableHistory(page);
  await finishScopeDrawer(page);
  const scopeRegion = page.getByRole('region', { name: '检索范围' });
  await expect(scopeRegion.getByText('尚未选择版本 · 禁止发送')).toBeVisible();
  await expect(page.getByRole('button', { name: '发送' })).toBeDisabled();
  await page.getByRole('textbox', { name: '输入学习问题' }).fill('空历史范围不得发送');
  await page.getByRole('textbox', { name: '输入学习问题' }).press('Enter');
  await page.waitForTimeout(400);
  expect(chatRequests, '空范围禁发不得产生 chat 请求').toBe(0);
  await scopeRegion.getByRole('button', { name: '恢复默认' }).click();
  await expect(scopeRegion.getByText('仅当前版本 · 不发送历史字段')).toBeVisible();

  // 实际后端错误码与 details；不是前端造出的错误提示。
  const empty = await page.request.post(`${API_BASE_URL}/chat/stream`, {
    data: { question: '空历史范围', include_history: true, version_ids: [] },
  });
  expect(empty.status()).toBe(400);
  const emptyError = (await empty.json()) as {
    error: { code: string; details: { field: string; reason_code: string } };
  };
  expect(emptyError.error.code).toBe('VALIDATION_ERROR');
  expect(emptyError.error.details.field).toBe('version_ids');
  expect(emptyError.error.details.reason_code).toBe('request_validation_error');

  const unknownId = '00000000-0000-4000-8000-000000000000';
  const unknown = await page.request.post(`${API_BASE_URL}/chat/stream`, {
    data: { question: '未知版本', include_history: true, version_ids: [unknownId] },
  });
  expect(unknown.status()).toBe(404);
  const unknownError = (await unknown.json()) as {
    error: { code: string; details: { reason_code: string } };
  };
  expect(unknownError.error.code).toBe('VERSION_NOT_FOUND');
  expect(unknownError.error.details.reason_code).toBe('version_not_found');

  // 真实后端流在 done 前被传输层切断：必须显示 SSE 协议错误与未完成，不复用成功。
  await page.route('**/api/v1/chat/stream', async (route) => {
    const original = await route.fetch();
    const body = await original.text();
    const doneMarker = body.indexOf('event: done');
    const withoutDone = doneMarker >= 0 ? body.slice(0, doneMarker) : body;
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
  const truncated = await sendAndCapture(page, '阶段八真实断流测试：请回答。');
  const rawParsed = parseSse(truncated.raw);
  expect(rawParsed.some((item) => item.event === 'agent_start')).toBe(true);
  expect(rawParsed.some((item) => item.event === 'done')).toBe(false);
  await expect(page.getByText(/SSE_PROTOCOL_ERROR/).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/SSE 流在收到 done 事件前已结束/).first()).toBeVisible();
  await page.unroute('**/api/v1/chat/stream');

  // 用户停止只终止本地接收；随后新会话显示欢迎态，不展示旧请求的迟到答案。
  await startNewChat(page);
  await page.getByRole('textbox', { name: '输入学习问题' }).fill('取消测试：阶段八取消后不得污染新会话');
  await page.getByRole('button', { name: '发送' }).click();
  await expect(page.getByRole('button', { name: '停止生成' })).toBeVisible({ timeout: 10_000 });
  await page.getByRole('button', { name: '停止生成' }).click();
  await expect(page.getByText('已停止生成', { exact: true }).first()).toBeVisible();
  await startNewChat(page);
  await page.waitForTimeout(1500);
  await expect(page.getByText(/根据提供的资料，这是受控模型替身的工程回答/)).toHaveCount(0);
  await expect(page.getByRole('button', { name: '停止生成' })).toHaveCount(0);
  await saveRealScreenshot(page, 'real-empty-error-cancel-1366x768');
  expectNoPageErrors(pageErrors);
});

test('真实 UI：核心页面 1366/1920、无横向溢出、图谱与历史范围状态', async ({ page }) => {
  test.setTimeout(150_000);
  const pageErrors = collectPageErrors(page);
  const history = await getRuntimeHistory(page.request);
  const pages: Array<{ name: string; url: string; ready: () => Promise<void> }> = [
    {
      name: 'dashboard',
      url: '/dashboard',
      ready: async () => {
        await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();
      },
    },
    {
      name: 'library',
      url: '/library',
      ready: async () => {
        await expect(page.getByText(history.title).first()).toBeVisible({ timeout: 15_000 });
      },
    },
    {
      name: 'document-detail',
      url: `/library/documents/${history.docId}`,
      ready: async () => {
        await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();
        await expect(page.getByText(history.title).first()).toBeVisible();
      },
    },
    {
      name: 'chat',
      url: '/chat',
      ready: async () => {
        await acknowledgePrivacyIfNeeded(page);
        await expect(page.getByRole('region', { name: '检索范围' })).toBeVisible();
        await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);
      },
    },
    {
      name: 'graph',
      url: '/graph',
      ready: async () => {
        await expect(page.getByText(/Mock 模拟模式/)).toHaveCount(0);
        await expect(
          page.locator('[role="img"][aria-label^="知识脉络图谱"] canvas').first(),
        ).toBeVisible({ timeout: 30_000 });
      },
    },
  ];
  for (const viewport of [
    { width: 1366, height: 768 },
    { width: 1920, height: 1080 },
  ]) {
    await page.setViewportSize(viewport);
    for (const item of pages) {
      await page.goto(item.url, { waitUntil: 'networkidle' });
      await item.ready();
      await expectNoHorizontalOverflow(page);
      await saveRealScreenshot(page, `real-${item.name}-${viewport.width}x${viewport.height}`);
    }
    // Chat：真实版本 ID 在范围抽屉中可见。
    await page.goto('/chat', { waitUntil: 'networkidle' });
    await acknowledgePrivacyIfNeeded(page);
    await openHistoryDrawer(page);
    await enableHistory(page);
    await expect(
      scopeDrawer(page).getByRole('checkbox', { name: /选择 数据库原理笔记 v1（历史版本）/ }),
    ).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await saveRealScreenshot(page, `real-chat-history-scope-${viewport.width}x${viewport.height}`);
    await finishScopeDrawer(page);
    await page.getByRole('button', { name: '恢复默认' }).click().catch(() => undefined);
  }
  expectNoPageErrors(pageErrors);
});
