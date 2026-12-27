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
  // ★ 阶段六发布前修正：这是**兜底**文案。
  //   上一轮把所有 `chunking` 一律显示为"分块完成，待建立索引"是**误导**——
  //   任务仍在 `queued`/`running` 时分块并未完成。
  //   正确做法：结合该版本自己的任务状态判断，见 `docStatusDisplay()`。
  //   这里保留中性文案，仅在**拿不到任务状态**时使用（不伪造成功）。
  chunking: '处理中，待确认进度',
  embedding: '向量化中',
  ready: '可检索',
  failed: '处理失败',
};

export type Tone = 'success' | 'processing' | 'error' | 'default' | 'warning';

/** 任务状态（与契约 `current_task_status` 一致）。 */
export type CurrentTaskStatus = TaskStatus | null | undefined;

/** 资料版本的真实展示状态。 */
export interface DocStatusDisplay {
  /** 展示文案。 */
  label: string;
  /** 色调（决定颜色与是否转圈）。 */
  tone: Tone;
  /** 是否仍在处理中（决定是否显示 loading / 继续轮询）。 */
  processing: boolean;
}

/**
 * 资料版本的**真实展示状态**（★ 阶段六发布前修正）。
 *
 * 必须结合**当前版本自己**的真实任务状态，不能只看 `DocumentStatus`。
 *
 * | 版本 status | 任务状态 | 展示 |
 * | --- | --- | --- |
 * | `ready` | 任意 | 可检索 |
 * | `failed` | 任意 | 处理失败 |
 * | 任意 | `failed` | 处理失败 |
 * | 任意 | `canceled` | 处理已取消 |
 * | 任意 | `queued` | 等待处理 |
 * | `parsing` | `running` | 正在解析 |
 * | `chunking` | `running` | **正在分块** |
 * | `chunking` | `succeeded` | **分块完成，待建立索引** |
 * | `chunking` | `null`/未知 | 待确认（**不伪造成功**） |
 *
 * ★ 关键：`chunking` + `running` 与 `chunking` + `succeeded` 必须区分。
 */
export function docStatusDisplay(
  status: DocumentStatus,
  taskStatus?: CurrentTaskStatus,
): DocStatusDisplay {
  // 1. 版本已就绪 / 已失败：任务状态不改变结论
  if (status === 'ready') {
    return { label: '可检索', tone: 'success', processing: false };
  }
  if (status === 'failed') {
    return { label: '处理失败', tone: 'error', processing: false };
  }

  // 2. 任务终态优先
  if (taskStatus === 'failed') {
    return { label: '处理失败', tone: 'error', processing: false };
  }
  if (taskStatus === 'canceled') {
    return { label: '处理已取消', tone: 'default', processing: false };
  }
  if (taskStatus === 'queued') {
    return { label: '等待处理', tone: 'default', processing: true };
  }

  // 3. 任务运行中：按真实阶段显示
  if (taskStatus === 'running') {
    if (status === 'chunking') {
      return { label: '正在分块', tone: 'processing', processing: true };
    }
    if (status === 'parsing') {
      return { label: '正在解析', tone: 'processing', processing: true };
    }
    if (status === 'embedding') {
      return { label: '向量化中', tone: 'processing', processing: true };
    }
    return { label: '处理中', tone: 'processing', processing: true };
  }

  // 4. 任务成功：阶段六的完成态（版本停在 chunking，等阶段七建索引）
  if (taskStatus === 'succeeded') {
    if (status === 'chunking') {
      return { label: '分块完成，待建立索引', tone: 'default', processing: false };
    }
    if (status === 'parsing') {
      return { label: '解析完成，待分块', tone: 'default', processing: false };
    }
    if (status === 'embedding') {
      return { label: '向量化中', tone: 'processing', processing: true };
    }
    return { label: '处理完成，待建立索引', tone: 'default', processing: false };
  }

  // 5. 拿不到任务状态：中性文案，**不伪造成功**
  if (status === 'parsing') {
    return { label: '正在解析', tone: 'processing', processing: true };
  }
  if (status === 'embedding') {
    return { label: '向量化中', tone: 'processing', processing: true };
  }
  if (status === 'pending') {
    return { label: '待处理', tone: 'default', processing: true };
  }
  // chunking 但无任务状态：待确认，不宣称已完成
  return { label: '待确认处理进度', tone: 'default', processing: false };
}

/**
 * 是否为**仍在进行中**的版本状态（决定是否继续轮询 / 显示 loading）。
 *
 * ★ 阶段六发布前修正：`chunking` 是否算进行中**取决于任务状态**。
 *   - `chunking` + `running`/`queued` → 进行中
 *   - `chunking` + `succeeded`/`failed`/`canceled` → 已结束
 *   - `chunking` + 无任务状态 → 保守视为进行中
 *     （继续轮询以获取真实状态，而不是直接宣称"已完成"）
 *
 *   上一轮"`chunking` 一律不算进行中"是**误判**，已修正。
 */
export function isProcessingStatus(
  status?: DocumentStatus | null,
  taskStatus?: CurrentTaskStatus,
): boolean {
  if (!status) return false;
  if (status === 'ready' || status === 'failed') return false;
  if (taskStatus === 'failed' || taskStatus === 'canceled') return false;
  if (taskStatus === 'succeeded') {
    // 成功但版本仍在 embedding：阶段七才可能推进，仍视为进行中
    return status === 'embedding';
  }
  return true;
}

export function docStatusTone(status: DocumentStatus, taskStatus?: CurrentTaskStatus): Tone {
  return docStatusDisplay(status, taskStatus).tone;
}

export function docStatusLabel(status: DocumentStatus, taskStatus?: CurrentTaskStatus): string {
  return docStatusDisplay(status, taskStatus).label;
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
  fallback_invalid_citations: '引用未通过合法性检查，回答已被拒绝或降级；不能视为有依据的结论。',
  fallback_mixed_citations: '部分引用未通过合法性检查，后端已标记安全降级。',
  fallback_uncited_answer: '本次回答未提供可核对的引用，不能视为已由资料证据支持。',
  fallback_no_evidence: '当前资料范围内没有检索到足够证据，无法给出有依据的回答。',
  retrieval_failed: '资料检索失败，本次未能获得可用证据。',
  scope_unconfirmed: '终态 done.scope 未提供或未确认，不能视为所选范围的结果。',
  scope_mismatch: '终态 scope 与用户请求不一致，不能视为所选范围的结果。',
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
