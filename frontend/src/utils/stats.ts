/** 统计值展示：不能把 null/缺失转换为 0；真实 0 明确显示为 0。 */

import type { StatCount } from '@/types/system';

export const UNAVAILABLE_STAT_LABEL = '暂不可用';

export function formatStatCount(value: StatCount): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return UNAVAILABLE_STAT_LABEL;
  return value.toLocaleString('zh-CN');
}
