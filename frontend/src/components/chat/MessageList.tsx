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
import {
  displayMessageStatus,
  findMissingCitationMarkers,
  semanticSupportLabel,
} from '@/utils/chatTrust';
import { formatDuration } from '@/utils/format';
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

function MessageStatusLine({ status }: { status: MessageStatus }): React.ReactElement | null {
  if (status === 'streaming') {
    return (
      <span className={`${styles.statusLine} ${styles.statusStreaming}`}>
        <LoaderCircle size={13} className={styles.spin} aria-hidden="true" />
        正在整理回答
      </span>
    );
  }
  if (status === 'failed') {
    return (
      <span className={`${styles.statusLine} ${styles.statusFailed}`}>
        <AlertCircle size={13} aria-hidden="true" />
        未能完成
      </span>
    );
  }
  if (status === 'degraded') {
    return (
      <span className={`${styles.statusLine} ${styles.statusDegraded}`}>
        <AlertCircle size={13} aria-hidden="true" />
        仅供参考
      </span>
    );
  }
  return null;
}

/** 只保留普通人需要知道的出处可靠性，不展示字段名、状态码和内部 ID。 */
function citationTrustNote(message: ChatMessage, streaming: boolean): React.ReactElement | null {
  if (streaming) return null;
  const citations = message.citations ?? [];
  const warnings: string[] = [];
  if (message.citation_status === 'mixed') warnings.push('部分引用未通过核对');
  if (message.citation_status === 'invalid') warnings.push('引用未通过核对');
  if (message.evidence_supported === false) warnings.push('回答未通过资料依据检查');
  if (message.citation_status === 'none' && citations.length > 0) {
    warnings.push('引用状态存在不一致');
  }
  if (message.citation_status === 'valid' && citations.length === 0) {
    warnings.push('引用记录缺失');
  }
  const missing = findMissingCitationMarkers(message.content, citations);
  if (missing.length > 0) {
    warnings.push(`正文中的 ${missing.map((index) => `[${index}]`).join('、')} 找不到对应来源`);
  }
  if (warnings.length > 0) {
    return (
      <div className={`${styles.trustLine} ${styles.trustWarning}`} role="note">
        请注意：{warnings.join('；')}。{semanticSupportLabel(message.semantic_support)}。
      </div>
    );
  }
  if (citations.length === 0) {
    return (
      <div className={styles.noCitation}>这次回答没有引用资料，请谨慎参考。</div>
    );
  }
  const prefix = message.citation_status === 'valid' ? '引用编号已核对' : '引用待核对';
  return (
    <div className={styles.trustLine}>
      {prefix} · {semanticSupportLabel(message.semantic_support)}
    </div>
  );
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
                <div className={styles.assistantLabel}>学脉通</div>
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
                    正在查找资料并整理回答…
                  </div>
                ) : (
                  <div className={styles.emptyAnswer}>
                    {message.status === 'failed' ? '这次没有收到可用的回答。' : '回答内容为空。'}
                  </div>
                )}

                {displayStatus === 'degraded' && message.degraded_reason && (
                  <div className={styles.degradedInline} role="status">
                    请谨慎参考：
                    {DEGRADED_REASON_LABEL[message.degraded_reason] ?? '这次回答未能完整生成。'}
                  </div>
                )}
                {citationTrustNote(message, isStreaming)}

                <div className={styles.messageFooter}>
                  <MessageStatusLine status={displayStatus} />
                  {displayStatus === 'completed' && message.latency_ms != null && (
                    <span className={styles.meta}>
                      <CheckCircle2 size={13} aria-hidden="true" /> 已完成 · 用时{' '}
                      {formatDuration(message.latency_ms)}
                    </span>
                  )}
                  {isStreaming && message.content.length === 0 && (
                    <span className={styles.meta}>
                      <Clock3 size={13} aria-hidden="true" /> 正在等待回答
                    </span>
                  )}
                  {message.agent_run_id && onShowTrace && (
                    <button
                      type="button"
                      className={styles.traceLink}
                      onClick={() => onShowTrace(message.agent_run_id as string)}
                    >
                      查看查找过程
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
            正在准备回答…
          </div>
        )}
      </div>
    </div>
  );
}
