import { apiRequest } from '@/api/client';
import type { Paginated } from '@/types/api';
import type { Course, CourseCreate, CourseUpdate } from '@/types/library';

export interface CourseListParams {
  semester_id?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export function listCourses(
  params: CourseListParams = {},
  signal?: AbortSignal,
): Promise<Paginated<Course>> {
  return apiRequest<Paginated<Course>>({ url: '/courses', params: { ...params }, signal });
}

export function getCourse(id: string, signal?: AbortSignal): Promise<Course> {
  return apiRequest<Course>({ url: `/courses/${encodeURIComponent(id)}`, signal });
}

export function createCourse(payload: CourseCreate, signal?: AbortSignal): Promise<Course> {
  return apiRequest<Course>({ url: '/courses', method: 'POST', data: payload, signal });
}

export function updateCourse(
  id: string,
  payload: CourseUpdate,
  signal?: AbortSignal,
): Promise<Course> {
  return apiRequest<Course>({
    url: `/courses/${encodeURIComponent(id)}`,
    method: 'PATCH',
    data: payload,
    signal,
  });
}

export function deleteCourse(id: string, signal?: AbortSignal): Promise<void> {
  return apiRequest<void>({
    url: `/courses/${encodeURIComponent(id)}`,
    method: 'DELETE',
    signal,
  });
}
