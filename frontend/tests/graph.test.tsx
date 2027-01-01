/** 图谱转换、普通相关/有向先修区分、图例文字与概念跨学期时间线。 */

import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';

import { ConceptTimelineDrawer } from '@/components/graph/ConceptTimelineDrawer';
import { GraphLegend } from '@/components/graph/GraphLegend';
import type { GraphEdgeData, GraphNodeData, GraphResponse } from '@/types/graph';
import { NODE_TYPE_META, adaptGraphResponse, relationDirection } from '@/utils/graph';

function graphOf(nodes: GraphNodeData[], edges: GraphEdgeData[]): GraphResponse {
  return {
    elements: {
      nodes: nodes.map((data) => ({ data })),
      edges: edges.map((data) => ({ data })),
    },
    meta: {
      root_type: 'concept',
      root_id: 'A',
      depth: 2,
      node_count: nodes.length,
      edge_count: edges.length,
      truncated: false,
    },
  };
}

describe('图谱数据转换', () => {
  it('区分普通相关、无证据先修与有证据先修，缺证据或悬空端点不渲染', () => {
    const graph = graphOf(
      [
        { id: 'A', label: 'A', type: 'concept', color: '#1890ff', size: 40 },
        { id: 'B', label: 'B', type: 'concept', color: '#1890ff', size: 40 },
        { id: 'D', label: 'D', type: 'document', color: '#13c2c2', size: 36 },
      ],
      [
        {
          id: 'rel-related',
          source: 'A',
          target: 'B',
          type: 'related_to',
          confidence: 0.75,
          has_evidence: true,
          line_style: 'dashed',
          color: '#1890ff',
        },
        {
          id: 'rel-prereq-ok',
          source: 'B',
          target: 'A',
          type: 'prerequisite_of',
          confidence: 0.85,
          has_evidence: true,
          line_style: 'solid',
        },
        {
          id: 'rel-prereq-no-evidence',
          source: 'A',
          target: 'D',
          type: 'prerequisite_of',
          confidence: 0.9,
          has_evidence: false,
          line_style: 'solid',
        },
        {
          id: 'rel-dangling',
          source: 'A',
          target: 'MISSING',
          type: 'related_to',
          confidence: 0.5,
          line_style: 'solid',
        },
      ],
    );
    const adapted = adaptGraphResponse(graph);
    const edges = adapted.elements.filter((item) => item.group === 'edges');
    const related = edges.find((item) => item.data.id === 'rel-related');
    const prerequisite = edges.find((item) => item.data.id === 'rel-prereq-ok');
    expect(edges).toHaveLength(2);
    expect(adapted.droppedUnevidencedPrerequisiteIds).toEqual(['rel-prereq-no-evidence']);
    expect(adapted.droppedDanglingEdgeIds).toEqual(['rel-dangling']);
    expect(adapted.warnings.join(' ')).toContain('缺少原文证据');
    expect(adapted.warnings.join(' ')).toContain('端点不在当前节点范围');

    expect(related?.data.direction).toBe('undirected');
    expect(related?.classes).toContain('edge-undirected');
    expect(related?.classes).not.toContain('edge-directed');
    expect(related?.data.line_style).toBe('dashed');

    expect(prerequisite?.data.direction).toBe('directed');
    expect(prerequisite?.classes).toContain('edge-directed');
    expect(prerequisite?.data.line_style).toBe('solid');
    expect(prerequisite?.data.color).toBe('#d46b08');
  });

  it('关系方向函数：related_to 永不升级为先修，prerequisite_of 必须 has_evidence=true', () => {
    expect(relationDirection('related_to', true)).toBe('undirected');
    expect(relationDirection('related_to', false)).toBe('undirected');
    expect(relationDirection('prerequisite_of', true)).toBe('directed');
    expect(relationDirection('prerequisite_of', false)).toBe('invalid');
    expect(relationDirection('prerequisite_of', undefined)).toBe('invalid');
    expect(relationDirection('applied_in', true)).toBe('directed');
  });

  it('不同节点类型使用不同形状；缺失可选字段仍可转换', () => {
    expect(NODE_TYPE_META.semester.shape).toBe('diamond');
    expect(NODE_TYPE_META.course.shape).toBe('round-rectangle');
    expect(NODE_TYPE_META.document.shape).toBe('rectangle');
    expect(NODE_TYPE_META.concept.shape).toBe('ellipse');
    const graph = graphOf(
      [
        { id: 'S', label: '学期', type: 'semester', color: '#722ed1', size: 50 },
        { id: 'C', label: '课程', type: 'course', color: '#52c41a', size: 50 },
      ],
      [
        {
          id: 'e',
          source: 'C',
          target: 'S',
          type: 'belongs_to_semester',
          confidence: 1,
          line_style: 'solid',
        },
      ],
    );
    const adapted = adaptGraphResponse(graph);
    expect(adapted.elements).toHaveLength(3);
    expect(adapted.elements.find((item) => item.data.id === 'e')?.data.direction).toBe(
      'undirected',
    );
  });
});

