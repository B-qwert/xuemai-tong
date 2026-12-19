/**
 * 系统相关 API。
 *
 * 阶段四只实现健康检查（与后端 /api/v1/health 对应）。
 */

import { http, toApiError, type ApiError } from '@/api/client';
import type { HealthResponse } from '@/types/health';

/** 查询后端健康状态 */
export async function fetchHealth(): Promise<HealthResponse> {
  try {
    const response = await http.get<HealthResponse>('/health');
    return response.data;
  } catch (error) {
    throw toApiError(error) as ApiError;
  }
}
