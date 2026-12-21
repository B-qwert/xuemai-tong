import { Progress } from 'antd';

import type { DocumentStatus, Task, TaskBrief } from '@/types/library';
import { docStatusLabel, taskStageLabel } from '@/utils/labels';

import { DocumentStatusBadge, TaskStatusBadge } from './StatusBadge';
import styles from './TaskProgress.module.css';

interface TaskProgressProps {
  task: Task | TaskBrief;
  /** 必须来自资料/版本接口的明确状态；不能由任务状态/进度推导。 */
  documentStatus?: DocumentStatus | null;
  mock?: boolean;
}

/**
 * 任务进度只展示后端返回的数值 progress；缺失时不绘制进度条，不伪造百分比。
 * 任务成功与资料可检索是两件事：仅 `documentStatus === 'ready'` 时才代表可检索。
 */
export function TaskProgress({
  task,
  documentStatus,
  mock = false,
}: TaskProgressProps): React.ReactElement {
  const stage = taskStageLabel(task.stage);
  const hasProgress =
    typeof task.progress === 'number' && Number.isFinite(task.progress) && task.progress >= 0;
  const percentStatus =
    task.status === 'failed' ? 'exception' : task.status === 'succeeded' ? 'success' : 'active';
  return (
    <div className={styles.wrap}>
      <div className={styles.row}>
        <span className={styles.caption}>
          {mock ? '模拟任务进度' : '后端处理进度'}（由任务接口返回）
        </span>
        {hasProgress ? (
          <strong aria-label={`任务进度 ${task.progress}%`}>{task.progress}%</strong>
        ) : (
          <span className={styles.caption}>后端未提供数值进度</span>
        )}
      </div>
      {hasProgress && (
        <Progress
          percent={Math.min(100, Math.max(0, task.progress))}
          status={percentStatus}
          showInfo={false}
          size="small"
          aria-label={`任务处理进度 ${task.progress}%`}
        />
      )}
      <div className={styles.metaRow}>
        <span>
          任务状态：
          <TaskStatusBadge status={task.status} />
        </span>
        <span>当前阶段：{stage}</span>
        {documentStatus && (
          <span>
            索引状态：
            <DocumentStatusBadge status={documentStatus} taskStatus={task.status} />
          </span>
        )}
      </div>
      {task.status === 'succeeded' && documentStatus && documentStatus !== 'ready' && (
        <p className={styles.indexNote} role="status">
          {documentStatus === 'failed'
            ? '处理任务已完成，但当前资料版本处理失败，尚不可检索。'
            : `处理任务已完成，但资料索引状态为“${docStatusLabel(documentStatus, task.status)}”，尚未可检索。`}
        </p>
      )}
    </div>
  );
}
