import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Alert, Button, Drawer, Tag } from 'antd';
import { BookOpen, ExternalLink, FileText, Info, ShieldAlert, ShieldCheck } from 'lucide-react';

import { getCitation } from '@/api/citations';
import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import type { CitationDetail, CitationSummary } from '@/types/chat';
import {
  citationLocationLabel,
  getSourceAvailability,
  semanticSupportLabel,
} from '@/utils/chatTrust';
import {
  canOpenCitationVersionFile,
  citationFileTargetsVersion,
  resolveCitationVersionRole,
} from '@/utils/citationSource';
import { historyVersionRoleLabel } from '@/utils/historyScope';
import { RELEVANCE_LABEL } from '@/utils/labels';
import { resolvePreviewUrl } from '@/utils/pdf';

import styles from './CitationDrawer.module.css';

const PdfViewer = lazy(async () => {
  const module = await import('@/components/citations/PdfViewer');
  return { default: module.PdfViewer };
});

interface CitationDrawerProps {
  citation: CitationSummary | null;
  onClose: () => void;
}

function withPdfPage(url: string, pageNo: number | null | undefined, isPdf: boolean): string {
  if (!isPdf || pageNo == null) return url;
  const base = url.split('#')[0];
  return `${base}#page=${pageNo}`;
}

