/**
 * 学习网页的紧凑操作区：生成 / 打开 / 导出学习包 ZIP / 重新生成。
 * 资料库卡片与资料详情页共用同一套逻辑；Mock 模式不伪造真实生成结果。
 */

import { useState } from 'react';
import { Button, Popconfirm, message } from 'antd';
import { BookOpenCheck, Download, RefreshCw, Sparkles } from 'lucide-react';

import { getApiMode, toApiError } from '@/api/client';
import {
  exportStudySitePackage,
  generateStudySite,
  studySitePageUrl,
} from '@/api/studySites';
import type { DocumentListItem } from '@/types/library';

import styles from './StudySiteActions.module.css';

interface StudySiteActionsProps {
  document: Pick<DocumentListItem, 'id' | 'title' | 'current_version' | 'study_site'>;
  /** 生成 / 重新生成成功后刷新资料列表或详情。 */
  onChanged?: () => void | Promise<void>;
  size?: 'small' | 'middle';
  align?: 'start' | 'end';
}

const MOCK_NOTICE = 'Mock 模拟模式不会真实生成学习网页，请切换到真实 API 模式后使用。';

export function StudySiteActions({
  document,
  onChanged,
  size = 'small',
  align = 'end',
}: StudySiteActionsProps): React.ReactElement | null {
  const mode = getApiMode();
  const site = document.study_site ?? null;
  const version = document.current_version ?? null;
  const canGenerate = version?.status === 'ready';
  const [busy, setBusy] = useState<'generate' | 'export' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const showError = (err: unknown): void => {
    const apiError = toApiError(err);
    setError(apiError.message);
    message.error(apiError.message);
  };

  const openPage = (): void => {
    if (!site) return;
    if (mode === 'mock') {
      setError(MOCK_NOTICE);
      return;
    }
    setError(null);
    // 使用同源链接在新标签页打开后端固定模板渲染的自包含页面（不向页面注入任何令牌）。
    const anchor = window.document.createElement('a');
    anchor.href = studySitePageUrl(site.id);
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    anchor.style.display = 'none';
    window.document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  };

  const handleGenerate = async (force = false): Promise<void> => {
    if (busy) return;
    setError(null);
    if (mode === 'mock') {
      setError(MOCK_NOTICE);
      message.info(MOCK_NOTICE);
      return;
    }
    setBusy('generate');
    try {
      const result = await generateStudySite(
        document.id,
        force && site ? { force: true } : {},
      );
      message.success(result.message);
      await onChanged?.();
    } catch (err) {
      showError(err);
    } finally {
      setBusy(null);
    }
  };

  const handleExport = async (): Promise<void> => {
    if (!site || busy) return;
    setError(null);
    if (mode === 'mock') {
      setError(MOCK_NOTICE);
      message.info(MOCK_NOTICE);
      return;
    }
    setBusy('export');
    try {
      await exportStudySitePackage(site.id, site.title);
      message.success('学习包 ZIP 已开始下载；导入别人的学习包不会调用模型');
    } catch (err) {
      showError(err);
    } finally {
      setBusy(null);
    }
  };

  if (!site && !canGenerate) return null;

  return (
    <div className={`${styles.wrap} ${align === 'end' ? styles.alignEnd : ''}`}>
      <div className={styles.actions}>
        {site ? (
          <>
            <Button
              size={size}
              type="primary"
              ghost
              icon={<BookOpenCheck size={14} aria-hidden="true" />}
              onClick={openPage}
              disabled={busy !== null && busy !== 'export'}
            >
              打开学习网页
            </Button>
            <Button
              size={size}
              icon={<Download size={14} aria-hidden="true" />}
              loading={busy === 'export'}
              disabled={busy === 'generate'}
              onClick={() => void handleExport()}
            >
              导出学习包 ZIP
            </Button>
            {canGenerate && (
              <Popconfirm
                title="重新生成学习网页？"
                description="将再次调用模型并消耗预算；失败时会保留当前页面。"
                okText="重新生成"
                cancelText="取消"
                disabled={busy !== null}
                onConfirm={() => void handleGenerate(true)}
              >
                <Button
                  size={size}
                  type="text"
                  icon={<RefreshCw size={13} aria-hidden="true" />}
                  loading={busy === 'generate'}
                  disabled={busy !== null && busy !== 'generate'}
                >
                  重新生成
                </Button>
              </Popconfirm>
            )}
          </>
        ) : (
          <Button
            size={size}
            type="primary"
            ghost
            icon={<Sparkles size={14} aria-hidden="true" />}
            loading={busy === 'generate'}
            disabled={!canGenerate || busy !== null}
            onClick={() => void handleGenerate(false)}
          >
            {busy === 'generate' ? '正在生成学习网页…' : '生成学习网页'}
          </Button>
        )}
      </div>
      {busy === 'generate' && (
        <span className={styles.hint} role="status">
          正在分批理解资料并校验内容，请稍候，不要重复点击。
        </span>
      )}
      {error && (
        <span className={styles.error} role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