describe('图例与文字说明', () => {
  it('图例明确写出先修有向、普通相关无向，并提供节点文字标签', () => {
    render(<GraphLegend />);
    expect(screen.getByText('先修')).toBeInTheDocument();
    expect(screen.getByText('普通相关')).toBeInTheDocument();
    expect(
      screen.getByText('橙色箭头表示“先修”，并且有原文依据；蓝色连线表示相关或其他关联。'),
    ).toBeInTheDocument();
    expect(screen.getByText('知识概念')).toBeInTheDocument();
    expect(screen.getByText('资料')).toBeInTheDocument();
  });
});

describe('ConceptTimelineDrawer 跨学期知识脉络', () => {
  it('按学期升序展示首次出现、后续复现、来源摘要与关联资料链接', async () => {
    render(
      <MemoryRouter>
        <ConceptTimelineDrawer
          open
          conceptId="cpt_9f3a2b1c4d5e6f70"
          conceptName="梯度下降"
          onClose={() => undefined}
        />
      </MemoryRouter>,
    );
    expect(await screen.findByText('跨学期时间线 · 梯度下降')).toBeInTheDocument();
    expect(await screen.findByText('跨学期出现')).toBeInTheDocument();
    expect(
      await screen.findByText('在当前的资料范围内，暂时无法确定它最早出现的学期。'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        '这里只表示知识点在哪些学期、课程和资料中出现过，不代表它们之间存在先后或先修关系。先修关系需要在图谱里查看原文依据。',
      ),
    ).toBeInTheDocument();
    const headings = await screen.findAllByRole('heading', { level: 4 });
    expect(headings.map((item) => item.textContent)).toEqual([
      '2024-2025学年第一学期',
      '2025-2026学年第一学期',
    ]);
    expect(screen.getByText('目前可确认的最早记录')).toBeInTheDocument();
    expect(
      screen.getByText(/梯度下降法是最基础的一阶迭代优化方法，其更新规则为/),
    ).toBeInTheDocument();
    expect(screen.getByText(/在训练神经网络时，我们通常使用梯度下降的变体/)).toBeInTheDocument();
    const docLink = screen.getByRole('link', { name: '打开资料 最优化方法讲义' });
    expect(docLink).toHaveAttribute('href', '/library/documents/doc_01HQ0000000000000000010');
    expect(screen.getByText('以下时间线来自示例数据，不是你的真实资料。')).toBeInTheDocument();
    expect(screen.getByText('第 18 页')).toBeInTheDocument();
    expect(screen.getByText('第 42 页')).toBeInTheDocument();
    expect(screen.queryByText(/可信度/)).not.toBeInTheDocument();
  }, 15000);

  it('概念不存在时显示错误状态，不编造时间线', async () => {
    render(
      <MemoryRouter>
        <ConceptTimelineDrawer open conceptId="cpt_not_exist" onClose={() => undefined} />
      </MemoryRouter>,
    );
    expect(await screen.findByText('时间线加载失败')).toBeInTheDocument();
    expect(screen.getAllByText(/CONCEPT_NOT_FOUND/).length).toBeGreaterThan(0);
    await waitFor(() =>
      expect(screen.queryByText('目前可确认的最早记录')).not.toBeInTheDocument(),
    );
  });
});
