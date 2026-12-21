/** 任务接口的防御性归一化：保留 TaskBrief/Task 区别，不伪造字段。 */

import type { Task, TaskBrief, TaskStage } from '@/types/library';

const STAGE_ALIAS: Readonly<Record<string, TaskStage>> = {
  parse: 'parse',
  parsing: 'parse',
  clean: 'clean',
  chunk: 'chunk',
  chunking: 'chunk',
  embed: 'embed',
  embedding: 'embed',
  persist: 'persist',
};

/** 已知别名归一化；未知字符串收敛成安全值，不猜测实际阶段。 */
export function normalizeTaskStage(stage: unknown): TaskStage | null {
  if (stage === undefined || stage === null || stage === '') return null;
  if (typeof stage !== 'string') return 'unknown';
  return STAGE_ALIAS[stage.trim().toLowerCase()] ?? 'unknown';
}

/** 只归一化 stage，其余字段和 Task/TaskBrief 的形态保持原样。 */
export function normalizeTask<T extends TaskBrief>(task: T): T {
  return { ...task, stage: normalizeTaskStage(task.stage) };
}

interface TaskErrorFields {
  error_code?: unknown;
  error_message?: unknown;
}

/**
 * TaskBrief 契约不含错误字段，但部分终态响应可能临时携带；
 * 安全读取，缺失/类型不对时返回 null，不在界面伪造原因。
 */
export function getTaskError(task: Task | TaskBrief): {
  code: string | null;
  message: string | null;
} {
  const fields = task as Task | (TaskBrief & TaskErrorFields);
  return {
    code: typeof fields.error_code === 'string' && fields.error_code ? fields.error_code : null,
    message:
      typeof fields.error_message === 'string' && fields.error_message
        ? fields.error_message
        : null,
  };
}
