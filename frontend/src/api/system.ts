/** 系统相关 API：健康、统计、脱敏配置。 */

import { apiRequest } from '@/api/client';
import type { HealthResponse } from '@/types/health';
import type { SystemSettings, SystemStats } from '@/types/system';

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>({ url: '/health', signal });
}

export async function fetchStats(signal?: AbortSignal): Promise<SystemStats> {
  return apiRequest<SystemStats>({ url: '/system/stats', signal });
}

export async function fetchSettings(signal?: AbortSignal): Promise<SystemSettings> {
  return apiRequest<SystemSettings>({ url: '/system/settings', signal });
}
