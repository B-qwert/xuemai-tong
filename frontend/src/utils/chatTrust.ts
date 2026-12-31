/** 问答终态、引用合法性与语义支持展示的纯逻辑；不发起请求，也不生成引用。 */

import type {
  AnswerTrustFields,
  ChatMessage,
  CitationDetail,
  CitationSummary,
  DoneStatus,
  MessageStatus,
  StreamErrorNotice,
} from '@/types/chat';
import { reasonCodeFromDetails } from '@/utils/historyScope';

export type SourceAvailability = 'available' | 'unavailable' | 'unknown';

export interface FinalMessageOutcome {
  status: MessageStatus;
  notice: StreamErrorNotice | null;
  degradedReasonHint: string | null;
  trustWarning: boolean;
}

/** 终态以 SSE 字段为准；任何错误、空回答或引用校验警告都不能展示为完整成功。 */
export function deriveFinalMessageOutcome(input: {
  status: DoneStatus;
  degraded: boolean;
  content: string;
  trust: AnswerTrustFields;
  streamError?: StreamErrorNotice | null;
  /** 后端确认范围与请求不一致/显式历史请求未获确认时，不能把回答标为完整成功。 */
  scopeProblem?: string | null;
}): FinalMessageOutcome {
  const trustWarning =
    input.trust.citation_status === 'mixed' ||
    input.trust.citation_status === 'invalid' ||
    input.trust.evidence_supported === false;
  let status: MessageStatus =
    input.status === 'succeeded' ? 'completed' : input.status === 'failed' ? 'failed' : 'degraded';
  let notice = input.streamError ?? null;
  let degradedReasonHint: string | null = null;

  if (status === 'failed') {
    // 保留后端失败终态；不把未完成回答升级为 success。
  } else if (input.content.trim().length === 0) {
    if (input.trust.citation_status === 'invalid') {
      status = 'degraded';
      degradedReasonHint = '引用未通过合法性检查，后端已拒绝该回答正文';
    } else {
      status = 'failed';
      notice ??= {
        code: 'EMPTY_ANSWER',
        message: '后端没有返回可用回答内容，已按未完成处理。',
        recoverable: false,
      };
      degradedReasonHint = '回答内容为空，不能视为完整成功';
    }
  } else if (notice && !notice.recoverable) {
    status = 'failed';
    degradedReasonHint = notice.message;
  } else if (input.degraded || status === 'degraded') {
    status = 'degraded';
    degradedReasonHint = notice?.message ?? null;
  } else if (notice) {
    status = 'degraded';
    degradedReasonHint = notice.message;
  }

  if (status === 'completed' && input.trust.citation_status === 'mixed') {
    status = 'degraded';
    degradedReasonHint = 'citation_status=mixed：部分引用不合法，回答不应视为完整成功';
  } else if (status === 'completed' && input.trust.citation_status === 'invalid') {
    status = 'degraded';
    degradedReasonHint = 'citation_status=invalid：引用不合法，不能作为有依据的回答';
  } else if (status === 'completed' && input.trust.evidence_supported === false) {
    status = 'degraded';
    degradedReasonHint = '后端证据支持标记为 false：回答未通过证据检查';
  } else if (status === 'completed' && input.scopeProblem) {
    status = 'degraded';
    degradedReasonHint = input.scopeProblem;
  }

  return { status, notice, degradedReasonHint, trustWarning };
}

/** 历史数据若把 mixed/invalid 标成 completed，界面也不把它显示为完整成功。 */
export function displayMessageStatus(message: ChatMessage): MessageStatus {
  if (
    message.status === 'completed' &&
    (message.citation_status === 'mixed' ||
      message.citation_status === 'invalid' ||
      message.evidence_supported === false)
  ) {
    return 'degraded';
  }
  return message.status;
}

export function semanticSupportLabel(value?: string | null): string {
  if (!value || value === 'not_checked') return '语义未核验';
  return `语义支持：后端标记 ${value}（前端未独立核验）`;
}

export function citationValidityLabel(
  item: Pick<CitationSummary, 'is_valid'> | Pick<CitationDetail, 'is_valid'> | null | undefined,
): string {
  if (item?.is_valid === true) return '引用合法';
  if (item?.is_valid === false) return '引用失效';
  return '引用合法性待核对';
}

export function getSourceAvailability(
  detail: Pick<CitationDetail, 'file_available'> | null | undefined,
): SourceAvailability {
  if (detail?.file_available === true) return 'available';
  if (detail?.file_available === false) return 'unavailable';
  return 'unknown';
}

export function sourceAvailabilityLabel(detail: CitationDetail | null | undefined): string {
  const availability = getSourceAvailability(detail);
  if (detail?.is_valid === false) {
    return availability === 'unavailable' ? '来源文件不可用' : '引用已失效，不提供文件入口';
  }
  if (availability === 'available') {
    return detail?.file_url ? '来源文件可访问' : '后端标记文件可用但地址缺失';
  }
  if (availability === 'unavailable') return '来源文件不可用';
  return '来源文件可用性未提供';
}

/** 失效引用只保留快照；只有仍合法且文件可访问并有下载 URL 时才允许原文件入口。 */
export function canAccessCitationFile(
  detail: Pick<CitationDetail, 'is_valid' | 'file_available' | 'file_url'> | null | undefined,
): boolean {
  return Boolean(
    detail && detail.is_valid === true && detail.file_available === true && detail.file_url,
  );
}

