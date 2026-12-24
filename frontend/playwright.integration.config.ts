import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from '@playwright/test';

/**
 * 阶段七统一集成专用真实浏览器配置。
 *
 * 前提：由测试执行者显式启动真实 FastAPI + 真实 React（VITE_USE_MOCK=false）
 * + 隔离 DB/storage/Chroma + 真实本地 Ollama + 明确标识的 localhost LLM 替身，
 * 并将 XUEMAI_REAL_BASE_URL 指向该真实前端。本配置不启动 webServer，也不回退 Mock。
 */
const configDir = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  testDir: './e2e',
  testMatch: /stage07-real\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  timeout: 180_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  outputDir:
    process.env.XUEMAI_REAL_OUTPUT_DIR ?? path.join(configDir, 'test-results-stage07-real'),
  use: {
    baseURL: process.env.XUEMAI_REAL_BASE_URL ?? 'http://127.0.0.1:5190',
    browserName: 'chromium',
    channel: 'msedge',
    headless: true,
    viewport: { width: 1366, height: 768 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    actionTimeout: 20_000,
    navigationTimeout: 35_000,
  },
});
