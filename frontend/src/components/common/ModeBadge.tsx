import type { ApiMode } from '@/types/api';
import { getApiMode } from '@/api/client';

import styles from './ModeBadge.module.css';

interface ModeBadgeProps {
  mode?: ApiMode;
  compact?: boolean;
}

/** 只有演示数据需要显式提醒；正常使用时不再展示“真实 API”之类技术徽标。 */
export function ModeBadge({
  mode = getApiMode(),
  compact = false,
}: ModeBadgeProps): React.ReactElement | null {
  if (mode !== 'mock') return null;
  return (
    <span
      className={`${styles.badge} ${styles.mock} ${compact ? styles.compact : ''}`}
      data-testid="api-mode-badge"
      data-mode="mock"
      title="当前展示的是演示数据，不代表真实资料与真实问答结果"
    >
      <span className={styles.dot} aria-hidden="true" />
      {compact ? '演示数据' : '演示模式'}
    </span>
  );
}
