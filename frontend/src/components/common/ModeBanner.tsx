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
      message="当前为演示模式"
      description="这里展示的是预先准备的演示数据，操作不会上传你的真实文件，回答也不是实时生成的。"
    />
  );
}
