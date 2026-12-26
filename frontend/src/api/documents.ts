import { API_BASE_URL } from '@/config';
import { apiRequest, isAbortedError } from '@/api/client';
import type { Paginated } from '@/types/api';
import type {
  Chunk,
  DocumentCitationItem,
  DocumentDetail,
  DocumentListItem,
  DocumentQuery,
  DocumentStatus,
  DocumentUpdate,
  DocumentVersionSummary,
  ReindexResponse,
  Task,
  UploadMeta,
  UploadResponse,
} from '@/types/library';
import { normalizeTask } from '@/utils/task';
import { mergeDocumentVersions } from '@/utils/version';

function progressHandler(
  onProgress?: (percent: number) => void,
): ((event: { loaded: number; total?: number }) => void) | undefined {
  if (!onProgress) return undefined;
  return ({ loaded, total }) => {
    // 只有浏览器提供了总字节数时才计算上传百分比；不伪造上传进度。
    if (total && total > 0) {
      onProgress(Math.min(100, Math.round((loaded / total) * 100)));
    }
  };
}

function normalizeUploadResponse(response: UploadResponse): UploadResponse {
  return {
    ...response,
    task: response.task ? normalizeTask(response.task) : null,
  };
}

export function listDocuments(
  params: DocumentQuery = {},
  signal?: AbortSignal,
): Promise<Paginated<DocumentListItem>> {
  return apiRequest<Paginated<DocumentListItem>>({
    url: '/documents',
    params: { ...params },
    signal,
  });
}

/** 逐页读取全部资料；循环以第一页 total_pages 为准，不凭 total 拼造缺失资料。 */
export async function listAllDocuments(
  params: Omit<DocumentQuery, 'page' | 'page_size'> = {},
  options: { pageSize?: number; signal?: AbortSignal } = {},
): Promise<DocumentListItem[]> {
  const pageSize = Math.max(1, Math.min(100, Math.trunc(options.pageSize ?? 100)));
  const first = await listDocuments({ ...params, page: 1, page_size: pageSize }, options.signal);
  const byId = new Map<string, DocumentListItem>();
  for (const doc of first.items) byId.set(doc.id, doc);
  let totalPages = Math.max(1, first.total_pages || 1);
  for (let page = 2; page <= totalPages; page += 1) {
    const current = await listDocuments({ ...params, page, page_size: pageSize }, options.signal);
    if (current.items.length === 0) break;
    for (const doc of current.items) byId.set(doc.id, doc);
    totalPages = Math.max(totalPages, current.total_pages || 1);
  }
  return [...byId.values()];
}

export function getDocument(id: string, signal?: AbortSignal): Promise<DocumentDetail> {
  return apiRequest<DocumentDetail>({ url: `/documents/${encodeURIComponent(id)}`, signal });
}

/** PATCH DocumentUpdate：只提交 OpenAPI 允许的资料标题、类型和说明。 */
export function updateDocument(
  id: string,
  payload: DocumentUpdate,
  signal?: AbortSignal,
): Promise<DocumentListItem> {
  return apiRequest<DocumentListItem>({
    url: `/documents/${encodeURIComponent(id)}`,
    method: 'PATCH',
    data: payload,
    signal,
  });
}

export async function uploadDocument(
  file: File,
  meta: UploadMeta,
  onProgress?: (percent: number) => void,
  signal?: AbortSignal,
): Promise<UploadResponse> {
  const form = new FormData();
  form.append('file', file);
  form.append('course_id', meta.courseId);
  if (meta.title?.trim()) form.append('title', meta.title.trim());
  if (meta.doc_type) form.append('doc_type', meta.doc_type);
  if (meta.description?.trim()) form.append('description', meta.description.trim());
  const response = await apiRequest<UploadResponse>({
    url: '/documents/upload',
    method: 'POST',
    data: form,
    signal,
    timeout: 120_000,
    onUploadProgress: progressHandler(onProgress),
  });
  return normalizeUploadResponse(response);
}

/**
 * POST /documents/{id}/versions：新版本只提交 file（OpenAPI 的 multipart 定义），
 * 不复用新建资料接口，也不发送尚未确认的标题/类型字段。
 */
export async function uploadDocumentVersion(
  documentId: string,
  file: File,
  onProgress?: (percent: number) => void,
  signal?: AbortSignal,
): Promise<UploadResponse> {
  const form = new FormData();
  form.append('file', file);
  const response = await apiRequest<UploadResponse>({
    url: `/documents/${encodeURIComponent(documentId)}/versions`,
    method: 'POST',
    data: form,
    signal,
    timeout: 120_000,
    onUploadProgress: progressHandler(onProgress),
  });
  return normalizeUploadResponse(response);
}

