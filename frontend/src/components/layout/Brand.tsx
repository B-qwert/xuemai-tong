import { Link } from 'react-router-dom';

import styles from './Brand.module.css';

interface BrandProps {
  collapsed?: boolean;
}

export function Brand({ collapsed = false }: BrandProps): React.ReactElement {
  return (
    <Link
      to="/dashboard"
      className={`${styles.brand} ${collapsed ? styles.collapsed : ''}`}
      aria-label="学脉通 · 返回概览"
      title="学脉通 · 返回概览"
    >
      <span className={styles.mark} aria-hidden="true">
        <span className={styles.markNodeA} />
        <span className={styles.markNodeB} />
        <span className={styles.markNodeC} />
        <span className={styles.markLine} />
      </span>
      {!collapsed && (
        <span className={styles.wordmark}>
          <strong>学脉通</strong>
          <small>跨学期知识脉络</small>
        </span>
      )}
    </Link>
  );
}
