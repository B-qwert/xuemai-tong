import { apiRequest } from '@/api/client';
import type { Task } from '@/types/library';
import { normalizeTask } from '@/utils/task';

export async function getTask(taskId: string, signal?: AbortSignal): Promise<Task> {
  const task = await apiRequest<Task>({
    url: `/tasks/${encodeURIComponent(taskId)}`,
    signal,
  });
  return normalizeTask(task);
}
