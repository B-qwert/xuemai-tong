import { useEffect, useState } from 'react';
import { Alert, Tag } from 'antd';
import {
  CheckCircle2,
  ChevronDown,
  CircleDashed,
  GitBranch,
  LoaderCircle,
  MapPin,
  MinusCircle,
  Search,
  XCircle,
} from 'lucide-react';

import type { ApiError } from '@/api/client';
import type { AgentRun, AgentStep, RetrievalInfo, StepStatus } from '@/types/chat';
import { formatDuration, truncate } from '@/utils/format';
import { AGENT_INTENT_LABEL, TOOL_PURPOSE, labelForNode, labelForTool } from '@/utils/labels';

import styles from './AgentTracePanel.module.css';

interface AgentTracePanelProps {
  trace: AgentRun | null;
  retrievalInfo?: RetrievalInfo | null;
  streaming?: boolean;
  loading?: boolean;
  error?: ApiError | null;
  degradedReason?: string | null;
  mock?: boolean;
  openSignal?: number;
}

const STATUS_LABEL: Record<StepStatus, string> = {
  running: '进行中',
  succeeded: '已完成',
  failed: '失败',
  skipped: '已跳过',
};

function StatusIcon({
  status,
  active,
}: {
  status: StepStatus;
  active: boolean;
}): React.ReactElement {
  if (status === 'running' && active) {
    return <LoaderCircle size={17} className={styles.spin} aria-hidden="true" />;
  }
  if (status === 'running') return <CircleDashed size={17} aria-hidden="true" />;
  if (status === 'succeeded') return <CheckCircle2 size={17} aria-hidden="true" />;
  if (status === 'failed') return <XCircle size={17} aria-hidden="true" />;
  return <MinusCircle size={17} aria-hidden="true" />;
}

function ToolIcon({ name }: { name?: string | null }): React.ReactElement {
  if (name === 'trace_knowledge') return <GitBranch size={15} aria-hidden="true" />;
  if (name === 'locate_source') return <MapPin size={15} aria-hidden="true" />;
  return <Search size={15} aria-hidden="true" />;
}

/** 即使后端误把密钥放进摘要，也不在界面原样展示。 */
function sanitizePublicText(text: string): string {
  return text
    .replace(/ thinking[\s\S]*?<\/think>/gi, '[已隐藏非公开内容]')
    .replace(/\bsk-[A-Za-z0-9_-]{8,}\b/g, 'sk-***')
    .replace(/(Bearer\s+)[A-Za-z0-9._~+/=-]+/gi, '$1[已隐藏]')
    .replace(
      /\b(api[_-]?key|authorization|password|secret|access_token|refresh_token|cookie)(\s*[:=]\s*)[^\s,;]+/gi,
      '$1$2[已隐藏]',
    );
}

function publicText(text: string, maxLength = 180): string {
  return truncate(sanitizePublicText(text.trim()), maxLength);
}

function inputSummary(step: AgentStep): string | null {
  if (!step.input_json) return null;
  const argsSummary = step.input_json.args_summary;
  if (typeof argsSummary === 'string' && argsSummary.trim()) return publicText(argsSummary, 160);
  return null;
}

