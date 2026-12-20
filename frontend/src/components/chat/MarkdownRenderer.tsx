/**
 * 安全 Markdown 渲染：
 * - 不启用原始 HTML（skipHtml），不执行用户资料或模型回答里的脚本；
 * - 仅允许 http/https 链接，外链带 noopener noreferrer；
 * - 不加载 Markdown 图片，避免不可信远程资源；
 * - 引用编号来自后端 citations，缺失引用以可见的异常状态呈现，不补造引用。
 */

import ReactMarkdown, { type Components } from 'react-markdown';
import type { ReactNode } from 'react';
import { useMemo } from 'react';

import type { CitationSummary } from '@/types/chat';

import styles from './MarkdownRenderer.module.css';

interface MdNode {
  type?: string;
  value?: string;
  url?: string;
  children?: MdNode[];
}

const SKIP_TYPES = new Set([
  'code',
  'inlineCode',
  'html',
  'link',
  'linkReference',
  'image',
  'imageReference',
]);

function markCitationMarkers(node: MdNode): void {
  if (!node.children || (node.type && SKIP_TYPES.has(node.type))) return;
  const next: MdNode[] = [];
  for (const child of node.children) {
    if (child.type === 'text' && typeof child.value === 'string' && /\[\d+\]/.test(child.value)) {
      const pieces = child.value.split(/(\[\d+\])/g);
      for (const piece of pieces) {
        const match = /^\[(\d+)\]$/.exec(piece);
        if (match?.[1]) {
          next.push({
            type: 'link',
            url: `citation://${Number(match[1])}`,
            children: [{ type: 'text', value: match[1] }],
          });
        } else if (piece) {
          next.push({ type: 'text', value: piece });
        }
      }
    } else {
      markCitationMarkers(child);
      next.push(child);
    }
  }
  node.children = next;
}

/** 极简 remark 插件：把文本节点中的 [n] 换成内部 citation:// 链接，不触碰代码块/行内代码。 */
function remarkCitationMarkers(): (tree: unknown) => void {
  return (tree: unknown) => {
    markCitationMarkers(tree as MdNode);
  };
}

const SAFE_LINK = /^https?:\/\//i;
const CITATION_LINK = /^citation:\/\/(\d+)$/;

interface MarkdownRendererProps {
  content: string;
  citations?: CitationSummary[];
  streaming?: boolean;
  onCitationClick?: (citation: CitationSummary) => void;
}

export function MarkdownRenderer({
  content,
  citations = [],
  streaming = false,
  onCitationClick,
}: MarkdownRendererProps): React.ReactElement {
  // 保持自定义组件类型稳定：答案 delta 更新、右侧抽屉打开等无关重渲染
  // 不应卸载并重建引用按钮（否则焦点/点击目标会丢失）。
  const components = useMemo<Components>(
    () => ({
      a: ({ href, children }: { href?: string; children?: ReactNode }) => {
        const marker = href ? CITATION_LINK.exec(href) : null;
        if (marker?.[1]) {
          const index = Number(marker[1]);
          const citation = citations.find((item) => item.citation_index === index);
          if (citation) {
            return (
              <button
                type="button"
                className={styles.citationBadge}
                aria-label={`查看引用 ${index}：${citation.document_title}`}
                title={`引用 ${index}：${citation.document_title}`}
                onClick={() => onCitationClick?.(citation)}
              >
                [{index}]
              </button>
            );
          }
          return (
            <span
              className={`${styles.citationMissing} ${streaming ? styles.citationPending : ''}`}
              role="img"
              aria-label={streaming ? `引用 ${index} 尚未确认` : `引用 ${index} 缺失`}
              title={
                streaming
                  ? '引用数据尚未到达；若回答结束后仍缺失，将按引用缺失提示处理。'
                  : '引用缺失：回答中的编号在后端引用列表中没有对应项。'
              }
            >
              [{index}?]
            </span>
          );
        }
        if (href && SAFE_LINK.test(href)) {
          return (
            <a href={href} target="_blank" rel="noopener noreferrer nofollow">
              {children}
            </a>
          );
        }
        return <span>{children}</span>;
      },
      img: ({ alt }: { alt?: string }) => (
        <span className={styles.imagePlaceholder}>[未加载图片{alt ? `：${alt}` : ''}]</span>
      ),
      code: ({ className, children }: { className?: string; children?: ReactNode }) => {
        const match = /language-([\w-]+)/.exec(className ?? '');
        return (
          <code className={className} data-language={match?.[1]}>
            {children}
          </code>
        );
      },
    }),
    [citations, streaming, onCitationClick],
  );

  return (
    <div className={styles.markdown}>
      <ReactMarkdown
        skipHtml
        remarkPlugins={[remarkCitationMarkers]}
        urlTransform={(url) => {
          if (CITATION_LINK.test(url) || SAFE_LINK.test(url)) return url;
          return '';
        }}
        components={components}
      >
        {content}
      </ReactMarkdown>
      {streaming && <span className={styles.cursor} aria-hidden="true" />}
    </div>
  );
}
