import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { Alert, Button, Drawer, Tag } from 'antd';
import { BookOpen, ExternalLink, FileText, Info, ShieldAlert, ShieldCheck } from 'lucide-react';

import { getCitation } from '@/api/citations';
import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import type { CitationDetail, CitationSummary } from '@/types/chat';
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

function trustText(detail: CitationDetail): { label: string; tone: 'ok' | 'warn' | 'muted' } {
  if (detail.evidence_supported === true)
    return { label: '后端标记：引用合法性检查通过', tone: 'ok' };
  if (detail.evidence_supported === false)
    return { label: '后端标记：证据或引用未通过检查', tone: 'warn' };
  return { label: '后端未提供证据支持标记', tone: 'muted' };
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

  const isPdf = detail?.version?.file_ext?.toLowerCase() === 'pdf';
  const hasPreview = Boolean(detail?.is_valid && detail?.file_available && detail?.file_url);
  const fileUrl = detail?.file_url ?? null;
  const trust = detail ? trustText(detail) : null;
  const semanticLabel =
    detail?.semantic_support === undefined || detail.semantic_support === null
      ? '未核验（后端未提供 semantic_support 字段）'
      : detail.semantic_support === 'not_checked'
        ? '未核验（semantic_support=not_checked）'
        : `后端返回：${detail.semantic_support}（页面未独立核验）`;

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
              description="原资料可能已删除或引用不再有效。下面仍保留后端返回的引用快照，仅用于核对，不能当作当前答案证据。"
            />
          )}
          {detail.is_valid && !detail.file_available && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="来源文件当前不可用"
              description="引用记录仍被标记为有效，但后端没有提供可读取的来源文件；下面展示已返回的原文摘要。"
            />
          )}
          {mode === 'mock' && detail.is_valid && detail.file_available && (
            <Alert
              type="warning"
              showIcon
              icon={<Info size={18} aria-hidden="true" />}
              message="Mock 模式：文件预览接口未连接"
              description="引用元数据与来源文本来自仓库样例；页面不会去请求真实 PDF。可用下方按钮单独体验 PDF.js 演示样张，该样张不是本引用原文。"
            />
          )}
          {mode === 'real' && detail.is_valid && detail.file_available && !fileUrl && (
            <Alert
              type="warning"
              showIcon
              message="来源文件地址缺失"
              description="后端标记文件可用，但没有返回 file_url，因此无法打开来源预览。以下展示引用快照。"
            />
          )}

          <section aria-labelledby="citation-meta-heading">
            <h3 id="citation-meta-heading" className={styles.sectionTitle}>
              <span className={styles.citationNumber}>[{detail.citation_index}]</span>
              {detail.document?.title || citation?.document_title || '未命名资料'}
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
                    : '未提供'}
                </dd>
              </div>
              <div>
                <dt>来源位置</dt>
                <dd>
                  {detail.page_no ? `第 ${detail.page_no} 页` : '未提供可靠页码（页级定位不可用）'}
                </dd>
              </div>
              <div className={styles.metaWide}>
                <dt>章节 / 段落</dt>
                <dd>{detail.section_path || '后端未提供章节或段落路径'}</dd>
              </div>
              <div>
                <dt>引用合法性</dt>
                <dd>
                  {detail.is_valid ? (
                    <Tag color="success">引用合法</Tag>
                  ) : (
                    <Tag color="warning">引用已失效</Tag>
                  )}
                </dd>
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
                <dd className={styles.trustText}>{trust?.label}</dd>
              </div>
            </dl>
            <div className={styles.trustBox} aria-label="语义事实核验状态">
              <ShieldCheck size={16} aria-hidden="true" />
              <div>
                <strong>语义事实核验：{semanticLabel}</strong>
                <p>
                  引用 ID 合法、具有引用记录，不等于答案内容已被原文语义验证。is_valid
                  只表示引用可用性； 未提供语义核验结果时，必须按“未核验”理解。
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
              来源文本摘要（后端返回）
            </h3>
            <blockquote className={styles.quote}>
              {detail.quote || '后端没有返回来源文本摘要。'}
            </blockquote>
            {detail.char_offset_start != null && detail.char_offset_end != null && (
              <p className={styles.offset}>
                文本偏移：{detail.char_offset_start}–{detail.char_offset_end}（来源于引用详情；不是
                PDF 坐标）
              </p>
            )}
          </section>

          <section aria-labelledby="citation-preview-heading">
            <h3 id="citation-preview-heading" className={styles.sectionTitleSmall}>
              <FileText size={16} aria-hidden="true" />
              来源预览
            </h3>

            {detail.is_valid &&
              detail.file_available &&
              hasPreview &&
              mode === 'real' &&
              fileUrl &&
              isPdf && (
                <div className={styles.viewerWrap}>
                  <Suspense fallback={<LoadingState label="正在载入 PDF.js" rows={4} />}>
                    <PdfViewer
                      fileUrl={fileUrl}
                      initialPage={detail.page_no ?? 1}
                      fileLabel={`${detail.document?.title || '来源资料'} · v${detail.version?.version_no ?? '—'} · 第 ${detail.page_no ?? 1} 页`}
                    />
                  </Suspense>
                </div>
              )}

            {detail.is_valid &&
              detail.file_available &&
              hasPreview &&
              mode === 'real' &&
              !isPdf &&
              fileUrl && (
                <div className={styles.textSource}>
                  <p>
                    该引用来自非 PDF 资料（{detail.version?.file_ext?.toUpperCase() ?? '类型未知'}
                    ）。
                    依据当前契约，仅展示后端返回的章节/段落与来源文本摘要，不据此伪造精确定位或高亮。
                  </p>
                  <Button
                    icon={<ExternalLink size={14} aria-hidden="true" />}
                    href={resolvePreviewUrl(fileUrl)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    打开来源文件
                  </Button>
                </div>
              )}

            {mode === 'real' && hasPreview && isPdf && fileUrl && (
              <div className={styles.fileActions}>
                <Button
                  size="small"
                  icon={<ExternalLink size={13} aria-hidden="true" />}
                  href={resolvePreviewUrl(fileUrl)}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  在新窗口打开原文件
                </Button>
              </div>
            )}

            {mode === 'mock' && isPdf && detail.is_valid && (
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

            {(!detail.is_valid || !detail.file_available) && (
              <p className={styles.noPreview}>
                因为引用已失效或来源文件不可用，无法打开原文件或渲染
                PDF；上述来源文本快照仅用于核对。
              </p>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}
