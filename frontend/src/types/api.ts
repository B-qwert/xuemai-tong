/** 通用 API 类型。字段命名与 docs/contracts/openapi.yaml 保持一致（snake_case）。 */

export type ISODate = string;
export type ISODateTime = string;

export interface PageMeta {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface Paginated<T> extends PageMeta {
  items: T[];
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown> | null;
    request_id?: string;
  };
}

/** 前端统一错误形状。由 Axios 错误、SSE HTTP 错误与 Mock 错误归一化得到。 */
export interface ApiError {
  code: string;
  message: string;
  status?: number;
  details?: Record<string, unknown> | null;
  request_id?: string;
}

/** mock：仓库样例数据内存模拟；real：经 Axios / Fetch 访问正式后端。 */
export type ApiMode = 'mock' | 'real';

export type SortDirection = 'asc' | 'desc';

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
