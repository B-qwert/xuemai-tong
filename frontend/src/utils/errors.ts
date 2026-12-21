import type { ApiError } from '@/types/api';

/**
 * 识别“子接口尚未实现”的保守信号：
 * - 405/501 明确表示方法或能力未实现；
 * - `ENDPOINT_NOT_FOUND` / `NOT_IMPLEMENTED` 为后端显式声明的“接口未实现”；
 * - 没有业务细节（`details` 为空）的裸 404 视为路由不存在。
 *
 * ★ 阶段六收尾修复（与后端对齐）：
 *   后端 `StarletteHTTPException` 处理器原先把所有 404 一律映射为
 *   `DOCUMENT_NOT_FOUND`，导致"路由不存在"与"资源不存在"无法区分，
 *   本函数永远命中不了，UI 显示误导性的"引用记录加载失败"。
 *   现已修复：路由级 404 返回 `ENDPOINT_NOT_FOUND`。
 *
 *   同时这里放宽 `details` 判定：后端错误信封会显式返回 `"details": null`，
 *   归一化后为 `null` 而非 `undefined`，原 `=== undefined` 判断会漏掉。
 *   改用"非对象"语义（null/undefined 均视为无业务细节）。
 *
 * ★ 带 `DOCUMENT_NOT_FOUND` 且含 `document_id` 的 404 仍是**资源错误**，
 *   不能伪装成"尚未接入"。
 */
export function isCitationsEndpointUnavailable(error: ApiError): boolean {
  if (error.status === 405 || error.status === 501) return true;
  if (error.code === 'NOT_IMPLEMENTED' || error.code === 'ENDPOINT_NOT_FOUND') return true;
  const hasBusinessDetails =
    typeof error.details === 'object' &&
    error.details !== null &&
    Object.keys(error.details).length > 0;
  return (
    error.status === 404 &&
    error.code === 'HTTP_404' &&
    !hasBusinessDetails &&
    error.request_id === undefined
  );
}
