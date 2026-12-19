/**
 * 运行时配置。
 *
 * ⚠️ 安全约束：这里的值会打包进前端产物，浏览器可见。
 * 因此只能包含公开配置（API 基址、开关），绝不能放任何密钥。
 */

/** 后端 API 基址（默认走 Vite 代理的相对路径） */
export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';

/** 是否使用 Mock 数据 */
export const USE_MOCK: boolean = import.meta.env.VITE_USE_MOCK === 'true';

/** 是否显示检索分数调试面板（生产必须为 false） */
export const SHOW_DEBUG_PANEL: boolean = import.meta.env.VITE_SHOW_DEBUG_PANEL === 'true';

/** 项目标识 */
export const APP_NAME = '学脉通——跨学期个人资料的RAG知识脉络引擎';
export const APP_NAME_SHORT = '学脉通';
export const APP_VERSION = '0.1.0';

/** 请求超时（毫秒） */
export const REQUEST_TIMEOUT = 30_000;

/** 健康检查轮询间隔（毫秒） */
export const HEALTH_POLL_INTERVAL = 30_000;
