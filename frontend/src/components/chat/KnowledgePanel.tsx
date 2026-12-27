import { useEffect, useState } from 'react';
import { Alert, Button, Tag } from 'antd';
import { BookMarked, ExternalLink, Network, Quote, ShieldCheck } from 'lucide-react';
import { Link } from 'react-router-dom';

import { getCitation } from '@/api/citations';
import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { useChatStore } from '@/stores/chatStore';
import type { CitationDetail, CitationSummary } from '@/types/chat';
import {
  citationValidityLabel,
  semanticSupportLabel,
  sourceAvailabilityLabel,
} from '@/utils/chatTrust';
import { resolveCitationSummaryRole, resolveCitationVersionRole } from '@/utils/citationSource';
import { historyVersionRoleLabel } from '@/utils/historyScope';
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

  // 右侧卡片与抽屉职责一致：摘要来自 SSE/历史消息，合法性与文件可用性再用引用详情核对。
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
            知识脉络
          </h2>
          {mode === 'mock' && <Tag color="gold">模拟图谱</Tag>}
        </div>
        {historyScopedOnly ? (
          <>
            <Alert
              type="info"
              showIcon
              message="历史范围：图谱关系不可用（scoped_retrieval_only）"
              description="显式历史范围只返回限定版本的检索证据，不提供版本化图谱关系、概念时间线或最早学期。这里不使用当前版本图谱关系替代历史关系；需要当前语料图谱时请切回 current-only 模式。"
            />
            {graphHighlightIds.length > 0 && (
              <Alert
                type="warning"
                showIcon
                message="历史范围下收到 graph_update 高亮标识"
                description="该高亮不构成本次历史范围的图谱关系或证据确认，页面不提供当前图谱高亮跳转。"
              />
            )}
          </>
        ) : graphHighlightIds.length > 0 ? (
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
        {!historyScopedOnly && (
          <Link to={graphHref} className={styles.primaryLink}>
            {graphHighlightIds.length > 0 ? '打开图谱查看高亮' : '浏览知识脉络'}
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
            message="引用校验警告"
            description={
              latestAssistant.citation_status === 'mixed'
                ? 'citation_status=mixed：部分引用不合法，该回答不应视为完整成功。'
                : 'citation_status=invalid：引用不合法，不能再把该回答视为有依据的结论。'
            }
          />
        )}
        {citations.length === 0 ? (
          <p className={styles.lead}>
            {streaming
              ? '等待回答事件；引用事件到达后会显示在这里。'
              : '当前回答没有显示引用。回答中的 [n] 由后端引用事件给出；本页面不会补造引用编号、页码或来源文本。'}
          </p>
        ) : (
          <ol className={styles.citationList}>
            {citations.map((citation) => {
              const detailView = citationDetails[citation.citation_id];
              const detail = detailView?.detail;
              const validity = citationValidityLabel(detail ?? citation);
              const semantic = semanticSupportLabel(
                detail?.semantic_support ?? citation.semantic_support,
              );
              const availability = detail
                ? sourceAvailabilityLabel(detail)
                : detailView?.loading
                  ? '来源状态核对中'
                  : detailView?.error
                    ? `引用详情读取失败（${detailView.error.code}）`
                    : '来源状态待核对';
              const roleResolution = detail
                ? resolveCitationVersionRole(detail)
                : resolveCitationSummaryRole(citation);
              const roleLabel = historyVersionRoleLabel(roleResolution.role);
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
                          .join(' · ') || '课程与学期未提供'}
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
                      <span className={styles.trustTags}>
                        <Tag
                          color={
                            roleResolution.role === 'current'
                              ? 'blue'
                              : roleResolution.role === 'historical'
                                ? 'purple'
                                : 'default'
                          }
                          title={roleResolution.reason ?? undefined}
                        >
                          {roleLabel}
                        </Tag>
                        <Tag color={detail?.is_valid === false ? 'warning' : 'default'}>
                          {validity}
                        </Tag>
                        <Tag>{semantic}</Tag>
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
          <span>
            引用合法、来源文件可访问与语义支持是三件不同的事；有引用记录不等于语义已核验。
          </span>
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
