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
  sourceAvailabilityLabel,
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

function evidenceLabel(detail: CitationDetail): string {
  if (detail.evidence_supported === true) {
    return '后端标记：有证据且引用检查通过（不等于语义已核验）';
  }
  if (detail.evidence_supported === false) return '后端标记：证据或引用未通过检查';
  return '后端未提供证据支持标记';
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
  const versionRoleReason = versionResolution.reason;
  const citationStatusWarning =
    detail?.citation_status === 'mixed'
      ? 'citation_status=mixed：部分引用不合法，应安全降级而不是完整成功。'
      : detail?.citation_status === 'invalid'
        ? 'citation_status=invalid：引用不合法，不能把本回答作为有依据的结论。'
        : null;

  return (
    <Drawer
      open={citation !== null}
      onClose={onClose}
      title="引用来源"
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
              description="原资料可能已删除、替换，或来源块不再可用。下面仍保留后端返回的引用快照，仅用于核对，不能当作当前答案证据。页面不提供失效引用的原文件下载入口。"
            />
          )}
          {detail.is_valid && availability === 'unavailable' && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="来源文件当前不可用"
              description="引用记录仍被标记为有效，但后端标记来源文件不可用；下面展示已返回的原文摘录。"
            />
          )}
          {detail.is_valid && availability === 'unknown' && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="来源文件可用状态未提供"
              description="后端未返回 file_available，不能据此认定文件可用或不可用；下面仅展示引用快照与原文摘录。"
            />
          )}
          {detail.is_valid && availability === 'available' && !fileUrl && (
            <Alert
              type="warning"
              showIcon
              message="来源文件地址缺失"
              description="后端标记文件可用，但没有返回 file_url，因此无法打开或预览来源文件。"
            />
          )}
          {fileTargetMismatch && (
            <Alert
              type="warning"
              showIcon
              message="来源文件地址未绑定到引用版本"
              description="后端返回的 file_url 未精确匹配该引用的 document_id / version_id；页面已拒绝打开原文件，也没有改用当前版本文件。"
            />
          )}
          {citationStatusWarning && (
            <Alert
              type="warning"
              showIcon
              message="引用校验警告"
              description={citationStatusWarning}
            />
          )}
          {detail.evidence_supported === false && (
            <Alert
              type="warning"
              showIcon
              message="后端证据检查未通过"
              description="后端将证据支持标记为 false；这不是语义事实已核验的结论。"
            />
          )}
          {mode === 'mock' && detail.is_valid && availability === 'available' && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="Mock 模式：文件预览接口未连接"
              description="引用元数据与来源文本来自仓库样例；页面不会去请求真实 PDF。可用下方按钮单独体验 PDF.js 演示样张，该样张不是本引用原文。"
            />
          )}

          <section aria-labelledby="citation-meta-heading">
            <h3 id="citation-meta-heading" className={styles.sectionTitle}>
              <span className={styles.citationNumber}>[{detail.citation_index}]</span>
              {detail.document?.title || citation?.document_title || '未命名资料（仅保留引用快照）'}
            </h3>
            <dl className={styles.metaGrid}>
              <div>
                <dt>所属课程</dt>
                <dd>{detail.course?.name || '未提供'}</dd>
              </div>
              <div>
                <dt>所属学期</dt>
                <dd>{detail.semester?.name || '未提供'}</dd>
              </div>
              <div>
                <dt>资料版本</dt>
                <dd>
                  {detail.version
                    ? `v${detail.version.version_no} · ${detail.version.file_ext?.toUpperCase() ?? '类型未提供'}`
                    : '版本信息未提供'}
                </dd>
              </div>
              <div>
                <dt>版本角色</dt>
                <dd>
                  <Tag
                    color={
                      versionResolution.role === 'current'
                        ? 'blue'
                        : versionResolution.role === 'historical'
                          ? 'purple'
                          : 'default'
                    }
                  >
                    {versionRoleLabel}
                  </Tag>
                  {versionRoleReason && (
                    <span className={styles.roleReason}>{versionRoleReason}</span>
                  )}
                </dd>
              </div>
              <div>
                <dt>来源位置</dt>
                <dd>{citationLocationLabel(detail)}</dd>
              </div>
              <div className={styles.metaWide}>
                <dt>章节 / 段落</dt>
                <dd>{detail.section_path || '后端未提供章节或段落路径'}</dd>
              </div>
              <div>
                <dt>引用合法性</dt>
                <dd>
                  {detail.is_valid ? (
                    <Tag color="success">引用合法（来源仍可用）</Tag>
                  ) : (
                    <Tag color="warning">引用已失效（仅保留快照）</Tag>
                  )}
                </dd>
              </div>
              <div>
                <dt>来源文件可用性</dt>
                <dd>{sourceAvailabilityLabel(detail)}</dd>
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
                    '后端未提供相关度档位'
                  )}
                </dd>
              </div>
              <div>
                <dt>证据支持标记</dt>
                <dd className={styles.trustText}>{evidenceLabel(detail)}</dd>
              </div>
            </dl>
            {versionResolution.role === 'historical' && (
              <p className={styles.roleNote}>
                这是历史版本引用。来源与文件入口只使用该引用自身的
                version_id，不会自动跳转到资料的当前版本文件。
              </p>
            )}
            <div className={styles.trustBox} aria-label="语义支持状态">
              <ShieldCheck size={16} aria-hidden="true" />
              <div>
                <strong>语义支持：{semanticLabel}</strong>
                <p>
                  引用合法、来源文件可访问，不等于原文在语义上支持答案结论。当前状态只展示后端字段；
                  未提供有效语义核验时，页面不会宣称“事实已验证”或“完全可信”。
                </p>
                {detail.citation_status && (
                  <p>
                    citation_status：<code>{detail.citation_status}</code>
                    {detail.invalid_citations?.length
                      ? ` · 非法引用 ${detail.invalid_citations.length} 个`
                      : ''}
                  </p>
                )}
              </div>
            </div>
          </section>

          <section aria-labelledby="citation-quote-heading">
            <h3 id="citation-quote-heading" className={styles.sectionTitleSmall}>
              <BookOpen size={16} aria-hidden="true" />
              来源原文摘录（后端返回）
            </h3>
            <blockquote className={styles.quote}>
              {detail.quote || '后端没有返回来源原文摘录。'}
            </blockquote>
            {detail.char_offset_start != null && detail.char_offset_end != null && (
              <p className={styles.offset}>
                文本偏移：{detail.char_offset_start}–{detail.char_offset_end}
                （后端返回的子块内偏移，不是全文偏移或 PDF 高亮坐标）
              </p>
            )}
          </section>

          <section aria-labelledby="citation-preview-heading">
            <h3 id="citation-preview-heading" className={styles.sectionTitleSmall}>
              <FileText size={16} aria-hidden="true" />
              来源预览与定位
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
                        : '后端未提供页码，从第 1 页开始，仅可手动翻阅'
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
                    ? `该引用来自非 PDF 资料（${ext.toUpperCase()}）。仅按后端返回的章节/段落与原文摘录定位，不虚构页码、PDF 坐标或高亮矩形。`
                    : '后端未提供文件类型；仅按后端返回的章节/段落与原文摘录核对，不虚构页码、PDF 坐标或高亮矩形。'}
                </p>
                <Button
                  icon={<ExternalLink size={14} aria-hidden="true" />}
                  href={externalUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  打开来源文件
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
                <p>
                  Mock 样例没有提供可供 PDF.js 读取的原始课件；可打开内置的英文演示样张，验证 PDF.js
                  的加载、翻页、页码跳转与缩放能力。该演示件与 Mock 引用不是同一来源文件。
                </p>
                {!showMockPdf ? (
                  <Button onClick={() => setShowMockPdf(true)}>
                    打开 PDF.js 演示样张（非引用原文）
                  </Button>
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
                  ? '后端未提供来源文件可用性，页面没有尝试打开或渲染原文件；上述来源原文摘录仅用于核对。'
                  : availability === 'available' && !fileUrl
                    ? '后端未提供 file_url，无法打开或渲染原文件；上述来源原文摘录仅用于核对。'
                    : fileTargetMismatch
                      ? '来源文件地址没有精确绑定该引用的版本，已拒绝打开；没有改用当前版本文件。上述来源原文摘录仅用于核对。'
                      : '因为引用已失效或来源文件不可用，无法打开原文件或渲染 PDF；上述来源原文摘录仅用于核对。'}
              </p>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}
