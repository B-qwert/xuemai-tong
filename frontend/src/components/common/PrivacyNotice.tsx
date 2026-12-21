import styles from './PrivacyNotice.module.css';

const HYBRID_STATEMENT =
  '本系统采用本地 Embedding + 云端 LLM 的混合架构。上传的原始文档保存在本机，向量化在本地完成；但在生成答案、识别意图与抽取知识关系时，与问题相关的检索片段会被发送至 DeepSeek API。因此本系统不是完全本地化的系统，也不提供完全的隐私保护。对隐私敏感的课程资料，用户应自行评估是否上传。';

/** docs/architecture/02-system-architecture.md §9.7 的七条声明，界面不缩写、不改写。 */
const PRIVACY_POINTS = [
  '原始文档与向量库仅存储在本机，不上传至任何第三方存储。',
  'Embedding 在本地完成，不产生云端 Embedding 调用，不需要 Embedding API Key。',
  '生成答案与知识抽取时，检索片段会发送至 DeepSeek API。',
  '系统不采集用户身份、位置、设备指纹。',
  '系统不提供端到端加密；本机磁盘上的数据为明文，依赖操作系统账户安全。',
  '用户应在使用前确认所上传资料不包含他人隐私或受保密协议约束的内容。',
  '比赛演示使用的数据应为自制或已脱敏的样例数据。',
];

interface PrivacyNoticeProps {
  dense?: boolean;
}

export function PrivacyNotice({ dense = false }: PrivacyNoticeProps): React.ReactElement {
  return (
    <div className={dense ? styles.dense : undefined}>
      <p className={styles.lead}>{HYBRID_STATEMENT}</p>
      <ol className={styles.points} aria-label="隐私与合规声明">
        {PRIVACY_POINTS.map((point) => (
          <li key={point}>{point}</li>
        ))}
      </ol>
    </div>
  );
}
