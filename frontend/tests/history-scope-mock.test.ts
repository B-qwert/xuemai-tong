/** 阶段八独立 Mock：候选版本真实来自 Mock 资料/版本接口，不回写共享契约。 */

import { describe, expect, it, vi } from 'vitest';

import { streamChat } from '@/api/chat';
import { getCitation } from '@/api/citations';
import { getAgentRun } from '@/api/agent';
import { deleteDocument, uploadDocumentVersion } from '@/api/documents';
import { loadHistoryVersionCatalog } from '@/api/historyVersions';
import { getSession } from '@/api/sessions';
import type { TypedSseEvent } from '@/types/chat';
import type { DocumentListItem, DocumentVersionSummary, DocumentStatus } from '@/types/library';
import { buildHistoryVersionOptions } from '@/api/historyVersions';
import { useChatStore } from '@/stores/chatStore';
import { resolveCitationVersionRole } from '@/utils/citationSource';
import { isHistoryScopeRejection } from '@/utils/historyScope';

const SESSION_ID = 'ses_01HQ0000000000000000001';
const STRUCTURE_DOC_ID = 'doc_01HQ0000000000000000001';
const STRUCTURE_COURSE_ID = 'crs_01HQ0000000000000000001';
const V1 = 'ver_01HQ0000000000000000001';
const V2 = 'ver_01HQ0000000000000000002';
const V3 = 'ver_01HQ0000000000000000003';
const otherCourseId = 'crs_01HQ0000000000000000011';

function fixtureVersion(
  id: string,
  versionNo: number,
  status: DocumentStatus = 'ready',
  overrides: Partial<DocumentVersionSummary> = {},
): DocumentVersionSummary {
  return {
    id,
    version_no: versionNo,
    file_name: `测试资料-v${versionNo}.pdf`,
    file_ext: 'pdf',
    file_size: 1024,
    status,
    chunk_count: status === 'ready' ? 4 : 0,
    created_at: '2026-12-24T00:00:00Z',
    ready_at: status === 'ready' ? '2026-12-24T00:05:00Z' : null,
    ...overrides,
  };
}

function fixtureDoc(
  id: string,
  currentVersion?: DocumentVersionSummary | null,
  overrides: Partial<DocumentListItem> = {},
): DocumentListItem {
  return {
    id,
    course_id: 'course_fixture',
    course_name: '数据结构',
    semester_id: 'semester_fixture',
    semester_name: '2026-2027学年第一学期',
    title: '测试资料',
    doc_type: 'note',
    version_count: 2,
    current_version: currentVersion,
    created_at: '2026-12-24T00:00:00Z',
    updated_at: '2026-12-24T00:05:00Z',
    ...overrides,
  };
}

describe('历史版本候选只来自资料与版本接口', () => {
  it('Mock 目录接口返回实际资料、课程、版本号、文件名与可得时间，并区分当前/历史', async () => {
    const catalog = await loadHistoryVersionCatalog();
    const structure = catalog.options.filter((item) => item.document_id === STRUCTURE_DOC_ID);
    expect(structure.map((item) => [item.version_no, item.role, item.selectable])).toEqual([
      [3, 'current', true],
      [2, 'historical', true],
      [1, 'historical', true],
    ]);
    expect(structure.map((item) => item.version_id)).toEqual([V3, V2, V1]);
    for (const item of structure) {
      expect(item.document_title).toBe('数据结构课件');
      expect(item.course_name).toBe('数据结构');
      expect(item.semester_name).toBeTruthy();
      expect(item.file_name).toContain(`第${item.version_no}版`);
      expect(item.ready_at).toBeTruthy();
    }
    expect(catalog.failed_documents).toEqual([]);

    const notesOnly = await loadHistoryVersionCatalog({ doc_types: ['note'] });
    expect(notesOnly.options.some((item) => item.document_id === STRUCTURE_DOC_ID)).toBe(false);
    expect(notesOnly.options.every((item) => item.doc_type === 'note')).toBe(true);
  });

  it('未就绪、已删除、不可用及当前标记缺失的版本绝不可选，已删除资料不产生选项', () => {
    const current = fixtureVersion('v2', 2);
    const history = fixtureVersion('v1', 1);
    const pendingHistory = fixtureVersion('v_history_pending', 0, 'parsing');
    const deletedVersion = fixtureVersion('v_deleted', 0, 'ready', {
      version_no: 3,
      deleted_at: '2026-12-24T01:00:00Z',
    });
    const unavailable = fixtureVersion('v_unavailable', 4, 'ready', {
      is_available: false,
    });
    const doc = fixtureDoc('doc_active', current);
    const deletedDoc = fixtureDoc('doc_deleted', fixtureVersion('v_doc_del', 1), {
      deleted_at: '2026-12-24T02:00:00Z',
    });
    const unknownCurrent = fixtureDoc('doc_unknown', null);
    const options = buildHistoryVersionOptions(
      [doc, deletedDoc, unknownCurrent],
      new Map([
        [
          doc.id,
          [
            { ...current, version_no: 2 },
            { ...history, version_no: 1 },
            pendingHistory,
            deletedVersion,
            unavailable,
          ],
        ],
        [deletedDoc.id, [fixtureVersion('v_doc_del', 1)]],
        [unknownCurrent.id, [fixtureVersion('v_role_unknown', 1)]],
      ]),
    );
    expect(options.some((item) => item.document_id === deletedDoc.id)).toBe(false);
    expect(options.filter((item) => item.selectable).map((item) => item.version_id)).toEqual([
      'v2',
      'v1',
    ]);
    for (const id of ['v_history_pending', 'v_deleted', 'v_unavailable', 'v_role_unknown']) {
      const option = options.find((item) => item.version_id === id);
      expect(option).toBeDefined();
      expect(option?.selectable).toBe(false);
      expect(option?.unavailable_reason).toBeTruthy();
    }
  });
});

