/**
 * 后端契约类型定义。
 *
 * 唯一真相源：docs/contracts/openapi.yaml
 * 本文件只包含**阶段四已实现**的接口类型（健康检查）。
 * 其余接口类型将在对应功能开发时按契约补充。
 */

/** 组件状态枚举（与契约 ComponentStatus.status 一致） */
export type ComponentState = 'ok' | 'degraded' | 'error';

/** 整体状态枚举（与契约 HealthResponse.status 一致） */
export type OverallState = 'ok' | 'degraded';

/** 单个组件状态基类 */
export interface ComponentStatus {
  status: ComponentState;
  latency_ms: number | null;
}

/** 数据库组件状态 */
export interface DatabaseStatus extends ComponentStatus {
  tables?: number | null;
  initialized?: boolean;
}

/** 向量库组件状态 */
export interface VectorStoreStatus extends ComponentStatus {
  count?: number | null;
}

/** 向量模型组件状态 */
export interface EmbeddingModelStatus extends ComponentStatus {
  device?: string | null;
  model?: string | null;
  /** 向量维度：未实测时为 null，禁止前端假设为 1024 */
  dim?: number | null;
  provider?: string | null;
}

/** LLM 组件状态 */
export interface LLMStatus extends ComponentStatus {
  configured: boolean;
  /** 错误描述，不含密钥 */
  error?: string | null;
}

/** 健康检查响应（对应 GET /api/v1/health） */
export interface HealthResponse {
  status: OverallState;
  version: string;
  timestamp: string;
  components: {
    database: DatabaseStatus;
    vector_store: VectorStoreStatus;
    embedding_model: EmbeddingModelStatus;
    llm: LLMStatus;
  };
}
