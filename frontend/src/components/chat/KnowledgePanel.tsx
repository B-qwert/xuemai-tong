import { Alert, Button, Tag } from 'antd';
import { BookMarked, ExternalLink, Network, Quote, ShieldCheck } from 'lucide-react';
import { Link } from 'react-router-dom';

import { getApiMode } from '@/api/client';
import { useChatStore } from '@/stores/chatStore';
import type { CitationSummary } from '@/types/chat';
import { RELEVANCE_LABEL } from '@/utils/labels';

import styles from './KnowledgePanel.module.css';

interface KnowledgePanelProps {
  onCitationClick: (citation: CitationSummary) => void;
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
  const latestAssistant = [...messages].reverse().find((message) => message.role === 'assistant');
  const isStreamingCurrent = streaming && latestAssistant?.id === activeAssistantId;
  const citations = isStreamingCurrent
    ? liveCitations
    : (latestAssistant?.citations ?? liveCitations);
  const graphHref =
    graphHighlightIds.length > 0
      ? `/graph?highlight=${encodeURIComponent(graphHighlightIds.join(','))}`
      : '/graph';

  return (
    <div className={styles.panel}>
      <section className={styles.card} aria-labelledby="chat-graph-heading">
        <div className={styles.cardHead}>
          <h2 id="chat-graph-heading">
            <Network size={16} aria-hidden="true" />
            知识脉络
          </h2>
          {mode === 'mock' && <Tag color="gold">模拟图谱</Tag>}
        </div>
        {graphHighlightIds.length > 0 ? (
          <>
            <p className={styles.lead}>
              本次回答收到 <strong>{graphHighlightIds.length}</strong> 个后端高亮标识。
            </p>
            <div className={styles.idList} aria-label="高亮节点标识">
              {graphHighlightIds.map((id) => (
                <code key={id} title={id}>
                  {id}
                </code>
              ))}
            </div>
            <p className={styles.note}>
              图谱页只高亮与当前范围节点 ID
              精确匹配的项，不做模糊匹配；高亮标识本身不生成节点或关系。
            </p>
          </>
        ) : (
          <p className={styles.lead}>
            提问后，后端如返回知识脉络高亮，会显示在这里。你也可以直接进入图谱页，按课程、概念和资料查询。
          </p>
        )}
        <Link to={graphHref} className={styles.primaryLink}>
          {graphHighlightIds.length > 0 ? '打开图谱查看高亮' : '浏览知识脉络'}
          <ExternalLink size={13} aria-hidden="true" />
        </Link>
      </section>

      <section className={styles.card} aria-labelledby="chat-citations-heading">
        <div className={styles.cardHead}>
          <h2 id="chat-citations-heading">
            <Quote size={16} aria-hidden="true" />
            回答引用
          </h2>
          <span className={styles.count}>{citations.length}</span>
        </div>
        {citations.length === 0 ? (
          <p className={styles.lead}>
            {streaming
              ? '回答生成中，引用事件到达后会显示在这里。'
              : '当前回答没有显示引用。回答中的 [n] 由后端引用事件给出；本页面不会补造引用编号、页码或来源文本。'}
          </p>
        ) : (
          <ol className={styles.citationList}>
            {citations.map((citation) => (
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
                      {[citation.course_name, citation.semester_name].filter(Boolean).join(' · ') ||
                        '课程与学期未提供'}
                    </small>
                    <span className={styles.citationBottom}>
                      {citation.page_no ? `第 ${citation.page_no} 页` : '页码未提供'}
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
                  </span>
                </button>
              </li>
            ))}
          </ol>
        )}
        <div className={styles.citationFootnote}>
          <ShieldCheck size={14} aria-hidden="true" />
          <span>引用合法或有引用记录，不等于语义事实已核验。</span>
        </div>
      </section>

      {(retrievalInfo || degradedReason || streamError) && (
        <section className={`${styles.card} ${styles.stateCard}`} aria-label="本次生成状态">
          <h2>
            <BookMarked size={16} aria-hidden="true" />
            本次生成状态
          </h2>
          {retrievalInfo && (
            <p className={styles.lead}>
              检索证据统计：共 {retrievalInfo.total} 条结果，top_k {retrievalInfo.top_k}。
            </p>
          )}
          {degradedReason && (
            <Alert type="warning" showIcon message="已安全降级" description={degradedReason} />
          )}
          {streamError && (
            <Alert
              type={streamError.recoverable ? 'warning' : 'error'}
              showIcon
              message="后端返回的流式提示"
              description={`${streamError.code} · ${streamError.message}`}
            />
          )}
          {streamError?.recoverable && streaming && (
            <p className={styles.note}>
              这是可恢复错误；页面会继续接收后续事件，直到收到 done 或连接终止。
            </p>
          )}
        </section>
      )}

      <div className={styles.bottomActions}>
        <Link to="/library">
          <Button size="small" type="text">
            查看资料库
          </Button>
        </Link>
      </div>
    </div>
  );
}
