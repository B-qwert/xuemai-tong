/**
 * 统一请求客户端。
 *
 * - 真实模式：Axios（普通 REST）访问 API_BASE_URL，统一归一化错误；不携带任何密钥。
 * - Mock 模式：调用 src/mock/mockApi.ts 的内存模拟后端，仅用于 UI 开发与演示。
 * - 两种模式互斥。真实模式请求失败会直接抛错，绝不回退到 Mock。
 * - SSE 不使用 Axios，见 src/api/sse.ts。
 */

import axios, { AxiosError, type AxiosInstance, type AxiosProgressEvent } from 'axios';

import { API_BASE_URL, REQUEST_TIMEOUT, USE_MOCK } from '@/config';
import type { ApiError, ApiMode } from '@/types/api';
import { isRecord } from '@/types/api';

export type { ApiError, ApiMode };

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  params?: Record<string, unknown>;
  data?: unknown;
  signal?: AbortSignal;
  timeout?: number;
  /** 下载学习包 ZIP 等二进制响应时使用 'blob'；默认 JSON。 */
  responseType?: 'blob';
  onUploadProgress?: (event: { loaded: number; total?: number }) => void;
}

function isAbortLike(error: unknown): boolean {
  if (typeof error !== 'object' || error === null) return false;
  const candidate = error as { code?: unknown; name?: unknown };
  return (
    candidate.code === 'ERR_CANCELED' ||
    candidate.name === 'AbortError' ||
    candidate.name === 'CanceledError'
  );
}

export function isApiError(value: unknown): value is ApiError {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as { code?: unknown }).code === 'string' &&
    typeof (value as { message?: unknown }).message === 'string' &&
    !('isAxiosError' in value)
  );
}

export function isAbortedError(error: unknown): boolean {
  return isApiError(error) && error.code === 'ABORTED';
}

function parseEnvelope(data: unknown): ApiError | null {
  if (!isRecord(data) || !isRecord(data.error)) return null;
  const inner = data.error;
  if (typeof inner.code !== 'string' || typeof inner.message !== 'string') return null;
  const result: ApiError = { code: inner.code, message: inner.message };
  if (isRecord(inner.details) || inner.details === null) {
    result.details = inner.details;
  }
  if (typeof inner.request_id === 'string') result.request_id = inner.request_id;
  return result;
}

/**
 * 未遵循统一错误信封的 FastAPI/Pydantic 422：
 * 只提取 detail 中可读的 msg/string，绝不渲染原始 HTML/内部路径。
 * 无法识别时返回 null，由通用 HTTP_422 兜底。
 */
function parseValidationDetail(data: unknown, status: number): ApiError | null {
  if (!isRecord(data) || !('detail' in data)) return null;
  const detail = data.detail;
  const messages: string[] = [];
  const collect = (item: unknown, depth: number): void => {
    if (depth > 4) return;
    if (typeof item === 'string') {
      if (item.trim()) messages.push(item.trim());
      return;
    }
    if (Array.isArray(item)) {
      for (const entry of item) collect(entry, depth + 1);
      return;
    }
    if (!isRecord(item)) return;
    if (typeof item.msg === 'string' && item.msg.trim()) {
      messages.push(item.msg.trim());
      return;
    }
    if ('detail' in item) collect(item.detail, depth + 1);
    else if (typeof item.message === 'string' && item.message.trim()) {
      messages.push(item.message.trim());
    }
  };
  collect(detail, 0);
  const readable = [...new Set(messages)].slice(0, 5);
  if (readable.length === 0) return null;
  return {
    code: `HTTP_${status}`,
    message: `请求参数校验失败：${readable.join('；')}`,
    status,
    details: { detail },
  };
}

/** 把 Axios 错误、Abort、未知异常统一为 ApiError。 */
export function toApiError(error: unknown): ApiError {
  if (isApiError(error)) return error;
  if (isAbortLike(error)) {
    return { code: 'ABORTED', message: '请求已取消。' };
  }
  if (axios.isAxiosError<unknown>(error)) {
    const axiosError: AxiosError<unknown> = error;
    const status = axiosError.response?.status;
    const envelope = parseEnvelope(axiosError.response?.data);
    if (axiosError.code === 'ECONNABORTED' || axiosError.code === 'ETIMEDOUT') {
        return { code: 'TIMEOUT', message: '请求超时，请稍后重试。', status };
    }
    if (axiosError.code === 'ERR_NETWORK') {
      return { code: 'NETWORK_ERROR', message: '暂时无法连接到学脉通服务，请稍后重试。', status };
    }
    if (envelope) {
      return { ...envelope, status };
    }
    if (status === 422) {
      const validation = parseValidationDetail(axiosError.response?.data, status);
      if (validation) return validation;
    }
    return {
      code: status ? `HTTP_${status}` : 'HTTP_ERROR',
      message: axiosError.message || '请求失败，请稍后重试。',
      status,
    };
  }
  if (error instanceof Error) {
    return { code: 'UNKNOWN', message: error.message || '未知错误' };
  }
  return { code: 'UNKNOWN', message: '未知错误' };
}

function createClient(): AxiosInstance {
  const instance = axios.create({
    baseURL: API_BASE_URL,
    timeout: REQUEST_TIMEOUT,
  });

  instance.interceptors.response.use(
    (response) => response,
    (error: unknown) => {
      const apiError = toApiError(error);
      // 不打印响应体，避免把可能存在的敏感内容写入控制台。
      console.error(`[API] ${apiError.code}: ${apiError.message}`);
      return Promise.reject(apiError);
    },
  );

  return instance;
}

export const http = createClient();

export function getApiMode(): ApiMode {
  return USE_MOCK ? 'mock' : 'real';
}

export function modeLabel(mode: ApiMode = getApiMode()): string {
  return mode === 'mock' ? 'Mock 模拟模式' : '真实 API 模式';
}

function isFormData(value: unknown): value is FormData {
  return typeof FormData !== 'undefined' && value instanceof FormData;
}

/**
 * 发送普通 REST 请求。mode 参数仅用于单元测试显式验证两条路径；
 * 业务调用不传 mode，由 VITE_USE_MOCK 唯一决定。
 */
export async function apiRequest<T>(
  options: RequestOptions & { url: string },
  mode: ApiMode = getApiMode(),
): Promise<T> {
  const method = options.method ?? 'GET';
  if (mode === 'mock') {
    const { mockApiRequest } = await import('@/mock/mockApi');
    try {
      return await mockApiRequest<T>({
        method,
        url: options.url,
        params: options.params,
        data: options.data,
        signal: options.signal,
        onUploadProgress: options.onUploadProgress,
        timeout: options.timeout,
      });
    } catch (error) {
      throw toApiError(error);
    }
  }

  try {
    const headers: Record<string, string> = {};
    if (options.data !== undefined && !isFormData(options.data)) {
      headers['Content-Type'] = 'application/json';
    }
    const response = await http.request<T>({
      url: options.url,
      method,
      params: options.params,
      data: options.data,
      headers,
      signal: options.signal,
      timeout: options.timeout ?? REQUEST_TIMEOUT,
      responseType: options.responseType ?? 'json',
      onUploadProgress: (event: AxiosProgressEvent) => {
        options.onUploadProgress?.({ loaded: event.loaded, total: event.total });
      },
    });
    return response.data;
  } catch (error) {
    throw toApiError(error);
  }
}

/** 给数据请求使用的简化封装。 */
export function request<T>(options: Omit<RequestOptions, 'method'> & { url: string }): Promise<T> {
  return apiRequest<T>({ ...options, method: 'GET' });
}
