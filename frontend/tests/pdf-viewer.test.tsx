/** PDF.js 页码跳转/翻页/缩放/错误状态与资源清理；PDF 库以可控 mock 替代。 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { PdfViewer } from '@/components/citations/PdfViewer';
import {
  classifyPdfError,
  clampPage,
  findAllExactMatches,
  nextPage,
  normalizePdfText,
  parsePageInput,
  previousPage,
  resolvePreviewUrl,
} from '@/utils/pdf';

const mocks = vi.hoisted(() => ({
  getDocument: vi.fn(),
  getPage: vi.fn(),
  render: vi.fn(),
  cancel: vi.fn(),
  getViewport: vi.fn(({ scale }: { scale: number }) => ({
    width: 600 * scale,
    height: 800 * scale,
  })),
  destroy: vi.fn(() => Promise.resolve()),
  loadingTaskDestroy: vi.fn(() => Promise.resolve()),
}));

vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: { workerSrc: '' },
  getDocument: mocks.getDocument,
}));
vi.mock('pdfjs-dist/build/pdf.worker.min.mjs?url', () => ({
  default: '/assets/mock-pdf-worker.js',
}));

let originalGetContext: typeof HTMLCanvasElement.prototype.getContext;

function installPdf(numPages = 4): void {
  mocks.getPage.mockImplementation(async (page: number) => ({
    pageNumber: page,
    getViewport: mocks.getViewport,
    render: mocks.render,
  }));
  mocks.render.mockImplementation(() => ({ promise: Promise.resolve(), cancel: mocks.cancel }));
  mocks.loadingTaskDestroy.mockResolvedValue(undefined);
  mocks.destroy.mockResolvedValue(undefined);
  mocks.getDocument.mockImplementation(() => ({
    promise: Promise.resolve({ numPages, getPage: mocks.getPage, destroy: mocks.destroy }),
    destroy: mocks.loadingTaskDestroy,
  }));
}

beforeAll(() => {
  originalGetContext = HTMLCanvasElement.prototype.getContext;
  Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
    configurable: true,
    value: vi.fn(() => ({})),
  });
});

afterAll(() => {
  Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
    configurable: true,
    value: originalGetContext,
  });
});

beforeEach(() => {
  vi.clearAllMocks();
  installPdf(4);
});

describe('PDF 页码纯逻辑与错误分类', () => {
  it('页码钳制、上一页、下一页与输入解析', () => {
    expect(clampPage(0, 4)).toBe(1);
    expect(clampPage(9, 4)).toBe(4);
    expect(clampPage(2.9, 4)).toBe(2);
    expect(clampPage(1, 0)).toBe(1);
    expect(previousPage(1, 4)).toBe(1);
    expect(nextPage(4, 4)).toBe(4);
    expect(nextPage(2, 4)).toBe(3);
    expect(parsePageInput(' 3 ', 4)).toBe(3);
    expect(parsePageInput('99', 4)).toBe(4);
    expect(parsePageInput('abc', 4)).toBeNull();
    expect(parsePageInput('2.5', 4)).toBeNull();
    expect(parsePageInput('', 4)).toBeNull();
  });

  it('区分 404、403、410、密码保护、损坏与网络错误', () => {
    expect(classifyPdfError({ status: 404 })).toBe('not_found');
    expect(classifyPdfError({ status: 403 })).toBe('forbidden');
    expect(classifyPdfError({ status: 410 })).toBe('file_missing');
    expect(classifyPdfError({ name: 'PasswordException' })).toBe('password');
    expect(classifyPdfError({ name: 'InvalidPDFException' })).toBe('invalid');
    expect(classifyPdfError(new TypeError('Failed to fetch'))).toBe('network');
    expect(classifyPdfError(new Error('other'))).toBe('unknown');
  });

  it('相对 file_url 解析为当前 origin 的绝对地址，不重复拼接 /api/v1', () => {
    expect(resolvePreviewUrl('/api/v1/documents/d/versions/v/file', 'http://127.0.0.1:5174')).toBe(
      'http://127.0.0.1:5174/api/v1/documents/d/versions/v/file',
    );
    expect(resolvePreviewUrl('https://files.example.test/a.pdf', 'http://x')).toBe(
      'https://files.example.test/a.pdf',
    );
  });

  it('R2：quote 归一化保留中文并移除空白/零宽字符', () => {
    expect(normalizePdfText(' 梯度\u00a0下降\n法\u200b ')).toBe('梯度下降法');
    expect(normalizePdfText('Ｇradient  Descent')).toBe('GradientDescent');
    expect(normalizePdfText('')).toBe('');
  });

  it('R2：仅在归一化文本完全一致时返回所有匹配位置（含重复）', () => {
    expect(findAllExactMatches('Alpha Beta AlphaBeta', 'AlphaBeta')).toEqual([0, 9]);
    expect(findAllExactMatches('梯度 下降与学习率', '梯度下降')).toEqual([0]);
    expect(findAllExactMatches('abc def', 'abc xyz')).toEqual([]);
    expect(findAllExactMatches('abc', '')).toEqual([]);
  });
});

describe('PdfViewer 页码跳转与缩放', () => {
  it('从 initialPage 打开真实页码，可上一页/下一页/输入跳转并钳制越界', async () => {
    const user = userEvent.setup();
    render(
      <PdfViewer
        fileUrl="/api/v1/documents/doc_test/versions/ver_test/file"
        initialPage={3}
        fileLabel="来源资料 · v1 · 第 3 页"
      />,
    );
    const input = await screen.findByLabelText('当前页码');
    await waitFor(() => expect(input).toHaveValue('3'));
    expect(mocks.getDocument).toHaveBeenCalledWith({
      url: expect.stringContaining('/api/v1/documents/doc_test/versions/ver_test/file'),
    });
    await waitFor(() => expect(mocks.getPage).toHaveBeenCalledWith(3));
    expect(screen.getByText('/ 4')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '下一页' }));
    await waitFor(() => expect(input).toHaveValue('4'));
    await waitFor(() => expect(mocks.getPage).toHaveBeenLastCalledWith(4));
    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: '上一页' }));
    await waitFor(() => expect(input).toHaveValue('3'));

    await user.clear(input);
    await user.type(input, '2');
    await user.click(screen.getByRole('button', { name: /跳\s*转/ }));
    await waitFor(() => expect(input).toHaveValue('2'));
    await waitFor(() => expect(mocks.getPage).toHaveBeenLastCalledWith(2));

    await user.clear(input);
    await user.type(input, '99');
    await user.click(screen.getByRole('button', { name: /跳\s*转/ }));
    expect(await screen.findByText(/页码超出范围，已跳转到第 4 页/)).toBeInTheDocument();
    await waitFor(() => expect(input).toHaveValue('4'));
  });

  it('缩放控件改变渲染视口比例', async () => {
    const user = userEvent.setup();
    render(<PdfViewer fileUrl="/api/v1/documents/d/versions/v/file" initialPage={1} />);
    await screen.findByLabelText('当前页码');
    await waitFor(() => expect(mocks.render).toHaveBeenCalled());
    const before = mocks.render.mock.calls.length;
    await user.click(screen.getByRole('button', { name: '放大 PDF' }));
    expect(await screen.findByText('125%')).toBeInTheDocument();
    await waitFor(() => expect(mocks.render.mock.calls.length).toBeGreaterThan(before));
    await user.click(screen.getByRole('button', { name: '缩小 PDF' }));
    expect(await screen.findByText('100%')).toBeInTheDocument();
  });

  it('卸载时取消渲染任务并销毁 loadingTask 与 PDF 文档', async () => {
    const view = render(
      <PdfViewer fileUrl="/api/v1/documents/d/versions/v/file" initialPage={1} />,
    );
    await screen.findByLabelText('当前页码');
    await waitFor(() => expect(mocks.getPage).toHaveBeenCalled());
    view.unmount();
    expect(mocks.cancel).toHaveBeenCalled();
    expect(mocks.loadingTaskDestroy).toHaveBeenCalled();
    expect(mocks.destroy).toHaveBeenCalled();
  });

  it('404 来源文件显示明确的不可用提示与重试按钮', async () => {
    mocks.getDocument.mockImplementation(() => ({
      promise: Promise.reject({ status: 404 }),
      destroy: mocks.loadingTaskDestroy,
    }));
    render(<PdfViewer fileUrl="/api/v1/documents/missing/versions/v/file" initialPage={1} />);
    expect(await screen.findByText('PDF 预览不可用')).toBeInTheDocument();
    expect(screen.getByText(/未找到来源文件（404）/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '重试加载' })).toBeInTheDocument();
  });
});
