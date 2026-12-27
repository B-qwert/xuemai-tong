import { useEffect, useRef } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock3,
  LoaderCircle,
  RefreshCw,
  Sparkles,
  UserRound,
} from 'lucide-react';

import type { ChatMessage, CitationSummary, MessageStatus } from '@/types/chat';
import type { HistoryScope, HistoryVersionSnapshot, RequestFilters } from '@/types/history';
import {
  displayMessageStatus,
  findMissingCitationMarkers,
  semanticSupportLabel,
} from '@/utils/chatTrust';
import { historyScopeSelectionLabel, scopeMatches } from '@/utils/historyScope';
import { formatCount, formatDuration } from '@/utils/format';
import { DEGRADED_REASON_LABEL } from '@/utils/labels';

import { MarkdownRenderer } from './MarkdownRenderer';
import styles from './MessageList.module.css';

interface MessageListProps {
  messages: ChatMessage[];
  streaming: boolean;
  activeAssistantId: string | null;
  liveCitations: CitationSummary[];
  onCitationClick: (citation: CitationSummary) => void;
  onShowTrace?: (runId: string) => void;
  onRetry?: () => void;
  retryDisabled?: boolean;
  retryLabel?: string;
}

function versionIdsDetail(ids: string[], snapshots: HistoryVersionSnapshot[] = []): string {
  const byId = new Map(snapshots.map((item) => [item.version_id, item]));
  return ids
    .map((id) => {
      const snapshot = byId.get(id);
      return snapshot ? `${snapshot.document_title} v${snapshot.version_no}` : `version_id=${id}`;
    })
    .join('、');
}

function scopeDetail(
  scope: HistoryScope | null | undefined,
  snapshots: HistoryVersionSnapshot[] = [],
): string {
  if (!scope) return '未知/未确认';
  const label = historyScopeSelectionLabel(scope);
  if (!scope.include_history) return label;
  const ids = versionIdsDetail(scope.version_ids, snapshots);
  return ids ? `${label}：${ids}` : label;
}

function filtersDetail(filters: RequestFilters | null | undefined): string {
  if (!filters) return '未记录（未知）';
  const parts: string[] = [];
  if (filters.semester_ids.length > 0) {
    parts.push(`学期=${filters.semester_ids.join('/')}`);
  }
  if (filters.course_ids.length > 0) {
    parts.push(`课程=${filters.course_ids.join('/')}`);
  }
  if (filters.doc_types.length > 0) parts.push(`类型=${filters.doc_types.join('/')}`);
  return parts.length > 0 ? parts.join('；') : '未限定（学期/课程/资料类型均为空数组）';
}

function citationVersionsDetail(citations: CitationSummary[], streaming: boolean): string {
  if (citations.length === 0) {
    return streaming ? '尚未收到最终引用' : '无最终引用（0 个）';
  }
  const versions: string[] = [];
  let missingVersion = false;
  for (const citation of citations) {
    if (!citation.version_id) {
      missingVersion = true;
      continue;
    }
    const label = `${citation.document_title}（version_id=${citation.version_id}）`;
    if (!versions.includes(label)) versions.push(label);
  }
  const known = versions.length > 0 ? versions.join('、') : '引用未提供版本 ID（未知）';
  return missingVersion ? `${known}；部分引用未提供 version_id（未知）` : known;
}

