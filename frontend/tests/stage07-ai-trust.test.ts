/** 阶段七纯逻辑：终态、信任字段、时间线数值排序、完整 ID 关系一致性。 */

import { describe, expect, it } from 'vitest';

import type {
  AnswerTrustFields,
  CitationDetail,
  CitationSummary,
  DoneStatus,
  StreamErrorNotice,
} from '@/types/chat';
import type {
  ConceptTimeline,
  GraphEdgeData,
  GraphResponse,
  RelationDetail,
  TimelineSemester,
} from '@/types/graph';
import {
  canAccessCitationFile,
  citationLocationLabel,
  deriveFinalMessageOutcome,
  displayMessageStatus,
  findMissingCitationMarkers,
  getSourceAvailability,
  semanticSupportLabel,
  sourceAvailabilityLabel,
  streamErrorTitle,
} from '@/utils/chatTrust';
import {
  adaptGraphResponse,
  relationDetailMatchesEdge,
  relationDirection,
  relationLookupId,
} from '@/utils/graph';
import {
  formatEarliestObserved,
  orderConceptTimeline,
  timelineOccurrenceCount,
  timelineSemesterCount,
} from '@/utils/timeline';

function finalOutcome(
  status: DoneStatus,
  overrides: {
    degraded?: boolean;
    content?: string;
    trust?: AnswerTrustFields;
    streamError?: StreamErrorNotice | null;
  } = {},
) {
  return deriveFinalMessageOutcome({
    status,
    degraded: overrides.degraded ?? false,
    content: overrides.content ?? '有依据的回答',
    trust: overrides.trust ?? {},
    streamError: overrides.streamError ?? null,
  });
}

