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
import type { HistoryScope, RequestFilters } from '@/types/history';
import { formatCount, formatDuration, truncate } from '@/utils/format';
import { historyScopeSelectionLabel } from '@/utils/historyScope';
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
  if (name === 'search_knowledge') return <Search size={15} aria-hidden="true" />;
  if (name === 'trace_knowledge') return <GitBranch size={15} aria-hidden="true" />;
  if (name === 'locate_source') return <MapPin size={15} aria-hidden="true" />;
  return <TerminalSquare size={15} aria-hidden="true" />;
}

/** 即使后端误把密钥或标签放进摘要，也不在界面原样展示。 */
function sanitizePublicText(text: string): string {
  return text
    .replace(/<think>[\s\S]*?<\/think>/gi, '[已隐藏非公开内容]')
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
  if (typeof argsSummary === 'string' && argsSummary.trim()) return publicText(argsSummary, 180);
  try {
    return publicText(JSON.stringify(step.input_json), 180);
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

function scopeText(scope: HistoryScope | null | undefined): string {
  if (!scope) return '未提供/未确认';
  if (!scope.include_history) return '默认仅当前版本';
  return `${historyScopeSelectionLabel(scope)}：${scope.version_ids.join('、')}`;
}

function filtersText(filters: RequestFilters | null | undefined): string {
  if (!filters) return '未提供（未知）';
  return [
    `学期=${filters.semester_ids.join('/') || '[]'}`,
    `课程=${filters.course_ids.join('/') || '[]'}`,
    `类型=${filters.doc_types.join('/') || '[]'}`,
  ].join('；');
}

function retrievedText(ids: string[] | null | undefined, present: boolean): string {
  if (!present) return '未提供（未知）';
  if (ids === null || ids === undefined) return 'null（未知）';
  return ids.length > 0 ? `${ids.length} 个：${ids.join('、')}` : '0 个（明确无命中版本）';
}

function filterValueText(value: unknown): string {
  if (Array.isArray(value)) return value.length > 0 ? value.join('/') : '[]';
  if (value === null) return 'null';
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value);
    } catch {
      return '[不可展示的对象]';
    }
  }
  return String(value);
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
  const statusTag =
    !streaming && trace
      ? trace.status === 'succeeded'
        ? { color: 'success' as const, text: '已完成' }
        : trace.status === 'degraded'
          ? { color: 'warning' as const, text: '安全降级' }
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
          {streaming && <Tag color="processing">执行中</Tag>}
          {statusTag && <Tag color={statusTag.color}>{statusTag.text}</Tag>}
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

          {historyScopedOnly && (
            <Alert
              type="info"
              showIcon
              message="历史范围能力限制：scoped_retrieval_only"
              description="显式历史范围的 Agent 追溯只返回限定版本的检索证据，不返回版本化图谱关系、概念时间线或最早学期；不能把当前版本图谱关系当作历史版本关系。需要当前语料图谱时请使用 current-only 模式。"
            />
          )}

          {trace && (
            <div className={styles.retrieval} aria-label="AgentRun范围记录">
              <strong>AgentRun 执行范围记录</strong>
              <span>请求范围：{scopeText(trace.requested_scope)}</span>
              <span>请求过滤：{filtersText(trace.requested_filters)}</span>
              <span>可信 scope：{scopeText(trace.scope)}</span>
              <span>
                实际命中版本：
                {retrievedText(
                  trace.retrieved_version_ids,
                  Object.prototype.hasOwnProperty.call(trace, 'retrieved_version_ids'),
                )}
              </span>
              {trace.scope_validation_warning && (
                <span>范围异常提示：{publicText(trace.scope_validation_warning, 260)}</span>
              )}
            </div>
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
                    .map(([key, value]) => `${key}=${filterValueText(value)}`)
                    .join('，')}
                </span>
              )}
              {retrievalInfo.scope !== undefined && (
                <span>本次检索 scope：{scopeText(retrievalInfo.scope)}</span>
              )}
              <span>
                本次检索命中版本：
                {retrievedText(
                  retrievalInfo.retrieved_version_ids,
                  Object.prototype.hasOwnProperty.call(retrievalInfo, 'retrieved_version_ids'),
                )}
              </span>
            </div>
          )}

          {trace?.public_plan && trace.public_plan.length > 0 && (
            <div className={styles.plan} aria-label="公开执行计划摘要">
              <strong>公开执行计划</strong>
              <ol>
                {trace.public_plan.map((item) => (
                  <li key={`${item.step}-${item.tool}`}>
                    <span>{labelForTool(item.tool)}</span>
                    <small>{publicText(item.args_summary, 140)}</small>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {hasUnresolvedStep && (
            <p className={styles.unresolved} role="note">
              流已结束，但以下工具没有收到明确的 tool_result；其状态显示为“未确认”，不推断为成功。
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
                const output = rawOutput ? publicText(rawOutput, 320) : null;
                const active = streaming && step.status === 'running';
                const statusText =
                  step.status === 'running' && !active
                    ? '状态未确认（流已结束）'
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
                      {isTool && step.status === 'succeeded' && typeof step.count !== 'number' && (
                        <p className={styles.count}>后端未提供证据数量（不推算）</p>
                      )}
                      {step.status === 'failed' && step.error_message && (
                        <p className={styles.stepError}>
                          失败原因：{publicText(step.error_message, 240)}
                        </p>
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
