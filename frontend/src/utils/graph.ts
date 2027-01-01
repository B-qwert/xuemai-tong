/**
 * 图谱数据转换：只对后端返回的节点和边做展示层整理，不生成概念或关系。
 *
 * 语义边界：
 * - related_to 是普通相关，不画箭头；
 * - prerequisite_of 必须带证据才按有向先修关系展示，缺少证据时跳过并提示；
 * - 其余结构化/语义关系按后端 type 保留方向和线型。
 */

import type { ElementDefinition } from 'cytoscape';

import type {
  GraphEdgeData,
  GraphNodeData,
  GraphNodeType,
  GraphResponse,
  RelationDetail,
  RelationType,
} from '@/types/graph';

export type EdgeDirection = 'directed' | 'undirected' | 'invalid';

export const NODE_TYPES: GraphNodeType[] = ['semester', 'course', 'document', 'concept'];

export const NODE_TYPE_META: Record<
  GraphNodeType,
  { label: string; shape: 'ellipse' | 'round-rectangle' | 'rectangle' | 'diamond'; color: string }
> = {
  semester: { label: '学期', shape: 'diamond', color: '#722ed1' },
  course: { label: '课程', shape: 'round-rectangle', color: '#52c41a' },
  document: { label: '资料', shape: 'rectangle', color: '#13c2c2' },
  concept: { label: '知识概念', shape: 'ellipse', color: '#1890ff' },
};

export const RELATION_TYPES: RelationType[] = [
  'related_to',
  'prerequisite_of',
  'applied_in',
  'evolves_to',
  'part_of',
  'appears_in',
  'belongs_to_course',
  'belongs_to_semester',
];

export const FILTERABLE_RELATIONS: RelationType[] = [
  'related_to',
  'prerequisite_of',
  'applied_in',
  'evolves_to',
  'part_of',
];

export const STRUCTURAL_RELATIONS: RelationType[] = [
  'appears_in',
  'belongs_to_course',
  'belongs_to_semester',
];

export const RELATION_META: Record<
  RelationType,
  { label: string; color: string; directed: boolean; description: string }
> = {
  belongs_to_semester: {
    label: '学期归属',
    color: '#bfbfbf',
    directed: false,
    description: '结构边：课程或资料归属于某个学期。',
  },
  belongs_to_course: {
    label: '课程归属',
    color: '#bfbfbf',
    directed: false,
    description: '结构边：资料归属于某门课程。',
  },
  appears_in: {
    label: '出现于',
    color: '#8c8c8c',
    directed: true,
    description: '知识概念出现在某份资料中。',
  },
  related_to: {
    label: '普通相关（无向）',
    color: '#1890ff',
    directed: false,
    description: '普通相关关系，不表示先后顺序或先修关系。',
  },
  prerequisite_of: {
    label: '先修（有向）',
    color: '#d46b08',
    directed: true,
    description: '有原文证据支持的有向先修关系：箭头由先修概念指向后续概念。',
  },
  applied_in: {
    label: '应用场景',
    color: '#389e0d',
    directed: true,
    description: '某个概念或方法被应用于另一知识点的场景。',
  },
  evolves_to: {
    label: '演进关系',
    color: '#722ed1',
    directed: true,
    description: '同一知识脉络中由前序形态向后续形态演进。',
  },
  part_of: {
    label: '组成关系',
    color: '#13c2c2',
    directed: true,
    description: '一个知识点是另一知识体系的组成部分。',
  },
};

export function relationDirection(
  type: RelationType,
  hasEvidence?: boolean | null,
  directed?: boolean | null,
  evidence?: unknown | null,
): EdgeDirection {
  const hasSourceEvidence = hasEvidence === true || evidence != null;
  if (type === 'prerequisite_of') {
    if (!hasSourceEvidence || directed === false) return 'invalid';
    return 'directed';
  }
  if (type === 'related_to') {
    // related_to 的真实契约是无向；若后端标为有向，不能悄悄画箭头或反向匹配。
    return directed === true ? 'invalid' : 'undirected';
  }
  if (typeof directed === 'boolean') return directed ? 'directed' : 'undirected';
  return RELATION_META[type]?.directed ? 'directed' : 'undirected';
}