describe('问答终态与信任展示', () => {
  it('成功、降级、失败与 error 后 done 不会把异常回答展示为完整成功', () => {
    expect(finalOutcome('succeeded').status).toBe('completed');
    expect(finalOutcome('succeeded', { degraded: true }).status).toBe('degraded');
    expect(finalOutcome('degraded').status).toBe('degraded');
    expect(finalOutcome('failed').status).toBe('failed');

    const recoverableError: StreamErrorNotice = {
      code: 'LLM_UNAVAILABLE',
      message: '模型服务不可用',
      recoverable: true,
    };
    expect(finalOutcome('succeeded', { streamError: recoverableError })).toMatchObject({
      status: 'degraded',
      notice: recoverableError,
      degradedReasonHint: '模型服务不可用',
    });

    const fatalError: StreamErrorNotice = {
      code: 'EMBEDDING_MODEL_UNAVAILABLE',
      message: '检索不可用',
      recoverable: false,
    };
    expect(finalOutcome('succeeded', { streamError: fatalError }).status).toBe('failed');
    expect(finalOutcome('degraded', { streamError: fatalError }).status).toBe('failed');
  });

  it('空回答、mixed、invalid 与 evidence_supported=false 都不能保持 completed', () => {
    expect(finalOutcome('succeeded', { content: '   ' })).toMatchObject({
      status: 'failed',
      notice: expect.objectContaining({ code: 'EMPTY_ANSWER' }),
    });
    const mixed = finalOutcome('succeeded', { trust: { citation_status: 'mixed' } });
    expect(mixed.status).toBe('degraded');
    expect(mixed.degradedReasonHint).toContain('部分引用未通过核对');
    expect(mixed.degradedReasonHint).not.toContain('citation_status');
    expect(mixed.trustWarning).toBe(true);
    expect(finalOutcome('succeeded', { trust: { citation_status: 'invalid' } }).status).toBe(
      'degraded',
    );
    expect(finalOutcome('succeeded', { trust: { evidence_supported: false } }).status).toBe(
      'degraded',
    );
    expect(
      finalOutcome('degraded', {
        content: '',
        trust: { citation_status: 'invalid' },
      }).status,
    ).toBe('degraded');
  });

  it('历史消息把 mixed/invalid/证据未通过写成 completed 时仍按降级展示', () => {
    const base = {
      id: 'm',
      role: 'assistant' as const,
      content: '回答',
      status: 'completed' as const,
      created_at: '2026-12-21T00:00:00Z',
    };
    expect(displayMessageStatus({ ...base, citation_status: 'valid' })).toBe('completed');
    expect(displayMessageStatus({ ...base, citation_status: 'mixed' })).toBe('degraded');
    expect(displayMessageStatus({ ...base, citation_status: 'invalid' })).toBe('degraded');
    expect(displayMessageStatus({ ...base, evidence_supported: false })).toBe('degraded');
  });

  it('语义支持缺失/not_checked 只显示未核验，不把引用合法写成事实已验证', () => {
    expect(semanticSupportLabel(undefined)).toBe('内容尚未核验');
    expect(semanticSupportLabel(null)).toBe('内容尚未核验');
    expect(semanticSupportLabel('not_checked')).toBe('内容尚未核验');
    expect(semanticSupportLabel('custom_state')).toBe('内容核验：custom_state');
    expect(semanticSupportLabel('custom_state')).not.toContain('事实已验证');
    expect(semanticSupportLabel('custom_state')).not.toContain('已验证');
  });

  it('来源合法、文件可用性与语义支持分开判断，未知状态不被误报为不可用', () => {
    expect(getSourceAvailability({ file_available: true })).toBe('available');
    expect(getSourceAvailability({ file_available: false })).toBe('unavailable');
    expect(getSourceAvailability({})).toBe('unknown');
    expect(getSourceAvailability(null)).toBe('unknown');
    expect(
      sourceAvailabilityLabel({
        id: 'c',
        message_id: 'm',
        citation_index: 1,
        quote: 'q',
        is_valid: true,
        created_at: '2026-12-21T00:00:00Z',
        file_available: false,
      } as CitationDetail),
    ).toBe('原文暂不可用');
    expect(
      sourceAvailabilityLabel({
        id: 'c',
        message_id: 'm',
        citation_index: 1,
        quote: 'q',
        is_valid: true,
        created_at: '2026-12-21T00:00:00Z',
      } as CitationDetail),
    ).toBe('原文状态待确认');
    expect(
      sourceAvailabilityLabel({
        id: 'c-invalid-with-flag',
        message_id: 'm',
        citation_index: 1,
        quote: 'q',
        is_valid: false,
        created_at: '2026-12-21T00:00:00Z',
        file_available: true,
        file_url: '/api/v1/documents/d/versions/v/file',
      }),
    ).toBe('引用已失效');
  });

  it('PDF 用真实页码，非 PDF 只用章节/段落与原文摘录，不伪造页码', () => {
    const base: CitationDetail = {
      id: 'cit',
      message_id: 'm',
      citation_index: 1,
      quote: '原文',
      is_valid: true,
      created_at: '2026-12-21T00:00:00Z',
      document: { id: 'd', title: '资料' },
      version: { id: 'v', version_no: 1, file_ext: 'pdf' },
      page_no: 18,
      section_path: '第2章',
    };
    expect(citationLocationLabel(base)).toBe('PDF 第 18 页');
    expect(citationLocationLabel({ ...base, page_end: 19 })).toBe('PDF 第 18–19 页');
    expect(
      citationLocationLabel({
        ...base,
        page_end: 19,
        location_precision: 'ambiguous',
      }),
    ).toBe('PDF 证据范围第 18–19 页（未能确定精确目标页）');
    expect(
      citationLocationLabel({ ...base, location_precision: 'snapshot_only' }),
    ).toContain('PDF 引用快照第 18 页（原文件不可用）');
    expect(citationLocationLabel({ ...base, page_no: null })).toContain('未提供可靠页码');
    const word = { ...base, version: { id: 'v', version_no: 1, file_ext: 'docx' }, page_no: 99 };
    expect(citationLocationLabel(word)).toContain('非 PDF（DOCX）');
    expect(citationLocationLabel(word)).toContain('第2章');
    expect(citationLocationLabel(word)).not.toContain('99');
    expect(
      citationLocationLabel({ ...base, version: null, page_no: null, section_path: null }),
    ).toContain('未提供可靠位置');
    expect(citationLocationLabel({ ...base, version: null, page_no: 7, section_path: null })).toBe(
      '后端页码：第 7 页（文件类型未提供）',
    );
  });

  it('只有同时 is_valid、file_available 且有 file_url 才允许原文件入口；失效时禁止下载', () => {
    const fileUrl = '/api/v1/documents/d/versions/v/file';
    expect(canAccessCitationFile({ is_valid: true, file_available: true, file_url: fileUrl })).toBe(
      true,
    );
    expect(
      canAccessCitationFile({ is_valid: false, file_available: true, file_url: fileUrl }),
    ).toBe(false);
    expect(
      canAccessCitationFile({ is_valid: true, file_available: false, file_url: fileUrl }),
    ).toBe(false);
    expect(canAccessCitationFile({ is_valid: true, file_available: true, file_url: null })).toBe(
      false,
    );
    expect(canAccessCitationFile(null)).toBe(false);
  });

  it('缺失引用只报告正文里的 [n]，不把代码区误报，也不生成引用', () => {
    const citations: CitationSummary[] = [
      {
        citation_index: 1,
        citation_id: 'cit_1',
        document_title: '资料',
      },
    ];
    expect(findMissingCitationMarkers('正文[1]与[3]，再次[3]。`arr[1]`', citations)).toEqual([3]);
    expect(findMissingCitationMarkers('代码块：\n```\nvalue[9]\n```\n正文[1]', citations)).toEqual(
      [],
    );
  });

  it('错误标题区分 404 未接入、会话不存在、预算、超时、模型、检索与协议错误', () => {
    expect(
      streamErrorTitle({
        code: 'HTTP_404',
        message: '',
        error: { code: 'HTTP_404', message: '', status: 404 },
      }),
    ).toBe('后端 AI 接口尚未接入');
    expect(
      streamErrorTitle({
        code: 'SESSION_NOT_FOUND',
        message: '',
        error: { code: 'SESSION_NOT_FOUND', message: '', status: 404 },
      }),
    ).not.toBe('后端 AI 接口尚未接入');
    expect(streamErrorTitle({ code: 'BUDGET_EXCEEDED', message: '' })).toContain('预算');
    expect(streamErrorTitle({ code: 'REQUEST_TIMEOUT', message: '' })).toBe('请求超时');
    expect(streamErrorTitle({ code: 'LLM_UNAVAILABLE', message: '' })).toBe('模型服务不可用');
    expect(streamErrorTitle({ code: 'VECTOR_STORE_ERROR', message: '' })).toBe('检索不可用');
    expect(streamErrorTitle({ code: 'SSE_PROTOCOL_ERROR', message: '', recoverable: false })).toBe(
      '流式响应异常结束',
    );
  });

  it('阶段八第二轮按最终 VALIDATION_ERROR+reason_code 与实际错误码区分标题，不依赖临时 HISTORY_*', () => {
    const validation = (reasonCode: string, message = '请求参数校验失败') =>
      streamErrorTitle({
        code: 'VALIDATION_ERROR',
        message,
        error: {
          code: 'VALIDATION_ERROR',
          message,
          status: 400,
          details: { field: 'version_ids', reason_code: reasonCode },
        },
      });
    expect(validation('version_not_ready')).toBe('所选版本尚未就绪');
    expect(validation('version_index_invalid')).toBe('所选版本索引不完整');
    expect(validation('version_out_of_scope')).toBe('所选版本与检索范围冲突');
    expect(validation('scope_id_not_found')).toBe('检索范围包含无效标识');
    expect(validation('request_validation_error', 'version_ids 格式错误')).toBe('历史范围参数无效');
    expect(validation('other_reason')).toBe('请求参数校验失败');
    expect(
      streamErrorTitle({
        code: 'HTTP_422',
        message: '请求参数校验失败：Extra inputs are not permitted',
        error: { code: 'HTTP_422', message: '', status: 422 },
      }),
    ).toBe('后端可能尚未支持历史范围字段');
    expect(streamErrorTitle({ code: 'CLIENT_HISTORY_SCOPE_INVALID', message: '' })).toBe(
      '历史范围参数无效',
    );
    expect(
      streamErrorTitle({
        code: 'VERSION_NOT_FOUND',
        message: '',
        error: { code: 'VERSION_NOT_FOUND', message: '', status: 404 },
      }),
    ).toBe('历史版本不存在或不可访问');
    expect(streamErrorTitle({ code: 'DOCUMENT_NOT_FOUND', message: '' })).toBe(
      '资料不存在或不可访问',
    );
    expect(streamErrorTitle({ code: 'FILE_MISSING', message: '' })).toBe('来源文件缺失');
    expect(streamErrorTitle({ code: 'RUN_NOT_FOUND', message: '' })).toBe(
      '执行记录不存在或不可访问',
    );
    expect(streamErrorTitle({ code: 'CITATION_NOT_FOUND', message: '' })).toBe(
      '引用不存在或不可访问',
    );
    expect(streamErrorTitle({ code: 'LLM_UNAVAILABLE', message: '' })).toBe('模型服务不可用');
    expect(streamErrorTitle({ code: 'BUDGET_EXCEEDED', message: '' })).toContain('预算');
    expect(streamErrorTitle({ code: 'TASK_TIMEOUT', message: '' })).toBe('请求超时');
    expect(streamErrorTitle({ code: 'INTERNAL_ERROR', message: '' })).toBe('后端内部错误');
    expect(streamErrorTitle({ code: 'SSE_NETWORK_ERROR', message: '' })).toBe('流式连接中断');
    expect(streamErrorTitle({ code: 'NETWORK_ERROR', message: '' })).toBe('无法连接后端服务');
    expect(streamErrorTitle({ code: 'ABORTED', message: '' })).toBe('已取消接收');
    // 第一轮临时后端码不再被解释成最终范围错误。
    expect(streamErrorTitle({ code: 'VERSION_NOT_READY', message: '' })).toBe('回答生成失败');
    expect(
      streamErrorTitle({
        code: 'HISTORY_SCOPE_CONFLICT',
        message: '',
      }),
    ).toBe('回答生成失败');
  });
});

