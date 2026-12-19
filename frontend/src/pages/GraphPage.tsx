/**
 * 知识脉络页（/graph）—— 阶段四占位。
 */

import { PlaceholderPage } from '@/pages/PlaceholderPage';

export function GraphPage(): React.ReactElement {
  return (
    <PlaceholderPage
      title="知识脉络"
      description="跨学期概念关联图谱与时间线，展示知识如何在不同课程间演进。"
      owner="队长（图谱算法）/ 队员 C（Cytoscape 可视化）"
      planned={[
        'Cytoscape.js 图谱渲染（节点：学期 / 课程 / 文档 / 概念）',
        '8 种关系边（同义合并、语义相关、前置依赖等）',
        '视觉区分：前置依赖用实线粗箭头，语义相关用虚线',
        '点击边查看支撑证据（原文片段）',
        '概念时间线：按学期排序展示出现轨迹',
        '按学期 / 课程筛选',
      ]}
    />
  );
}
