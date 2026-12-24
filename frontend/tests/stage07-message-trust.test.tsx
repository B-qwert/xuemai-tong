/** 阶段七界面：引用合法性与语义未核验区分、缺失引用提示、右侧引用卡片详情核对。 */

import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import { MessageList } from '@/components/chat/MessageList';
import type { ChatMessage, CitationSummary } from '@/types/chat';

const VALID_CITATION: CitationSummary = {
  citation_index: 1,
  citation_id: 'cit_01HQ0000000000000000001',
  document_title: '最优化方法讲义',
  course_name: '最优化方法',
  semester_name: '2024-2025学年第一学期',
  page_no: 18,
  relevance: 'high',
};

const INVALID_CITATION: CitationSummary = {
  citation_index: 2,
  citation_id: 'cit_01HQ0000000000000000003',
  document_title: '操作系统实验指导',
  course_name: '操作系统',
  semester_name: '2024-2025学年第二学期',
  page_no: 22,
  relevance: 'medium',
};

describe('阶段七 · 引用可信性与缺失状态', () => {
  it('mixed 的历史 completed 消息也按降级显示，明确警告且不出现“已完成”', () => {
    const message: ChatMessage = {
      id: 'msg_mixed',
      role: 'assistant',
      content: '第一段有依据[1]，另一条历史引用仅保留快照[2]。',
      status: 'completed',
      created_at: '2026-12-21T00:00:00Z',
      citation_status: 'mixed',
      semantic_support: 'not_checked',
      evidence_supported: false,
      citations: [VALID_CITATION, INVALID_CITATION],
      latency_ms: 1200,
      token_count: 30,
    };
    render(
      <MessageList
        messages={[message]}
        streaming={false}
        activeAssistantId={null}
        liveCitations={[]}
        onCitationClick={vi.fn()}
      />,
    );
    expect(screen.getByText('安全降级')).toBeInTheDocument();
    expect(screen.queryByText(/已完成/)).not.toBeInTheDocument();
    expect(screen.getByText(/citation_status=mixed/)).toBeInTheDocument();
    expect(screen.getByText(/证据支持标记为 false/)).toBeInTheDocument();
    expect(screen.getByText(/语义未核验/)).toBeInTheDocument();
    expect(screen.queryByText(/事实已验证|答案完全可信/)).not.toBeInTheDocument();
  });

  it('正文引用 [2] 没有后端引用记录时显示警告和 [2?]，不补造来源按钮', () => {
    const message: ChatMessage = {
      id: 'msg_missing',
      role: 'assistant',
      content: '第一段有来源[1]，第二段缺少对应来源[2]。',
      status: 'completed',
      created_at: '2026-12-21T00:00:00Z',
      citation_status: 'valid',
      semantic_support: 'not_checked',
      citations: [VALID_CITATION],
    };
    render(
      <MessageList
        messages={[message]}
        streaming={false}
        activeAssistantId={null}
        liveCitations={[]}
        onCitationClick={vi.fn()}
      />,
    );
    expect(screen.getByText(/引用缺失：正文中的 \[2\] 不在后端引用列表中/)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '引用 2 缺失' })).toHaveTextContent('[2?]');
    expect(screen.getAllByRole('button', { name: /查看引用/ })).toHaveLength(1);
    expect(screen.getByText(/语义未核验/)).toBeInTheDocument();
  });

  it('历史会话右侧卡片独立核对引用详情并展示合法与来源可访问状态', async () => {
    render(
      <MemoryRouter initialEntries={['/chat/ses_01HQ0000000000000000001']}>
        <AppRoutes />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/根据你的资料，梯度下降最早出现在/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText('引用合法').length).toBeGreaterThanOrEqual(2), {
      timeout: 5000,
    });
    expect(screen.getAllByText('来源文件可访问').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('语义未核验').length).toBeGreaterThanOrEqual(2);
    expect(
      screen.getByText(/引用合法、来源文件可访问与语义支持是三件不同的事/),
    ).toBeInTheDocument();
  });
});
