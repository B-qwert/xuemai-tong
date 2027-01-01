import { useCallback, useEffect, useState } from 'react';
import { Alert, Drawer, Tag } from 'antd';
import { ArrowDown, ExternalLink, GitCommitHorizontal } from 'lucide-react';
import { Link } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { getConceptTimeline } from '@/api/graph';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import type { ConceptTimeline } from '@/types/graph';
import {
  formatEarliestObserved,
  orderConceptTimeline,
  timelineOccurrenceCount,
  timelineSemesterCount,
} from '@/utils/timeline';

import styles from './ConceptTimelineDrawer.module.css';

interface ConceptTimelineDrawerProps {
  open: boolean;
  conceptId: string | null;
  conceptName?: string;
  onClose: () => void;
}

export function ConceptTimelineDrawer({
  open,
  conceptId,
  conceptName,
  onClose,
}: ConceptTimelineDrawerProps): React.ReactElement {
  const mode = getApiMode();
  const [timeline, setTimeline] = useState<ConceptTimeline | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const load = useCallback(async (id: string, signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const data = await getConceptTimeline(id, signal);
      if (!signal?.aborted) setTimeline(data);
    } catch (loadError) {
      if (signal?.aborted || isAbortedError(loadError)) return;
      setTimeline(null);
      setError(toApiError(loadError));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open || !conceptId) {
      setLoading(false);
      return;
    }
    setTimeline(null);
    const controller = new AbortController();
    void load(conceptId, controller.signal);
    return () => controller.abort();
  }, [open, conceptId, load, reloadKey]);

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={640}
      destroyOnHidden
      title={`跨学期时间线${conceptName ? ` · ${conceptName}` : ''}`}
    >
      <div className={styles.body}>
        {mode === 'mock' && (
          <Alert
            type="warning"
            showIcon
            message="演示模式"
            description="以下时间线来自示例数据，不是你的真实资料。"
          />
        )}
        {loading && <LoadingState label="正在加载时间线" rows={5} />}
        {!loading && error && (
          <ErrorState
            error={error}
            title="时间线加载失败"
            onRetry={() => setReloadKey((value) => value + 1)}
          />
        )}
        {!loading &&
          !error &&
          timeline &&
          (() => {
            const ordered = orderConceptTimeline(timeline);
            const semesters = ordered.semesters;
            const semesterCount = timelineSemesterCount(timeline);
            const occurrenceCount = timelineOccurrenceCount(timeline);
            const hasCrossSemesterEvidence = semesterCount > 1;
            const earliestLabel = formatEarliestObserved(timeline.earliest_observed);
            return (
              <>
                <div className={styles.summary}>
                  <div className={styles.summaryTitle}>
                    <h3>{timeline.concept.name}</h3>
                    {hasCrossSemesterEvidence ? (
                      <Tag color="processing">跨学期出现</Tag>
                    ) : (
                      <Tag>单学期记录</Tag>
                    )}
                  </div>
                  <p>
                    在你的资料中，共找到 <strong>{timeline.total_occurrences}</strong>{' '}
                    次出现记录；这里展示了 <strong>{occurrenceCount}</strong>{' '}
                    条可查看原文的依据，涉及 <strong>{semesterCount}</strong> 个学期。
                  </p>
                  <p className={styles.firstNote}>
                    {earliestLabel ? (
                      <>
                        在当前资料中，最早出现在 <strong>{earliestLabel}</strong>
                        。这里只反映你的资料库，不代表这个知识点的全部历史。
                      </>
                    ) : (
                      <>在当前的资料范围内，暂时无法确定它最早出现的学期。</>
                    )}
                  </p>
                  <p className={styles.relationNote}>
                    这里只表示知识点在哪些学期、课程和资料中出现过，不代表它们之间存在先后或先修关系。先修关系需要在图谱里查看原文依据。
                  </p>
                </div>

                {semesters.length === 0 ? (
                  <EmptyState
                    title="暂时没有出现记录"
                    description="在当前的资料库里，还没有找到这个知识点的出处。"
                    compact
                  />
                ) : (
                  <>
                    {!hasCrossSemesterEvidence && (
                      <EmptyState
                        title="目前只在一个学期出现"
                        description="下面展示的是当前学期资料中的相关原文。"
                        compact
                      />
                    )}
                    {!ordered.canIdentifyEarliest && semesters.length > 1 && (
                      <Alert
                        type="info"
                        showIcon
                        message="无法判断学期的先后顺序"
                        description="部分资料缺少学期日期，下面按现有顺序展示，不代表最早出现。"
                      />
                    )}
                    <ol className={styles.timelineList}>
                      {semesters.map((semester, semesterIndex) => (
                        <li key={semester.semester.id} className={styles.semesterBlock}>
                          <div className={styles.semesterHead}>
                            <span className={styles.timelineDot} aria-hidden="true">
                              <GitCommitHorizontal size={14} />
                            </span>
                            <div>
                              <h4>{semester.semester.name}</h4>
                              <p>
                                {semester.semester.start_date
                                  ? `学期开始：${semester.semester.start_date}`
                                  : '学期开始日期未提供'}
                                {semesterIndex === 0 && ordered.canIdentifyEarliest && (
                                  <span className={styles.firstBadge}>目前可确认的最早记录</span>
                                )}
                              </p>
                            </div>
                          </div>

                          <div className={styles.courseList}>
                            {semester.courses.map((courseItem) => (
                              <section key={courseItem.course.id} className={styles.courseBlock}>
                                <h5>{courseItem.course.name}</h5>
                                {courseItem.documents.map((docItem) => (
                                  <article key={docItem.document.id} className={styles.docBlock}>
                                    <div className={styles.docHead}>
                                      <strong>{docItem.document.title}</strong>
                                      <Link
                                        to={`/library/documents/${docItem.document.id}`}
                                        className={styles.docLink}
                                        aria-label={`打开资料 ${docItem.document.title}`}
                                      >
                                        查看资料 <ExternalLink size={12} aria-hidden="true" />
                                      </Link>
                                    </div>
                                    {docItem.occurrences.map((occurrence, index) => (
                                      <div
                                        key={`${occurrence.chunk_id}-${index}`}
                                        className={styles.occurrence}
                                      >
                                        <blockquote>{occurrence.quote}</blockquote>
                                        <div className={styles.occurrenceMeta}>
                                          <span>
                                            {occurrence.page ? `第 ${occurrence.page} 页` : ''}
                                          </span>
                                          {occurrence.section && <span>{occurrence.section}</span>}
                                        </div>
                                      </div>
                                    ))}
                                  </article>
                                ))}
                              </section>
                            ))}
                          </div>

                          {semesterIndex < semesters.length - 1 && (
                            <div className={styles.nextSemester} aria-hidden="true">
                              <ArrowDown size={14} />
                              <span>后续学期</span>
                            </div>
                          )}
                        </li>
                      ))}
                    </ol>
                  </>
                )}
              </>
            );
          })()}
      </div>
    </Drawer>
  );
}
