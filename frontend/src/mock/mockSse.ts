/**
 * Mock SSE 回放：明确标记为模拟剧本。
 * 事件负载来自 docs/contracts/mock/sse-events.json，通过真实 ReadableStream +
 * 与真实模式相同的 SSE 解析器消费；不会访问网络或调用任何大模型 API。
 */

import { MOCK_STREAM_SPEED } from '@/config';
import { fixtures, type SseFixtureEvent } from '@/mock/fixtures';
import { getMockDatabase } from '@/mock/mockDatabase';
import type {
  AgentIntent,
  AgentRun,
  AgentStep,
  AnswerTrustFields,
  ChatMessage,
  ChatRequest,
  CitationSummary,
  SseEventName,
} from '@/types/chat';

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

function prepareMockStream(request: ChatRequest): {
  events: WorkingEvent[];
  commit: () => void;
  description: string;
} {
  const db = getMockDatabase();
  const scenario = chooseScenario(request.question);
  const source = scenarioEvents(scenario);
  const events: WorkingEvent[] = source.events.map((item) => ({
    delay_ms: item.delay_ms,
    event: item.event,
    data: structuredClone(asRecord(item.data)),
  }));
  for (const event of events) {
    if (event.event === 'plan_ready') {
      // 队长第二轮契约已移除该字段；前端副本待共享 Mock 实际交付后同步。
      // 回放时只移除旧样例的废弃字段，不修改 src/mock/data 的只读 JSON。
      delete event.data.confidence;
    }
    if (event.event === 'retrieval_result') {
      const existing = asRecord(event.data.filters);
      event.data.filters = {
        ...existing,
        semester_ids: request.semester_ids ?? existing.semester_ids ?? null,
        course_ids: request.course_ids ?? existing.course_ids ?? null,
        doc_types: request.doc_types ?? existing.doc_types ?? null,
      };
    }
  }
  let sessionId = request.session_id ?? null;
  if (!sessionId) {
    sessionId = db.createSession({ title: request.question.slice(0, 30) }).id;
  }

  const runId = db.nextId('run');
  const userMessageId = db.nextId('msg');
  const assistantMessageId = db.nextId('msg');
  const now = new Date().toISOString();
  const citations: CitationSummary[] = [];
  let answerText = '';
  let intent: AgentIntent | null = null;
  let doneData: Record<string, unknown> | null = null;
  let errorData: Record<string, unknown> | null = null;

  for (const event of events) {
    if (event.event === 'agent_start') {
      event.data.run_id = runId;
      event.data.session_id = sessionId;
      event.data.user_message_id = userMessageId;
    } else if (event.event === 'plan_ready') {
      intent = str(event.data.intent) as AgentIntent;
    } else if (event.event === 'answer_delta') {
      answerText += str(event.data.delta);
    } else if (event.event === 'citation') {
      citations.push(structuredClone(event.data) as unknown as CitationSummary);
    } else if (event.event === 'error') {
      errorData = event.data;
    } else if (event.event === 'done') {
      event.data.run_id = runId;
      event.data.message_id = assistantMessageId;
      doneData = event.data;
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
    if (template) {
      return {
        ...structuredClone(template),
        id: runId,
        session_id: sessionId as string,
        user_message_id: userMessageId,
        assistant_message_id: assistantMessageId,
        created_at: now,
        finished_at: now,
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
    });
    void errorData;
  };

  return { events, commit, description: source.description };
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
