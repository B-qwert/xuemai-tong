import styles from './PrivacyNotice.module.css';

const SUMMARY =
  '你的原始资料保存在这台电脑上。提问和整理知识时，问题以及相关资料片段会发送给 DeepSeek 用于生成回答。请不要上传隐私、商业秘密或未获授权的资料。';

const HYBRID_STATEMENT =
  '原始文档与本地索引保存在本机，资料理解和向量化在本机完成；但生成答案、识别意图与整理知识关系时，与问题相关的资料片段会发送至 DeepSeek API。因此本系统不是完全本地化系统，也不提供完全隐私保护。';

/** 详细说明默认折叠，保留完整合规信息，不打扰首次使用。 */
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
      <p className={styles.lead}>{SUMMARY}</p>
      <details className={styles.details}>
        <summary>了解更多隐私说明</summary>
        <p className={styles.detailLead}>{HYBRID_STATEMENT}</p>
        <ol className={styles.points} aria-label="隐私与合规声明">
          {PRIVACY_POINTS.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ol>
      </details>
    </div>
  );
}
