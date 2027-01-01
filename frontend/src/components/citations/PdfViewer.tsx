/**
 * PDF.js 本地 worker 预览。
 * 只做后端真实页码的页级跳转、翻页、缩放、加载/失败处理；不伪造文本坐标或高亮。
 */

import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Input, Select, Tooltip } from 'antd';
import { ChevronLeft, ChevronRight, FileWarning, RefreshCw, ZoomIn, ZoomOut } from 'lucide-react';
import * as pdfjsLib from 'pdfjs-dist';
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

import { EmptyState, LoadingState } from '@/components/common/StateViews';
import {
  PDF_ERROR_TEXT,
  classifyPdfError,
  clampPage,
  nextPage,
  parsePageInput,
  previousPage,
  resolvePreviewUrl,
  normalizePdfText,
  findAllExactMatches,
  type PdfErrorKind,
} from '@/utils/pdf';
import type { PdfHighlightSegment } from '@/types/chat';

import styles from './PdfViewer.module.css';

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PdfViewerProps {
  fileUrl: string;
  initialPage?: number | null;
  fileLabel?: string;
  highlightSegments?: PdfHighlightSegment[];
  locationPrecision?: string;
  locationReason?: string | null;
  highlightComplete?: boolean;
}

interface HighlightState {
  kind: 'matched' | 'partial' | 'not_found' | 'unavailable' | 'unsupported' | 'idle';
  message: string;
}

interface NormalizedCharPosition {
  node: Text;
  start: number;
  end: number;
}

function buildNormalizedLayerText(textDivs: HTMLElement[]): {
  text: string;
  positions: NormalizedCharPosition[];
} {
  let text = '';
  const positions: NormalizedCharPosition[] = [];
  for (const div of textDivs) {
    const walker = document.createTreeWalker(div, NodeFilter.SHOW_TEXT);
    let current = walker.nextNode();
    while (current) {
      const node = current as Text;
      const value = node.nodeValue ?? '';
      let offset = 0;
      while (offset < value.length) {
        const codePoint = value.codePointAt(offset);
        if (codePoint === undefined) break;
        const width = codePoint > 0xffff ? 2 : 1;
        const normalized = normalizePdfText(value.slice(offset, offset + width));
        for (const char of Array.from(normalized)) {
          text += char;
          positions.push({ node, start: offset, end: offset + width });
        }
        offset += width;
      }
      current = walker.nextNode();
    }
  }
  return { text, positions };
}

function addHighlightBoxes(
  textDivs: HTMLElement[],
  segmentText: string,
  highlightLayer: HTMLDivElement,
): number {
  const { text, positions } = buildNormalizedLayerText(textDivs);
  const starts = findAllExactMatches(text, segmentText);
  if (starts.length === 0) return 0;
  const layerRect = highlightLayer.getBoundingClientRect();
  const normalizedLength = normalizePdfText(segmentText).length;
  let boxes = 0;
  for (const start of starts) {
    const endIndex = start + normalizedLength - 1;
    const first = positions[start];
    const last = positions[endIndex];
    if (!first || !last) continue;
    const range = document.createRange();
    range.setStart(first.node, first.start);
    range.setEnd(last.node, last.end);
    for (const rect of Array.from(range.getClientRects())) {
      if (rect.width <= 0 || rect.height <= 0) continue;
      const box = document.createElement('div');
      box.className = styles.highlightBox ?? '';
      box.dataset.pdfHighlight = 'true';
      box.style.left = `${rect.left - layerRect.left}px`;
      box.style.top = `${rect.top - layerRect.top}px`;
      box.style.width = `${rect.width}px`;
      box.style.height = `${rect.height}px`;
      highlightLayer.appendChild(box);
      boxes += 1;
    }
  }
  return boxes;
}

const ZOOM_OPTIONS = [75, 100, 125, 150, 200];

