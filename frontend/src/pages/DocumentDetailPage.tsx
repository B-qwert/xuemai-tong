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
import { historyVersionRoleLabel } from '@/utils/historyScope';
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
      message.success('已提交重新索引任务，正在等待后端处理');
      setReloadTick((value) => value + 1);
    } catch (error) {
      message.error(`重新索引失败：${toApiError(error).message}`);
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
            返回资料管理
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
  // ★ 阶段六发布前修复：当前版本的任务状态必须显式取得。
  //
  //   上面 `current` **优先**取独立版本接口（`versions`）里的对象，
  //   而该接口在早期实现中可能不含 `current_task_status`，
  //   导致 `current.current_task_status` 为 `undefined`，
  //   顶部状态徽标落到"待确认处理进度"兜底文案，
  //   与右下"当前版本"卡片（直接用 `doc.current_version`）显示不一致。
  //
  //   因此任务状态单独取值，优先用 `doc.current_version`（详情接口
  //   已保证携带），再回退到 `current` 自身。
  const currentTaskStatus =
    (doc.current_version && doc.current_version.id === currentVersionId
      ? doc.current_version.current_task_status
      : undefined) ??
    current?.current_task_status ??
    null;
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

  const handleShowParent = (parentId: string): void => {
    setChunkType('parent');
    setChunkPage(1);
    setFocusedParentId(parentId);
  };

  const chunksTab = (
    <div className={styles.tabBody}>
      <div className={styles.tabIntro}>
        <span>
          默认展示子块，切换到父块可查看完整上下文；当前版本共{' '}
          <strong>{chunks?.total ?? current?.chunk_count ?? '—'}</strong> 个
          {chunkType === 'parent' ? '父块' : '子块'}
          。文本块由后端解析与切分产生，前端不生成资料内容。
        </span>
      </div>
      <div className={styles.chunkToolbar}>
        <Segmented<'child' | 'parent'>
          value={chunkType}
          onChange={(value) => {
            setChunkType(value);
            setChunkPage(1);
            setFocusedParentId(null);
          }}
          options={[
            { label: '子块（默认）', value: 'child' },
            { label: '父块（上下文）', value: 'parent' },
          ]}
          aria-label="文本块类型"
        />
        <span className={styles.chunkToolbarHint}>
          块 ID 与父块 ID 均保留后端完整标识，不按前缀截断。
        </span>
      </div>
      {focusedParentId &&
        chunkType === 'parent' &&
        chunks &&
        chunks.items.length > 0 &&
        !chunks.items.some((chunk) => chunk.id === focusedParentId) && (
          <Alert
            type="info"
            showIcon
            message="请求的父块不在当前页"
            description="请使用分页查找完整父块 ID；页面不会截断或推断块 ID。"
          />
        )}
      {chunksLoading && !chunks ? (
        <LoadingState label="正在加载文本块" rows={5} />
      ) : chunksError ? (
        <ErrorState
          error={chunksError}
          title="文本块加载失败"
          onRetry={() => setReloadTick((value) => value + 1)}
        />
      ) : !chunks || chunks.items.length === 0 ? (
        <EmptyState
          title={chunkType === 'parent' ? '暂无父块' : '暂无文本块'}
          description={
            mode === 'mock'
              ? '仓库 Mock 样例未为这份资料提供文本块，Mock 模式下新上传的文件也不会真正解析。可以切换至“引用记录”或“版本记录”查看已有样例。'
              : chunkType === 'parent'
                ? '该版本暂无父块数据。'
                : currentStatus === 'ready'
                  ? '该资料当前版本没有可展示的文本块。'
                  : '该资料尚未生成文本块，请等待处理任务完成后刷新查看。'
          }
          compact
        />
      ) : (
        <>
          <div className={styles.chunkList}>
            {chunks.items.map((chunk) => {
              const parentId = chunk.parent_id ?? null;
              const pageLabel =
                chunk.page_start != null
                  ? chunk.page_end != null && chunk.page_end !== chunk.page_start
                    ? `第 ${chunk.page_start}–${chunk.page_end} 页`
                    : `第 ${chunk.page_start} 页`
                  : null;
              const paraLabel =
                chunk.para_start != null
                  ? chunk.para_end != null && chunk.para_end !== chunk.para_start
                    ? `第 ${chunk.para_start}–${chunk.para_end} 段`
                    : `第 ${chunk.para_start} 段`
                  : null;
              const hasLocation = Boolean(pageLabel || paraLabel || chunk.section_path);
              return (
                <article
                  key={chunk.id}
                  className={`${styles.chunkCard} ${
                    chunk.id === focusedParentId ? styles.chunkCardFocused : ''
                  }`}
                >
                  <div className={styles.chunkHead}>
                    <span className={styles.chunkIndex}>文本块 #{chunk.chunk_index}</span>
                    <Tag>{chunk.chunk_type === 'parent' ? '父块' : '子块'}</Tag>
                    {chunk.id === focusedParentId && <Tag color="processing">已定位父块</Tag>}
                    {pageLabel && <span>{pageLabel}</span>}
                    {paraLabel && <span>{paraLabel}</span>}
                    {chunk.section_path && <span>章节：{chunk.section_path}</span>}
                    <span>{chunk.char_count} 字符</span>
                  </div>
                  <div className={styles.chunkRefs}>
                    <span>
                      块 ID：<code>{chunk.id}</code>
                    </span>
                    {parentId && (
                      <span>
                        父块 ID：<code>{parentId}</code>
                      </span>
                    )}
                    {chunk.chunk_type === 'child' && parentId && (
                      <Button type="link" size="small" onClick={() => handleShowParent(parentId)}>
                        查看父块
                      </Button>
                    )}
                    {!hasLocation && (
                      <span>未提供页码/段落（按文本内容或引用摘要定位，不伪造页码）</span>
                    )}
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
                showTotal={(total) => `共 ${total} 个文本块`}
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
                    <dt>文本块</dt>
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
                    <dt>可检索时间</dt>
                    <dd>{formatDateTime(version.ready_at)}</dd>
                  </div>
                </dl>
                {version.error_message && (
                  <p className={styles.versionError}>失败原因：{version.error_message}</p>
                )}
                {mode === 'mock' && isPdf && (
                  <p className={styles.hintLine}>
                    Mock 模式不包含原始 PDF；上面的按钮只打开内置英文演示样张，不代表本资料原文。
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
          is_valid 只表示引用 ID / 记录是否可用；即使引用合法，也不代表答案已经通过语义事实核验。
          {mode === 'mock' && ' 以下为仓库样例中的引用记录。'}
        </span>
      </div>
      {citationsLoading && citations === null ? (
        <LoadingState label="正在加载引用记录" rows={4} />
      ) : citationsError ? (
        citationsUnavailable ? (
          <Alert
            type="info"
            showIcon
            message="引用记录功能尚未接入"
            description={
              <>
                当前阶段六后端未提供文档引用记录接口，不能据此认为这份资料的引用数为
                0；引用记录与来源详情将在阶段七接入。接口返回：
                <code>{citationsError.code}</code> · {citationsError.message}
              </>
            }
            action={
              <Button size="small" onClick={() => setCitationsReloadKey((value) => value + 1)}>
                重新加载引用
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
              ? '仓库 Mock 样例只为部分资料附带引用记录；Mock 上传不会生成真实引用。'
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
                <Tag
                  color={
                    citation.is_current === true
                      ? 'blue'
                      : citation.is_current === false
                        ? 'purple'
                        : 'default'
                  }
                >
                  {historyVersionRoleLabel(
                    citation.is_current === true
                      ? 'current'
                      : citation.is_current === false
                        ? 'historical'
                        : 'unknown',
                  )}
                </Tag>
                <span>
                  {citation.page_no != null
                    ? `第 ${citation.page_no} 页`
                    : '未提供页码（按引用文本核对）'}
                </span>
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
      <div className={styles.tabIntro}>
        <span>
          任务状态、阶段和 progress 均来自后端任务接口；后端 stage 别名在 API
          层统一归一化，未知阶段显示为“其他处理阶段”。进度条不推算、不伪造，任务完成不等于资料可检索。
        </span>
      </div>
      {pollError && (
        <Alert
          type="error"
          showIcon
          message="无法获取处理任务状态"
          description={`${pollError.code} · ${pollError.message}`}
          action={
            <Button size="small" onClick={() => setReloadTick((value) => value + 1)}>
              刷新详情
            </Button>
          }
        />
      )}
      {tasks.length === 0 ? (
        <EmptyState
          title="暂无处理任务记录"
          description={`接口尚未返回这份资料的任务记录。当前索引状态为“${
            currentStatus === 'ready'
              ? '可检索'
              : currentStatus === 'failed'
                ? '处理失败'
                : currentStatus
                  ? '处理中/待处理'
                  : '未提供'
          }”。`}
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
                  <span className={styles.taskId}>任务 {task.id}</span>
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
                    description={`${failure.code ? `${failure.code} · ` : ''}${failure.message ?? '后端未说明原因。'}`}
                    action={
                      <Button
                        size="small"
                        type="primary"
                        loading={reindexing}
                        icon={<RefreshCw size={13} aria-hidden="true" />}
                        onClick={() => void handleReindex()}
                      >
                        重试索引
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
        返回资料管理
      </Link>

      <header className={shared.pageHeader}>
        <div className={shared.pageHeaderText}>
          <p className={shared.eyebrow}>资料详情</p>
          <h1 className={shared.pageTitle}>{doc.title}</h1>
          <p className={shared.pageSubtitle}>
            {doc.semester_name || '学期未提供'} · {doc.course_name || '课程未提供'} ·{' '}
            {DOC_TYPE_LABEL[doc.doc_type]}
            {doc.description ? ` · ${doc.description}` : ''}
          </p>
        </div>
        <div className={shared.headerActions}>
          {currentStatus ? (
            <DocumentStatusBadge status={currentStatus} taskStatus={currentTaskStatus} />
          ) : (
            <Tag>当前版本状态未提供</Tag>
          )}
          <Button icon={<Pencil size={15} aria-hidden="true" />} onClick={() => setEditOpen(true)}>
            编辑信息
          </Button>
          <Button
            icon={<Upload size={15} aria-hidden="true" />}
            onClick={() => setVersionUploadOpen(true)}
          >
            上传新版本
          </Button>
          <Popconfirm
            title={`确认删除资料“${doc.title}”？`}
            description={
              mode === 'mock'
                ? 'Mock 模拟：仅从浏览器内存样例中移除并标记引用失效，不删除真实文件。'
                : '默认仅软删除：保留原始文件与历史版本；不会执行永久删除。'
            }
            okText="确认删除"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => void handleDeleteDocument()}
          >
            <Button danger icon={<Trash2 size={15} aria-hidden="true" />} loading={deleting}>
              删除资料
            </Button>
          </Popconfirm>
          <Button
            icon={<RefreshCw size={15} aria-hidden="true" />}
            loading={reindexing}
            disabled={!current}
            onClick={() => void handleReindex()}
          >
            重新索引
          </Button>
        </div>
      </header>

      {loadError && doc && (
        <Alert
          type="warning"
          showIcon
          message="刷新资料详情失败，当前显示上一次成功加载的内容"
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
              {current?.error_message || '后端未提供失败原因。'}{' '}
              如需重试，可点击右上方“重新索引”或任务列表中的“重试索引”。
              {mode === 'mock' && ' Mock 模式下重新索引只模拟状态变化，不会真正重新解析文件。'}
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
                    文本块
                  </span>
                ),
                children: chunksTab,
              },
              {
                key: 'versions',
                label: (
                  <span className={styles.tabLabel}>
                    <GitBranch size={15} aria-hidden="true" />
                    版本记录
                  </span>
                ),
                children: versionsTab,
              },
              {
                key: 'citations',
                label: (
                  <span className={styles.tabLabel}>
                    <BookOpen size={15} aria-hidden="true" />
                    引用记录
                  </span>
                ),
                children: citationsTab,
              },
              {
                key: 'tasks',
                label: (
                  <span className={styles.tabLabel}>
                    <RefreshCw size={14} aria-hidden="true" />
                    处理任务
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
                <dd>{doc.semester_name || '未提供'}</dd>
              </div>
              <div>
                <dt>所属课程</dt>
                <dd>{doc.course_name || '未提供'}</dd>
              </div>
              <div>
                <dt>资料类型</dt>
                <dd>{DOC_TYPE_LABEL[doc.doc_type]}</dd>
              </div>
              <div>
                <dt>版本数</dt>
                <dd>{doc.version_count}</dd>
              </div>
              <div>
                <dt>概念数</dt>
                <dd>{doc.concept_count ?? '—'}</dd>
              </div>
              <div>
                <dt>被引用记录</dt>
                <dd>{doc.citation_count ?? (citations !== null ? citations.length : '未加载')}</dd>
              </div>
              <div>
                <dt>创建时间</dt>
                <dd>{formatDateTime(doc.created_at)}</dd>
              </div>
              <div>
                <dt>最近更新</dt>
                <dd>{formatDateTime(doc.updated_at)}</dd>
              </div>
            </dl>
          </section>

          <section
            className={`${shared.surface} ${styles.asideCard}`}
            aria-labelledby="version-summary-heading"
          >
            <h2 id="version-summary-heading" className={shared.sectionTitle}>
              当前版本
            </h2>
            {current ? (
              <>
                <div className={styles.currentVersionHead}>
                  <strong>v{current.version_no}</strong>
                  <DocumentStatusBadge status={current.status} taskStatus={currentTaskStatus} />
                </div>
                <p className={styles.currentFile}>{current.file_name}</p>
                <dl className={styles.summaryList}>
                  <div>
                    <dt>文件格式 / 大小</dt>
                    <dd>
                      {current.file_ext.toUpperCase()} · {formatFileSize(current.file_size)}
                    </dd>
                  </div>
                  <div>
                    <dt>页数 / 文本块</dt>
                    <dd>
                      {current.page_count ?? '—'} 页 · {current.chunk_count} 块
                    </dd>
                  </div>
                  <div>
                    <dt>当前错误信息</dt>
                    <dd>{current.error_message || '无'}</dd>
                  </div>
                </dl>
              </>
            ) : (
              <p className={shared.muted}>当前没有版本摘要。</p>
            )}
            <p className={styles.asideNote}>
              版本记录来自独立版本接口并与详情响应合并；可在页头“上传新版本”或“编辑信息”。当前页不包含
              P1 版本对比或回滚。
            </p>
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
