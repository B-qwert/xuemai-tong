import { Alert, Button, Checkbox, Drawer, Switch, Tag } from 'antd';
import { History as HistoryIcon, RefreshCw, X } from 'lucide-react';

import { getApiMode } from '@/api/client';
import { EmptyState, LoadingState } from '@/components/common/StateViews';
import type { HistoryScopeController } from '@/hooks/useHistoryScope';
import type { HistoryVersionOption } from '@/types/history';
import {
  groupHistoryVersionOptions,
  historyVersionOptionLabel,
  historyVersionRoleLabel,
  historyVersionTimeLabel,
} from '@/utils/historyScope';

import styles from './HistoryScopeControl.module.css';

interface HistoryScopeControlProps {
  controller: HistoryScopeController;
  /** 流式接收或加载会话期间锁定，避免界面上的选择与实际请求脱节。 */
  disabled?: boolean;
}

export function HistoryScopeControl({
  controller,
  disabled = false,
}: HistoryScopeControlProps): React.ReactElement {
  const mode = getApiMode();
  const locked = disabled || controller.validating || controller.loading;
  const selectableCount = controller.options.filter((item) => item.selectable).length;
  const unavailableCount = controller.options.length - selectableCount;
  const selectedOptions = controller.selectedIds
    .map((id) => controller.options.find((item) => item.version_id === id))
    .filter((item): item is HistoryVersionOption => item !== undefined);
  const selectedLabels = selectedOptions.map(historyVersionOptionLabel).join('、');
  const selectedNames =
    selectedLabels && selectedOptions.length === controller.selectedIds.length
      ? selectedLabels
      : `${controller.selectedIds.length} 个版本`;
  const groups = groupHistoryVersionOptions(controller.options);

  return (
    <div className={styles.root}>
      <div className={styles.controlRow}>
        <Button
          size="small"
          icon={<HistoryIcon size={13} aria-hidden="true" />}
          onClick={controller.openPicker}
          disabled={locked}
          aria-label="选择版本范围"
          aria-haspopup="dialog"
          aria-expanded={controller.pickerOpen}
        >
          查找旧版本
        </Button>
        {!controller.enabled ? (
          <span className={styles.summary}>
            <Tag color="default">默认</Tag>
            <span className={styles.summaryText}>只查最新版本</span>
          </span>
        ) : controller.selectedIds.length === 0 ? (
          <span className={styles.summary}>
            <Tag color="warning">尚未选择</Tag>
            <span className={styles.summaryText}>请选择要查找的版本</span>
          </span>
        ) : (
          <span className={styles.summary} title={selectedNames}>
            <Tag color="blue">查找旧版本</Tag>
            <span className={styles.summaryText}>
              已选 {controller.selectedIds.length} 个版本
            </span>
          </span>
        )}
      </div>
      {controller.notice && (
        <div className={styles.notice} role="status">
          <span>{controller.notice}</span>
          <button
            type="button"
            className={styles.dismiss}
            aria-label="关闭范围提示"
            onClick={controller.clearNotice}
          >
            <X size={12} aria-hidden="true" />
          </button>
        </div>
      )}

      <Drawer
        open={controller.pickerOpen}
        onClose={controller.closePicker}
        title="查找旧版本"
        width={640}
        destroyOnHidden
        className={styles.drawer}
        footer={
          <div className={styles.drawerFooter}>
            <span>
              {!controller.enabled
                ? '当前只查找最新版本。'
                : controller.selectedIds.length === 0
                  ? '请至少选择一个版本。'
                  : `将在所选的 ${controller.selectedIds.length} 个版本中查找。`}
            </span>
            <Button type="primary" onClick={controller.closePicker}>
              完成
            </Button>
          </div>
        }
      >
        <div className={styles.drawerContent}>
          <p className={styles.lead}>
            默认只查找每份资料的最新版本。开启后，可以指定要查找的旧版本。
          </p>
          <div className={styles.modeRow}>
            <div>
              <strong>查找旧版本</strong>
              <p>关闭后会恢复为只查最新版本；更改上面的资料范围时，这里的选择也会被清空。</p>
            </div>
            <Switch
              checked={controller.enabled}
              onChange={controller.setHistoryEnabled}
              disabled={locked}
              aria-label="查找旧版本"
            />
          </div>
          {locked && (
            <Alert
              type="info"
              showIcon
              message="请稍后再选择"
              description="回答生成完成后，就可以在这里选择旧版本了。"
            />
          )}
          {mode === 'mock' && (
            <Alert
              type="warning"
              showIcon
              message="演示模式"
              description="这里的版本来自演示数据，回答也是预先准备的示例。"
            />
          )}
          {!controller.enabled ? (
            <Alert
              type="info"
              showIcon
              message="当前只查找最新版本"
              description="打开上面的开关后，才会让你选择要查找的旧版本。"
            />
          ) : controller.loading && !controller.loaded ? (
            <LoadingState label="正在读取可选版本" rows={4} />
          ) : controller.error ? (
            <Alert
              type="error"
              showIcon
              message="可选版本加载失败"
              description={controller.error.message}
              action={
                <Button
                  size="small"
                  icon={<RefreshCw size={12} aria-hidden="true" />}
                  onClick={() => void controller.refresh()}
                >
                  重试
                </Button>
              }
            />
          ) : (
            <>
              <div className={styles.catalogSummary} role="status">
                <span>
                  共 <strong>{selectableCount}</strong> 个版本可选
                </span>
                {unavailableCount > 0 && (
                  <span>另有 {unavailableCount} 个版本暂不可选</span>
                )}
                <Button
                  type="text"
                  size="small"
                  loading={controller.loading}
                  icon={<RefreshCw size={12} aria-hidden="true" />}
                  onClick={() => void controller.refresh()}
                >
                  刷新
                </Button>
              </div>
              {controller.failedDocuments.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  message={`${controller.failedDocuments.length} 份资料的版本暂时读不出来`}
                  description={controller.failedDocuments.map((item) => item.document_title).join('、')}
                />
              )}
              {controller.options.length === 0 ? (
                <EmptyState
                  title="没有可选的旧版本"
                  description="只有已经处理好的版本才会出现在这里。"
                  compact
                />
              ) : (
                <div className={styles.groups} aria-label="可选资料版本">
                  {groups.map((group) => {
                    const first = group.versions[0];
                    if (!first) return null;
                    return (
                      <section
                        key={group.document_id}
                        className={styles.group}
                        aria-label={`${first.document_title} 的版本`}
                      >
                        <header className={styles.groupHead}>
                          <h3>{first.document_title}</h3>
                          <p>
                            {first.course_name ?? '未填写课程'}
                            {first.semester_name ? ` · ${first.semester_name}` : ''}
                          </p>
                        </header>
                        <div className={styles.options}>
                          {group.versions.map((option) => {
                            const checked = controller.selectedIds.includes(option.version_id);
                            return (
                              <label
                                key={option.version_id}
                                className={`${styles.option} ${option.selectable ? '' : styles.optionDisabled}`}
                              >
                                <Checkbox
                                  checked={checked}
                                  disabled={!option.selectable || locked}
                                  onChange={(event) =>
                                    controller.toggleVersion(
                                      option.version_id,
                                      event.target.checked,
                                    )
                                  }
                                  aria-label={`选择 ${historyVersionOptionLabel(option)}（${historyVersionRoleLabel(option.role)}）`}
                                />
                                <span className={styles.optionBody}>
                                  <span className={styles.optionTitle}>
                                    <strong>v{option.version_no}</strong>
                                    <Tag
                                      color={
                                        option.role === 'current'
                                          ? 'blue'
                                          : option.role === 'historical'
                                            ? 'purple'
                                            : 'default'
                                      }
                                    >
                                       {option.role === 'current'
                                         ? '最新版本'
                                         : option.role === 'historical'
                                           ? '旧版本'
                                           : '版本'}
                                    </Tag>
                                  </span>
                                  <span className={styles.fileName}>{option.file_name}</span>
                                  <span className={styles.optionMeta}>
                                    {historyVersionTimeLabel(option)}
                                  </span>
                                  {option.unavailable_reason && (
                                    <span className={styles.reason}>
                                      {option.unavailable_reason}
                                    </span>
                                  )}
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      </section>
                    );
                  })}
                </div>
              )}
            </>
          )}
          <p className={styles.footnote}>系统会再次确认所选版本确实可用，然后才开始查找。</p>
        </div>
      </Drawer>
    </div>
  );
}
