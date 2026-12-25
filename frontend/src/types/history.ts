import type { ISODateTime } from '@/types/api';
import type { DocType, DocumentStatus } from '@/types/library';

/** 最终共享契约 `stage08-round-02-shared-contract-v1` 的范围类型。 */
export interface HistoryScope {
  include_history: boolean;
  /** 规范化后的完整版本 ID；current-only 为 []，不是 null。 */
  version_ids: string[];
}

/** AgentRun.requested_filters 的规范化结构；空数组表示未限定。 */
export interface RequestFilters {
  semester_ids: string[];
  course_ids: string[];
  doc_types: DocType[];
}

/** 随本次消息保存的展示快照；只来自 /documents 与 /documents/{id}/versions 的真实返回。 */
export interface HistoryVersionSnapshot {
  version_id: string;
  document_id: string;
  document_title: string;
  course_name: string | null;
  semester_name: string | null;
  version_no: number;
  file_name: string;
  file_ext: string;
  created_at: ISODateTime | null;
  ready_at: ISODateTime | null;
}

export interface RequestedHistoryScope extends HistoryScope {
  /** 显示用的版本快照；没有该字段时只能展示 ID，不能补造名称。 */
  versions?: HistoryVersionSnapshot[];
}

export type HistoryVersionRole = 'current' | 'historical' | 'unknown';

export interface HistoryVersionOption {
  document_id: string;
  document_title: string;
  course_id: string | null;
  course_name: string | null;
  semester_id: string | null;
  semester_name: string | null;
  doc_type: DocType | null;
  version_id: string;
  version_no: number;
  file_name: string;
  file_ext: string;
  status: DocumentStatus;
  created_at: ISODateTime | null;
  ready_at: ISODateTime | null;
  role: HistoryVersionRole;
  /** 只有未删除、已就绪且当前/历史归属可确认的版本才为 true。 */
  selectable: boolean;
  unavailable_reason: string | null;
}

export interface HistoryVersionDocumentFailure {
  document_id: string;
  document_title: string;
  message: string;
}

export interface HistoryVersionCatalog {
  options: HistoryVersionOption[];
  failed_documents: HistoryVersionDocumentFailure[];
}

export type RunScopeLoadState = 'pending' | 'loaded' | 'error';
export type RunScopeSource = 'local' | 'sse' | 'agent_run';

/**
 * 前端展示用的 run 范围视图。服务端消息本身不携带这些字段；
 * 新记录通过 assistant.agent_run_id -> GET /agent/runs/{id} 恢复。
 */
export interface RunScopeView {
  requested_scope: RequestedHistoryScope | null;
  requested_filters: RequestFilters | null;
  /** agent_start.scope，仅启动确认，不是终态确认。 */
  startup_scope?: HistoryScope | null;
  /** 终态 done.scope 或 AgentRun.scope；缺失/null 时为 null（未知）。 */
  scope: HistoryScope | null;
  /** 实际工具返回证据涉及的 distinct versions；null=未提供，[]=明确无命中。 */
  retrieved_version_ids: string[] | null;
  state: RunScopeLoadState;
  source: RunScopeSource;
  warning?: string | null;
  error?: string | null;
  /** 旧 AgentRun 的四个范围字段都为 null/缺失。 */
  legacy?: boolean;
}
