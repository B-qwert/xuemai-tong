/**
 * 学期 / 课程 / 资料共享状态。
 * 仅在此处发起资料库 REST 调用；任何写操作都等待接口成功后才更新列表。
 */

import { create } from 'zustand';

import { isAbortedError, type ApiError } from '@/api/client';
import { createCourse, deleteCourse, listCourses, updateCourse } from '@/api/courses';
import { listDocuments } from '@/api/documents';
import { createSemester, deleteSemester, listSemesters, updateSemester } from '@/api/semesters';
import type {
  Course,
  CourseCreate,
  CourseUpdate,
  DocType,
  DocumentListItem,
  DocumentStatus,
  Semester,
  SemesterCreate,
  SemesterUpdate,
} from '@/types/library';

interface LoadingState {
  semesters: boolean;
  courses: boolean;
  documents: boolean;
}

interface ErrorState {
  semesters: ApiError | null;
  courses: ApiError | null;
  documents: ApiError | null;
}

export interface DocumentFilters {
  docType?: DocType;
  status?: DocumentStatus;
  keyword: string;
}

interface LibraryState {
  semesters: Semester[];
  courses: Course[];
  documents: DocumentListItem[];
  documentsTotal: number;
  selectedSemesterId: string | null;
  selectedCourseId: string | null;
  coursesSemesterId: string | null;
  courseKeyword: string;
  documentFilters: DocumentFilters;
  loading: LoadingState;
  errors: ErrorState;
  fetchSemesters: (options?: { selectId?: string | null }) => Promise<void>;
  fetchCourses: (
    semesterId?: string | null,
    keyword?: string,
    selectId?: string | null,
  ) => Promise<void>;
  fetchDocuments: (
    courseId?: string | null,
    options?: { silent?: boolean; filters?: Partial<DocumentFilters> },
  ) => Promise<void>;
  selectSemester: (id: string | null) => Promise<void>;
  selectCourse: (id: string | null) => Promise<void>;
  setCourseKeyword: (keyword: string) => Promise<void>;
  setDocumentFilters: (patch: Partial<DocumentFilters>) => Promise<void>;
  refreshAll: () => Promise<void>;
  createSemester: (payload: SemesterCreate) => Promise<Semester>;
  updateSemester: (id: string, payload: SemesterUpdate) => Promise<Semester>;
  deleteSemester: (id: string) => Promise<void>;
  createCourse: (payload: CourseCreate) => Promise<Course>;
  updateCourse: (id: string, payload: CourseUpdate) => Promise<Course>;
  deleteCourse: (id: string) => Promise<void>;
  reset: () => void;
}

const initialFilters: DocumentFilters = { keyword: '' };

const initialState = {
  semesters: [] as Semester[],
  courses: [] as Course[],
  documents: [] as DocumentListItem[],
  documentsTotal: 0,
  selectedSemesterId: null as string | null,
  selectedCourseId: null as string | null,
  coursesSemesterId: null as string | null,
  courseKeyword: '',
  documentFilters: { ...initialFilters },
  loading: { semesters: false, courses: false, documents: false },
  errors: { semesters: null, courses: null, documents: null },
};

let semesterSeq = 0;
let courseSeq = 0;
let documentSeq = 0;

function toError(error: unknown): ApiError {
  if (typeof error === 'object' && error !== null && 'code' in error && 'message' in error) {
    return error as ApiError;
  }
  return { code: 'UNKNOWN', message: error instanceof Error ? error.message : '未知错误' };
}

