import styles from './PrivacyFooter.module.css';

export function PrivacyFooter(): React.ReactElement {
  return (
    <p className={styles.footerText}>
      本系统采用本地 Embedding + 云端 LLM 混合架构。原始文档存于本机，
      <strong>与问题相关的检索片段会发送至 DeepSeek API</strong>
      ；不是完全本地化系统，也不提供完全隐私保护。默认演示使用自制或已脱敏的样例数据。
    </p>
  );
}
