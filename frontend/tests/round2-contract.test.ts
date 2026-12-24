/** 第二轮接口兼容：搜索、会话消息分页、ChatResponse 真实字段与可空值。 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { http } from '@/api/client';
import { searchKnowledge } from '@/api/search';
import { listSessionMessages } from '@/api/sessions';
import type { ChatResponse } from '@/types/chat';
import type { SearchRequest, SearchResponse } from '@/types/search';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('第二轮真实接口契约兼容', () => {
  it('搜索请求透传新字段，响应可包含负 BM25、null 相似度与缺失元数据', async () => {
    const request: SearchRequest = {
      query: '梯度下降的学习率',
      top_n: 12,
      semester_ids: ['sem_01'],
      course_ids: null,
      doc_types: ['note'],
      use_hybrid: true,
      mode: 'bm25',
      include_history: true,
      version_ids: ['ver_history', 'ver_current'],
      expand_semesters: false,
      rrf_k: 60,
    };
    const response: SearchResponse = {
      query: request.query,
      results: [
        {
          chunk_id: 'chunk_full_identifier_0001',
          parent_id: null,
          content: '真实子块原文',
          context: null,
          cosine_similarity: null,
          cosine_distance: null,
          bm25_score: -2.31,
          rrf_score: 0.0328,
          vector_rank: null,
          bm25_rank: 1,
          hit_sources: ['bm25'],
          semester: { id: 'sem_01', name: '2024-2025学年第一学期' },
          course: { id: 'crs_01', name: '最优化方法' },
          document: { id: 'doc_01', title: '最优化方法讲义' },
          version: { id: 'ver_history', version_no: 1 },
          page: null,
          section: '第2章 > 2.4',
          doc_type: 'note',
        },
      ],
      total: 2,
      filters_applied: {
        semester_ids: ['sem_01'],
        course_ids: null,
        doc_types: ['note'],
      },
      timing: { preprocess_ms: 1, vector_ms: 0, bm25_ms: 2, fusion_ms: 0, total_ms: 3 },
    };
    const requestSpy = vi.spyOn(http, 'request').mockResolvedValueOnce({ data: response } as never);

    const result = await searchKnowledge(request, undefined, 'real');

    expect(result).toEqual(response);
    expect(result.results[0]?.bm25_score).toBe(-2.31);
    expect(result.results[0]?.cosine_similarity).toBeNull();
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({ url: '/search', method: 'POST', data: request }),
    );
  });

  it('消息分页使用 order/page/page_size 且保留历史引用快照与可选 trust 字段', async () => {
    const page = {
      items: [
        {
          id: 'msg_assistant_history',
          role: 'assistant' as const,
          content: '历史回答[2]',
          status: 'degraded' as const,
          created_at: '2026-12-21T00:00:00Z',
          citation_status: 'mixed' as const,
          evidence_supported: false,
          semantic_support: 'not_checked',
          invalid_citations: ['cit_bad'],
          degraded_reason: 'fallback_mixed_citations',
          citations: [
            {
              citation_index: 2,
              citation_id: 'cit_snapshot',
              document_title: '已删除历史资料',
              semester_name: null,
              course_name: null,
              page_no: 5,
              section_path: '旧章节',
              quote: '历史引用快照',
              relevance: null,
              is_valid: false,
              file_available: false,
              semantic_support: 'not_checked',
            },
          ],
        },
      ],
      total: 1,
      page: 2,
      page_size: 50,
      total_pages: 3,
    };
    const requestSpy = vi.spyOn(http, 'request').mockResolvedValueOnce({ data: page } as never);

    const result = await listSessionMessages(
      'ses/with space',
      { order: 'asc', page: 2, page_size: 50 },
      undefined,
      'real',
    );

    expect(result.items[0]?.citations?.[0]).toMatchObject({
      citation_index: 2,
      relevance: null,
      is_valid: false,
      file_available: false,
    });
    expect(result.items[0]?.status).toBe('degraded');
    expect(requestSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        url: '/sessions/ses%2Fwith%20space/messages',
        method: 'GET',
        params: { order: 'asc', page: 2, page_size: 50 },
      }),
    );
  });

  it('ChatResponse 接受快照/可空字段和公开 AgentRun steps，不依赖旧扁平 citation', () => {
    const response = {
      run_id: 'run_1',
      session_id: 'ses_1',
      user_message: {
        id: 'msg_u',
        role: 'user',
        content: '问题',
        status: 'completed',
        created_at: '2026-12-21T00:00:00Z',
      },
      assistant_message: {
        id: 'msg_a',
        role: 'assistant',
        content: '回答',
        status: 'completed',
        created_at: '2026-12-21T00:00:01Z',
        citation_status: 'valid',
        semantic_support: 'not_checked',
        evidence_supported: true,
        invalid_citations: [],
        degraded_reason: null,
        citations: [
          {
            citation_index: 2,
            citation_id: 'cit_2',
            document_title: '资料',
            relevance: null,
          },
        ],
      },
      citations: [
        {
          id: 'cit_2',
          message_id: 'msg_a',
          citation_index: 2,
          chunk_id: null,
          document: null,
          version: null,
          semester: null,
          course: null,
          page_no: null,
          section_path: null,
          quote: '快照原文',
          char_offset_start: 0,
          char_offset_end: 4,
          relevance: null,
          is_valid: false,
          file_available: false,
          file_url: null,
          semantic_support: 'not_checked',
          created_at: '2026-12-21T00:00:01Z',
        },
      ],
      agent_run: {
        id: 'run_1',
        session_id: 'ses_1',
        intent: 'search',
        status: 'succeeded',
        tool_call_count: 0,
        retry_count: 0,
        llm_call_count: 0,
        total_tokens: 0,
        created_at: '2026-12-21T00:00:00Z',
        steps: [],
      },
      steps: [],
    } satisfies ChatResponse;

    expect(response.assistant_message.citations?.[0]?.citation_index).toBe(2);
    expect(response.citations[0]?.document).toBeNull();
    expect(response.citations[0]?.relevance).toBeNull();
  });
});
