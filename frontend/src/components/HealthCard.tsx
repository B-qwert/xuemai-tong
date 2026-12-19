/**
 * 健康状态展示组件。
 *
 * ★ 诚实展示原则：
 * - degraded / error 必须显式标注，不得用绿色伪装
 * - 未配置 Key 时明确说明"LLM 未配置"，而不是"正常"
 * - 不显示任何密钥内容
 */

import { Alert, Badge, Card, Descriptions, Space, Tag, Typography } from 'antd';

import type { ComponentState, HealthResponse } from '@/types/health';
import type { ApiError } from '@/api/client';

const { Text } = Typography;

/** 组件状态 → 中文标签与颜色 */
const STATE_META: Record<ComponentState, { text: string; color: string }> = {
  ok: { text: '正常', color: 'green' },
  degraded: { text: '未就绪', color: 'orange' },
  error: { text: '异常', color: 'red' },
};

function StateTag({ state }: { state: ComponentState }): React.ReactElement {
  const meta = STATE_META[state];
  return <Tag color={meta.color}>{meta.text}</Tag>;
}

interface HealthCardProps {
  data: HealthResponse | null;
  error: ApiError | null;
  loading: boolean;
}

export function HealthCard({ data, error, loading }: HealthCardProps): React.ReactElement {
  if (error) {
    return (
      <Card title="后端连接状态" size="small">
        <Alert
          type="error"
          showIcon
          message="无法连接后端服务"
          description={
            <Space direction="vertical" size={2}>
              <Text code>{error.code}</Text>
              <Text type="secondary">{error.message}</Text>
              <Text type="secondary">
                请确认后端已启动：<Text code>uv run uvicorn app.main:app --host 127.0.0.1 --port 8000</Text>
              </Text>
            </Space>
          }
        />
      </Card>
    );
  }

  if (!data) {
    return (
      <Card title="后端连接状态" size="small" loading={loading}>
        <Text type="secondary">正在检查…</Text>
      </Card>
    );
  }

  const { components } = data;

  return (
    <Card
      title="后端连接状态"
      size="small"
      extra={
        <Badge
          status={data.status === 'ok' ? 'success' : 'warning'}
          text={data.status === 'ok' ? '全部就绪' : '部分未就绪'}
        />
      }
    >
      <Descriptions column={1} size="small" bordered>
        <Descriptions.Item label="数据库">
          <Space>
            <StateTag state={components.database.status} />
            <Text type="secondary">
              {components.database.latency_ms != null ? `${components.database.latency_ms} ms` : '—'}
            </Text>
            {components.database.initialized === false && (
              <Text type="secondary">（表未创建）</Text>
            )}
          </Space>
        </Descriptions.Item>

        <Descriptions.Item label="向量库">
          <Space>
            <StateTag state={components.vector_store.status} />
            <Text type="secondary">
              {components.vector_store.count != null
                ? `${components.vector_store.count} 条向量`
                : '未安装 chromadb'}
            </Text>
          </Space>
        </Descriptions.Item>

        <Descriptions.Item label="向量模型">
          <Space>
            <StateTag state={components.embedding_model.status} />
            <Text type="secondary">
              {components.embedding_model.model ?? '—'}
              {components.embedding_model.provider
                ? ` · ${components.embedding_model.provider}`
                : ''}
              {components.embedding_model.dim != null
                ? ` · ${components.embedding_model.dim} 维`
                : ' · 维度待实测'}
            </Text>
          </Space>
        </Descriptions.Item>

        <Descriptions.Item label="大模型">
          <Space>
            <StateTag state={components.llm.status} />
            <Text type="secondary">
              {components.llm.configured ? '已配置密钥' : '未配置 DEEPSEEK_API_KEY'}
            </Text>
          </Space>
        </Descriptions.Item>
      </Descriptions>

      <Alert
        style={{ marginTop: 12 }}
        type="info"
        showIcon
        message="当前为阶段四工程初始化状态"
        description="数据库表、向量库、Embedding 调用与 LLM 均尚未启用，因此整体状态为 degraded。这是预期状态，不是故障。"
      />
    </Card>
  );
}
