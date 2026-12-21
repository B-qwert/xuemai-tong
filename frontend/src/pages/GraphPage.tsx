/** 知识脉络页：Cytoscape 图谱、节点/边详情、证据、概念跨学期时间线与图谱筛选。 */

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Select, Slider, Tag } from 'antd';
import {
  ArrowRight,
  BookOpen,
  CalendarRange,
  Info,
  RefreshCw,
  SlidersHorizontal,
  Waypoints,
} from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { listCourses } from '@/api/courses';
import { listDocuments } from '@/api/documents';
import { getConcept, getRelation, listConcepts } from '@/api/graph';
import { listSemesters } from '@/api/semesters';
import { ConceptTimelineDrawer } from '@/components/graph/ConceptTimelineDrawer';
import { GraphLegend } from '@/components/graph/GraphLegend';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { useGraphStore, type GraphFilters } from '@/stores/graphStore';
import type {
  Concept,
  ConceptDetail,
  GraphNodeData,
  GraphNodeType,
  RelationDetail,
  RelationType,
} from '@/types/graph';
import type { Course, DocumentListItem, Semester } from '@/types/library';
import { CATEGORY_LABEL, NODE_LABEL, RELATION_LABEL } from '@/utils/labels';
import { FILTERABLE_RELATIONS, NODE_TYPES, RELATION_META } from '@/utils/graph';

import shared from '@/styles/shared.module.css';
import styles from './GraphPage.module.css';

const GraphCanvas = lazy(async () => {
  const module = await import('@/components/graph/GraphCanvas');
  return { default: module.GraphCanvas };
});

interface RootOptions {
  semester: Semester[];
  course: Course[];
  concept: Concept[];
  document: DocumentListItem[];
}

const EMPTY_OPTIONS: RootOptions = { semester: [], course: [], concept: [], document: [] };

const JUDGE_METHOD_LABEL: Record<string, string> = {
  cooccurrence: '共现判断',
  embedding: '向量相似判断',
  llm: '大模型判断',
  rule: '规则',
  manual: '人工标注',
};

function isRootType(value: string | null): value is GraphNodeType {
  return value !== null && (NODE_TYPES as string[]).includes(value);
}

function optionId(item: Semester | Course | Concept | DocumentListItem): string {
  return item.id;
}

function optionLabel(
  type: GraphNodeType,
  item: Semester | Course | Concept | DocumentListItem,
): string {
  if (type === 'semester') return (item as Semester).name;
  if (type === 'course') {
    const course = item as Course;
    return course.semester_name ? `${course.name} · ${course.semester_name}` : course.name;
  }
  if (type === 'concept') return (item as Concept).name;
  return (item as DocumentListItem).title;
}

