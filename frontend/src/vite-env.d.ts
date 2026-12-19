/**
 * 环境变量类型声明。
 *
 * Vite 通过 `import.meta.env` 暴露环境变量。
 * 这里显式声明，避免使用 any。
 */

/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 后端 API 基址 */
  readonly VITE_API_BASE_URL?: string;
  /** 是否使用 Mock 数据 */
  readonly VITE_USE_MOCK?: string;
  /** 是否显示调试面板 */
  readonly VITE_SHOW_DEBUG_PANEL?: string;
  /** 开发代理目标 */
  readonly VITE_PROXY_TARGET?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
