/** 资料详情：版本（只读）、文本块、引用记录、处理任务与源文件预览入口。 */

import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Drawer,
  Pagination,
  Popconfirm,
  Result,
  Segmented,
  Tag,
  Tabs,
  message,
} from 'antd';
import {
  ArrowLeft,
  BookOpen,
  ExternalLink,
  FileText,
  GitBranch,
  Info,
  Layers3,
  Pencil,
  RefreshCw,
  Trash2,
  Upload,
} from 'lucide-react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import {
  deleteDocument,
  getDocument,
  listAllDocumentVersions,
  listDocumentChunks,
  listDocumentCitations,
  listDocumentTasks,
  reindexDocument,
  updateDocument,
  versionFileUrl,
} from '@/api/documents';
import { fetchSettings } from '@/api/system';
import { UploadModal } from '@/components/library/UploadModal';
import { DocumentEditModal } from '@/components/library/DocumentEditModal';
import { StudySiteActions } from '@/components/library/StudySiteActions';
import { DocumentStatusBadge, TaskStatusBadge } from '@/components/common/StatusBadge';
import { TaskProgress } from '@/components/common/TaskProgress';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { useTaskPolling } from '@/hooks/useTaskPolling';
import type { Paginated } from '@/types/api';
import type {
  Chunk,
  DocumentCitationItem,
  DocumentDetail,
  DocumentUpdate,
  DocumentVersionSummary,
  Task,
} from '@/types/library';
import { isCitationsEndpointUnavailable } from '@/utils/errors';
import { formatDateTime, formatFileSize } from '@/utils/format';
import { DOC_TYPE_LABEL, TASK_TYPE_LABEL, isProcessingStatus } from '@/utils/labels';
import { getTaskError } from '@/utils/task';
import { mergeDocumentVersions } from '@/utils/version';

import shared from '@/styles/shared.module.css';
import styles from './DocumentDetailPage.module.css';

const PdfViewer = lazy(async () => {
  const module = await import('@/components/citations/PdfViewer');
  return { default: module.PdfViewer };
});

const CHUNK_PAGE_SIZE = 20;