export function AgentTracePanel({
  trace,
  retrievalInfo = null,
  streaming = false,
  loading = false,
  error = null,
  degradedReason = null,
  mock = false,
  openSignal = 0,
}: AgentTracePanelProps): React.ReactElement {
  const [expanded, setExpanded] = useState(streaming || openSignal > 0);

  useEffect(() => {
    if (streaming) setExpanded(true);
  }, [streaming]);

  useEffect(() => {
    if (openSignal > 0) setExpanded(true);
  }, [openSignal]);

  const steps = trace?.steps ?? [];
  const toolCalls =
    trace?.tool_call_count ?? steps.filter((step) => step.step_type === 'tool').length;
  const latency = trace?.total_latency_ms ?? null;
  const summaryParts = [
    toolCalls > 0 ? `查找 ${toolCalls} 次` : null,
    latency != null ? `用时 ${formatDuration(latency)}` : null,
  ].filter(Boolean);
  const statusTag =
    !streaming && trace
      ? trace.status === 'succeeded'
        ? { color: 'success' as const, text: '已完成' }
        : trace.status === 'degraded'
          ? { color: 'warning' as const, text: '仅供参考' }
          : { color: 'error' as const, text: '未完成' }
      : null;
  const hasUnresolvedStep = !streaming && steps.some((step) => step.status === 'running');
  const historyScopedOnly =
    trace?.history_mode === 'scoped_retrieval_only' ||
    retrievalInfo?.history_mode === 'scoped_retrieval_only' ||
    trace?.scope?.include_history === true ||
    trace?.requested_scope?.include_history === true ||
    retrievalInfo?.scope?.include_history === true;

  return (
    <section
      className={`${styles.panel} ${streaming ? styles.panelLive : ''}`}
      aria-label="查找过程"
    >
      <button
        type="button"
        className={styles.toggle}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className={styles.toggleLeft}>
          <CircleDashed size={16} aria-hidden="true" />
          <strong>查找过程</strong>
          {streaming && <Tag color="processing">进行中</Tag>}
          {statusTag && <Tag color={statusTag.color}>{statusTag.text}</Tag>}
          {mock && <Tag color="gold">演示数据</Tag>}
        </span>
        <span className={styles.toggleRight}>
          <span className={styles.summaryText}>{summaryParts.join(' · ')}</span>
          <ChevronDown
            size={16}
            aria-hidden="true"
            className={`${styles.chevron} ${expanded ? styles.chevronOpen : ''}`}
          />
        </span>
      </button>

      {expanded && (
        <div className={styles.body}>
          <p className={styles.disclosure}>
            这里只展示查找了哪些资料、找到了什么，不展示模型的内部思考。
            {mock && ' 当前为演示数据。'}
          </p>

          {error && (
            <Alert
              className={styles.error}
              type="error"
              showIcon
              message="查找过程加载失败"
              description={error.message}
            />
          )}

          {loading && steps.length === 0 && (
            <div className={styles.placeholder} role="status">
              正在加载查找步骤…
            </div>
          )}

          {!loading && !error && steps.length === 0 && !retrievalInfo && !degradedReason && (
            <div className={styles.placeholder}>这次回答没有更多过程信息。</div>
          )}

          {historyScopedOnly && (
            <Alert
              type="info"
              showIcon
              message="正在查找旧版本资料"
              description="旧版本只提供当时的原文依据，不展示当前知识关系图。"
            />
          )}

          {retrievalInfo && (
            <p className={styles.retrieval}>
              <strong>共找到 {retrievalInfo.total} 条相关资料</strong>
            </p>
          )}

          {hasUnresolvedStep && (
            <p className={styles.unresolved} role="note">
              有些步骤没有收到明确结果，状态暂不确定。
            </p>
          )}

          {steps.length > 0 && (
            <ol className={styles.steps}>
              {steps.map((step) => {
                const isTool = step.step_type === 'tool';
                const title = isTool
                  ? labelForTool(step.tool_name, step.tool_label)
                  : labelForNode(step.node_name, step.node_label);
                const purpose = isTool && step.tool_name ? TOOL_PURPOSE[step.tool_name] : undefined;
                const args = inputSummary(step);
                const rawOutput = step.output_summary ?? step.summary;
                const output = rawOutput ? publicText(rawOutput, 260) : null;
                const active = streaming && step.status === 'running';
                const statusText =
                  step.status === 'running' && !active
                    ? '状态待确认'
                    : (STATUS_LABEL[step.status] ?? step.status);
                return (
                  <li key={`${step.step_index}-${step.step_type}`} className={styles.step}>
                    <span className={`${styles.statusIcon} ${styles[`status_${step.status}`]}`}>
                      <StatusIcon status={step.status} active={active} />
                      <span className="xm-sr-only">{statusText}</span>
                    </span>
                    <div className={styles.stepBody}>
                      <div className={styles.stepHead}>
                        <div className={styles.stepTitle}>
                          {isTool && (
                            <span className={styles.toolIcon}>
                              <ToolIcon name={step.tool_name} />
                            </span>
                          )}
                          <strong>{title}</strong>
                        </div>
                        <span className={styles.statusText}>
                          {statusText}
                          {step.latency_ms != null ? ` · ${formatDuration(step.latency_ms)}` : ''}
                        </span>
                      </div>
                      {purpose && <p className={styles.purpose}>{purpose}</p>}
                      {args && (
                        <p className={styles.detailLine}>
                          {isTool ? '查找内容' : '步骤摘要'}：{args}
                        </p>
                      )}
                      {output && <p className={styles.output}>{output}</p>}
                      {isTool && typeof step.count === 'number' && (
                        <p className={styles.count}>找到 {step.count} 条相关内容</p>
                      )}
                      {step.status === 'failed' && step.error_message && (
                        <p className={styles.stepError}>
                          原因：{publicText(step.error_message, 200)}
                        </p>
                      )}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}

          {degradedReason && (
            <Alert
              className={styles.degrade}
              type="warning"
              showIcon
              message="这次回答没有完整生成"
              description={degradedReason}
            />
          )}

          {trace?.intent && (
            <div className={styles.footer}>
              <span>查找方式：{AGENT_INTENT_LABEL[trace.intent] ?? trace.intent}</span>
              {trace?.total_latency_ms != null && (
                <span>用时：{formatDuration(trace.total_latency_ms)}</span>
              )}
              {trace?.retry_count != null && trace.retry_count > 0 && (
                <span>重试 {trace.retry_count} 次</span>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