export const useLibraryStore = create<LibraryState>((set, get) => ({
  ...initialState,

  fetchSemesters: async (options) => {
    const seq = ++semesterSeq;
    set((state) => ({
      loading: { ...state.loading, semesters: true },
      errors: { ...state.errors, semesters: null },
    }));
    try {
      const page = await listSemesters({ page_size: 100 });
      if (seq !== semesterSeq) return;
      const requested = options?.selectId;
      const current = get().selectedSemesterId;
      const nextId =
        (requested && page.items.some((item) => item.id === requested) ? requested : null) ??
        (current && page.items.some((item) => item.id === current) ? current : null) ??
        page.items[0]?.id ??
        null;
      set((state) => ({
        semesters: page.items,
        selectedSemesterId: nextId,
        loading: { ...state.loading, semesters: false, courses: false, documents: false },
        errors: { semesters: null, courses: null, documents: null },
      }));
      await get().fetchCourses(
        nextId,
        nextId === current ? get().courseKeyword : '',
        nextId === current ? get().selectedCourseId : null,
      );
    } catch (error) {
      if (seq !== semesterSeq || isAbortedError(error)) return;
      set((state) => ({
        loading: { ...state.loading, semesters: false },
        errors: { ...state.errors, semesters: toError(error) },
      }));
    }
  },

  fetchCourses: async (semesterIdArg, keywordArg, selectId) => {
    const semesterId = semesterIdArg === undefined ? get().selectedSemesterId : semesterIdArg;
    const keyword = keywordArg ?? get().courseKeyword;
    const seq = ++courseSeq;
    const previousSemester = get().coursesSemesterId;
    if (!semesterId) {
      set((state) => ({
        courses: [],
        coursesSemesterId: null,
        selectedCourseId: null,
        documents: [],
        documentsTotal: 0,
        courseKeyword: '',
        loading: { ...state.loading, courses: false, documents: false },
        errors: { ...state.errors, courses: null, documents: null },
      }));
      ++documentSeq;
      return;
    }
    set((state) => ({
      loading: { ...state.loading, courses: true },
      errors: { ...state.errors, courses: null },
      courseKeyword: keyword,
    }));
    // 切换学期时立即清空旧课程/旧文档，避免在加载期间误选到其他学期的内容。
    if (previousSemester !== semesterId) {
      set({
        courses: [],
        coursesSemesterId: semesterId,
        selectedCourseId: null,
        documents: [],
        documentsTotal: 0,
      });
      set((state) => ({ errors: { ...state.errors, documents: null } }));
      ++documentSeq;
    }
    try {
      const page = await listCourses({
        semester_id: semesterId,
        keyword: keyword || undefined,
        page_size: 100,
      });
      if (seq !== courseSeq) return;
      const current = get().selectedCourseId;
      const keepCurrent = get().coursesSemesterId === semesterId && current;
      const nextCourseId =
        (selectId && page.items.some((item) => item.id === selectId) ? selectId : null) ??
        (keepCurrent && page.items.some((item) => item.id === current) ? current : null) ??
        page.items[0]?.id ??
        null;
      set((state) => ({
        courses: page.items,
        coursesSemesterId: semesterId,
        selectedCourseId: nextCourseId,
        loading: { ...state.loading, courses: false },
        errors: { ...state.errors, courses: null },
      }));
      await get().fetchDocuments(nextCourseId);
    } catch (error) {
      if (seq !== courseSeq || isAbortedError(error)) return;
      set((state) => ({
        loading: { ...state.loading, courses: false },
        errors: { ...state.errors, courses: toError(error) },
      }));
    }
  },

  fetchDocuments: async (courseIdArg, options) => {
    const courseId = courseIdArg === undefined ? get().selectedCourseId : courseIdArg;
    const filters: DocumentFilters = { ...get().documentFilters, ...options?.filters };
    const seq = ++documentSeq;
    if (options?.filters) set({ documentFilters: filters });
    if (!courseId) {
      set((state) => ({
        documents: [],
        documentsTotal: 0,
        loading: { ...state.loading, documents: false },
        errors: { ...state.errors, documents: null },
      }));
      return;
    }
    if (!options?.silent) {
      set((state) => ({
        loading: { ...state.loading, documents: true },
        errors: { ...state.errors, documents: null },
      }));
    }
    try {
      const page = await listDocuments({
        course_id: courseId,
        doc_type: filters.docType,
        status: filters.status,
        keyword: filters.keyword.trim() || undefined,
        page_size: 100,
        sort: 'created_at:desc',
      });
      if (seq !== documentSeq || get().selectedCourseId !== courseId) return;
      set((state) => ({
        documents: page.items,
        documentsTotal: page.total,
        loading: { ...state.loading, documents: false },
        errors: { ...state.errors, documents: null },
      }));
    } catch (error) {
      if (seq !== documentSeq || isAbortedError(error)) return;
      set((state) => ({
        loading: { ...state.loading, documents: false },
        errors: { ...state.errors, documents: toError(error) },
      }));
    }
  },

  selectSemester: async (id) => {
    if (id === get().selectedSemesterId) return;
    ++documentSeq;
    ++courseSeq;
    set((state) => ({
      selectedSemesterId: id,
      selectedCourseId: null,
      courses: [],
      coursesSemesterId: id,
      documents: [],
      documentsTotal: 0,
      courseKeyword: '',
      documentFilters: { ...initialFilters },
      errors: { semesters: state.errors.semesters, courses: null, documents: null },
    }));
    await get().fetchCourses(id, '');
  },

  selectCourse: async (id) => {
    if (id === get().selectedCourseId) return;
    set({ selectedCourseId: id, documents: [], documentsTotal: 0 });
    await get().fetchDocuments(id);
  },

  setCourseKeyword: async (keyword) => {
    set({ courseKeyword: keyword });
    await get().fetchCourses(get().selectedSemesterId, keyword, null);
  },

  setDocumentFilters: async (patch) => {
    const filters = { ...get().documentFilters, ...patch };
    set({ documentFilters: filters });
    await get().fetchDocuments(get().selectedCourseId, { filters });
  },

  refreshAll: async () => {
    await get().fetchSemesters();
  },

  createSemester: async (payload) => {
    const created = await createSemester(payload);
    await get().fetchSemesters({ selectId: created.id });
    return created;
  },

  updateSemester: async (id, payload) => {
    const updated = await updateSemester(id, payload);
    await get().fetchSemesters();
    return updated;
  },

  deleteSemester: async (id) => {
    await deleteSemester(id);
    if (get().selectedSemesterId === id) {
      ++documentSeq;
      ++courseSeq;
      set({
        selectedSemesterId: null,
        selectedCourseId: null,
        courses: [],
        documents: [],
        documentsTotal: 0,
      });
    }
    await get().fetchSemesters();
  },

  createCourse: async (payload) => {
    const created = await createCourse(payload);
    await get().fetchCourses(payload.semester_id, get().courseKeyword, created.id);
    return created;
  },

  updateCourse: async (id, payload) => {
    const updated = await updateCourse(id, payload);
    await get().fetchCourses(get().selectedSemesterId, get().courseKeyword, id);
    return updated;
  },

  deleteCourse: async (id) => {
    await deleteCourse(id);
    if (get().selectedCourseId === id) {
      ++documentSeq;
      set({ selectedCourseId: null, documents: [], documentsTotal: 0 });
    }
    await get().fetchCourses(get().selectedSemesterId, get().courseKeyword);
  },

  reset: () => {
    ++semesterSeq;
    ++courseSeq;
    ++documentSeq;
    set({
      ...initialState,
      documentFilters: { ...initialFilters },
      loading: { ...initialState.loading },
      errors: { ...initialState.errors },
    });
  },
}));
