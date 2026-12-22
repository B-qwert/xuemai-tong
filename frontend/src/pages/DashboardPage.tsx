/** 首页概览：统计、快捷入口、最近资料、知识脉络概览占位、系统状态与隐私声明。 */

import { useCallback, useEffect, useState } from 'react';
import { Alert, Button } from 'antd';
import {
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  FileText,
  Files,
  GraduationCap,
  MessageSquareText,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Upload,
  Waypoints,
} from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { listDocuments } from '@/api/documents';
import { fetchHealth, fetchSettings, fetchStats } from '@/api/system';
import { ModeBadge } from '@/components/common/ModeBadge';
import { PrivacyNotice } from '@/components/common/PrivacyNotice';
import { DocumentStatusBadge } from '@/components/common/StatusBadge';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { APP_NAME } from '@/config';
import { useAppStore } from '@/stores/appStore';
import type { HealthResponse } from '@/types/health';
import type { DocumentListItem } from '@/types/library';
import type { SystemSettings, SystemStats } from '@/types/system';
import { DOC_TYPE_LABEL } from '@/utils/labels';
import { formatDateTime } from '@/utils/format';
import { formatStatCount } from '@/utils/stats';

import shared from '@/styles/shared.module.css';
import styles from './DashboardPage.module.css';

interface DashboardData {
  stats: SystemStats | null;
  documents: DocumentListItem[];
  settings: SystemSettings;
  health: HealthResponse;
}

const STAT_CARDS = [
  { key: 'semesters', label: '学期', hint: '跨学期学习档案', icon: GraduationCap, tone: 'violet' },
  { key: 'courses', label: '课程', hint: '已归档课程', icon: BookOpen, tone: 'green' },
  { key: 'documents', label: '资料', hint: '逻辑资料数', icon: Files, tone: 'cyan' },
  { key: 'concepts', label: '知识概念', hint: '来自后端统计', icon: Sparkles, tone: 'blue' },
] as const;

function healthTone(status: string): string {
  if (status === 'ok') return styles.dotOk ?? '';
  if (status === 'error') return styles.dotError ?? '';
  return styles.dotWarn ?? '';
}

function healthText(status: string): string {
  if (status === 'ok') return '正常';
  if (status === 'error') return '异常';
  return '降级';
}

