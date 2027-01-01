/** 知识脉络页：Cytoscape 图谱、节点/边详情、证据、概念跨学期时间线与图谱筛选。 */

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Input, Select, Slider, Tag } from 'antd';
import {
  ArrowRight,
  BookOpen,
  CalendarRange,
  Info,
  Search,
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
import { PrerequisiteForm } from '@/components/graph/PrerequisiteForm';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { useGraphStore, type GraphFilters } from '@/stores/graphStore';
import type {
  Concept,
  ConceptDetail,
  GraphNodeData,
  GraphNodeType,
  GraphRootType,
  RelationDetail,
  RelationType,
} from '@/types/graph';
import type { Course, DocumentListItem, Semester } from '@/types/library';
import { CATEGORY_LABEL, NODE_LABEL, RELATION_LABEL } from '@/utils/labels';
import {
  FILTERABLE_RELATIONS,
  NODE_TYPES,
  RELATION_META,
  relationDetailMatchesEdge,
  relationDirection,
  relationLookupId,
} from '@/utils/graph';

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
  const [relationDetailEdgeId, setRelationDetailEdgeId] = useState<string | null>(null);
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [conceptQuery, setConceptQuery] = useState('');
  const didInitRef = useRef(false);

  const searchParamsKey = searchParams.toString();

  // 筛选项独立加载；全局概览不依赖任何根节点选项，失败时也不回退选第一门课程。
  useEffect(() => {
    const controller = new AbortController();
    const loadOptions = async (): Promise<void> => {
      setRootLoading(true);
      setRootError(null);
      try {
        const [semesterResult, courseResult, conceptResult, documentResult] =
          await Promise.allSettled([
            listSemesters({ page_size: 100 }, controller.signal),
            listCourses({ page_size: 100 }, controller.signal),
            listConcepts({ page_size: 100 }, controller.signal),
            listDocuments({ page_size: 100 }, controller.signal),
          ]);
        if (controller.signal.aborted) return;
        const options: RootOptions = {
          semester: semesterResult.status === 'fulfilled' ? semesterResult.value.items : [],
          course: courseResult.status === 'fulfilled' ? courseResult.value.items : [],
          concept: conceptResult.status === 'fulfilled' ? conceptResult.value.items : [],
          document: documentResult.status === 'fulfilled' ? documentResult.value.items : [],
        };
        setRootOptions(options);
        const failures = [semesterResult, courseResult, conceptResult, documentResult]
          .map((result, index) =>
            result.status === 'rejected' ? ['学期', '课程', '概念', '资料'][index] : null,
          )
          .filter((name): name is string => name !== null);
        if (failures.length > 0) {
          setRootError({
            code: 'SCOPE_OPTIONS_UNAVAILABLE',
            message: `${failures.join('、')}筛选项未能加载；左侧仍会尝试请求全局概览，可稍后重试筛选项。`,
          });
        }
        setRootLoading(false);
        const state = useGraphStore.getState();
        if (!didInitRef.current) {
          didInitRef.current = true;
          const params = new URLSearchParams(searchParamsKey);
          const urlType = params.get('root_type');
          const urlId = params.get('root_id');
          let next: GraphFilters = { ...state.filters };
          if (urlType === 'overview') {
            next = { ...next, rootType: 'overview', rootId: null };
          } else if (isRootType(urlType) && urlId) {
            next = { ...next, rootType: urlType, rootId: urlId };
          } else if (urlType) {
            setApplyError(
              '链接指定的图谱范围缺少完整根节点 ID，已显示全局概览，未用其他节点替代。',
            );
            next = { ...next, rootType: 'overview', rootId: null };
          } else if (next.rootType !== 'overview' && !next.rootId) {
            next = { ...next, rootType: 'overview', rootId: null };
          }
          setDraft(next);
          state.setFilters(next);
          void state.fetchGraph(next);
        } else if (!state.data && !state.loading) {
          void state.fetchGraph();
        }
      } catch (loadError) {
        if (controller.signal.aborted || isAbortedError(loadError)) return;
        setRootError(toApiError(loadError));
        setRootLoading(false);
        const state = useGraphStore.getState();
        if (!didInitRef.current) {
          didInitRef.current = true;
          setDraft(state.filters);
          void state.fetchGraph(state.filters);
        }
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
    } else setHighlightIds([]);
  }, [searchParamsKey, searchParams, setHighlightIds]);

  const selectedNode = useMemo(
    () => data?.elements.nodes.find((item) => item.data.id === selectedNodeId)?.data ?? null,
    [data, selectedNodeId],
  );
  const selectedEdge = useMemo(
    () => data?.elements.edges.find((item) => item.data.id === selectedEdgeId)?.data ?? null,
    [data, selectedEdgeId],
  );
  const selectedRelationId = selectedEdge ? relationLookupId(selectedEdge) : null;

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
    setRelationDetailEdgeId(null);
    setRelationError(null);
    if (!selectedEdgeId || !selectedRelationId) {
      setRelationLoading(false);
      return;
    }
    const controller = new AbortController();
    setRelationLoading(true);
    const load = async (): Promise<void> => {
      try {
        const detail = await getRelation(selectedRelationId, controller.signal);
        if (!controller.signal.aborted) {
          setRelationDetail(detail);
          setRelationDetailEdgeId(selectedEdgeId);
        }
      } catch (loadError) {
        if (controller.signal.aborted || isAbortedError(loadError)) return;
        setRelationError(toApiError(loadError));
      } finally {
        if (!controller.signal.aborted) setRelationLoading(false);
      }
    };
    void load();
    return () => controller.abort();
  }, [selectedEdgeId, selectedRelationId, relationReloadKey]);

  const rootSelectOptions = useMemo(() => {
    const draftType = draft.rootType;
    if (draftType === 'overview') return [];
    return rootOptions[draftType].map((item) => ({
      value: optionId(item),
      label: optionLabel(draftType, item),
    }));
  }, [rootOptions, draft.rootType]);

  const currentRootLabel = useMemo(() => {
    if (!data) return null;
    const metaType = data.meta.root_type;
    if (metaType === 'overview') return '全局概览';
    const item = rootOptions[metaType]?.find((entry) => optionId(entry) === data.meta.root_id);
    return item ? optionLabel(metaType, item) : (data.meta.root_id ?? '未提供根节点');
  }, [data, rootOptions]);

  const matchedHighlights = useMemo(() => {
    if (!data) return [];
    const ids = new Set(data.elements.nodes.map((item) => item.data.id));
    return highlightIds.filter((id) => ids.has(id));
  }, [data, highlightIds]);

  const matchedConcepts = useMemo(() => {
    const keyword = conceptQuery.trim().toLowerCase();
    if (!keyword || !data) return [];
    return data.elements.nodes
      .filter(
        (item) => item.data.type === 'concept' && item.data.label.toLowerCase().includes(keyword),
      )
      .slice(0, 8);
  }, [conceptQuery, data]);

  const relationForSelectedRequest = useMemo(
    () => (relationDetail && relationDetailEdgeId === selectedEdgeId ? relationDetail : null),
    [relationDetail, relationDetailEdgeId, selectedEdgeId],
  );
  const relationMatchesEdge = useMemo(
    () =>
      Boolean(
        relationForSelectedRequest &&
        selectedEdge &&
        relationDetailMatchesEdge(relationForSelectedRequest, selectedEdge),
      ),
    [relationForSelectedRequest, selectedEdge],
  );

  const handleApply = (): void => {
    if (draft.rootType !== 'overview' && !draft.rootId) {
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

  const handlePrerequisiteChanged = (): void => {
    setRootReloadKey((value) => value + 1);
    setRelationReloadKey((value) => value + 1);
    void useGraphStore.getState().fetchGraph();
  };

  const handleNodeSelect = (id: string): void => {
    setTimelineOpen(false);
    selectNode(id);
  };

  const handleEdgeSelect = (id: string): void => {
    setTimelineOpen(false);
    selectEdge(id);
  };

  const handleRootTypeChange = (type: GraphRootType): void => {
    setApplyError(null);
    setDraft((current) => ({
      ...current,
      rootType: type,
      rootId:
        type === 'overview'
          ? null
          : current.rootId && rootOptions[type].some((item) => optionId(item) === current.rootId)
            ? current.rootId
            : null,
    }));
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
      <strong>点一下图中的知识点</strong>
      <p>
        点击任意条目，可以查看它在哪些学期出现、关联了哪些资料。点击两个条目之间的连线，可以查看它们为什么相关，以及对应的原文依据。
      </p>
      {data && (
        <dl className={styles.detailStats}>
          <div>
            <dt>条目</dt>
            <dd>{data.meta.node_count}</dd>
          </div>
          <div>
            <dt>关联</dt>
            <dd>{data.meta.edge_count}</dd>
          </div>
          <div>
            <dt>展开层数</dt>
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
              <dt>类别</dt>
              <dd>{selectedNode.category ? CATEGORY_LABEL[selectedNode.category] : '未分类'}</dd>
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
        </dl>

        {selectedNode.type === 'concept' && (
          <div className={styles.conceptBox}>
            {conceptLoading && <LoadingState label="正在加载概念详情" rows={3} />}
            {!conceptLoading && conceptError && conceptError.status === 404 && (
              <p className={styles.inlineNote}>暂时没有更多关于这个知识点的说明。</p>
            )}
            {!conceptLoading && conceptError && conceptError.status !== 404 && (
              <ErrorState error={conceptError} title="知识点详情加载失败" compact />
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
                            {related.relation_type === 'related_to'
                              ? '相关：'
                              : related.direction === 'in'
                                ? '与本知识点相关：'
                                : related.direction === 'out'
                                  ? '指向其他知识点：'
                                  : '关联：'}
                            {RELATION_LABEL[related.relation_type] ?? related.relation_type}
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
              查看跨学期时间线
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
    const meta = RELATION_META[selectedEdge.type] ?? {
      label: '其他关联',
      color: '#8c8c8c',
      directed: false,
      description: '这是一种暂未归类的关联。',
    };
    const sourceNode = data?.elements.nodes.find(
      (item) => item.data.id === selectedEdge.source,
    )?.data;
    const targetNode = data?.elements.nodes.find(
      (item) => item.data.id === selectedEdge.target,
    )?.data;
    const isPrerequisite = selectedEdge.type === 'prerequisite_of';
    const isRelated = selectedEdge.type === 'related_to';
    const edgeDirection = relationDirection(
      selectedEdge.type,
      selectedEdge.has_evidence,
      selectedEdge.directed,
      selectedEdge.evidence,
    );
    const isDirected = edgeDirection === 'directed';
    const isDirectionInvalid = edgeDirection === 'invalid';
    const relationValidForEdge = relationMatchesEdge && !isDirectionInvalid;
    return (
      <div className={styles.detailBody}>
        <div className={styles.detailTypeRow}>
          <Tag color={isPrerequisite ? 'orange' : isRelated ? 'blue' : 'default'}>{meta.label}</Tag>
          <h2>{selectedEdge.label || meta.label}</h2>
        </div>
        <div className={styles.edgePath} aria-label="关系方向">
          <span>{sourceNode?.label ?? selectedEdge.source}</span>
          <strong aria-hidden="true">{isDirected ? '→' : '—'}</strong>
          <span>{targetNode?.label ?? selectedEdge.target}</span>
          <span className="xm-sr-only">
            {isDirectionInvalid
              ? '（方向或证据未通过校验，不展示有向关系）'
              : isDirected
                ? '（有向关系，由左侧指向右侧）'
                : '（无向关系）'}
          </span>
        </div>
        <Alert
          type={isDirectionInvalid ? 'error' : isPrerequisite ? 'info' : 'warning'}
          showIcon
          message={
            isDirectionInvalid
              ? '这项关联的依据不足'
              : isPrerequisite
                ? '先修关系：先学左边的知识点，再学右边的'
                : isRelated
                  ? '相关：两者经常一起出现，没有先后顺序'
                  : '其他关联'
          }
          description={
            isDirectionInvalid
              ? isRelated
                ? '相关关系不分先后，这里不显示方向。'
                : '先修关系需要有明确的原文依据，这条关联暂时不按先修显示。'
              : meta.description
          }
        />
        {isPrerequisite && selectedEdge.cycle && (
          <Alert
            type="warning"
            showIcon
            message="检测到先修依赖环"
            description="沿先修方向可从后继回到先修（后端标记 cycle=true）。关系仍按证据展示，但请人工复核方向与证据，避免把相关关系误当先修。"
          />
        )}
        <dl className={styles.factList}>
          <div>
            <dt>关联类型</dt>
            <dd>{meta.label.replace(/（[^）]*）/g, '')}</dd>
          </div>
          <div>
            <dt>先后顺序</dt>
            <dd>
              {isPrerequisite && !isDirectionInvalid ? '有，箭头从先修指向后续' : '没有固定先后'}
            </dd>
          </div>
          <div>
            <dt>原文依据</dt>
            <dd>{selectedEdge.has_evidence ? '有原文依据' : '暂无原文依据'}</dd>
          </div>
          {(selectedEdge.cross_semester || selectedEdge.cross_course) && (
            <div>
              <dt>关联范围</dt>
              <dd>
                {[
                  selectedEdge.cross_semester ? '跨学期' : null,
                  selectedEdge.cross_course ? '跨课程' : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </dd>
            </div>
          )}
        </dl>

        <div className={styles.evidenceBox}>
          <h3>原文依据</h3>
          {relationLoading && <LoadingState label="正在加载关系证据" rows={3} />}
          {!relationLoading && relationError && relationError.status === 404 && (
            <p className={styles.inlineNote}>这条关联暂时没有更多可查看的原文依据。</p>
          )}
          {!relationLoading && relationError && relationError.status !== 404 && (
            <ErrorState
              error={relationError}
              title="原文依据加载失败"
              compact
              onRetry={() => setRelationReloadKey((value) => value + 1)}
            />
          )}
          {!relationLoading && relationForSelectedRequest && !relationMatchesEdge && (
            <Alert
              type="error"
              showIcon
              message="这条关联的详情暂时无法核对"
              description="为避免展示错误内容，这里暂不显示它的原文依据。"
            />
          )}
          {!relationLoading && relationForSelectedRequest && relationValidForEdge && (
            <>
              <p className={styles.evidenceMeta}>
                {relationForSelectedRequest.source.name} {isDirected ? '→' : '—'}{' '}
                {relationForSelectedRequest.target.name}
              </p>
              {relationForSelectedRequest.evidence ? (
                <>
                  <blockquote className={styles.evidenceQuote}>
                    {relationForSelectedRequest.evidence.quote}
                  </blockquote>
                  <p className={styles.evidenceSource}>
                    {relationForSelectedRequest.evidence.document?.title || '资料标题未提供'}
                    {relationForSelectedRequest.evidence.page != null
                      ? ` · 第 ${relationForSelectedRequest.evidence.page} 页`
                      : ''}
                    {relationForSelectedRequest.evidence.semester?.name
                      ? ` · ${relationForSelectedRequest.evidence.semester.name}`
                      : ''}
                    {relationForSelectedRequest.evidence.course?.name
                      ? ` · ${relationForSelectedRequest.evidence.course.name}`
                      : ''}
                  </p>
                  {relationForSelectedRequest.evidence.document?.id && (
                    <Link
                      to={`/library/documents/${encodeURIComponent(relationForSelectedRequest.evidence.document.id)}`}
                      className={styles.detailLink}
                    >
                      <span>查看出处资料</span>
                      <ArrowRight size={14} aria-hidden="true" />
                    </Link>
                  )}
                </>
              ) : (
                <p className={styles.inlineNote}>这条关联暂时没有绑定原文依据。</p>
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
          <h1 className={shared.pageTitle}>知识脉络</h1>
          <p className={shared.pageSubtitle}>
            看看一个知识点在哪些课程、哪个学期出现过，以及它和其他知识点有什么关联。
          </p>
        </div>
      </header>

      <div className={styles.layout}>
        <aside className={`${shared.surface} ${styles.controlPanel}`} aria-label="查看范围">
          <div className={styles.panelHeading}>
            <SlidersHorizontal size={16} aria-hidden="true" />
            <h2>查看范围</h2>
          </div>

          {rootError && (
            <Alert
              className={styles.controlAlert}
              type="error"
              showIcon
              message="筛选项加载失败"
              description={rootError.message}
              action={
                <Button size="small" onClick={() => setRootReloadKey((value) => value + 1)}>
                  重试
                </Button>
              }
            />
          )}

          <Button
            block
            type="primary"
            icon={<Waypoints size={15} aria-hidden="true" />}
            onClick={() => {
              const next: GraphFilters = { ...draft, rootType: 'overview', rootId: null };
              setDraft(next);
              setApplyError(null);
              setFilters(next);
              void useGraphStore.getState().fetchGraph(next);
            }}
            loading={loading && filters.rootType === 'overview'}
          >
            查看全部知识脉络
          </Button>
          <details className={styles.advanced}>
            <summary>按学期、课程或关联类型筛选</summary>
            <div className={styles.advancedBody}>
              <div className={styles.field}>
                <label htmlFor="graph-root-type">从哪里开始看</label>
                <Select<GraphRootType>
                  id="graph-root-type"
                  aria-label="查看起点"
                  value={draft.rootType}
                  onChange={handleRootTypeChange}
                  options={[
                    { value: 'overview' as const, label: '全部内容' },
                    ...NODE_TYPES.map((type) => ({ value: type, label: NODE_LABEL[type] })),
                  ]}
                  style={{ width: '100%' }}
                />
              </div>

              {draft.rootType === 'overview' ? (
                <p className={styles.fieldHint}>直接查看整张知识脉络图。</p>
              ) : (
                <div className={styles.field}>
                  <label htmlFor="graph-root-id">具体条目</label>
                  <Select<string>
                    id="graph-root-id"
                    aria-label="具体条目"
                    showSearch
                    optionFilterProp="label"
                    value={draft.rootId ?? undefined}
                    placeholder={rootLoading ? '正在加载…' : '请选择要查看的内容'}
                    loading={rootLoading}
                    onChange={(value) => setDraft((current) => ({ ...current, rootId: value }))}
                    options={rootSelectOptions}
                    notFoundContent="暂无可选内容"
                    style={{ width: '100%' }}
                  />
                </div>
              )}

              <div className={styles.field}>
                <div className={styles.fieldLabelRow}>
                  <label htmlFor="graph-depth">展开几层关联</label>
                  <output htmlFor="graph-depth">{draft.depth} 层</output>
                </div>
                <Slider
                  id="graph-depth"
                  aria-label="展开几层关联"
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
                  <label htmlFor="graph-confidence">只保留较有把握的关联</label>
                  <output htmlFor="graph-confidence">{draft.minConfidence.toFixed(2)}</output>
                </div>
                <Slider
                  id="graph-confidence"
                  aria-label="关联把握程度下限"
                  min={0}
                  max={1}
                  step={0.05}
                  value={draft.minConfidence}
                  onChange={(value) =>
                    setDraft((current) => ({ ...current, minConfidence: value }))
                  }
                />
                <span className={styles.fieldHint}>
                  数值越高，显示出来的关联越少，但不代表结论越正确。
                </span>
              </div>

              <fieldset className={styles.fieldset}>
                <legend>显示哪些关联</legend>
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
                  同时显示所属关系（学期 / 课程 / 资料）
                </Checkbox>
              </fieldset>

              {applyError && (
                <Alert
                  className={styles.controlAlert}
                  type="warning"
                  showIcon
                  message={applyError}
                />
              )}
              <Button
                type="primary"
                block
                icon={<Waypoints size={15} aria-hidden="true" />}
                onClick={handleApply}
                loading={loading}
              >
                应用筛选
              </Button>
              <PrerequisiteForm
                concepts={rootOptions.concept}
                onChanged={handlePrerequisiteChanged}
                disabled={mode === 'mock'}
              />
            </div>
          </details>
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
                  ? `共 ${data.meta.node_count} 个条目 · ${data.meta.edge_count} 条关联${currentRootLabel ? ` · ${currentRootLabel}` : ''}`
                  : '正在准备知识脉络'}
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
              <span>演示模式：当前显示的是预先准备的示例图，不是你的真实资料。</span>
            </div>
          )}

          <div className={styles.conceptSearch}>
            <Input
              allowClear
              prefix={<Search size={14} aria-hidden="true" />}
              aria-label="搜索当前图谱概念"
              placeholder="搜索知识点…"
              value={conceptQuery}
              onChange={(event) => setConceptQuery(event.target.value)}
            />
            <span>在当前显示的图中查找。</span>
            {conceptQuery.trim() && (
              <div className={styles.searchResults} role="region" aria-label="概念搜索结果">
                {matchedConcepts.length === 0 ? (
                  <p className={styles.inlineNote}>
                    当前已加载图谱没有匹配概念，可切换范围后重试。
                  </p>
                ) : (
                  matchedConcepts.map((item) => (
                    <button
                      key={item.data.id}
                      type="button"
                      className={styles.searchResultButton}
                      onClick={() => {
                        handleNodeSelect(item.data.id);
                        setConceptQuery('');
                      }}
                    >
                      <span>{item.data.label}</span>
                      <small>查看</small>
                    </button>
                  ))
                )}
              </div>
            )}
          </div>

          {error && data && (
            <Alert
              className={styles.canvasAlert}
              type="error"
              showIcon
              message="刷新失败，当前仍显示上一次的内容"
              description={error.message}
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
              message={`内容较多，当前只显示 ${data.meta.node_count} 个条目、${data.meta.edge_count} 条关联`}
              description="可以缩小查看范围，或少选几类关联后再试。"
            />
          )}

          {highlightIds.length > 0 && (
            <div className={styles.highlightNote} role="status">
              已高亮与这次回答相关的 {matchedHighlights.length} 个知识点。
            </div>
          )}

          <div className={styles.canvasHost}>
            {(loading || rootLoading) && !data && !error ? (
              <div className={styles.canvasState}>
                <LoadingState label="正在绘制知识脉络" rows={5} />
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
                  title="暂未加载图谱数据"
                  description={'可直接查看全部知识脉络，或从左侧选择学期、课程后再看。'}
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
                      ? '仓库 Mock 样例只包含机器学习课程范围内的示例图谱。全局概览回放该样例；其他根在 Mock 中没有对应子图时返回空，不伪造节点。'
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
                用文字查看：{data.elements.nodes.length} 个条目，{data.elements.edges.length} 条关联
              </summary>
              <div className={styles.textGraphBody}>
                <div>
                  <h3>条目</h3>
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
                  <h3>关联</h3>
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
                      const direction = meta
                        ? relationDirection(
                            edge.type,
                            edge.has_evidence,
                            edge.directed,
                            edge.evidence,
                          )
                        : 'unknown';
                      const relationText =
                        direction === 'directed'
                          ? '→'
                          : direction === 'invalid'
                            ? edge.type === 'related_to'
                              ? '（related_to 应为无向，未按该关系渲染）'
                              : '（先修需证据且 directed=true，未按先修渲染）'
                            : direction === 'undirected'
                              ? '—'
                              : '（未知关系类型）';
                      return (
                        <button
                          key={edge.id}
                          type="button"
                          className={`${styles.textGraphButton} ${selectedEdgeId === edge.id ? styles.textGraphActive : ''}`}
                          aria-pressed={selectedEdgeId === edge.id}
                          onClick={() => handleEdgeSelect(edge.id)}
                        >
                          <span>
                            {source ?? edge.source} {relationText} {target ?? edge.target}
                          </span>
                          <small>
                            {meta?.label ?? RELATION_LABEL[edge.type] ?? `未知关系（${edge.type}）`}
                            {edge.cycle ? ' · 依赖环，请人工复核' : ''}
                          </small>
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
            <h2>详情</h2>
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
