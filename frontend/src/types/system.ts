import type { HealthResponse } from '@/types/health';

/** 统计值缺失/null 表示未知或暂不可用；真实 0 必须保留为 0。 */
export type StatCount = number | null | undefined;

export interface SystemStats {
  semesters?: StatCount;
  courses?: StatCount;
  documents?: StatCount;
  document_versions?: StatCount;
  chunks?: StatCount;
  concepts?: StatCount;
  relations?: StatCount;
  sessions?: StatCount;
  messages?: StatCount;
  storage?: {
    documents_bytes?: StatCount;
    vector_count?: StatCount;
  } | null;
  today?: {
    llm_calls?: StatCount;
    total_tokens?: StatCount;
  } | null;
}

export interface SystemSettings {
  app_env?: 'development' | 'production';
  deepseek?: {
    configured?: boolean;
    key_masked?: string;
    base_url?: string;
    model?: string;
    timeout_seconds?: number;
    max_retries?: number;
  };
  embedding?: {
    model?: string;
    device?: 'cuda' | 'cpu';
    batch_size?: number;
    dim?: number;
  };
  retrieval?: {
    top_k_vector?: number;
    top_k_bm25?: number;
    top_n?: number;
    rrf_k?: number;
  };
  agent?: {
    max_tool_calls?: number;
    max_retries?: number;
    toolcall_mode?: 'auto' | 'native' | 'json' | 'rule';
  };
  limits?: {
    max_upload_mb?: number;
    daily_call_limit?: number;
  };
}

export type { HealthResponse };