export function PdfViewer({
  fileUrl,
  initialPage = 1,
  fileLabel,
  highlightSegments = [],
  locationPrecision = 'not_applicable',
  locationReason = null,
  highlightComplete = false,
}: PdfViewerProps): React.ReactElement {
  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [totalPages, setTotalPages] = useState(0);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageInput, setPageInput] = useState(String(initialPage ?? 1));
  const [pageNotice, setPageNotice] = useState<string | null>(null);
  const [zoom, setZoom] = useState(100);
  const [loading, setLoading] = useState(true);
  const [errorKind, setErrorKind] = useState<PdfErrorKind | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);
  const [rendering, setRendering] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [highlightState, setHighlightState] = useState<HighlightState>({
    kind: 'idle',
    message: '',
  });
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const textLayerRef = useRef<HTMLDivElement>(null);
  const highlightLayerRef = useRef<HTMLDivElement>(null);
  const textLayerInstanceRef = useRef<InstanceType<typeof pdfjsLib.TextLayer> | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const renderTaskRef = useRef<RenderTask | null>(null);
  const pdfDocRef = useRef<PDFDocumentProxy | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // 加载 PDF：传递 AbortSignal，卸载或文件改变时销毁 loadingTask / 文档。
  useEffect(() => {
    if (!fileUrl) {
      setErrorKind('not_found');
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setErrorKind(null);
    setRenderError(null);
    setPdfDoc(null);
    setTotalPages(0);
    setPageNotice(null);
    setHighlightState({ kind: 'idle', message: '' });
    const absoluteUrl = resolvePreviewUrl(fileUrl);
    const loadingTask = pdfjsLib.getDocument({ url: absoluteUrl });
    loadingTask.promise.then(
      (doc) => {
        if (cancelled) {
          void doc.destroy();
          return;
        }
        pdfDocRef.current = doc;
        setPdfDoc(doc);
        setTotalPages(doc.numPages);
        const requested = initialPage ?? 1;
        const target = clampPage(requested, doc.numPages);
        if (requested > doc.numPages) {
          setPageNotice(`请求页码 ${requested} 超出文档总页数，已显示第 ${doc.numPages} 页。`);
        }
        setPageNumber(target);
        setPageInput(String(target));
        setLoading(false);
      },
      (error: unknown) => {
        if (cancelled) return;
        console.error('[PDF] 加载失败', classifyPdfError(error));
        setErrorKind(classifyPdfError(error));
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
      renderTaskRef.current?.cancel();
      void loadingTask.destroy();
      const current = pdfDocRef.current;
      pdfDocRef.current = null;
      if (current) void current.destroy();
    };
  }, [fileUrl, initialPage, reloadKey]);

  // 按当前页码与缩放渲染到 canvas；取消过期的渲染任务，避免旧页覆盖新页。
  useEffect(() => {
    if (!pdfDoc || totalPages === 0) return;
    let cancelled = false;
    let task: RenderTask | null = null;
    let textLayerInstance: InstanceType<typeof pdfjsLib.TextLayer> | null = null;
    const render = async (): Promise<void> => {
      setRendering(true);
      setRenderError(null);
      try {
        const page = await pdfDoc.getPage(pageNumber);
        if (cancelled) return;
        const canvas = canvasRef.current;
        if (!canvas) return;
        const context = canvas.getContext('2d');
        if (!context) {
          setRenderError('当前浏览器无法创建 2D 画布，不能显示 PDF。');
          setRendering(false);
          return;
        }
        renderTaskRef.current?.cancel();
        const baseViewport = page.getViewport({ scale: 1 });
        const containerWidth = scrollRef.current?.clientWidth ?? 620;
        const fitScale = Math.min(1.5, Math.max(0.45, (containerWidth - 32) / baseViewport.width));
        const viewport = page.getViewport({ scale: fitScale * (zoom / 100) });
        const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.floor(viewport.width * pixelRatio);
        canvas.height = Math.floor(viewport.height * pixelRatio);
        canvas.style.width = `${Math.floor(viewport.width)}px`;
        canvas.style.height = `${Math.floor(viewport.height)}px`;
        task = page.render({
          canvasContext: context,
          viewport,
          transform: pixelRatio !== 1 ? [pixelRatio, 0, 0, pixelRatio, 0, 0] : undefined,
        });
        renderTaskRef.current = task;
        await task.promise;
        const textLayerDiv = textLayerRef.current;
        const highlightLayer = highlightLayerRef.current;
        if (textLayerDiv && highlightLayer && !cancelled) {
          textLayerInstanceRef.current?.cancel();
          textLayerDiv.replaceChildren();
          highlightLayer.replaceChildren();
          const pageSegments = highlightSegments.filter(
            (segment) => segment.page_no === pageNumber,
          );
          const segmentPages = Array.from(
            new Set(highlightSegments.map((segment) => segment.page_no)),
          ).sort((left, right) => left - right);
          let textContent = null;
          try {
            textContent = await page.getTextContent();
          } catch {
            if (!cancelled) {
              setHighlightState({
                kind: 'unsupported',
                message: '该页文本层读取失败，已保留真实页码定位，无法执行精确高亮。',
              });
            }
          }
          if (cancelled) return;
          const hasText =
            textContent !== null &&
            textContent.items.some(
              (item) => 'str' in item && Boolean((item as { str?: string }).str?.trim()),
            );
          if (textContent !== null && !hasText) {
            setHighlightState({
              kind: 'unsupported',
              message: '该页没有可用的 PDF 文本层，保留页级定位，无法执行精确高亮。',
            });
          } else if (textContent !== null) {
            textLayerDiv.style.setProperty('--scale-factor', String(viewport.scale));
            const layer = new pdfjsLib.TextLayer({
              textContentSource: textContent,
              container: textLayerDiv,
              viewport,
            });
            textLayerInstance = layer;
            textLayerInstanceRef.current = layer;
            await layer.render();
            if (cancelled) return;
            if (pageSegments.length === 0) {
              if (segmentPages.length > 0) {
                setHighlightState({
                  kind: 'partial',
                  message:
                    segmentPages.length > 1
                      ? `引用原文跨页，当前第 ${pageNumber} 页没有可匹配片段；已记录片段位于第 ${segmentPages.join('、')} 页，请翻页核对。`
                      : `当前查看第 ${pageNumber} 页；引用原文的精确定位片段位于第 ${segmentPages[0] ?? pageNumber} 页，请返回该页查看高亮与摘录。`,
                });
              } else {
                const degradedReason =
                  locationReason ??
                  (locationPrecision === 'not_applicable'
                    ? '后端未提供可匹配的原文片段'
                    : locationPrecision);
                setHighlightState({
                  kind: 'unavailable',
                  message: `后端未能提供可可靠精确匹配的原文片段（${degradedReason}）；已保留真实页码定位与引用摘录，未绘制猜测高亮。`,
                });
              }
            } else {
              let boxes = 0;
              for (const segment of pageSegments) {
                boxes += addHighlightBoxes(layer.textDivs, segment.text, highlightLayer);
              }
              if (boxes > 0) {
                const prefixOnly = !highlightComplete;
                const crossPage = segmentPages.length > 1;
                setHighlightState({
                  kind: 'matched',
                  message:
                    (prefixOnly
                      ? '已在当前页精确匹配并高亮引用原文前缀片段（未匹配全文，故不宣称完整高亮）。'
                      : '已在当前页精确匹配并高亮引用原文（依据 PDF.js 真实文本行几何计算，不是固定色块）。') +
                    (crossPage
                      ? `该引用跨页，当前仅在页内显示匹配片段；可翻到第 ${segmentPages.join('、')} 页查看。`
                      : ''),
                });
                requestAnimationFrame(() => {
                  highlightLayer
                    .querySelector<HTMLElement>('[data-pdf-highlight="true"]')
                    ?.scrollIntoView({ block: 'center', inline: 'nearest' });
                });
              } else {
                setHighlightState({
                  kind: 'not_found',
                  message: `在 PDF 第 ${pageNumber} 页文本层中未找到与引用片段完全一致的文本；已保留真实页码定位与摘录，未绘制模糊高亮。`,
                });
              }
            }
          }
        }
        if (!cancelled && mountedRef.current) {
          setRendering(false);
          renderTaskRef.current = null;
        }
      } catch (error) {
        if (cancelled) return;
        const name =
          typeof error === 'object' && error !== null && 'name' in error
            ? String((error as { name?: unknown }).name)
            : '';
        if (name === 'RenderingCancelledException') return;
        console.error('[PDF] 页面渲染失败', name || 'unknown');
        setRenderError('该页渲染失败，文件可能损坏或包含不支持的内容。');
        setRendering(false);
      }
    };
    void render();
    return () => {
      cancelled = true;
      task?.cancel();
      textLayerInstance?.cancel();
      if (textLayerInstanceRef.current === textLayerInstance) {
        textLayerInstanceRef.current = null;
      }
    };
  }, [
    pdfDoc,
    pageNumber,
    zoom,
    totalPages,
    highlightSegments,
    highlightComplete,
    locationPrecision,
    locationReason,
  ]);

  const goToPage = (target: number, preserveNotice = false): void => {
    if (totalPages === 0) return;
    const next = clampPage(target, totalPages);
    setPageNumber(next);
    setPageInput(String(next));
    if (!preserveNotice) setPageNotice(null);
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
  };

  const commitPageInput = (): void => {
    const parsed = parsePageInput(pageInput, totalPages);
    if (parsed === null) {
      setPageNotice(`请输入 1 到 ${totalPages} 之间的整数页码。`);
      return;
    }
    const requested = Number(pageInput.trim());
    const outOfRange = requested < 1 || requested > totalPages;
    if (outOfRange) {
      setPageNotice(`页码超出范围，已跳转到第 ${parsed} 页。`);
    } else {
      setPageNotice(null);
    }
    goToPage(parsed, outOfRange);
  };

  if (loading) {
    return (
      <div className={styles.stateBox}>
        <LoadingState label="正在加载 PDF 文件" rows={4} />
      </div>
    );
  }

  if (errorKind) {
    return (
      <div className={styles.stateBox} role="alert">
        <span className={styles.errorIcon} aria-hidden="true">
          <FileWarning size={26} />
        </span>
        <h3 className={styles.errorTitle}>PDF 预览不可用</h3>
        <p className={styles.errorText}>{PDF_ERROR_TEXT[errorKind]}</p>
        <Button
          icon={<RefreshCw size={14} aria-hidden="true" />}
          onClick={() => setReloadKey((value) => value + 1)}
        >
          重试加载
        </Button>
      </div>
    );
  }

  if (!pdfDoc || totalPages === 0) {
    return (
      <div className={styles.stateBox}>
        <EmptyState title="没有可预览的 PDF 页面" compact />
      </div>
    );
  }

  return (
    <div className={styles.viewer}>
      <div className={styles.toolbar} role="toolbar" aria-label="PDF 预览控制">
        <div className={styles.pageControls}>
          <Tooltip title="上一页">
            <Button
              size="small"
              icon={<ChevronLeft size={15} aria-hidden="true" />}
              aria-label="上一页"
              disabled={pageNumber <= 1}
              onClick={() => goToPage(previousPage(pageNumber, totalPages))}
            />
          </Tooltip>
          <label className={styles.pageLabel} htmlFor="pdf-page-input">
            页
          </label>
          <Input
            id="pdf-page-input"
            size="small"
            className={styles.pageInput}
            aria-label="当前页码"
            inputMode="numeric"
            value={pageInput}
            onChange={(event) => setPageInput(event.target.value.replace(/[^\d]/g, ''))}
            onPressEnter={commitPageInput}
          />
          <span className={styles.pageTotal}>/ {totalPages}</span>
          <Button size="small" onClick={commitPageInput}>
            跳转
          </Button>
          <Tooltip title="下一页">
            <Button
              size="small"
              icon={<ChevronRight size={15} aria-hidden="true" />}
              aria-label="下一页"
              disabled={pageNumber >= totalPages}
              onClick={() => goToPage(nextPage(pageNumber, totalPages))}
            />
          </Tooltip>
        </div>
        <div className={styles.zoomControls}>
          <Tooltip title="缩小 PDF">
            <Button
              size="small"
              icon={<ZoomOut size={15} aria-hidden="true" />}
              aria-label="缩小 PDF"
              disabled={zoom <= 50}
              onClick={() => setZoom((value) => Math.max(50, value - 25))}
            />
          </Tooltip>
          <Select<number>
            size="small"
            aria-label="PDF 缩放比例"
            value={zoom}
            className={styles.zoomSelect}
            options={ZOOM_OPTIONS.map((value) => ({ value, label: `${value}%` }))}
            onChange={setZoom}
          />
          <Tooltip title="放大 PDF">
            <Button
              size="small"
              icon={<ZoomIn size={15} aria-hidden="true" />}
              aria-label="放大 PDF"
              disabled={zoom >= 250}
              onClick={() => setZoom((value) => Math.min(250, value + 25))}
            />
          </Tooltip>
        </div>
      </div>

      {fileLabel && <div className={styles.fileLabel}>{fileLabel}</div>}
      {pageNotice && (
        <Alert
          className={styles.notice}
          type="warning"
          showIcon
          message={pageNotice}
          closable
          onClose={() => setPageNotice(null)}
        />
      )}
      {renderError && (
        <Alert
          className={styles.notice}
          type="error"
          showIcon
          message="页面渲染失败"
          description={renderError}
        />
      )}
      {highlightState.kind !== 'idle' && (
        <Alert
          className={styles.notice}
          type={highlightState.kind === 'matched' ? 'success' : 'warning'}
          showIcon
          message="PDF 原文匹配"
          description={highlightState.message}
        />
      )}
      <div className={styles.scrollArea} ref={scrollRef}>
        <div className={styles.canvasWrap}>
          <div className={styles.pageStage}>
            <canvas
              ref={canvasRef}
              className={styles.canvas}
              aria-label={`PDF 第 ${pageNumber} 页，共 ${totalPages} 页${rendering ? '，正在渲染' : ''}`}
            />
            <div ref={textLayerRef} className={styles.textLayer} aria-hidden="true" />
            <div ref={highlightLayerRef} className={styles.highlightLayer} aria-hidden="true" />
            {rendering && (
              <div className={styles.renderingBadge} role="status">
                正在渲染第 {pageNumber} 页…
              </div>
            )}
          </div>
        </div>
      </div>
      <p className={styles.footnote}>
        优先按 PDF.js 真实文本层精确匹配 quote
        并高亮；无法可靠匹配时保留真实页码、引用摘录与明确降级提示，不绘制固定位置或模糊猜测色块。
      </p>
    </div>
  );
}
