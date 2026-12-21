/** 契约枚举到中文文案的唯一映射。 */

import type { AgentIntent, Relevance } from '@/types/chat';
import type { ConceptCategory, GraphNodeType, RelationType } from '@/types/graph';
import type {
  DocType,
  DocumentStatus,
  TaskStage,
  TaskStatus,
  TaskType,
  TermNo,
} from '@/types/library';
import { normalizeTaskStage } from '@/utils/task';

export const DOC_TYPE_LABEL: Record<DocType, string> = {
  slide: '课件',
  note: '笔记',
  paper: '文献',
  exercise: '习题',
  other: '其他',
};

export const DOC_STATUS_LABEL: Record<DocumentStatus, string> = {
  pending: '待处理',
  parsing: '解析中',
  // ★ 阶段六收尾（总协调技术决策 6.1）：
  //   阶段六止于分块，**不做真实向量嵌入**，版本不会变成 ready。
  //   `chunking` 在阶段六语义下是"分块已完成、等待阶段七建索引"的**稳定终态**，
  //   而不是"正在进行中"。原文案"切分中"会让用户以为一直在处理、无限加载。
  chunking: '分块完成，待建立索引',
  embedding: '向量化中',
  ready: '可检索',
  failed: '处理失败',
};

export type Tone = 'success' | 'processing' | 'error' | 'default' | 'warning';

export function docStatusTone(status: DocumentStatus): Tone {
  if (status === 'ready') return 'success';
  if (status === 'failed') return 'error';
  // ★ 阶段六：`chunking` 是稳定终态（分块完成、待建索引），用中性/成功态，
  //   不用 processing 动画，避免"永远在转圈"的误导。
  if (status === 'chunking') return 'default';
  return 'processing';
}

/**
 * 是否为**仍在进行中**的状态（会显示 loading 动画）。
 *
 * ★ 阶段六决策：`chunking` **不**算进行中。
 *   阶段六不产出向量，`chunking` 即本阶段的完成态；
 *   把它当"进行中"会让前端持续轮询与显示加载动画，属于误导。
 *   `embedding` 属阶段七，仍视为进行中。
 */
export function isProcessingStatus(status?: DocumentStatus | null): boolean {
  return status === 'pending' || status === 'parsing' || status === 'embedding';
}

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  queued: '排队中',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  canceled: '已取消',
};

export const TASK_TYPE_LABEL: Record<TaskType, string> = {
  ingest: '初次入库',
  reindex: '重新索引',
  concept_extract: '概念抽取',
  graph_build: '图谱构建',
};

export const TASK_STAGE_LABEL: Record<TaskStage, string> = {
  parse: '解析文档',
  clean: '清洗文本',
  chunk: '切分文本块',
  embed: '生成向量',
  persist: '写入索引',
  unknown: '其他处理阶段',
};

/** 统一展示层：别名归一化后取中文；缺失为等待开始，未知为通用安全文案。 */
export function taskStageLabel(stage?: string | null): string {
  const normalized = normalizeTaskStage(stage);
  if (!normalized) return '等待开始';
  return TASK_STAGE_LABEL[normalized];
}

export const TERM_NO_LABEL: Record<TermNo, string> = {
  1: '第一学期',
  2: '第二学期',
  3: '短学期',
};

export const AGENT_INTENT_LABEL: Record<AgentIntent, string> = {
  search: '资料检索',
  trace: '跨学期溯源',
  compare: '版本比较',
  locate: '来源定位',
  apply: '知识应用',
  chat: '一般问答',
};

export const RELEVANCE_LABEL: Record<Relevance, string> = {
  high: '相关度高',
  medium: '相关度中',
  low: '相关度低',
};

export const NODE_LABEL: Record<GraphNodeType, string> = {
  semester: '学期',
  course: '课程',
  document: '资料',
  concept: '知识概念',
};

export const CATEGORY_LABEL: Record<ConceptCategory, string> = {
  algorithm: '算法',
  concept: '概念',
  theorem: '定理',
  tool: '工具',
  other: '其他',
};

export const RELATION_LABEL: Record<RelationType, string> = {
  belongs_to_semester: '学期归属',
  belongs_to_course: '课程归属',
  appears_in: '出现于',
  related_to: '普通相关',
  prerequisite_of: '先修关系',
  applied_in: '应用场景',
  evolves_to: '演进关系',
  part_of: '组成关系',
};

export const TOOL_LABEL: Record<string, string> = {
  search_knowledge: '历史知识检索',
  trace_knowledge: '跨学期脉络追踪',
  compare_versions: '文档版本比较',
  locate_source: '原文证据定位',
  analyze_application: '知识应用分析',
};

export const TOOL_PURPOSE: Record<string, string> = {
  search_knowledge: '在资料中检索与当前问题相关的公开证据片段。',
  trace_knowledge: '追溯知识概念在不同学期、课程与资料中的出现。',
  compare_versions: '比较同一资料不同版本之间的内容变化。',
  locate_source: '在后端返回的证据中定位资料页码或章节段落。',
  analyze_application: '结合已检索的资料分析知识的应用方式。',
};

export const NODE_NAME_LABEL: Record<string, string> = {
  analyze_intent: '分析问题意图',
  plan: '制定检索计划',
  call_tool: '调用工具',
  check_evidence: '检查证据充分性',
  refine_query: '优化检索词',
  generate_answer: '生成答案',
  finalize: '完成',
  degrade: '降级处理',
};

export const DEGRADED_REASON_LABEL: Record<string, string> = {
  llm_timeout: 'AI 生成超时，已降级为检索结果。',
  llm_unavailable: 'AI 生成服务暂不可用，已降级为检索结果。',
  no_api_key: '后端未配置 AI 服务，已降级为检索结果。',
  budget_exceeded: '调用预算已用尽，已降级为检索结果。',
};

export function labelForTool(name?: string | null, backendLabel?: string | null): string {
  if (backendLabel) return backendLabel;
  if (name && TOOL_LABEL[name]) return TOOL_LABEL[name];
  return name ?? '未知工具';
}

export function labelForNode(name?: string | null, backendLabel?: string | null): string {
  if (backendLabel) return backendLabel;
  if (name && NODE_NAME_LABEL[name]) return NODE_NAME_LABEL[name];
  return name ?? '执行步骤';
}
