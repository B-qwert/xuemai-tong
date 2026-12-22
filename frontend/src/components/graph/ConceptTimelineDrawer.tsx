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
            const scopeNote = timeline.scope_note?.trim() ?? '';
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
                  <p className={styles.queryLabel}>
                    当前查询概念：<strong>{timeline.concept.name}</strong>
                    <code>{timeline.concept.id}</code>
                  </p>
                  <p>
                    后端报告共 <strong>{timeline.total_occurrences}</strong>{' '}
                    次出现；当前时间线响应列出 <strong>{occurrenceCount}</strong> 条可定位证据，涉及{' '}
                    <strong>{semesterCount}</strong>{' '}
                    个学期。页面不补齐后端未列出的记录，也不把总数当作当前条目数。
                  </p>
                  <p className={styles.firstNote}>
                    {earliestLabel ? (
                      <>
                        当前资料范围内最早观察：<strong>{earliestLabel}</strong>。
                        该字段仅指当前资料库与当前查询范围可确认的最早证据，不代表客观知识起源或范围外情况。
                      </>
                    ) : (
                      <>
                        “最早出现”仅指<strong>当前资料库与当前查询范围内</strong>
                        、本接口返回且可定位的最早证据；不代表客观知识起源或范围外情况。
                      </>
                    )}
                  </p>
                  {scopeNote && (
                    <p className={styles.scopeNote}>
                      <strong>后端范围说明：</strong>
                      {scopeNote}
                    </p>
                  )}
                  <p className={styles.relationNote}>
                    以下只表示概念在不同学期、课程与资料中的<strong>出现</strong>
                    ，不自动等同于知识之间的相关或前置依赖。
                    有证据支持的有向先修关系须在知识图谱的关系详情中另行核对。
                  </p>
                  <p className={styles.sourceNote}>
                    来源：概念时间线接口（{`/graph/concepts/{id}/timeline`}
                    ）；按
                    {ordered.orderSource === 'date'
                      ? '学期开始日期升序'
                      : ordered.orderSource === 'name'
                        ? '规范学年/学期数字顺序'
                        : '后端返回顺序（缺少可靠排序依据，未声称最早）'}
                    展示，不按名称字典序排序。
                  </p>
                </div>

                {semesters.length === 0 ? (
                  <EmptyState
                    title="暂无跨学期证据"
                    description="后端没有返回该概念在当前资料库中的出现记录，不能推断其跨学期脉络。"
                    compact
                  />
                ) : (
                  <>
                    {!hasCrossSemesterEvidence && (
                      <EmptyState
                        title="暂无跨学期证据"
                        description="当前返回的记录只涉及一个学期；下面仍展示该学期的既有证据，不自动补齐不存在的学期、课程或资料。"
                        compact
                      />
                    )}
                    {!ordered.canIdentifyEarliest && semesters.length > 1 && (
                      <Alert
                        type="info"
                        showIcon
                        message="学期先后顺序暂无法可靠比较"
                        description="部分记录缺少可解析的开始日期及规范学年学期名称，页面保持后端顺序，不把第一条标为最早出现。"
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
                                  <span className={styles.firstBadge}>当前查询范围内最早证据</span>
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
                                            {occurrence.page
                                              ? `第 ${occurrence.page} 页`
                                              : '页码未提供'}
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
