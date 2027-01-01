import { useEffect, useState } from 'react';
import { Alert, Button, Tag } from 'antd';
import { ExternalLink, Network, Quote, ShieldCheck } from 'lucide-react';
import { Link } from 'react-router-dom';

import { getCitation } from '@/api/citations';
import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { useChatStore } from '@/stores/chatStore';
import type { CitationDetail, CitationSummary } from '@/types/chat';
import { semanticSupportLabel, sourceAvailabilityLabel } from '@/utils/chatTrust';
import { RELEVANCE_LABEL } from '@/utils/labels';

import styles from './KnowledgePanel.module.css';

interface KnowledgePanelProps {
  onCitationClick: (citation: CitationSummary) => void;
}

interface CitationDetailView {
  loading: boolean;
  detail?: CitationDetail;
  error?: ApiError;
}

export function KnowledgePanel({ onCitationClick }: KnowledgePanelProps): React.ReactElement {
  const mode = getApiMode();
  const {
    messages,
    streaming,
    activeAssistantId,
    citations: liveCitations,
    graphHighlightIds,
    degradedReason,
    retrievalInfo,
    streamError,
  } = useChatStore();
  const [citationDetails, setCitationDetails] = useState<Record<string, CitationDetailView>>({});
  const latestAssistant = [...messages].reverse().find((message) => message.role === 'assistant');
  const isStreamingCurrent = streaming && latestAssistant?.id === activeAssistantId;
  const citations = isStreamingCurrent
    ? liveCitations
    : (latestAssistant?.citations ?? liveCitations);
  const graphHref =
    graphHighlightIds.length > 0
      ? `/graph?highlight=${encodeURIComponent(graphHighlightIds.join(','))}`
      : '/graph';
  const historyScopedOnly = Boolean(
    latestAssistant?.run_scope &&
    (latestAssistant.run_scope.requested_scope?.include_history ||
      latestAssistant.run_scope.scope?.include_history ||
      latestAssistant.run_scope.startup_scope?.include_history),
  );

  useEffect(() => {
    if (streaming || citations.length === 0) return;
    const controller = new AbortController();
    let active = true;
    for (const citation of citations) {
      const id = citation.citation_id;
      setCitationDetails((current) => ({
        ...current,
        [id]: { loading: true, detail: current[id]?.detail },
      }));
      void getCitation(id, controller.signal)
        .then((detail) => {
          if (!active) return;
          setCitationDetails((current) => ({ ...current, [id]: { loading: false, detail } }));
        })
        .catch((error: unknown) => {
          if (!active || isAbortedError(error)) return;
          setCitationDetails((current) => ({
            ...current,
            [id]: { loading: false, detail: current[id]?.detail, error: toApiError(error) },
          }));
        });
    }
    return () => {
      active = false;
      controller.abort();
    };
  }, [citations, streaming]);

  return (
    <div className={styles.panel}>
      <section className={styles.card} aria-labelledby="chat-graph-heading">
        <div className={styles.cardHead}>
          <h2 id="chat-graph-heading">
            <Network size={16} aria-hidden="true" />
            相关知识点
          </h2>
          {mode === 'mock' && <Tag color="gold">演示数据</Tag>}
        </div>
        {historyScopedOnly ? (
          <p className={styles.lead}>这次查找的是旧版本资料，因此不展示当前的知识关系图。</p>
        ) : graphHighlightIds.length > 0 ? (
          <p className={styles.lead}>
            这次回答关联到了 <strong>{graphHighlightIds.length}</strong> 个知识点。
          </p>
        ) : (
          <p className={styles.lead}>提问后，这里会显示与回答相关的知识点。</p>
        )}
        {!historyScopedOnly && (
          <Link to={graphHref} className={styles.primaryLink}>
            {graphHighlightIds.length > 0 ? '查看相关知识点' : '浏览知识脉络'}
            <ExternalLink size={13} aria-hidden="true" />
          </Link>
        )}
      </section>

      <section className={styles.card} aria-labelledby="chat-citations-heading">
        <div className={styles.cardHead}>
          <h2 id="chat-citations-heading">
            <Quote size={16} aria-hidden="true" />
            回答引用
          </h2>
          <span className={styles.count}>{citations.length}</span>
        </div>
        {(latestAssistant?.citation_status === 'mixed' ||
          latestAssistant?.citation_status === 'invalid') && (
          <Alert
            type="warning"
            showIcon
            message="引用存在异常"
            description="这条回答的部分引用未能通过核对，请以原文为准。"
          />
        )}
        {citations.length === 0 ? (
          <p className={styles.lead}>
            {streaming
              ? '正在查找出处…'
              : latestAssistant
                ? '这条回答没有标注出处，请谨慎参考。'
                : '回答后，这里会列出出处，点击即可核对原文。'}
          </p>
        ) : (
          <ol className={styles.citationList}>
            {citations.map((citation) => {
              const detailView = citationDetails[citation.citation_id];
              const detail = detailView?.detail;
              const semantic = semanticSupportLabel(
                detail?.semantic_support ?? citation.semantic_support,
              );
              const availability = detail
                ? sourceAvailabilityLabel(detail)
                : detailView?.loading
                  ? '正在确认原文…'
                  : detailView?.error
                    ? '原文状态暂时无法确认'
                    : '正在确认原文…';
              return (
                <li key={`${citation.citation_index}-${citation.citation_id}`}>
                  <button
                    type="button"
                    className={styles.citationCard}
                    onClick={() => onCitationClick(citation)}
                    aria-label={`打开引用 ${citation.citation_index}：${citation.document_title}`}
                  >
                    <span className={styles.citationIndex}>[{citation.citation_index}]</span>
                    <span className={styles.citationBody}>
                      <strong>{citation.document_title}</strong>
                      <small>
                        {[citation.course_name, citation.semester_name]
                          .filter(Boolean)
                          .join(' · ') || '课程信息未填写'}
                      </small>
                      <span className={styles.citationBottom}>
                        {citation.page_no ? `第 ${citation.page_no} 页` : null}
                        {citation.relevance && (
                          <Tag
                            color={
                              citation.relevance === 'high'
                                ? 'green'
                                : citation.relevance === 'medium'
                                  ? 'gold'
                                  : 'default'
                            }
                          >
                            {RELEVANCE_LABEL[citation.relevance]}
                          </Tag>
                        )}
                      </span>
                      <span className={styles.trustTags}>
                        {detail?.is_valid === false ? <Tag color="warning">引用已失效</Tag> : null}
                        <Tag color="default">{semantic}</Tag>
                        <span>{availability}</span>
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        )}
        <div className={styles.citationFootnote}>
          <ShieldCheck size={14} aria-hidden="true" />
          <span>点击任意一条可打开原文核对。能打开原文，不代表内容一定支持这条回答。</span>
        </div>
      </section>

      {(degradedReason || streamError) && (
        <section className={`${styles.card} ${styles.stateCard}`} aria-label="回答提示">
          <h2>回答提示</h2>
          {retrievalInfo && (
            <p className={styles.lead}>共找到 {retrievalInfo.total} 条相关资料。</p>
          )}
          {degradedReason && (
            <Alert
              type="warning"
              showIcon
              message="这次回答没有完整生成"
              description={degradedReason}
            />
          )}
          {streamError && (
            <Alert
              type={streamError.recoverable ? 'warning' : 'error'}
              showIcon
              message="回答过程中的提示"
              description={streamError.message}
            />
          )}
          {streamError?.recoverable && streaming && (
            <p className={styles.note}>页面会继续尝试接收后面的内容。</p>
          )}
        </section>
      )}

      <div className={styles.bottomActions}>
        <Link to="/library">
          <Button size="small" type="text">
            去资料库
          </Button>
        </Link>
      </div>
    </div>
  );
}
