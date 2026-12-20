import type { ApiMode } from '@/types/api';
import { getApiMode } from '@/api/client';

import styles from './ModeBadge.module.css';

interface ModeBadgeProps {
  mode?: ApiMode;
  compact?: boolean;
}

/** 数据模式可见标识：Mock 样例与真实 API 绝不混淆。 */
export function ModeBadge({
  mode = getApiMode(),
  compact = false,
}: ModeBadgeProps): React.ReactElement {
  const mock = mode === 'mock';
  return (
    <span
      className={`${styles.badge} ${mock ? styles.mock : styles.real} ${compact ? styles.compact : ''}`}
      data-testid="api-mode-badge"
      data-mode={mode}
      title={mock ? '仓库 Mock 样例，内存模拟，不代表真实后端' : '请求会发送至配置的后端 API'}
    >
      <span className={styles.dot} aria-hidden="true" />
      {mock ? (compact ? 'Mock 模拟' : 'Mock 模拟模式') : compact ? '真实 API' : '真实 API 模式'}
    </span>
  );
}
