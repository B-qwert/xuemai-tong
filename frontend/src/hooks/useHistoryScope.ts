/** 历史范围选择状态：候选只来自资料/版本接口，取消、刷新与会话切换均作废旧请求。 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { isAbortedError, toApiError, type ApiError } from '@/api/client';
import { loadHistoryVersionCatalog } from '@/api/historyVersions';
import type { ChatFilters } from '@/types/chat';
import type {
  HistoryVersionCatalog,
  HistoryVersionDocumentFailure,
  HistoryVersionOption,
  RequestedHistoryScope,
} from '@/types/history';
import { buildRequestedHistoryScope } from '@/utils/historyScope';

export interface HistoryScopeValidation {
  scope?: RequestedHistoryScope;
  error?: string;
  canceled?: boolean;
}

export interface HistoryScopeController {
  enabled: boolean;
  selectedIds: string[];
  options: HistoryVersionOption[];
  failedDocuments: HistoryVersionDocumentFailure[];
  loading: boolean;
  validating: boolean;
  loaded: boolean;
  error: ApiError | null;
  notice: string | null;
  pickerOpen: boolean;
  blockedByEmptySelection: boolean;
  blockedByUnavailableCatalog: boolean;
  openPicker: () => void;
  closePicker: () => void;
  setHistoryEnabled: (enabled: boolean) => void;
  toggleVersion: (versionId: string, checked: boolean) => void;
  refresh: () => Promise<HistoryVersionCatalog | null>;
  validateForSubmit: () => Promise<HistoryScopeValidation>;
  reset: (notice?: string) => void;
  clearNotice: () => void;
}

export function useHistoryScope(filters: ChatFilters | undefined): HistoryScopeController {
  const [enabled, setEnabled] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [options, setOptions] = useState<HistoryVersionOption[]>([]);
  const [failedDocuments, setFailedDocuments] = useState<HistoryVersionDocumentFailure[]>([]);
  const [loading, setLoading] = useState(false);
  const [validating, setValidating] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);

  const mountedRef = useRef(true);
  const enabledRef = useRef(false);
  const selectedIdsRef = useRef<string[]>([]);
  const catalogSeq = useRef(0);
  const catalogAbort = useRef<AbortController | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      catalogSeq.current += 1;
      catalogAbort.current?.abort();
      catalogAbort.current = null;
    };
  }, []);

  function replaceSelectedIds(next: string[]): void {
    selectedIdsRef.current = next;
    setSelectedIds(next);
  }

  function cancelCatalogRequest(): void {
    catalogSeq.current += 1;
    catalogAbort.current?.abort();
    catalogAbort.current = null;
    if (mountedRef.current) setLoading(false);
  }

  async function refresh(): Promise<HistoryVersionCatalog | null> {
    const seq = ++catalogSeq.current;
    catalogAbort.current?.abort();
    const controller = new AbortController();
    catalogAbort.current = controller;
    if (mountedRef.current) {
      setLoading(true);
      setError(null);
    }
    try {
      const catalog = await loadHistoryVersionCatalog(filters ?? {}, controller.signal);
      if (!mountedRef.current || seq !== catalogSeq.current || controller.signal.aborted) {
        return null;
      }
      setOptions(catalog.options);
      setFailedDocuments(catalog.failed_documents);
      setLoaded(true);
      if (enabledRef.current && selectedIdsRef.current.length > 0) {
        const selectableIds = new Set(
          catalog.options.filter((item) => item.selectable).map((item) => item.version_id),
        );
        const currentIds = selectedIdsRef.current;
        const remaining = currentIds.filter((id) => selectableIds.has(id));
        if (remaining.length !== currentIds.length) {
          replaceSelectedIds(remaining);
          setNotice(
            `已选的 ${currentIds.length - remaining.length} 个版本已删除、未就绪或不在当前资料范围，已从范围移除；请重新选择。`,
          );
        }
      }
      return catalog;
    } catch (loadError) {
      if (!mountedRef.current || seq !== catalogSeq.current || isAbortedError(loadError)) {
        return null;
      }
      setLoaded(false);
      setError(toApiError(loadError));
      return null;
    } finally {
      if (mountedRef.current && seq === catalogSeq.current) setLoading(false);
    }
  }

  function openPicker(): void {
    setPickerOpen(true);
    if (enabledRef.current) void refresh();
  }

  function closePicker(): void {
    setPickerOpen(false);
  }

  function setHistoryEnabled(next: boolean): void {
    if (!next) {
      enabledRef.current = false;
      setEnabled(false);
      replaceSelectedIds([]);
      cancelCatalogRequest();
      setError(null);
      setLoading(false);
      setNotice('已关闭历史版本范围并清空版本选择，恢复默认仅当前版本。');
      return;
    }
    enabledRef.current = true;
    setEnabled(true);
    setNotice(null);
    void refresh();
  }

  function toggleVersion(versionId: string, checked: boolean): void {
    if (!enabledRef.current) return;
    const option = options.find((item) => item.version_id === versionId);
    if (!option?.selectable) return;
    const current = selectedIdsRef.current;
    if (checked) {
      if (!current.includes(versionId)) replaceSelectedIds([...current, versionId]);
    } else {
      replaceSelectedIds(current.filter((id) => id !== versionId));
    }
    setNotice(null);
  }

  async function validateForSubmit(): Promise<HistoryScopeValidation> {
    if (!enabledRef.current) return {};
    if (selectedIdsRef.current.length === 0) {
      const message = '历史版本范围尚未选择版本，已阻止提交；不会改用当前版本。';
      setNotice(message);
      return { error: message };
    }
    const requestedIds = [...selectedIdsRef.current];
    setValidating(true);
    try {
      const catalog = await refresh();
      if (!mountedRef.current) return { canceled: true };
      if (!enabledRef.current) return { canceled: true };
      if (!catalog) {
        return {
          error: '无法从资料与版本接口核验所选版本，未发送历史请求；不会自动改用当前版本。',
        };
      }
      const selectable = new Map(
        catalog.options.filter((item) => item.selectable).map((item) => [item.version_id, item]),
      );
      if (requestedIds.some((id) => !selectable.has(id))) {
        const remaining = selectedIdsRef.current.filter((id) => selectable.has(id));
        replaceSelectedIds(remaining);
        const message = '所选版本已删除、未就绪或不在当前课程/学期范围，未发送请求；请重新选择。';
        setNotice(message);
        return { error: message };
      }
      const scope = buildRequestedHistoryScope(catalog.options, requestedIds);
      if (!scope) {
        return {
          error: '所选版本已不可用，未发送请求；请重新选择历史范围。',
        };
      }
      return { scope };
    } finally {
      if (mountedRef.current) setValidating(false);
    }
  }

  const reset = useCallback((reason?: string): void => {
    catalogSeq.current += 1;
    catalogAbort.current?.abort();
    catalogAbort.current = null;
    enabledRef.current = false;
    selectedIdsRef.current = [];
    setEnabled(false);
    setSelectedIds([]);
    setOptions([]);
    setFailedDocuments([]);
    setLoading(false);
    setValidating(false);
    setLoaded(false);
    setError(null);
    setNotice(reason ?? null);
    setPickerOpen(false);
  }, []);

  return {
    enabled,
    selectedIds,
    options,
    failedDocuments,
    loading,
    validating,
    loaded,
    error,
    notice,
    pickerOpen,
    blockedByEmptySelection: enabled && selectedIds.length === 0,
    blockedByUnavailableCatalog: enabled && error !== null,
    openPicker,
    closePicker,
    setHistoryEnabled,
    toggleVersion,
    refresh,
    validateForSubmit,
    reset,
    clearNotice: () => setNotice(null),
  };
}
