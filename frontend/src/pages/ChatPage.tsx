/** 智能问答工作台：消息、SSE 状态、引用抽屉、执行轨迹、检索范围与隐私首次提示。 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Drawer, Modal, Result, Select } from 'antd';
import {
  ArrowRight,
  BookOpen,
  FlaskConical,
  Lightbulb,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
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

const EXAMPLE_QUESTIONS = ['数据库中的范式与函数依赖是什么关系？', 'B+ 树索引适合哪些查询？'];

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
  const [filtersOpen, setFiltersOpen] = useState(false);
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
    setFiltersOpen(false);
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
      historyScope.reset('查找的学期变了，请重新选择旧版本。');
    }
    setScopeSemesterId(next);
    if (scopeCourseId) {
      const selected = scopeCourses.find((course) => course.id === scopeCourseId);
      if (next && selected && selected.semester_id !== next) setScopeCourseId(null);
    }
  };

  const handleCourseChange = (value?: string): void => {
    if (historyScope.enabled || historyScope.selectedIds.length > 0) {
      historyScope.reset('查找的课程变了，请重新选择旧版本。');
    }
    setScopeCourseId(value ?? null);
  };

  const handleDocTypesChange = (values: DocType[]): void => {
    if (
      (historyScope.enabled || historyScope.selectedIds.length > 0) &&
      (values.length !== scopeDocTypes.length ||
        values.some((value) => !scopeDocTypes.includes(value)))
    ) {
      historyScope.reset('查找的资料类型变了，请重新选择旧版本。');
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
          subTitle="这个会话可能已经被删除，换一个新会话继续提问吧。"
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
          <LoadingState label="正在加载会话" rows={5} />
        </div>
      );
    }

    if (messages.length === 0 && !streaming) {
      return (
        <div className={styles.welcome}>
          <div className={styles.welcomeIcon} aria-hidden="true">
            <Lightbulb size={27} />
          </div>
          <h2>想问什么，就从这里开始。</h2>
          <p className={styles.welcomeText}>
            我会从你的课程资料里找答案，标出每一处出处；点开引用就能核对原文。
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
          <div className={styles.welcomeFootnote}>
            <ShieldCheck size={14} aria-hidden="true" />
            <span>
              引用编号和原文都来自你的资料。系统尚未逐条判断一段原文是否真的支持结论，重要内容请点开原文核对。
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
  const scopeSummaryText = useMemo(() => {
    const parts: string[] = [];
    if (scopeSemesterId) {
      parts.push(scopeSemesters.find((item) => item.id === scopeSemesterId)?.name ?? '指定学期');
    }
    if (scopeCourseId) {
      parts.push(scopeCourses.find((item) => item.id === scopeCourseId)?.name ?? '指定课程');
    }
    if (scopeDocTypes.length > 0) {
      parts.push(scopeDocTypes.map((type) => DOC_TYPE_LABEL[type]).join('、'));
    }
    return parts.length > 0 ? parts.join(' · ') : '全部资料';
  }, [scopeSemesterId, scopeCourseId, scopeDocTypes, scopeSemesters, scopeCourses]);
  const inputHint = historyScope.blockedByEmptySelection
    ? '请先在「筛选」里选择至少一个版本，或关闭“查找旧版本”。'
    : historyScope.blockedByUnavailableCatalog
      ? '版本列表加载失败，请到「筛选」里重试。'
      : historyScope.validating
        ? '正在核对所选版本，请稍候…'
        : historyScope.enabled
          ? `将在所选旧版本中查找（已选 ${historyScope.selectedIds.length} 个版本）。`
          : mode === 'mock'
            ? '演示模式：回答是预先准备的示例，不会真正检索资料。'
            : undefined;

  return (
    <>
      <ChatLayout onCitationClick={setSelectedCitation}>
        <div className={styles.pageMain}>
          {showScopeBar && (
            <>
              <div className={styles.scopeBar} role="region" aria-label="查找范围">
                <div className={styles.scopeSummary}>
                  <BookOpen size={14} aria-hidden="true" />
                  <span>查找范围</span>
                  <strong>{scopeSummaryText}</strong>
                  {historyScope.enabled && <span className={styles.scopeTag}>含旧版本</span>}
                </div>
                <Button
                  size="small"
                  icon={<SlidersHorizontal size={14} aria-hidden="true" />}
                  onClick={() => setFiltersOpen(true)}
                >
                  筛选
                </Button>
              </div>
              <Drawer
                open={filtersOpen}
                onClose={() => setFiltersOpen(false)}
                title="筛选查找范围"
                width={440}
                footer={
                  <div className={styles.drawerFooter}>
                    <Button type="primary" onClick={() => setFiltersOpen(false)}>
                      完成
                    </Button>
                  </div>
                }
              >
                <div className={styles.filterDrawer}>
                  <section className={styles.filterSection}>
                    <h3>在哪些资料中查找</h3>
                    <p>不选择时，默认从全部资料中查找。</p>
                    <label htmlFor="chat-scope-semester">学期</label>
                    <Select<string>
                      id="chat-scope-semester"
                      className={styles.drawerSelect}
                      aria-label="查找学期范围"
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
                    <label htmlFor="chat-scope-course">课程</label>
                    <Select<string>
                      id="chat-scope-course"
                      className={styles.drawerSelect}
                      aria-label="查找课程范围"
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
                    <label htmlFor="chat-scope-type">资料类型</label>
                    <Select<DocType[]>
                      id="chat-scope-type"
                      mode="multiple"
                      allowClear
                      maxTagCount="responsive"
                      className={styles.drawerSelect}
                      aria-label="查找资料类型范围"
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
                  </section>
                  <section className={styles.filterSection}>
                    <h3>是否查找旧版本</h3>
                    <HistoryScopeControl
                      controller={historyScope}
                      disabled={streaming || messagesLoading}
                    />
                  </section>
                  {scopeError && (
                    <Alert
                      type="warning"
                      showIcon
                      message="范围选项加载失败"
                      description={`${scopeError.message}。仍可在全部资料范围内提问。`}
                      action={
                        <Button
                          size="small"
                          onClick={() => setScopeReloadKey((value) => value + 1)}
                        >
                          重试
                        </Button>
                      }
                    />
                  )}
                </div>
              </Drawer>
            </>
          )}

          {showScopeBar && !sessionNotFound && (
            <div className={styles.streamNotices}>
              {stopped && !streaming && (
                <Alert
                  type="info"
                  showIcon
                  message="已停止生成"
                  description="已经收到的内容会保留下来。"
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
                  message="无法按原来的范围重试"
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
                  message="这次回答没有完整生成"
                  description={degradedReason}
                />
              )}
              {!stopped && historyScopeNotice && historyScopeNotice !== degradedReason && (
                <Alert
                  type="warning"
                  showIcon
                  message="资料范围提示"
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
                  description={streamError.message}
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
                  <span>演示模式：正在展示预先准备的回答。</span>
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
            开始前，请了解资料会怎样使用
          </span>
        }
        footer={
          <Button type="primary" onClick={acknowledgePrivacy}>
            我知道了，开始提问
          </Button>
        }
        closable={false}
        maskClosable={false}
        keyboard={false}
        width={560}
      >
        <div className={styles.privacyModalBody}>
          <PrivacyNotice dense />
          <p className={styles.privacyModalNote}>
            之后可以在首页的「关于你的资料」里再次查看这些说明。
          </p>
        </div>
      </Modal>
    </>
  );
}
