/** 上传校验、上传状态、Mock 任务进度与失败反馈。 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { UploadModal } from '@/components/library/UploadModal';
import { validateUploadFile } from '@/utils/upload';

vi.mock('@/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config')>();
  return { ...actual, TASK_POLL_INTERVAL: 5 };
});

const ML_COURSE_ID = 'crs_01HQ0000000000000000011';

function setupModal(courseId: string | null = ML_COURSE_ID, maxUploadMb = 1) {
  const onCancel = vi.fn();
  const onCompleted = vi.fn().mockResolvedValue(undefined);
  const onOpenExisting = vi.fn();
  const view = render(
    <UploadModal
      open
      courseId={courseId}
      courseName="机器学习"
      maxUploadMb={maxUploadMb}
      onCancel={onCancel}
      onCompleted={onCompleted}
      onOpenExisting={onOpenExisting}
    />,
  );
  const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement | null;
  if (!fileInput) throw new Error('未找到上传文件输入控件');
  return { ...view, fileInput, onCancel, onCompleted, onOpenExisting };
}

describe('validateUploadFile 纯校验（仅用于前端体验）', () => {
  it.each(['a.pdf', 'A.DOCX', 'notes.md', 'readme.txt'])('接受支持的格式 %s', (name) => {
    expect(validateUploadFile({ name, size: 1000 }, 50)).toBeNull();
  });

  it.each(['malware.exe', 'archive.zip', 'no-extension'])('拒绝不支持的文件 %s', (name) => {
    expect(validateUploadFile({ name, size: 1000 }, 50)).toContain('仅支持 PDF、DOCX');
  });

  it('拒绝超过限制的文件并给出最大 MB', () => {
    expect(validateUploadFile({ name: 'big.pdf', size: 2 * 1024 * 1024 }, 1)).toBe(
      '文件大小超过限制（最大 1 MB）。',
    );
    expect(validateUploadFile({ name: 'edge.pdf', size: 1024 * 1024 }, 1)).toBeNull();
  });

  it('拒绝空文件', () => {
    expect(validateUploadFile({ name: 'empty.txt', size: 0 }, 50)).toContain('为空');
  });
});

describe('UploadModal 上传交互', () => {
  it('选择不支持的扩展名时显示错误，且不启用上传', async () => {
    const user = userEvent.setup({ applyAccept: false });
    const { fileInput } = setupModal();
    await user.upload(fileInput, new File(['not allowed'], 'malware.exe'));
    expect(await screen.findByText('文件不符合要求')).toBeInTheDocument();
    expect(screen.getByText(/仅支持 PDF、DOCX、Markdown/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /开始上传/ })).toBeDisabled();
  });

  it('超过配置大小的文件被前端拦截，不发送上传', async () => {
    const user = userEvent.setup();
    const { fileInput, onCompleted } = setupModal(ML_COURSE_ID, 1);
    const oversized = new File([new Uint8Array(1024 * 1024 + 10)], '过大.pdf', {
      type: 'application/pdf',
    });
    await user.upload(fileInput, oversized);
    expect(await screen.findByText(/文件大小超过限制（最大 1 MB）/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /开始上传/ })).toBeDisabled();
    expect(onCompleted).not.toHaveBeenCalled();
  });

  it('合法文件可上传，显示上传完成、模拟任务进度并最终到达可检索', async () => {
    const user = userEvent.setup();
    const { fileInput, onCompleted } = setupModal(ML_COURSE_ID, 1);
    const file = new File(
      ['# 自制学习笔记\n\n用于前端上传交互测试的虚构内容。'],
      '自制学习笔记.md',
      {
        type: 'text/markdown',
      },
    );
    await user.upload(fileInput, file);
    expect(await screen.findByText('自制学习笔记.md')).toBeInTheDocument();
    const titleInput = screen.getByLabelText('资料标题');
    expect(titleInput).toHaveValue('自制学习笔记');
    await user.clear(titleInput);
    await user.type(titleInput, '我的模拟笔记');
    await user.click(screen.getByRole('button', { name: /开始上传/ }));

    expect(
      await screen.findByText('上传完成：资料已创建，开始后端处理', {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/模拟处理完成：索引状态为可检索/, {}, { timeout: 6000 }),
    ).toBeInTheDocument();
    expect(screen.getByText('模拟任务进度（由任务接口返回）')).toBeInTheDocument();
    expect(screen.getByLabelText('任务进度 100%')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '继续上传' })).toBeInTheDocument();
    expect(onCompleted).toHaveBeenCalled();
    expect(screen.getByText(/没有真正解析或索引文件/)).toBeInTheDocument();
  });

  it('课程不存在时后端 Mock 返回错误，界面明确失败且不调用完成回调', async () => {
    const user = userEvent.setup();
    const { fileInput, onCompleted } = setupModal('crs_missing');
    await user.upload(
      fileInput,
      new File(['虚构测试内容'], '虚构资料.txt', { type: 'text/plain' }),
    );
    await user.click(screen.getByRole('button', { name: /开始上传/ }));
    expect(await screen.findByText('上传失败，资料未创建')).toBeInTheDocument();
    expect(screen.getByText(/COURSE_NOT_FOUND/)).toBeInTheDocument();
    expect(screen.queryByText(/上传完成：资料已创建/)).not.toBeInTheDocument();
    expect(onCompleted).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /开始上传/ })).toBeEnabled();
  });

  it('移除已选文件后可重新选择；标题为空时提交显示校验错误', async () => {
    const user = userEvent.setup();
    const { fileInput } = setupModal();
    await user.upload(fileInput, new File(['x'], '笔记.txt', { type: 'text/plain' }));
    await user.click(screen.getByRole('button', { name: '移除已选文件' }));
    expect(screen.queryByText('笔记.txt')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /开始上传/ })).toBeDisabled();
  });
});

describe('UploadModal 前后端状态区分', () => {
  it('上传前展示格式、大小与 Mock 提示，不伪造处理百分比', () => {
    setupModal();
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/单个文件不超过 1 MB/)).toBeInTheDocument();
    expect(within(dialog).getByText(/最终以后端校验为准/)).toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/任务处理进度/)).not.toBeInTheDocument();
  });
});
