/**
 * Mock SSE 回放：明确标记为模拟剧本。
 * 事件负载来自 docs/contracts/mock/sse-events.json，通过真实 ReadableStream +
 * 与真实模式相同的 SSE 解析器消费；不会访问网络或调用任何大模型 API。
 */

import { MOCK_STREAM_SPEED } from '@/config';
import { fixtures, type SseFixtureEvent } from '@/mock/fixtures';
import { getMockDatabase, type MockSelectedHistoryVersion } from '@/mock/mockDatabase';
import type {
  AgentIntent,
  AgentRun,
  AgentStep,
  AnswerTrustFields,
  ChatMessage,
  ChatRequest,
  CitationDetail,
  CitationSummary,
  SseEventName,
} from '@/types/chat';
import type { HistoryScope } from '@/types/history';
import { cloneHistoryScope, currentOnlyScope, normalizeRequestFilters } from '@/utils/historyScope';

type ScenarioKey = 'trace' | 'degraded' | 'multi_tool' | 'no_evidence' | 'mixed_history';

interface WorkingEvent {
  delay_ms?: number;
  event: SseEventName;
  data: Record<string, unknown>;
}

function chooseScenario(question: string): ScenarioKey {
  if (
    question.includes('无答案') ||
    question.includes('没有资料') ||
    question.includes('无充分') ||
    question.includes('资料不足')
  ) {
    return 'no_evidence';
  }
  if (
    question.includes('引用失效') ||
    question.includes('历史引用') ||
    question.includes('混合引用')
  ) {
    return 'mixed_history';
  }
  if (question.includes('降级') || question.includes('LLM')) return 'degraded';
  if (question.includes('Dijkstra') || question.includes('课设')) return 'multi_tool';
  return 'trace';
}

