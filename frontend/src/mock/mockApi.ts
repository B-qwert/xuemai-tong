/** Mock REST 适配器：只由 src/api/client.ts 在显式 Mock 模式下调用。 */

import { MOCK_DELAY } from '@/config';
import type { RequestOptions } from '@/api/client';
import {
  getMockDatabase,
  mockAbortError,
  waitForMock,
  type MockRequest,
} from '@/mock/mockDatabase';

function uploadSize(data: unknown): number | null {
  if (typeof FormData === 'undefined' || !(data instanceof FormData)) return null;
  const value = data.get('file');
  if (!value || typeof value === 'string') return null;
  const size = (value as File).size;
  return typeof size === 'number' && size > 0 ? size : null;
}

export async function mockApiRequest<T>(
  request: RequestOptions & { url: string },
  delayMs: number = MOCK_DELAY,
): Promise<T> {
  const db = getMockDatabase();
  const method = request.method ?? 'GET';
  const mockRequest: MockRequest = {
    method,
    url: request.url,
    params: request.params,
    data: request.data,
    signal: request.signal,
    timeout: request.timeout,
    onUploadProgress: request.onUploadProgress,
  };
  if (request.signal?.aborted) throw mockAbortError();

  if (
    method === 'POST' &&
    (request.url === '/documents/upload' || /^\/documents\/[^/]+\/versions$/.test(request.url))
  ) {
    const total = uploadSize(request.data);
    if (total !== null) {
      // 模拟分段上传进度只用于 Mock 演示；真实模式进度来自浏览器实际字节。
      request.onUploadProgress?.({ loaded: 0, total });
      await waitForMock(delayMs, request.signal);
      request.onUploadProgress?.({ loaded: Math.floor(total * 0.55), total });
      await waitForMock(delayMs, request.signal);
      request.onUploadProgress?.({ loaded: total, total });
    } else {
      await waitForMock(delayMs, request.signal);
    }
  } else {
    await waitForMock(delayMs, request.signal);
  }
  if (request.signal?.aborted) throw mockAbortError();
  return db.handle(mockRequest) as T;
}
