import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from '@playwright/test';

const configDir = path.dirname(fileURLToPath(import.meta.url));

/**
 * 使用系统已安装的 Microsoft Edge（channel: 'msedge'）运行，不下载浏览器。
 * E2E 对独立 Mock 构建 dist-mock 预览服务执行；不是正式后端端到端联调。
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: [['list']],
  outputDir: path.join(configDir, 'test-results'),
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