function scenarioEvents(key: ScenarioKey): { description: string; events: SseFixtureEvent[] } {
  if (key === 'no_evidence') {
    return {
      description: '前端 Mock 附加场景：无充分资料（非共享契约数据）',
      events: [
        {
          delay_ms: 180,
          event: 'agent_start',
          data: {
            run_id: 'run_mock_no_evidence',
            session_id: 'ses_mock_no_evidence',
            user_message_id: 'msg_mock_no_evidence_user',
            degraded_mode: false,
          },
        },
        {
          delay_ms: 280,
          event: 'plan_ready',
          data: {
            intent: 'search',
            plan: [
              {
                step: 1,
                tool: 'search_knowledge',
                args_summary: '查询: 当前问题（Mock 无充分资料演示）',
              },
            ],
          },
        },
        {
          delay_ms: 100,
          event: 'tool_start',
          data: {
            step: 1,
            tool: 'search_knowledge',
            args_summary: '查询: 当前所选范围',
          },
        },
        {
          delay_ms: 300,
          event: 'tool_result',
          data: {
            step: 1,
            tool: 'search_knowledge',
            ok: true,
            summary: '未检索到可用证据',
            latency_ms: 300,
            count: 0,
          },
        },
        {
          delay_ms: 100,
          event: 'retrieval_result',
          data: { total: 0, top_k: 8, filters: { semester_ids: null, course_ids: null } },
        },
        {
          delay_ms: 150,
          event: 'answer_delta',
          data: {
            delta:
              '在当前所选资料范围内，没有找到足够证据回答这个问题，因此不能给出有依据的结论。请放宽学期、课程或资料类型范围，或先上传并完成索引相关资料。',
          },
        },
        {
          delay_ms: 200,
          event: 'done',
          data: {
            run_id: 'run_mock_no_evidence',
            message_id: 'msg_mock_no_evidence_assistant',
            status: 'degraded',
            total_latency_ms: 1010,
            total_tokens: 0,
            tool_call_count: 1,
            degraded: true,
            degraded_reason: 'fallback_no_evidence',
            citation_status: 'none',
            evidence_supported: false,
            semantic_support: 'not_checked',
          },
        },
      ],
    };
  }
  if (key === 'mixed_history') {
    return {
      description: '前端 Mock 附加场景：混合引用与历史失效（非共享契约数据）',
      events: [
        {
          delay_ms: 180,
          event: 'agent_start',
          data: {
            run_id: 'run_mock_mixed_history',
            session_id: 'ses_mock_mixed_history',
            user_message_id: 'msg_mock_mixed_history_user',
            degraded_mode: false,
          },
        },
        {
          delay_ms: 260,
          event: 'plan_ready',
          data: {
            intent: 'locate',
            plan: [
              {
                step: 1,
                tool: 'locate_source',
                args_summary: '定位: 两段历史引用（含失效来源）',
              },
            ],
          },
        },
        {
          delay_ms: 100,
          event: 'tool_start',
          data: {
            step: 1,
            tool: 'locate_source',
            args_summary: '定位: 两段历史引用（含失效来源）',
          },
        },
        {
          delay_ms: 320,
          event: 'tool_result',
          data: {
            step: 1,
            tool: 'locate_source',
            ok: true,
            summary: '定位到 2 条引用，其中 1 条引用已失效',
            latency_ms: 320,
            count: 2,
          },
        },
        {
          delay_ms: 120,
          event: 'citation',
          data: {
            citation_index: 1,
            citation_id: 'cit_01HQ0000000000000000001',
            document_title: '最优化方法讲义',
            semester_name: '2024-2025学年第一学期',
            course_name: '最优化方法',
            page_no: 18,
            quote:
              '梯度下降法是最基础的一阶迭代优化方法，其更新规则为 θ := θ - α∇J(θ)，其中 α 为学习率。',
            relevance: 'high',
            is_valid: true,
            file_available: true,
            semantic_support: 'not_checked',
          },
        },
        {
          delay_ms: 120,
          event: 'citation',
          data: {
            citation_index: 2,
            citation_id: 'cit_01HQ0000000000000000003',
            document_title: '操作系统实验指导',
            semester_name: '2024-2025学年第二学期',
            course_name: '操作系统',
            page_no: 22,
            quote: '（原文快照）时间片轮转调度中，时间片大小的选择会影响上下文切换开销与响应时间。',
            relevance: 'medium',
            is_valid: false,
            file_available: false,
            semantic_support: 'not_checked',
          },
        },
        {
          delay_ms: 140,
          event: 'answer_delta',
          data: {
            delta:
              '资料中给出了梯度下降的基本更新规则[1]。另有一条历史引用指向已经失效的操作系统实验指导[2]，它只能保留为来源快照，不能作为当前有效证据。',
          },
        },
        {
          delay_ms: 200,
          event: 'done',
          data: {
            run_id: 'run_mock_mixed_history',
            message_id: 'msg_mock_mixed_history_assistant',
            status: 'degraded',
            total_latency_ms: 950,
            total_tokens: 0,
            tool_call_count: 1,
            degraded: true,
            degraded_reason: 'fallback_mixed_citations',
            citation_status: 'mixed',
            evidence_supported: false,
            semantic_support: 'not_checked',
            invalid_citations: ['cit_01HQ0000000000000000003'],
          },
        },
      ],
    };
  }
  if (key === 'degraded') {
    return {
      description: fixtures.sse.scenario_degraded.description ?? '降级演示',
      events: fixtures.sse.scenario_degraded.events,
    };
  }
  if (key === 'multi_tool') {
    return {
      description: fixtures.sse.scenario_multi_tool.description ?? '多工具演示',
      events: fixtures.sse.scenario_multi_tool.events,
    };
  }
  return { description: '跨学期脉络追溯演示', events: fixtures.sse.events };
}

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function str(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function num(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function sleepMock(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

function buildStepsFromEvents(events: WorkingEvent[]): AgentStep[] {
  const steps: AgentStep[] = [];
  for (const event of events) {
    const data = event.data;
    if (event.event === 'plan_ready') {
      const plan = Array.isArray(data.plan) ? data.plan : [];
      steps.push({
        step_index: 0,
        step_type: 'node',
        node_name: 'plan',
        node_label: '制定检索计划',
        status: 'succeeded',
        summary: `识别意图：${str(data.intent) || '未知'}；计划调用 ${plan.length} 个工具`,
        input_json: null,
        output_summary: null,
        latency_ms: null,
      });
    } else if (event.event === 'tool_start') {
      const index = num(data.step, steps.length + 1);
      const existing = steps.find((step) => step.step_index === index);
      if (existing) {
        existing.status = 'running';
        existing.tool_name = str(data.tool);
        existing.input_json = { args_summary: str(data.args_summary) };
      } else {
        steps.push({
          step_index: index,
          step_type: 'tool',
          tool_name: str(data.tool),
          input_json: { args_summary: str(data.args_summary) },
          status: 'running',
          output_summary: null,
          latency_ms: null,
          summary: null,
        });
      }
    } else if (event.event === 'tool_result') {
      const index = num(data.step, steps.length + 1);
      const ok = data.ok === true;
      const update: Partial<AgentStep> = {
        status: ok ? 'succeeded' : 'failed',
        tool_name: str(data.tool),
        output_summary: str(data.summary),
        summary: str(data.summary),
        latency_ms: num(data.latency_ms, 0),
        error_message: ok ? null : str(data.summary) || '工具执行失败',
        count: typeof data.count === 'number' ? data.count : null,
      };
      const existing = steps.find((step) => step.step_index === index);
      if (existing) Object.assign(existing, update);
      else {
        steps.push({
          step_index: index,
          step_type: 'tool',
          ...update,
          status: update.status ?? 'succeeded',
        });
      }
    }
  }
  return steps;
}

const MOCK_HISTORY_QUOTE =
  '【临时 Mock 历史范围演示】这是一段用于验证版本归属界面的合成摘录，不对应真实资料正文，也不代表检索结果。';

function buildHistoryScopeScenario(
  versions: MockSelectedHistoryVersion[],
  ids: {
    runId: string;
    sessionId: string;
    userMessageId: string;
    assistantMessageId: string;
    citationId: string;
    now: string;
  },
): { events: WorkingEvent[]; citation: CitationDetail } {
  const source = versions.find((item) => !item.is_current) ?? versions[0];
  if (!source) throw new Error('Mock 历史范围演示需要至少一个已选版本。');
  const versionIds = versions.map((item) => item.version_id);
  const selectedLabel = versions
    .map(
      (item) =>
        `${item.document_title} v${item.version_no}（${item.is_current ? '当前版本' : '历史版本'}）`,
    )
    .join('、');
  const chunkId = `mock_history_chunk_${ids.citationId}`;
  const citation: CitationDetail = {
    id: ids.citationId,
    message_id: ids.assistantMessageId,
    citation_index: 1,
    chunk_id: chunkId,
    document: {
      id: source.document_id,
      title: source.document_title,
      doc_type: source.doc_type,
    },
    version: {
      id: source.version_id,
      version_no: source.version_no,
      file_ext: source.file_ext,
    },
    semester:
      source.semester_id && source.semester_name
        ? { id: source.semester_id, name: source.semester_name }
        : null,
    course:
      source.course_id && source.course_name
        ? { id: source.course_id, name: source.course_name }
        : null,
    page_no: null,
    section_path: 'Mock 历史范围演示（非真实定位）',
    quote: MOCK_HISTORY_QUOTE,
    char_offset_start: 0,
    char_offset_end: MOCK_HISTORY_QUOTE.length,
    relevance: null,
    // 仅模拟“引用记录仍有效、来源文件不可访问”的界面分支；不是实际文件能力。
    is_valid: true,
    file_available: false,
    file_url: null,
    semantic_support: 'not_checked',
    document_title: source.document_title,
    created_at: ids.now,
  };
  const echo = { include_history: true, version_ids: versionIds };
  const citationSummary: CitationSummary = {
    citation_index: 1,
    citation_id: ids.citationId,
    document_title: source.document_title,
    document_id: source.document_id,
    version_id: source.version_id,
    chunk_id: chunkId,
    course_name: source.course_name,
    semester_name: source.semester_name,
    section_path: 'Mock 历史范围演示（非真实定位）',
    page_no: null,
    quote: MOCK_HISTORY_QUOTE,
    relevance: null,
    is_valid: true,
    file_available: false,
    semantic_support: 'not_checked',
  };
  return {
    citation,
    events: [
      {
        delay_ms: 120,
        event: 'agent_start',
        data: {
          run_id: ids.runId,
          session_id: ids.sessionId,
          user_message_id: ids.userMessageId,
          degraded_mode: false,
          ...echo,
        },
      },
      {
        delay_ms: 160,
        event: 'plan_ready',
        data: {
          intent: 'search',
          plan: [
            {
              step: 1,
              tool: 'search_knowledge',
              args_summary: '查询: 当前问题（临时 Mock 显式范围演示）',
            },
          ],
        },
      },
      {
        delay_ms: 80,
        event: 'tool_start',
        data: {
          step: 1,
          tool: 'search_knowledge',
          args_summary: `显式版本: ${versionIds.length} 个（临时 Mock）`,
        },
      },
      {
        delay_ms: 160,
        event: 'tool_result',
        data: {
          step: 1,
          tool: 'search_knowledge',
          ok: true,
          summary: `临时 Mock：已回显 ${versionIds.length} 个显式版本`,
          latency_ms: 160,
          count: 1,
        },
      },
      {
        delay_ms: 80,
        event: 'retrieval_result',
        data: {
          total: 1,
          top_k: 1,
          filters: {
            semester_ids: null,
            course_ids: null,
            doc_types: null,
            ...echo,
          },
        },
      },
      {
        delay_ms: 100,
        event: 'citation',
        data: citationSummary as unknown as Record<string, unknown>,
      },
      {
        delay_ms: 140,
        event: 'answer_delta',
        data: {
          delta: `【临时 Mock 历史范围回显】本次显式选择的版本为：${selectedLabel}。这是一段用于验证范围边界的固定演示回答，不代表真实检索或模型生成；来源仅绑定所选版本，语义支持仍未核验[1]。`,
        },
      },
      {
        delay_ms: 140,
        event: 'done',
        data: {
          run_id: ids.runId,
          message_id: ids.assistantMessageId,
          status: 'succeeded',
          total_latency_ms: 840,
          total_tokens: 0,
          tool_call_count: 1,
          degraded: false,
          degraded_reason: null,
          citation_status: 'valid',
          evidence_supported: true,
          semantic_support: 'not_checked',
          invalid_citations: [],
          ...echo,
        },
      },
    ],
  };
}

function prepareMockStream(request: ChatRequest): {
  events: WorkingEvent[];
  commit: () => void;
  description: string;
} {
  const db = getMockDatabase();
  const historySelection = db.resolveChatHistoryScope(request);
  const scenario = historySelection ? null : chooseScenario(request.question);
  const source = historySelection ? null : scenarioEvents(scenario as ScenarioKey);
  let events: WorkingEvent[] = source
    ? source.events.map((item) => ({
        delay_ms: item.delay_ms,
        event: item.event,
        data: structuredClone(asRecord(item.data)),
      }))
    : [];
  let sessionId = request.session_id ?? null;
  if (!sessionId) {
    sessionId = db.createSession({ title: request.question.slice(0, 30) }).id;
  }

  const runId = db.nextId('run');
  const userMessageId = db.nextId('msg');
  const assistantMessageId = db.nextId('msg');
  const now = new Date().toISOString();
  let historyCitation: CitationDetail | null = null;
  if (historySelection) {
    const built = buildHistoryScopeScenario(historySelection.versions, {
      runId,
      sessionId: sessionId as string,
      userMessageId,
      assistantMessageId,
      citationId: db.nextId('cit'),
      now,
    });
    events = built.events;
    historyCitation = built.citation;
  }

  const requestedScope: HistoryScope = historySelection?.scope ?? currentOnlyScope();
  const requestedFilters = normalizeRequestFilters({
    semester_ids: request.semester_ids ?? undefined,
    course_ids: request.course_ids ?? undefined,
    doc_types: request.doc_types ?? undefined,
  });
  const citations: CitationSummary[] = [];
  let answerText = '';
  let intent: AgentIntent | null = null;
  let doneData: Record<string, unknown> | null = null;
  let errorData: Record<string, unknown> | null = null;

  for (const event of events) {
    // 最终契约只用 scope；清除第一轮临时 Mock 的 history_scope/顶层 include_history/version_ids 回显。
    delete event.data.history_scope;
    if (event.event !== 'retrieval_result') {
      delete event.data.include_history;
      delete event.data.version_ids;
    }
    if (event.event === 'agent_start') {
      event.data.run_id = runId;
      event.data.session_id = sessionId;
      event.data.user_message_id = userMessageId;
    } else if (event.event === 'plan_ready') {
      // 旧共享样例的废弃字段只在回放时忽略，不修改只读 JSON。
      delete event.data.confidence;
      intent = str(event.data.intent) as AgentIntent;
    } else if (event.event === 'answer_delta') {
      answerText += str(event.data.delta);
    } else if (event.event === 'citation') {
      const rawCitation = asRecord(event.data);
      const citationId = str(rawCitation.citation_id);
      if (citationId && (!rawCitation.document_id || !rawCitation.version_id)) {
        try {
          const detail = db.getCitation(citationId);
          rawCitation.document_id = detail.document?.id ?? null;
          rawCitation.version_id = detail.version?.id ?? null;
          rawCitation.chunk_id = detail.chunk_id ?? null;
          rawCitation.section_path = detail.section_path ?? null;
        } catch {
          // 即使旧自定义 Mock 引用详情缺失，也只标注 is_current=null，不造身份。
        }
      }
      const enriched = db.enrichCitationEvent(rawCitation as unknown as CitationSummary);
      event.data = enriched as unknown as Record<string, unknown>;
      citations.push(structuredClone(enriched));
    } else if (event.event === 'error') {
      errorData = event.data;
    } else if (event.event === 'done') {
      event.data.run_id = runId;
      event.data.message_id = assistantMessageId;
      doneData = event.data;
    }
  }

  const retrievedVersionIds: string[] = historySelection
    ? historySelection.versions.map((item) => item.version_id)
    : [
        ...new Set(
          citations
            .map((item) => item.version_id)
            .filter((item): item is string => typeof item === 'string' && item.length > 0),
        ),
      ];
  const historyMode = historySelection ? 'scoped_retrieval_only' : null;

  for (const event of events) {
    if (event.event === 'agent_start' || event.event === 'done') {
      event.data.scope = cloneHistoryScope(requestedScope);
    }
    if (event.event === 'retrieval_result') {
      const existing = asRecord(event.data.filters);
      event.data.filters = {
        ...existing,
        semester_ids: [...requestedFilters.semester_ids],
        course_ids: [...requestedFilters.course_ids],
        doc_types: [...requestedFilters.doc_types],
        include_history: requestedScope.include_history,
        version_ids: [...requestedScope.version_ids],
        scope: cloneHistoryScope(requestedScope),
      };
      event.data.scope = cloneHistoryScope(requestedScope);
      event.data.retrieved_version_ids = [...retrievedVersionIds];
      if (historyMode) event.data.history_mode = historyMode;
    }
  }

  const finalDone = doneData ?? {
    status: 'failed',
    message_id: assistantMessageId,
    run_id: runId,
    total_latency_ms: 0,
    total_tokens: 0,
    tool_call_count: 0,
    degraded: false,
    degraded_reason: null,
  };
  const status = str(finalDone.status) || 'failed';
  const succeeded = status === 'succeeded';
  const degraded =
    finalDone.degraded === true || status === 'degraded' || status.startsWith('fallback_');
  const failed = !succeeded && !degraded;

  const buildRun = (): AgentRun => {
    const template =
      scenario === 'degraded'
        ? fixtures.agentRuns.run_degraded
        : scenario === 'trace'
          ? fixtures.agentRuns.run
          : null;
    const scopeFields = {
      requested_scope: cloneHistoryScope(requestedScope),
      requested_filters: {
        semester_ids: [...requestedFilters.semester_ids],
        course_ids: [...requestedFilters.course_ids],
        doc_types: [...requestedFilters.doc_types],
      },
      scope: cloneHistoryScope(requestedScope),
      retrieved_version_ids: [...retrievedVersionIds],
      ...(historyMode ? { history_mode: historyMode } : {}),
    };
    if (template) {
      return {
        ...structuredClone(template),
        id: runId,
        session_id: sessionId as string,
        user_message_id: userMessageId,
        assistant_message_id: assistantMessageId,
        created_at: now,
        finished_at: now,
        ...scopeFields,
      };
    }
    return {
      id: runId,
      session_id: sessionId as string,
      user_message_id: userMessageId,
      assistant_message_id: assistantMessageId,
      intent,
      status: failed ? 'failed' : degraded ? 'degraded' : 'succeeded',
      tool_call_count: num(finalDone.tool_call_count, 0),
      retry_count: 0,
      llm_call_count: 0,
      total_tokens: num(finalDone.total_tokens, 0),
      total_latency_ms: num(finalDone.total_latency_ms, 0),
      degraded_reason: str(finalDone.degraded_reason) || null,
      created_at: now,
      finished_at: now,
      steps: buildStepsFromEvents(events),
      ...scopeFields,
    };
  };

  const commit = (): void => {
    const trust: AnswerTrustFields = {};
    const citationStatus = str(finalDone.citation_status);
    if (citationStatus)
      trust.citation_status = citationStatus as AnswerTrustFields['citation_status'];
    if (typeof finalDone.evidence_supported === 'boolean') {
      trust.evidence_supported = finalDone.evidence_supported;
    }
    if (typeof finalDone.semantic_support === 'string') {
      trust.semantic_support = finalDone.semantic_support;
    }
    if (Array.isArray(finalDone.invalid_citations)) {
      trust.invalid_citations = finalDone.invalid_citations.filter(
        (item): item is string => typeof item === 'string',
      );
    }
    // 最终契约的 ChatMessage 不带范围；范围由 assistant.agent_run_id 对应的 AgentRun 恢复。
    const userMessage: ChatMessage = {
      id: userMessageId,
      role: 'user',
      content: request.question,
      status: 'completed',
      agent_run_id: null,
      created_at: now,
    };
    const assistantMessage: ChatMessage = {
      id: assistantMessageId,
      role: 'assistant',
      content: answerText,
      status: failed ? 'failed' : degraded ? 'degraded' : 'completed',
      agent_run_id: runId,
      token_count: num(finalDone.total_tokens, 0),
      latency_ms: num(finalDone.total_latency_ms, 0),
      created_at: now,
      citations: structuredClone(citations),
      degraded_reason: str(finalDone.degraded_reason) || null,
      ...trust,
    };
    const run = buildRun();
    db.recordMockStream({
      sessionId: sessionId as string,
      userMessage,
      assistantMessage,
      run,
      ...(historyCitation ? { citations: [historyCitation] } : {}),
    });
    void errorData;
  };

  return {
    events,
    commit,
    description:
      source?.description ??
      '前端 Mock 历史范围场景（适配 stage08-round-02-shared-contract-v1，非真实后端）',
  };
}

/**
 * 返回符合 text/event-stream 字节格式的模拟流。每个事件被切为多个小字节块，
 * 用于覆盖 UTF-8 增量解码与不完整事件缓冲。
 */
export function createMockChatStream(
  request: ChatRequest,
  signal?: AbortSignal,
): ReadableStream<Uint8Array> {
  const prepared = prepareMockStream(request);
  const encoder = new TextEncoder();
  const localAbort = new AbortController();
  const relayAbort = (): void => localAbort.abort();
  if (signal?.aborted) localAbort.abort();
  else signal?.addEventListener('abort', relayAbort, { once: true });
  const isTest = import.meta.env.MODE === 'test';

  return new ReadableStream<Uint8Array>({
    start(controller) {
      const run = async (): Promise<void> => {
        try {
          for (const event of prepared.events) {
            const rawDelay = isTest ? 0 : Math.round((event.delay_ms ?? 0) / MOCK_STREAM_SPEED);
            await sleepMock(rawDelay, localAbort.signal);
            const frame = `event: ${event.event}\ndata: ${JSON.stringify(event.data)}\n\n`;
            const bytes = encoder.encode(frame);
            // 故意按 19 字节切片，中文可能被切开；TextDecoder(stream:true) 必须正确重组。
            for (let offset = 0; offset < bytes.length; offset += 19) {
              if (localAbort.signal.aborted) throw new DOMException('Aborted', 'AbortError');
              controller.enqueue(bytes.slice(offset, offset + 19));
            }
          }
          prepared.commit();
          controller.close();
        } catch (error) {
          try {
            controller.error(error);
          } catch {
            // 流可能已经被取消或关闭，忽略重复错误。
          }
        } finally {
          signal?.removeEventListener('abort', relayAbort);
        }
      };
      void run();
    },
    cancel() {
      localAbort.abort();
    },
  });
}
