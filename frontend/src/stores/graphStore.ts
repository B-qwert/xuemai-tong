/** 图谱查询状态。只持久化筛选偏好；图数据始终按当前接口返回，不本地造边。 */

import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

import { isAbortedError, type ApiError } from '@/api/client';
import { getGraph } from '@/api/graph';
import type { GraphNodeType, GraphQuery, GraphResponse, RelationType } from '@/types/graph';
import { FILTERABLE_RELATIONS } from '@/utils/graph';

export interface GraphFilters {
  rootType: GraphNodeType | 'overview';
  rootId: string | null;
  depth: number;
  minConfidence: number;
  relationTypes: RelationType[];
  includeStructural: boolean;
}

const defaultFilters: GraphFilters = {
  rootType: 'overview',
  rootId: null,
  depth: 2,
  minConfidence: 0.4,
  relationTypes: [...FILTERABLE_RELATIONS],
  includeStructural: false,
};

interface GraphState {
  filters: GraphFilters;
  data: GraphResponse | null;
  loading: boolean;
  error: ApiError | null;
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  highlightIds: string[];
  setFilters: (patch: Partial<GraphFilters>) => void;
  fetchGraph: (override?: GraphFilters) => Promise<void>;
  selectNode: (id: string | null) => void;
  selectEdge: (id: string | null) => void;
  setHighlightIds: (ids: string[]) => void;
  resetGraph: () => void;
}

let graphSeq = 0;

export const useGraphStore = create<GraphState>()(
  persist(
    (set, get) => ({
      filters: { ...defaultFilters, relationTypes: [...defaultFilters.relationTypes] },
      data: null,
      loading: false,
      error: null,
      selectedNodeId: null,
      selectedEdgeId: null,
      highlightIds: [],

      setFilters: (patch) =>
        set((state) => ({
          filters: {
            ...state.filters,
            ...patch,
            relationTypes: patch.relationTypes
              ? [...patch.relationTypes]
              : state.filters.relationTypes,
          },
        })),

      fetchGraph: async (override) => {
        const filters = override ?? get().filters;
        const seq = ++graphSeq;
        if (filters.rootType !== 'overview' && !filters.rootId) {
          set({ loading: false, error: null, data: null });
          return;
        }
        if (filters.relationTypes.length === 0) {
          // 不向真实后端发送无法表达“只要结构边”的空筛选，页面会提示选择关系类型。
          set({ loading: false, error: null, data: null });
          return;
        }
        set({ loading: true, error: null });
        try {
          const query: GraphQuery = {
            root_type: filters.rootType,
            ...(filters.rootType === 'overview' ? {} : { root_id: filters.rootId }),
            depth: filters.depth,
            relation_types: filters.relationTypes.join(','),
            min_confidence: filters.minConfidence,
            max_nodes: 300,
            max_edges: 800,
            include_structural: filters.includeStructural,
          };
          const fetched = await getGraph(query);
          // 精简视图：默认只展示概念及其之间的关系；学期/课程/资料归属节点在“高级筛选”里开启。
          // 仅隐藏当前视图中的结构节点，不创造任何节点或关系。
          let data = fetched;
          if (!filters.includeStructural) {
            const nodes = fetched.elements.nodes.filter((item) => item.data.type === 'concept');
            const nodeIds = new Set(nodes.map((item) => item.data.id));
            const edges = fetched.elements.edges.filter(
              (item) => nodeIds.has(item.data.source) && nodeIds.has(item.data.target),
            );
            data = {
              ...fetched,
              elements: { nodes, edges },
              meta: { ...fetched.meta, node_count: nodes.length, edge_count: edges.length },
            };
          }
          if (seq !== graphSeq) return;
          const nodeIds = new Set(data.elements.nodes.map((item) => item.data.id));
          const edgeIds = new Set(data.elements.edges.map((item) => item.data.id));
          set((state) => ({
            data,
            loading: false,
            error: null,
            selectedNodeId:
              state.selectedNodeId && nodeIds.has(state.selectedNodeId)
                ? state.selectedNodeId
                : null,
            selectedEdgeId:
              state.selectedEdgeId && edgeIds.has(state.selectedEdgeId)
                ? state.selectedEdgeId
                : null,
          }));
        } catch (error) {
          if (seq !== graphSeq || isAbortedError(error)) return;
          const apiError: ApiError =
            typeof error === 'object' && error !== null && 'code' in error && 'message' in error
              ? (error as ApiError)
              : { code: 'UNKNOWN', message: '图谱加载失败，请稍后重试。' };
          set({ loading: false, error: apiError });
        }
      },

      selectNode: (id) => set({ selectedNodeId: id, selectedEdgeId: null }),
      selectEdge: (id) => set({ selectedEdgeId: id, selectedNodeId: null }),
      setHighlightIds: (ids) => set({ highlightIds: [...new Set(ids)] }),
      resetGraph: () => {
        ++graphSeq;
        set({
          filters: { ...defaultFilters, relationTypes: [...defaultFilters.relationTypes] },
          data: null,
          loading: false,
          error: null,
          selectedNodeId: null,
          selectedEdgeId: null,
          highlightIds: [],
        });
      },
    }),
    {
      name: 'xuemai-graph-filters-v2',
      storage: createJSONStorage(() => localStorage),
      partialize: (state) => ({ filters: state.filters }),
    },
  ),
);
