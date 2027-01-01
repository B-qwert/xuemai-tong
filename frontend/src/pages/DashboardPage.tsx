/** 首页：一句价值说明 + 两个主要动作 + 使用步骤 + 最近资料。 */

import { useCallback, useEffect, useState } from 'react';
import { Alert, Button } from 'antd';
import {
  ArrowRight,
  FileText,
  MessageSquareText,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { listDocuments } from '@/api/documents';
import { fetchStats } from '@/api/system';
import { PrivacyNotice } from '@/components/common/PrivacyNotice';
import { DocumentStatusBadge } from '@/components/common/StatusBadge';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { useAppStore } from '@/stores/appStore';
import type { DocumentListItem } from '@/types/library';
import type { SystemStats } from '@/types/system';
import { DOC_TYPE_LABEL } from '@/utils/labels';
import { formatStatCount } from '@/utils/stats';

import shared from '@/styles/shared.module.css';
import styles from './DashboardPage.module.css';

interface DashboardData {
  stats: SystemStats | null;
  documents: DocumentListItem[];
}

export function DashboardPage(): React.ReactElement {
  const navigate = useNavigate();
  const mode = getApiMode();
  const resetPrivacyAck = useAppStore((state) => state.resetPrivacyAck);
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);

  const loadDashboard = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const [statsResult, documentResult] = await Promise.allSettled([
        fetchStats(signal),
        listDocuments({ page_size: 6, sort: 'created_at:desc' }, signal),
      ]);
      if (signal?.aborted) return;
      if (documentResult.status === 'rejected') throw documentResult.reason;
      setData({
        stats: statsResult.status === 'fulfilled' ? statsResult.value : null,
        documents: documentResult.value.items,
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

  return (
    <div className={shared.page}>
      <section className={styles.hero}>
        <div className={styles.heroText}>
          <p className={styles.kicker}>学脉通 · 学习工作台</p>
          <h1 className={styles.heroTitle}>把学过的，串起来。</h1>
          <p className={styles.heroLead}>
            上传你的课程资料，用一句话提问。每个回答都标明出处，还能看到同一个知识点在不同学期之间怎样连起来。
          </p>
          <div className={styles.heroActions}>
            <Button
              type="primary"
              size="large"
              icon={<Upload size={18} aria-hidden="true" />}
              onClick={() => navigate('/library?upload=1')}
            >
              上传资料
            </Button>
            <Button
              size="large"
              icon={<MessageSquareText size={18} aria-hidden="true" />}
              onClick={() => navigate('/chat')}
            >
              开始提问
            </Button>
          </div>
        </div>

        <ol className={styles.heroSteps} aria-label="使用步骤">
          <li>
            <span className={styles.stepNo}>01</span>
            <span>
              <strong>建好课程</strong>
              <small>按学期和课程存放资料</small>
            </span>
          </li>
          <li>
            <span className={styles.stepNo}>02</span>
            <span>
              <strong>上传资料</strong>
              <small>支持 PDF、DOCX、Markdown、TXT</small>
            </span>
          </li>
          <li>
            <span className={styles.stepNo}>03</span>
            <span>
              <strong>提问并核对出处</strong>
              <small>每个结论都能打开原文</small>
            </span>
          </li>
        </ol>
      </section>

      {error && !data && (
        <ErrorState error={error} title="首页加载失败" onRetry={() => void loadDashboard()} />
      )}
      {loading && !data && <LoadingState label="正在准备你的学习工作台" rows={4} />}

      {data && (
        <>
          {error && (
            <Alert
              type="warning"
              showIcon
              message="刷新失败，以下为上一次成功加载的内容"
              description={error.message}
              action={
                <Button size="small" onClick={() => void loadDashboard()}>
                  重试
                </Button>
              }
            />
          )}

          {data.stats && (
            <div className={styles.summaryRow} aria-label="学习资料概览">
              <span>
                <strong>{formatStatCount(data.stats.courses)}</strong> 门课程
              </span>
              <i aria-hidden="true" />
              <span>
                <strong>{formatStatCount(data.stats.documents)}</strong> 份资料
              </span>
              <i aria-hidden="true" />
              <span>
                <strong>{formatStatCount(data.stats.concepts)}</strong> 个知识点
              </span>
              <Link to="/graph" className={styles.summaryLink}>
                查看知识脉络 <ArrowRight size={14} aria-hidden="true" />
              </Link>
            </div>
          )}

          <section
            className={`${shared.surface} ${styles.recentPanel}`}
            aria-labelledby="recent-heading"
          >
            <div className={styles.panelHead}>
              <div>
                <h2 id="recent-heading" className={shared.sectionTitle}>
                  最近资料
                </h2>
                <p className={styles.panelHint}>选中任一资料可查看内容、出处和版本。</p>
              </div>
              <Link to="/library" className={styles.panelLink}>
                全部资料 <ArrowRight size={14} aria-hidden="true" />
              </Link>
            </div>

            {data.documents.length === 0 ? (
              <EmptyState
                title="还没有资料"
                description="先建一门课，再上传第一份课程资料。"
                compact
                action={
                  <Button
                    type="primary"
                    icon={<Upload size={15} aria-hidden="true" />}
                    onClick={() => navigate('/library?upload=1')}
                  >
                    上传资料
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
                            {doc.course_name || '未命名课程'} · {DOC_TYPE_LABEL[doc.doc_type]}
                          </span>
                        </span>
                        {version ? (
                          <DocumentStatusBadge
                            status={version.status}
                            taskStatus={version.current_task_status}
                          />
                        ) : null}
                        <ArrowRight size={16} aria-hidden="true" className={styles.docArrow} />
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </>
      )}

      <section className={`${shared.surface} ${styles.privacySection}`} aria-label="隐私与数据使用">
        <div className={styles.privacyHead}>
          <h2>
            <ShieldCheck size={17} aria-hidden="true" />
            关于你的资料
          </h2>
          <button type="button" className={styles.privacyLink} onClick={resetPrivacyAck}>
            再次显示首次使用提示
          </button>
        </div>
        <PrivacyNotice />
        {mode === 'mock' && (
          <p className={styles.mockNote}>当前为演示模式，页面中的统计、资料和问答均为示例数据。</p>
        )}
      </section>
    </div>
  );
}
