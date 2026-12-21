/**
 * Cytoscape.js 画布封装：初始化、销毁、缩放、拖动、选中高亮。
 * 只渲染 adaptGraphResponse 转换后的后端数据；不在前端生成概念或边。
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Tooltip } from 'antd';
import cytoscape, { type Core, type StylesheetJson } from 'cytoscape';
import { Maximize2, ZoomIn, ZoomOut } from 'lucide-react';

import type { GraphResponse } from '@/types/graph';
import { adaptGraphResponse, GRAPH_STYLESHEET } from '@/utils/graph';

import styles from './GraphCanvas.module.css';

interface GraphCanvasProps {
  graph: GraphResponse;
  selectedNodeId?: string | null;
  selectedEdgeId?: string | null;
  highlightIds?: string[];
  compact?: boolean;
  ariaLabel?: string;
  onNodeSelect: (id: string) => void;
  onEdgeSelect: (id: string) => void;
  onBackgroundTap?: () => void;
}

export function GraphCanvas({
  graph,
  selectedNodeId = null,
  selectedEdgeId = null,
  highlightIds = [],
  compact = false,
  ariaLabel = '知识脉络图谱',
  onNodeSelect,
  onEdgeSelect,
  onBackgroundTap,
}: GraphCanvasProps): React.ReactElement {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const onNodeRef = useRef(onNodeSelect);
  const onEdgeRef = useRef(onEdgeSelect);
  const onBackgroundRef = useRef(onBackgroundTap);
  const [renderError, setRenderError] = useState<string | null>(null);
  const [zoomPercent, setZoomPercent] = useState(100);
  const adapted = useMemo(() => adaptGraphResponse(graph), [graph]);

  useEffect(() => {
    onNodeRef.current = onNodeSelect;
    onEdgeRef.current = onEdgeSelect;
    onBackgroundRef.current = onBackgroundTap;
  }, [onNodeSelect, onEdgeSelect, onBackgroundTap]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    setRenderError(null);
    let cy: Core | null = null;
    try {
      cy = cytoscape({
        container,
        elements: adapted.elements,
        style: GRAPH_STYLESHEET as StylesheetJson,
        minZoom: 0.3,
        maxZoom: 3,
        hideEdgesOnViewport: true,
        layout: {
          name: 'cose',
          animate: false,
          fit: true,
          padding: compact ? 22 : 42,
          randomize: false,
          idealEdgeLength: compact ? 72 : 122,
          nodeRepulsion: () => (compact ? 3800 : 6500),
          componentSpacing: compact ? 42 : 70,
        },
      });
    } catch (error) {
      console.error(
        '[GraphCanvas] Cytoscape 初始化失败',
        error instanceof Error ? error.message : 'unknown',
      );
      setRenderError('图谱画布初始化失败，请刷新重试。');
      return;
    }
    cyRef.current = cy;
    // 大画布上自动 fit 会把节点放得过大、标签互相遮挡；限制“自动适应”的放大倍数，
    // 手动缩放仍可继续放大。
    const autoCap = compact ? 1.05 : 1.45;
    if (cy.zoom() > autoCap) {
      cy.zoom({
        level: autoCap,
        renderedPosition: { x: container.clientWidth / 2, y: container.clientHeight / 2 },
      });
      cy.center(cy.elements());
    }
    setZoomPercent(Math.round(cy.zoom() * 100));

    const handleNode = (event: cytoscape.EventObject): void => {
      onNodeRef.current(event.target.id());
    };
    const handleEdge = (event: cytoscape.EventObject): void => {
      onEdgeRef.current(event.target.id());
    };
    const handleBackground = (event: cytoscape.EventObject): void => {
      if (event.target === cy) onBackgroundRef.current?.();
    };
    const handleZoom = (): void => {
      if (cy) setZoomPercent(Math.round(cy.zoom() * 100));
    };
    cy.on('tap', 'node', handleNode);
    cy.on('tap', 'edge', handleEdge);
    cy.on('tap', handleBackground);
    cy.on('zoom', handleZoom);

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        if (!cyRef.current) return;
        cyRef.current.resize();
      });
      observer.observe(container);
    }

    return () => {
      observer?.disconnect();
      cy?.removeListener('tap', handleNode);
      cy?.removeListener('tap', handleEdge);
      cy?.removeListener('tap', handleBackground);
      cy?.removeListener('zoom', handleZoom);
      cy?.destroy();
      cyRef.current = null;
    };
    // adapted.elements 与 graph 同步派生；compact 只影响布局参数。
  }, [adapted.elements, compact]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements().removeClass('selected highlighted dimmed');
      for (const id of highlightIds) {
        cy.getElementById(id).addClass('highlighted');
      }
      if (selectedNodeId) {
        const node = cy.getElementById(selectedNodeId);
        if (node.length > 0) {
          node.addClass('selected');
          cy.elements().not(node.closedNeighborhood()).addClass('dimmed');
        }
      }
      if (selectedEdgeId) {
        const edge = cy.getElementById(selectedEdgeId);
        if (edge.length > 0) edge.addClass('selected');
      }
    });
  }, [selectedNodeId, selectedEdgeId, highlightIds, graph]);

  const zoomBy = (factor: number): void => {
    const cy = cyRef.current;
    const container = containerRef.current;
    if (!cy || !container) return;
    const next = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), cy.zoom() * factor));
    cy.zoom({
      level: next,
      renderedPosition: { x: container.clientWidth / 2, y: container.clientHeight / 2 },
    });
    setZoomPercent(Math.round(next * 100));
  };

  const fit = (): void => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.fit(cy.elements(), compact ? 16 : 34);
    const autoCap = compact ? 1.05 : 1.45;
    const container = containerRef.current;
    if (container && cy.zoom() > autoCap) {
      cy.zoom({
        level: autoCap,
        renderedPosition: { x: container.clientWidth / 2, y: container.clientHeight / 2 },
      });
      cy.center(cy.elements());
    }
    setZoomPercent(Math.round(cy.zoom() * 100));
  };

  return (
    <div className={styles.wrapper}>
      {renderError && (
        <div className={styles.error} role="alert">
          {renderError}
        </div>
      )}
      {adapted.warnings.length > 0 && (
        <div className={styles.warnings} role="status">
          {adapted.warnings.join(' ')}
        </div>
      )}
      <div
        ref={containerRef}
        className={styles.canvas}
        role="img"
        aria-label={`${ariaLabel}：${graph.elements.nodes.length} 个节点、${graph.elements.edges.length} 条关系。可拖动、滚轮缩放，文字版见下方列表。`}
      />
      {!compact && (
        <div className={styles.controls} role="toolbar" aria-label="图谱缩放控制">
          <Tooltip title="放大">
            <Button
              shape="circle"
              size="small"
              icon={<ZoomIn size={15} aria-hidden="true" />}
              aria-label="放大图谱"
              onClick={() => zoomBy(1.2)}
            />
          </Tooltip>
          <span className={styles.zoomText} aria-live="polite">
            {zoomPercent}%
          </span>
          <Tooltip title="缩小">
            <Button
              shape="circle"
              size="small"
              icon={<ZoomOut size={15} aria-hidden="true" />}
              aria-label="缩小图谱"
              onClick={() => zoomBy(1 / 1.2)}
            />
          </Tooltip>
          <Tooltip title="适应画布">
            <Button
              shape="circle"
              size="small"
              icon={<Maximize2 size={14} aria-hidden="true" />}
              aria-label="适应图谱画布"
              onClick={fit}
            />
          </Tooltip>
        </div>
      )}
    </div>
  );
}
