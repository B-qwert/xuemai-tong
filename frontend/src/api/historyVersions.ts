/** 从真实资料与版本接口读取历史范围候选；仅在显式打开版本范围选择时调用。 */

import { toApiError } from '@/api/client';
import { listAllDocumentVersions, listAllDocuments } from '@/api/documents';
import type { ApiError } from '@/types/api';
import type { ChatFilters } from '@/types/chat';
import type {
  HistoryVersionCatalog,
  HistoryVersionDocumentFailure,
  HistoryVersionOption,
  HistoryVersionRole,
} from '@/types/history';
import type { DocumentListItem, DocumentVersionSummary } from '@/types/library';
import { DOC_STATUS_LABEL } from '@/utils/labels';

function versionUnavailableReason(version: DocumentVersionSummary): string | null {
  if (version.deleted_at) return '版本已删除，不可选';
  if (version.is_available === false) return '后端标记版本不可用，不可选';
  if (version.status !== 'ready') {
    return `版本未就绪（${DOC_STATUS_LABEL[version.status] ?? version.status}），不可选`;
  }
  return null;
}

function toOption(
  doc: DocumentListItem,
  version: DocumentVersionSummary,
  role: HistoryVersionRole,
): HistoryVersionOption {
  const statusReason = versionUnavailableReason(version);
  const roleReason = role === 'unknown' ? '当前版本标记缺失，无法确认版本归属，不可选' : null;
  return {
    document_id: doc.id,
    document_title: doc.title,
    course_id: doc.course_id ?? null,
    course_name: doc.course_name ?? null,
    semester_id: doc.semester_id ?? null,
    semester_name: doc.semester_name ?? null,
    doc_type: doc.doc_type ?? null,
    version_id: version.id,
    version_no: version.version_no,
    file_name: version.file_name,
    file_ext: version.file_ext,
    status: version.status,
    created_at: version.created_at ?? null,
    ready_at: version.ready_at ?? null,
    role,
    selectable: roleReason === null && statusReason === null,
    unavailable_reason: roleReason ?? statusReason,
  };
}

export function buildHistoryVersionOptions(
  docs: DocumentListItem[],
  versionsByDocument: Map<string, DocumentVersionSummary[]>,
): HistoryVersionOption[] {
  const options: HistoryVersionOption[] = [];
  for (const doc of docs) {
    if (doc.deleted_at) continue;
    const currentVersionId = doc.current_version?.id ?? null;
    const versions = versionsByDocument.get(doc.id) ?? [];
    for (const version of versions) {
      const role: HistoryVersionRole =
        currentVersionId === null
          ? 'unknown'
          : version.id === currentVersionId
            ? 'current'
            : 'historical';
      options.push(toOption(doc, version, role));
    }
  }
  const roleOrder: Record<HistoryVersionRole, number> = {
    current: 0,
    historical: 1,
    unknown: 2,
  };
  return options.sort(
    (a, b) =>
      roleOrder[a.role] - roleOrder[b.role] ||
      b.version_no - a.version_no ||
      a.version_id.localeCompare(b.version_id),
  );
}

export async function loadHistoryVersionCatalog(
  filters: ChatFilters = {},
  signal?: AbortSignal,
): Promise<HistoryVersionCatalog> {
  const docTypeFilter = filters.doc_types?.length ? new Set(filters.doc_types) : null;
  // ChatPage 当前每一维只有一个学期/课程；把它们交给资料接口过滤，doc_types 在本地集合过滤。
  const docs = await listAllDocuments(
    {
      semester_id: filters.semester_ids?.[0],
      course_id: filters.course_ids?.[0],
    },
    { signal },
  );
  const activeDocs = docs.filter((doc) => !doc.deleted_at);
  const scopedDocs = docTypeFilter
    ? activeDocs.filter((doc) => docTypeFilter.has(doc.doc_type))
    : activeDocs;

  const versionsByDocument = new Map<string, DocumentVersionSummary[]>();
  const failedDocuments: HistoryVersionDocumentFailure[] = [];
  const batchSize = 4;
  for (let offset = 0; offset < scopedDocs.length; offset += batchSize) {
    if (signal?.aborted) throw { code: 'ABORTED', message: '请求已取消。' } satisfies ApiError;
    const batch = scopedDocs.slice(offset, offset + batchSize);
    const results = await Promise.allSettled(
      batch.map(async (doc) => ({
        doc,
        versions: await listAllDocumentVersions(doc.id, { signal }),
      })),
    );
    for (let index = 0; index < results.length; index += 1) {
      const result = results[index];
      const doc = batch[index];
      if (!doc) continue;
      if (result?.status === 'fulfilled') {
        versionsByDocument.set(doc.id, result.value.versions);
        continue;
      }
      const error = toApiError(result?.reason);
      if (error.code === 'ABORTED') throw error;
      failedDocuments.push({
        document_id: doc.id,
        document_title: doc.title,
        message: `${error.code} · ${error.message}`,
      });
    }
  }
  return {
    options: buildHistoryVersionOptions(scopedDocs, versionsByDocument),
    failed_documents: failedDocuments,
  };
}
