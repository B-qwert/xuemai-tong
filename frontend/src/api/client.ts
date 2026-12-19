/**
 * Axios 客户端统一配置。
 *
 * 要求：
 * 1. API 地址来自环境配置，不硬编码。
 * 2. 统一错误处理入口。
 * 3. 合理超时。
 * 4. 不含任何密钥。
 * 5. SSE 流式接口不用 Axios，见 api/sse.ts（阶段五实现）。
 */

import axios, { AxiosError, type AxiosInstance, type AxiosResponse } from 'axios';

import { API_BASE_URL, REQUEST_TIMEOUT } from '@/config';

/** 统一错误结构 */
export interface ApiError {
  code: string;
  message: string;
  status?: number;
}

/** 把 Axios 错误转换为统一结构 */
export function toApiError(error: unknown): ApiError {
  if (axios.isAxiosError(error)) {
    const axiosError = error as AxiosError<{ code?: string; message?: string; detail?: unknown }>;
    const status = axiosError.response?.status;
    const data = axiosError.response?.data;

    if (axiosError.code === 'ECONNABORTED') {
      return { code: 'TIMEOUT', message: '请求超时，请检查后端服务是否运行', status };
    }
    if (axiosError.code === 'ERR_NETWORK') {
      return { code: 'NETWORK_ERROR', message: '无法连接后端服务，请确认服务已启动', status };
    }
    return {
      code: data?.code ?? 'HTTP_ERROR',
      message: data?.message ?? axiosError.message,
      status,
    };
  }
  if (error instanceof Error) {
    return { code: 'UNKNOWN', message: error.message };
  }
  return { code: 'UNKNOWN', message: '未知错误' };
}

/** 创建 Axios 实例 */
function createClient(): AxiosInstance {
  const instance = axios.create({
    baseURL: API_BASE_URL,
    timeout: REQUEST_TIMEOUT,
    headers: { 'Content-Type': 'application/json' },
  });

  instance.interceptors.request.use(
    (config) => {
      // 阶段四：无认证。P1 启用多用户后在此注入 Authorization。
      return config;
    },
    (error: unknown) => Promise.reject(error),
  );

  instance.interceptors.response.use(
    (response: AxiosResponse) => response,
    (error: unknown) => {
      const apiError = toApiError(error);
      // 统一日志出口（不打印响应体，避免泄漏）
      console.error(`[API] ${apiError.code}: ${apiError.message}`);
      return Promise.reject(apiError);
    },
  );

  return instance;
}

export const http = createClient();
