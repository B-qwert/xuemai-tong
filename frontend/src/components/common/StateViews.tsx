import { Alert, Button, Skeleton } from 'antd';
import { Inbox, RefreshCw } from 'lucide-react';
import type { ReactNode } from 'react';

import type { ApiError } from '@/types/api';

import styles from './StateViews.module.css';

interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
  compact?: boolean;
}

export function EmptyState({
  title,
  description,
  action,
  compact = false,
}: EmptyStateProps): React.ReactElement {
  return (
    <div className={`${styles.empty} ${compact ? styles.emptyCompact : ''}`}>
      <span className={styles.emptyIcon} aria-hidden="true">
        <Inbox size={22} strokeWidth={1.7} />
      </span>
      <div className={styles.emptyTitle}>{title}</div>
      {description && <p className={styles.emptyDescription}>{description}</p>}
      {action && <div className={styles.emptyAction}>{action}</div>}
    </div>
  );
}

interface ErrorStateProps {
  error: Pick<ApiError, 'code' | 'message'>;
  title?: string;
  onRetry?: () => void;
  compact?: boolean;
}

export function ErrorState({
  error,
  title = '加载失败',
  onRetry,
  compact = false,
}: ErrorStateProps): React.ReactElement {
  return (
    <div className={compact ? styles.errorCompact : styles.error}>
      <Alert
        type="error"
        showIcon
        message={title}
        description={
          <div className={styles.errorBody}>
            <span>
              <code>{error.code}</code> · {error.message}
            </span>
            {onRetry && (
              <Button size="small" icon={<RefreshCw size={14} />} onClick={onRetry}>
                重试
              </Button>
            )}
          </div>
        }
      />
    </div>
  );
}

interface LoadingStateProps {
  label?: string;
  rows?: number;
}

export function LoadingState({
  label = '正在加载…',
  rows = 3,
}: LoadingStateProps): React.ReactElement {
  return (
    <div className={styles.loading} role="status" aria-live="polite">
      <span className="xm-sr-only">{label}</span>
      <Skeleton active title={false} paragraph={{ rows }} />
    </div>
  );
}
