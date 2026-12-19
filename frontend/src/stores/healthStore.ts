/**
 * 健康状态 store。
 *
 * 职责：拉取后端健康状态，供布局与首页展示。
 * 不缓存敏感信息（健康响应本身不含密钥）。
 */

import { create } from 'zustand';

import { fetchHealth } from '@/api/system';
import type { ApiError } from '@/api/client';
import type { HealthResponse } from '@/types/health';

interface HealthState {
  data: HealthResponse | null;
  loading: boolean;
  error: ApiError | null;
  lastCheckedAt: number | null;
  /** 拉取一次健康状态 */
  refresh: () => Promise<void>;
  /** 清空状态（测试用） */
  reset: () => void;
}

export const useHealthStore = create<HealthState>((set) => ({
  data: null,
  loading: false,
  error: null,
  lastCheckedAt: null,

  refresh: async () => {
    set({ loading: true, error: null });
    try {
      const data = await fetchHealth();
      set({ data, loading: false, error: null, lastCheckedAt: Date.now() });
    } catch (error) {
      set({
        data: null,
        loading: false,
        error: error as ApiError,
        lastCheckedAt: Date.now(),
      });
    }
  },

  reset: () => set({ data: null, loading: false, error: null, lastCheckedAt: null }),
}));
