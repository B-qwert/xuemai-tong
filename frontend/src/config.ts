/**
 * 运行时配置。
 *
 * ⚠️ 安全约束：这里的值会打包进前端产物，浏览器可见。
 * 因此只能包含公开配置（API 基址、开关），绝不能放任何密钥。
 */

/** 后端 API 基址（默认走 Vite 代理的相对路径） */
export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';

/**
 * 是否使用 Mock 数据。
 *
 * 生产/开发默认由 VITE_USE_MOCK 显式控制（默认 false = 真实 API）。
 * Vitest 模式（MODE=test）固定使用仓库样例 Mock，避免测试访问真实后端；
 * 测试仍可对 apiRequest 显式传入 'real' 验证真实路径不会回退到 Mock。
 */
export const USE_MOCK: boolean =
  import.meta.env.MODE === 'test' ? true : import.meta.env.VITE_USE_MOCK === 'true';

/** Mock 模式 REST 响应的模拟延迟（毫秒）。测试模式为 0。 */
export const MOCK_DELAY: number =
  import.meta.env.MODE === 'test'
    ? 0
    : Math.max(0, Math.min(5000, Number(import.meta.env.VITE_MOCK_DELAY ?? 220) || 0));

/** 是否显示检索分数调试面板（生产必须为 false） */
export const SHOW_DEBUG_PANEL: boolean = import.meta.env.VITE_SHOW_DEBUG_PANEL === 'true';

/** 项目标识 */
export const APP_NAME = '学脉通——跨学期个人资料的RAG知识脉络引擎';
export const APP_NAME_SHORT = '学脉通';
export const APP_VERSION = '0.1.0';

/** 请求超时（毫秒） */
export const REQUEST_TIMEOUT = 30_000;

/** 文档处理任务轮询间隔（毫秒），与前端设计 2 s 一致。 */
export const TASK_POLL_INTERVAL = 2_000;

/** Mock 上传任务 / SSE 回放速度倍率（仅 Mock 模式生效，默认 1）。 */
export const MOCK_STREAM_SPEED: number = (() => {
  const value = Number(import.meta.env.VITE_MOCK_STREAM_SPEED ?? 1);
  if (!Number.isFinite(value) || value <= 0) return 1;
  return Math.max(0.05, Math.min(10, value));
})();

/** 健康检查轮询间隔（毫秒） */
export const HEALTH_POLL_INTERVAL = 30_000;
