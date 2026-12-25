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
          版本范围
        </Button>
        {!controller.enabled ? (
          <span className={styles.summary}>
            <Tag color="default">默认</Tag>
            <span className={styles.summaryText}>仅当前版本 · 不发送历史字段</span>
          </span>
        ) : controller.selectedIds.length === 0 ? (
          <span className={styles.summary}>
            <Tag color="warning">显式历史范围</Tag>
            <span className={styles.summaryText}>尚未选择版本 · 禁止发送</span>
          </span>
        ) : (
          <span className={styles.summary} title={selectedNames}>
            <Tag color="blue">显式历史范围</Tag>
            <span className={styles.summaryText}>
              已选 {controller.selectedIds.length} 个版本：{selectedNames}
            </span>
          </span>
        )}
        {controller.enabled && !locked && (
          <Button
            type="link"
            size="small"
            className={styles.clearButton}
            onClick={() => controller.setHistoryEnabled(false)}
          >
            恢复默认
          </Button>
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
        title="选择版本范围"
        width={640}
        destroyOnHidden
        className={styles.drawer}
        footer={
          <div className={styles.drawerFooter}>
            <span>
              {!controller.enabled
                ? '当前为默认：仅当前版本，不发送历史字段。'
                : controller.selectedIds.length === 0
                  ? '未选择版本：页面会阻止发送历史请求。'
                  : `将发送 include_history=true 和 ${controller.selectedIds.length} 个实际选中的 version_ids；后端仍负责最终校验。`}
            </span>
            <Button type="primary" onClick={controller.closePicker}>
              完成
            </Button>
          </div>
        }
      >
        <div className={styles.drawerContent}>
          <p className={styles.lead}>
            默认只使用当前版本。只有在这里主动启用并勾选版本后，下一次提问才会携带显式历史范围；
            页面不会自动加入所有历史版本，也不会让模型自行扩大范围。
          </p>
          <div className={styles.modeRow}>
            <div>
              <strong>启用历史版本范围</strong>
              <p>
                关闭开关会立即清空已选版本，恢复默认仅当前版本。切换会话或学期、课程、资料类型时，
                本页选择也会被清除。
              </p>
            </div>
            <Switch
              checked={controller.enabled}
              onChange={controller.setHistoryEnabled}
              disabled={locked}
              aria-label="启用历史版本范围"
            />
          </div>
          {locked && (
            <Alert
              type="info"
              showIcon
              message="当前暂不能修改版本范围"
              description="正在接收回答或核验版本列表。完成或停止本次请求后可重新选择。"
            />
          )}
          {mode === 'mock' && (
            <Alert
              type="warning"
              showIcon
              message="临时 Mock：仅验证范围字段与回显"
              description="这里的版本来自前端 Mock 资料/版本接口，回答仍是固定剧本；范围回显不代表真实历史检索或真实模型结果。"
            />
          )}
          {!controller.enabled ? (
            <Alert
              type="info"
              showIcon
              message="当前请求范围：默认仅当前版本"
              description="启用开关后才会读取可选版本；未选择任何版本时无法发送显式历史请求。"
            />
          ) : controller.loading && !controller.loaded ? (
            <LoadingState label="正在从资料与版本接口读取可选版本" rows={5} />
          ) : controller.error ? (
            <Alert
              type="error"
              showIcon
              message="版本列表读取失败，不能选择历史范围"
              description={`${controller.error.code} · ${controller.error.message}。未发送任何历史请求，也不会自动回退到当前版本。`}
              action={
                <Button
                  size="small"
                  icon={<RefreshCw size={12} aria-hidden="true" />}
                  onClick={() => void controller.refresh()}
                >
                  重试读取
                </Button>
              }
            />
          ) : (
            <>
              <div className={styles.catalogSummary} role="status">
                <span>
                  共 <strong>{selectableCount}</strong> 个可选版本
                </span>
                {unavailableCount > 0 && (
                  <span>{unavailableCount} 个不可选版本（未就绪、不可用或归属未知）</span>
                )}
                <Button
                  type="text"
                  size="small"
                  loading={controller.loading}
                  icon={<RefreshCw size={12} aria-hidden="true" />}
                  onClick={() => void controller.refresh()}
                >
                  刷新列表
                </Button>
              </div>
              {controller.failedDocuments.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  message={`${controller.failedDocuments.length} 份资料的版本列表读取失败`}
                  description={`未把这些资料的任何版本列为可选：${controller.failedDocuments
                    .map((item) => `${item.document_title}（${item.message}）`)
                    .join('；')}`}
                />
              )}
              {controller.options.length === 0 ? (
                <EmptyState
                  title="当前资料范围内没有可选版本"
                  description="只列出未删除且已就绪的版本；可调整资料范围或稍后刷新。当前仍可关闭历史模式使用默认仅当前版本。"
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
                            课程：{first.course_name ?? '接口未提供'}
                            {first.semester_name ? ` · 学期：${first.semester_name}` : ''}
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
                                      {historyVersionRoleLabel(option.role)}
                                    </Tag>
                                    {option.selectable ? (
                                      <Tag color="success">可选用</Tag>
                                    ) : (
                                      <Tag>不可选</Tag>
                                    )}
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
          <p className={styles.footnote}>
            发送的 version_ids 仅代表用户意图。后端仍须校验当前用户、课程/学期范围、资料未删除及版本
            READY；回答正文中提到的版本不等于后端确认的检索范围。
          </p>
        </div>
      </Drawer>
    </div>
  );
}
