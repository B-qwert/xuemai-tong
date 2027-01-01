/** 资料详情兼容性：独立引用/版本加载、真实错误不误判、编辑/软删除入口、父块与完整 ID。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  deleteDocument,
  getDocument,
  listAllDocumentVersions,
  listDocumentChunks,
  listDocumentCitations,
  listDocumentTasks,
  updateDocument,
} from '@/api/documents';
import { fetchSettings } from '@/api/system';
import { DocumentDetailPage } from '@/pages/DocumentDetailPage';
import type { Paginated } from '@/types/api';
import type {
  Chunk,
  DocumentCitationItem,
  DocumentDetail,
  DocumentVersionSummary,
  Task,
} from '@/types/library';

vi.mock('@/api/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/documents')>();
  return {
    ...actual,
    getDocument: vi.fn(),
    listDocumentTasks: vi.fn(),
    listDocumentCitations: vi.fn(),
    listAllDocumentVersions: vi.fn(),
    listDocumentChunks: vi.fn(),
    updateDocument: vi.fn(),
    deleteDocument: vi.fn(),
    reindexDocument: vi.fn(),
    uploadDocument: vi.fn(),
    uploadDocumentVersion: vi.fn(),
    getDocumentVersionStatus: vi.fn(),
  };
});

vi.mock('@/api/system', () => ({
  fetchSettings: vi.fn(),
}));

function page<T>(items: T[]): Paginated<T> {
  return {
    items,
    total: items.length,
    page: 1,
    page_size: 100,
    total_pages: 1,
  };
}

function version(
  id: string,
  no: number,
  status: DocumentVersionSummary['status'] = 'ready',
): DocumentVersionSummary {
  return {
    id,
    version_no: no,
    file_name: `资料-v${no}.pdf`,
    file_ext: 'pdf',
    file_size: 1024 * no,
    status,
    page_count: 10,
    chunk_count: no * 3,
    parent_chunk_count: no,
    char_count: 1000,
    parser_version: 'test',
    error_message: null,
    created_at: '2026-12-19T05:21:59Z',
    ready_at: status === 'ready' ? '2026-12-19T05:22:00Z' : null,
  };
}

const V1 = version('ver_1', 1);
const V2 = version('ver_2', 2);
const V3 = version('ver_3', 3);

function detail(overrides: Partial<DocumentDetail> = {}): DocumentDetail {
  return {
    id: 'doc_test',
    course_id: 'course_1',
    course_name: '机器学习',
    semester_id: 'sem_1',
    semester_name: '2025-2026学年第一学期',
    title: '测试资料',
    doc_type: 'slide',
    description: '原始说明',
    version_count: 3,
    current_version: V3,
    current_version_id: 'ver_3',
    versions: [V3, V2, V1],
    concept_count: 2,
    // 故意不提供 citation_count：测试引用列表未加载时不能显示为 0。
    deleted_at: null,
    created_at: '2026-12-19T05:21:59Z',
    updated_at: '2026-12-19T05:22:00Z',
    ...overrides,
  };
}

function renderPage(): void {
  render(
    <MemoryRouter initialEntries={['/library/documents/doc_test']}>
      <Routes>
        <Route path="/library/documents/:documentId" element={<DocumentDetailPage />} />
        <Route path="/library" element={<div>资料管理落点</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.mocked(getDocument).mockReset().mockResolvedValue(detail());
  vi.mocked(listDocumentTasks).mockReset().mockResolvedValue(page<Task>([]));
  vi.mocked(listDocumentCitations).mockReset().mockResolvedValue(page<DocumentCitationItem>([]));
  vi.mocked(listAllDocumentVersions).mockReset().mockResolvedValue([V3, V2, V1]);
  vi.mocked(listDocumentChunks).mockReset().mockResolvedValue(page<Chunk>([]));
  vi.mocked(fetchSettings)
    .mockReset()
    .mockResolvedValue({ limits: { max_upload_mb: 50 } });
  vi.mocked(updateDocument).mockReset();
  vi.mocked(deleteDocument).mockReset().mockResolvedValue(undefined);
});

describe('资料详情独立加载', () => {
  it('引用接口裸 404 只影响引用页签，主体/版本/文本块继续可用，不把未加载说成 0 条', async () => {
    const user = userEvent.setup();
    vi.mocked(listDocumentCitations).mockRejectedValue({
      status: 404,
      code: 'HTTP_404',
      message: 'Request failed with status code 404',
    });
    const child: Chunk = {
      id: 'chunk_child_basic',
      chunk_index: 1,
      chunk_type: 'child',
      parent_id: 'chunk_parent_basic',
      content: '这是独立于引用接口的文本块内容。',
      char_count: 16,
      page_start: 2,
      page_end: 2,
      para_start: null,
      para_end: null,
      section_path: '第一章',
    };
    vi.mocked(listDocumentChunks).mockResolvedValue(page([child]));

    renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: '测试资料' })).toBeInTheDocument();
    expect(await screen.findByText('这是独立于引用接口的文本块内容。')).toBeInTheDocument();
    await waitFor(() =>
      expect(listAllDocumentVersions).toHaveBeenCalledWith('doc_test', expect.anything()),
    );
    expect(screen.queryByText('暂无引用记录')).not.toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: /被引用/ }));
    expect(await screen.findByText('暂时无法读取被引用记录')).toBeInTheDocument();
    expect(screen.getByText(/Request failed with status code 404/)).toBeInTheDocument();
    expect(screen.queryByText('暂无引用记录')).not.toBeInTheDocument();

    // 入口仍是可重试的，不把接口失败当成永久不可恢复。
    vi.mocked(listDocumentCitations).mockResolvedValueOnce(page([]));
    await user.click(screen.getByRole('button', { name: /重\s*试/ }));
    expect(await screen.findByText('暂无引用记录')).toBeInTheDocument();
    expect(listDocumentCitations).toHaveBeenCalledTimes(2);
  }, 60000);

  it.each([
    ['资源 404', { status: 404, code: 'DOCUMENT_NOT_FOUND', message: '资料不存在或已删除。' }],
    ['网络错误', { code: 'NETWORK_ERROR', message: '无法连接后端服务，请确认服务已启动。' }],
  ])(
    '引用接口%s仍是普通错误，不解释为尚未接入，且显示重试',
    async (_name, error) => {
      const user = userEvent.setup();
      vi.mocked(listDocumentCitations).mockRejectedValue(error);
      renderPage();
      expect(
        await screen.findByRole('heading', { level: 1, name: '测试资料' }),
      ).toBeInTheDocument();
      await user.click(screen.getByRole('tab', { name: /被引用/ }));
      expect(await screen.findByText('引用记录加载失败')).toBeInTheDocument();
      expect(screen.queryByText('暂时无法读取被引用记录')).not.toBeInTheDocument();
      expect(screen.getByText(new RegExp(error.code))).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /重\s*试/ })).toBeInTheDocument();
    },
    60000,
  );

  it('详情不携带 versions 时仍独立加载全部历史版本并只标识一个当前版本', async () => {
    const user = userEvent.setup();
    vi.mocked(getDocument).mockResolvedValue(detail({ versions: undefined, current_version: V3 }));
    vi.mocked(listAllDocumentVersions).mockResolvedValue([V1, V3, V2]);
    renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: '测试资料' })).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /版本历史/ }));
    expect(await screen.findByText('v2')).toBeInTheDocument();
    expect(screen.getAllByText('v1').length).toBeGreaterThan(0);
    const v3Card = screen
      .getAllByText('v3')
      .map((element) => element.closest('article'))
      .find((element): element is HTMLElement => element !== null);
    expect(v3Card).toBeDefined();
    expect(within(v3Card as HTMLElement).getByText('当前版本')).toBeInTheDocument();
    const v2Card = screen.getByText('v2').closest('article');
    expect(v2Card).not.toBeNull();
    expect(within(v2Card as HTMLElement).queryByText('当前版本')).not.toBeInTheDocument();
  }, 60000);

  it('版本列表接口失败不阻塞详情，保留详情响应中的版本并给出重试', async () => {
    const user = userEvent.setup();
    vi.mocked(listAllDocumentVersions).mockRejectedValue({
      status: 500,
      code: 'HTTP_500',
      message: '版本列表暂时不可用',
    });
    renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: '测试资料' })).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /版本历史/ }));
    expect(
      await screen.findByText('版本列表刷新失败，当前显示详情响应中的版本'),
    ).toBeInTheDocument();
    expect(screen.getByText('v2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /重\s*试/ })).toBeInTheDocument();
  }, 60000);

  it('默认展示子块，无页码时显示真实段落/章节，完整长 ID 不被截断，可查看父块', async () => {
    const user = userEvent.setup();
    const parentId = `parent_${'p'.repeat(64)}`;
    const childId = `child_${'c'.repeat(88)}`;
    const child: Chunk = {
      id: childId,
      chunk_index: 7,
      chunk_type: 'child',
      parent_id: parentId,
      content: '无页码的 Markdown 子块内容。',
      char_count: 16,
      page_start: null,
      page_end: null,
      para_start: 2,
      para_end: 3,
      section_path: '第二章 > 2.1 梯度下降',
    };
    const parent: Chunk = {
      id: parentId,
      chunk_index: 3,
      chunk_type: 'parent',
      parent_id: null,
      content: '父块完整上下文。',
      char_count: 8,
      page_start: null,
      page_end: null,
      para_start: 2,
      para_end: 3,
      section_path: '第二章 > 2.1 梯度下降',
    };
    vi.mocked(listDocumentChunks).mockImplementation(async (_id, params) =>
      page(params?.chunk_type === 'parent' ? [parent] : [child]),
    );

    renderPage();
    expect(await screen.findByText('无页码的 Markdown 子块内容。')).toBeInTheDocument();
    expect(screen.getByText('内容片段 #7')).toBeInTheDocument();
    expect(screen.getByText('章节：第二章 > 2.1 梯度下降')).toBeInTheDocument();
    expect(screen.queryByText('页码未提供')).not.toBeInTheDocument();
    expect(screen.queryByText(/第 0 页/)).not.toBeInTheDocument();
    // 精简版详情不展示内部块 ID，也不伪造页码。
    expect(screen.queryByText(childId)).not.toBeInTheDocument();

    await user.click(screen.getByText('完整段落'));
    expect(await screen.findByText('父块完整上下文。')).toBeInTheDocument();
    expect(await screen.findByText('内容片段 #3')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        vi.mocked(listDocumentChunks).mock.calls.some((call) => call[1]?.chunk_type === 'parent'),
      ).toBe(true),
    );
    expect(screen.queryByText(parentId)).not.toBeInTheDocument();
  }, 60000);

  it('引用记录按 is_current 独立显示当前/历史/未知版本角色，不污染引用有效性', async () => {
    const user = userEvent.setup();
    const citationItems: DocumentCitationItem[] = [
      {
        citation_id: 'cit_current',
        message_id: 'msg_1',
        session_id: 'ses_1',
        citation_index: 1,
        quote: '当前版本引用正文',
        page_no: 1,
        is_valid: true,
        version_id: 'ver_3',
        is_current: true,
      },
      {
        citation_id: 'cit_historical',
        message_id: 'msg_2',
        session_id: 'ses_2',
        citation_index: 2,
        quote: '历史版本引用正文',
        page_no: 2,
        is_valid: true,
        version_id: 'ver_2',
        is_current: false,
      },
      {
        citation_id: 'cit_unknown_role',
        message_id: 'msg_3',
        session_id: 'ses_3',
        citation_index: 3,
        quote: '版本角色未知的引用正文',
        page_no: 3,
        is_valid: false,
        version_id: null,
        is_current: null,
      },
    ];
    vi.mocked(listDocumentCitations).mockResolvedValue(page(citationItems));
    renderPage();
    await screen.findByRole('heading', { level: 1, name: '测试资料' });
    await user.click(screen.getByRole('tab', { name: /被引用/ }));
    const currentQuote = await screen.findByText('当前版本引用正文');
    const historicalQuote = screen.getByText('历史版本引用正文');
    const unknownQuote = screen.getByText('版本角色未知的引用正文');
    const currentCard = currentQuote.closest('article');
    const historicalCard = historicalQuote.closest('article');
    const unknownCard = unknownQuote.closest('article');
    expect(currentCard).not.toBeNull();
    expect(within(currentCard as HTMLElement).getByText('最新版本')).toBeInTheDocument();
    expect(within(currentCard as HTMLElement).getByText('引用有效')).toBeInTheDocument();
    expect(historicalCard).not.toBeNull();
    expect(within(historicalCard as HTMLElement).getByText('旧版本')).toBeInTheDocument();
    expect(within(historicalCard as HTMLElement).getByText('引用有效')).toBeInTheDocument();
    expect(unknownCard).not.toBeNull();
    expect(within(unknownCard as HTMLElement).queryByText('最新版本')).not.toBeInTheDocument();
    expect(within(unknownCard as HTMLElement).queryByText('旧版本')).not.toBeInTheDocument();
    expect(within(unknownCard as HTMLElement).getByText('引用已失效')).toBeInTheDocument();
  }, 60000);
});

describe('资料编辑与软删除入口', () => {
  it('编辑只提交 OpenAPI 允许的 title/doc_type/description，成功后刷新详情', async () => {
    const user = userEvent.setup();
    vi.mocked(updateDocument).mockResolvedValue({
      id: 'doc_test',
      course_id: 'course_1',
      title: '更新后的资料',
      doc_type: 'note',
      version_count: 3,
      created_at: '2026-12-19T05:21:59Z',
      updated_at: '2026-12-19T06:00:00Z',
    });
    renderPage();
    await screen.findByRole('heading', { level: 1, name: '测试资料' });
    await user.click(screen.getByRole('button', { name: '编辑信息' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('编辑资料信息')).toBeInTheDocument();
    const titleInput = within(dialog).getByLabelText('资料标题');
    expect(titleInput).toHaveValue('测试资料');
    await user.clear(titleInput);
    await user.type(titleInput, '更新后的资料');
    const description = within(dialog).getByLabelText(/资料说明/);
    await user.clear(description);
    await user.type(description, '更新后的说明');
    await user.click(within(dialog).getByRole('button', { name: '保存修改' }));
    await waitFor(() =>
      expect(updateDocument).toHaveBeenCalledWith('doc_test', {
        title: '更新后的资料',
        doc_type: 'slide',
        description: '更新后的说明',
      }),
    );
    expect(updateDocument).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2));
  }, 60000);

  it('删除前必须确认；取消不调用删除', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { level: 1, name: '测试资料' });
    await user.click(screen.getByRole('button', { name: '删除资料' }));
    expect(await screen.findByText(/确认删除资料“测试资料”/)).toBeInTheDocument();
    expect(deleteDocument).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: /取\s*消/ }));
    expect(deleteDocument).not.toHaveBeenCalled();
  }, 60000);

  it('确认删除只发软删除，成功后返回资料管理', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { level: 1, name: '测试资料' });
    await user.click(screen.getByRole('button', { name: '删除资料' }));
    await user.click(await screen.findByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(deleteDocument).toHaveBeenCalledWith('doc_test'));
    expect(vi.mocked(deleteDocument).mock.calls[0]).toHaveLength(1);
    expect(await screen.findByText('资料管理落点')).toBeInTheDocument();
  }, 60000);

  it('软删除失败时保留详情并显示内联错误', async () => {
    const user = userEvent.setup();
    vi.mocked(deleteDocument).mockRejectedValueOnce({
      status: 409,
      code: 'DOCUMENT_DELETE_CONFLICT',
      message: '资料当前仍被处理任务引用。',
    });
    renderPage();
    await screen.findByRole('heading', { level: 1, name: '测试资料' });
    await user.click(screen.getByRole('button', { name: '删除资料' }));
    await user.click(await screen.findByRole('button', { name: '确认删除' }));
    expect(await screen.findByText('删除资料失败，数据未变更')).toBeInTheDocument();
    expect(screen.getByText(/DOCUMENT_DELETE_CONFLICT/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: '测试资料' })).toBeInTheDocument();
  }, 60000);
});
