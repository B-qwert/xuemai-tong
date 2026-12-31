import { apiRequest } from '@/api/client';
import type { Paginated } from '@/types/api';
import type {
  Concept,
  ConceptDetail,
  ConceptTimeline,
  GraphQuery,
  GraphResponse,
  PrerequisiteCreate,
  PrerequisiteMutationResponse,
  RelationDetail,
} from '@/types/graph';

export function getGraph(query: GraphQuery, signal?: AbortSignal): Promise<GraphResponse> {
  return apiRequest<GraphResponse>({ url: '/graph', params: { ...query }, signal });
}

export function listConcepts(
  params: {
    keyword?: string;
    category?: string;
    semester_id?: string;
    page?: number;
    page_size?: number;
  } = {},
  signal?: AbortSignal,
): Promise<Paginated<Concept>> {
  return apiRequest<Paginated<Concept>>({ url: '/graph/concepts', params: { ...params }, signal });
}

export function getConcept(conceptId: string, signal?: AbortSignal): Promise<ConceptDetail> {
  return apiRequest<ConceptDetail>({
    url: `/graph/concepts/${encodeURIComponent(conceptId)}`,
    signal,
  });
}

export function getConceptTimeline(
  conceptId: string,
  signal?: AbortSignal,
): Promise<ConceptTimeline> {
  return apiRequest<ConceptTimeline>({
    url: `/graph/concepts/${encodeURIComponent(conceptId)}/timeline`,
    signal,
  });
}

export function getRelation(relationId: string, signal?: AbortSignal): Promise<RelationDetail> {
  return apiRequest<RelationDetail>({
    url: `/graph/relations/${encodeURIComponent(relationId)}`,
    signal,
  });
}

export function createPrerequisite(
  payload: PrerequisiteCreate,
  signal?: AbortSignal,
): Promise<PrerequisiteMutationResponse> {
  return apiRequest<PrerequisiteMutationResponse>({
    url: '/graph/prerequisites',
    method: 'POST',
    data: payload,
    signal,
  });
}
