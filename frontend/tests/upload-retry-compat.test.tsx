/** 任务查询失败重试 vs 重新索引；上传任务成功但资料未 ready 的准确展示。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  getDocumentVersionStatus,
  reindexDocument,
  uploadDocument,
  uploadDocumentVersion,
} from '@/api/documents';
import { getTask } from '@/api/tasks';
import { UploadModal } from '@/components/library/UploadModal';
import type { Task, UploadResponse } from '@/types/library';

vi.mock('@/api/tasks', () => ({
  getTask: vi.fn(),
}));

vi.mock('@/api/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/documents')>();
  return {
    ...actual,
    uploadDocument: vi.fn(),
    uploadDocumentVersion: vi.fn(),
    getDocumentVersionStatus: vi.fn(),
    reindexDocument: vi.fn(),
  };
});

vi.mock('@/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config')>();
  return { ...actual, TASK_POLL_INTERVAL: 5 };
});

const UPLOAD_RESPONSE: UploadResponse = {
  document: {
    id: 'doc_upload_1',
    title: '任务语义测试',
    course_id: 'course_1',
    doc_type: 'note',
    version_count: 1,
  },
  version: {
    id: 'ver_upload_1',
    version_no: 1,
    file_name: '任务语义测试.md',
    file_ext: 'md',
    file_size: 12,
    status: 'pending',
    page_count: null,
    chunk_count: 0,
    parent_chunk_count: 0,
    char_count: null,
    parser_version: null,
    error_message: null,
    created_at: '2026-12-19T05:21:59Z',
    ready_at: null,
  },
  task: { id: 'task_1', status: 'queued', stage: null, progress: 0 },
  duplicate: false,
  message: 'Mock 模拟上传',
};

const FAILED_TASK: Task = {
  id: 'task_1',
  status: 'failed',
  stage: 'unknown',
  progress: 25,
  version_id: 'ver_upload_1',
  document_id: 'doc_upload_1',
  task_type: 'ingest',
  attempt: 1,
  error_code: 'PARSE_FAILED',
  error_message: '后端解析失败',
  created_at: '2026-12-19T05:21:59Z',
  started_at: '2026-12-19T05:22:00Z',
  finished_at: '2026-12-19T05:22:01Z',
};

const SUCCEEDED_TASK: Task = {
  ...FAILED_TASK,
  status: 'succeeded',
  stage: 'persist',
  progress: 100,
  error_code: null,
  error_message: null,
  finished_at: '2026-12-19T05:22:03Z',
};

function setup(): void {
  vi.mocked(uploadDocument).mockResolvedValue(UPLOAD_RESPONSE);
  vi.mocked(uploadDocumentVersion).mockResolvedValue(UPLOAD_RESPONSE);
  const onCompleted = vi.fn().mockResolvedValue(undefined);
  render(
    <UploadModal
      open
      courseId="course_1"
      courseName="机器学习"
      maxUploadMb={50}
      onCancel={vi.fn()}
      onCompleted={onCompleted}
      onOpenExisting={vi.fn()}
    />,
  );
  const dialog = screen.getByRole('dialog');
  const input = dialog.querySelector('input[type="file"]') as HTMLInputElement | null;
  if (!input) throw new Error('未找到上传文件输入控件');
}

async function chooseAndStart(user: ReturnType<typeof userEvent.setup>): Promise<HTMLElement> {
  const dialog = screen.getByRole('dialog');
  const input = dialog.querySelector('input[type="file"]') as HTMLInputElement;
  await user.upload(
    input,
    new File(['任务语义测试内容'], '任务语义测试.md', { type: 'text/markdown' }),
  );
  await user.click(within(dialog).getByRole('button', { name: /开始上传/ }));
  return dialog;
}

beforeEach(() => {
  vi.mocked(uploadDocument).mockReset();
  vi.mocked(uploadDocumentVersion).mockReset();
  vi.mocked(getDocumentVersionStatus).mockReset();
  vi.mocked(reindexDocument).mockReset();
  vi.mocked(getTask).mockReset();
});

describe('上传任务查询重试与重新索引', () => {
  it('网络错误后“重试查询”继续查询同一 task，不触发 reindex；任务失败后重新索引才发新任务', async () => {
    const user = userEvent.setup();
    vi.mocked(getTask)
      .mockRejectedValueOnce({ code: 'NETWORK_ERROR', message: '任务查询暂时失败' })
      .mockResolvedValueOnce(FAILED_TASK)
      .mockResolvedValueOnce(SUCCEEDED_TASK);
    vi.mocked(getDocumentVersionStatus)
      .mockResolvedValueOnce('failed')
      .mockResolvedValueOnce('ready');
    vi.mocked(reindexDocument).mockResolvedValue({
      task: { id: 'task_2', status: 'queued', stage: null, progress: 0 },
      version_id: 'ver_upload_1',
    });

    setup();
    const dialog = await chooseAndStart(user);
    expect(await within(dialog).findByText('无法获取处理任务状态')).toBeInTheDocument();
    expect(within(dialog).getByText(/任务查询暂时失败/)).toBeInTheDocument();
    expect(reindexDocument).not.toHaveBeenCalled();
    expect(getTask).toHaveBeenCalledTimes(1);
    expect(getTask).toHaveBeenLastCalledWith('task_1', expect.any(AbortSignal));

    await user.click(within(dialog).getByRole('button', { name: '重试查询' }));
    expect(await within(dialog).findByText('后端处理失败')).toBeInTheDocument();
    expect(within(dialog).getByText(/PARSE_FAILED/)).toBeInTheDocument();
    expect(within(dialog).getByText(/后端解析失败/)).toBeInTheDocument();
    expect(getTask).toHaveBeenCalledTimes(2);
    expect(getTask).toHaveBeenLastCalledWith('task_1', expect.any(AbortSignal));
    expect(reindexDocument).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole('button', { name: /重新索引（重试）/ }));
    await waitFor(() =>
      expect(reindexDocument).toHaveBeenCalledWith('doc_upload_1', 'ver_upload_1'),
    );
    expect(await within(dialog).findByText('模拟处理完成：索引状态为可检索')).toBeInTheDocument();
    expect(getTask).toHaveBeenCalledTimes(3);
    expect(getTask).toHaveBeenLastCalledWith('task_2', expect.any(AbortSignal));
  }, 60000);

  it('任务 succeeded 但版本状态仍为 embedding 时，不显示可检索', async () => {
    const user = userEvent.setup();
    vi.mocked(getTask).mockResolvedValue(SUCCEEDED_TASK);
    vi.mocked(getDocumentVersionStatus).mockResolvedValue('embedding');
    setup();
    const dialog = await chooseAndStart(user);
    expect(await within(dialog).findByText('处理任务已完成，但资料尚未就绪')).toBeInTheDocument();
    expect(
      within(dialog).getByText(/当前版本索引状态为“向量化中”，尚未可检索/),
    ).toBeInTheDocument();
    expect(within(dialog).queryByText('模拟处理完成：索引状态为可检索')).not.toBeInTheDocument();
  }, 60000);
});