/** 真实关系详情请求使用 relation_id；旧 Mock 没有该字段时才回退到边的 id。 */
export function relationLookupId(edge: Pick<GraphEdgeData, 'id' | 'relation_id'>): string {
  return edge.relation_id || edge.id;
}

/** 关系详情必须与当前图谱边使用同一完整关系 ID、方向、端点及关系类型。 */
export function relationDetailMatchesEdge(detail: RelationDetail, edge: GraphEdgeData): boolean {
  return (
    detail.id === relationLookupId(edge) &&
    detail.relation_type === edge.type &&
    detail.source.id === edge.source &&
    detail.target.id === edge.target &&
    (typeof detail.directed !== 'boolean' ||
      typeof edge.directed !== 'boolean' ||
      detail.directed === edge.directed)
  );
}

export interface AdaptedGraph {
  elements: ElementDefinition[];
  nodeIds: string[];
  edgeIds: string[];
  /** 端点不在当前节点集合内的边，不渲染。 */
  droppedDanglingEdgeIds: string[];
  /** prerequisite_of 缺少证据的边，不按先修关系渲染。 */
  droppedUnevidencedPrerequisiteIds: string[];
  /** 未知节点/关系类型不进入画布，不改写为其他关系。 */
  droppedUnknownIds: string[];
  /** directed 与关系语义不一致的边，不悄悄改变方向或渲染为其他关系。 */
  droppedInconsistentDirectionIds: string[];
  warnings: string[];
}

function nodeElement(node: GraphNodeData): ElementDefinition {
  const meta = NODE_TYPE_META[node.type];
  return {
    group: 'nodes',
    data: {
      ...node,
      color: node.color || meta.color,
      size: Math.max(34, Math.min(84, Number.isFinite(node.size) ? node.size : 42)),
    },
    classes: [`node-${node.type}`],
  };
}

function edgeElement(edge: GraphEdgeData, direction: EdgeDirection): ElementDefinition {
  const meta = RELATION_META[edge.type];
  const isRelated = edge.type === 'related_to';
  const isPrerequisite = edge.type === 'prerequisite_of';
  return {
    group: 'edges',
    data: {
      ...edge,
      direction,
      color: isRelated
        ? edge.color || meta.color
        : isPrerequisite
          ? '#d46b08'
          : edge.color || meta.color,
      line_style: isPrerequisite ? 'solid' : edge.line_style || 'solid',
      line_width: isPrerequisite ? 3 : Math.max(1, Math.min(5, edge.line_width ?? 1.5)),
      label: edge.label || meta.label,
    },
    classes: [`edge-${edge.type}`, direction === 'directed' ? 'edge-directed' : 'edge-undirected'],
  };
}

export function adaptGraphResponse(graph: GraphResponse): AdaptedGraph {
  const nodeIds = new Set<string>();
  const nodes: ElementDefinition[] = [];
  const droppedUnknownIds: string[] = [];
  for (const item of graph.elements.nodes) {
    const data = item.data;
    if (!data.id || nodeIds.has(data.id)) continue;
    if (!Object.prototype.hasOwnProperty.call(NODE_TYPE_META, data.type)) {
      droppedUnknownIds.push(data.id);
      continue;
    }
    nodeIds.add(data.id);
    nodes.push(nodeElement(data));
  }

  const edges: ElementDefinition[] = [];
  const edgeIds: string[] = [];
  const droppedDanglingEdgeIds: string[] = [];
  const droppedUnevidencedPrerequisiteIds: string[] = [];
  const droppedInconsistentDirectionIds: string[] = [];

  for (const item of graph.elements.edges) {
    const data = item.data;
    if (!data.id || edgeIds.includes(data.id)) continue;
    if (!Object.prototype.hasOwnProperty.call(RELATION_META, data.type)) {
      droppedUnknownIds.push(data.id);
      continue;
    }
    if (!nodeIds.has(data.source) || !nodeIds.has(data.target)) {
      droppedDanglingEdgeIds.push(data.id);
      continue;
    }
    const direction = relationDirection(data.type, data.has_evidence, data.directed, data.evidence);
    if (direction === 'invalid') {
      const hasSourceEvidence = data.has_evidence === true || data.evidence != null;
      if (data.type === 'prerequisite_of' && !hasSourceEvidence) {
        droppedUnevidencedPrerequisiteIds.push(data.id);
      } else {
        droppedInconsistentDirectionIds.push(data.id);
      }
      continue;
    }
    edges.push(edgeElement(data, direction));
    edgeIds.push(data.id);
  }

  const warnings: string[] = [];
  if (droppedUnevidencedPrerequisiteIds.length > 0) {
    warnings.push(
      `有 ${droppedUnevidencedPrerequisiteIds.length} 条先修关系缺少原文证据，未按先修关系展示。`,
    );
  }
  if (droppedDanglingEdgeIds.length > 0) {
    warnings.push(`有 ${droppedDanglingEdgeIds.length} 条关系的端点不在当前节点范围内，已跳过。`);
  }
  if (droppedUnknownIds.length > 0) {
    warnings.push(`有 ${droppedUnknownIds.length} 条关系使用未知类型，未在画布中渲染。`);
  }
  if (droppedInconsistentDirectionIds.length > 0) {
    warnings.push(
      `有 ${droppedInconsistentDirectionIds.length} 条关系的 directed 字段与关系语义不一致，未在画布中渲染。`,
    );
  }

  return {
    elements: [...nodes, ...edges],
    nodeIds: [...nodeIds],
    edgeIds,
    droppedDanglingEdgeIds,
    droppedUnevidencedPrerequisiteIds,
    droppedUnknownIds,
    droppedInconsistentDirectionIds,
    warnings,
  };
}

