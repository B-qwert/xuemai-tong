import { apiRequest } from '@/api/client';
import type { CitationDetail } from '@/types/chat';

export function getCitation(citationId: string, signal?: AbortSignal): Promise<CitationDetail> {
  return apiRequest<CitationDetail>({
    url: `/citations/${encodeURIComponent(citationId)}`,
    signal,
  });
}
