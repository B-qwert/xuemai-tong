import type { AgentRun, CitationSummary } from '@/types/chat';
import type {
  HistoryScope,
  HistoryVersionOption,
  HistoryVersionRole,
  HistoryVersionSnapshot,
  RequestedHistoryScope,
  RequestFilters,
  RunScopeView,
} from '@/types/history';
import type { ChatFilters } from '@/types/chat';
import { formatDateTime } from '@/utils/format';
import { isRecord } from '@/types/api';

export type RequestedHistoryNormalization =
  { ok: true; scope: RequestedHistoryScope | null } | { ok: false; error: string };

export type HistoryScopeVerification = {
  state: 'confirmed' | 'unconfirmed' | 'mismatch';
  message: string;
};

export function currentOnlyScope(): HistoryScope {
  return { include_history: false, version_ids: [] };
}

export function cloneHistoryScope(scope: HistoryScope): HistoryScope {
  return { include_history: scope.include_history, version_ids: [...scope.version_ids] };
}

export function hasExplicitHistory(scope: HistoryScope | null | undefined): boolean {
  return Boolean(scope?.include_history === true && scope.version_ids.length > 0);
}

export function reasonCodeFromDetails(details: unknown): string | null {
  if (!isRecord(details)) return null;
  const value = details.reason_code ?? details.reason;
  return typeof value === 'string' && value.trim().length > 0 ? value : null;
}

/** 只按最终契约的真实错误码/reason_code 识别；不依赖第一轮临时 HISTORY_* 后端错误码。 */
export function isHistoryScopeRejection(code: string, details?: unknown): boolean {
  if (code === 'VERSION_NOT_FOUND' || code === 'DOCUMENT_NOT_FOUND') return true;
  if (code !== 'VALIDATION_ERROR') return false;
  return [
    'version_not_ready',
    'version_index_invalid',
    'version_out_of_scope',
    'scope_id_not_found',
  ].includes(reasonCodeFromDetails(details) ?? '');
}

function validHistoryId(value: unknown): value is string {
  return (
    typeof value === 'string' && value.length > 0 && value.length <= 200 && value.trim() === value
  );
}

function normalizeHistoryIds(value: unknown): { ok: true; ids: string[] } | { ok: false } {
  if (!Array.isArray(value)) return { ok: false };
  const ids: string[] = [];
  for (const item of value) {
    if (!validHistoryId(item)) return { ok: false };
    // 最终契约：重复 ID 可接受，首次出现顺序去重，不改变授权集合。
    if (!ids.includes(item)) ids.push(item);
  }
  return { ok: true, ids };
}

/**
 * 规范化一次用户明确选择的范围。返回 null 表示 current-only（线上省略历史字段）。
 * 空历史范围不会转成全库检索；重复 ID 只在前端按首次出现顺序去重。
 */
export function normalizeRequestedHistoryScope(
  history: RequestedHistoryScope | null | undefined,
): RequestedHistoryNormalization {
  if (history == null) return { ok: true, scope: null };
  if (history.include_history === true) {
    if (!Array.isArray(history.version_ids) || history.version_ids.length === 0) {
      return { ok: false, error: '显式历史范围必须包含至少一个有效 version_id；未发送请求。' };
    }
    const normalized = normalizeHistoryIds(history.version_ids);
    if (!normalized.ok || normalized.ids.length === 0) {
      return {
        ok: false,
        error: 'version_ids 含空字符串、首尾空白、超长项或非字符串；未发送请求。',
      };
    }
    const ids = normalized.ids;
    const seenSnapshots = new Set<string>();
    const snapshots: HistoryVersionSnapshot[] = [];
    for (const item of history.versions ?? []) {
      if (
        ids.includes(item.version_id) &&
        !seenSnapshots.has(item.version_id) &&
        typeof item.document_title === 'string' &&
        item.document_title.length > 0
      ) {
        seenSnapshots.add(item.version_id);
        snapshots.push(item);
      }
    }
    return {
      ok: true,
      scope: { include_history: true, version_ids: ids, versions: snapshots },
    };
  }
  if (history.include_history === false) {
    if (history.version_ids == null) return { ok: true, scope: null };
    if (!Array.isArray(history.version_ids)) {
      return { ok: false, error: 'version_ids 必须为数组或 null；已阻止本次请求。' };
    }
    if (history.version_ids.length > 0) {
      return {
        ok: false,
        error: '历史模式已关闭时不能携带 version_ids；已阻止本次请求。',
      };
    }
    return { ok: true, scope: null };
  }
  return { ok: false, error: 'include_history 必须为布尔值；已阻止本次请求。' };
}

