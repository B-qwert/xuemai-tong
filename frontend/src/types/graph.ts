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
/**
 * 预留 `overview` 作为未来全局概览根类型；root_id/其他参数尚未确认，
 * 本阶段不发起 overview 查询，也不把某门课程冒充全局概览。
 */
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
  confidence: number;
  judge_method?: JudgeMethod;
  has_evidence?: boolean;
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
    root_id: string;
    depth: number;
    node_count: number;
    edge_count: number;
    truncated: boolean;
    generated_at?: ISODateTime;
  };
}

export interface GraphQuery {
  root_type: GraphRootType;
  root_id: string;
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
  confidence?: number;
  direction?: 'in' | 'out';
}

export interface ConceptDetail extends Concept {
  semesters?: Array<{ id: string; name: string }>;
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
  semester: { id: string; name: string; start_date?: ISODate | null };
  courses: TimelineCourse[];
}

export interface ConceptTimeline {
  concept: { id: string; name: string };
  cross_semester: boolean;
  timeline: TimelineSemester[];
  total_occurrences: number;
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
  confidence: number;
  judge_method: JudgeMethod;
  cross_semester?: boolean;
  cross_course?: boolean;
  evidence?: RelationEvidence | null;
  created_at?: ISODateTime;
}
