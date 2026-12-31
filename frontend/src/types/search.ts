/** 知识检索请求/响应类型（真实接口契约第二轮交接，独立于共享 OpenAPI 文件）。 */

import type { DocType } from '@/types/library';

export type SearchMode = 'vector' | 'bm25' | 'hybrid';
export type SearchHitSource = 'vector' | 'bm25';

export interface SearchRequest {
  query: string;
  semester_ids?: string[] | null;
  course_ids?: string[] | null;
  doc_types?: DocType[] | null;
  top_n?: number;
  /** 旧字段；mode 存在时优先使用 mode。 */
  use_hybrid?: boolean;
  mode?: SearchMode;
  include_history?: boolean;
  version_ids?: string[] | null;
  expand_semesters?: boolean;
  rrf_k?: number;
}

export interface SearchFiltersApplied {
  semester_ids?: string[] | null;
  course_ids?: string[] | null;
  doc_types?: DocType[] | null;
}

export interface SearchTiming {
  preprocess_ms?: number;
  vector_ms?: number;
  bm25_ms?: number;
  fusion_ms?: number;
  total_ms?: number;
}

export interface SearchResultItem {
  chunk_id: string;
  parent_id?: string | null;
  content: string;
  context?: string | null;
  cosine_similarity?: number | null;
  cosine_distance?: number | null;
  /** 可为负、无上界；不是可信度，也不能用 >0 判断证据有效。 */
  bm25_score?: number | null;
  /** RRF 排名融合分，不是概率/相似度/可信度。 */
  rrf_score: number;
  vector_rank?: number | null;
  bm25_rank?: number | null;
  hit_sources: SearchHitSource[];
  semester?: { id: string; name: string };
  course?: { id: string; name: string };
  document?: { id: string; title: string };
  version?: { id: string; version_no: number };
  page?: number | null;
  page_end?: number | null;
  location_precision?: string;
  location_reason?: string | null;
  section?: string | null;
  doc_type?: DocType;
}

export interface SearchResponse {
  query: string;
  results: SearchResultItem[];
  total: number;
  filters_applied?: SearchFiltersApplied;
  timing?: SearchTiming;
}
