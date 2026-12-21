/** 安全 Markdown、引用标记交互与无效/缺失引用状态。 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { MarkdownRenderer } from '@/components/chat/MarkdownRenderer';
import type { CitationSummary } from '@/types/chat';

const CITATION: CitationSummary = {
  citation_index: 1,
  citation_id: 'cit_01HQ0000000000000000001',
  document_title: '最优化方法讲义',
  course_name: '最优化方法',
  semester_name: '2024-2025学年第一学期',
  page_no: 18,
  relevance: 'high',
};

describe('MarkdownRenderer 安全渲染', () => {
  it('渲染标题、粗体、列表与代码块，同时剥离原始 HTML 脚本', () => {
    const content = [
      '## 结论',
      '',
      '**梯度下降**是常用方法。',
      '',
      '- 第一项',
      '- 第二项',
      '',
      '```ts',
      'const answer = 42;',
      '```',
      '',
      '<script>window.__xss_should_not_exist = 1</script>',
      '<img src=x onerror="window.__xss_should_not_exist = 2">',
    ].join('\n');
    const { container } = render(<MarkdownRenderer content={content} />);
    expect(screen.getByRole('heading', { name: '结论' })).toBeInTheDocument();
    expect(screen.getByText('梯度下降').tagName).toBe('STRONG');
    expect(screen.getByText('const answer = 42;')).toBeInTheDocument();
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(
      (window as unknown as { __xss_should_not_exist?: number }).__xss_should_not_exist,
    ).toBeUndefined();
  });

  it('丢弃 javascript: 链接，外链使用新窗口并带 noopener noreferrer', () => {
    render(
      <MarkdownRenderer
        content={'[危险链接](javascript:alert(1)) 与 [安全外链](https://example.com/doc)'}
      />,
    );
    const safe = screen.getByRole('link', { name: '安全外链' });
    expect(safe).toHaveAttribute('href', 'https://example.com/doc');
    expect(safe).toHaveAttribute('target', '_blank');
    expect(safe.getAttribute('rel')).toContain('noopener');
    expect(safe.getAttribute('rel')).toContain('noreferrer');
    expect(safe.getAttribute('rel')).toContain('nofollow');
    const dangerous = screen.queryByRole('link', { name: '危险链接' });
    expect(dangerous).toBeNull();
    expect(screen.getByText('危险链接')).toBeInTheDocument();
  });

  it('Markdown 图片不请求远程资源，只显示占位文字', () => {
    const { container } = render(
      <MarkdownRenderer content={'![远程图片](https://example.com/tracker.png)'} />,
    );
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText(/未加载图片：远程图片/)).toBeInTheDocument();
  });
});

describe('引用编号交互与缺失状态', () => {
  it('有效 [1] 渲染为可点击引用按钮并回传后端引用摘要', async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <MarkdownRenderer
        content={'梯度下降最早出现在《最优化方法》课程中[1]，详见讲义。'}
        citations={[CITATION]}
        onCitationClick={onClick}
      />,
    );
    const button = screen.getByRole('button', { name: '查看引用 1：最优化方法讲义' });
    expect(button).toHaveTextContent('[1]');
    await user.click(button);
    expect(onClick).toHaveBeenCalledWith(CITATION);
  });

  it('回答中的 [2] 缺少对应引用时显示“引用缺失”，不生成按钮、不伪造来源', () => {
    render(
      <MarkdownRenderer
        content={'第一句有引用[1]，第二句没有对应引用[2]。'}
        citations={[CITATION]}
      />,
    );
    expect(screen.getByRole('button', { name: '查看引用 1：最优化方法讲义' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '引用 2 缺失' })).toHaveTextContent('[2?]');
    expect(screen.queryByRole('button', { name: /引用 2：/ })).toBeNull();
  });

  it('流式期间尚未到达的引用显示为“尚未确认”，而不是直接认定缺失', () => {
    render(<MarkdownRenderer content={'正在生成[3]。'} citations={[]} streaming />);
    expect(screen.getByRole('img', { name: '引用 3 尚未确认' })).toHaveTextContent('[3?]');
  });

  it('行内代码与代码块里的 [n] 保持原样，不转成引用按钮', () => {
    render(
      <MarkdownRenderer
        content={'代码 `arr[1]` 与说明。\n\n```\nvalue[2]\n```'}
        citations={[CITATION]}
      />,
    );
    expect(screen.queryByRole('button', { name: /查看引用/ })).toBeNull();
    expect(screen.getByText('arr[1]')).toBeInTheDocument();
  });
});