export function CitationDrawer({ citation, onClose }: CitationDrawerProps): React.ReactElement {
  const mode = getApiMode();
  const [detail, setDetail] = useState<CitationDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [showMockPdf, setShowMockPdf] = useState(false);

  const loadCitation = useCallback(
    async (citationId: string, signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      setError(null);
      try {
        const data = await getCitation(citationId, signal);
        if (signal?.aborted) return;
        setDetail(data);
      } catch (loadError) {
        if (signal?.aborted || isAbortedError(loadError)) return;
        setDetail(null);
        setError(toApiError(loadError));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    setShowMockPdf(false);
    if (!citation) {
      setDetail(null);
      setError(null);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    void loadCitation(citation.citation_id, controller.signal);
    return () => controller.abort();
  }, [citation, loadCitation, reloadKey]);

  const ext = detail?.version?.file_ext?.toLowerCase() ?? '';
  const isPdf = ext === 'pdf';
  const availability = getSourceAvailability(detail);
  const fileUrl = detail?.file_url ?? null;
  const fileTargetsVersion = citationFileTargetsVersion(detail);
  const fileTargetMismatch = Boolean(
    detail?.is_valid && detail.file_available && fileUrl && !fileTargetsVersion,
  );
  // 引用失效后只保留快照：即使后端误带 file_url/file_available=true，也不暴露下载入口。
  const fileReadable = canOpenCitationVersionFile(detail);
  const externalUrl = fileUrl
    ? withPdfPage(resolvePreviewUrl(fileUrl), detail?.page_no, isPdf)
    : null;
  const semanticLabel = semanticSupportLabel(detail?.semantic_support);
  const versionResolution = resolveCitationVersionRole(detail);
  const versionRoleLabel = historyVersionRoleLabel(versionResolution.role);
  const citationStatusWarning =
    detail?.citation_status === 'mixed'
      ? '这条回答的部分引用未能通过核对，请以原文为准。'
      : detail?.citation_status === 'invalid'
        ? '这条回答的引用未能通过核对，不能作为有依据的结论。'
        : null;

  return (
    <Drawer
      open={citation !== null}
      onClose={onClose}
      title="原文出处"
      width={720}
      destroyOnHidden
      className={styles.drawer}
    >
      {loading && <LoadingState label="正在加载引用详情" rows={5} />}
      {!loading && error && (
        <ErrorState
          error={error}
          title="引用详情加载失败"
          onRetry={() => setReloadKey((value) => value + 1)}
        />
      )}
      {!loading && !error && !detail && (
        <EmptyState
          title="未选择引用"
          description="关闭后可点击回答中的引用编号重新打开。"
          compact
        />
      )}
      {!loading && !error && detail && (
        <div className={styles.content}>
          {!detail.is_valid && (
            <Alert
              type="warning"
              showIcon
              icon={<ShieldAlert size={18} aria-hidden="true" />}
              message="引用已失效"
              description="原资料可能已被删除或替换。下面保留的是当时的原文摘录，仅供核对，不能作为当前依据。"
            />
          )}
          {detail.is_valid && availability === 'unavailable' && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="原文文件暂时无法打开"
              description="下面仍保留当时的原文摘录，可供核对。"
            />
          )}
          {detail.is_valid && availability === 'unknown' && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="无法确认原文文件是否可打开"
              description="下面仅展示当时保存的原文摘录。"
            />
          )}
          {detail.is_valid && availability === 'available' && !fileUrl && (
            <Alert
              type="warning"
              showIcon
              message="暂时找不到原文文件"
              description="下面仍可查看当时保存的原文摘录。"
            />
          )}
          {fileTargetMismatch && (
            <Alert
              type="warning"
              showIcon
              message="原文文件与当前引用的版本不一致"
              description="为避免打开错误版本，这里不提供原文文件，只展示当时的原文摘录。"
            />
          )}
          {citationStatusWarning && (
            <Alert type="warning" showIcon message="引用提示" description={citationStatusWarning} />
          )}
          {detail.evidence_supported === false && (
            <Alert
              type="warning"
              showIcon
              message="这项引用未通过依据检查"
              description="请以原文为准，谨慎参考这条回答。"
            />
          )}
          {mode === 'mock' && detail.is_valid && availability === 'available' && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="演示模式：不能打开真实原文"
              description="这里的引用和原文都是示例数据。下方演示样张不是本引用的原文。"
            />
          )}

          <section aria-labelledby="citation-meta-heading">
            <h3 id="citation-meta-heading" className={styles.sectionTitle}>
              <span className={styles.citationNumber}>[{detail.citation_index}]</span>
              {detail.document?.title || citation?.document_title || '未命名资料（仅保留原文摘录）'}
            </h3>
            <dl className={styles.metaGrid}>
              <div>
                <dt>所属课程</dt>
                <dd>{detail.course?.name || '未填写'}</dd>
              </div>
              <div>
                <dt>所属学期</dt>
                <dd>{detail.semester?.name || '未填写'}</dd>
              </div>
              <div>
                <dt>资料版本</dt>
                <dd>
                  {detail.version
                    ? `v${detail.version.version_no} · ${detail.version.file_ext?.toUpperCase() ?? '类型未提供'}`
                    : '版本信息未填写'}
                </dd>
              </div>
              <div>
                <dt>来源位置</dt>
                <dd>{citationLocationLabel(detail)}</dd>
              </div>
              <div>
                <dt>来源相关度</dt>
                <dd>
                  {detail.relevance ? (
                    <Tag
                      color={
                        detail.relevance === 'high'
                          ? 'green'
                          : detail.relevance === 'medium'
                            ? 'gold'
                            : 'default'
                      }
                    >
                      {RELEVANCE_LABEL[detail.relevance]}
                    </Tag>
                  ) : (
                    '暂无相关度信息'
                  )}
                </dd>
              </div>
            </dl>
            {versionResolution.role === 'historical' && (
              <p className={styles.roleNote}>
                这条引用来自旧版本资料，打开的是当时的版本，而不是最新版。
              </p>
            )}
            <div className={styles.trustBox} aria-label="语义支持状态">
              <ShieldCheck size={16} aria-hidden="true" />
              <div>
                <strong>内容核对：{semanticLabel}</strong>
                <p>能打开原文，不等于原文一定支持这条回答。请对照下面的摘录自行判断。</p>
              </div>
            </div>
          </section>

          <section aria-labelledby="citation-quote-heading">
            <h3 id="citation-quote-heading" className={styles.sectionTitleSmall}>
              <BookOpen size={16} aria-hidden="true" />
              原文摘录
            </h3>
            <blockquote className={styles.quote}>
              {detail.quote || '暂时没有可展示的原文摘录。'}
            </blockquote>
          </section>

          <section aria-labelledby="citation-preview-heading">
            <h3 id="citation-preview-heading" className={styles.sectionTitleSmall}>
              <FileText size={16} aria-hidden="true" />
              原文预览
            </h3>

            {mode === 'real' && fileReadable && isPdf && externalUrl && (
              <div className={styles.viewerWrap}>
                <Suspense fallback={<LoadingState label="正在载入 PDF.js" rows={4} />}>
                  <PdfViewer
                    fileUrl={fileUrl as string}
                    initialPage={detail.page_no ?? 1}
                    fileLabel={`${detail.document?.title || '来源资料'} · v${detail.version?.version_no ?? '—'} · ${versionRoleLabel} · ${
                      detail.page_no != null
                        ? citationLocationLabel(detail)
                        : '未提供页码，从第 1 页开始查看'
                    }`}
                    highlightSegments={detail.highlight_segments ?? []}
                    highlightComplete={detail.highlight_complete ?? false}
                    locationPrecision={detail.location_precision}
                    locationReason={detail.location_reason}
                  />
                </Suspense>
              </div>
            )}

            {mode === 'real' && fileReadable && !isPdf && externalUrl && (
              <div className={styles.textSource}>
                <p>
                  {ext
                    ? `这份资料是 ${ext.toUpperCase()} 格式，可打开原文件，并结合上方章节与原文摘录核对。`
                    : '可打开原文件，并结合上方章节与原文摘录核对。'}
                </p>
                <Button
                  icon={<ExternalLink size={14} aria-hidden="true" />}
                  href={externalUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  打开原文件
                </Button>
              </div>
            )}

            {mode === 'real' && fileReadable && isPdf && externalUrl && (
              <div className={styles.fileActions}>
                <Button
                  size="small"
                  icon={<ExternalLink size={13} aria-hidden="true" />}
                  href={externalUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {detail.page_no != null
                    ? `在新窗口打开原文件（第 ${detail.page_no} 页）`
                    : '在新窗口打开原文件'}
                </Button>
              </div>
            )}

            {mode === 'mock' && isPdf && fileReadable && !fileTargetMismatch && (
              <div className={styles.mockPreview}>
                <p>演示模式没有真实原文文件，可以打开内置演示样张体验翻页效果。</p>
                {!showMockPdf ? (
                  <Button onClick={() => setShowMockPdf(true)}>打开演示样张</Button>
                ) : (
                  <Suspense fallback={<LoadingState label="正在载入 PDF.js" rows={4} />}>
                    <PdfViewer
                      fileUrl="/mock-preview.pdf"
                      initialPage={1}
                      fileLabel="内置 PDF.js 演示样张 · 非引用原文"
                    />
                  </Suspense>
                )}
              </div>
            )}

            {mode === 'real' && !fileReadable && (
              <p className={styles.noPreview}>
                {availability === 'unknown'
                  ? '暂时无法确认原文文件是否可以打开，上面的原文摘录仅供参考。'
                  : availability === 'available' && !fileUrl
                    ? '暂时找不到原文文件，上面的原文摘录仅供参考。'
                    : fileTargetMismatch
                      ? '原文文件与当前引用版本不一致，已拒绝打开；上面的原文摘录仅供参考。'
                      : '这条引用已失效或原文文件不可用，无法打开原文件；上面的原文摘录仅供参考。'}
              </p>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}
