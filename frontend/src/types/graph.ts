import type { ISODate, ISODateTime } from '@/types/api';
import type { ConceptCategory } from '@/types/graph-shared';

export type { ConceptCategory };

export type GraphNodeType = 'semester' | 'course' | 'document' | 'concept';
export type RelationType =
  | 'belongs_to_semester'
  | 'belongs_to_course'
  | 'appears_in'
  | 'related_to'
  | 'prerequisite_of'
  | 'applied_in'
  | 'evolves_to'
  | 'part_of';
export type JudgeMethod = 'cooccurrence' | 'embedding' | 'llm' | 'rule' | 'manual';
export type Category = ConceptCategory;
/** overview 是 OpenAPI 定义的全局概览根类型；此时 root_id 必须省略或为 null。 */
export type GraphRootType = GraphNodeType | 'overview';

export interface GraphNodeData {
  id: string;
  label: string;
  type: GraphNodeType;
  category?: Category | null;
  importance?: number | null;
  semester_span?: number | null;
  document_count?: number | null;
  semester_id?: string | null;
  semester_name?: string | null;
  color: string;
  size: number;
}

export interface GraphEdgeData {
  id: string;
  source: string;
  target: string;
  label?: string;
  type: RelationType;
  /** 结构/规则边可为 null，不能转换为 0 或可信度。 */
  confidence: number | null;
  judge_method?: JudgeMethod;
  has_evidence?: boolean;
  evidence?: RelationEvidence | null;
  /** GET /graph/relations/{relation_id} 使用的完整关系 ID；旧 Mock 可能未提供。 */
  relation_id?: string | null;
  /** 真实源的 directed 字段；related_to 必须 false，prerequisite_of 必须 true 且有证据。 */
  directed?: boolean | null;
  /** 仅先修边：当前返回图中 target 可沿先修方向回到 source，存在依赖环。 */
  cycle?: boolean;
  cross_semester?: boolean;
  cross_course?: boolean;
  line_style: 'solid' | 'dashed' | 'dotted';
  line_width?: number;
  color?: string;
}

export interface GraphResponse {
  elements: {
    nodes: Array<{ data: GraphNodeData }>;
    edges: Array<{ data: GraphEdgeData }>;
  };
  meta: {
    root_type: GraphRootType;
    root_id: string | null;
    depth: number;
    node_count: number;
    edge_count: number;
    truncated: boolean;
    generated_at?: ISODateTime;
  };
}

export interface GraphQuery {
  root_type: GraphRootType;
  root_id?: string | null;
  depth?: number;
  relation_types?: string;
  min_confidence?: number;
  max_nodes?: number;
  max_edges?: number;
  include_structural?: boolean;
}

export interface Concept {
  id: string;
  name: string;
  normalized_name: string;
  category?: Category | null;
  description?: string | null;
  semester_span?: number;
  document_count?: number;
  occurrence_count?: number;
  importance?: number;
  aliases?: string[];
}

export interface ConceptRelated {
  id: string;
  name: string;
  relation_type: RelationType;
  confidence?: number | null;
  direction?: 'in' | 'out';
}

export interface ConceptDetail extends Concept {
  semesters?: Array<{ id: string; name: string }>;
  /** 当前 READY 版本中该概念的真实子块证据定位。 */
  occurrences?: ConceptOccurrence[];
  related_concepts?: ConceptRelated[];
  created_at?: ISODateTime;
  updated_at?: ISODateTime;
}

export interface ConceptOccurrence {
  chunk_id: string;
  page?: number | null;
  section?: string | null;
  quote: string;
}

export interface TimelineDocument {
  document: { id: string; title: string };
  occurrences: ConceptOccurrence[];
}

export interface TimelineCourse {
  course: { id: string; name: string };
  documents: TimelineDocument[];
}

export interface TimelineSemester {
  semester: {
    id: string;
    name: string;
    start_date?: ISODate | null;
    end_date?: ISODate | null;
    academic_year?: string | null;
    term_no?: number | null;
  };
  courses: TimelineCourse[];
}

export interface TimelineEarliestObserved {
  [key: string]: unknown;
  semester?: { id?: string; name?: string; start_date?: ISODate | null } | string | null;
  semester_id?: string | null;
  semester_name?: string | null;
  name?: string | null;
  start_date?: ISODate | null;
  course?: { id?: string; name?: string } | string | null;
  document?: { id?: string; title?: string } | string | null;
  course_name?: string | null;
  document_title?: string | null;
  page_no?: number | null;
  chunk_id?: string | null;
  page?: number | null;
  quote?: string | null;
}

export interface ConceptTimeline {
  concept: { id: string; name: string };
  cross_semester: boolean;
  /** 后端限定为当前资料库/查询范围内最早观察到的证据，不是客观知识起源。 */
  earliest_observed?: string | TimelineEarliestObserved | null;
  timeline: TimelineSemester[];
  total_occurrences: number;
  scope_note?: string | null;
}

export interface RelationEvidence {
  chunk_id?: string;
  quote: string;
  document?: { id: string; title: string } | null;
  semester?: { id: string; name: string } | null;
  course?: { id: string; name: string } | null;
  page?: number | null;
}

export interface RelationDetail {
  id: string;
  source: { id: string; name: string; type?: string };
  target: { id: string; name: string; type?: string };
  relation_type: RelationType;
  confidence: number | null;
  directed?: boolean | null;
  judge_method: JudgeMethod;
  cross_semester?: boolean;
  cross_course?: boolean;
  evidence?: RelationEvidence | null;
  created_at?: ISODateTime;
  /** R7: only semantic_verified prerequisites count as confirmed edges. */
  verification_status?: 'semantic_verified' | 'legacy_unverified' | 'not_applicable';
}

export type PrerequisiteOutcome =
  | 'created'
  | 'updated'
  | 'unchanged'
  | 'reverse_conflict_kept_existing'
  | 'reverse_conflict_replaced_existing';

export interface PrerequisiteCreate {
  source_concept_id: string;
  target_concept_id: string;
  evidence_chunk_id: string;
  /** Optional human-selected exact sentence hint; server still gates it. */
  evidence_quote?: string | null;
  /** Explicit human confirmation is mandatory, but never replaces server verification. */
  human_confirmed: true;
}

export interface PrerequisiteAssessment {
  classification: 'prerequisite' | 'related_to' | 'unsupported';
  reason_code: string;
  direction: 'A_to_B' | 'B_to_A' | 'none';
  sentence?: string | null;
  evidence_strength?: number;
  llm_confidence?: number | null;
  final_confidence?: number | null;
  reason?: string;
}

export interface PrerequisiteMutationResponse {
  outcome: PrerequisiteOutcome;
  relation: RelationDetail;
  related_relation_id?: string | null;
  message: string;
  assessment?: PrerequisiteAssessment | null;
}
