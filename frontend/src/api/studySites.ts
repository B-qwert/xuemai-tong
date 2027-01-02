/** 资料学习网页（study-sites）真实 API 封装。响应结构与 docs/contracts/openapi.yaml 一致。 */

import { API_BASE_URL } from '@/config';
import { apiRequest } from '@/api/client';
import type {
  StudySiteGenerationResponse,
  StudySiteImportResponse,
  StudySiteSummary,
} from '@/types/library';

/** 后端单次学习网页生成可能需要几十秒到数分钟（协作式超时上限 300 s）。 */
const STUDY_SITE_GENERATE_TIMEOUT = 310_000;

export function getDocumentStudySite(
  documentId: string,
  signal?: AbortSignal,
): Promise<StudySiteSummary> {
  return apiRequest<StudySiteSummary>({
    url: `/documents/${encodeURIComponent(documentId)}/study-site`,
    signal,
  });
}

/**
 * POST /documents/{id}/study-site：默认复用缓存（0 次模型调用）；
 * 只有显式 force=true 才绕过缓存重新生成。
 */
export function generateStudySite(
  documentId: string,
  options: { force?: boolean; signal?: AbortSignal } = {},
): Promise<StudySiteGenerationResponse> {
  return apiRequest<StudySiteGenerationResponse>({
    url: `/documents/${encodeURIComponent(documentId)}/study-site`,
    method: 'POST',
    data: options.force ? { force: true } : {},
    signal: options.signal,
    timeout: STUDY_SITE_GENERATE_TIMEOUT,
  });
}

/** 生成 / 打开学习网页的浏览器同源地址（页面是后端固定模板渲染的自包含离线 HTML）。 */
export function studySitePageUrl(siteId: string): string {
  const base = API_BASE_URL.replace(/\/$/, '');
  return `${base}/study-sites/${encodeURIComponent(siteId)}/page`;
}

/**
 * 下载学习包 ZIP（manifest.json + site.json + index.html + assets/）。
 * 不调用模型；文件名来自安全清洗后的标题。
 */
export async function exportStudySitePackage(siteId: string, title: string): Promise<void> {
  const blob = await apiRequest<Blob>({
    url: `/study-sites/${encodeURIComponent(siteId)}/export`,
    responseType: 'blob',
    timeout: 120_000,
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = studyPackageFilename(title);
  anchor.rel = 'noopener';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

/** 与后端 `safe_export_filename` 保持一致的安全清洗（下载属性不会包含路径分隔符）。 */
export function studyPackageFilename(title: string): string {
  const cleaned = [...title]
    .filter((char) => {
      const code = char.codePointAt(0) ?? 0;
      return code >= 32 && code !== 127 && !'\\/:*?"<>|'.includes(char);
    })
    .join('')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80)
    .replace(/[ .]+$/g, '');
  return `${cleaned || '学习网页'}-学习包.zip`;
}

/**
 * POST /study-sites/import：上传完整学习包 ZIP 并归入所选课程。
 * 后端完整校验 manifest / schema / 哈希 / 路径后幂等导入，永远 0 次模型调用。
 */
export async function importStudySitePackage(
  file: File,
  courseId: string,
  options: {
    onProgress?: (percent: number) => void;
    signal?: AbortSignal;
  } = {},
): Promise<StudySiteImportResponse> {
  const form = new FormData();
  form.append('file', file);
  form.append('course_id', courseId);
  return apiRequest<StudySiteImportResponse>({
    url: '/study-sites/import',
    method: 'POST',
    data: form,
    signal: options.signal,
    timeout: 120_000,
    onUploadProgress: ({ loaded, total }) => {
      if (options.onProgress && total && total > 0) {
        options.onProgress(Math.min(100, Math.round((loaded / total) * 100)));
      }
    },
  });
}

/** 显式重新生成已有学习网页（仅仍有 ready 原始文档的资料可成功）。 */
export function regenerateStudySite(siteId: string, signal?: AbortSignal): Promise<StudySiteGenerationResponse> {
  return apiRequest<StudySiteGenerationResponse>({
    url: `/study-sites/${encodeURIComponent(siteId)}/regenerate`,
    method: 'POST',
    data: {},
    signal,
    timeout: STUDY_SITE_GENERATE_TIMEOUT,
  });
}
