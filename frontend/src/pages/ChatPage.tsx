/** 智能问答工作台：消息、SSE 状态、引用抽屉、执行轨迹、检索范围与隐私首次提示。 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Modal, Result, Select } from 'antd';
import {
  ArrowRight,
  BookOpen,
  FlaskConical,
  Lightbulb,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { listCourses } from '@/api/courses';
import { listSemesters } from '@/api/semesters';
import { AgentTracePanel } from '@/components/chat/AgentTracePanel';
import { ChatInput } from '@/components/chat/ChatInput';
import { HistoryScopeControl } from '@/components/chat/HistoryScopeControl';
import { MessageList } from '@/components/chat/MessageList';
import { CitationDrawer } from '@/components/citations/CitationDrawer';
import { PrivacyNotice } from '@/components/common/PrivacyNotice';
import { ErrorState, LoadingState } from '@/components/common/StateViews';
import { ChatLayout } from '@/layouts/ChatLayout';
import { useHistoryScope } from '@/hooks/useHistoryScope';
import { useAppStore } from '@/stores/appStore';
import { useChatStore } from '@/stores/chatStore';
import type { ChatFilters, CitationSummary } from '@/types/chat';
import type { RequestedHistoryScope } from '@/types/history';
import type { Course, DocType, Semester } from '@/types/library';
import { streamErrorTitle } from '@/utils/chatTrust';
import { isHistoryScopeRejection } from '@/utils/historyScope';
import { DOC_TYPE_LABEL } from '@/utils/labels';

import styles from './ChatPage.module.css';

const EXAMPLE_QUESTIONS = [
  '我这学期学的知识，和以前哪些课程有关？',
  '梯度下降最早是在哪门课学的？',
  '这门课最新版课件比上一版改了什么？',
];

export function ChatPage(): React.ReactElement {
  const { sessionId } = useParams<{ sessionId?: string }>();
  const navigate = useNavigate();
  const mode = getApiMode();
  const privacyAcknowledged = useAppStore((state) => state.privacyAcknowledged);
  const acknowledgePrivacy = useAppStore((state) => state.acknowledgePrivacy);
  const {
    activeSessionId,
    conversationEpoch,
    messages,
    messagesLoading,
    messagesError,
    sessionNotFound,
    streaming,
    stopped,
    activeAssistantId,
    citations,
    retrievalInfo,
    degradedReason,
    streamError,
    historyScopeNotice,
    retryBlockedNotice,
    lastRequestScopeKnown,
    trace,
    traceLoading,
    traceError,
    loadSession,
    loadTrace,
    resetForNewChat,
    sendMessage,
    stopStreaming,
    retryLast,
  } = useChatStore();

  const [draft, setDraft] = useState('');
  const [selectedCitation, setSelectedCitation] = useState<CitationSummary | null>(null);
  const [scopeSemesters, setScopeSemesters] = useState<Semester[]>([]);
  const [scopeCourses, setScopeCourses] = useState<Course[]>([]);
  const [scopeSemesterId, setScopeSemesterId] = useState<string | null>(null);
  const [scopeCourseId, setScopeCourseId] = useState<string | null>(null);
  const [scopeDocTypes, setScopeDocTypes] = useState<DocType[]>([]);
  const [scopeLoading, setScopeLoading] = useState(true);
  const [scopeError, setScopeError] = useState<ApiError | null>(null);
  const [scopeReloadKey, setScopeReloadKey] = useState(0);
  const [traceOpenSignal, setTraceOpenSignal] = useState(0);
  const sendLockRef = useRef(false);

  // 路由参数决定当前会话；新建会话刚发起流式回答时不要重新 GET 覆盖流式状态。
  useEffect(() => {
    if (!sessionId) {
      const current = useChatStore.getState();
      if (current.activeSessionId !== null && !current.streaming) current.resetForNewChat();
      return;
    }
    const current = useChatStore.getState();
    // URL 同步到刚创建/刚完成的会话时，内存已持有同一会话的完整消息、run_scope
    // 与持久化 run id。即使流已经先结束（activeSessionId 相同、streaming=false），
    // 也不能再把这次 URL 同步当成“打开另一会话”而重新 GET 覆盖它；这会丢掉
    // 刚收到的 requested_scope/done.scope，使历史范围提示退回 current-only。
    // 真正切换会话时 activeSessionId 与目标不同，仍按下述代次/序列校验加载。
    if (current.activeSessionId === sessionId) return;
    // 只允许与本次路由渲染同一 conversationEpoch 的加载启动；新建会话重置后，
    // 上一次渲染遗留的延迟 effect 不得把旧 session 的范围/消息重新写回。
    const expectedConversationEpoch = conversationEpoch;
    void loadSession(sessionId, expectedConversationEpoch);
    // conversationEpoch 故意不加入依赖：改由 loadSession 的 expected 参数做启动前代次校验。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, loadSession]);

  // 在 /chat 新建会话后，URL 同步为 /chat/:sessionId，保持同一 ChatPage 不卸载。
  useEffect(() => {
    if (!sessionId && activeSessionId) {
      navigate(`/chat/${activeSessionId}`, { replace: true });
    }
  }, [sessionId, activeSessionId, navigate]);

  // 离开问答页面时停止本地流式接收并释放读取器。
  useEffect(
    () => () => {
      useChatStore.getState().stopStreaming();
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    const loadScope = async (): Promise<void> => {
      setScopeLoading(true);
      setScopeError(null);
      try {
        const [semesterPage, coursePage] = await Promise.all([
          listSemesters({ page_size: 100 }, controller.signal),
          listCourses({ page_size: 100 }, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        setScopeSemesters(semesterPage.items);
        setScopeCourses(coursePage.items);
      } catch (error) {
        if (controller.signal.aborted || isAbortedError(error)) return;
        setScopeError(toApiError(error));
      } finally {
        if (!controller.signal.aborted) setScopeLoading(false);
      }
    };
    void loadScope();
    return () => controller.abort();
  }, [scopeReloadKey]);

  const scopedCourses = useMemo(
    () =>
      scopeCourses.filter((course) => !scopeSemesterId || course.semester_id === scopeSemesterId),
    [scopeCourses, scopeSemesterId],
  );

  const filters = useMemo<ChatFilters | undefined>(() => {
    if (!scopeSemesterId && !scopeCourseId && scopeDocTypes.length === 0) return undefined;
    const next: ChatFilters = {};
    if (scopeSemesterId) next.semester_ids = [scopeSemesterId];
    if (scopeCourseId) next.course_ids = [scopeCourseId];
    if (scopeDocTypes.length > 0) next.doc_types = scopeDocTypes;
    return next;
  }, [scopeSemesterId, scopeCourseId, scopeDocTypes]);

  const historyScope = useHistoryScope(filters);
  const resetHistoryScope = historyScope.reset;
  const historyScopeRef = useRef(historyScope);
  historyScopeRef.current = historyScope;

  // conversationEpoch 只在真正切换/新建会话时递增；新会话刚发送时 URL 同步不触发重置。
  useEffect(() => {
    setScopeSemesterId(null);
    setScopeCourseId(null);
    setScopeDocTypes([]);
    setSelectedCitation(null);
    setTraceOpenSignal(0);
    resetHistoryScope();
  }, [conversationEpoch, resetHistoryScope]);

  // 后端拒绝版本/范围后只刷新候选并撤销失效选项，不重试、不改用 current-only。
  useEffect(() => {
    if (
      !streamError ||
      !historyScopeRef.current.enabled ||
      !isHistoryScopeRejection(streamError.code, streamError.error?.details)
    ) {
      return;
    }
    void historyScopeRef.current.refresh();
  }, [streamError]);

  const handleSend = (question: string): void => {
    if (streaming || historyScope.validating || sendLockRef.current) return;
    sendLockRef.current = true;
    void (async () => {
      try {
        let explicitHistory: RequestedHistoryScope | undefined;
        if (historyScope.enabled) {
          const validation = await historyScope.validateForSubmit();
          if (!validation.scope) return;
          explicitHistory = validation.scope;
        }
        if (useChatStore.getState().streaming) return;
        setDraft('');
        void sendMessage(question, filters, { history: explicitHistory });
      } finally {
        sendLockRef.current = false;
      }
    })();
  };

  const startNewChat = (): void => {
    resetForNewChat();
    navigate('/chat');
  };

  const handleSemesterChange = (value?: string): void => {
    const next = value ?? null;
    if (historyScope.enabled || historyScope.selectedIds.length > 0) {
      historyScope.reset('检索学期范围已变化，已关闭历史版本范围并清空版本选择。');
    }
    setScopeSemesterId(next);
    if (scopeCourseId) {
      const selected = scopeCourses.find((course) => course.id === scopeCourseId);
      if (next && selected && selected.semester_id !== next) setScopeCourseId(null);
    }
  };

  const handleCourseChange = (value?: string): void => {
    if (historyScope.enabled || historyScope.selectedIds.length > 0) {
      historyScope.reset('检索课程范围已变化，已关闭历史版本范围并清空版本选择。');
    }
    setScopeCourseId(value ?? null);
  };

  const handleDocTypesChange = (values: DocType[]): void => {
    if (
      (historyScope.enabled || historyScope.selectedIds.length > 0) &&
      (values.length !== scopeDocTypes.length ||
        values.some((value) => !scopeDocTypes.includes(value)))
    ) {
      historyScope.reset('检索资料类型范围已变化，已关闭历史版本范围并清空版本选择。');
    }
    setScopeDocTypes(values);
  };

  const scopeLocked = streaming || messagesLoading || historyScope.validating;

  const renderContent = (): React.ReactElement => {
    if (sessionNotFound) {
      return (
        <Result
          status="404"
          title="会话不存在或已删除"
          subTitle="可能是链接中的会话 ID 不存在，或该历史会话已被删除。"
          extra={[
            <Button key="new" type="primary" onClick={startNewChat}>
              新建会话
            </Button>,
            <Button key="home" onClick={() => navigate('/dashboard')}>
              返回概览
            </Button>,
          ]}
        />
      );
    }

    if (messagesError && messages.length === 0) {
      return (
        <div className={styles.statePad}>
          <ErrorState
            error={messagesError}
            title="历史会话加载失败"
            onRetry={() => {
              if (sessionId) void loadSession(sessionId);
            }}
          />
        </div>
      );
    }

    if (messagesLoading && messages.length === 0) {
      return (
        <div className={styles.statePad}>
          <LoadingState label="正在加载历史会话与执行轨迹" rows={7} />
        </div>
      );
    }

    if (messages.length === 0 && !streaming) {
      return (
        <div className={styles.welcome}>
          <div className={styles.welcomeIcon} aria-hidden="true">
            <Lightbulb size={27} />
          </div>
          <p className={styles.welcomeKicker}>以证据为起点</p>
          <h2>从你正在学的问题出发，追问知识的来路</h2>
          <p className={styles.welcomeText}>
            不只给出答案：学脉通会回到你的课程资料，显示公开的工具执行轨迹，
            并允许你打开引用、核对原文与跨学期知识时间线。
          </p>
          <div className={styles.examples} aria-label="示例问题">
            <span className={styles.examplesTitle}>试试这样问</span>
            {EXAMPLE_QUESTIONS.map((question) => (
              <button
                key={question}
                type="button"
                className={styles.exampleButton}
                onClick={() => setDraft(question)}
              >
                <span>{question}</span>
                <ArrowRight size={14} aria-hidden="true" />
              </button>
            ))}
          </div>
          {mode === 'mock' && (
            <div className={styles.mockScriptNote} role="note">
              <FlaskConical size={16} aria-hidden="true" />
              <div>
                <strong>Mock 模式为固定剧本回放</strong>
                <p>
                  回答来自共享只读样例或前端 Mock 适配器的附加模拟场景，不随输入实时检索或生成；
                  可用上面的示例问题，或输入“请演示无充分资料”“请演示历史引用失效”体验不同状态。
                  所有内容均标记为模拟数据，不代表真实问答效果。
                </p>
              </div>
            </div>
          )}
          <div className={styles.welcomeFootnote}>
            <ShieldCheck size={14} aria-hidden="true" />
            <span>
              引用编号与来源文本只来自后端；semantic_support 未核验时不会展示为“已通过事实核验”。
            </span>
          </div>
        </div>
      );
    }

    return (
      <>
        <MessageList
          messages={messages}
          streaming={streaming}
          activeAssistantId={activeAssistantId}
          liveCitations={citations}
          onCitationClick={setSelectedCitation}
          onShowTrace={
            streaming
              ? undefined
              : (runId) => {
                  void loadTrace(runId);
                  setTraceOpenSignal((value) => value + 1);
                }
          }
          onRetry={lastRequestScopeKnown ? () => void retryLast() : undefined}
          retryDisabled={streaming}
          retryLabel={stopped ? '重新生成' : '重试'}
        />
        {(trace || traceLoading || traceError) && (
          <div className={styles.traceDock}>
            <AgentTracePanel
              trace={trace}
              retrievalInfo={retrievalInfo}
              streaming={streaming && trace !== null}
              loading={traceLoading}
              error={traceError}
              degradedReason={degradedReason}
              mock={mode === 'mock'}
              openSignal={traceOpenSignal}
            />
          </div>
        )}
      </>
    );
  };

  const showScopeBar = !sessionNotFound;
  const inputHint = historyScope.blockedByEmptySelection
    ? '历史版本范围尚未选择版本：已阻止发送；请选择至少一个版本，或关闭历史模式恢复默认仅当前版本。'
    : historyScope.blockedByUnavailableCatalog
      ? '版本列表刷新失败，无法核验所选版本；请打开版本范围重试，当前不会发送历史请求。'
      : historyScope.validating
        ? '正在从资料与版本接口核验所选版本；核验完成前不会发送历史请求。'
        : historyScope.enabled
          ? `将显式请求 ${historyScope.selectedIds.length} 个版本；后端仍负责最终权限与范围校验，失败时不会自动改用当前版本。`
          : mode === 'mock'
            ? 'Mock 固定剧本回放：回答与输入无实时对应关系，仅用于交互演示。'
            : undefined;

  return (
    <>
      <ChatLayout onCitationClick={setSelectedCitation}>
        <div className={styles.pageMain}>
          {showScopeBar && (
            <div className={styles.scopeBar} role="region" aria-label="检索范围">
              <div className={styles.scopeTitle}>
                <BookOpen size={14} aria-hidden="true" />
                <span>检索范围</span>
              </div>
              <Select<string>
                className={styles.scopeSelect}
                aria-label="检索学期范围"
                placeholder="全部学期"
                allowClear
                showSearch
                optionFilterProp="label"
                value={scopeSemesterId ?? undefined}
                loading={scopeLoading}
                disabled={scopeLocked}
                onChange={handleSemesterChange}
                options={scopeSemesters.map((semester) => ({
                  value: semester.id,
                  label: semester.name,
                }))}
              />
              <Select<string>
                className={styles.scopeSelectWide}
                aria-label="检索课程范围"
                placeholder="全部课程"
                allowClear
                showSearch
                optionFilterProp="label"
                value={scopeCourseId ?? undefined}
                loading={scopeLoading}
                disabled={scopeCourses.length === 0 || scopeLocked}
                onChange={handleCourseChange}
                options={scopedCourses.map((course) => ({
                  value: course.id,
                  label: course.semester_name
                    ? `${course.name} · ${course.semester_name}`
                    : course.name,
                }))}
              />
              <Select<DocType[]>
                mode="multiple"
                allowClear
                maxTagCount="responsive"
                className={styles.scopeSelectTypes}
                aria-label="检索资料类型范围"
                placeholder="全部资料类型"
                optionFilterProp="label"
                value={scopeDocTypes}
                disabled={scopeLocked}
                onChange={handleDocTypesChange}
                options={(Object.keys(DOC_TYPE_LABEL) as DocType[]).map((type) => ({
                  value: type,
                  label: DOC_TYPE_LABEL[type],
                }))}
              />
              <span className={styles.scopeHint}>
                {filters
                  ? '后续提问只检索所选范围；范围随请求发送给后端。'
                  : '未限定范围时检索全部可用资料。'}
              </span>
              <HistoryScopeControl
                controller={historyScope}
                disabled={streaming || messagesLoading}
              />
            </div>
          )}
          {scopeError && showScopeBar && (
            <div className={styles.alertStrip}>
              <Alert
                type="warning"
                showIcon
                message="检索范围选项加载失败"
                description={`${scopeError.code} · ${scopeError.message}。仍可在全部资料范围内提问。`}
                action={
                  <Button size="small" onClick={() => setScopeReloadKey((value) => value + 1)}>
                    重试
                  </Button>
                }
              />
            </div>
          )}

          {showScopeBar && !sessionNotFound && (
            <div className={styles.streamNotices}>
              {stopped && !streaming && (
                <Alert
                  type="info"
                  showIcon
                  message="已停止生成"
                  description="已保留已接收到的内容。停止操作只终止本地接收，不代表后端已停止生成或撤销已保存的消息。"
                  action={
                    lastRequestScopeKnown ? (
                      <Button
                        size="small"
                        icon={<RotateCcw size={13} aria-hidden="true" />}
                        onClick={() => void retryLast()}
                      >
                        重新生成
                      </Button>
                    ) : undefined
                  }
                />
              )}
              {retryBlockedNotice && (
                <Alert
                  type="warning"
                  showIcon
                  message="无法按原范围自动重试"
                  description={retryBlockedNotice}
                  action={
                    <Button size="small" onClick={historyScope.openPicker}>
                      重新选择范围
                    </Button>
                  }
                />
              )}
              {!stopped && degradedReason && (
                <Alert
                  type="warning"
                  showIcon
                  message="回答已安全降级"
                  description={degradedReason}
                />
              )}
              {!stopped && historyScopeNotice && historyScopeNotice !== degradedReason && (
                <Alert
                  type="warning"
                  showIcon
                  message="终态执行范围未确认或与请求不一致"
                  description={historyScopeNotice}
                />
              )}
              {!stopped && !degradedReason && streamError && (
                <Alert
                  type={streamError.recoverable ? 'warning' : 'error'}
                  showIcon
                  message={
                    streaming ? '生成遇到问题，仍在等待后续事件' : streamErrorTitle(streamError)
                  }
                  description={`${streamError.code}${streamError.error?.status ? `（HTTP ${streamError.error.status}）` : ''} · ${streamError.message}${
                    streamErrorTitle(streamError) === '后端 AI 接口尚未接入'
                      ? '。真实模式只请求真实后端，不会自动回退到 Mock 或模拟答案。'
                      : ''
                  }`}
                  action={
                    !streaming && lastRequestScopeKnown ? (
                      <Button
                        size="small"
                        icon={<RotateCcw size={13} aria-hidden="true" />}
                        onClick={() => void retryLast()}
                      >
                        重试
                      </Button>
                    ) : undefined
                  }
                />
              )}
              {streaming && mode === 'mock' && (
                <div className={styles.mockLiveNote} role="status">
                  <FlaskConical size={14} aria-hidden="true" />
                  <span>Mock 剧本正在回放，等待事件流入；不是实时模型生成。</span>
                </div>
              )}
            </div>
          )}

          {renderContent()}

          {showScopeBar && (
            <ChatInput
              value={draft}
              onChange={setDraft}
              onSend={handleSend}
              onStop={stopStreaming}
              streaming={streaming}
              disabled={messagesLoading || historyScope.validating}
              sendDisabled={
                historyScope.blockedByEmptySelection || historyScope.blockedByUnavailableCatalog
              }
              hint={inputHint}
            />
          )}
        </div>
      </ChatLayout>

      <CitationDrawer citation={selectedCitation} onClose={() => setSelectedCitation(null)} />

      <Modal
        open={!privacyAcknowledged}
        title={
          <span className={styles.privacyTitle}>
            <ShieldCheck size={18} aria-hidden="true" />
            提问前，请了解数据使用方式
          </span>
        }
        footer={
          <Button type="primary" onClick={acknowledgePrivacy}>
            我已了解，开始提问
          </Button>
        }
        closable={false}
        maskClosable={false}
        keyboard={false}
        width={700}
      >
        <div className={styles.privacyModalBody}>
          <PrivacyNotice dense />
          <p className={styles.privacyModalNote}>
            点击“我已了解”后，本浏览器会记住该提示不再自动弹出；可在首页“隐私与数据使用”中重新开启。
            该偏好只保存于 localStorage，不包含任何对话或密钥。
          </p>
        </div>
      </Modal>
    </>
  );
}
