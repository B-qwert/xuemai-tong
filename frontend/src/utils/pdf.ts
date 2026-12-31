/** PDF.js 预览的可测试纯逻辑。 */

import { API_BASE_URL } from '@/config';

export function clampPage(page: number, totalPages: number): number {
  if (!Number.isFinite(page) || totalPages <= 0) return 1;
  return Math.max(1, Math.min(Math.trunc(page), totalPages));
}

export function nextPage(page: number, totalPages: number): number {
  return clampPage(page + 1, totalPages);
}

export function previousPage(page: number, totalPages: number): number {
  return clampPage(page - 1, totalPages);
}

/** 解析输入框页码；非法内容返回 null，由界面保留原页码并给出提示。 */
export function parsePageInput(raw: string, totalPages: number): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) return null;
  return clampPage(parsed, totalPages);
}

export type PdfErrorKind =
  'not_found' | 'forbidden' | 'file_missing' | 'password' | 'invalid' | 'network' | 'unknown';

export const PDF_ERROR_TEXT: Record<PdfErrorKind, string> = {
  not_found: '未找到来源文件（404）。文件可能已被移动或删除。',
  forbidden: '没有读取该来源文件的权限（403）。',
  file_missing: '数据库中存在记录，但原始文件已缺失（410）。',
  password: '该 PDF 受密码保护，当前无法预览。',
  invalid: 'PDF 文件无法解析，可能已损坏或格式不受支持。',
  network: '无法连接来源文件服务，请检查网络后重试。',
  unknown: 'PDF 预览失败，请稍后重试。',
};

export function classifyPdfError(error: unknown): PdfErrorKind {
  if (typeof error === 'object' && error !== null) {
    const candidate = error as { status?: unknown; name?: unknown; message?: unknown };
    if (candidate.status === 404) return 'not_found';
    if (candidate.status === 403) return 'forbidden';
    if (candidate.status === 410) return 'file_missing';
    if (candidate.name === 'PasswordException') return 'password';
    if (candidate.name === 'InvalidPDFException') return 'invalid';
    const name = typeof candidate.name === 'string' ? candidate.name : '';
    if (name === 'MissingPDFException') return 'not_found';
    if (name === 'UnexpectedResponseException') return 'not_found';
    const message = typeof candidate.message === 'string' ? candidate.message.toLowerCase() : '';
    if (message.includes('password')) return 'password';
    if (message.includes('invalid pdf') || message.includes('invalidpdf')) return 'invalid';
    if (message.includes('failed to fetch') || message.includes('networkerror')) return 'network';
  }
  return 'unknown';
}

/** 把 API 返回的预览 URL 解析为当前页面可请求的绝对地址；不访问任何外部 CDN。 */
export function resolvePreviewUrl(fileUrl: string, origin?: string): string {
  if (/^https?:\/\//i.test(fileUrl)) return fileUrl;
  // 当 API 基址配置为独立后端地址时，相对 file_url（/api/v1/...）应指向同一 API origin，
  // 不能误请求前端静态站点 origin。默认同源 /api/v1 时保持相对路径解析。
  if (!origin && fileUrl.startsWith('/api/') && /^https?:\/\//i.test(API_BASE_URL)) {
    return new URL(fileUrl, API_BASE_URL).toString();
  }
  const base =
    origin ?? (typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1');
  return new URL(fileUrl, base).toString();
}

const IGNORED_PDF_CHARS = new Set(['\u00ad', '\u200b', '\u200c', '\u200d', '\ufeff']);

/** Mirrors backend normalize_pdf_text: NFKC + remove whitespace/zero-width. */
export function normalizePdfText(value: string): string {
  return Array.from((value ?? '').normalize('NFKC'))
    .filter((char) => !/\s/u.test(char) && !IGNORED_PDF_CHARS.has(char))
    .join('');
}

/** All exact normalized occurrences (overlaps included); no fuzzy fallback. */
export function findAllExactMatches(pageText: string, quote: string): number[] {
  const normalizedPage = normalizePdfText(pageText);
  const normalizedQuote = normalizePdfText(quote);
  if (!normalizedQuote) return [];
  const starts: number[] = [];
  let cursor = 0;
  while (cursor <= normalizedPage.length - normalizedQuote.length) {
    const found = normalizedPage.indexOf(normalizedQuote, cursor);
    if (found < 0) break;
    starts.push(found);
    cursor = found + 1;
  }
  return starts;
}
