/**
 * 概览页（/dashboard）。
 *
 * 阶段四：展示工程初始化状态 + 后端连接状态。
 * 隐私提示与系统状态在此常驻（因 /settings 降为 P1）。
 */

import { useEffect } from 'react';
import { Alert, Button, Card, Col, Row, Space, Statistic, Tag, Typography } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';

import { HealthCard } from '@/components/HealthCard';
import { useHealthStore } from '@/stores/healthStore';
import { APP_NAME } from '@/config';

const { Title, Paragraph, Text } = Typography;

/** 阶段四完成项（如实列出，不含未实现功能） */
const COMPLETED = [
  '后端工程初始化（FastAPI + uv + Python 3.12）',
  '前端工程初始化（React 19 + Vite + TypeScript + Ant Design）',
  '配置模块（Pydantic Settings，支持 .env）',
  '健康检查接口（GET /api/v1/health）',
  '基础测试与代码规范（pytest / Ruff / ESLint / Vitest）',
  '安全配置（.gitignore / .env.example / .dockerignore）',
  'AI 开发规范（AGENTS.md）与协作指南（CONTRIBUTING.md）',
];

/** 尚未实现（必须如实标注） */
const NOT_IMPLEMENTED = [
  '数据库表结构（18 张表）',
  '文档上传与解析入库',
  'Embedding 向量化（Ollama 已部署，项目侧未接入）',
  'BM25 + 向量 + RRF 混合检索',
  'DeepSeek 问答与引用溯源',
  'LangGraph 智能体与工具调用',
  '知识图谱与概念时间线',
  '登录注册与多用户隔离（P1）',
  'Docker 容器化部署（P1）',
];

export function DashboardPage(): React.ReactElement {
  const { data, error, loading, refresh } = useHealthStore();

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Title level={3} style={{ marginBottom: 4 }}>
          {APP_NAME}
        </Title>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          阶段四：GitHub 与工程初始化 · 当前仅完成工程骨架，业务功能尚未开发
        </Paragraph>
      </div>

      <Alert
        type="warning"
        showIcon
        message="隐私说明（必读）"
        description={
          <Text>
            本系统采用<Text strong>本地向量化 + 云端大模型</Text>
            的混合架构。原始文档与向量索引仅存储在本机，向量化在本地完成。但在生成答案、识别意图与抽取知识关系时，
            <Text strong>与问题相关的检索片段会被发送至 DeepSeek API</Text>
            。因此本系统<Text strong>不是完全本地化的系统，也不提供完全的隐私保护</Text>
            。包含他人隐私、商业秘密或受保密协议约束的资料请勿上传。
          </Text>
        }
      />

      <Row gutter={16}>
        <Col xs={24} lg={14}>
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Card
              title="后端连接状态"
              size="small"
              extra={
                <Button
                  size="small"
                  icon={<ReloadOutlined />}
                  loading={loading}
                  onClick={() => void refresh()}
                >
                  刷新
                </Button>
              }
            >
              <HealthCard data={data} error={error} loading={loading} />
            </Card>

            <Card title="工程初始化进度" size="small">
              <Row gutter={16}>
                <Col span={8}>
                  <Statistic title="已完成检查项" value={COMPLETED.length} suffix="项" />
                </Col>
                <Col span={8}>
                  <Statistic title="未实现功能" value={NOT_IMPLEMENTED.length} suffix="项" />
                </Col>
                <Col span={8}>
                  <Statistic
                    title="后端状态"
                    value={data?.status === 'ok' ? '就绪' : data ? '部分就绪' : '未连接'}
                    valueStyle={{ fontSize: 20 }}
                  />
                </Col>
              </Row>
            </Card>
          </Space>
        </Col>

        <Col xs={24} lg={10}>
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Card title="✅ 本阶段已完成" size="small">
              <ul style={{ paddingLeft: 20, margin: 0 }}>
                {COMPLETED.map((item) => (
                  <li key={item} style={{ marginBottom: 4 }}>
                    <Text style={{ fontSize: 13 }}>{item}</Text>
                  </li>
                ))}
              </ul>
            </Card>

            <Card title="⏳ 尚未实现" size="small">
              <ul style={{ paddingLeft: 20, margin: 0 }}>
                {NOT_IMPLEMENTED.map((item) => (
                  <li key={item} style={{ marginBottom: 4 }}>
                    <Text type="secondary" style={{ fontSize: 13 }}>
                      {item}
                    </Text>
                  </li>
                ))}
              </ul>
            </Card>
          </Space>
        </Col>
      </Row>

      <Card size="small" title="技术栈（已确定，不得擅自更换）">
        <Space wrap size={[8, 8]}>
          {[
            'React 19',
            'TypeScript',
            'Vite',
            'Ant Design 5',
            'React Router',
            'Zustand',
            'Axios',
            'Python 3.12',
            'uv',
            'FastAPI',
            'SQLAlchemy 2.x',
            'SQLite',
            'pypdf',
            'rank-bm25',
            'jieba',
            'Ollama（Qwen3-Embedding-0.6B）',
            'DeepSeek API',
          ].map((tech) => (
            <Tag key={tech}>{tech}</Tag>
          ))}
        </Space>
      </Card>
    </Space>
  );
}