/** 只有 include_history=true 且已有规范化非空版本列表时才产生线上请求字段。 */
export function historyWireFields(
  scope: HistoryScope | null | undefined,
): Pick<HistoryScope, 'include_history' | 'version_ids'> | Record<string, never> {
  if (!hasExplicitHistory(scope) || !scope) return {};
  return { include_history: true, version_ids: [...scope.version_ids] };
}

/** 规范化本地编辑中的普通过滤器；空数组表示未限定。 */
export function normalizeRequestFilters(filters?: ChatFilters | null): RequestFilters {
  return {
    semester_ids: [...(filters?.semester_ids ?? [])].filter(
      (item): item is string => typeof item === 'string',
    ),
    course_ids: [...(filters?.course_ids ?? [])].filter(
      (item): item is string => typeof item === 'string',
    ),
    doc_types: [...(filters?.doc_types ?? [])],
  };
}

/** RequestFilters 可作为请求层的 ChatFilters 使用；空数组不会限定范围。 */
export function chatFiltersFromRequestFilters(filters: RequestFilters): ChatFilters {
  return {
    semester_ids: [...filters.semester_ids],
    course_ids: [...filters.course_ids],
    doc_types: [...filters.doc_types],
  };
}

export function parseHistoryScopeValue(value: unknown): HistoryScope | null {
  if (!isRecord(value)) return null;
  const includeHistory = value.include_history;
  if (typeof includeHistory !== 'boolean') return null;
  const normalized = normalizeHistoryIds(value.version_ids);
  if (!normalized.ok) return null;
  if (includeHistory && normalized.ids.length === 0) return null;
  if (!includeHistory && normalized.ids.length > 0) return null;
  return { include_history: includeHistory, version_ids: normalized.ids };
}

export function parseRequestFiltersValue(value: unknown): RequestFilters | null {
  if (!isRecord(value)) return null;
  const semesterIds = normalizeHistoryIds(value.semester_ids);
  const courseIds = normalizeHistoryIds(value.course_ids);
  if (!semesterIds.ok || !courseIds.ok) return null;
  const rawDocTypes = value.doc_types;
  if (!Array.isArray(rawDocTypes) || !rawDocTypes.every((item) => typeof item === 'string')) {
    return null;
  }
  return {
    semester_ids: semesterIds.ids,
    course_ids: courseIds.ids,
    doc_types: [...rawDocTypes] as RequestFilters['doc_types'],
  };
}

export function parseRetrievedVersionIdsValue(value: unknown): string[] | null {
  if (value === null || value === undefined) return null;
  const normalized = normalizeHistoryIds(value);
  if (!normalized.ok) return null;
  return normalized.ids;
}

/**
 * 对 GET /agent/runs/{id} 的范围字段做运行时白名单归一化。
 * 旧 run 字段缺失/为 null 时保留 null（未知），非法结构写前端提示而不猜测。
 */
export function normalizeAgentRunScopes(raw: AgentRun): AgentRun {
  const warnings: string[] = [];
  const rawRecord = raw as unknown as Record<string, unknown>;
  const readScope = (field: string): HistoryScope | null => {
    const value = rawRecord[field];
    if (value === undefined || value === null) return null;
    const parsed = parseHistoryScopeValue(value);
    if (!parsed) warnings.push(`${field} 字段结构不符合最终契约，已按未知处理。`);
    return parsed;
  };
  const requestedFiltersValue = rawRecord.requested_filters;
  const requestedFilters =
    requestedFiltersValue === undefined || requestedFiltersValue === null
      ? null
      : parseRequestFiltersValue(requestedFiltersValue);
  if (
    requestedFiltersValue !== undefined &&
    requestedFiltersValue !== null &&
    requestedFilters === null
  ) {
    warnings.push('requested_filters 字段结构不符合最终契约，已按未知处理。');
  }
  const retrievedValue = rawRecord.retrieved_version_ids;
  const retrievedVersionIds =
    retrievedValue === undefined || retrievedValue === null
      ? null
      : parseRetrievedVersionIdsValue(retrievedValue);
  if (retrievedValue !== undefined && retrievedValue !== null && retrievedVersionIds === null) {
    warnings.push('retrieved_version_ids 字段结构不符合最终契约，已按未知处理。');
  }
  return {
    ...raw,
    requested_scope: readScope('requested_scope'),
    requested_filters: requestedFilters,
    scope: readScope('scope'),
    retrieved_version_ids: retrievedVersionIds,
    scope_validation_warning: warnings.length > 0 ? warnings.join('；') : null,
  };
}