describe('版本失效拒绝识别（最终真实错误码）', () => {
  it('只按 VERSION_NOT_FOUND/DOCUMENT_NOT_FOUND 与 VALIDATION_ERROR+reason_code 识别；旧临时码不再依赖', () => {
    expect(isHistoryScopeRejection('VERSION_NOT_FOUND')).toBe(true);
    expect(isHistoryScopeRejection('DOCUMENT_NOT_FOUND')).toBe(true);
    for (const reasonCode of [
      'version_not_ready',
      'version_index_invalid',
      'version_out_of_scope',
      'scope_id_not_found',
    ]) {
      expect(isHistoryScopeRejection('VALIDATION_ERROR', { reason_code: reasonCode })).toBe(true);
    }
    expect(
      isHistoryScopeRejection('VALIDATION_ERROR', { reason_code: 'request_validation_error' }),
    ).toBe(false);
    expect(isHistoryScopeRejection('SSE_NETWORK_ERROR')).toBe(false);
    expect(isHistoryScopeRejection('BUDGET_EXCEEDED')).toBe(false);
    expect(isHistoryScopeRejection('HTTP_422', { reason_code: 'version_not_ready' })).toBe(false);
    expect(
      isHistoryScopeRejection('HISTORY_SCOPE_CONFLICT', { reason_code: 'version_out_of_scope' }),
    ).toBe(false);
    expect(isHistoryScopeRejection('VERSION_NOT_READY')).toBe(false);
  });
});

