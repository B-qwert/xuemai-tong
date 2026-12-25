import { apiRequest } from '@/api/client';
import type { AgentRun } from '@/types/chat';
import { normalizeAgentRunScopes } from '@/utils/historyScope';

export async function getAgentRun(runId: string, signal?: AbortSignal): Promise<AgentRun> {
  const run = await apiRequest<AgentRun>({
    url: `/agent/runs/${encodeURIComponent(runId)}`,
    signal,
  });
  return normalizeAgentRunScopes(run);
}
