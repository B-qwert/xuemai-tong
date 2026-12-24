/** 知识检索（不调用 LLM）接口封装；当前 UI 尚未单独新增搜索页。 */

import { apiRequest } from '@/api/client';
import type { ApiMode } from '@/types/api';
import type { SearchRequest, SearchResponse } from '@/types/search';

export function searchKnowledge(
  request: SearchRequest,
  signal?: AbortSignal,
  mode?: ApiMode,
): Promise<SearchResponse> {
  return apiRequest<SearchResponse>(
    {
      url: '/search',
      method: 'POST',
      data: request,
      signal,
    },
    mode,
  );
}
