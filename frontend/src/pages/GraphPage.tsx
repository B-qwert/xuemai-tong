/** 知识脉络页：Cytoscape 图谱、节点/边详情、证据、概念跨学期时间线与图谱筛选。 */

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Input, Select, Slider, Tag } from 'antd';
import {
  ArrowRight,
  BookOpen,
  CalendarRange,
  Info,
  RefreshCw,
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
                            {related.relation_type === 'related_to'
                              ? '普通相关（无向）：'
                              : related.direction === 'in'
                                ? '指向本概念：'
                                : related.direction === 'out'
                                  ? '由本概念指向：'
                                  : '后端未提供方向：'}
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
    const meta = RELATION_META[selectedEdge.type] ?? {
      label: '未知关系类型',
      color: '#8c8c8c',
      directed: false,
      description: '后端返回了当前前端未识别的关系类型，按无向且未知的原始关系展示。',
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
              ? '关系方向或证据未通过校验'
              : isPrerequisite
                ? '有方向的先修关系'
                : isRelated
                  ? '普通相关关系（无向）'
                  : '按后端返回的关系类型展示'
          }
          description={
            isDirectionInvalid
              ? isRelated
                ? 'related_to 契约规定为无向，但后端 directed=true；页面不把它画成有向相关，也不擅自改写方向。'
                : 'prerequisite_of 必须 directed=true 且有原文证据；当前边的 directed 或证据字段不满足，未按先修关系展示。'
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
            <dt>关系类型</dt>
            <dd>
              {meta.label} <code>{selectedEdge.type}</code>
            </dd>
          </div>
          <div>
            <dt>方向</dt>
            <dd>
              {isDirectionInvalid
                ? '未通过校验（不按该关系渲染箭头）'
                : isDirected
                  ? '有向（箭头由起点指向终点）'
                  : '无向（不画箭头，不表示先修）'}
            </dd>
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
            <dd className={styles.monoId}>{relationLookupId(selectedEdge)}</dd>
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
          {!relationLoading && relationForSelectedRequest && !relationMatchesEdge && (
            <Alert
              type="error"
              showIcon
              message="关系详情与当前图谱边不一致"
              description="后端返回的关系 ID、端点或关系类型与当前所选图谱边不是完整匹配；页面未把该详情作为这条关系的证据展示，也不做截断 ID 或反向匹配。"
            />
          )}
          {!relationLoading && relationForSelectedRequest && relationValidForEdge && (
            <>
              <p className={styles.evidenceMeta}>
                {relationForSelectedRequest.source.name} {isDirected ? '→' : '—'}{' '}
                {relationForSelectedRequest.target.name} · 判定方式：
                {JUDGE_METHOD_LABEL[relationForSelectedRequest.judge_method] ??
                  relationForSelectedRequest.judge_method}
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
                      : ' · 页码未提供'}
                    {relationForSelectedRequest.evidence.semester?.name
                      ? ` · ${relationForSelectedRequest.evidence.semester.name}`
                      : ''}
                    {relationForSelectedRequest.evidence.course?.name
                      ? ` · ${relationForSelectedRequest.evidence.course.name}`
                      : ''}
                  </p>
                  {relationForSelectedRequest.evidence.chunk_id && (
                    <p className={styles.evidenceSource}>
                      证据块 ID（完整）：
                      <code>{relationForSelectedRequest.evidence.chunk_id}</code>
                    </p>
                  )}
                  {relationForSelectedRequest.evidence.document?.id && (
                    <Link
                      to={`/library/documents/${encodeURIComponent(relationForSelectedRequest.evidence.document.id)}`}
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

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="图谱与时间线按当前授权语料查询，不提供版本化历史图谱"
        description="显式历史范围问答的 Agent 追溯仅为 scoped_retrieval_only；本页不使用当前版本关系、时间线或最早学期冒充历史版本结果。"
      />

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
              message="部分图谱筛选项加载失败"
              description={`${rootError.code} · ${rootError.message}`}
              action={
                <Button size="small" onClick={() => setRootReloadKey((value) => value + 1)}>
                  重试
                </Button>
              }
            />
          )}

          <Button
            block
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
            查看全局概览
          </Button>

          <div className={styles.field}>
            <label htmlFor="graph-root-type">图谱范围（根类型）</label>
            <Select<GraphRootType>
              id="graph-root-type"
              aria-label="根节点类型"
              value={draft.rootType}
              onChange={handleRootTypeChange}
              options={[
                { value: 'overview' as const, label: '全局概览（不指定根节点）' },
                ...NODE_TYPES.map((type) => ({ value: type, label: NODE_LABEL[type] })),
              ]}
              style={{ width: '100%' }}
            />
          </div>

          {draft.rootType === 'overview' ? (
            <p className={styles.fieldHint}>
              全局概览使用 root_type=overview，并省略
              root_id，让后端返回全局范围，不会拿第一门课程或第一个节点冒充全局视图。
            </p>
          ) : (
            <div className={styles.field}>
              <label htmlFor="graph-root-id">根节点</label>
              <Select<string>
                id="graph-root-id"
                aria-label="根节点"
                showSearch
                optionFilterProp="label"
                value={draft.rootId ?? undefined}
                placeholder={rootLoading ? '正在加载根节点…' : '请选择要展开的完整节点'}
                loading={rootLoading}
                onChange={(value) => setDraft((current) => ({ ...current, rootId: value }))}
                options={rootSelectOptions}
                notFoundContent="没有可选根节点"
                style={{ width: '100%' }}
              />
              <span className={styles.fieldHint}>
                非全局范围必须提供真实完整的 root_type +
                root_id；这里按学期、课程等根节点展开，不发送契约未定义的筛选字段。
              </span>
            </div>
          )}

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
          >
            应用筛选
          </Button>
          <PrerequisiteForm
            concepts={rootOptions.concept}
            onChanged={handlePrerequisiteChanged}
            disabled={mode === 'mock'}
          />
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
                  ? `${data.meta.node_count} 个节点 · ${data.meta.edge_count} 条关系 · 范围：${currentRootLabel ?? data.meta.root_id ?? '未提供'}`
                  : '等待加载图谱数据'}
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
                样例图谱只覆盖机器学习课程的预置合成关系，默认全局概览也回放这份样例；其他范围没有匹配子图时返回空。
                它只用于可视化与交互演示，不是真实资料抽取结果。
              </span>
            </div>
          )}

          <div className={styles.conceptSearch}>
            <Input
              allowClear
              prefix={<Search size={14} aria-hidden="true" />}
              aria-label="搜索当前图谱概念"
              placeholder="搜索当前已加载图谱中的概念…"
              value={conceptQuery}
              onChange={(event) => setConceptQuery(event.target.value)}
            />
            <span>只搜索当前画布已加载的节点，不补造未返回的概念。</span>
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
                      <small>定位节点</small>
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
            {(loading || rootLoading) && !data && !error ? (
              <div className={styles.canvasState}>
                <LoadingState label="正在加载图谱数据与筛选项" rows={5} />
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
                  description={
                    '可直接点击“查看全局概览”，或选择学期、课程等范围后应用筛选。没有数据时不生成装饰性节点。'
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
