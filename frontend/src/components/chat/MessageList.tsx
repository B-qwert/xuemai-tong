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
import { formatCount, formatDuration } from '@/utils/format';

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
        正在生成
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
  const parts: string[] = [];
  if (message.citation_status) {
    const label: Record<string, string> = {
      valid: '引用编号均合法',
      mixed: '引用部分非法，后端已标记降级',
      invalid: '引用非法',
      none: '未提供引用',
    };
    parts.push(label[message.citation_status] ?? `citation_status=${message.citation_status}`);
  } else if (citations.length > 0) {
    parts.push('引用编号与后端引用列表对应');
  }
  if (message.evidence_supported === true) parts.push('后端标记引用证据检查通过');
  else if (message.evidence_supported === false) parts.push('后端标记证据或引用检查未通过');
  if (
    message.status === 'completed' &&
    citations.length === 0 &&
    message.citation_status !== 'invalid'
  ) {
    return (
      <div className={styles.noCitation}>本次回答未使用资料引用，不能视为已由资料证据支持。</div>
    );
  }
  if (parts.length === 0 && !message.semantic_support) return null;
  return (
    <div className={styles.trustLine}>
      {parts.join(' · ')}
      {parts.length > 0 ? ' · ' : ''}
      语义事实核验：未核验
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
          const showRetry =
            !isStreaming &&
            (message.status === 'failed' || message.status === 'degraded') &&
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

                {message.status === 'degraded' && message.degraded_reason && (
                  <div className={styles.degradedInline} role="status">
                    安全降级：{message.degraded_reason}
                  </div>
                )}
                {citationTrustNote(message, isStreaming)}

                <div className={styles.messageFooter}>
                  <MessageStatusLine status={message.status} />
                  {message.status === 'completed' && message.latency_ms != null && (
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
