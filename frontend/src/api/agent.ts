import { apiRequest } from '@/api/client';
import type { AgentRun } from '@/types/chat';

export function getAgentRun(runId: string, signal?: AbortSignal): Promise<AgentRun> {
  return apiRequest<AgentRun>({ url: `/agent/runs/${encodeURIComponent(runId)}`, signal });
}
