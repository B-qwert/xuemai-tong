import type { DocumentVersionSummary } from '@/types/library';

/**
 * 合并版本列表：API 版本覆盖详情中的同名版本；仅补充详情独有的版本。
 * 以 id 去重，按 version_no 倒序，避免分页汇总产生重复或凭空版本。
 */
export function mergeDocumentVersions(
  apiVersions: DocumentVersionSummary[],
  detailVersions: DocumentVersionSummary[] = [],
): DocumentVersionSummary[] {
  const byId = new Map<string, DocumentVersionSummary>();
  for (const version of detailVersions) byId.set(version.id, version);
  for (const version of apiVersions) byId.set(version.id, version);
  return [...byId.values()].sort(
    (a, b) => b.version_no - a.version_no || b.created_at.localeCompare(a.created_at),
  );
}
