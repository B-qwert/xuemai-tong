import { Tag } from 'antd';
import {
  CheckCircle2,
  CircleSlash,
  Clock3,
  LoaderCircle,
  TriangleAlert,
  XCircle,
} from 'lucide-react';

import type { DocumentStatus, TaskStatus } from '@/types/library';
import { TASK_STATUS_LABEL, docStatusDisplay } from '@/utils/labels';

import styles from './StatusBadge.module.css';

/**
 * 资料版本状态徽标。
 *
 * ★ 阶段六发布前修正：必须结合该版本**自己**的任务状态判断，
 *   否则无法区分"正在分块"（`chunking` + `running`）与
 *   "分块完成，待建立索引"（`chunking` + `succeeded`）。
 *
 * @param status 版本状态。
 * @param taskStatus 该版本当前任务状态；缺失时使用中性文案（不伪造成功）。
 */
export function DocumentStatusBadge({
  status,
  taskStatus,
}: {
  status: DocumentStatus;
  taskStatus?: TaskStatus | null;
}): React.ReactElement {
  const display = docStatusDisplay(status, taskStatus);
  const Icon =
    display.tone === 'success'
      ? CheckCircle2
      : display.tone === 'error'
        ? XCircle
        : display.label === '等待处理' || display.label === '待处理'
          ? Clock3
          : display.label === '处理已取消'
            ? CircleSlash
            : LoaderCircle;
  return (
    <Tag
      color={display.tone}
      icon={
        <Icon
          size={13}
          aria-hidden="true"
          className={display.processing ? styles.spin : undefined}
        />
      }
      className={styles.tag}
    >
      {display.label}
    </Tag>
  );
}

export function TaskStatusBadge({ status }: { status: TaskStatus }): React.ReactElement {
  const color =
    status === 'succeeded'
      ? 'success'
      : status === 'failed'
        ? 'error'
        : status === 'canceled'
          ? 'default'
          : 'processing';
  const Icon =
    status === 'succeeded'
      ? CheckCircle2
      : status === 'failed'
        ? XCircle
        : status === 'canceled'
          ? CircleSlash
          : status === 'queued'
            ? Clock3
            : TriangleAlert;
  return (
    <Tag
      color={color}
      icon={
        <Icon
          size={13}
          aria-hidden="true"
          className={status === 'running' ? styles.spin : undefined}
        />
      }
      className={styles.tag}
    >
      {TASK_STATUS_LABEL[status]}
    </Tag>
  );
}