/** 图谱的 Cytoscape 样式。线型、箭头与颜色同时编码关系语义，图例提供文字说明。 */
export const GRAPH_STYLESHEET = [
  {
    selector: 'node',
    style: {
      label: 'data(label)',
      color: '#1f2937',
      'font-size': 12,
      'font-family': 'Microsoft YaHei, PingFang SC, sans-serif',
      'text-valign': 'bottom',
      'text-margin-y': 8,
      'text-wrap': 'wrap',
      'text-max-width': 112,
      'text-background-color': 'rgba(255,255,255,0.82)',
      'text-background-opacity': 1,
      'text-background-padding': 3,
      width: 'data(size)',
      height: 'data(size)',
      'background-color': 'data(color)',
      'border-width': 2,
      'border-color': '#ffffff',
      'overlay-opacity': 0,
    },
  },
  { selector: 'node.node-semester', style: { shape: 'diamond' } },
  { selector: 'node.node-course', style: { shape: 'round-rectangle' } },
  { selector: 'node.node-document', style: { shape: 'rectangle' } },
  { selector: 'node.node-concept', style: { shape: 'ellipse' } },
  {
    selector: 'node.highlighted',
    style: {
      'border-width': 4,
      'border-color': '#faad14',
      'underlay-color': '#faad14',
      'underlay-opacity': 0.16,
    },
  },
  {
    selector: 'node.selected',
    style: {
      'border-width': 5,
      'border-color': '#0b4f8a',
      'underlay-color': '#1677ff',
      'underlay-opacity': 0.16,
    },
  },
  {
    selector: 'edge',
    style: {
      width: 'data(line_width)',
      'line-color': 'data(color)',
      'target-arrow-color': 'data(color)',
      'target-arrow-shape': 'none',
      'curve-style': 'bezier',
      'line-style': 'data(line_style)',
      'font-size': 10,
      'font-family': 'Microsoft YaHei, PingFang SC, sans-serif',
      color: '#475569',
      'text-rotation': 'autorotate',
      'text-background-color': '#ffffff',
      'text-background-opacity': 0.84,
      'text-background-padding': 2,
      'overlay-opacity': 0,
    },
  },
  { selector: 'edge.edge-directed', style: { 'target-arrow-shape': 'triangle' } },
  { selector: 'edge.edge-undirected', style: { 'target-arrow-shape': 'none' } },
  { selector: 'edge.edge-prerequisite_of', style: { width: 3, 'line-style': 'solid' } },
  {
    selector: 'edge.edge-related_to',
    style: { 'line-color': 'data(color)', 'target-arrow-color': 'data(color)' },
  },
  {
    selector: 'edge.selected',
    style: {
      width: 4,
      'line-color': '#0b4f8a',
      'target-arrow-color': '#0b4f8a',
      'z-index': 10,
      label: 'data(label)',
      'font-size': 11,
      'text-background-color': '#ffffff',
      'text-background-opacity': 0.95,
      'text-background-padding': 3,
    },
  },
  { selector: '.dimmed', style: { opacity: 0.22 } },
];
