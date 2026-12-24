import { useEffect, useState } from 'react';
import { Alert, Button, Input, Modal, message } from 'antd';
import {
  LayoutDashboard,
  LibraryBig,
  MessageSquareText,
  Pencil,
  Plus,
  Trash2,
  Waypoints,
} from 'lucide-react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';

import { getApiMode } from '@/api/client';
import { ModeBadge } from '@/components/common/ModeBadge';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { Brand } from '@/components/layout/Brand';
import { useChatStore } from '@/stores/chatStore';
import type { SessionSummary } from '@/types/chat';
import { formatDateTime } from '@/utils/format';

import styles from './ChatSidebar.module.css';

const NAV_ITEMS = [
  { to: '/dashboard', label: '概览', icon: LayoutDashboard },
  { to: '/library', label: '资料', icon: LibraryBig },
  { to: '/chat', label: '问答', icon: MessageSquareText },
  { to: '/graph', label: '图谱', icon: Waypoints },
];

export function ChatSidebar(): React.ReactElement {
  const navigate = useNavigate();
  const location = useLocation();
  const mode = getApiMode();
  const {
    sessions,
    sessionsLoading,
    sessionsError,
    activeSessionId,
    fetchSessions,
    resetForNewChat,
    renameSession,
    deleteSession,
  } = useChatStore();
  const [manage, setManage] = useState<{
    type: 'rename' | 'delete';
    session: SessionSummary;
  } | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [manageError, setManageError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    void fetchSessions();
  }, [fetchSessions]);

  const startNewChat = (): void => {
    resetForNewChat();
    navigate('/chat');
  };

  const openManage = (type: 'rename' | 'delete', session: SessionSummary): void => {
    setManageError(null);
    setRenameValue(session.title);
    setManage({ type, session });
  };

  const closeManage = (): void => {
    if (!submitting) setManage(null);
  };

  const submitRename = async (): Promise<void> => {
    if (!manage || submitting) return;
    const title = renameValue.trim();
    if (!title) {
      setManageError('会话标题不能为空。');
      return;
    }
    if (title.length > 200) {
      setManageError('会话标题不超过 200 个字符。');
      return;
    }
    setSubmitting(true);
    setManageError(null);
    try {
      await renameSession(manage.session.id, title);
      setManage(null);
      message.success('会话标题已更新');
    } catch (error) {
      setManageError(toMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  const submitDelete = async (): Promise<void> => {
    if (!manage || submitting) return;
    setSubmitting(true);
    setManageError(null);
    const deletingId = manage.session.id;
    try {
      await deleteSession(deletingId);
      setManage(null);
      message.success('会话已删除');
      if (location.pathname !== '/chat') navigate('/chat', { replace: true });
    } catch (error) {
      setManageError(toMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <aside className={styles.sidebar} aria-label="问答导航与会话">
      <div className={styles.brandRow}>
        <Brand />
      </div>

      <nav className={styles.quickNav} aria-label="工作台导航">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `${styles.navItem} ${item.to === '/chat' && location.pathname.startsWith('/chat') ? styles.navActive : ''} ${isActive && item.to !== '/chat' ? styles.navActive : ''}`
              }
            >
              {({ isActive }) => (
                <>
                  <Icon size={16} aria-hidden="true" />
                  <span>{item.label}</span>
                  {item.to === '/chat' && location.pathname.startsWith('/chat') && (
                    <span className="xm-sr-only">（当前页面）</span>
                  )}
                  {isActive && item.to !== '/chat' && (
                    <span className="xm-sr-only">（当前页面）</span>
                  )}
                </>
              )}
            </NavLink>
          );
        })}
      </nav>

      <Button
        type="primary"
        block
        icon={<Plus size={16} aria-hidden="true" />}
        className={styles.newChat}
        onClick={startNewChat}
      >
        新建会话
      </Button>

      <div className={styles.listHead}>
        <h2>历史会话</h2>
        <span>{sessions.length}</span>
      </div>

      <div className={styles.sessionScroll}>
        {sessionsLoading && sessions.length === 0 ? (
          <LoadingState label="正在加载历史会话" rows={4} />
        ) : sessionsError && sessions.length === 0 ? (
          <ErrorState
            error={sessionsError}
            title="历史会话加载失败"
            compact
            onRetry={() => void fetchSessions()}
          />
        ) : sessions.length === 0 ? (
          <EmptyState
            title="还没有历史会话"
            description="在右侧提出第一个问题后，会话会保存在这里。"
            compact
          />
        ) : (
          <ul className={styles.sessionList}>
            {sessions.map((session) => {
              const active = session.id === activeSessionId && location.pathname !== '/chat';
              return (
                <li
                  key={session.id}
                  className={`${styles.sessionItem} ${active ? styles.sessionActive : ''}`}
                >
                  <button
                    type="button"
                    className={styles.sessionButton}
                    aria-current={active ? 'page' : undefined}
                    aria-label={`打开会话 ${session.title}`}
                    onClick={() => navigate(`/chat/${session.id}`)}
                  >
                    <MessageSquareText
                      size={14}
                      aria-hidden="true"
                      className={styles.sessionIcon}
                    />
                    <span className={styles.sessionText}>
                      <strong title={session.title}>{session.title}</strong>
                      <small>
                        {session.message_count} 条消息 · {formatDateTime(session.updated_at)}
                      </small>
                    </span>
                  </button>
                  <div className={styles.manageRow}>
                    <Button
                      type="text"
                      size="small"
                      icon={<Pencil size={12} aria-hidden="true" />}
                      aria-label={`重命名会话 ${session.title}`}
                      onClick={() => openManage('rename', session)}
                    />
                    <Button
                      type="text"
                      size="small"
                      danger
                      icon={<Trash2 size={12} aria-hidden="true" />}
                      aria-label={`删除会话 ${session.title}`}
                      onClick={() => openManage('delete', session)}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {sessionsError && sessions.length > 0 && (
          <Alert
            className={styles.listError}
            type="warning"
            showIcon
            message="会话列表刷新失败"
            description={`${sessionsError.code} · ${sessionsError.message}`}
          />
        )}
      </div>

      <div className={styles.sideFoot}>
        <ModeBadge mode={mode} compact />
        <p>
          只显示公开工具轨迹；真实对话不写入浏览器存储。
          {mode === 'mock' ? ' Mock 会话仅在当前标签页的 sessionStorage 中恢复。' : ''}
        </p>
      </div>

      <Modal
        open={manage !== null && manage.type === 'rename'}
        title="重命名会话"
        onCancel={closeManage}
        onOk={() => void submitRename()}
        okText="保存"
        cancelText="取消"
        confirmLoading={submitting}
        maskClosable={!submitting}
        closable={!submitting}
      >
        <label htmlFor="session-rename-input" className={styles.modalLabel}>
          会话标题
        </label>
        <Input
          id="session-rename-input"
          value={renameValue}
          onChange={(event) => setRenameValue(event.target.value)}
          onPressEnter={() => void submitRename()}
          maxLength={200}
          showCount
          disabled={submitting}
          placeholder="输入简洁的会话标题"
        />
        {manageError && (
          <Alert
            className={styles.modalError}
            type="error"
            showIcon
            message="重命名失败"
            description={manageError}
          />
        )}
      </Modal>

      <Modal
        open={manage !== null && manage.type === 'delete'}
        title="确认删除会话"
        onCancel={closeManage}
        onOk={() => void submitDelete()}
        okText="确认删除"
        cancelText="取消"
        okButtonProps={{ danger: true }}
        confirmLoading={submitting}
        maskClosable={!submitting}
        closable={!submitting}
      >
        <p className={styles.deleteText}>
          确认删除会话“{manage?.session.title}
          ”吗？删除后该会话的消息、引用与执行记录将一并删除，不可恢复。
        </p>
        {manageError && (
          <Alert
            className={styles.modalError}
            type="error"
            showIcon
            message="删除失败"
            description={manageError}
          />
        )}
      </Modal>
    </aside>
  );
}

function toMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'message' in error) {
    return String((error as { message?: unknown }).message || '操作失败，请重试。');
  }
  return error instanceof Error ? error.message : '操作失败，请重试。';
}
