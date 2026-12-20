/** 轮询单个处理任务。只在收到终态后通知调用方刷新；组件卸载/任务变更时清理定时器与请求。 */

import { useEffect, useRef } from 'react';

import { isAbortedError, toApiError, type ApiError } from '@/api/client';
import { getTask } from '@/api/tasks';
import { TASK_POLL_INTERVAL } from '@/config';
import type { Task } from '@/types/library';

interface UseTaskPollingOptions {
  onSettled: (task: Task) => void;
  onError?: (error: ApiError) => void;
  intervalMs?: number;
  maxAttempts?: number;
  /** 用户点击“刷新并重试”时递增，允许以相同 taskId 重新开始轮询。 */
  retryToken?: number;
}

const TERMINAL = new Set<Task['status']>(['succeeded', 'failed', 'canceled']);

export function useTaskPolling(taskId: string | null, options: UseTaskPollingOptions): void {
  const settledRef = useRef(options.onSettled);
  const errorRef = useRef(options.onError);
  settledRef.current = options.onSettled;
  errorRef.current = options.onError;
  const interval = options.intervalMs ?? TASK_POLL_INTERVAL;
  const maxAttempts = options.maxAttempts ?? 150;
  const retryToken = options.retryToken ?? 0;

  useEffect(() => {
    if (!taskId) return;
    const controller = new AbortController();
    let attempts = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const tick = async (): Promise<void> => {
      attempts += 1;
      try {
        const task = await getTask(taskId, controller.signal);
        if (controller.signal.aborted) return;
        if (TERMINAL.has(task.status)) {
          settledRef.current(task);
          return;
        }
        if (attempts >= maxAttempts) {
          errorRef.current?.({
            code: 'POLL_TIMEOUT',
            message: '处理任务超过预期时间仍未完成，请稍后重试查询。',
          });
          return;
        }
        timer = setTimeout(() => void tick(), interval);
      } catch (error) {
        if (controller.signal.aborted || isAbortedError(error)) return;
        errorRef.current?.(toApiError(error));
      }
    };

    timer = setTimeout(() => void tick(), interval);
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [taskId, interval, maxAttempts, retryToken]);
}