describe('阶段八第二轮 Mock：最终 scope、命中版本、is_current 与拒绝路径', () => {
  it('显式历史请求规范化重复版本，SSE 回显 scope/命中；AgentRun 保存原始范围与过滤；引用 is_current=false', async () => {
    const events: TypedSseEvent[] = [];
    await streamChat(
      {
        session_id: SESSION_ID,
        question: 'Mock 历史范围演示',
        include_history: true,
        version_ids: [V1, V1],
      },
      (event) => events.push(event),
    );
    const scope = { include_history: true, version_ids: [V1] };
    expect(events[0]?.event === 'agent_start' && events[0].data.scope).toEqual(scope);
    expect(events.some((event) => event.event === 'error')).toBe(false);
    const done = events.at(-1);
    expect(done?.event === 'done' && done.data.scope).toEqual(scope);
    expect(done?.event === 'done' && done.data.status).toBe('succeeded');
    const retrieval = events.find((event) => event.event === 'retrieval_result');
    expect(retrieval?.event).toBe('retrieval_result');
    if (!retrieval || retrieval.event !== 'retrieval_result') throw new Error('缺少检索事件');
    expect(retrieval.data.scope).toEqual(scope);
    expect(retrieval.data.retrieved_version_ids).toEqual([V1]);
    expect(retrieval.data.history_mode).toBe('scoped_retrieval_only');
    expect(retrieval.data.filters).toMatchObject({
      include_history: true,
      version_ids: [V1],
      scope,
      semester_ids: [],
      course_ids: [],
      doc_types: [],
    });
    const citationEvent = events.find((event) => event.event === 'citation');
    expect(citationEvent?.event).toBe('citation');
    if (!citationEvent || citationEvent.event !== 'citation') throw new Error('缺少引用事件');
    expect(citationEvent.data).toMatchObject({
      citation_index: 1,
      document_id: STRUCTURE_DOC_ID,
      version_id: V1,
      is_current: false,
      is_valid: true,
      file_available: false,
      semantic_support: 'not_checked',
    });
    expect(citationEvent.data.chunk_id).toBeTruthy();

    const saved = await getSession(SESSION_ID);
    const assistant = saved.messages?.at(-1);
    expect(assistant?.role).toBe('assistant');
    // 消息本身不承载范围；范围只能经 agent_run_id 读取权威 AgentRun。
    expect(assistant).not.toHaveProperty('requested_history_scope');
    expect(assistant).not.toHaveProperty('confirmed_history_scope');
    expect(assistant).not.toHaveProperty('run_scope');
    expect(assistant?.citations?.[0]).toMatchObject({ version_id: V1, is_current: false });
    const runId = done?.event === 'done' ? done.data.run_id : '';
    const run = await getAgentRun(runId);
    expect(run).toMatchObject({
      requested_scope: scope,
      requested_filters: { semester_ids: [], course_ids: [], doc_types: [] },
      scope,
      retrieved_version_ids: [V1],
      history_mode: 'scoped_retrieval_only',
    });

    const citation = await getCitation(citationEvent.data.citation_id);
    expect(citation).toMatchObject({
      document: { id: STRUCTURE_DOC_ID, title: '数据结构课件' },
      version: { id: V1, version_no: 1, is_current: false },
      chunk_id: citationEvent.data.chunk_id,
      is_valid: true,
      file_available: false,
      file_url: null,
      semantic_support: 'not_checked',
    });
    expect(resolveCitationVersionRole(citation).role).toBe('historical');

    const currentOnlyEvents: TypedSseEvent[] = [];
    await streamChat({ session_id: SESSION_ID, question: '普通 Mock 当前版本问答' }, (event) =>
      currentOnlyEvents.push(event),
    );
    const defaultScope = { include_history: false, version_ids: [] };
    expect(
      currentOnlyEvents[0]?.event === 'agent_start' && currentOnlyEvents[0].data.scope,
    ).toEqual(defaultScope);
    const plainDone = currentOnlyEvents.at(-1);
    expect(plainDone?.event === 'done' && plainDone.data.scope).toEqual(defaultScope);
    const plainRun = plainDone?.event === 'done' ? await getAgentRun(plainDone.data.run_id) : null;
    expect(plainRun).toMatchObject({
      requested_scope: defaultScope,
      scope: defaultScope,
      requested_filters: { semester_ids: [], course_ids: [], doc_types: [] },
    });
    expect(plainRun?.retrieved_version_ids?.length ?? 0).toBeGreaterThan(0);
  });

  it('is_current 是读取时角色：给旧当前引用所在资料上传新版本后，旧引用变成历史版本', async () => {
    const citationId = 'cit_01HQ0000000000000000001';
    const docId = 'doc_01HQ0000000000000000010';
    const before = await getCitation(citationId);
    expect(before.version).toMatchObject({ id: 'ver_01HQ0000000000000000010', is_current: true });
    expect(resolveCitationVersionRole(before).role).toBe('current');

    const uploaded = await uploadDocumentVersion(
      docId,
      new File(['临时 Mock 版本角色变更正文'], '最优化方法讲义-新版本.txt', {
        type: 'text/plain',
      }),
    );
    expect(uploaded.version.id).not.toBe(before.version?.id);
    const after = await getCitation(citationId);
    expect(after.version).toMatchObject({
      id: 'ver_01HQ0000000000000000010',
      is_current: false,
    });
    expect(resolveCitationVersionRole(after).role).toBe('historical');
  });

  it('不存在/已删除版本为404 VERSION_NOT_FOUND+reason_code；未就绪/范围冲突/无效范围为400 VALIDATION_ERROR', async () => {
    const missingEvents = vi.fn();
    await expect(
      streamChat(
        {
          session_id: SESSION_ID,
          question: '不存在的版本',
          include_history: true,
          version_ids: ['ver_missing_fixture'],
        },
        missingEvents,
      ),
    ).rejects.toMatchObject({
      code: 'VERSION_NOT_FOUND',
      status: 404,
      details: { reason_code: 'version_not_found' },
    });
    expect(missingEvents).not.toHaveBeenCalled();

    await expect(
      streamChat(
        {
          session_id: SESSION_ID,
          question: '范围冲突',
          include_history: true,
          version_ids: [V1],
          course_ids: [otherCourseId],
        },
        vi.fn(),
      ),
    ).rejects.toMatchObject({
      code: 'VALIDATION_ERROR',
      status: 400,
      details: { reason_code: 'version_out_of_scope' },
    });

    await expect(
      streamChat(
        {
          session_id: SESSION_ID,
          question: '无效范围 id',
          include_history: true,
          version_ids: [V1],
          semester_ids: ['sem_missing_fixture'],
        },
        vi.fn(),
      ),
    ).rejects.toMatchObject({
      code: 'VALIDATION_ERROR',
      status: 400,
      details: { reason_code: 'scope_id_not_found' },
    });

    const uploaded = await uploadDocumentVersion(
      STRUCTURE_DOC_ID,
      new File(['临时 Mock 新版本正文'], '数据结构-新版本草稿.txt', {
        type: 'text/plain',
      }),
    );
    expect(uploaded.version.status).toBe('pending');
    await expect(
      streamChat(
        {
          session_id: SESSION_ID,
          question: '未就绪版本',
          include_history: true,
          version_ids: [uploaded.version.id],
        },
        vi.fn(),
      ),
    ).rejects.toMatchObject({
      code: 'VALIDATION_ERROR',
      status: 400,
      details: { reason_code: 'version_not_ready' },
    });
    const catalog = await loadHistoryVersionCatalog();
    expect(catalog.options.find((item) => item.version_id === uploaded.version.id)).toMatchObject({
      role: 'current',
      selectable: false,
      status: 'pending',
    });
    expect(catalog.options.find((item) => item.version_id === V1)).toMatchObject({
      role: 'historical',
      selectable: true,
    });

    await deleteDocument(STRUCTURE_DOC_ID);
    await expect(
      streamChat(
        {
          session_id: SESSION_ID,
          question: '资料删除后仍请求旧版本',
          include_history: true,
          version_ids: [V1],
        },
        vi.fn(),
      ),
    ).rejects.toMatchObject({
      code: 'VERSION_NOT_FOUND',
      status: 404,
      details: { reason_code: 'version_not_found' },
    });
    const afterDelete = await loadHistoryVersionCatalog();
    expect(afterDelete.options.some((item) => item.document_id === STRUCTURE_DOC_ID)).toBe(false);
  });

  it('重载 Mock 会话经 agent_run_id 恢复原始范围、过滤器、可信 scope 和命中，且不自动新增消息/调用', async () => {
    const filters = {
      semester_ids: ['sem_01HQ0000000000000000001'],
      course_ids: [STRUCTURE_COURSE_ID],
      doc_types: ['slide' as const],
    };
    await useChatStore.getState().sendMessage('带过滤的历史范围重载测试', filters, {
      history: {
        include_history: true,
        version_ids: [V1],
        versions: [],
      },
    });
    const sessionId = useChatStore.getState().activeSessionId;
    expect(sessionId).toBeTruthy();
    const expectedFilters = {
      semester_ids: [...filters.semester_ids],
      course_ids: [...filters.course_ids],
      doc_types: [...filters.doc_types],
    };
    expect(useChatStore.getState().lastFilters).toEqual(expectedFilters);
    expect(useChatStore.getState().lastHistoryScope?.version_ids).toEqual([V1]);
    const before = await getSession(sessionId as string);
    const beforeCount = before.messages?.length ?? 0;

    useChatStore.getState().reset();
    await useChatStore.getState().loadSession(sessionId as string);
    const loaded = useChatStore.getState();
    expect(loaded.lastQuestion).toBe('带过滤的历史范围重载测试');
    expect(loaded.lastFilters).toEqual(expectedFilters);
    expect(loaded.lastHistoryScope).toMatchObject({
      include_history: true,
      version_ids: [V1],
    });
    expect(loaded.lastRequestScopeKnown).toBe(true);
    const assistant = loaded.messages.find((item) => item.role === 'assistant');
    expect(assistant?.run_scope).toMatchObject({
      state: 'loaded',
      source: 'agent_run',
      legacy: false,
      requested_scope: { include_history: true, version_ids: [V1] },
      requested_filters: expectedFilters,
      scope: { include_history: true, version_ids: [V1] },
      retrieved_version_ids: [V1],
    });
    expect(assistant?.run_scope?.warning).toBeNull();
    const after = await getSession(sessionId as string);
    expect(after.messages?.length).toBe(beforeCount);
  });
});
