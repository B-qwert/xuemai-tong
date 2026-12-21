import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Input, Modal, Progress, Select, Upload } from 'antd';
import { CheckCircle2, FileText, RefreshCw, Trash2, UploadCloud } from 'lucide-react';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import {
  getDocumentVersionStatus,
  reindexDocument,
  uploadDocument,
  uploadDocumentVersion,
} from '@/api/documents';
import { getTask } from '@/api/tasks';
import { TaskProgress } from '@/components/common/TaskProgress';
import { TASK_POLL_INTERVAL } from '@/config';
import type { DocType, DocumentStatus, Task, TaskBrief, UploadResponse } from '@/types/library';
import { DOC_STATUS_LABEL, DOC_TYPE_LABEL } from '@/utils/labels';
import { formatFileSize } from '@/utils/format';
import { getTaskError } from '@/utils/task';
import {
  UPLOAD_ACCEPT,
  duplicateUploadNotice,
  normalizeTitleFromFile,
  validateUploadFile,
} from '@/utils/upload';

import classes from './UploadModal.module.css';

interface UploadModalProps {
  open: boolean;
  /** `version` 仅用于 POST /documents/{id}/versions；默认是新建资料上传。 */
  uploadMode?: 'document' | 'version';
  courseId: string | null;
  courseName?: string;
  documentId?: string;
  documentTitle?: string;
  maxUploadMb: number;
  onCancel: () => void;
  onCompleted: () => Promise<void> | void;
  onOpenExisting: (documentId: string) => void;
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject({ code: 'ABORTED', message: '已取消。' } satisfies ApiError);
      return;
    }
    const onAbort = (): void => {
      clearTimeout(timer);
      reject({ code: 'ABORTED', message: '已取消。' } satisfies ApiError);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

export function UploadModal({
  open,
  uploadMode = 'document',
  courseId,
  courseName,
  documentId,
  documentTitle,
  maxUploadMb,
  onCancel,
  onCompleted,
  onOpenExisting,
}: UploadModalProps): React.ReactElement {
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [titleError, setTitleError] = useState<string | null>(null);
  const [docType, setDocType] = useState<DocType>('other');
  const [description, setDescription] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploaded, setUploaded] = useState(false);
  const [uploadedResponse, setUploadedResponse] = useState<UploadResponse | null>(null);
  const [uploadError, setUploadError] = useState<ApiError | null>(null);
  const [task, setTask] = useState<Task | TaskBrief | null>(null);
  const [taskError, setTaskError] = useState<ApiError | null>(null);
  const [polling, setPolling] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [indexStatus, setIndexStatus] = useState<DocumentStatus | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const mockMode = getApiMode() === 'mock';
  const isVersion = uploadMode === 'version';
  const targetId = isVersion ? (documentId ?? null) : courseId;

  const abortActive = (): void => {
    controllerRef.current?.abort();
    controllerRef.current = null;
  };

  const clearForm = (): void => {
    setFile(null);
    setFileError(null);
    setTitle('');
    setTitleError(null);
    setDocType('other');
    setDescription('');
  };

  const clearProgress = (): void => {
    setUploadProgress(null);
    setUploaded(false);
    setUploadedResponse(null);
    setUploadError(null);
    setTask(null);
    setTaskError(null);
    setPolling(false);
    setRetrying(false);
    setIndexStatus(null);
  };

  useEffect(() => {
    abortActive();
    clearForm();
    clearProgress();
    setUploading(false);
    if (!open) return;
    return () => {
      abortActive();
    };
  }, [open, courseId, documentId, uploadMode]);

  const chooseFile = (candidate: File): void => {
    const error = validateUploadFile(candidate, maxUploadMb);
    clearProgress();
    setUploadError(null);
    if (error) {
      setFile(null);
      setFileError(error);
      return;
    }
    setFileError(null);
    setFile(candidate);
    setTitleError(null);
    if (!isVersion) {
      setTitle((current) => (current.trim() ? current : normalizeTitleFromFile(candidate.name)));
    }
  };

  const removeFile = (): void => {
    if (uploading) return;
    setFile(null);
    setFileError(null);
  };

  const refreshIndexStatus = async (
    targetDocumentId: string,
    versionId: string,
    signal: AbortSignal,
  ): Promise<void> => {
    try {
      const status = await getDocumentVersionStatus(targetDocumentId, versionId, signal);
      if (!signal.aborted) setIndexStatus(status);
    } catch (error) {
      if (!signal.aborted && !isAbortedError(error)) setIndexStatus(null);
    }
  };

  const pollTask = async (
    taskId: string,
    controller: AbortController,
    targetDocumentId: string,
    versionId: string,
    knownTask?: Task | TaskBrief,
  ): Promise<void> => {
    const signal = controller.signal;
    setPolling(true);
    setTaskError(null);
    if (knownTask) setTask(knownTask);
    try {
      for (let attempt = 0; attempt < 150; attempt += 1) {
        await wait(TASK_POLL_INTERVAL, signal);
        if (signal.aborted) return;
        const next = await getTask(taskId, signal);
        if (signal.aborted) return;
        setTask(next);
        if (next.status === 'succeeded' || next.status === 'failed' || next.status === 'canceled') {
          setPolling(false);
          // 成功、失败或取消都可能改变资料索引状态，刷新列表但不伪造成功。
          await onCompleted();
          await refreshIndexStatus(targetDocumentId, versionId, signal);
          return;
        }
      }
      if (!signal.aborted) {
        setPolling(false);
        setTaskError({
          code: 'POLL_TIMEOUT',
          message: '任务在 5 分钟内仍未完成，请稍后在资料详情中查看最新状态。',
        });
      }
    } catch (error) {
      if (signal.aborted || isAbortedError(error)) return;
      setPolling(false);
      setTaskError(toApiError(error));
    }
  };

  const startUpload = async (): Promise<void> => {
    if (uploading || uploaded) return;
    const trimmedTitle = title.trim();
    if (!targetId) {
      setUploadError({
        code: isVersion ? 'DOCUMENT_REQUIRED' : 'COURSE_REQUIRED',
        message: isVersion ? '请先打开一份资料再上传新版本。' : '请先在左侧选择或创建一门课程。',
      });
      return;
    }
    if (!file) {
      setFileError('请先选择要上传的文件。');
      return;
    }
    const error = validateUploadFile(file, maxUploadMb);
    if (error) {
      setFileError(error);
      return;
    }
    if (!isVersion) {
      if (!trimmedTitle) {
        setTitleError('请输入资料标题。');
        return;
      }
      if (trimmedTitle.length > 200) {
        setTitleError('资料标题不超过 200 个字符。');
        return;
      }
    }
    setTitleError(null);
    abortActive();
    const controller = new AbortController();
    controllerRef.current = controller;
    setUploading(true);
    setUploadProgress(null);
    setUploaded(false);
    setUploadedResponse(null);
    setUploadError(null);
    setTask(null);
    setTaskError(null);
    setPolling(false);
    setIndexStatus(null);
    try {
      const onProgress = (percent: number): void => {
        if (!controller.signal.aborted) setUploadProgress(percent);
      };
      const response = isVersion
        ? await uploadDocumentVersion(targetId, file, onProgress, controller.signal)
        : await uploadDocument(
            file,
            {
              courseId: targetId,
              title: trimmedTitle,
              doc_type: docType,
              description: description.trim() || undefined,
            },
            onProgress,
            controller.signal,
          );
      if (controller.signal.aborted) return;
      setUploading(false);
      setUploaded(true);
      setUploadProgress(100);
      setUploadedResponse(response);
      setIndexStatus(response.version.status ?? null);
      await onCompleted();
      if (response.duplicate) {
        return;
      }
      if (response.task) {
        setTask(response.task);
        await pollTask(
          response.task.id,
          controller,
          response.document.id,
          response.version.id,
          response.task,
        );
      } else {
        await onCompleted();
      }
    } catch (uploadFailure) {
      if (controller.signal.aborted || isAbortedError(uploadFailure)) return;
      setUploading(false);
      setUploadError(toApiError(uploadFailure));
    }
  };

  const retryFailedTask = async (): Promise<void> => {
    if (retrying || polling || uploading) return;
    const response = uploadedResponse;
    if (!response) return;
    if (taskError && (!task || task.status !== 'failed')) {
      // 任务查询失败：继续查询同一个任务，不创建重复任务。
      abortActive();
      const controller = new AbortController();
      controllerRef.current = controller;
      await pollTask(
        task?.id ?? response.task?.id ?? '',
        controller,
        response.document.id,
        response.version.id,
        task ?? response.task ?? undefined,
      );
      return;
    }
    setRetrying(true);
    setTaskError(null);
    try {
      const next = await reindexDocument(response.document.id, response.version.id);
      abortActive();
      const controller = new AbortController();
      controllerRef.current = controller;
      setTask({ ...next.task });
      await pollTask(
        next.task.id,
        controller,
        response.document.id,
        response.version.id,
        next.task,
      );
    } catch (error) {
      if (!isAbortedError(error)) setTaskError(toApiError(error));
    } finally {
      setRetrying(false);
    }
  };

  const handleClose = (): void => {
    abortActive();
    onCancel();
  };

  const handleContinue = (): void => {
    abortActive();
    clearForm();
    clearProgress();
    setUploading(false);
  };

  const duplicate = uploadedResponse?.duplicate === true;
  const taskFailed = task?.status === 'failed';
  const taskSucceeded = task?.status === 'succeeded';
  const taskCanceled = task?.status === 'canceled';
  const taskFailure = task ? getTaskError(task) : null;
  const busy = uploading || polling || retrying;
  const processing =
    uploaded && !duplicate && task !== null && !taskSucceeded && !taskFailed && !taskCanceled;
  const duplicateNotice = duplicateUploadNotice(mockMode);
  const taskSuccessType =
    indexStatus === 'ready' ? 'success' : indexStatus === 'failed' ? 'error' : 'warning';
  const taskSuccessMessage =
    indexStatus === 'ready'
      ? mockMode
        ? '模拟处理完成：索引状态为可检索'
        : '处理完成：索引状态为可检索'
      : indexStatus === 'failed'
        ? '处理任务已完成，但资料索引失败'
        : indexStatus === null
          ? '处理任务已完成，但尚未确认资料索引状态'
          : '处理任务已完成，但资料尚未就绪';
  const taskSuccessDescription =
    indexStatus === 'ready'
      ? mockMode
        ? 'Mock 模式仅在浏览器内存中推进状态，没有真正解析或索引文件。'
        : '后端资料当前版本已明确为可检索，可在资料详情或当前课程中查看。'
      : indexStatus === 'failed'
        ? '任务状态为 succeeded，但当前版本索引状态为 failed，不能视为可检索。'
        : indexStatus === null
          ? '任务成功不等于资料可检索；尚未确认当前版本的索引状态，请刷新资料详情确认。'
          : `任务状态为 succeeded，但当前版本索引状态为“${DOC_STATUS_LABEL[indexStatus]}”，尚未可检索；任务成功不等于已建立检索索引。`;

  return (
    <Modal
      open={open}
      title={isVersion ? '上传新版本' : '上传学习资料'}
      onCancel={handleClose}
      footer={null}
      width={640}
      maskClosable={!busy}
      closable={!busy}
    >
      <div className={classes.body}>
        <p className={classes.target}>
          {isVersion ? (
            <>
              为新版本选择文件：
              <strong>《{documentTitle || documentId || '当前资料'}》</strong>
              （新版本由后端纳入版本列表，处理完成前不代表可检索）
            </>
          ) : courseName ? (
            <>
              将上传到课程：<strong>{courseName}</strong>
            </>
          ) : (
            '尚未选择课程，请先在资料管理页选择或创建一门课程。'
          )}
        </p>

        <div
          className={classes.dropZone}
          role="group"
          aria-label={isVersion ? '选择要上传的新版本文件' : '选择要上传的资料文件'}
        >
          <Upload.Dragger
            accept={UPLOAD_ACCEPT}
            multiple={false}
            maxCount={1}
            fileList={[]}
            showUploadList={false}
            disabled={busy || uploaded}
            beforeUpload={(candidate) => {
              chooseFile(candidate);
              return Upload.LIST_IGNORE;
            }}
          >
            <span className={classes.dropIcon} aria-hidden="true">
              <UploadCloud size={26} />
            </span>
            <p className={classes.dropTitle}>点击选择文件，或将文件拖拽到此处</p>
            <p className={classes.dropHint}>
              支持 PDF、DOCX、Markdown（.md）、TXT；单个文件不超过 {maxUploadMb} MB。
            </p>
          </Upload.Dragger>
          <p className={classes.privacyHint}>
            请先确认资料为自制或已脱敏，不包含他人隐私或受保密协议约束的内容。前端校验仅用于体验提示，最终以后端校验为准。
          </p>
          {fileError && (
            <Alert
              className={classes.alert}
              type="error"
              showIcon
              message="文件不符合要求"
              description={fileError}
            />
          )}
          {file && (
            <div className={classes.fileRow}>
              <FileText size={18} aria-hidden="true" />
              <div className={classes.fileText}>
                <strong>{file.name}</strong>
                <small>{formatFileSize(file.size)}</small>
              </div>
              <Button
                type="text"
                size="small"
                icon={<Trash2 size={14} aria-hidden="true" />}
                onClick={removeFile}
                disabled={busy || uploaded}
                aria-label="移除已选文件"
              >
                移除
              </Button>
            </div>
          )}
        </div>

        {!isVersion && (
          <>
            <div className={classes.fieldsGrid}>
              <div className={classes.field}>
                <label htmlFor="upload-title">资料标题</label>
                <Input
                  id="upload-title"
                  value={title}
                  onChange={(event) => {
                    setTitle(event.target.value);
                    if (titleError) setTitleError(null);
                  }}
                  maxLength={200}
                  showCount
                  status={titleError ? 'error' : undefined}
                  disabled={busy || uploaded}
                  placeholder="例如：数据结构课件"
                />
                {titleError && (
                  <span className={classes.fieldError} role="alert">
                    {titleError}
                  </span>
                )}
              </div>
              <div className={classes.field}>
                <label htmlFor="upload-doc-type">资料类型</label>
                <Select<DocType>
                  id="upload-doc-type"
                  aria-label="资料类型"
                  value={docType}
                  onChange={setDocType}
                  disabled={busy || uploaded}
                  options={(Object.keys(DOC_TYPE_LABEL) as DocType[]).map((value) => ({
                    value,
                    label: DOC_TYPE_LABEL[value],
                  }))}
                  style={{ width: '100%' }}
                />
              </div>
            </div>

            <div className={classes.field}>
              <label htmlFor="upload-description">资料说明（可选）</label>
              <Input.TextArea
                id="upload-description"
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                maxLength={1000}
                showCount
                rows={2}
                disabled={busy || uploaded}
                placeholder="记录这份资料的章节、用途或版本信息"
              />
            </div>
          </>
        )}

        {!uploaded && !uploadError && (
          <div className={classes.uploadArea} aria-live="polite">
            {uploading &&
              (uploadProgress !== null ? (
                <>
                  <div className={classes.progressLabel}>
                    <span>上传进度（浏览器实际发送字节）</span>
                    <strong>{uploadProgress}%</strong>
                  </div>
                  <Progress percent={uploadProgress} showInfo={false} status="active" />
                </>
              ) : (
                <div className={classes.waitingText} role="status">
                  正在上传文件，尚未收到可用的字节进度…
                </div>
              ))}
          </div>
        )}

        {uploadError && (
          <Alert
            className={classes.alert}
            type="error"
            showIcon
            message={isVersion ? '上传失败，新版本未创建' : '上传失败，资料未创建'}
            description={
              <>
                <code>{uploadError.code}</code> · {uploadError.message}
              </>
            }
          />
        )}

        {uploaded && uploadedResponse && (
          <div className={classes.resultArea} aria-live="polite">
            {duplicate ? (
              <Alert
                type="info"
                showIcon
                message={duplicateNotice.title}
                description={
                  <>
                    {duplicateNotice.detail} 资料《{uploadedResponse.document.title}》。
                    {uploadedResponse.message ? ` 后端说明：${uploadedResponse.message}` : ''}
                  </>
                }
              />
            ) : (
              <Alert
                type="success"
                showIcon
                icon={<CheckCircle2 size={18} aria-hidden="true" />}
                message={
                  isVersion
                    ? '上传完成：新版本已创建，开始后端处理'
                    : '上传完成：资料已创建，开始后端处理'
                }
                description="“上传进度”已完成。下面的进度来自任务接口，表示解析、切分、向量化与写入索引的处理状态；索引就绪前不代表可以检索。"
              />
            )}

            {uploadedResponse.task && !duplicate && task && (
              <div className={classes.taskArea}>
                <TaskProgress task={task} documentStatus={indexStatus} mock={mockMode} />
                {taskFailed && (
                  <Alert
                    type="error"
                    showIcon
                    message="后端处理失败"
                    description={
                      <>
                        {taskFailure?.code ? <code>{taskFailure.code}</code> : null}
                        {taskFailure?.code ? ' · ' : ''}
                        {taskFailure?.message || '处理任务失败，未说明原因。'}
                      </>
                    }
                  />
                )}
                {taskCanceled && (
                  <Alert
                    type="warning"
                    showIcon
                    message="处理任务已取消"
                    description="资料尚未完成索引，可稍后重新索引。"
                  />
                )}
                {taskFailed && (
                  <Button
                    type="primary"
                    icon={<RefreshCw size={14} aria-hidden="true" />}
                    loading={retrying || polling}
                    onClick={() => void retryFailedTask()}
                  >
                    重新索引（重试）
                  </Button>
                )}
              </div>
            )}

            {taskError && (
              <Alert
                type="error"
                showIcon
                message="无法获取处理任务状态"
                description={
                  <>
                    <code>{taskError.code}</code> · {taskError.message}
                  </>
                }
                action={
                  <Button
                    size="small"
                    icon={<RefreshCw size={13} aria-hidden="true" />}
                    loading={retrying || polling}
                    onClick={() => void retryFailedTask()}
                  >
                    重试查询
                  </Button>
                }
              />
            )}

            {taskSucceeded && (
              <Alert
                type={taskSuccessType}
                showIcon
                message={taskSuccessMessage}
                description={taskSuccessDescription}
              />
            )}
          </div>
        )}

        <div className={classes.actions}>
          {uploadedResponse?.duplicate ? (
            <>
              <Button onClick={handleClose}>关闭</Button>
              <Button type="primary" onClick={() => onOpenExisting(uploadedResponse.document.id)}>
                查看已有资料
              </Button>
            </>
          ) : taskSucceeded ? (
            <>
              <Button onClick={handleContinue}>继续上传</Button>
              <Button type="primary" onClick={handleClose}>
                完成
              </Button>
            </>
          ) : (
            <>
              <Button onClick={handleClose}>{busy ? '关闭' : '取消'}</Button>
              {!uploaded && (
                <Button
                  type="primary"
                  icon={<UploadCloud size={15} aria-hidden="true" />}
                  loading={uploading}
                  disabled={!targetId || !file || busy}
                  onClick={() => void startUpload()}
                >
                  开始上传
                </Button>
              )}
              {processing && (
                <span className={classes.processingHint} role="status">
                  正在等待后端处理中…
                </span>
              )}
            </>
          )}
        </div>
      </div>
    </Modal>
  );
}
