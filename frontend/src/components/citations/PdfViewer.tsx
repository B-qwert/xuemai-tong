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
  type PdfErrorKind,
} from '@/utils/pdf';

import styles from './PdfViewer.module.css';

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PdfViewerProps {
  fileUrl: string;
  initialPage?: number | null;
  fileLabel?: string;
}

const ZOOM_OPTIONS = [75, 100, 125, 150, 200];

export function PdfViewer({
  fileUrl,
  initialPage = 1,
  fileLabel,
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
  const canvasRef = useRef<HTMLCanvasElement>(null);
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
    };
  }, [pdfDoc, pageNumber, zoom, totalPages]);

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
      <div className={styles.scrollArea} ref={scrollRef}>
        <div className={styles.canvasWrap}>
          <canvas
            ref={canvasRef}
            className={styles.canvas}
            aria-label={`PDF 第 ${pageNumber} 页，共 ${totalPages} 页${rendering ? '，正在渲染' : ''}`}
          />
          {rendering && (
            <div className={styles.renderingBadge} role="status">
              正在渲染第 {pageNumber} 页…
            </div>
          )}
        </div>
      </div>
      <p className={styles.footnote}>
        当前按后端返回的真实页码进行页级定位；未伪造文本坐标或精确高亮。
      </p>
    </div>
  );
}