export function listDocumentVersions(
  documentId: string,
  params: { page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<Paginated<DocumentVersionSummary>> {
  return apiRequest<Paginated<DocumentVersionSummary>>({
    url: `/documents/${encodeURIComponent(documentId)}/versions`,
    params: { ...params },
    signal,
  });
}

/**
 * 逐页读取版本列表并按 id 合并；循环以第一页 total_pages 为准，
 * 不假定单页一定包含所有历史版本，也不使用 version_no 生成假版本。
 */
export async function listAllDocumentVersions(
  documentId: string,
  options: { pageSize?: number; signal?: AbortSignal } = {},
): Promise<DocumentVersionSummary[]> {
  const pageSize = Math.max(1, Math.min(100, Math.trunc(options.pageSize ?? 100)));
  const first = await listDocumentVersions(
    documentId,
    { page: 1, page_size: pageSize },
    options.signal,
  );
  const byId = new Map<string, DocumentVersionSummary>();
  for (const version of first.items) byId.set(version.id, version);
  let totalPages = Math.max(1, first.total_pages || 1);
  for (let page = 2; page <= totalPages; page += 1) {
    const current = await listDocumentVersions(
      documentId,
      { page, page_size: pageSize },
      options.signal,
    );
    if (current.items.length === 0) break;
    for (const version of current.items) byId.set(version.id, version);
    totalPages = Math.max(totalPages, current.total_pages || 1);
  }
  return mergeDocumentVersions([...byId.values()]);
}

/**
 * 查询某个版本的明确索引状态：优先读取详情 include 的 versions/current_version，
 * 若详情未带版本信息再调用版本分页接口。查询失败返回 null（界面显示“尚未确认”），
 * 绝不从任务状态推导 ready。
 */
export async function getDocumentVersionStatus(
  documentId: string,
  versionId: string,
  signal?: AbortSignal,
): Promise<DocumentStatus | null> {
  let detail: DocumentDetail | null = null;
  try {
    detail = await getDocument(documentId, signal);
  } catch (error) {
    if (isAbortedError(error)) throw error;
    return null;
  }
  const detailVersion = detail.versions?.find((version) => version.id === versionId);
  if (detailVersion) return detailVersion.status;
  if (detail.current_version?.id === versionId) return detail.current_version.status;
  if (detail.current_version_id === versionId && detail.current_version) {
    return detail.current_version.status;
  }
  try {
    const versions = await listAllDocumentVersions(documentId, { signal });
    return versions.find((version) => version.id === versionId)?.status ?? null;
  } catch (error) {
    if (isAbortedError(error)) throw error;
    return null;
  }
}

export function listDocumentChunks(
  documentId: string,
  params: {
    version_id?: string;
    chunk_type?: 'parent' | 'child';
    page?: number;
    page_size?: number;
  } = {},
  signal?: AbortSignal,
): Promise<Paginated<Chunk>> {
  return apiRequest<Paginated<Chunk>>({
    url: `/documents/${encodeURIComponent(documentId)}/chunks`,
    params: { ...params },
    signal,
  });
}

export async function listDocumentTasks(
  documentId: string,
  params: { page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<Paginated<Task>> {
  const page = await apiRequest<Paginated<Task>>({
    url: `/documents/${encodeURIComponent(documentId)}/tasks`,
    params: { ...params },
    signal,
  });
  return { ...page, items: page.items.map(normalizeTask) };
}

export function listDocumentCitations(
  documentId: string,
  params: { valid_only?: boolean; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<Paginated<DocumentCitationItem>> {
  return apiRequest<Paginated<DocumentCitationItem>>({
    url: `/documents/${encodeURIComponent(documentId)}/citations`,
    params: { ...params },
    signal,
  });
}

export async function reindexDocument(
  documentId: string,
  versionId?: string,
  signal?: AbortSignal,
): Promise<ReindexResponse> {
  const result = await apiRequest<ReindexResponse>({
    url: `/documents/${encodeURIComponent(documentId)}/reindex`,
    method: 'POST',
    data: versionId ? { version_id: versionId } : {},
    signal,
  });
  return { ...result, task: normalizeTask(result.task) };
}

/**
 * 资料删除默认软删除（hard=false，不发送 hard 参数）；只有调用方显式传 true
 * 才会发出永久删除请求，本阶段 UI 不会传入 true。
 */
export function deleteDocument(documentId: string, hard = false): Promise<void> {
  return apiRequest<void>({
    url: `/documents/${encodeURIComponent(documentId)}`,
    method: 'DELETE',
    params: hard ? { hard: true } : undefined,
  });
}

/** 契约提供的版本原文件/预览 URL（不含任何认证令牌）。 */
export function versionFileUrl(documentId: string, versionId: string): string {
  const base = API_BASE_URL.replace(/\/$/, '');
  return `${base}/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/file`;
}
