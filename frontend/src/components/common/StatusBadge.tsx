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
import { DOC_STATUS_LABEL, TASK_STATUS_LABEL, docStatusTone } from '@/utils/labels';

import styles from './StatusBadge.module.css';

export function DocumentStatusBadge({ status }: { status: DocumentStatus }): React.ReactElement {
  const Icon =
    status === 'ready'
      ? CheckCircle2
      : status === 'failed'
        ? XCircle
        : status === 'pending'
          ? Clock3
          : LoaderCircle;
  return (
    <Tag
      color={docStatusTone(status)}
      icon={
        <Icon
          size={13}
          aria-hidden="true"
          className={status === 'ready' || status === 'failed' ? undefined : styles.spin}
        />
      }
      className={styles.tag}
    >
      {DOC_STATUS_LABEL[status]}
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
