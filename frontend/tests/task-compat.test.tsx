/** TaskBrief/Task 区分、stage 别名/未知 stage、错误安全读取与任务成功≠可检索。 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { TaskProgress } from '@/components/common/TaskProgress';
import type { Task, TaskBrief } from '@/types/library';
import { taskStageLabel } from '@/utils/labels';
import { getTaskError, normalizeTask, normalizeTaskStage } from '@/utils/task';

const BRIEF: TaskBrief = {
  id: 'task_brief',
  status: 'running',
  stage: 'chunking' as TaskBrief['stage'],
  progress: 50,
};

const FULL: Task = {
  ...BRIEF,
  version_id: 'ver_1',
  document_id: null,
  task_type: 'ingest',
  attempt: 1,
  error_code: null,
  error_message: null,
  created_at: '2026-12-19T05:21:59Z',
};

describe('任务 stage 归一化与安全错误读取', () => {
  it('兼容 parse/parsing、chunk/chunking、embed/embedding 等现有别名', () => {
    expect(normalizeTaskStage('parse')).toBe('parse');
    expect(normalizeTaskStage('parsing')).toBe('parse');
    expect(normalizeTaskStage('chunking')).toBe('chunk');
    expect(normalizeTaskStage('embedding')).toBe('embed');
    expect(normalizeTaskStage('PERSIST')).toBe('persist');
    expect(normalizeTaskStage(null)).toBeNull();
    expect(normalizeTaskStage('')).toBeNull();
  });

  it('未知 stage 安全归一为 unknown，文案不崩溃也不猜测具体阶段', () => {
    expect(normalizeTaskStage('vector_upload')).toBe('unknown');
    expect(normalizeTaskStage(123)).toBe('unknown');
    expect(taskStageLabel('chunking')).toBe('划分段落');
    expect(taskStageLabel('vector_upload')).toBe('处理中');
    expect(taskStageLabel(null)).toBe('等待开始');
  });

  it('保留 TaskBrief 和完整 Task 的区别；document_id 可为 null', () => {
    const normalizedBrief = normalizeTask(BRIEF);
    expect(normalizedBrief).toEqual({ ...BRIEF, stage: 'chunk' });
    expect(normalizedBrief).not.toHaveProperty('task_type');
    expect(normalizedBrief).not.toHaveProperty('error_code');

    const normalizedFull = normalizeTask(FULL);
    expect(normalizedFull).toMatchObject({
      stage: 'chunk',
      task_type: 'ingest',
      document_id: null,
    });
  });

  it('TaskBrief 缺失错误字段时返回 null；运行时携带错误字段时可安全读取', () => {
    expect(getTaskError(BRIEF)).toEqual({ code: null, message: null });
    expect(
      getTaskError({ ...FULL, error_code: 'PARSE_FAILED', error_message: '后端解析失败' }),
    ).toEqual({
      code: 'PARSE_FAILED',
      message: '后端解析失败',
    });
    expect(
      getTaskError({
        ...BRIEF,
        error_code: 'TASK_FAILED',
        error_message: '终态 TaskBrief 也携带原因',
      } as TaskBrief),
    ).toEqual({ code: 'TASK_FAILED', message: '终态 TaskBrief 也携带原因' });
  });
});

describe('TaskProgress 的准确状态展示', () => {
  const succeeded: TaskBrief = {
    id: 'task_succeeded',
    status: 'succeeded',
    stage: 'persist',
    progress: 100,
  };

  it('任务 succeeded 但资料仍为 embedding 时明确提示资料还在处理', () => {
    render(<TaskProgress task={succeeded} documentStatus="embedding" />);
    expect(screen.getByText('资料还在处理：正在整理内容')).toBeInTheDocument();
    expect(screen.getAllByText('正在整理内容').length).toBeGreaterThan(0);
    expect(screen.queryByText(/已就绪/)).not.toBeInTheDocument();
  });

  it('只有资料状态明确 ready 时才显示已就绪，不出现任务完成但未就绪提示', () => {
    render(<TaskProgress task={succeeded} documentStatus="ready" />);
    expect(screen.getByText('已就绪')).toBeInTheDocument();
    expect(screen.queryByText(/尚未可检索/)).not.toBeInTheDocument();
    expect(screen.queryByText(/资料还在处理/)).not.toBeInTheDocument();
  });

  it('未知 stage 显示安全通用文案，缺失数值进度时不伪造百分比', () => {
    render(
      <TaskProgress
        task={
          {
            id: 'task_no_progress',
            status: 'running',
            stage: 'unknown',
            progress: undefined,
          } as unknown as TaskBrief
        }
      />,
    );
    expect(screen.getByText('正在：处理中')).toBeInTheDocument();
    expect(screen.getByText('正在整理…')).toBeInTheDocument();
    expect(screen.queryByLabelText(/任务处理进度/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/任务进度 .*%/)).not.toBeInTheDocument();
  });
});
