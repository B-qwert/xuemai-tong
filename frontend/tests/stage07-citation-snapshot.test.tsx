/** 第二轮引用兼容：历史快照 document/version 等可 null，失效引用不提供文件下载入口。 */

import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { CitationDrawer } from '@/components/citations/CitationDrawer';
import type { CitationDetail, CitationSummary } from '@/types/chat';

const getCitationMock = vi.hoisted(() => vi.fn());

vi.mock('@/api/citations', () => ({ getCitation: getCitationMock }));

const SUMMARY: CitationSummary = {
  citation_index: 2,
  citation_id: 'cit_snapshot',
  document_title: '历史失效资料',
  relevance: null,
};

const SNAPSHOT: CitationDetail = {
  id: 'cit_snapshot',
  message_id: 'msg_history',
  citation_index: 2,
  chunk_id: null,
  document: null,
  version: null,
  semester: null,
  course: null,
  page_no: 5,
  section_path: '旧章节',
  quote: '历史引用快照原文仍然可核对。',
  char_offset_start: 0,
  char_offset_end: 8,
  relevance: null,
  is_valid: false,
  file_available: false,
  file_url: null,
  semantic_support: null,
  created_at: '2026-12-21T00:00:00Z',
};

beforeEach(() => {
  getCitationMock.mockReset();
});

describe('第二轮 · 历史引用快照', () => {
  it('document/version/semester/course 为 null 时展示快照，不伪造版本、页码类型、相关度或语义', async () => {
    getCitationMock.mockResolvedValueOnce(SNAPSHOT);
    render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);

    expect(await screen.findByText('引用已失效', { exact: true })).toBeInTheDocument();
    expect(screen.getByText('历史失效资料')).toBeInTheDocument();
    expect(screen.getByText('版本信息未填写')).toBeInTheDocument();
    expect(
      screen.getByText('后端页码：第 5 页 · 章节/段落：旧章节（文件类型未提供）'),
    ).toBeInTheDocument();
    expect(screen.getByText('暂无相关度信息')).toBeInTheDocument();
    expect(screen.getByText(/内容尚未核验/)).toBeInTheDocument();
    expect(screen.getByText(/历史引用快照原文仍然可核对/)).toBeInTheDocument();
    expect(screen.queryByText('演示模式：不能打开真实原文')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /打开演示样张|PDF\.js 演示样张/ })).toBeNull();
    expect(screen.queryByRole('link', { name: /打开来源文件|在新窗口打开原文件/ })).toBeNull();
  });

  it('即使失效引用误带 file_available=true/file_url，也不渲染任何原文件下载/PDF 入口', async () => {
    getCitationMock.mockResolvedValueOnce({
      ...SNAPSHOT,
      file_available: true,
      file_url: '/api/v1/documents/doc_deleted/versions/ver_deleted/file',
      version: { id: 'ver_deleted', version_no: 1, file_ext: 'pdf' },
    });
    render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);

    expect(await screen.findByText('引用已失效', { exact: true })).toBeInTheDocument();
    expect(screen.getByText('原资料可能已被删除或替换。下面保留的是当时的原文摘录，仅供核对，不能作为当前依据。')).toBeInTheDocument();
    expect(screen.queryByText('演示模式：不能打开真实原文')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /打开演示样张|PDF\.js 演示样张/ })).toBeNull();
    expect(screen.queryByRole('link', { name: /打开来源文件|在新窗口打开原文件/ })).toBeNull();
    await waitFor(() =>
      expect(screen.queryByText(/在新窗口打开原文件（第 5 页）/)).not.toBeInTheDocument(),
    );
  });
});
