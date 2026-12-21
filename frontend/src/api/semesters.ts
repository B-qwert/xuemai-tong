import { apiRequest } from '@/api/client';
import type { Paginated } from '@/types/api';
import type { Semester, SemesterCreate, SemesterUpdate } from '@/types/library';

export interface SemesterListParams {
  keyword?: string;
  page?: number;
  page_size?: number;
}

export function listSemesters(
  params: SemesterListParams = {},
  signal?: AbortSignal,
): Promise<Paginated<Semester>> {
  return apiRequest<Paginated<Semester>>({ url: '/semesters', params: { ...params }, signal });
}

export function getSemester(id: string, signal?: AbortSignal): Promise<Semester> {
  return apiRequest<Semester>({ url: `/semesters/${encodeURIComponent(id)}`, signal });
}

export function createSemester(payload: SemesterCreate, signal?: AbortSignal): Promise<Semester> {
  return apiRequest<Semester>({ url: '/semesters', method: 'POST', data: payload, signal });
}

export function updateSemester(
  id: string,
  payload: SemesterUpdate,
  signal?: AbortSignal,
): Promise<Semester> {
  return apiRequest<Semester>({
    url: `/semesters/${encodeURIComponent(id)}`,
    method: 'PATCH',
    data: payload,
    signal,
  });
}

export function deleteSemester(id: string, signal?: AbortSignal): Promise<void> {
  return apiRequest<void>({
    url: `/semesters/${encodeURIComponent(id)}`,
    method: 'DELETE',
    signal,
  });
}