function timelineSemester(
  id: string,
  name: string,
  startDate: string | null,
  occurrenceCount = 1,
): TimelineSemester {
  return {
    semester: { id, name, start_date: startDate },
    courses: [
      {
        course: { id: `course-${id}`, name: `课程${id}` },
        documents: [
          {
            document: { id: `doc-${id}`, title: `资料${id}` },
            occurrences: Array.from({ length: occurrenceCount }, (_, index) => ({
              chunk_id: `chunk-${id}-${index}`,
              page: 1,
              section: '节',
              quote: '原文',
            })),
          },
        ],
      },
    ],
  };
}

function timelineOf(semesters: TimelineSemester[], total = 99): ConceptTimeline {
  return {
    concept: { id: 'c1', name: '概念' },
    cross_semester: semesters.length > 1,
    timeline: semesters,
    total_occurrences: total,
  };
}

describe('跨学期时间线与关系方向', () => {
  it('按真实 start_date 排序，不按学期名称字符串字典序', () => {
    const first = timelineSemester('s1', 'Z-2025届学期', '2025-09-01');
    const second = timelineSemester('s2', 'A-2024届学期', '2024-09-02');
    const third = timelineSemester('s3', 'M-2026届学期', '2026-02-23');
    const ordered = orderConceptTimeline(timelineOf([first, third, second]));
    expect(ordered.orderSource).toBe('date');
    expect(ordered.canIdentifyEarliest).toBe(true);
    expect(ordered.semesters.map((item) => item.semester.id)).toEqual(['s2', 's1', 's3']);
  });

  it('缺少日期时仅在规范学年/学期数字全部可解析时排序；否则保留原顺序且不声称最早', () => {
    const secondTerm = timelineSemester('s2', '2024-2025学年第二学期', null);
    const firstTerm = timelineSemester('s1', '2024-2025学年第一学期', null);
    const nextYear = timelineSemester('s3', '2025-2026学年第一学期', null);
    const byName = orderConceptTimeline(timelineOf([nextYear, secondTerm, firstTerm]));
    expect(byName.orderSource).toBe('name');
    expect(byName.canIdentifyEarliest).toBe(true);
    expect(byName.semesters.map((item) => item.semester.id)).toEqual(['s1', 's2', 's3']);

    const unknown = timelineSemester('sx', '短期交流', null);
    const unknownOrder = orderConceptTimeline(timelineOf([nextYear, unknown, firstTerm]));
    expect(unknownOrder.orderSource).toBe('original');
    expect(unknownOrder.canIdentifyEarliest).toBe(false);
    expect(unknownOrder.semesters.map((item) => item.semester.id)).toEqual(['s3', 'sx', 's1']);
  });

  it('时间线“后端报告总数”与当前响应实际列出的证据数分开计算', () => {
    const timeline = timelineOf(
      [
        timelineSemester('s1', '2024-2025学年第一学期', '2024-09-02', 2),
        timelineSemester('s2', '2025-2026学年第一学期', '2025-09-01', 1),
      ],
      10,
    );
    expect(timeline.total_occurrences).toBe(10);
    expect(timelineOccurrenceCount(timeline)).toBe(3);
    expect(timelineSemesterCount(timeline)).toBe(2);
  });

  it('earliest_observed 摘要只作当前资料范围的最早观察展示，兼容字符串/对象且不补造', () => {
    expect(
      formatEarliestObserved({
        semester: { id: 'sem', name: '2024-2025学年第一学期', start_date: '2024-09-02' },
        course: { name: '最优化方法' },
        document: { title: '最优化方法讲义' },
        page: 18,
      }),
    ).toBe('2024-2025学年第一学期 · 最优化方法 · 最优化方法讲义 · 第 18 页');
    expect(
      formatEarliestObserved({
        semester_name: '2024-2025学年第一学期',
        course_name: '最优化方法',
        document_title: '最优化方法讲义',
        page_no: 18,
      }),
    ).toBe('2024-2025学年第一学期 · 最优化方法 · 最优化方法讲义 · 第 18 页');
    expect(formatEarliestObserved('2024-2025学年第一学期')).toBe('2024-2025学年第一学期');
    expect(formatEarliestObserved(null)).toBeNull();
    expect(formatEarliestObserved({})).toBeNull();

    const timeline = {
      ...timelineOf([timelineSemester('s1', '2024-2025学年第一学期', '2024-09-02')]),
      earliest_observed: '2024-2025学年第一学期',
      scope_note: '当前资料库与查询范围内可确认最早，不代表客观知识起源。',
    };
    expect(timeline.earliest_observed).toBe('2024-2025学年第一学期');
    expect(timeline.scope_note).toContain('当前资料库与查询范围');
  });

  it('完整关系 ID、方向、端点和类型全部相等才接受关系详情；相似前缀不能匹配', () => {
    const edge: GraphEdgeData = {
      id: 'rel_0123456789abcdef0123456789abcdef',
      source: 'cpt_0123456789abcdef0123456789abcdef',
      target: 'cpt_fedcba9876543210fedcba9876543210',
      type: 'prerequisite_of',
      confidence: 0.85,
      has_evidence: true,
      line_style: 'solid',
    };
    const detail: RelationDetail = {
      id: edge.id,
      source: { id: edge.source, name: '前置概念' },
      target: { id: edge.target, name: '后继概念' },
      relation_type: 'prerequisite_of',
      confidence: 0.85,
      judge_method: 'llm',
      evidence: { chunk_id: 'full_chunk_id_0001', quote: '先掌握前置概念' },
    };
    expect(relationDetailMatchesEdge(detail, edge)).toBe(true);
    expect(relationDetailMatchesEdge({ ...detail, id: edge.id.slice(0, 12) }, edge)).toBe(false);
    expect(
      relationDetailMatchesEdge(
        { ...detail, target: { id: edge.target.slice(0, 16), name: '截断 ID' } },
        edge,
      ),
    ).toBe(false);
    expect(relationDetailMatchesEdge({ ...detail, relation_type: 'related_to' }, edge)).toBe(false);
    expect(relationDirection('related_to', true)).toBe('undirected');
    expect(relationDirection('prerequisite_of', true)).toBe('directed');
    expect(relationDirection('prerequisite_of', false)).toBe('invalid');
    expect(relationDirection('related_to', true, true)).toBe('invalid');
    expect(relationDirection('related_to', true, false)).toBe('undirected');
    expect(relationDirection('prerequisite_of', true, false)).toBe('invalid');
    expect(relationDirection('prerequisite_of', false, true, { quote: '证据' })).toBe('directed');
    expect(relationDirection('appears_in', false, false)).toBe('undirected');
  });

  it(' relation_id 决定关系详情请求与匹配，关系详情 directed 冲突也拒绝', () => {
    const edge: GraphEdgeData = {
      id: 'edge-element-id',
      relation_id: 'rel_full_0123456789abcdef0123456789abcdef',
      source: 'cpt_source_full_identifier',
      target: 'cpt_target_full_identifier',
      type: 'related_to',
      directed: false,
      confidence: null,
      has_evidence: true,
      line_style: 'dashed',
    };
    expect(relationLookupId(edge)).toBe(edge.relation_id);
    expect(relationLookupId({ id: 'legacy-edge-id' })).toBe('legacy-edge-id');
    const detail: RelationDetail = {
      id: 'rel_full_0123456789abcdef0123456789abcdef',
      source: { id: edge.source, name: '概念A' },
      target: { id: edge.target, name: '概念B' },
      relation_type: 'related_to',
      directed: false,
      confidence: null,
      judge_method: 'rule',
      evidence: { chunk_id: 'full_chunk_identifier_0001', quote: '真实证据' },
    };
    expect(relationDetailMatchesEdge(detail, edge)).toBe(true);
    expect(relationDetailMatchesEdge({ ...detail, id: 'edge-element-id' }, edge)).toBe(false);
    expect(
      relationDetailMatchesEdge({ ...detail, id: edge.relation_id?.slice(0, 12) ?? '' }, edge),
    ).toBe(false);
    expect(relationDetailMatchesEdge({ ...detail, directed: true }, edge)).toBe(false);
  });

  it('图谱边 directed/evidence 为权威，null confidence 保留不伪造，矛盾方向跳过并提示', () => {
    const graph: GraphResponse = {
      elements: {
        nodes: [
          { data: { id: 'A', label: 'A', type: 'concept', color: '#1890ff', size: 40 } },
          { data: { id: 'B', label: 'B', type: 'concept', color: '#1890ff', size: 40 } },
        ],
        edges: [
          {
            data: {
              id: 'related-null-confidence',
              source: 'A',
              target: 'B',
              type: 'related_to',
              directed: false,
              confidence: null,
              has_evidence: true,
              evidence: { chunk_id: 'chunk_a', quote: '真实共现证据' },
              line_style: 'dashed',
            },
          },
          {
            data: {
              id: 'prereq-null-confidence',
              source: 'A',
              target: 'B',
              type: 'prerequisite_of',
              directed: true,
              confidence: null,
              has_evidence: true,
              evidence: { chunk_id: 'chunk_b', quote: 'A 是 B 的前置' },
              line_style: 'solid',
            },
          },
          {
            data: {
              id: 'related-directed-invalid',
              source: 'A',
              target: 'B',
              type: 'related_to',
              directed: true,
              confidence: 0.7,
              line_style: 'solid',
            },
          },
          {
            data: {
              id: 'prereq-direction-invalid',
              source: 'A',
              target: 'B',
              type: 'prerequisite_of',
              directed: false,
              confidence: 0.8,
              has_evidence: true,
              line_style: 'solid',
            },
          },
        ],
      },
      meta: {
        root_type: 'overview',
        root_id: null,
        depth: 2,
        node_count: 2,
        edge_count: 4,
        truncated: false,
      },
    };
    const adapted = adaptGraphResponse(graph);
    expect(adapted.edgeIds).toEqual(['related-null-confidence', 'prereq-null-confidence']);
    expect(adapted.droppedInconsistentDirectionIds).toEqual([
      'related-directed-invalid',
      'prereq-direction-invalid',
    ]);
    expect(adapted.warnings.join(' ')).toContain('directed 字段与关系语义不一致');
    const related = adapted.elements.find((item) => item.data.id === 'related-null-confidence');
    const prerequisite = adapted.elements.find((item) => item.data.id === 'prereq-null-confidence');
    expect(related?.data.confidence).toBeNull();
    expect(related?.data.direction).toBe('undirected');
    expect(related?.classes).toContain('edge-undirected');
    expect(prerequisite?.data.confidence).toBeNull();
    expect(prerequisite?.data.direction).toBe('directed');
    expect(prerequisite?.classes).toContain('edge-directed');
  });

  it('图谱转换丢弃无证据先修与未知类型，不补造或改写关系', () => {
    const graph: GraphResponse = {
      elements: {
        nodes: [
          {
            data: {
              id: 'A',
              label: 'A',
              type: 'concept',
              color: '#1890ff',
              size: 40,
            },
          },
          {
            data: {
              id: 'B',
              label: 'B',
              type: 'concept',
              color: '#1890ff',
              size: 40,
            },
          },
        ],
        edges: [
          {
            data: {
              id: 'prereq-no-evidence',
              source: 'A',
              target: 'B',
              type: 'prerequisite_of',
              confidence: 0.8,
              has_evidence: false,
              line_style: 'solid',
            },
          },
          {
            data: {
              id: 'unknown-type',
              source: 'A',
              target: 'B',
              type: 'invented_arrow' as GraphEdgeData['type'],
              confidence: 0.8,
              line_style: 'solid',
            },
          },
          {
            data: {
              id: 'related-full',
              source: 'A',
              target: 'B',
              type: 'related_to',
              confidence: 0.7,
              has_evidence: false,
              line_style: 'dashed',
            },
          },
        ],
      },
      meta: {
        root_type: 'overview',
        root_id: null,
        depth: 2,
        node_count: 2,
        edge_count: 3,
        truncated: false,
      },
    };
    const adapted = adaptGraphResponse(graph);
    expect(adapted.edgeIds).toEqual(['related-full']);
    expect(adapted.droppedUnevidencedPrerequisiteIds).toEqual(['prereq-no-evidence']);
    expect(adapted.droppedUnknownIds).toEqual(['unknown-type']);
    expect(adapted.warnings).toEqual(
      expect.arrayContaining([
        expect.stringContaining('缺少原文证据'),
        expect.stringContaining('未知类型'),
      ]),
    );
    const edge = adapted.elements.find((item) => item.group === 'edges');
    expect(edge?.classes).toContain('edge-undirected');
    expect(edge?.classes).not.toContain('edge-directed');
  });
});
