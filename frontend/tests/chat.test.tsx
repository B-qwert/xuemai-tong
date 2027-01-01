/** 智能问答集成：新会话、Mock SSE 流、轨迹、引用抽屉、首次隐私提示与失效引用。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';

import { AppRoutes } from '@/App';
import { AgentTracePanel } from '@/components/chat/AgentTracePanel';
import { CitationDrawer } from '@/components/citations/CitationDrawer';
import { useAppStore } from '@/stores/appStore';
import type { CitationSummary } from '@/types/chat';
import type { AgentRun } from '@/types/chat';

function renderAppAt(path: string): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

const INVALID_CITATION: CitationSummary = {
  citation_index: 3,
  citation_id: 'cit_01HQ0000000000000000003',
  document_title: '操作系统实验指导',
  course_name: '操作系统',
  semester_name: '2024-2025学年第二学期',
  page_no: 22,
  relevance: 'medium',
};

describe('智能问答工作台', () => {
  it('从新会话示例问题发送，接收流式回答、公开轨迹，并打开引用详情', async () => {
    const user = userEvent.setup();
    renderAppAt('/chat');
    await screen.findByRole('heading', { level: 2, name: /想问什么，就从这里开始/ });
    await user.click(screen.getByRole('button', { name: /数据库中的范式与函数依赖是什么关系？/ }));
    expect(screen.getByRole('textbox', { name: '输入学习问题' })).toHaveValue(
      '数据库中的范式与函数依赖是什么关系？',
    );
    await user.click(screen.getByRole('button', { name: '发送' }));

    const log = screen.getByRole('log', { name: '对话消息' });
    expect(await within(log).findByText('我的问题')).toBeInTheDocument();
    expect(
      await within(log).findByText('数据库中的范式与函数依赖是什么关系？'),
    ).toBeInTheDocument();
    expect(await within(log).findByText(/根据你的资料/)).toBeInTheDocument();
    await waitFor(
      () => expect(screen.queryByRole('button', { name: '停止生成' })).not.toBeInTheDocument(),
      { timeout: 8000 },
    );

    // 新会话发送后 URL 语义上变为 /chat/:sessionId，侧栏历史增加一条。
    const newSessionButton = await screen.findByRole('button', {
      name: '打开会话 数据库中的范式与函数依赖是什么关系？',
    });
    await waitFor(() => expect(newSessionButton).toHaveAttribute('aria-current', 'page'));
    expect(screen.getByRole('button', { name: '发送' })).toBeInTheDocument();

    await waitFor(
      () =>
        expect(
          screen.getAllByRole('button', { name: /查看引用 1：/ }).length,
        ).toBeGreaterThan(0),
      { timeout: 8000 },
    );
    const citationButton = screen.getAllByRole('button', { name: /查看引用 1：/ })[0];
    expect(citationButton).toBeDefined();
    await user.click(citationButton as HTMLElement);
    expect(await screen.findByText('原文出处', {}, { timeout: 5000 })).toBeInTheDocument();
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByText(/内容尚未核验/)).toBeInTheDocument();
    expect(within(drawer).getByText('演示模式：不能打开真实原文')).toBeInTheDocument();
    expect(within(drawer).getByText(/演示模式：不能打开真实原文/)).toBeInTheDocument();
    expect(
      within(drawer).getByRole('button', { name: /打开演示样张/ }),
    ).toBeInTheDocument();
    expect(within(drawer).getByText(/梯度下降法是最基础的一阶迭代优化方法/)).toBeInTheDocument();

    // 关闭抽屉后展开查找过程：只展示公开步骤摘要，不展示隐藏推理字段。
    await user.click(within(drawer).getByRole('button', { name: /Close|关闭/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument(), {
      timeout: 5000,
    });
    await waitFor(
      () =>
        expect(screen.getAllByRole('button', { name: '查看查找过程' }).length).toBeGreaterThan(0),
      { timeout: 5000 },
    );
    const traceButton = screen.getAllByRole('button', { name: '查看查找过程' })[0];
    await user.click(traceButton as HTMLElement);
    expect(
      await screen.findByText(/找到 2 个学期、3 门课程的 10 次出现/, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/不展示模型的内部思考/)).toBeInTheDocument();
  }, 60000);

  it('首次进入问答必须先确认隐私提示；确认后记住偏好并出现输入框', async () => {
    const user = userEvent.setup();
    useAppStore.setState({ privacyAcknowledged: false });
    renderAppAt('/chat');
    expect(await screen.findByText('开始前，请了解资料会怎样使用')).toBeInTheDocument();
    expect(screen.getAllByText(/资料片段会发送至 DeepSeek API/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/系统不是完全本地化系统/).length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: '我知道了，开始提问' }));
    await waitFor(() => expect(useAppStore.getState().privacyAcknowledged).toBe(true));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument(), {
      timeout: 5000,
    });
    expect(screen.getByRole('textbox', { name: '输入学习问题' })).toBeEnabled();
  }, 60000);

  it('失效引用的抽屉明确显示失效状态与快照，不提供 PDF 预览入口', async () => {
    render(
      <MemoryRouter>
        <CitationDrawer citation={INVALID_CITATION} onClose={() => undefined} />
      </MemoryRouter>,
    );
    expect(
      (await screen.findAllByText('引用已失效', {}, { timeout: 5000 })).length,
    ).toBeGreaterThan(0);
    expect(
      screen.getByText(/原资料可能已被删除或替换。下面保留的是当时的原文摘录，仅供核对/),
    ).toBeInTheDocument();
    expect(screen.getByText(/时间片轮转调度中/)).toBeInTheDocument();
    expect(
      screen.getByText(/能打开原文，不等于原文一定支持这条回答。请对照下面的摘录自行判断。/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /打开 PDF\.js 演示样张/ })).not.toBeInTheDocument();
    expect(screen.getAllByText(/引用已失效/).length).toBeGreaterThan(0);
  }, 10000);
});

describe('AgentTracePanel 公开执行轨迹', () => {
  it('展示工具用途、状态、参数/结果摘要、证据数量和降级状态，不展示隐藏推理', async () => {
    const user = userEvent.setup();
    const run: AgentRun = {
      id: 'run_test',
      session_id: 'ses_test',
      intent: 'search',
      status: 'succeeded',
      tool_call_count: 4,
      retry_count: 0,
      llm_call_count: 0,
      total_tokens: 1200,
      total_latency_ms: 930,
      degraded_reason: null,
      created_at: '2026-12-20T05:00:00Z',
      finished_at: '2026-12-20T05:00:01Z',
      steps: [
        {
          step_index: 1,
          step_type: 'tool',
          tool_name: 'search_knowledge',
          tool_label: '历史知识检索',
          input_json: { args_summary: '查询：梯度下降', query: '梯度下降' },
          output_summary: '召回 2 条片段',
          summary: '召回 2 条',
          status: 'succeeded',
          latency_ms: 310,
          count: 2,
        },
        {
          step_index: 2,
          step_type: 'tool',
          tool_name: 'trace_knowledge',
          output_summary: '找到 2 个学期、3 门课程的 10 次出现',
          status: 'succeeded',
          latency_ms: 620,
          count: 10,
        },
        {
          step_index: 3,
          step_type: 'tool',
          tool_name: 'locate_source',
          output_summary: '定位到 P18 第 2 章',
          status: 'failed',
          latency_ms: 10,
          count: 0,
          error_message: '来源文件不可用',
        },
        {
          step_index: 4,
          step_type: 'tool',
          tool_name: 'analyze_application',
          output_summary: 'Mock P1 工具示例',
          status: 'succeeded',
          latency_ms: 5,
        },
      ],
    };
    render(
      <AgentTracePanel
        trace={run}
        mock
        degradedReason="AI 生成超时，已降级为检索结果。"
        retrievalInfo={{ total: 8, top_k: 8, filters: { semester_ids: null } }}
      />,
    );
    await user.click(screen.getByRole('button', { name: /查找过程/ }));
    expect(screen.getByText('历史知识检索')).toBeInTheDocument();
    expect(screen.getByText('追踪知识脉络')).toBeInTheDocument();
    expect(screen.getByText('定位原文')).toBeInTheDocument();
    expect(screen.getByText(/在资料中检索与当前问题相关的公开证据片段/)).toBeInTheDocument();
    expect(screen.getByText('查找内容：查询：梯度下降')).toBeInTheDocument();
    expect(screen.getByText('找到 2 条相关内容')).toBeInTheDocument();
    expect(screen.getByText('找到 10 条相关内容')).toBeInTheDocument();
    expect(screen.getByText('找到 0 条相关内容')).toBeInTheDocument();
    expect(screen.getByText('原因：来源文件不可用')).toBeInTheDocument();
    expect(screen.getByText('共找到 8 条相关资料')).toBeInTheDocument();
    expect(screen.getByText('这次回答没有完整生成')).toBeInTheDocument();
    expect(screen.getByText(/AI 生成超时，已降级为检索结果/)).toBeInTheDocument();
    expect(screen.getByText(/当前为演示数据/)).toBeInTheDocument();
    expect(screen.getByText(/不展示模型的内部思考/)).toBeInTheDocument();
    expect(screen.getByText(/用时 930 ms/)).toBeInTheDocument();
    expect(
      screen.queryByText(/chain.of.thought|隐藏思考全文|system prompt/i),
    ).not.toBeInTheDocument();
  });

  it('历史范围轨迹显示旧版本限制提示，不展示当前图谱关系与内部范围字段', async () => {
    const scope = { include_history: true, version_ids: ['ver_history_only'] };
    const run: AgentRun = {
      id: 'run_history_trace',
      session_id: 'ses_history_trace',
      status: 'succeeded',
      tool_call_count: 1,
      retry_count: 0,
      llm_call_count: 0,
      total_tokens: 12,
      total_latency_ms: 300,
      created_at: '2026-12-25T00:00:00Z',
      finished_at: '2026-12-25T00:00:01Z',
      requested_scope: scope,
      requested_filters: { semester_ids: [], course_ids: [], doc_types: [] },
      scope,
      retrieved_version_ids: ['ver_history_only'],
      history_mode: 'scoped_retrieval_only',
      steps: [],
    };
    render(
      <AgentTracePanel
        trace={run}
        retrievalInfo={{
          total: 1,
          top_k: 10,
          filters: {},
          scope,
          retrieved_version_ids: ['ver_history_only'],
          history_mode: 'scoped_retrieval_only',
        }}
        openSignal={1}
      />,
    );
    expect(await screen.findByText('正在查找旧版本资料')).toBeInTheDocument();
    expect(
      screen.getByText('旧版本只提供当时的原文依据，不展示当前知识关系图。'),
    ).toBeInTheDocument();
    expect(screen.getByText('共找到 1 条相关资料')).toBeInTheDocument();
    expect(screen.queryByText(/scoped_retrieval_only/)).not.toBeInTheDocument();
    expect(screen.queryByText(/可信 scope/)).not.toBeInTheDocument();
    expect(screen.queryByText(/实际命中版本/)).not.toBeInTheDocument();
    expect(screen.queryByText(/ver_history_only/)).not.toBeInTheDocument();
  });
});
