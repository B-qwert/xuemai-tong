import { Button, Input } from 'antd';
import { SendHorizontal, Square } from 'lucide-react';
import type { KeyboardEvent } from 'react';

import styles from './ChatInput.module.css';

interface ChatInputProps {
  value: string;
  onChange: (value: string) => void;
  onSend: (question: string) => void;
  onStop: () => void;
  streaming: boolean;
  disabled?: boolean;
  /** 仅禁用发送（仍允许编辑草稿）；例如显式历史范围未选择任何版本。 */
  sendDisabled?: boolean;
  hint?: string;
}

export function ChatInput({
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  disabled = false,
  sendDisabled = false,
  hint,
}: ChatInputProps): React.ReactElement {
  const locked = disabled || streaming;
  const canSend = !locked && !sendDisabled && value.trim().length > 0 && value.length <= 1000;

  const submit = (): void => {
    if (!canSend) return;
    onSend(value.trim());
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  return (
    <div className={styles.wrapper}>
      <div className={styles.inputRow}>
        <Input.TextArea
          aria-label="输入学习问题"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="输入你想追问的学习问题，例如：梯度下降最早是在哪门课学的？"
          autoSize={{ minRows: 2, maxRows: 5 }}
          maxLength={1000}
          disabled={locked}
          className={styles.input}
        />
        {streaming ? (
          <Button
            danger
            icon={<Square size={14} fill="currentColor" aria-hidden="true" />}
            onClick={onStop}
            className={styles.action}
          >
            停止生成
          </Button>
        ) : (
          <Button
            type="primary"
            icon={<SendHorizontal size={16} aria-hidden="true" />}
            onClick={submit}
            disabled={!canSend}
            loading={disabled && !streaming}
            className={styles.action}
          >
            发送
          </Button>
        )}
      </div>
      <div className={styles.metaRow}>
        <span className={styles.counter}>{value.length}/1000</span>
        <span>
          {hint ??
            (streaming
              ? '正在接收回答分块；后端可能在回答确定后才分块发送，并非逐 Token 实时生成。点击“停止生成”仅中止本地接收。'
              : 'Enter 发送，Shift + Enter 换行')}
        </span>
      </div>
    </div>
  );
}
