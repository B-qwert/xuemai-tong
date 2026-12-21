/** 真实 Mock 适配器下的编辑、软删除、新版本上传与页面操作入口。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

import {
  deleteDocument,
  getDocument,
  getDocumentVersionStatus,
  listDocuments,
  updateDocument,
  uploadDocumentVersion,
} from '@/api/documents';
import { getTask } from '@/api/tasks';
import { DocumentDetailPage } from '@/pages/DocumentDetailPage';

vi.mock('@/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config')>();
  // 只缩短任务轮询间隔，让 UI 集成测试不等待 5 分钟上限。
  return { ...actual, TASK_POLL_INTERVAL: 5 };
});

const DOC_WITH_THREE_VERSIONS = 'doc_01HQ0000000000000000001';
const DOC_WITH_CHUNKS = 'doc_01HQ0000000000000000010';

describe('资料 API 基础操作（Mock 适配器，不是真实后端联调）', () => {
  it('编辑接口只更新元数据并返回更新后的列表项', async () => {
    const before = await getDocument(DOC_WITH_CHUNKS);
    const updated = await updateDocument(DOC_WITH_CHUNKS, {
      title: '更新后的最优化讲义',
      doc_type: 'note',
      description: '编辑后的说明',
    });
    expect(updated).toMatchObject({
      id: DOC_WITH_CHUNKS,
      title: '更新后的最优化讲义',
      doc_type: 'note',
      description: '编辑后的说明',
    });
    const after = await getDocument(DOC_WITH_CHUNKS);
    expect(after.version_count).toBe(before.version_count);
    expect(after.versions?.map((item) => item.id)).toEqual(before.versions?.map((item) => item.id));
  });

  it('默认删除为软删除：资料随后 404、不再出现在列表，历史版本不返回', async () => {
    const before = await getDocument(DOC_WITH_CHUNKS);
    expect(before.deleted_at).toBeNull();
    await deleteDocument(DOC_WITH_CHUNKS);
    await expect(getDocument(DOC_WITH_CHUNKS)).rejects.toMatchObject({
      code: 'DOCUMENT_NOT_FOUND',
      status: 404,
    });
    const docs = await listDocuments({ course_id: before.course_id, page_size: 100 });
    expect(docs.items.some((item) => item.id === DOC_WITH_CHUNKS)).toBe(false);
  });

  it('POST /documents/{id}/versions 创建新版本、只上传 file，并经独立版本接口可见', async () => {
    const docId = DOC_WITH_THREE_VERSIONS;
    const before = await getDocument(docId);
    const progress: number[] = [];
    const file = new File(
      ['# 新版本 Markdown\n\n这是前端兼容性测试使用的虚构内容。'],
      '数据结构新版说明.md',
      { type: 'text/markdown' },
    );
    const response = await uploadDocumentVersion(docId, file, (percent) => progress.push(percent));
    expect(response.duplicate).toBe(false);
    expect(response.version).toMatchObject({
      version_no: 4,
      status: 'pending',
      file_name: '数据结构新版说明.md',
      chunk_count: 0,
    });
    expect(response.task).toMatchObject({ status: 'queued', progress: 0 });
    expect(response.version.id).not.toBe(before.current_version?.id);
    expect(progress[0]).toBe(0);
    expect(progress[progress.length - 1]).toBe(100);

    const after = await getDocument(docId);
    expect(after.version_count).toBe(4);
    expect(after.current_version?.id).toBe(response.version.id);
    expect(after.versions?.map((item) => item.version_no)).toEqual([4, 3, 2, 1]);
    expect((await getDocumentVersionStatus(docId, response.version.id)) === 'pending').toBe(true);

    const taskId = response.task?.id ?? '';
    for (let i = 0; i < 4; i += 1) await getTask(taskId);
    expect(await getDocumentVersionStatus(docId, response.version.id)).toBe('ready');
  });

  it('新版本重复文件返回 409 DUPLICATE_FILE，不支持的格式返回 415', async () => {
    const docId = DOC_WITH_THREE_VERSIONS;
    const existing = (await getDocument(docId)).versions?.[0];
    expect(existing).toBeDefined();
    const file = new File(
      [new Uint8Array(existing?.file_size ?? 1)],
      existing?.file_name ?? '重名.md',
    );
    // 先证明同一文件名/大小在版本列表内被 Mock 判为 409（真实内容哈希由后端负责）。
    await expect(uploadDocumentVersion(docId, file)).rejects.toMatchObject({
      code: 'DUPLICATE_FILE',
      status: 409,
    });
    await expect(
      uploadDocumentVersion(docId, new File(['bad'], 'malware.exe')),
    ).rejects.toMatchObject({ code: 'UNSUPPORTED_FORMAT', status: 415 });
    expect((await getDocument(docId)).version_count).toBe(3);
  });
});

describe('资料详情页：新版本上传入口（Mock 构建）', () => {
  it('只通过新版本 modal 上传，成功后显示新版本并刷新版本列表；每页默认子块与操作按钮均可见', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={[`/library/documents/${DOC_WITH_THREE_VERSIONS}`]}>
        <Routes>
          <Route path="/library/documents/:documentId" element={<DocumentDetailPage />} />
          <Route path="/library" element={<div>资料管理落点</div>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(
      await screen.findByRole('heading', { level: 1, name: '数据结构课件' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '编辑信息' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '删除资料' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '上传新版本' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('上传新版本')).toBeInTheDocument();
    expect(within(dialog).queryByLabelText('资料标题')).not.toBeInTheDocument();
    const fileInput = dialog.querySelector('input[type="file"]') as HTMLInputElement | null;
    expect(fileInput).not.toBeNull();
    await user.upload(
      fileInput as HTMLInputElement,
      new File(['# 上传的新版本\n\n用于测试新版本界面流程。'], '数据结构补充笔记.md', {
        type: 'text/markdown',
      }),
    );
    expect(await within(dialog).findByText('数据结构补充笔记.md')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: /开始上传/ }));
    expect(
      await within(dialog).findByText(
        '上传完成：新版本已创建，开始后端处理',
        {},
        { timeout: 10000 },
      ),
    ).toBeInTheDocument();
    expect(
      await within(dialog).findByText(/模拟处理完成：索引状态为可检索/, {}, { timeout: 15000 }),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: /完\s*成/ }));

    await user.click(screen.getByRole('tab', { name: /版本记录/ }));
    await waitFor(() => expect(screen.getAllByText('v4').length).toBeGreaterThan(0));
    expect(screen.getAllByText('数据结构补充笔记.md').length).toBeGreaterThan(0);
    expect(screen.getByText('v3')).toBeInTheDocument();
  }, 60000);
});