export function runScopeViewFromRun(run: AgentRun): RunScopeView {
  const normalized = normalizeAgentRunScopes(run);
  const requestedScope = normalized.requested_scope ?? null;
  const requestedFilters = normalized.requested_filters ?? null;
  const scope = normalized.scope ?? null;
  const retrieved = normalized.retrieved_version_ids ?? null;
  const legacy =
    requestedScope === null &&
    requestedFilters === null &&
    scope === null &&
    retrieved === null &&
    !normalized.scope_validation_warning;
  return {
    requested_scope: requestedScope,
    requested_filters: requestedFilters,
    scope,
    retrieved_version_ids: retrieved,
    state: 'loaded',
    source: 'agent_run',
    warning:
      normalized.scope_validation_warning ??
      (legacy ? '旧执行记录未提供请求/执行范围，不能推断为 current-only。' : null),
    legacy,
  };
}

export function initialRunScopeView(
  requestedScope: RequestedHistoryScope,
  requestedFilters: RequestFilters,
): RunScopeView {
  return {
    requested_scope: requestedScope,
    requested_filters: requestedFilters,
    startup_scope: null,
    scope: null,
    retrieved_version_ids: null,
    state: 'pending',
    source: 'local',
    warning: null,
    error: null,
    legacy: false,
  };
}

export function scopeMatches(
  requested: HistoryScope | null | undefined,
  confirmed: HistoryScope | null | undefined,
): boolean {
  if (!requested || !confirmed) return false;
  if (requested.include_history !== confirmed.include_history) return false;
  const left = new Set(requested.version_ids ?? []);
  const right = new Set(confirmed.version_ids ?? []);
  return left.size === right.size && [...left].every((id) => right.has(id));
}

/** 只比较终态 done.scope / AgentRun.scope；缺失不等于 current-only。 */
export function verifyHistoryScope(
  requested: HistoryScope,
  finalScope: HistoryScope | null | undefined,
): HistoryScopeVerification {
  if (!finalScope) {
    return {
      state: 'unconfirmed',
      message: '终态 done.scope 缺失或为 null，实际执行范围未确认；不能解释为 current-only。',
    };
  }
  if (!scopeMatches(requested, finalScope)) {
    return {
      state: 'mismatch',
      message: requested.include_history
        ? '终态 scope 与用户请求的历史版本范围不一致，本次回答不能视为所选范围的结果。'
        : '请求默认仅当前版本，但终态 scope 与请求不一致；不能视为默认范围的结果。',
    };
  }
  return { state: 'confirmed', message: '终态 scope 与本次请求范围一致。' };
}

/** 需要安全降级的状态问题；current-only 旧服务缺 scope 时仅标未确认、不强制 degraded。 */
export function historyScopeProblem(
  requested: HistoryScope | null | undefined,
  finalScope: HistoryScope | null | undefined,
): string | null {
  if (!requested) return null;
  const verification = verifyHistoryScope(requested, finalScope);
  if (verification.state === 'mismatch') return verification.message;
  if (verification.state === 'unconfirmed' && requested.include_history === true) {
    return `${verification.message} 本次回答不能视为所选历史范围的结果。`;
  }
  return null;
}

export interface ScopeEvidenceViolations {
  /** 显式历史 scope 内未授权的实际命中版本（distinct 保序）。 */
  retrievedOutOfScope: string[];
  /** 最终引用中 version_id 不在显式历史白名单内的引用编号。 */
  citationsOutOfScope: number[];
  /** 显式历史范围下缺少 version_id、不能验证是否越界的引用编号。 */
  citationsMissingVersion: number[];
}

/**
 * 显式历史的 scope.version_ids 是严格白名单。current-only 的 scope.version_ids=[] 不是空白名单，
 * 而是无法枚举的当前授权语料，因此绝不能用该数组限制 current-only 的实际命中或引用。
 */
export function findScopeEvidenceViolations(
  scope: HistoryScope | null | undefined,
  retrievedVersionIds: string[] | null | undefined,
  citations: Array<Pick<CitationSummary, 'citation_index' | 'version_id'>>,
): ScopeEvidenceViolations {
  const empty: ScopeEvidenceViolations = {
    retrievedOutOfScope: [],
    citationsOutOfScope: [],
    citationsMissingVersion: [],
  };
  if (!scope?.include_history) return empty;
  const allowed = new Set(scope.version_ids);
  const retrievedOutOfScope: string[] = [];
  for (const versionId of retrievedVersionIds ?? []) {
    if (!allowed.has(versionId) && !retrievedOutOfScope.includes(versionId)) {
      retrievedOutOfScope.push(versionId);
    }
  }
  const citationsOutOfScope: number[] = [];
  const citationsMissingVersion: number[] = [];
  for (const citation of citations) {
    if (typeof citation.version_id !== 'string' || citation.version_id.trim().length === 0) {
      if (!citationsMissingVersion.includes(citation.citation_index)) {
        citationsMissingVersion.push(citation.citation_index);
      }
    } else if (
      !allowed.has(citation.version_id) &&
      !citationsOutOfScope.includes(citation.citation_index)
    ) {
      citationsOutOfScope.push(citation.citation_index);
    }
  }
  return { retrievedOutOfScope, citationsOutOfScope, citationsMissingVersion };
}