function RunScopeTrace({
  message,
  citations,
  streaming,
}: {
  message: ChatMessage;
  citations: CitationSummary[];
  streaming: boolean;
}): React.ReactElement | null {
  const view = message.run_scope;
  if (!view) {
    if (!message.agent_run_id) {
      return (
        <div className={styles.scopeTrace} role="group" aria-label="本次请求的范围记录">
          <div className={styles.scopeNeutral}>
            执行范围：未知（未关联可读取的 AgentRun；不推断为 current-only）。
          </div>
        </div>
      );
    }
    return (
      <div className={styles.scopeTrace} role="group" aria-label="本次请求的范围记录">
        <div className={styles.scopeNeutral}>
          执行范围：未知（正在等待关联 AgentRun 的范围记录）。
        </div>
      </div>
    );
  }

  const snapshots = view.requested_scope?.versions ?? [];
  const requested = view.requested_scope;
  const finalScope = view.scope;
  const finalMatches =
    Boolean(finalScope) && (!requested ? null : scopeMatches(requested, finalScope));
  const pendingFinal =
    streaming && view.state === 'pending' && view.source === 'local' && !finalScope;
  let finalLabel: string;
  if (finalScope) {
    finalLabel = scopeDetail(finalScope, snapshots);
    if (finalMatches === true) finalLabel += '（与请求一致）';
    if (finalMatches === false) finalLabel += '（与请求不一致）';
  } else if (pendingFinal) {
    finalLabel = '等待 done.scope 终态确认（不以 agent_start 代替）';
  } else if (view.state === 'pending') {
    finalLabel = '正在读取 AgentRun，执行范围尚未确认';
  } else {
    finalLabel = '未确认（done.scope/AgentRun.scope 缺失或为 null，不推断为 current-only）';
  }
  const requestLabel =
    requested !== null
      ? scopeDetail(requested, snapshots)
      : view.state === 'pending'
        ? '正在读取 AgentRun 请求记录…'
        : '未记录（未知）';
  const retrieved = view.retrieved_version_ids;
  let retrievedLabel: string;
  if (retrieved === null) {
    retrievedLabel =
      view.state === 'pending' && view.source === 'local'
        ? '尚未完整收到检索事件的 retrieved_version_ids'
        : '未提供（未知，不能当作无命中）';
  } else if (retrieved.length === 0) {
    retrievedLabel = '0 个（后端明确无实际命中版本）';
  } else {
    retrievedLabel = `${retrieved.length} 个：${versionIdsDetail(retrieved, snapshots)}`;
  }
  const finalTone = view.warning
    ? styles.scopeBad
    : finalMatches === true
      ? styles.scopeConfirmed
      : finalMatches === false
        ? styles.scopeBad
        : styles.scopeNeutral;
  return (
    <div className={styles.scopeTrace} role="group" aria-label="本次请求的范围记录">
      <div>
        <span className={styles.scopeKey}>请求范围</span>
        <span>{requestLabel}</span>
      </div>
      <div>
        <span className={styles.scopeKey}>请求过滤</span>
        <span>{filtersDetail(view.requested_filters)}</span>
      </div>
      {view.startup_scope && (
        <div>
          <span className={styles.scopeKey}>启动范围</span>
          <span>
            {scopeDetail(view.startup_scope, snapshots)}（agent_start，仅启动确认，不是终态）
          </span>
        </div>
      )}
      <div>
        <span className={styles.scopeKey}>终态执行</span>
        <span className={finalTone}>{finalLabel}</span>
      </div>
      <div>
        <span className={styles.scopeKey}>实际命中</span>
        <span>{retrievedLabel}</span>
      </div>
      <div>
        <span className={styles.scopeKey}>最终引用</span>
        <span>
          {citations.length === 0 && view.warning && !view.legacy
            ? '范围异常/未确认：未展示可信最终引用'
            : citationVersionsDetail(citations, streaming)}
        </span>
      </div>
      {view.warning && <div className={styles.scopeBad}>范围提示：{view.warning}</div>}
      {view.error && <div className={styles.scopeBad}>范围记录错误：{view.error}</div>}
      <div className={styles.scopeNote}>
        请求范围仅是用户意图；终态 scope
        才是后端校验后的可信执行范围。执行范围不表示所有版本都有命中，实际命中也不等于最终引用；回答正文中提到的版本只是模型表述。
      </div>
    </div>
  );
}

function MessageStatusLine({ status }: { status: MessageStatus }): React.ReactElement | null {
  if (status === 'streaming') {
    return (
      <span className={`${styles.statusLine} ${styles.statusStreaming}`}>
        <LoaderCircle size={13} className={styles.spin} aria-hidden="true" />
        正在接收回答
      </span>
    );
  }
  if (status === 'failed') {
    return (
      <span className={`${styles.statusLine} ${styles.statusFailed}`}>
        <AlertCircle size={13} aria-hidden="true" />
        未完成
      </span>
    );
  }
  if (status === 'degraded') {
    return (
      <span className={`${styles.statusLine} ${styles.statusDegraded}`}>
        <AlertCircle size={13} aria-hidden="true" />
        安全降级
      </span>
    );
  }
  return null;
}

function citationTrustNote(message: ChatMessage, streaming: boolean): React.ReactElement | null {
  if (streaming) return null;
  const citations = message.citations ?? [];
  const warnings: string[] = [];
  if (message.citation_status === 'mixed') {
    warnings.push('citation_status=mixed：部分引用不合法，回答不应视为完整成功');
  }
  if (message.citation_status === 'invalid') {
    warnings.push('citation_status=invalid：引用不合法，不能把回答当作已受支持');
  }
  if (message.evidence_supported === false) {
    warnings.push('后端证据支持标记为 false：回答未通过证据检查');
  }
  if (message.citation_status === 'none' && citations.length > 0) {
    warnings.push('citation_status=none，但后端同时提供了引用列表，引用合法性存在歧义');
  }
  if (message.citation_status === 'valid' && citations.length === 0) {
    warnings.push('citation_status=valid，但后端没有提供对应引用记录');
  }
  const missing = findMissingCitationMarkers(message.content, citations);
  if (missing.length > 0) {
    warnings.push(
      `引用缺失：正文中的 ${missing.map((index) => `[${index}]`).join('、')} 不在后端引用列表中，页面没有补造来源`,
    );
  }
  if (warnings.length > 0) {
    return (
      <div className={`${styles.trustLine} ${styles.trustWarning}`} role="note">
        引用校验警告：{warnings.join('；')}。 {semanticSupportLabel(message.semantic_support)}。
      </div>
    );
  }
  if (citations.length === 0) {
    return (
      <div className={styles.noCitation}>本次回答未使用资料引用，不能视为已由资料证据支持。</div>
    );
  }
  const parts: string[] = [];
  if (message.citation_status === 'valid') {
    parts.push('引用合法性：后端标记引用编号合法（不等于语义已核验）');
  } else if (!message.citation_status) {
    parts.push('引用合法性：后端未提供 citation_status，合法性待核对');
  }
  if (message.evidence_supported === true) {
    parts.push('后端标记：有证据且引用检查通过（不等于语义已核验）');
  }
  parts.push(semanticSupportLabel(message.semantic_support));
  return <div className={styles.trustLine}>{parts.join(' · ')}</div>;
}

