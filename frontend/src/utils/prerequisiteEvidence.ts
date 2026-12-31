/** Evidence intersection reused by the explicit prerequisite confirmation UI. */

import type { ConceptOccurrence } from '@/types/graph';

export interface EvidenceCandidate {
  chunk_id: string;
  page?: number | null;
  section?: string | null;
  quote: string;
}

/** Only chunks that contain both concepts can be selected as prerequisite evidence. */
export function commonEvidenceCandidates(
  sourceOccurrences: ConceptOccurrence[] = [],
  targetOccurrences: ConceptOccurrence[] = [],
): EvidenceCandidate[] {
  const targetIds = new Set(targetOccurrences.map((item) => item.chunk_id));
  const seen = new Set<string>();
  const result: EvidenceCandidate[] = [];
  for (const item of sourceOccurrences) {
    if (!targetIds.has(item.chunk_id) || seen.has(item.chunk_id)) continue;
    seen.add(item.chunk_id);
    result.push({
      chunk_id: item.chunk_id,
      page: item.page,
      section: item.section,
      quote: item.quote,
    });
  }
  return result;
}
