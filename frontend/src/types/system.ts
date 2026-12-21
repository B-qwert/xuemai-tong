import type { HealthResponse } from '@/types/health';

export interface SystemStats {
  semesters: number;
  courses: number;
  documents: number;
  document_versions: number;
  chunks: number;
  concepts: number;
  relations: number;
  sessions: number;
  messages: number;
  storage?: {
    documents_bytes?: number;
    vector_count?: number;
  };
  today?: {
    llm_calls?: number;
    total_tokens?: number;
  };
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
