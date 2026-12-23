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
