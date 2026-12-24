import { Alert } from 'antd';
import { FlaskConical } from 'lucide-react';

import { getApiMode } from '@/api/client';
import type { ApiMode } from '@/types/api';

import styles from './ModeBanner.module.css';

interface ModeBannerProps {
  mode?: ApiMode;
}

/** Mock 模式顶部提示条。真实模式返回 null，失败时由各页面错误态呈现，不会回退到 Mock。 */
export function ModeBanner({ mode = getApiMode() }: ModeBannerProps): React.ReactElement | null {
  if (mode !== 'mock') return null;
  return (
    <Alert
      className={styles.banner}
      type="warning"
      showIcon
      icon={<FlaskConical size={18} aria-hidden="true" />}
      message="当前为 Mock 模拟模式"
      description="页面使用仓库 docs/contracts/mock 样例及前端的明确模拟场景，在浏览器中模拟业务交互；不是真实后端结果，也没有调用 DeepSeek。"
    />
  );
}