export function MessageList({
  messages,
  streaming,
  activeAssistantId,
  liveCitations,
  onCitationClick,
  onShowTrace,
  onRetry,
  retryDisabled = false,
  retryLabel = '重试',
}: MessageListProps): React.ReactElement {
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = scrollRef.current;
    if (container) container.scrollTop = container.scrollHeight;
  }, [messages, streaming, liveCitations]);

  return (
    <div
      ref={scrollRef}
      className={styles.scroll}
      role="log"
      aria-label="对话消息"
      aria-live="polite"
    >
      <div className={styles.inner}>
        {messages.map((message) => {
          if (message.role === 'user') {
            return (
              <div key={message.id} className={`${styles.message} ${styles.userMessage}`}>
                <div className={styles.userBubble}>
                  <span className={styles.userLabel}>
                    <UserRound size={13} aria-hidden="true" />
                    我的问题
                  </span>
                  <p>{message.content}</p>
                  {message.run_scope?.requested_scope && (
                    <span className={styles.userScope}>
                      请求范围：
                      {historyScopeSelectionLabel(message.run_scope.requested_scope)}
                    </span>
                  )}
                </div>
              </div>
            );
          }
          if (message.role === 'system') {
            return (
              <div key={message.id} className={styles.systemMessage} role="note">
                {message.content}
              </div>
            );
          }
          const isStreaming = activeAssistantId === message.id || message.status === 'streaming';
          const citations = isStreaming ? liveCitations : (message.citations ?? []);
          const displayStatus = isStreaming ? 'streaming' : displayMessageStatus(message);
          const showRetry =
            !isStreaming &&
            (displayStatus === 'failed' || displayStatus === 'degraded') &&
            onRetry &&
            message.id === messages[messages.length - 1]?.id;
          return (
            <div key={message.id} className={`${styles.message} ${styles.assistantMessage}`}>
              <span className={styles.avatar} aria-hidden="true">
                <Sparkles size={16} />
              </span>
              <div className={styles.assistantBody}>
                <div className={styles.assistantLabel}>知识助手</div>
                <RunScopeTrace message={message} citations={citations} streaming={isStreaming} />
                {message.content.length > 0 ? (
                  <MarkdownRenderer
                    content={message.content}
                    citations={citations}
                    streaming={isStreaming}
                    onCitationClick={onCitationClick}
                  />
                ) : isStreaming ? (
                  <div className={styles.thinking} role="status">
                    <LoaderCircle size={15} className={styles.spin} aria-hidden="true" />
                    正在理解问题、检索资料并整理证据…
                  </div>
                ) : (
                  <div className={styles.emptyAnswer}>
                    {message.status === 'failed' ? '本次没有收到可用回答内容。' : '回答内容为空。'}
                  </div>
                )}

                {displayStatus === 'degraded' && message.degraded_reason && (
                  <div className={styles.degradedInline} role="status">
                    安全降级：
                    {DEGRADED_REASON_LABEL[message.degraded_reason] ?? message.degraded_reason}
                  </div>
                )}
                {citationTrustNote(message, isStreaming)}

                <div className={styles.messageFooter}>
                  <MessageStatusLine status={displayStatus} />
                  {displayStatus === 'completed' && message.latency_ms != null && (
                    <span className={styles.meta}>
                      <CheckCircle2 size={13} aria-hidden="true" /> 已完成 ·{' '}
                      {formatDuration(message.latency_ms)}
                      {message.token_count != null && message.token_count > 0
                        ? ` · ${formatCount(message.token_count)} tokens`
                        : ''}
                    </span>
                  )}
                  {isStreaming && message.content.length === 0 && (
                    <span className={styles.meta}>
                      <Clock3 size={13} aria-hidden="true" /> 等待后端事件
                    </span>
                  )}
                  {message.agent_run_id && onShowTrace && (
                    <button
                      type="button"
                      className={styles.traceLink}
                      onClick={() => onShowTrace(message.agent_run_id as string)}
                    >
                      查看执行轨迹
                    </button>
                  )}
                  {showRetry && (
                    <button
                      type="button"
                      className={styles.retryLink}
                      onClick={onRetry}
                      disabled={retryDisabled}
                    >
                      <RefreshCw size={12} aria-hidden="true" />
                      {retryLabel}
                    </button>
                  )}
                </div>
              </div>
            </div>
          );
        })}
        {streaming && activeAssistantId === null && messages.length > 0 && (
          <div className={styles.reconnecting} role="status">
            <LoaderCircle size={14} className={styles.spin} aria-hidden="true" />
            正在准备会话…
          </div>
        )}
      </div>
    </div>
  );
}