/** 只使用后端返回的 PDF 页码或非 PDF 章节/段落摘要，不猜测缺失位置。 */
export function citationLocationLabel(detail: CitationDetail): string {
  const ext = detail.version?.file_ext?.toLowerCase() ?? '';
  if (ext === 'pdf') {
    if (detail.page_no == null) return 'PDF 未提供可靠页码，仅展示原文摘录';
    const pageRange =
      detail.page_end != null && detail.page_end !== detail.page_no
        ? `第 ${detail.page_no}–${detail.page_end} 页`
        : `第 ${detail.page_no} 页`;
    if (
      detail.location_precision === 'ambiguous' ||
      detail.location_precision === 'chunk_start_fallback'
    ) {
      return `PDF 证据范围${pageRange}（未能确定精确目标页）`;
    }
    if (detail.location_precision === 'snapshot_only') {
      return `PDF 引用快照${pageRange}（原文件不可用）`;
    }
    return `PDF ${pageRange}`;
  }
  if (ext) {
    return detail.section_path
      ? `非 PDF（${ext.toUpperCase()}）· 章节/段落：${detail.section_path}`
      : `非 PDF（${ext.toUpperCase()}）· 未提供章节或段落路径`;
  }
  const snapshotLocation = [
    detail.page_no != null ? `后端页码：第 ${detail.page_no} 页` : null,
    detail.section_path ? `章节/段落：${detail.section_path}` : null,
  ].filter((value): value is string => value !== null);
  return snapshotLocation.length > 0
    ? `${snapshotLocation.join(' · ')}（文件类型未提供）`
    : '未提供可靠位置，仅展示原文摘录';
}

/** 找出 Markdown 可见正文中在后端引用列表里找不到的 [n]；代码区域不参与。 */
export function findMissingCitationMarkers(
  content: string,
  citations: CitationSummary[],
): number[] {
  const visible = content.replace(/```[\s\S]*?```|~~~[\s\S]*?~~~/g, '').replace(/`[^`]*`/g, '');
  const known = new Set(citations.map((item) => item.citation_index));
  const missing = new Set<number>();
  for (const match of visible.matchAll(/\[(\d+)\]/g)) {
    const index = Number(match[1]);
    if (!known.has(index)) missing.add(index);
  }
  return [...missing].sort((a, b) => a - b);
}

export function streamErrorTitle(notice: StreamErrorNotice): string {
  const code = notice.code.toUpperCase();
  const status = notice.error?.status;
  const reasonCode = reasonCodeFromDetails(notice.error?.details);
  if (code === 'SSE_PROTOCOL_ERROR') return '流式响应异常结束';
  if (code === 'CLIENT_HISTORY_SCOPE_INVALID') return '历史范围参数无效';
  if (code === 'VALIDATION_ERROR') {
    if (reasonCode === 'version_not_ready') return '所选版本尚未就绪';
    if (reasonCode === 'version_index_invalid') return '所选版本索引不完整';
    if (reasonCode === 'version_out_of_scope') return '所选版本与检索范围冲突';
    if (reasonCode === 'scope_id_not_found') return '检索范围包含无效标识';
    if (
      reasonCode === 'request_validation_error' &&
      /include_history|version_ids|历史/i.test(notice.message)
    ) {
      return '历史范围参数无效';
    }
    return '请求参数校验失败';
  }
  if (code === 'VERSION_NOT_FOUND') return '历史版本不存在或不可访问';
  if (code === 'DOCUMENT_NOT_FOUND') return '资料不存在或不可访问';
  if (code === 'FILE_MISSING') return '来源文件缺失';
  if (code === 'SESSION_NOT_FOUND') return '会话不存在或不可访问';
  if (code === 'RUN_NOT_FOUND') return '执行记录不存在或不可访问';
  if (code === 'CITATION_NOT_FOUND') return '引用不存在或不可访问';
  if (code === 'FORBIDDEN') return '资源不可访问或无权访问';
  if (code === 'LLM_UNAVAILABLE' || code === 'MODEL_UNAVAILABLE' || code === 'NO_API_KEY') {
    return '模型服务不可用';
  }
  if (code.includes('BUDGET') || code === 'RATE_LIMITED') return '调用预算已用尽或受限';
  if (code.includes('TIMEOUT')) return '请求超时';
  if (code === 'INTERNAL_ERROR') return '后端内部错误';
  if (code === 'SSE_NETWORK_ERROR') return '流式连接中断';
  if (code === 'NETWORK_ERROR') return '无法连接后端服务';
  if (code === 'ABORTED') return '已取消接收';
  if (
    (status === 400 || status === 422) &&
    /include_history|version_ids|extra[_ ]inputs|extra_forbidden|未知字段|不支持历史/i.test(
      notice.message,
    )
  ) {
    return '后端可能尚未支持历史范围字段';
  }
  if (
    status === 404 &&
    (code === 'HTTP_404' || code === 'ENDPOINT_NOT_FOUND' || code === 'NOT_FOUND')
  ) {
    return '后端 AI 接口尚未接入';
  }
  if (code.includes('RETRIEVAL') || code.includes('EMBEDDING') || code.includes('VECTOR')) {
    return '检索不可用';
  }
  return notice.recoverable ? '回答未完全生成' : '回答生成失败';
}
