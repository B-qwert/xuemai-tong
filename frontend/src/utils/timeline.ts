/** 时间线排序只使用开始日期或规范学年/学期数字；不按学期名字符串字典序。 */

import type { ConceptTimeline, TimelineSemester } from '@/types/graph';
import { isRecord } from '@/types/api';

export type TimelineOrderSource = 'date' | 'name' | 'original';

export interface OrderedTimeline {
  semesters: TimelineSemester[];
  orderSource: TimelineOrderSource;
  canIdentifyEarliest: boolean;
}

function validDateOrder(value?: string | null): number | null {
  if (!value) return null;
  const timestamp = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(timestamp) ? timestamp : null;
}

function parsedNameOrder(name: string): number | null {
  const match = /(\d{4})\s*[-–—]\s*(\d{4})\s*学年\s*第\s*([一二三123])\s*学期/.exec(name);
  if (!match?.[1] || !match[3]) return null;
  const term = { 一: 1, 二: 2, 三: 3, '1': 1, '2': 2, '3': 3 }[match[3]];
  if (!term) return null;
  return Number(match[1]) * 10 + term;
}

export function orderConceptTimeline(timeline: ConceptTimeline): OrderedTimeline {
  const indexed = timeline.timeline.map((item, index) => ({ item, index }));
  if (indexed.length < 2) {
    return {
      semesters: timeline.timeline.slice(),
      orderSource: 'original',
      canIdentifyEarliest: indexed.length === 1,
    };
  }

  const dates = timeline.timeline.map((item) => validDateOrder(item.semester.start_date));
  if (dates.every((value): value is number => value !== null)) {
    const semesters = indexed
      .sort((a, b) => dates[a.index]! - dates[b.index]! || a.index - b.index)
      .map(({ item }) => item);
    return { semesters, orderSource: 'date', canIdentifyEarliest: true };
  }

  const names = timeline.timeline.map((item) => parsedNameOrder(item.semester.name));
  if (names.every((value): value is number => value !== null)) {
    const semesters = indexed
      .sort((a, b) => names[a.index]! - names[b.index]! || a.index - b.index)
      .map(({ item }) => item);
    return { semesters, orderSource: 'name', canIdentifyEarliest: true };
  }

  // 无法可靠比较时保持后端顺序，不猜测最早学期，也不丢掉任何已返回记录。
  return {
    semesters: timeline.timeline.slice(),
    orderSource: 'original',
    canIdentifyEarliest: false,
  };
}

export function timelineOccurrenceCount(timeline: ConceptTimeline): number {
  let count = 0;
  for (const semester of timeline.timeline) {
    for (const courseItem of semester.courses) {
      for (const docItem of courseItem.documents) count += docItem.occurrences.length;
    }
  }
  return count;
}

export function timelineSemesterCount(timeline: ConceptTimeline): number {
  return new Set(timeline.timeline.map((item) => item.semester.id)).size;
}

function trimmedString(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

/**
 * 展示后端 earliest_observed 的“当前资料范围最早观察”摘要。
 * 交接文件给出了字段名但未附最终 JSON 结构；兼容 string 与常见学期/课程/资料对象字段，
 * 不把缺失片段补造成新实体。最终 shape 待队长 Git 交付 OpenAPI 后锁定。
 */
export function formatEarliestObserved(value: unknown): string | null {
  if (typeof value === 'string') return trimmedString(value);
  if (!isRecord(value)) return null;
  const parts: string[] = [];
  const semesterValue = value.semester;
  if (typeof semesterValue === 'string') {
    const text = trimmedString(semesterValue);
    if (text) parts.push(text);
  } else if (isRecord(semesterValue)) {
    const text = trimmedString(semesterValue.name) ?? trimmedString(semesterValue.start_date);
    if (text) parts.push(text);
  }
  if (parts.length === 0) {
    const text =
      trimmedString(value.semester_name) ??
      trimmedString(value.name) ??
      trimmedString(value.start_date);
    if (text) parts.push(text);
  }

  const courseValue = value.course;
  const course =
    typeof courseValue === 'string'
      ? trimmedString(courseValue)
      : isRecord(courseValue)
        ? trimmedString(courseValue.name)
        : trimmedString(value.course_name);
  if (course) parts.push(course);

  const documentValue = value.document;
  const documentTitle =
    typeof documentValue === 'string'
      ? trimmedString(documentValue)
      : isRecord(documentValue)
        ? (trimmedString(documentValue.title) ?? trimmedString(documentValue.name))
        : trimmedString(value.document_title);
  if (documentTitle) parts.push(documentTitle);

  const page =
    typeof value.page === 'number' && Number.isFinite(value.page)
      ? value.page
      : typeof value.page_no === 'number' && Number.isFinite(value.page_no)
        ? value.page_no
        : null;
  if (page !== null) parts.push(`第 ${page} 页`);
  if (parts.length === 0) {
    const chunkId = trimmedString(value.chunk_id);
    if (chunkId) parts.push(`证据块 ${chunkId}`);
  }
  return parts.length > 0 ? [...new Set(parts)].join(' · ') : null;
}