export function DashboardPage(): React.ReactElement {
  const navigate = useNavigate();
  const mode = getApiMode();
  const resetPrivacyAck = useAppStore((state) => state.resetPrivacyAck);
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [statsError, setStatsError] = useState<ApiError | null>(null);

  const loadDashboard = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    setError(null);
    setStatsError(null);
    try {
      const [statsResult, documentResult, settingsResult, healthResult] = await Promise.allSettled([
        fetchStats(signal),
        listDocuments({ page_size: 8, sort: 'created_at:desc' }, signal),
        fetchSettings(signal),
        fetchHealth(signal),
      ]);
      if (signal?.aborted) return;
      if (documentResult.status === 'rejected') throw documentResult.reason;
      if (settingsResult.status === 'rejected') throw settingsResult.reason;
      if (healthResult.status === 'rejected') throw healthResult.reason;
      const stats =
        statsResult.status === 'fulfilled' && statsResult.value ? statsResult.value : null;
      setStatsError(statsResult.status === 'rejected' ? toApiError(statsResult.reason) : null);
      setData({
        stats,
        documents: documentResult.value.items,
        settings: settingsResult.value,
        health: healthResult.value,
      });
    } catch (loadError) {
      if (isAbortedError(loadError) || signal?.aborted) return;
      setError(toApiError(loadError));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadDashboard(controller.signal);
    return () => controller.abort();
  }, [loadDashboard]);

  const deepseek = data?.settings.deepseek;
  const healthItems = data
    ? [
        { label: '数据库', status: data.health.components.database.status },
        { label: '向量库', status: data.health.components.vector_store.status },
        { label: '向量模型', status: data.health.components.embedding_model.status },
        { label: 'AI 服务', status: data.health.components.llm.status },
      ]
    : [];

  return (
    <div className={shared.page}>
      <header className={shared.pageHeader}>
        <div className={shared.pageHeaderText}>
          <p className={shared.eyebrow}>学习工作台 · 阶段六</p>
          <h1 className={shared.pageTitle}>{APP_NAME}</h1>
          <p className={shared.pageSubtitle}>
            把跨学期的课程资料，变成可追问、可串联、可溯源的个人知识脉络。
          </p>
        </div>
        <div className={shared.headerActions}>
          <ModeBadge mode={mode} compact />
          <Button
            icon={<RefreshCw size={15} aria-hidden="true" />}
            loading={loading}
            onClick={() => void loadDashboard()}
          >
            刷新数据
          </Button>
        </div>
      </header>

      {error && !data && (
        <ErrorState error={error} title="概览加载失败" onRetry={() => void loadDashboard()} />
      )}
      {error && data && (
        <Alert
          type="error"
          showIcon
          message="刷新失败，当前显示的是上一次成功加载的数据"
          description={`${error.code} · ${error.message}`}
          action={
            <Button size="small" onClick={() => void loadDashboard()}>
              重试
            </Button>
          }
        />
      )}
      {loading && !data && <LoadingState label="正在加载概览数据" rows={6} />}

      {data && (
        <>
          <section className={styles.statsGrid} aria-label="学习数据统计">
            {STAT_CARDS.map((item) => {
              const Icon = item.icon;
              const value = data.stats?.[item.key];
              return (
                <article key={item.key} className={`${styles.statCard} ${styles[item.tone]}`}>
                  <div className={styles.statTop}>
                    <span className={styles.statLabel}>{item.label}</span>
                    <span className={styles.statIcon} aria-hidden="true">
                      <Icon size={19} strokeWidth={1.8} />
                    </span>
                  </div>
                  <div className={styles.statValue}>{formatStatCount(value)}</div>
                  <div className={styles.statHint}>{item.hint}</div>
                </article>
              );
            })}
          </section>
          {data.stats === null && (
            <Alert
              className={styles.statsUnavailable}
              type="warning"
              showIcon
              message="学习数据统计暂不可用"
              description={
                statsError
                  ? `${statsError.code} · ${statsError.message}；最近资料与系统状态仍会正常显示。`
                  : '后端未返回可用统计；最近资料与系统状态仍会正常显示。'
              }
              action={
                <Button size="small" onClick={() => void loadDashboard()}>
                  重试统计
                </Button>
              }
            />
          )}
          {data.stats && (
            <p className={styles.statsFootnote}>
              后端辅助统计：向量记录 {formatStatCount(data.stats.storage?.vector_count)} ·
              今日模型调用 {formatStatCount(data.stats.today?.llm_calls)} · 今日 tokens{' '}
              {formatStatCount(data.stats.today?.total_tokens)}。数字 0 与缺失/null
              的“暂不可用”分开显示。
            </p>
          )}

          <section className={styles.quickGrid} aria-label="快捷入口">
            <Link to="/library?upload=1" className={styles.quickCard}>
              <span className={`${styles.quickIcon} ${styles.quickBlue}`} aria-hidden="true">
                <Upload size={20} />
              </span>
              <span className={styles.quickText}>
                <strong>上传资料</strong>
                <small>加入 PDF、DOCX、Markdown 或 TXT，建立课程资料库。</small>
              </span>
              <ArrowUpRight size={17} aria-hidden="true" className={styles.quickArrow} />
            </Link>
            <Link to="/chat" className={styles.quickCard}>
              <span className={`${styles.quickIcon} ${styles.quickTeal}`} aria-hidden="true">
                <MessageSquareText size={20} />
              </span>
              <span className={styles.quickText}>
                <strong>开始提问</strong>
                <small>让回答回到原文，并查看跨学期知识关联。</small>
              </span>
              <ArrowUpRight size={17} aria-hidden="true" className={styles.quickArrow} />
            </Link>
            <Link to="/graph" className={styles.quickCard}>
              <span className={`${styles.quickIcon} ${styles.quickIndigo}`} aria-hidden="true">
                <Waypoints size={20} />
              </span>
              <span className={styles.quickText}>
                <strong>浏览知识脉络</strong>
                <small>沿概念、课程与资料追溯知识的来路。</small>
              </span>
              <ArrowUpRight size={17} aria-hidden="true" className={styles.quickArrow} />
            </Link>
          </section>

          <div className={styles.mainGrid}>
            <section
              className={`${shared.surface} ${styles.recentPanel}`}
              aria-labelledby="recent-heading"
            >
              <div className={styles.panelHead}>
                <div>
                  <h2 id="recent-heading" className={shared.sectionTitle}>
                    最近资料
                  </h2>
                  <p className={shared.sectionHint}>最近更新的 8 份学习资料</p>
                </div>
                <Link to="/library" className={shared.textLink}>
                  查看全部{' '}
                  <ChevronRight size={14} aria-hidden="true" style={{ verticalAlign: '-2px' }} />
                </Link>
              </div>
              {data.documents.length === 0 ? (
                <EmptyState
                  title="还没有资料"
                  description="上传第一份课程资料，开始建立你的跨学期知识档案。"
                  compact
                  action={
                    <Button
                      type="primary"
                      size="small"
                      onClick={() => navigate('/library?upload=1')}
                    >
                      去上传
                    </Button>
                  }
                />
              ) : (
                <ul className={styles.docList}>
                  {data.documents.map((doc) => {
                    const version = doc.current_version;
                    return (
                      <li key={doc.id} className={styles.docItem}>
                        <Link to={`/library/documents/${doc.id}`} className={styles.docLink}>
                          <span className={styles.docIcon} aria-hidden="true">
                            <FileText size={18} />
                          </span>
                          <span className={styles.docMain}>
                            <span className={styles.docTitle}>{doc.title}</span>
                            <span className={styles.docMeta}>
                              {doc.course_name || '未命名课程'}
                              <span aria-hidden="true">·</span>
                              {DOC_TYPE_LABEL[doc.doc_type]}
                              <span aria-hidden="true">·</span>v{version?.version_no ?? '—'}
                              <span aria-hidden="true">·</span>
                              {formatDateTime(doc.updated_at)}
                            </span>
                          </span>
                          {version ? (
                            <DocumentStatusBadge
                              status={version.status}
                              taskStatus={version.current_task_status}
                            />
                          ) : null}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            <div className={styles.sideColumn}>
              <section
                className={`${shared.surface} ${styles.statusPanel}`}
                aria-labelledby="status-heading"
              >
                <div className={styles.panelHead}>
                  <div>
                    <h2 id="status-heading" className={shared.sectionTitle}>
                      系统状态
                    </h2>
                    <p className={shared.sectionHint}>来自后端健康检查与脱敏配置接口</p>
                  </div>
                </div>
                <dl className={styles.keyStatus}>
                  <dt>AI 服务密钥</dt>
                  <dd>
                    {deepseek?.configured ? (
                      <>
                        <span className={styles.keyConfigured}>已配置</span>
                        <code>{deepseek.key_masked || '****'}</code>
                        {mode === 'mock' && <small>Mock 示例掩码（虚构，非真实密钥）</small>}
                      </>
                    ) : (
                      <span className={styles.keyMissing}>未配置</span>
                    )}
                  </dd>
                </dl>
                <ul className={styles.healthList} aria-label="组件健康状态">
                  {healthItems.map((item) => (
                    <li key={item.label}>
                      <span className={styles.healthLabel}>{item.label}</span>
                      <span className={styles.healthState}>
                        <span
                          className={`${styles.dot} ${healthTone(item.status)}`}
                          aria-hidden="true"
                        />
                        {healthText(item.status)}
                      </span>
                    </li>
                  ))}
                </ul>
                {data.health.status === 'degraded' && (
                  <p className={styles.degradedNote}>
                    部分组件处于降级/异常状态。问答等能力可能不可用；页面不会自动改用 Mock 数据。
                  </p>
                )}
                {mode === 'mock' && (
                  <p className={styles.mockNote}>
                    当前健康状态与密钥掩码为 Mock 样例，不代表真实后端连接状态。
                  </p>
                )}
              </section>

              <section
                className={`${shared.surface} ${styles.graphPanel}`}
                aria-labelledby="preview-heading"
              >
                <div className={styles.panelHead}>
                  <div>
                    <h2 id="preview-heading" className={shared.sectionTitle}>
                      跨学期知识脉络预览
                    </h2>
                    <p className={shared.sectionHint}>
                      全局概览接口尚待阶段七契约确认；不以首门课程冒充全局图谱
                    </p>
                  </div>
                </div>
                <EmptyState
                  title="全局知识脉络概览尚待接口确认"
                  description="阶段六不把某一门课程的局部图谱当作全局概览，也不在浏览器中生成概念或关系。正式 overview 查询将在阶段七契约确认后接入；已有知识脉络页仍按后端返回的真实根节点查询。"
                  action={
                    <Link to="/graph" className={shared.textLink}>
                      前往知识脉络{' '}
                      <ChevronRight
                        size={14}
                        aria-hidden="true"
                        style={{ verticalAlign: '-2px' }}
                      />
                    </Link>
                  }
                  compact
                />
              </section>
            </div>
          </div>

          <section
            className={`${shared.surface} ${styles.privacySection}`}
            aria-labelledby="privacy-heading"
          >
            <div className={styles.panelHead}>
              <h2 id="privacy-heading" className={styles.privacyTitle}>
                <ShieldCheck size={18} aria-hidden="true" />
                隐私与数据使用
              </h2>
              <Button size="small" type="text" onClick={resetPrivacyAck}>
                重新显示问答前提示
              </Button>
            </div>
            <PrivacyNotice />
          </section>
        </>
      )}
    </div>
  );
}
