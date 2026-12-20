import { useCallback, useEffect, useState } from 'react';
import { Alert, Drawer, Tag } from 'antd';
import { ArrowDown, ExternalLink, GitCommitHorizontal } from 'lucide-react';
import { Link } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { getConceptTimeline } from '@/api/graph';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import type { ConceptTimeline } from '@/types/graph';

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
            message="Mock 时间线样例"
            description="以下记录来自仓库 Mock 样例（含阶段五合成关系演示），仅用于展示跨学期溯源交互，不是对真实资料的自动抽取结果。"
          />
        )}
        {loading && <LoadingState label="正在加载概念时间线" rows={6} />}
        {!loading && error && (
          <ErrorState
            error={error}
            title="时间线加载失败"
            onRetry={() => setReloadKey((value) => value + 1)}
          />
        )}
        {!loading && !error && timeline && (
          <>
            <div className={styles.summary}>
              <div className={styles.summaryTitle}>
                <h3>{timeline.concept.name}</h3>
                {timeline.cross_semester ? (
                  <Tag color="processing">跨学期出现</Tag>
                ) : (
                  <Tag>单学期记录</Tag>
                )}
              </div>
              <p>
                后端标记 <strong>{timeline.timeline.length}</strong> 个学期、
                <strong>{timeline.total_occurrences}</strong> 次出现记录；以下按学期升序展示。
                记录中的“首次出现”仅指当前返回时间线中最早的一条，不推断范围外的情况。
              </p>
              <p className={styles.sourceNote}>
                来源：概念时间线接口（{`/graph/concepts/{id}/timeline`}
                ）；不去重、不补造页面或段落。
              </p>
            </div>

            {timeline.timeline.length === 0 ? (
              <EmptyState
                title="暂无时间线记录"
                description="后端没有返回该概念的出现记录。"
                compact
              />
            ) : (
              <ol className={styles.timelineList}>
                {timeline.timeline.map((semester, semesterIndex) => (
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
                          {semesterIndex === 0 && (
                            <span className={styles.firstBadge}>记录中的首次出现</span>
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
                                      {occurrence.page ? `第 ${occurrence.page} 页` : '页码未提供'}
                                    </span>
                                    {occurrence.section && <span>{occurrence.section}</span>}
                                    <code title={occurrence.chunk_id}>
                                      chunk {occurrence.chunk_id}
                                    </code>
                                  </div>
                                </div>
                              ))}
                            </article>
                          ))}
                        </section>
                      ))}
                    </div>

                    {semesterIndex < timeline.timeline.length - 1 && (
                      <div className={styles.nextSemester} aria-hidden="true">
                        <ArrowDown size={14} />
                        <span>后续学期</span>
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </div>
    </Drawer>
  );
}
