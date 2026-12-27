/** 引用版本归属与文件地址边界：只使用最终契约的权威字段，不从版本号/标题猜测。 */

import type { CitationDetail, CitationSummary } from '@/types/chat';
import type { HistoryVersionRole } from '@/types/history';
import { API_BASE_URL } from '@/config';
import { canAccessCitationFile } from '@/utils/chatTrust';

export interface CitationVersionResolution {
  role: HistoryVersionRole;
  /** CitationSummary.is_current（顶层）或 CitationDetail.version.is_current（嵌套）。 */
  source: 'citation_summary' | 'citation_detail' | 'unknown';
  reason: string | null;
}

/**
 * 最终契约：true=当前版本，false=历史版本，null/缺失=未知。
 * 角色是后端读取时的当前关系，每次重新读引用详情都可能因新版本上传而变化。
 */
export function resolveCitationVersionRole(
  detail: CitationDetail | null | undefined,
): CitationVersionResolution {
  const value = detail?.version?.is_current;
  if (value === true) return { role: 'current', source: 'citation_detail', reason: null };
  if (value === false) return { role: 'historical', source: 'citation_detail', reason: null };
  return {
    role: 'unknown',
    source: 'unknown',
    reason:
      value === null
        ? '后端返回 version.is_current=null，无法确认当前或历史版本。'
        : '旧接口未提供嵌套 version.is_current，版本角色未知。',
  };
}

/** SSE citation / 引用摘要里的 is_current 位于顶层，与 CitationDetail 嵌套字段分别读取。 */
export function resolveCitationSummaryRole(
  summary: Pick<CitationSummary, 'is_current'> | null | undefined,
): CitationVersionResolution {
  const value = summary?.is_current;
  if (value === true) return { role: 'current', source: 'citation_summary', reason: null };
  if (value === false) return { role: 'historical', source: 'citation_summary', reason: null };
  return {
    role: 'unknown',
    source: 'unknown',
    reason:
      value === null
        ? '后端返回引用摘要 is_current=null，无法确认当前或历史版本。'
        : '旧引用事件未提供 is_current，版本角色未知。',
  };
}

/**
 * 只接受与引用 document_id + version_id 精确对应、且来源可信的版本文件路径。
 * 相对路径必须精确为 /api/v1/documents/{doc}/versions/{ver}/file（可带 API 前缀）；
 * 绝对 URL 必须与当前页面或配置的 API_BASE_URL 同源，不能因路径相似放行外部域名。
 * 历史引用绝不把 file_url 替换成当前资料文件，也不自行重拼 URL。
 */
export function citationFileTargetsVersion(detail: CitationDetail | null | undefined): boolean {
  const documentId = detail?.document?.id;
  const versionId = detail?.version?.id;
  const fileUrl = detail?.file_url;
  if (!documentId || !versionId || !fileUrl) return false;
  const trustedOrigins = new Set<string>();
  if (typeof window !== 'undefined' && window.location.origin) {
    trustedOrigins.add(window.location.origin);
  }
  try {
    const apiOrigin = new URL(API_BASE_URL, trustedOrigins.values().next().value).origin;
    if (apiOrigin !== 'null') trustedOrigins.add(apiOrigin);
  } catch {
    // API_BASE_URL 可能是非标准值；此时只允许明确的相对 API 路径。
  }
  // 反斜杠在不同 URL 解析器中可能等价于路径分隔符，协议相对 URL 可能指向外部主机。
  if (fileUrl.startsWith('//') || fileUrl.includes('\\')) return false;
  const isAbsolute = /^[a-zA-Z][a-zA-Z\d+.-]*:/.test(fileUrl);
  if (!isAbsolute && !fileUrl.startsWith('/')) return false;
  let parsed: URL;
  try {
    parsed = isAbsolute
      ? new URL(fileUrl)
      : new URL(fileUrl, trustedOrigins.values().next().value ?? 'http://xuemai.local');
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
    if (parsed.username || parsed.password) return false;
    if (isAbsolute && !trustedOrigins.has(parsed.origin)) return false;
  } catch {
    return false;
  }
  try {
    const segments = parsed.pathname
      .split('/')
      .filter(Boolean)
      .map((segment) => decodeURIComponent(segment));
    for (let index = 0; index < segments.length; index += 1) {
      if (
        segments[index] === 'api' &&
        segments[index + 1] === 'v1' &&
        segments[index + 2] === 'documents' &&
        segments[index + 3] === documentId &&
        segments[index + 4] === 'versions' &&
        segments[index + 5] === versionId &&
        segments[index + 6] === 'file' &&
        index + 7 === segments.length
      ) {
        return true;
      }
    }
    return false;
  } catch {
    return false;
  }
}

export function canOpenCitationVersionFile(detail: CitationDetail | null | undefined): boolean {
  return canAccessCitationFile(detail) && citationFileTargetsVersion(detail);
}