export function DocumentDetailPage(): React.ReactElement {
  const { documentId } = useParams<{ documentId: string }>();
  const navigate = useNavigate();
  const mode = getApiMode();
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [citations, setCitations] = useState<DocumentCitationItem[] | null>(null);
  const [citationsLoading, setCitationsLoading] = useState(false);
  const [citationsError, setCitationsError] = useState<ApiError | null>(null);
  const [citationsReloadKey, setCitationsReloadKey] = useState(0);
  const [versions, setVersions] = useState<DocumentVersionSummary[] | null>(null);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionsError, setVersionsError] = useState<ApiError | null>(null);
  const [versionsReloadKey, setVersionsReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const [chunkPage, setChunkPage] = useState(1);
  const [chunkType, setChunkType] = useState<'child' | 'parent'>('child');
  const [focusedParentId, setFocusedParentId] = useState<string | null>(null);
  const [chunks, setChunks] = useState<Paginated<Chunk> | null>(null);
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunksError, setChunksError] = useState<ApiError | null>(null);
  const [activeTab, setActiveTab] = useState('chunks');
  const [reindexing, setReindexing] = useState(false);
  const [watchedTaskId, setWatchedTaskId] = useState<string | null>(null);
  const [pollError, setPollError] = useState<ApiError | null>(null);
  const [pollRetryToken, setPollRetryToken] = useState(0);
  const [previewVersion, setPreviewVersion] = useState<DocumentVersionSummary | null>(null);
  const [maxUploadMb, setMaxUploadMb] = useState(50);
  const [editOpen, setEditOpen] = useState(false);
  const [versionUploadOpen, setVersionUploadOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);

  useEffect(() => {
    setDoc(null);
    setTasks([]);
    setCitations(null);
    setCitationsError(null);
    setVersions(null);
    setVersionsError(null);
    setChunks(null);
    setChunkPage(1);
    setChunkType('child');
    setFocusedParentId(null);
    setActiveTab('chunks');
    setLoadError(null);
    setChunksError(null);
    setPollError(null);
    setWatchedTaskId(null);
    setPreviewVersion(null);
    setEditOpen(false);
    setVersionUploadOpen(false);
    setActionError(null);
  }, [documentId]);

  const loadDetail = useCallback(async (id: string, signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    try {
      const [detail, taskPage] = await Promise.all([
        getDocument(id, signal),
        listDocumentTasks(id, { page_size: 50 }, signal),
      ]);
      if (signal?.aborted) return;
      setDoc(detail);
      setTasks(taskPage.items);
      setLoadError(null);
    } catch (error) {
      if (signal?.aborted || isAbortedError(error)) return;
      setLoadError(toApiError(error));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  // 引用列表独立加载：成功前保持 null（不是真实的 0 条），失败只影响引用页签。
  useEffect(() => {
    if (!documentId) return;
    const controller = new AbortController();
    const loadCitations = async (): Promise<void> => {
      setCitationsLoading(true);
      setCitationsError(null);
      try {
        const page = await listDocumentCitations(documentId, { page_size: 100 }, controller.signal);
        if (controller.signal.aborted) return;
        setCitations(page.items);
      } catch (error) {
        if (controller.signal.aborted || isAbortedError(error)) return;
        setCitations(null);
        setCitationsError(toApiError(error));
      } finally {
        if (!controller.signal.aborted) setCitationsLoading(false);
      }
    };
    void loadCitations();
    return () => controller.abort();
  }, [documentId, citationsReloadKey]);

  // 版本列表独立分页加载并与详情中的 versions 合并；失败不阻塞详情主体。
  useEffect(() => {
    if (!documentId) return;
    const controller = new AbortController();
    const loadVersions = async (): Promise<void> => {
      setVersionsLoading(true);
      setVersionsError(null);
      try {
        const all = await listAllDocumentVersions(documentId, {
          pageSize: 100,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setVersions(all);
      } catch (error) {
        if (controller.signal.aborted || isAbortedError(error)) return;
        setVersions(null);
        setVersionsError(toApiError(error));
      } finally {
        if (!controller.signal.aborted) setVersionsLoading(false);
      }
    };
    void loadVersions();
    return () => controller.abort();
  }, [documentId, versionsReloadKey, reloadTick]);

  useEffect(() => {
    const controller = new AbortController();
    const loadSettings = async (): Promise<void> => {
      try {
        const settings = await fetchSettings(controller.signal);
        if (!controller.signal.aborted) {
          setMaxUploadMb(settings.limits?.max_upload_mb ?? 50);
        }
      } catch {
        // 设置读取失败使用默认 50 MB；最终仍以后端上传校验为准。
      }
    };
    void loadSettings();
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!documentId) return;
    const controller = new AbortController();
    void loadDetail(documentId, controller.signal);
    return () => controller.abort();
  }, [documentId, loadDetail, reloadTick]);

  useEffect(() => {
    if (!documentId) return;
    const controller = new AbortController();
    const load = async (): Promise<void> => {
      setChunksLoading(true);
      setChunksError(null);
      try {
        const page = await listDocumentChunks(
          documentId,
          { chunk_type: chunkType, page: chunkPage, page_size: CHUNK_PAGE_SIZE },
          controller.signal,
        );
        if (!controller.signal.aborted) setChunks(page);
      } catch (error) {
        if (controller.signal.aborted || isAbortedError(error)) return;
        setChunksError(toApiError(error));
      } finally {
        if (!controller.signal.aborted) setChunksLoading(false);
      }
    };
    void load();
    return () => controller.abort();
  }, [documentId, chunkPage, chunkType, reloadTick]);

  const activeTask = useMemo(
    () => tasks.find((task) => task.status === 'queued' || task.status === 'running') ?? null,
    [tasks],
  );
  const pollingTaskId = watchedTaskId ?? activeTask?.id ?? null;
  useTaskPolling(pollingTaskId, {
    retryToken: pollRetryToken,
    onSettled: (task) => {
      setPollError(null);
      setWatchedTaskId((current) => (current === task.id ? null : current));
      setReloadTick((value) => value + 1);
    },
    onError: (error) => setPollError(error),
  });

  const pollingStatus =
    doc?.current_version?.status ??
    (doc?.current_version_id
      ? versions?.find((version) => version.id === doc.current_version_id)?.status
      : undefined);
  const processingWithoutTask =
    Boolean(doc) &&
    isProcessingStatus(pollingStatus, doc?.current_version?.current_task_status) &&
    !activeTask &&
    !pollingTaskId;
  useEffect(() => {
    if (!processingWithoutTask) return;
    const timer = window.setInterval(() => setReloadTick((value) => value + 1), 5_000);
    return () => window.clearInterval(timer);
  }, [processingWithoutTask]);

  // 当任务进入终态并刷新详情后，如果文档仍为非 ready 且无活动任务，继续进入 5 秒刷新。
  const handleReindex = async (): Promise<void> => {
    if (!documentId || reindexing) return;
    setReindexing(true);
    setPollError(null);
    try {
      const result = await reindexDocument(
        documentId,
        doc?.current_version?.id ?? doc?.current_version_id ?? undefined,
      );
      setWatchedTaskId(result.task.id);
    message.success('已开始重新整理资料');
      setReloadTick((value) => value + 1);
    } catch (error) {
    message.error(`重新整理失败：${toApiError(error).message}`);
    } finally {
      setReindexing(false);
    }
  };

  const isNotFound =
    loadError?.status === 404 ||
    loadError?.code === 'DOCUMENT_NOT_FOUND' ||
    (loadError?.code === 'UNKNOWN' && loadError.message.includes('不存在'));

  if (isNotFound) {
    return (
      <Result
        status="404"
        title="资料不存在或已删除"
        subTitle="该资料可能已被删除，或链接中的资料 ID 不存在。"
        extra={
          <Button type="primary" onClick={() => navigate('/library')}>
                    返回资料库
          </Button>
        }
      />
    );
  }

  if (loading && !doc) {
    return (
      <div className={shared.page}>
        <LoadingState label="正在加载资料详情" rows={7} />
      </div>
    );
  }

  if (loadError && !doc) {
    return (
      <div className={shared.page}>
        <ErrorState
          error={loadError}
          title="资料详情加载失败"
          onRetry={() => setReloadTick((value) => value + 1)}
        />
      </div>
    );
  }

  if (!doc) {
    return (
      <div className={shared.page}>
        <EmptyState title="未找到资料详情" compact />
      </div>
    );
  }

  const currentVersionId = doc.current_version_id ?? doc.current_version?.id ?? null;
  const current =
    (currentVersionId ? versions?.find((version) => version.id === currentVersionId) : undefined) ??
    doc.current_version ??
    null;
  const currentStatus = current?.status;
  const versionList = mergeDocumentVersions(versions ?? [], doc.versions ?? []);

  const handleSaveDocument = async (payload: DocumentUpdate): Promise<void> => {
    if (!doc) return;
    await updateDocument(doc.id, payload);
    message.success(mode === 'mock' ? 'Mock 模拟：资料信息已更新' : '资料信息已更新');
    setReloadTick((value) => value + 1);
  };

  const handleDeleteDocument = async (): Promise<void> => {
    if (!doc || deleting) return;
    setDeleting(true);
    setActionError(null);
    try {
      // 默认软删除，明确不发送 hard=true，不执行永久删除。
      await deleteDocument(doc.id);
      message.success(mode === 'mock' ? 'Mock 模拟：资料已软删除' : '资料已删除（软删除）');
      navigate('/library', { replace: true });
    } catch (error) {
      const apiError = toApiError(error);
      setActionError(apiError);
      message.error(`删除失败：${apiError.message}`);
    } finally {
      setDeleting(false);
    }
  };

  const refreshAfterVersionChange = async (): Promise<void> => {
    setReloadTick((value) => value + 1);
    setVersionsReloadKey((value) => value + 1);
  };

  const chunksTab = (
    <div className={styles.tabBody}>
      <div className={styles.tabIntro}>
        <span>
          这份资料共 <strong>{chunks?.total ?? current?.chunk_count ?? '—'}</strong> 个内容片段，提问时会在这些片段里查找依据。
        </span>
      </div>
      <details className={styles.chunkMore}>
        <summary>查看方式</summary>
        <div className={styles.chunkToolbar}>
          <Segmented<'child' | 'parent'>
            value={chunkType}
            onChange={(value) => {
              setChunkType(value);
              setChunkPage(1);
              setFocusedParentId(null);
            }}
            options={[
              { label: '内容片段', value: 'child' },
              { label: '完整段落', value: 'parent' },
            ]}
            aria-label="查看方式"
          />
        </div>
      </details>
      {focusedParentId &&
        chunkType === 'parent' &&
        chunks &&
        chunks.items.length > 0 &&
        !chunks.items.some((chunk) => chunk.id === focusedParentId) && (
          <Alert
            type="info"
            showIcon
            message="完整段落不在当前页"
            description="可以翻到其他页继续查看。"
          />
        )}
      {chunksLoading && !chunks ? (
        <LoadingState label="正在加载内容片段" rows={5} />
      ) : chunksError ? (
        <ErrorState
          error={chunksError}
          title="内容片段加载失败"
          onRetry={() => setReloadTick((value) => value + 1)}
        />
      ) : !chunks || chunks.items.length === 0 ? (
        <EmptyState
          title={chunkType === 'parent' ? '暂无完整段落' : '暂无内容片段'}
          description={
            doc.study_site && !current
              ? '这是导入的学习网页资料记录，只承载学习网页，没有可检索的原文片段。'
              : currentStatus === 'ready'
              ? '这份资料的当前版本没有可展示的内容片段。'
              : '资料还在整理中，完成后再来查看。'
          }
          compact
        />
      ) : (
        <>
          <div className={styles.chunkList}>
            {chunks.items.map((chunk) => {
              const pageLabel =
                chunk.page_start != null
                  ? chunk.page_end != null && chunk.page_end !== chunk.page_start
                    ? `第 ${chunk.page_start}–${chunk.page_end} 页`
                    : `第 ${chunk.page_start} 页`
                  : null;
              return (
                <article
                  key={chunk.id}
                  className={`${styles.chunkCard} ${
                    chunk.id === focusedParentId ? styles.chunkCardFocused : ''
                  }`}
                >
                  <div className={styles.chunkHead}>
                    <span className={styles.chunkIndex}>内容片段 #{chunk.chunk_index}</span>
                    {pageLabel && <span>{pageLabel}</span>}
                    {chunk.section_path && <span>章节：{chunk.section_path}</span>}
                  </div>
                  <p className={styles.chunkContent}>{chunk.content}</p>
                </article>
              );
            })}
          </div>
          {chunks.total_pages > 1 && (
            <div className={styles.paginationRow}>
              <Pagination
                size="small"
                current={chunks.page}
                total={chunks.total}
                pageSize={chunks.page_size || CHUNK_PAGE_SIZE}
                showSizeChanger={false}
                onChange={(page) => setChunkPage(page)}
                showTotal={(total) => `共 ${total} 个内容片段`}
              />
            </div>
          )}
        </>
      )}
    </div>
  );

  const versionsTab = (
    <div className={styles.tabBody}>
      <div className={styles.tabIntro}>
        <span>
          版本记录来自独立版本分页接口，并与详情响应中的 versions
          合并去重；只读展示，不提供回滚或版本对比。页头“上传新版本”使用 POST /documents/{'{id}'}
          /versions。
        </span>
      </div>
      {versionsError && versionList.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message="版本列表刷新失败，当前显示详情响应中的版本"
          description={`${versionsError.code} · ${versionsError.message}`}
          action={
            <Button size="small" onClick={() => setVersionsReloadKey((value) => value + 1)}>
              重试
            </Button>
          }
        />
      )}
      {versionsLoading && versionList.length > 0 && (
        <p className={shared.muted}>正在刷新版本列表…</p>
      )}
      {versionsLoading && versionList.length === 0 ? (
        <LoadingState label="正在加载版本列表" rows={4} />
      ) : versionsError && versionList.length === 0 ? (
        <ErrorState
          error={versionsError}
          title="版本列表加载失败"
          onRetry={() => setVersionsReloadKey((value) => value + 1)}
        />
      ) : versionList.length === 0 ? (
        <EmptyState title="暂无版本记录" compact />
      ) : (
        <div className={styles.versionList}>
          {versionList.map((version) => {
            const isCurrent = currentVersionId !== null && version.id === currentVersionId;
            const isPdf = version.file_ext === 'pdf';
            return (
              <article key={version.id} className={styles.versionCard}>
                <div className={styles.versionHead}>
                  <div className={styles.versionTitle}>
                    <strong>v{version.version_no}</strong>
                    {isCurrent && <Tag color="blue">当前版本</Tag>}
                    <DocumentStatusBadge
                      status={version.status}
                      taskStatus={version.current_task_status}
                    />
                  </div>
                  <div className={styles.versionActions}>
                    {mode === 'real' ? (
                      <>
                        {isPdf && (
                          <Button size="small" onClick={() => setPreviewVersion(version)}>
                            PDF 预览
                          </Button>
                        )}
                        <Button
                          size="small"
                          icon={<ExternalLink size={13} aria-hidden="true" />}
                          href={versionFileUrl(doc.id, version.id)}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          打开原文件
                        </Button>
                      </>
                    ) : isPdf ? (
                      <Button size="small" onClick={() => setPreviewVersion(version)}>
                        打开 PDF.js 演示样张
                      </Button>
                    ) : (
                      <Tag>Mock 不提供原始文件</Tag>
                    )}
                  </div>
                </div>
                <div className={styles.versionFile}>
                  <FileText size={16} aria-hidden="true" />
                  <span>{version.file_name}</span>
                </div>
                <dl className={styles.versionMeta}>
                  <div>
                    <dt>格式 / 大小</dt>
                    <dd>
                      {version.file_ext.toUpperCase()} · {formatFileSize(version.file_size)}
                    </dd>
                  </div>
                  <div>
                    <dt>内容片段</dt>
                    <dd>{version.chunk_count}</dd>
                  </div>
                  <div>
                    <dt>页数</dt>
                    <dd>{version.page_count ?? '—'}</dd>
                  </div>
                  <div>
                    <dt>创建时间</dt>
                    <dd>{formatDateTime(version.created_at)}</dd>
                  </div>
                  <div>
                    <dt>就绪时间</dt>
                    <dd>{formatDateTime(version.ready_at)}</dd>
                  </div>
                </dl>
                {version.error_message && (
                  <p className={styles.versionError}>失败原因：{version.error_message}</p>
                )}
                {mode === 'mock' && isPdf && (
                  <p className={styles.hintLine}>
                    演示模式没有原始文件；上面的按钮只打开演示样张，不代表本资料原文。
                  </p>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );

  const citationsUnavailable =
    citationsError !== null && isCitationsEndpointUnavailable(citationsError);

  const citationsTab = (
    <div className={styles.tabBody}>
      <div className={styles.tabIntro}>
        <span>
          下面是其他回答引用这份资料时留下的出处。引用有效，不代表原文一定支持了回答结论。
        </span>
      </div>
      {citationsLoading && citations === null ? (
        <LoadingState label="正在加载引用记录" rows={4} />
      ) : citationsError ? (
        citationsUnavailable ? (
          <Alert
            type="info"
            showIcon
            message="暂时无法读取被引用记录"
            description={citationsError.message}
            action={
              <Button size="small" onClick={() => setCitationsReloadKey((value) => value + 1)}>
                重试
              </Button>
            }
          />
        ) : (
          <ErrorState
            error={citationsError}
            title="引用记录加载失败"
            onRetry={() => setCitationsReloadKey((value) => value + 1)}
          />
        )
      ) : citations === null ? (
        <LoadingState label="正在加载引用记录" rows={4} />
      ) : citations.length === 0 ? (
        <EmptyState
          title="暂无引用记录"
          description={
            mode === 'mock'
              ? '演示模式只为部分资料附带示例引用。'
              : '这份资料尚未被任何已保存回答引用。'
          }
          compact
        />
      ) : (
        <div className={styles.citationList}>
          {citations.map((citation) => (
            <article key={citation.citation_id} className={styles.citationCard}>
              <div className={styles.citationHead}>
                <strong>[{citation.citation_index}]</strong>
                {citation.is_valid ? (
                  <Tag color="success">引用有效</Tag>
                ) : (
                  <Tag color="warning">引用已失效</Tag>
                )}
                {citation.is_current === true && <Tag color="blue">最新版本</Tag>}
                {citation.is_current === false && <Tag color="purple">旧版本</Tag>}
                {citation.page_no != null && <span>第 {citation.page_no} 页</span>}
                <span>{formatDateTime(citation.created_at)}</span>
              </div>
              <blockquote className={styles.citationQuote}>{citation.quote}</blockquote>
              <Button
                type="link"
                size="small"
                onClick={() => navigate(`/chat/${citation.session_id}`)}
              >
                查看所在会话
              </Button>
            </article>
          ))}
        </div>
      )}
    </div>
  );

  const tasksTab = (
      <div className={styles.tabBody}>
      {pollError && (
        <Alert
          type="error"
          showIcon
          message="暂时无法获取处理进度"
          description={pollError.message}
          action={
            <Button size="small" onClick={() => setReloadTick((value) => value + 1)}>
              刷新详情
            </Button>
          }
        />
      )}
      {tasks.length === 0 ? (
        <EmptyState
          title="暂无整理记录"
          description={
            doc.study_site && !current
              ? '这是导入的学习网页资料记录，没有原始文档，也没有整理任务；可以直接打开学习网页。'
              : `这份资料还没有开始整理，当前状态为“${
                  currentStatus === 'ready'
              ? '已就绪'
              : currentStatus === 'failed'
                ? '处理失败'
                : currentStatus
                  ? '正在处理'
                  : '等待处理'
                }”。`
          }
          compact
        />
      ) : (
        <div className={styles.taskList}>
          {tasks.map((task) => {
            const failure = getTaskError(task);
            return (
              <article key={task.id} className={styles.taskCard}>
                <div className={styles.taskHead}>
                  <div className={styles.taskTitle}>
                    <strong>{TASK_TYPE_LABEL[task.task_type] ?? task.task_type}</strong>
                    <TaskStatusBadge status={task.status} />
                  </div>
                </div>
                <TaskProgress
                  task={task}
                  documentStatus={
                    task.id === activeTask?.id || task.id === watchedTaskId
                      ? currentStatus
                      : undefined
                  }
                  mock={mode === 'mock'}
                />
                <div className={styles.taskMeta}>
                  <span>尝试次数：{task.attempt}</span>
                  <span>创建：{formatDateTime(task.created_at)}</span>
                  <span>开始：{formatDateTime(task.started_at)}</span>
                  <span>结束：{formatDateTime(task.finished_at)}</span>
                </div>
                {task.status === 'failed' && (
                  <Alert
                    type="error"
                    showIcon
                    message="处理任务失败"
                    description={failure.message ?? '暂时没有详细的失败原因，可以重试一次。'}
                    action={
                      <Button
                        size="small"
                        type="primary"
                        loading={reindexing}
                        icon={<RefreshCw size={13} aria-hidden="true" />}
                        onClick={() => void handleReindex()}
                      >
                        重试整理
                      </Button>
                    }
                  />
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );

  return (
    <div className={shared.page}>
      <Link to="/library" className={styles.backLink}>
        <ArrowLeft size={15} aria-hidden="true" />
        返回资料库
      </Link>

      <header className={shared.pageHeader}>
        <div className={shared.pageHeaderText}>
          <h1 className={shared.pageTitle}>{doc.title}</h1>
          <p className={shared.pageSubtitle}>
            {doc.semester_name || '学期未填写'} · {doc.course_name || '课程未填写'} ·{' '}
            {DOC_TYPE_LABEL[doc.doc_type]}
          </p>
        </div>
        <div className={shared.headerActions}>
          <StudySiteActions
            document={doc}
            size="middle"
            onChanged={() => setReloadTick((value) => value + 1)}
          />
          <Button icon={<Pencil size={15} aria-hidden="true" />} onClick={() => setEditOpen(true)}>
            编辑信息
          </Button>
          <Button
            icon={<Upload size={15} aria-hidden="true" />}
            onClick={() => setVersionUploadOpen(true)}
          >
            上传新版本
          </Button>
          <details className={styles.moreActions}>
            <summary>更多</summary>
            <div className={styles.moreMenu}>
              <Button
                size="small"
                icon={<RefreshCw size={14} aria-hidden="true" />}
                loading={reindexing}
                disabled={!current}
                onClick={() => void handleReindex()}
              >
                重新整理资料
              </Button>
              <Popconfirm
                title={`确认删除资料“${doc.title}”？`}
                description="删除后这份资料不再出现在资料库中，相关引用会失效。"
                okText="确认删除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={() => void handleDeleteDocument()}
              >
                <Button
                  danger
                  size="small"
                  icon={<Trash2 size={14} aria-hidden="true" />}
                  loading={deleting}
                >
                  删除资料
                </Button>
              </Popconfirm>
            </div>
          </details>
        </div>
      </header>

      {loadError && doc && (
        <Alert
          type="warning"
          showIcon
          message="刷新失败，当前显示的是上一次加载的内容"
          description={`${loadError.code} · ${loadError.message}`}
          action={
            <Button size="small" onClick={() => setReloadTick((value) => value + 1)}>
              重试
            </Button>
          }
        />
      )}

      {actionError && (
        <Alert
          type="error"
          showIcon
          message="删除资料失败，数据未变更"
          description={`${actionError.code} · ${actionError.message}`}
          action={
            <Button size="small" onClick={() => setActionError(null)}>
              关闭提示
            </Button>
          }
        />
      )}

      {doc.study_site && !current && (
        <Alert
          type="info"
          showIcon
          message="这是一条导入的学习网页资料记录"
          description="它只承载学习网页，没有可检索的原文内容；可以打开学习网页学习，或导出学习包分享。它不会被当成原文资料参与检索、问答与图谱。"
        />
      )}

      {(activeTask || pollError) && (
        <div className={styles.taskBanner}>
          {activeTask && (
            <TaskProgress task={activeTask} documentStatus={currentStatus} mock={mode === 'mock'} />
          )}
          {pollError && (
            <Alert
              type="error"
              showIcon
              message="任务状态刷新失败，已停止自动轮询"
              description={`${pollError.code} · ${pollError.message}`}
              action={
                <Button
                  size="small"
                  onClick={() => {
                    setPollError(null);
                    setPollRetryToken((value) => value + 1);
                    setReloadTick((value) => value + 1);
                  }}
                >
                  刷新并重试
                </Button>
              }
            />
          )}
        </div>
      )}

      {currentStatus === 'failed' && !activeTask && (
        <Alert
          type="error"
          showIcon
          message="当前版本处理失败"
          description={
            <>
              {current?.error_message || '暂时没有详细的失败原因。'}{' '}
              可以在右上方「更多」里选择“重新整理资料”再试一次。
            </>
          }
        />
      )}

      <div className={styles.layout}>
        <section className={`${shared.surface} ${styles.mainCard}`} aria-label="资料内容">
          <Tabs
            activeKey={activeTab}
            onChange={setActiveTab}
            items={[
              {
                key: 'chunks',
                label: (
                  <span className={styles.tabLabel}>
                    <Layers3 size={15} aria-hidden="true" />
                    内容摘录
                  </span>
                ),
                children: chunksTab,
              },
              {
                key: 'versions',
                label: (
                  <span className={styles.tabLabel}>
                    <GitBranch size={15} aria-hidden="true" />
                    版本历史
                  </span>
                ),
                children: versionsTab,
              },
              {
                key: 'citations',
                label: (
                  <span className={styles.tabLabel}>
                    <BookOpen size={15} aria-hidden="true" />
                    被引用
                  </span>
                ),
                children: citationsTab,
              },
              {
                key: 'tasks',
                label: (
                  <span className={styles.tabLabel}>
                    <RefreshCw size={14} aria-hidden="true" />
                    整理记录
                  </span>
                ),
                children: tasksTab,
              },
            ]}
          />
        </section>

        <aside className={styles.aside}>
          <section
            className={`${shared.surface} ${styles.asideCard}`}
            aria-labelledby="doc-summary-heading"
          >
            <h2 id="doc-summary-heading" className={shared.sectionTitle}>
              <Info
                size={16}
                aria-hidden="true"
                style={{ verticalAlign: '-2px', marginRight: 6 }}
              />
              资料信息
            </h2>
            <dl className={styles.summaryList}>
              <div>
                <dt>所属学期</dt>
                <dd>{doc.semester_name || '未填写'}</dd>
              </div>
              <div>
                <dt>所属课程</dt>
                <dd>{doc.course_name || '未填写'}</dd>
              </div>
              <div>
                <dt>资料类型</dt>
                <dd>{DOC_TYPE_LABEL[doc.doc_type]}</dd>
              </div>
              <div>
                <dt>最近更新</dt>
                <dd>{formatDateTime(doc.updated_at)}</dd>
              </div>
              {doc.description && (
                <div>
                  <dt>资料说明</dt>
                  <dd>{doc.description}</dd>
                </div>
              )}
            </dl>
            {current && (
              <p className={styles.asideNote}>
                当前为第 {current.version_no} 版，共 {doc.version_count} 个版本。
              </p>
            )}
          </section>
        </aside>
      </div>

      <Drawer
        open={previewVersion !== null}
        onClose={() => setPreviewVersion(null)}
        title={mode === 'mock' ? 'PDF.js 演示样张（非本资料原文）' : `${doc.title} · PDF 预览`}
        width={760}
        destroyOnHidden
      >
        {previewVersion &&
          (mode === 'mock' ? (
            <div className={styles.previewStack}>
              <Alert
                type="warning"
                showIcon
                message="这是演示样张，不是所选版本的原始 PDF"
                description="Mock 模式没有真实课件文件。下方英文示例只用于验证本地 PDF.js worker、翻页、页码跳转和缩放，不代表当前资料内容。"
              />
              <Suspense fallback={<LoadingState label="正在载入 PDF.js" rows={4} />}>
                <PdfViewer
                  fileUrl="/mock-preview.pdf"
                  initialPage={1}
                  fileLabel="内置 PDF.js 演示样张 · 非本资料原文"
                />
              </Suspense>
            </div>
          ) : (
            <Suspense fallback={<LoadingState label="正在载入 PDF.js" rows={4} />}>
              <PdfViewer
                fileUrl={versionFileUrl(doc.id, previewVersion.id)}
                initialPage={1}
                fileLabel={`${doc.title} · v${previewVersion.version_no} · 第 1 页（初始页）`}
              />
            </Suspense>
          ))}
      </Drawer>

      <DocumentEditModal
        open={editOpen}
        document={doc}
        onCancel={() => setEditOpen(false)}
        onSave={handleSaveDocument}
      />

      <UploadModal
        open={versionUploadOpen}
        uploadMode="version"
        courseId={null}
        documentId={doc.id}
        documentTitle={doc.title}
        maxUploadMb={maxUploadMb}
        onCancel={() => setVersionUploadOpen(false)}
        onCompleted={refreshAfterVersionChange}
        onOpenExisting={(id) => {
          setVersionUploadOpen(false);
          if (id !== doc.id) navigate(`/library/documents/${encodeURIComponent(id)}`);
        }}
      />
    </div>
  );
}
