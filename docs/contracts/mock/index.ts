/**
 * Mock 数据统一导出与请求分发（设计稿）
 *
 * 用法（阶段三实现时参考）：
 *   VITE_USE_MOCK=true 时，`src/api/client.ts` 的请求走 `mockRequest(config)`。
 *
 * 注意：
 * - 本文件为**设计示例**，不是可运行代码；本阶段未初始化前端工程。
 * - 所有数据为虚构示例，不含真实个人资料与密钥。
 */

import health from './health.json';
import stats from './stats.json';
import settings from './settings.json';
import semesters from './semesters.json';
import courses from './courses.json';
import documents from './documents.json';
import documentDetail from './document-detail.json';
import uploadResponse from './upload-response.json';
import tasks from './tasks.json';
import searchResponse from './search-response.json';
import chatResponse from './chat-response.json';
import sseEvents from './sse-events.json';
import sessions from './sessions.json';
import sessionDetail from './session-detail.json';
import citations from './citations.json';
import graph from './graph.json';
import graphConcepts from './graph-concepts.json';
import diff from './diff.json';
import agentRun from './agent-run.json';
import errors from './errors.json';

export const mockData = {
  health,
  stats,
  settings,
  semesters,
  courses,
  documents,
  documentDetail,
  uploadResponse,
  tasks,
  searchResponse,
  chatResponse,
  sseEvents,
  sessions,
  sessionDetail,
  citations,
  graph,
  graphConcepts,
  diff,
  agentRun,
  errors,
} as const;

/** Mock 路由表：method + 路径模式 → 返回数据 */
export const mockRoutes: Array<{
  method: string;
  pattern: RegExp;
  handler: (match: RegExpMatchArray, body?: unknown) => unknown;
}> = [
  { method: 'GET', pattern: /^\/api\/v1\/health$/, handler: () => health.ok },
  { method: 'GET', pattern: /^\/api\/v1\/system\/stats$/, handler: () => stats },
  { method: 'GET', pattern: /^\/api\/v1\/system\/settings$/, handler: () => settings },
  { method: 'GET', pattern: /^\/api\/v1\/semesters$/, handler: () => semesters },
  { method: 'GET', pattern: /^\/api\/v1\/courses$/, handler: () => courses },
  { method: 'GET', pattern: /^\/api\/v1\/documents$/, handler: () => documents },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/documents\/([^/]+)$/,
    handler: () => documentDetail,
  },
  { method: 'POST', pattern: /^\/api\/v1\/documents\/upload$/, handler: () => uploadResponse.new_document },
  { method: 'GET', pattern: /^\/api\/v1\/tasks\/([^/]+)$/, handler: () => tasks.succeeded },
  { method: 'POST', pattern: /^\/api\/v1\/search$/, handler: () => searchResponse },
  { method: 'POST', pattern: /^\/api\/v1\/chat$/, handler: () => chatResponse },
  { method: 'GET', pattern: /^\/api\/v1\/sessions$/, handler: () => sessions },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/sessions\/([^/]+)$/,
    handler: () => sessionDetail,
  },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/citations\/([^/]+)$/,
    handler: () => citations.detail,
  },
  { method: 'GET', pattern: /^\/api\/v1\/graph$/, handler: () => graph },
  { method: 'GET', pattern: /^\/api\/v1\/graph\/concepts$/, handler: () => graphConcepts.concepts },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/graph\/concepts\/([^/]+)\/timeline$/,
    handler: () => graphConcepts.timeline,
  },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/graph\/concepts\/([^/]+)$/,
    handler: () => graphConcepts.concept_detail,
  },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/graph\/relations\/([^/]+)$/,
    handler: () => graphConcepts.relation_detail,
  },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/documents\/([^/]+)\/diff$/,
    handler: () => diff.normal,
  },
  {
    method: 'GET',
    pattern: /^\/api\/v1\/agent\/runs\/([^/]+)$/,
    handler: () => agentRun.run,
  },
];

export { sseEvents, errors };
