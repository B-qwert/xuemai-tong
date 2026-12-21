/** 学期/课程表单：必填、长度/格式/日期/学分校验、成功提交、失败反馈与防重复提交。 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { CourseFormModal } from '@/components/library/CourseFormModal';
import { SemesterFormModal } from '@/components/library/SemesterFormModal';
import type { Semester } from '@/types/library';

const EXISTING_SEMESTER: Semester = {
  id: 'sem_test_1',
  name: '2024-2025学年第一学期',
  academic_year: '2024-2025',
  term_no: 1,
  start_date: '2024-09-02',
  end_date: '2025-01-15',
  note: '大二上学期',
  course_count: 1,
  document_count: 0,
  created_at: '2026-12-19T05:21:59Z',
  updated_at: '2026-12-19T05:21:59Z',
};

function renderSemesterForm(
  overrides: {
    semester?: Semester | null;
    onSave?: (payload: unknown) => Promise<void>;
    onCancel?: () => void;
  } = {},
) {
  const onSave = overrides.onSave ?? vi.fn().mockResolvedValue(undefined);
  const onCancel = overrides.onCancel ?? vi.fn();
  render(
    <SemesterFormModal
      open
      semester={overrides.semester ?? null}
      onCancel={onCancel}
      onSave={onSave}
    />,
  );
  return { onSave, onCancel };
}

describe('SemesterFormModal', () => {
  it('空表单提交显示必填校验，且不调用保存接口', async () => {
    const user = userEvent.setup();
    const { onSave } = renderSemesterForm();
    await user.click(screen.getByRole('button', { name: '创建学期' }));
    expect(await screen.findByText('请输入学期名称')).toBeInTheDocument();
    expect(await screen.findByText('请输入学年，例如 2024-2025')).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('拒绝非法学年格式并显示明确提示', async () => {
    const user = userEvent.setup();
    const { onSave } = renderSemesterForm();
    await user.type(screen.getByLabelText('学期名称'), '2026-2027学年第一学期');
    await user.type(screen.getByLabelText('学年'), '2026/2027');
    await user.click(screen.getByRole('button', { name: '创建学期' }));
    expect(await screen.findByText(/学年格式应为 YYYY-YYYY/)).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('结束日期早于开始日期时阻止提交', async () => {
    const user = userEvent.setup();
    const { onSave } = renderSemesterForm();
    await user.type(screen.getByLabelText('学期名称'), '2026-2027学年第一学期');
    await user.type(screen.getByLabelText('学年'), '2026-2027');
    fireEvent.change(screen.getByLabelText(/开始日期/), { target: { value: '2026-09-10' } });
    fireEvent.change(screen.getByLabelText(/结束日期/), { target: { value: '2026-09-01' } });
    await user.click(screen.getByRole('button', { name: '创建学期' }));
    expect(await screen.findByText('结束日期不能早于开始日期')).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('填写合法内容后提交符合 SemesterCreate 的载荷并关闭', async () => {
    const user = userEvent.setup();
    const { onSave, onCancel } = renderSemesterForm();
    await user.type(screen.getByLabelText('学期名称'), '2026-2027学年第一学期');
    await user.type(screen.getByLabelText('学年'), '2026-2027');
    fireEvent.change(screen.getByLabelText(/开始日期/), { target: { value: '2026-09-01' } });
    fireEvent.change(screen.getByLabelText(/结束日期/), { target: { value: '2027-01-15' } });
    await user.type(screen.getByLabelText(/备注/), '前端表单测试');
    await user.click(screen.getByRole('button', { name: '创建学期' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(onSave).toHaveBeenCalledWith({
      name: '2026-2027学年第一学期',
      academic_year: '2026-2027',
      term_no: 1,
      start_date: '2026-09-01',
      end_date: '2027-01-15',
      note: '前端表单测试',
    });
    await waitFor(() => expect(onCancel).toHaveBeenCalledTimes(1));
  });

  it('编辑模式锁定学年与学期类型，只提交 SemesterUpdate 允许字段', async () => {
    const user = userEvent.setup();
    const { onSave } = renderSemesterForm({ semester: EXISTING_SEMESTER });
    expect(screen.getByLabelText('学年')).toBeDisabled();
    const nameInput = screen.getByLabelText('学期名称');
    await user.clear(nameInput);
    await user.type(nameInput, '2024-2025学年第一学期（修订）');
    await user.click(screen.getByRole('button', { name: '保存修改' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    const payload = (onSave as ReturnType<typeof vi.fn>).mock.calls[0]?.[0] as Record<
      string,
      unknown
    >;
    expect(payload).toMatchObject({
      name: '2024-2025学年第一学期（修订）',
      start_date: '2024-09-02',
      end_date: '2025-01-15',
      note: '大二上学期',
    });
    expect(payload).not.toHaveProperty('academic_year');
    expect(payload).not.toHaveProperty('term_no');
  });

  it('保存失败时保留弹窗并显示错误码，不显示成功', async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    const onSave = vi.fn().mockRejectedValue({
      code: 'SEMESTER_NAME_EXISTS',
      message: '同学年下已存在同名学期。',
      status: 409,
    });
    renderSemesterForm({ onSave, onCancel });
    await user.type(screen.getByLabelText('学期名称'), '2024-2025学年第一学期');
    await user.type(screen.getByLabelText('学年'), '2024-2025');
    await user.click(screen.getByRole('button', { name: '创建学期' }));
    expect(await screen.findByText('保存失败')).toBeInTheDocument();
    expect(screen.getByText(/SEMESTER_NAME_EXISTS/)).toBeInTheDocument();
    expect(screen.getByText(/同学年下已存在同名学期/)).toBeInTheDocument();
    expect(onCancel).not.toHaveBeenCalled();
  });

  it('提交过程中禁用按钮并阻止重复提交', async () => {
    const user = userEvent.setup();
    let resolveSave: (() => void) | undefined;
    const onSave = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveSave = resolve;
        }),
    );
    renderSemesterForm({ onSave });
    await user.type(screen.getByLabelText('学期名称'), '2026-2027学年第一学期');
    await user.type(screen.getByLabelText('学年'), '2026-2027');
    const submit = screen.getByRole('button', { name: '创建学期' });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(submit).toBeDisabled();
    resolveSave?.();
    await waitFor(() => expect(submit).toBeEnabled());
  });
});

function renderCourseForm(
  overrides: { course?: null; onSave?: (payload: unknown) => Promise<void> } = {},
) {
  const onSave = overrides.onSave ?? vi.fn().mockResolvedValue(undefined);
  const onCancel = vi.fn();
  render(
    <CourseFormModal
      open
      semesterId="sem_test_1"
      course={overrides.course ?? null}
      onCancel={onCancel}
      onSave={onSave}
    />,
  );
  return { onSave, onCancel };
}

describe('CourseFormModal', () => {
  it('课程名称必填校验生效', async () => {
    const user = userEvent.setup();
    const { onSave } = renderCourseForm();
    await user.click(screen.getByRole('button', { name: '创建课程' }));
    expect(await screen.findByText('请输入课程名称')).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('学分超出契约范围时阻止提交', async () => {
    const user = userEvent.setup();
    const { onSave } = renderCourseForm();
    await user.type(screen.getByLabelText('课程名称'), '编译原理');
    const creditInput = screen.getByLabelText(/学分/);
    await user.clear(creditInput);
    await user.type(creditInput, '25');
    await user.click(screen.getByRole('button', { name: '创建课程' }));
    expect(await screen.findByText('学分应大于 0 且不超过 20')).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('创建课程提交包含 semester_id 的载荷', async () => {
    const user = userEvent.setup();
    const { onSave, onCancel } = renderCourseForm();
    await user.type(screen.getByLabelText('课程名称'), '编译原理');
    await user.type(screen.getByLabelText(/课程代码/), 'CS301');
    await user.type(screen.getByLabelText(/授课教师/), '测试教师');
    const creditInput = screen.getByLabelText(/学分/);
    await user.clear(creditInput);
    await user.type(creditInput, '3');
    await user.type(screen.getByLabelText(/课程简介/), '词法与语法分析');
    await user.click(screen.getByRole('button', { name: '创建课程' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        semester_id: 'sem_test_1',
        name: '编译原理',
        code: 'CS301',
        teacher: '测试教师',
        credit: 3,
        sort_order: 0,
        description: '词法与语法分析',
      }),
    );
    await waitFor(() => expect(onCancel).toHaveBeenCalled());
  });

  it('保存课程失败时在表单内显示错误且不退出', async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockRejectedValue({
      code: 'COURSE_NAME_EXISTS',
      message: '该学期下已存在同名课程。',
      status: 409,
    });
    const { onCancel } = renderCourseForm({ onSave });
    await user.type(screen.getByLabelText('课程名称'), '机器学习');
    await user.click(screen.getByRole('button', { name: '创建课程' }));
    expect(await screen.findByText('保存失败')).toBeInTheDocument();
    expect(screen.getByText(/COURSE_NAME_EXISTS/)).toBeInTheDocument();
    expect(onCancel).not.toHaveBeenCalled();
  });
});
