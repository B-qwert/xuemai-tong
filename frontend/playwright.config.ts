import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from '@playwright/test';

const configDir = path.dirname(fileURLToPath(import.meta.url));

/**
 * 使用系统已安装的 Microsoft Edge（channel: 'msedge'）运行，不下载浏览器。
 * E2E 对独立 Mock 构建 dist-mock 预览服务执行；不是正式后端端到端联调。
 *
 * ★ 两个 project 的区别（阶段六收尾新增，务必区分）：
 *
 *   | project | 目标 | 后端 | 用途 |
 *   | --- | --- | --- | --- |
 *   | `mock`（默认） | `dist-mock` 预览（5174） | **无**，全内存 Mock | 前端交互与渲染回归 |
 *   | `real`（可选） | `npm run dev`（5175） | **真实 FastAPI** | 真实前后端业务联调 |
 *
 *   `real` project 依赖外部已启动的真实后端与前端，
 *   未设置 `XUEMAI_REAL_BASE_URL` 时 `stage06-real.spec.ts` 整组跳过，
 *   因此**默认 `npm run test:e2e` 只跑 Mock**，不会误连真实后端。
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: [['list']],
  outputDir: path.join(configDir, 'test-results'),
  projects: [
    {
      name: 'mock',
      // Mock 组排除所有真实模式用例（含补充验证）
      testIgnore: /stage0[67]-real(-supp)?\.spec\.ts|stage08-history-scope-real\.spec\.ts/,
      use: { baseURL: process.env.XUEMAI_E2E_BASE_URL ?? 'http://127.0.0.1:5174' },
    },
    {
      name: 'real',
      // 真实组包含阶段六/七真实联调与阶段八未执行标记（仍需显式 XUEMAI_REAL_BASE_URL）
      testMatch: /stage0[67]-real(-supp)?\.spec\.ts|stage08-history-scope-real\.spec\.ts/,
      use: { baseURL: process.env.XUEMAI_REAL_BASE_URL ?? 'http://127.0.0.1:5175' },
    },
  ],
  use: {
    baseURL: process.env.XUEMAI_E2E_BASE_URL ?? 'http://127.0.0.1:5174',
    browserName: 'chromium',
    channel: 'msedge',
    headless: true,
    viewport: { width: 1366, height: 768 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  // ★ webServer 只服务 Mock 构建；`real` project 需要**外部已启动**的真实前后端，
  //   因此这里用 `reuseExistingServer` 且真实模式运行时不依赖它。
  webServer: {
    command:
      'npm.cmd run build -- --outDir dist-mock --emptyOutDir && npm.cmd exec -- vite preview --outDir dist-mock --host 127.0.0.1 --port 5174 --strictPort',
    url: 'http://127.0.0.1:5174',
    reuseExistingServer: true,
    timeout: 180_000,
    env: {
      ...process.env,
      VITE_USE_MOCK: 'true',
      VITE_MOCK_DELAY: '40',
      VITE_MOCK_STREAM_SPEED: '1',
    },
  },
});
