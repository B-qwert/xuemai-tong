import styles from './PrivacyFooter.module.css';

export function PrivacyFooter(): React.ReactElement {
  return (
    <p className={styles.footerText}>
      资料保存在本机；提问时，<strong>问题与相关片段会发送给 DeepSeek</strong>{' '}
      用于生成回答。请勿上传隐私或未获授权的资料。
    </p>
  );
}
