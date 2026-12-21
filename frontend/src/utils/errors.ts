import type { ApiError } from '@/types/api';

/**
 * 识别“子接口尚未实现”的保守信号：
 * - 405/501 明确表示方法或能力未实现；
 * - 没有统一错误信封、没有 document_id 等业务细节的裸 HTTP_404 视为路由不存在。
 * 带 DOCUMENT_NOT_FOUND 等统一信封的 404 仍是资源错误，不能伪装成“尚未接入”。
 */
export function isCitationsEndpointUnavailable(error: ApiError): boolean {
  if (error.status === 405 || error.status === 501) return true;
  if (error.code === 'NOT_IMPLEMENTED' || error.code === 'ENDPOINT_NOT_FOUND') return true;
  return (
    error.status === 404 &&
    error.code === 'HTTP_404' &&
    error.details === undefined &&
    error.request_id === undefined
  );
}
