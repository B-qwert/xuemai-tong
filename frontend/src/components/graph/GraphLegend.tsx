import { RELATION_META, NODE_TYPE_META, NODE_TYPES } from '@/utils/graph';
import type { RelationType } from '@/types/graph';

import styles from './GraphLegend.module.css';

/** 图例文字说明与画布样式一致：普通相关不画箭头，先修关系为橙色粗实线箭头。 */
export function GraphLegend(): React.ReactElement {
  const relations: RelationType[] = [
    'prerequisite_of',
    'related_to',
    'applied_in',
    'evolves_to',
    'part_of',
    'appears_in',
    'belongs_to_course',
    'belongs_to_semester',
  ];
  return (
    <div className={styles.legend}>
      <div>
        <h3>节点</h3>
        <ul className={styles.nodeList}>
          {NODE_TYPES.map((type) => (
            <li key={type}>
              <span
                className={`${styles.nodeShape} ${styles[`node_${type}`]}`}
                aria-hidden="true"
              />
              {NODE_TYPE_META[type].label}
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h3>关系</h3>
        <ul className={styles.relationList}>
          {relations.map((type) => (
            <li key={type} title={RELATION_META[type].description}>
              <span
                className={`${styles.edgeSample} ${styles[`edge_${type}`]} ${RELATION_META[type].directed ? styles.edgeDirected : styles.edgeUndirected}`}
                aria-hidden="true"
              />
              <span>{RELATION_META[type].label}</span>
            </li>
          ))}
        </ul>
      </div>
      <p className={styles.note}>
        橙色粗实线单向箭头才表示先修关系；普通相关为蓝色无箭头线，线型以后端 <code>line_style</code>{' '}
        字段为准。 节点形状与文字标签同时区分类型，不只依赖颜色。
      </p>
    </div>
  );
}