export function GraphPage(): React.ReactElement {
  const mode = getApiMode();
  const [searchParams] = useSearchParams();
  const {
    filters,
    data,
    loading,
    error,
    selectedNodeId,
    selectedEdgeId,
    highlightIds,
    setFilters,
    selectNode,
    selectEdge,
    setHighlightIds,
  } = useGraphStore();
  const [draft, setDraft] = useState<GraphFilters>(filters);
  const [rootOptions, setRootOptions] = useState<RootOptions>(EMPTY_OPTIONS);
  const [rootLoading, setRootLoading] = useState(true);
  const [rootError, setRootError] = useState<ApiError | null>(null);
  const [rootReloadKey, setRootReloadKey] = useState(0);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [conceptDetail, setConceptDetail] = useState<ConceptDetail | null>(null);
  const [conceptLoading, setConceptLoading] = useState(false);
  const [conceptError, setConceptError] = useState<ApiError | null>(null);
  const [relationDetail, setRelationDetail] = useState<RelationDetail | null>(null);
  const [relationLoading, setRelationLoading] = useState(false);
  const [relationError, setRelationError] = useState<ApiError | null>(null);
  const [relationReloadKey, setRelationReloadKey] = useState(0);
  const [timelineOpen, setTimelineOpen] = useState(false);
  const didInitRef = useRef(false);

  const searchParamsKey = searchParams.toString();

  // 加载可选根节点；首次成功后选择 URL 指定根（若有）或第一门有资料的课程。
  useEffect(() => {
    const controller = new AbortController();
    const loadOptions = async (): Promise<void> => {
      setRootLoading(true);
      setRootError(null);
      try {
        const [semesterPage, coursePage, conceptPage, documentPage] = await Promise.all([
          listSemesters({ page_size: 100 }, controller.signal),
          listCourses({ page_size: 100 }, controller.signal),
          listConcepts({ page_size: 100 }, controller.signal),
          listDocuments({ page_size: 100 }, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        const options: RootOptions = {
          semester: semesterPage.items,
          course: coursePage.items,
          concept: conceptPage.items,
          document: documentPage.items,
        };
        setRootOptions(options);
        const state = useGraphStore.getState();
        if (!didInitRef.current) {
          didInitRef.current = true;
          const params = new URLSearchParams(searchParamsKey);
          const urlType = params.get('root_type');
          const urlId = params.get('root_id');
          const valid = (type: GraphNodeType, id: string | null): boolean =>
            id !== null && options[type].some((item) => optionId(item) === id);
          let rootType = state.filters.rootType;
          let rootId = state.filters.rootId;
          if (isRootType(urlType) && valid(urlType, urlId)) {
            rootType = urlType;
            rootId = urlId as string;
          } else if (!valid(rootType, rootId)) {
            const preferredCourse =
              options.course.find((course) => (course.document_count ?? 0) > 0) ??
              options.course[0];
            const preferredSemester = options.semester[0];
            if (preferredCourse) {
              rootType = 'course';
              rootId = preferredCourse.id;
            } else if (preferredSemester) {
              rootType = 'semester';
              rootId = preferredSemester.id;
            } else {
              rootType = 'course';
              rootId = '';
            }
          }
          const next: GraphFilters = { ...state.filters, rootType, rootId };
          setDraft(next);
          state.setFilters(next);
          if (rootId) void state.fetchGraph(next);
          else useGraphStore.setState({ data: null, loading: false, error: null });
        } else if (!state.data && state.filters.rootId && !state.loading) {
          void state.fetchGraph();
        }
      } catch (loadError) {
        if (controller.signal.aborted || isAbortedError(loadError)) return;
        setRootError(toApiError(loadError));
      } finally {
        if (!controller.signal.aborted) setRootLoading(false);
      }
    };
    void loadOptions();
    return () => controller.abort();
  }, [rootReloadKey, searchParamsKey]);

  useEffect(() => {
    const highlightQuery = searchParams.get('highlight');
    if (highlightQuery) {
      setHighlightIds(
        highlightQuery
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean),
      );
    }
  }, [searchParamsKey, searchParams, setHighlightIds]);

  const selectedNode = useMemo(
    () => data?.elements.nodes.find((item) => item.data.id === selectedNodeId)?.data ?? null,
    [data, selectedNodeId],
  );
  const selectedEdge = useMemo(
    () => data?.elements.edges.find((item) => item.data.id === selectedEdgeId)?.data ?? null,
    [data, selectedEdgeId],
  );

  // 概念节点：并行按契约加载独立概念详情（用于别名、学期与相关概念入口）。
  useEffect(() => {
    setConceptDetail(null);
    setConceptError(null);
    if (selectedNode?.type !== 'concept') {
      setConceptLoading(false);
      return;
    }
    const controller = new AbortController();
    setConceptLoading(true);
    const load = async (): Promise<void> => {
      try {
        const detail = await getConcept(selectedNode.id, controller.signal);
        if (!controller.signal.aborted) setConceptDetail(detail);
      } catch (loadError) {
        if (controller.signal.aborted || isAbortedError(loadError)) return;
        setConceptError(toApiError(loadError));
      } finally {
        if (!controller.signal.aborted) setConceptLoading(false);
      }
    };
    void load();
    return () => controller.abort();
  }, [selectedNode?.id, selectedNode?.type]);

  // 关系详情（含后端证据）；失败时保留图谱边字段，不推断证据。
  useEffect(() => {
    setRelationDetail(null);
    setRelationError(null);
    if (!selectedEdgeId) {
      setRelationLoading(false);
      return;
    }
    const controller = new AbortController();
    setRelationLoading(true);
    const load = async (): Promise<void> => {
      try {
        const detail = await getRelation(selectedEdgeId, controller.signal);
        if (!controller.signal.aborted) setRelationDetail(detail);
      } catch (loadError) {
        if (controller.signal.aborted || isAbortedError(loadError)) return;
        setRelationError(toApiError(loadError));
      } finally {
        if (!controller.signal.aborted) setRelationLoading(false);
      }
    };
    void load();
    return () => controller.abort();
  }, [selectedEdgeId, relationReloadKey]);

  const rootSelectOptions = useMemo(
    () =>
      rootOptions[draft.rootType].map((item) => ({
        value: optionId(item),
        label: optionLabel(draft.rootType, item),
      })),
    [rootOptions, draft.rootType],
  );

  const currentRootLabel = useMemo(() => {
    if (!data) return null;
    const metaType = data.meta.root_type;
    if (metaType === 'overview') return '全局概览（预留，尚未接入）';
    const item = rootOptions[metaType]?.find((entry) => optionId(entry) === data.meta.root_id);
    return item ? optionLabel(metaType, item) : data.meta.root_id;
  }, [data, rootOptions]);

  const matchedHighlights = useMemo(() => {
    if (!data) return [];
    const ids = new Set(data.elements.nodes.map((item) => item.data.id));
    return highlightIds.filter((id) => ids.has(id));
  }, [data, highlightIds]);

  const handleApply = (): void => {
    if (!draft.rootId) {
      setApplyError('请选择要查询的根节点。');
      return;
    }
    if (draft.relationTypes.length === 0) {
      setApplyError('请至少选择一种非结构关系类型；当前表单不发送歧义的空关系筛选。');
      return;
    }
    setApplyError(null);
    setFilters(draft);
    void useGraphStore.getState().fetchGraph(draft);
  };

  const handleNodeSelect = (id: string): void => {
    setTimelineOpen(false);
    selectNode(id);
  };

  const handleEdgeSelect = (id: string): void => {
    setTimelineOpen(false);
    selectEdge(id);
  };

  const handleRootTypeChange = (type: GraphNodeType): void => {
    const first = rootOptions[type][0];
    setDraft((current) => ({ ...current, rootType: type, rootId: first ? optionId(first) : '' }));
  };

  const getNodeLibraryLink = (node: GraphNodeData): { to: string; label: string } | null => {
    if (node.type === 'document') {
      return { to: `/library/documents/${encodeURIComponent(node.id)}`, label: '查看资料详情' };
    }
    if (node.type === 'course') {
      const params = new URLSearchParams();
      if (node.semester_id) params.set('semester_id', node.semester_id);
      params.set('course_id', node.id);
      return { to: `/library?${params.toString()}`, label: '在资料管理中查看本课程' };
    }
    if (node.type === 'semester') {
      return {
        to: `/library?semester_id=${encodeURIComponent(node.id)}`,
        label: '在资料管理中查看本学期',
      };
    }
    return null;
  };

  const nodeLibraryLink = selectedNode ? getNodeLibraryLink(selectedNode) : null;

  const renderNoSelection = (): React.ReactElement => (
    <div className={styles.detailEmpty}>
      <div className={styles.detailEmptyIcon} aria-hidden="true">
        <Waypoints size={22} />
      </div>
      <strong>选择节点或关系查看详情</strong>
      <p>
        点击画布里的节点查看类型、学期跨度与关联资料；点击边查看方向、证据与后端判定信息。
        下方也提供文字版节点与关系列表，便于键盘操作。
      </p>
      {data && (
        <dl className={styles.detailStats}>
          <div>
            <dt>节点</dt>
            <dd>{data.meta.node_count}</dd>
          </div>
          <div>
            <dt>关系</dt>
            <dd>{data.meta.edge_count}</dd>
          </div>
          <div>
            <dt>深度</dt>
            <dd>{data.meta.depth}</dd>
          </div>
        </dl>
      )}
    </div>
  );

  const renderNodeDetail = (): React.ReactElement | null => {
    if (!selectedNode) return null;
    return (
      <div className={styles.detailBody}>
        <div className={styles.detailTypeRow}>
          <Tag color={selectedNode.type === 'concept' ? 'blue' : 'default'}>
            {NODE_LABEL[selectedNode.type]}
          </Tag>
          <h2>{selectedNode.label}</h2>
        </div>
        <dl className={styles.factList}>
          {selectedNode.type === 'concept' && (
            <div>
              <dt>概念类别</dt>
              <dd>{selectedNode.category ? CATEGORY_LABEL[selectedNode.category] : '未提供'}</dd>
            </div>
          )}
          {selectedNode.semester_name && (
            <div>
              <dt>所属学期</dt>
              <dd>{selectedNode.semester_name}</dd>
            </div>
          )}
          {typeof selectedNode.semester_span === 'number' && (
            <div>
              <dt>跨学期出现</dt>
              <dd>{selectedNode.semester_span} 个学期</dd>
            </div>
          )}
          {typeof selectedNode.document_count === 'number' && (
            <div>
              <dt>关联资料数</dt>
              <dd>{selectedNode.document_count}</dd>
            </div>
          )}
          {typeof selectedNode.importance === 'number' && (
            <div>
              <dt>重要度（后端值）</dt>
              <dd>{selectedNode.importance.toFixed(2)}</dd>
            </div>
          )}
          <div>
            <dt>节点 ID</dt>
            <dd className={styles.monoId}>{selectedNode.id}</dd>
          </div>
        </dl>

        {selectedNode.type === 'concept' && (
          <div className={styles.conceptBox}>
            {conceptLoading && <LoadingState label="正在加载概念详情" rows={3} />}
            {!conceptLoading && conceptError && conceptError.status === 404 && (
              <p className={styles.inlineNote}>
                当前后端样例未返回该概念的独立详情；以上信息直接来自图谱节点字段，未补造描述。
              </p>
            )}
            {!conceptLoading && conceptError && conceptError.status !== 404 && (
              <ErrorState error={conceptError} title="概念详情加载失败" compact />
            )}
            {!conceptLoading && conceptDetail && (
              <>
                {conceptDetail.description && (
                  <p className={styles.conceptDescription}>{conceptDetail.description}</p>
                )}
                {conceptDetail.aliases && conceptDetail.aliases.length > 0 && (
                  <p className={styles.aliasLine}>
                    <span>别名：</span>
                    {conceptDetail.aliases.map((alias) => (
                      <Tag key={alias}>{alias}</Tag>
                    ))}
                  </p>
                )}
                {conceptDetail.semesters && conceptDetail.semesters.length > 0 && (
                  <div className={styles.relatedBlock}>
                    <h3>出现学期</h3>
                    <ul className={styles.tagList}>
                      {conceptDetail.semesters.map((semester) => (
                        <li key={semester.id}>{semester.name}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {conceptDetail.related_concepts && conceptDetail.related_concepts.length > 0 && (
                  <div className={styles.relatedBlock}>
                    <h3>相关概念</h3>
                    <ul className={styles.relatedList}>
                      {conceptDetail.related_concepts.map((related) => (
                        <li
                          key={`${related.id}-${related.relation_type}-${related.direction ?? 'out'}`}
                        >
                          <span>{related.name}</span>
                          <small>
                            {related.direction === 'in' ? '指向本概念：' : '由本概念指向：'}
                            {RELATION_LABEL[related.relation_type] ?? related.relation_type}
                            {typeof related.confidence === 'number'
                              ? ` · 数值 ${related.confidence.toFixed(2)}`
                              : ''}
                          </small>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}
            <Button
              type="primary"
              icon={<CalendarRange size={15} aria-hidden="true" />}
              onClick={() => setTimelineOpen(true)}
              block
            >
              查看跨学期时间线（含关联资料）
            </Button>
          </div>
        )}

        {nodeLibraryLink && (
          <Link to={nodeLibraryLink.to} className={styles.detailLink}>
            <span>{nodeLibraryLink.label}</span>
            <ArrowRight size={14} aria-hidden="true" />
          </Link>
        )}
      </div>
    );
  };

  const renderEdgeDetail = (): React.ReactElement | null => {
    if (!selectedEdge) return null;
    const meta = RELATION_META[selectedEdge.type];
    const sourceNode = data?.elements.nodes.find(
      (item) => item.data.id === selectedEdge.source,
    )?.data;
    const targetNode = data?.elements.nodes.find(
      (item) => item.data.id === selectedEdge.target,
    )?.data;
    const isPrerequisite = selectedEdge.type === 'prerequisite_of';
    const isRelated = selectedEdge.type === 'related_to';
    return (
      <div className={styles.detailBody}>
        <div className={styles.detailTypeRow}>
          <Tag color={isPrerequisite ? 'orange' : isRelated ? 'blue' : 'default'}>{meta.label}</Tag>
          <h2>{selectedEdge.label || meta.label}</h2>
        </div>
        <div className={styles.edgePath} aria-label="关系方向">
          <span>{sourceNode?.label ?? selectedEdge.source}</span>
          <strong aria-hidden="true">{meta.directed ? '→' : '—'}</strong>
          <span>{targetNode?.label ?? selectedEdge.target}</span>
          <span className="xm-sr-only">
            {meta.directed ? '（有向关系，由左侧指向右侧）' : '（无向关系）'}
          </span>
        </div>
        <Alert
          type={isPrerequisite ? 'info' : 'warning'}
          showIcon
          message={
            isPrerequisite
              ? '有方向的先修关系'
              : isRelated
                ? '普通相关关系（无向）'
                : '按后端返回的关系类型展示'
          }
          description={meta.description}
        />
        <dl className={styles.factList}>
          <div>
            <dt>关系类型</dt>
            <dd>
              {meta.label} <code>{selectedEdge.type}</code>
            </dd>
          </div>
          <div>
            <dt>方向</dt>
            <dd>{meta.directed ? '有向（箭头由起点指向终点）' : '无向（不画箭头，不表示先修）'}</dd>
          </div>
          <div>
            <dt>关系置信度</dt>
            <dd>
              {typeof selectedEdge.confidence === 'number'
                ? `${selectedEdge.confidence.toFixed(2)}（后端数值）`
                : '未提供'}
            </dd>
          </div>
          <div>
            <dt>判定方式</dt>
            <dd>
              {selectedEdge.judge_method
                ? `${JUDGE_METHOD_LABEL[selectedEdge.judge_method] ?? selectedEdge.judge_method}（${selectedEdge.judge_method}）`
                : '未提供'}
            </dd>
          </div>
          <div>
            <dt>是否有原文证据</dt>
            <dd>{selectedEdge.has_evidence ? '有证据' : '无绑定证据'}</dd>
          </div>
          <div>
            <dt>跨学期 / 跨课程</dt>
            <dd>
              {selectedEdge.cross_semester ? '跨学期' : '非跨学期'} ·{' '}
              {selectedEdge.cross_course ? '跨课程' : '非跨课程'}
            </dd>
          </div>
          <div>
            <dt>线型</dt>
            <dd>{isPrerequisite ? 'solid（先修关系强制橙色粗实线）' : selectedEdge.line_style}</dd>
          </div>
          <div>
            <dt>关系 ID</dt>
            <dd className={styles.monoId}>{selectedEdge.id}</dd>
          </div>
        </dl>

        <div className={styles.evidenceBox}>
          <h3>证据详情</h3>
          {relationLoading && <LoadingState label="正在加载关系证据" rows={3} />}
          {!relationLoading && relationError && relationError.status === 404 && (
            <p className={styles.inlineNote}>
              当前后端样例未提供该关系的证据详情。这里只展示图谱边返回的字段，不推断或生成证据原文。
            </p>
          )}
          {!relationLoading && relationError && relationError.status !== 404 && (
            <ErrorState
              error={relationError}
              title="关系证据加载失败"
              compact
              onRetry={() => setRelationReloadKey((value) => value + 1)}
            />
          )}
          {!relationLoading && relationDetail && (
            <>
              <p className={styles.evidenceMeta}>
                {relationDetail.source.name}{' '}
                {RELATION_META[relationDetail.relation_type].directed ? '→' : '—'}{' '}
                {relationDetail.target.name} · 判定方式：
                {JUDGE_METHOD_LABEL[relationDetail.judge_method] ?? relationDetail.judge_method}
              </p>
              {relationDetail.evidence ? (
                <>
                  <blockquote className={styles.evidenceQuote}>
                    {relationDetail.evidence.quote}
                  </blockquote>
                  <p className={styles.evidenceSource}>
                    {relationDetail.evidence.document?.title || '资料标题未提供'}
                    {relationDetail.evidence.page != null
                      ? ` · 第 ${relationDetail.evidence.page} 页`
                      : ' · 页码未提供'}
                    {relationDetail.evidence.semester?.name
                      ? ` · ${relationDetail.evidence.semester.name}`
                      : ''}
                    {relationDetail.evidence.course?.name
                      ? ` · ${relationDetail.evidence.course.name}`
                      : ''}
                  </p>
                  {relationDetail.evidence.document?.id && (
                    <Link
                      to={`/library/documents/${relationDetail.evidence.document.id}`}
                      className={styles.detailLink}
                    >
                      <span>查看证据所在资料</span>
                      <ArrowRight size={14} aria-hidden="true" />
                    </Link>
                  )}
                </>
              ) : (
                <p className={styles.inlineNote}>
                  后端关系详情没有绑定原文证据。该关系不展示为有证据的先修关系。
                </p>
              )}
            </>
          )}
        </div>
      </div>
    );
  };

  const detailContent = selectedEdge
    ? renderEdgeDetail()
    : selectedNode
      ? renderNodeDetail()
      : renderNoSelection();

  return (
    <div className={shared.page}>
      <header className={shared.pageHeader}>
        <div className={shared.pageHeaderText}>
          <p className={shared.eyebrow}>跨学期知识脉络</p>
          <h1 className={shared.pageTitle}>知识脉络</h1>
          <p className={shared.pageSubtitle}>
            沿课程、资料与知识概念追溯知识的来路。图谱数据只来自后端接口；相关不等于先修，先修必须有原文证据。
          </p>
        </div>
        <div className={shared.headerActions}>
          <Button
            icon={<RefreshCw size={15} aria-hidden="true" />}
            loading={loading}
            onClick={() => void useGraphStore.getState().fetchGraph()}
          >
            刷新图谱
          </Button>
        </div>
      </header>

      <div className={styles.layout}>
        <aside className={`${shared.surface} ${styles.controlPanel}`} aria-label="图谱筛选">
          <div className={styles.panelHeading}>
            <SlidersHorizontal size={16} aria-hidden="true" />
            <h2>图谱筛选</h2>
          </div>

          {rootError && (
            <Alert
              className={styles.controlAlert}
              type="error"
              showIcon
              message="根节点选项加载失败"
              description={`${rootError.code} · ${rootError.message}`}
              action={
                <Button size="small" onClick={() => setRootReloadKey((value) => value + 1)}>
                  重试
                </Button>
              }
            />
          )}

          <div className={styles.field}>
            <label htmlFor="graph-root-type">根节点类型</label>
            <Select<GraphNodeType>
              id="graph-root-type"
              aria-label="根节点类型"
              value={draft.rootType}
              onChange={handleRootTypeChange}
              options={NODE_TYPES.map((type) => ({ value: type, label: NODE_LABEL[type] }))}
              style={{ width: '100%' }}
            />
          </div>

          <div className={styles.field}>
            <label htmlFor="graph-root-id">根节点</label>
            <Select<string>
              id="graph-root-id"
              aria-label="根节点"
              showSearch
              optionFilterProp="label"
              value={draft.rootId || undefined}
              placeholder={rootLoading ? '正在加载根节点…' : '选择要展开的节点'}
              loading={rootLoading}
              onChange={(value) => setDraft((current) => ({ ...current, rootId: value }))}
              options={rootSelectOptions}
              notFoundContent="没有可选根节点"
              style={{ width: '100%' }}
            />
            <span className={styles.fieldHint}>
              OpenAPI 要求 root_type + root_id；不会发送无参概览请求。
            </span>
          </div>

          <div className={styles.field}>
            <div className={styles.fieldLabelRow}>
              <label htmlFor="graph-depth">展开深度</label>
              <output htmlFor="graph-depth">{draft.depth} 层</output>
            </div>
            <Slider
              id="graph-depth"
              aria-label="展开深度"
              min={1}
              max={3}
              step={1}
              value={draft.depth}
              onChange={(value) => setDraft((current) => ({ ...current, depth: value }))}
              marks={{ 1: '1', 2: '2', 3: '3' }}
            />
          </div>

          <div className={styles.field}>
            <div className={styles.fieldLabelRow}>
              <label htmlFor="graph-confidence">关系置信度下限</label>
              <output htmlFor="graph-confidence">{draft.minConfidence.toFixed(2)}</output>
            </div>
            <Slider
              id="graph-confidence"
              aria-label="关系置信度下限"
              min={0}
              max={1}
              step={0.05}
              value={draft.minConfidence}
              onChange={(value) => setDraft((current) => ({ ...current, minConfidence: value }))}
            />
            <span className={styles.fieldHint}>
              由后端按 min_confidence 筛选；这不是答案正确率。
            </span>
          </div>

          <fieldset className={styles.fieldset}>
            <legend>显示哪些关系</legend>
            <Checkbox.Group
              className={styles.checkboxGroup}
              value={draft.relationTypes}
              onChange={(values) =>
                setDraft((current) => ({
                  ...current,
                  relationTypes: values as RelationType[],
                }))
              }
            >
              {FILTERABLE_RELATIONS.map((type) => (
                <Checkbox key={type} value={type}>
                  {RELATION_META[type].label.replace('（无向）', '').replace('（有向）', '')}
                </Checkbox>
              ))}
            </Checkbox.Group>
            <Checkbox
              checked={draft.includeStructural}
              onChange={(event) =>
                setDraft((current) => ({ ...current, includeStructural: event.target.checked }))
              }
            >
              包含结构边（归属 / 出现于）
            </Checkbox>
          </fieldset>

          {applyError && (
            <Alert className={styles.controlAlert} type="warning" showIcon message={applyError} />
          )}
          <Button
            type="primary"
            block
            icon={<Waypoints size={15} aria-hidden="true" />}
            onClick={handleApply}
            loading={loading}
            disabled={rootLoading}
          >
            应用筛选
          </Button>
        </aside>

        <section
          className={`${shared.surface} ${styles.canvasPanel}`}
          aria-labelledby="graph-canvas-heading"
        >
          <div className={styles.canvasHead}>
            <div>
              <h2 id="graph-canvas-heading" className={shared.sectionTitle}>
                知识脉络图谱
              </h2>
              <p className={shared.sectionHint}>
                {data
                  ? `${data.meta.node_count} 个节点 · ${data.meta.edge_count} 条关系 · 根：${currentRootLabel ?? data.meta.root_id}`
                  : '等待选择根节点'}
              </p>
            </div>
            {loading && (
              <span className={styles.loadingText} role="status">
                正在加载图谱…
              </span>
            )}
          </div>

          {mode === 'mock' && (
            <div className={styles.mockGraphNote} role="note">
              <Info size={15} aria-hidden="true" />
              <span>
                Mock
                样例图谱包含阶段五预置的合成关系，只用于可视化与交互演示；它不是真实资料抽取结果，也不是真实知识图谱。
              </span>
            </div>
          )}

          {error && data && (
            <Alert
              className={styles.canvasAlert}
              type="error"
              showIcon
              message="图谱刷新失败，画布保留上一次成功数据"
              description={`${error.code} · ${error.message}`}
              action={
                <Button size="small" onClick={() => void useGraphStore.getState().fetchGraph()}>
                  重试
                </Button>
              }
            />
          )}

          {data?.meta.truncated && (
            <Alert
              className={styles.canvasAlert}
              type="warning"
              showIcon
              message={`当前范围已裁剪为 ${data.meta.node_count} 个节点、${data.meta.edge_count} 条关系`}
              description="请缩小根节点范围、提高关系置信度下限，或减少关系类型后重试。"
            />
          )}

          {highlightIds.length > 0 && (
            <div className={styles.highlightNote} role="status">
              后端要求高亮 {highlightIds.length} 个节点标识，其中 {matchedHighlights.length}{' '}
              个在当前图谱范围内精确匹配
              {matchedHighlights.length < highlightIds.length
                ? '；未匹配的标识不会匹配到相似节点或伪造节点。'
                : '。'}
            </div>
          )}

          <div className={styles.canvasHost}>
            {rootLoading && !data && !error ? (
              <div className={styles.canvasState}>
                <LoadingState label="正在加载图谱根节点选项" rows={5} />
              </div>
            ) : error && !data ? (
              <div className={styles.canvasState}>
                <ErrorState
                  error={error}
                  title="图谱加载失败"
                  onRetry={() => void useGraphStore.getState().fetchGraph()}
                />
              </div>
            ) : !data ? (
              <div className={styles.canvasState}>
                <EmptyState
                  title="暂无可查询的图谱根节点"
                  description={
                    rootOptions.course.length === 0 && rootOptions.semester.length === 0
                      ? '请先在资料管理中创建学期、课程并上传资料，再回到这里浏览知识脉络。'
                      : '请选择根节点类型与根节点，然后点击“应用筛选”。'
                  }
                  action={
                    <Link to="/library" className={styles.emptyLink}>
                      去资料管理 <ArrowRight size={13} aria-hidden="true" />
                    </Link>
                  }
                  compact
                />
              </div>
            ) : data.elements.nodes.length === 0 ? (
              <div className={styles.canvasState}>
                <EmptyState
                  title="该范围暂无知识脉络"
                  description={
                    mode === 'mock'
                      ? '仓库 Mock 样例只包含一门课程（机器学习）的示例图谱。可以切换根节点为“机器学习”查看可视化；其他根节点在 Mock 中为空。'
                      : '可尝试更换根节点、降低关系置信度下限，或先上传并解析资料。'
                  }
                  compact
                />
              </div>
            ) : (
              <Suspense
                fallback={
                  <div className={styles.canvasState}>
                    <LoadingState label="正在渲染知识脉络图谱" rows={5} />
                  </div>
                }
              >
                <GraphCanvas
                  graph={data}
                  selectedNodeId={selectedNodeId}
                  selectedEdgeId={selectedEdgeId}
                  highlightIds={matchedHighlights}
                  ariaLabel="知识脉络图谱"
                  onNodeSelect={handleNodeSelect}
                  onEdgeSelect={handleEdgeSelect}
                  onBackgroundTap={() => selectNode(null)}
                />
              </Suspense>
            )}
          </div>

          {data && data.elements.nodes.length > 0 && (
            <details className={styles.textGraph}>
              <summary>
                文字版图谱：{data.elements.nodes.length} 个节点，{data.elements.edges.length}{' '}
                条关系（可键盘选择）
              </summary>
              <div className={styles.textGraphBody}>
                <div>
                  <h3>节点</h3>
                  <div className={styles.textButtonList}>
                    {data.elements.nodes.map((item) => {
                      const node = item.data;
                      return (
                        <button
                          key={node.id}
                          type="button"
                          className={`${styles.textGraphButton} ${selectedNodeId === node.id ? styles.textGraphActive : ''}`}
                          aria-pressed={selectedNodeId === node.id}
                          onClick={() => handleNodeSelect(node.id)}
                        >
                          <span>{node.label}</span>
                          <small>{NODE_LABEL[node.type]}</small>
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <h3>关系</h3>
                  <div className={styles.textButtonList}>
                    {data.elements.edges.map((item) => {
                      const edge = item.data;
                      const source = data.elements.nodes.find(
                        (node) => node.data.id === edge.source,
                      )?.data.label;
                      const target = data.elements.nodes.find(
                        (node) => node.data.id === edge.target,
                      )?.data.label;
                      const meta = RELATION_META[edge.type];
                      const directed =
                        meta.directed &&
                        edge.type !== 'appears_in' &&
                        !edge.type.startsWith('belongs_to_');
                      return (
                        <button
                          key={edge.id}
                          type="button"
                          className={`${styles.textGraphButton} ${selectedEdgeId === edge.id ? styles.textGraphActive : ''}`}
                          aria-pressed={selectedEdgeId === edge.id}
                          onClick={() => handleEdgeSelect(edge.id)}
                        >
                          <span>
                            {source ?? edge.source} {directed ? '→' : '—'} {target ?? edge.target}
                          </span>
                          <small>{meta.label}</small>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            </details>
          )}

          <div className={styles.legendBox}>
            <h3>图例</h3>
            <GraphLegend />
          </div>
        </section>

        <aside className={`${shared.surface} ${styles.detailPanel}`} aria-label="节点与关系详情">
          <div className={styles.panelHeading}>
            <BookOpen size={16} aria-hidden="true" />
            <h2>图谱详情</h2>
          </div>
          {detailContent}
        </aside>
      </div>

      <ConceptTimelineDrawer
        open={timelineOpen}
        conceptId={selectedNode?.type === 'concept' ? selectedNode.id : null}
        conceptName={selectedNode?.type === 'concept' ? selectedNode.label : undefined}
        onClose={() => setTimelineOpen(false)}
      />
    </div>
  );
}
