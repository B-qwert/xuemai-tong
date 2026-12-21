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
  TerminalSquare,
  XCircle,
} from 'lucide-react';

import type { ApiError } from '@/api/client';
import type { AgentRun, AgentStep, RetrievalInfo, StepStatus } from '@/types/chat';
import { formatCount, formatDuration, truncate } from '@/utils/format';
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
  /** 消息下方“查看执行轨迹”入口递增该信号，展开并定位到当前轨迹。 */
  openSignal?: number;
}

const STATUS_LABEL: Record<StepStatus, string> = {
  running: '执行中',
  succeeded: '已完成',
  failed: '失败',
  skipped: '已跳过',
};

function StatusIcon({ status }: { status: StepStatus }): React.ReactElement {
  if (status === 'running') {
    return <LoaderCircle size={17} className={styles.spin} aria-hidden="true" />;
  }
  if (status === 'succeeded') return <CheckCircle2 size={17} aria-hidden="true" />;
  if (status === 'failed') return <XCircle size={17} aria-hidden="true" />;
  return <MinusCircle size={17} aria-hidden="true" />;
}

function ToolIcon({ name }: { name?: string | null }): React.ReactElement {
  if (name === 'search_knowledge') return <Search size={15} aria-hidden="true" />;
  if (name === 'trace_knowledge') return <GitBranch size={15} aria-hidden="true" />;
  if (name === 'locate_source') return <MapPin size={15} aria-hidden="true" />;
  return <TerminalSquare size={15} aria-hidden="true" />;
}

function inputSummary(step: AgentStep): string | null {
  if (!step.input_json) return null;
  const argsSummary = step.input_json.args_summary;
  if (typeof argsSummary === 'string' && argsSummary.trim())
    return truncate(argsSummary.trim(), 180);
  try {
    return truncate(JSON.stringify(step.input_json), 180);
  } catch {
    return null;
  }
}

function countLabel(toolName: string | null | undefined, count: number): string {
  if (toolName === 'search_knowledge') return `检索命中数量：${count}`;
  if (toolName === 'trace_knowledge') return `脉络结果数量：${count}`;
  if (toolName === 'locate_source') return `定位结果数量：${count}`;
  return `结果数量：${count}`;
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
  const [expanded, setExpanded] = useState(streaming);

  useEffect(() => {
    setExpanded(streaming);
  }, [streaming]);

  useEffect(() => {
    if (openSignal > 0) setExpanded(true);
  }, [openSignal]);

  const steps = trace?.steps ?? [];
  const toolCalls =
    trace?.tool_call_count ?? steps.filter((step) => step.step_type === 'tool').length;
  const tokens = trace?.total_tokens ?? 0;
  const latency = trace?.total_latency_ms ?? null;
  const summaryParts = [
    toolCalls > 0 ? `工具调用 ${toolCalls} 次` : '工具调用 0 次',
    latency != null ? `耗时 ${formatDuration(latency)}` : null,
    tokens > 0 ? `${formatCount(tokens)} tokens` : null,
  ].filter(Boolean);

  return (
    <section
      className={`${styles.panel} ${streaming ? styles.panelLive : ''}`}
      aria-label="智能体执行轨迹"
    >
      <button
        type="button"
        className={styles.toggle}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className={styles.toggleLeft}>
          <CircleDashed size={16} aria-hidden="true" />
          <strong>执行轨迹</strong>
          {streaming && <Tag color="processing">生成中</Tag>}
          {mock && <Tag color="gold">模拟数据</Tag>}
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
            仅展示后端公开的步骤、工具调用、状态与结果摘要；不展示模型隐藏推理、完整提示词或完整上下文。
            {mock && ' 当前轨迹来自仓库 Mock 回放，并非真实后端运行。'}
          </p>

          {error && (
            <Alert
              className={styles.error}
              type="error"
              showIcon
              message="执行轨迹加载失败"
              description={`${error.code} · ${error.message}`}
            />
          )}

          {loading && steps.length === 0 && (
            <div className={styles.placeholder} role="status">
              正在加载公开执行步骤…
            </div>
          )}

          {!loading && !error && steps.length === 0 && !retrievalInfo && !degradedReason && (
            <div className={styles.placeholder}>暂无公开的执行步骤。</div>
          )}

          {retrievalInfo && (
            <div className={styles.retrieval} aria-label="检索统计">
              <strong>检索证据统计</strong>
              <span>返回 {retrievalInfo.total} 条</span>
              <span>top_k {retrievalInfo.top_k}</span>
              {Object.entries(retrievalInfo.filters ?? {}).length > 0 && (
                <span>
                  筛选：
                  {Object.entries(retrievalInfo.filters)
                    .map(
                      ([key, value]) =>
                        `${key}=${Array.isArray(value) ? value.join('/') : String(value)}`,
                    )
                    .join('，')}
                </span>
              )}
            </div>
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
                const output = step.output_summary ?? step.summary;
                const statusText = STATUS_LABEL[step.status] ?? step.status;
                return (
                  <li key={`${step.step_index}-${step.step_type}`} className={styles.step}>
                    <span className={`${styles.statusIcon} ${styles[`status_${step.status}`]}`}>
                      <StatusIcon status={step.status} />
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
                          {isTool && step.tool_name && (
                            <code className={styles.toolCode}>{step.tool_name}</code>
                          )}
                        </div>
                        <span className={styles.statusText}>
                          {statusText}
                          {step.latency_ms != null ? ` · ${formatDuration(step.latency_ms)}` : ''}
                        </span>
                      </div>
                      {purpose && <p className={styles.purpose}>{purpose}</p>}
                      {args && <p className={styles.detailLine}>公开参数摘要：{args}</p>}
                      {output && <p className={styles.output}>{output}</p>}
                      {isTool && typeof step.count === 'number' && (
                        <p className={styles.count}>{countLabel(step.tool_name, step.count)}</p>
                      )}
                      {step.status === 'failed' && step.error_message && (
                        <p className={styles.stepError}>失败原因：{step.error_message}</p>
                      )}
                      {isTool && mock && toolNameIsBeyondP0(step.tool_name) && (
                        <p className={styles.p1Note}>
                          Mock 样例包含 P1 工具 {step.tool_name}{' '}
                          的调用，仅用于轨迹展示，不代表当前阶段已交付该工具。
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
              message="安全降级状态"
              description={degradedReason}
            />
          )}

          <div className={styles.footer}>
            {trace?.intent && <span>意图：{AGENT_INTENT_LABEL[trace.intent] ?? trace.intent}</span>}
            {trace?.total_latency_ms != null && (
              <span>总耗时：{formatDuration(trace.total_latency_ms)}</span>
            )}
            {trace?.total_tokens != null && trace.total_tokens > 0 && (
              <span>tokens：{formatCount(trace.total_tokens)}</span>
            )}
            {trace?.retry_count != null && trace.retry_count > 0 && (
              <span>重试：{trace.retry_count} 次</span>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

function toolNameIsBeyondP0(name?: string | null): boolean {
  return (
    Boolean(name) && !['search_knowledge', 'trace_knowledge', 'locate_source'].includes(name ?? '')
  );
}
