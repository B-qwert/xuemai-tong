/**
 * 智能问答页（/chat）—— 阶段四占位。
 */

import { PlaceholderPage } from '@/pages/PlaceholderPage';

export function ChatPage(): React.ReactElement {
  return (
    <PlaceholderPage
      title="智能问答"
      description="核心页面：基于混合检索与智能体编排，给出带真实引用的答案。"
      owner="队长（智能体）/ 队员 C（前端）"
      planned={[
        '三栏布局（会话列表 / 对话区 / 引用与知识面板）',
        'SSE 流式输出（10 种事件）',
        '智能体执行轨迹展示（工具、状态、耗时、摘要）',
        '引用卡片与相关度定性标签（高 / 中 / 低，不显示百分比）',
        'PDF 页码定位与引用原文高亮',
        '证据不足时明确提示，不编造答案',
      ]}
    />
  );
}