export function scopeEvidenceProblem(violations: ScopeEvidenceViolations): string | null {
  const parts: string[] = [];
  if (violations.retrievedOutOfScope.length > 0) {
    parts.push(`实际命中版本超出可信执行范围（${violations.retrievedOutOfScope.join('、')}）`);
  }
  if (violations.citationsOutOfScope.length > 0) {
    parts.push(
      `最终引用 [${violations.citationsOutOfScope.join('、')}] 使用了可信执行范围外的版本`,
    );
  }
  if (violations.citationsMissingVersion.length > 0) {
    parts.push(
      `最终引用 [${violations.citationsMissingVersion.join('、')}] 未提供 version_id，无法验证是否在可信范围内`,
    );
  }
  if (parts.length === 0) return null;
  return `后端范围证据异常：${parts.join('；')}。这些引用不能作为可信来源。`;
}

export interface RunScopeTrustAssessment {
  problem: string | null;
  reasonCode: 'scope_unconfirmed' | 'scope_mismatch' | null;
}

/**
 * 重载/恢复时重新应用与实时流相同的范围安全规则：
 * 请求范围未获终态确认、证据越界或显式范围引用缺少 version_id，均不能当作可信引用展示。
 */
export function assessRunScopeTrust(
  requestedScope: HistoryScope | null | undefined,
  finalScope: HistoryScope | null | undefined,
  retrievedVersionIds: string[] | null | undefined,
  citations: Array<Pick<CitationSummary, 'citation_index' | 'version_id'>>,
): RunScopeTrustAssessment {
  const scopeProblem = historyScopeProblem(requestedScope, finalScope);
  const evidenceProblem = scopeEvidenceProblem(
    findScopeEvidenceViolations(finalScope, retrievedVersionIds, citations),
  );
  if (!scopeProblem && !evidenceProblem) return { problem: null, reasonCode: null };
  const problem = [scopeProblem, evidenceProblem].filter(Boolean).join(' ');
  if (evidenceProblem || finalScope !== null) {
    return { problem, reasonCode: 'scope_mismatch' };
  }
  return { problem, reasonCode: 'scope_unconfirmed' };
}

export function historyVersionRoleLabel(role: HistoryVersionRole): string {
  if (role === 'current') return '当前版本';
  if (role === 'historical') return '历史版本';
  return '版本角色未知';
}

export function historyVersionOptionLabel(option: HistoryVersionOption): string {
  return `${option.document_title} v${option.version_no}`;
}

export function historyVersionTimeLabel(option: HistoryVersionOption): string {
  if (option.ready_at) return `就绪时间：${formatDateTime(option.ready_at)}`;
  if (option.created_at) {
    return `创建时间：${formatDateTime(option.created_at)}（未提供就绪时间）`;
  }
  return '未提供版本时间';
}

export function historyScopeSelectionLabel(scope: HistoryScope | null | undefined): string {
  if (!scope) return '未知/未确认';
  if (!scope.include_history) return '默认仅当前版本';
  return `显式版本范围（${scope.version_ids.length} 个版本）`;
}

export function toHistoryVersionSnapshot(option: HistoryVersionOption): HistoryVersionSnapshot {
  return {
    version_id: option.version_id,
    document_id: option.document_id,
    document_title: option.document_title,
    course_name: option.course_name,
    semester_name: option.semester_name,
    version_no: option.version_no,
    file_name: option.file_name,
    file_ext: option.file_ext,
    created_at: option.created_at,
    ready_at: option.ready_at,
  };
}

export function buildRequestedHistoryScope(
  options: HistoryVersionOption[],
  orderedIds: string[],
): RequestedHistoryScope | null {
  const selectable = new Map(
    options.filter((item) => item.selectable).map((item) => [item.version_id, item]),
  );
  const picked = orderedIds.map((id) => selectable.get(id));
  if (picked.length === 0 || picked.some((item) => item === undefined)) return null;
  return {
    include_history: true,
    version_ids: [...orderedIds],
    versions: picked.map((item) => toHistoryVersionSnapshot(item as HistoryVersionOption)),
  };
}

export function groupHistoryVersionOptions(
  options: HistoryVersionOption[],
): Array<{ document_id: string; versions: HistoryVersionOption[] }> {
  const groups = new Map<string, HistoryVersionOption[]>();
  for (const option of options) {
    const list = groups.get(option.document_id) ?? [];
    list.push(option);
    groups.set(option.document_id, list);
  }
  return [...groups.entries()].map(([document_id, versions]) => ({
    document_id,
    versions,
  }));
}
