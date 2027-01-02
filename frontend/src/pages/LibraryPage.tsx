/** 资料管理：学期 → 课程 → 资料三级组织，含 CRUD、筛选、上传与任务状态。 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Input, Popconfirm, Select, Tag, Tooltip, message } from 'antd';
import {
  BookOpen,
  FileText,
  GraduationCap,
  PackageOpen,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Trash2,
  Upload,
} from 'lucide-react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';

import { getApiMode, toApiError, type ApiError } from '@/api/client';
import { getDocument, reindexDocument } from '@/api/documents';
import { fetchSettings } from '@/api/system';
import { CourseFormModal } from '@/components/library/CourseFormModal';
import { SemesterFormModal } from '@/components/library/SemesterFormModal';
import { ImportStudyPackageModal } from '@/components/library/ImportStudyPackageModal';
import { StudySiteActions } from '@/components/library/StudySiteActions';
import { UploadModal } from '@/components/library/UploadModal';
import { ModeBadge } from '@/components/common/ModeBadge';
import { DocumentStatusBadge } from '@/components/common/StatusBadge';
import { EmptyState, ErrorState, LoadingState } from '@/components/common/StateViews';
import { DEFAULT_MAX_UPLOAD_MB } from '@/utils/upload';
import { useTaskPolling } from '@/hooks/useTaskPolling';
import { useLibraryStore } from '@/stores/libraryStore';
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
  StudySiteImportResponse,
  Task,
} from '@/types/library';
import { DOC_TYPE_LABEL, DOC_STATUS_LABEL, isProcessingStatus } from '@/utils/labels';
import { formatDateTime } from '@/utils/format';
import { getTaskError } from '@/utils/task';

import shared from '@/styles/shared.module.css';
import styles from './LibraryPage.module.css';

function TaskWatcher({
  taskId,
  onSettled,
  onError,
}: {
  taskId: string;
  onSettled: (task: Task) => void;
  onError: (error: ApiError) => void;
}): null {
  useTaskPolling(taskId, { onSettled, onError });
  return null;
}

export function LibraryPage(): React.ReactElement {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    semesters,
    courses,
    documents,
    documentsTotal,
    selectedSemesterId,
    selectedCourseId,
    courseKeyword,
    documentFilters,
    loading,
    errors,
    fetchSemesters,
    fetchCourses,
    fetchDocuments,
    selectSemester,
    selectCourse,
    setDocumentFilters,
    refreshAll,
    createSemester,
    updateSemester,
    deleteSemester,
    createCourse,
    updateCourse,
    deleteCourse,
  } = useLibraryStore();
  const mode = getApiMode();

  const [semesterModal, setSemesterModal] = useState<{ open: boolean; editing: Semester | null }>({
    open: false,
    editing: null,
  });
  const [courseModal, setCourseModal] = useState<{ open: boolean; editing: Course | null }>({
    open: false,
    editing: null,
  });
  const [uploadOpen, setUploadOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [maxUploadMb, setMaxUploadMb] = useState(DEFAULT_MAX_UPLOAD_MB);
  const [docKeyword, setDocKeyword] = useState(documentFilters.keyword);
  const [watchedTasks, setWatchedTasks] = useState<string[]>([]);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [docFiltersOpen, setDocFiltersOpen] = useState(false);

  const initialLookup = useRef({
    semesterId: searchParams.get('semester_id'),
    courseId: searchParams.get('course_id'),
  });
  const didInit = useRef(false);
  const autoUploadHandled = useRef(false);

  useEffect(() => {
    if (didInit.current) return;
    didInit.current = true;
    void (async () => {
      await fetchSemesters({ selectId: initialLookup.current.semesterId });
      if (initialLookup.current.courseId) {
        await selectCourse(initialLookup.current.courseId);
      }
    })();
  }, [fetchSemesters, selectCourse]);

  useEffect(() => {
    const controller = new AbortController();
    const loadSettings = async (): Promise<void> => {
      try {
        const settings = await fetchSettings(controller.signal);
        if (!controller.signal.aborted) {
          setMaxUploadMb(settings.limits?.max_upload_mb ?? DEFAULT_MAX_UPLOAD_MB);
        }
      } catch {
        // 配置读取失败时采用契约默认 50 MB，仅影响前端体验提示；提交时仍以后端校验为准。
      }
    };
    void loadSettings();
    return () => controller.abort();
  }, []);

  useEffect(() => {
    setDocKeyword(documentFilters.keyword);
  }, [documentFilters.keyword, selectedCourseId]);

  const selectedSemester = useMemo(
    () => semesters.find((item) => item.id === selectedSemesterId) ?? null,
    [semesters, selectedSemesterId],
  );
  const selectedCourse = useMemo(
    () => courses.find((item) => item.id === selectedCourseId) ?? null,
    [courses, selectedCourseId],
  );
  // ★ 阶段六发布前修正：是否继续轮询必须结合该版本自己的任务状态。
  //   `chunking` + `succeeded` 已结束（阶段六完成态），不应继续每 5s 刷新；
  //   `chunking` + `running`/`queued` 仍在处理，需要继续轮询。
  const hasProcessing = documents.some((doc) =>
    isProcessingStatus(doc.current_version?.status, doc.current_version?.current_task_status),
  );

  // 有非 ready 文档时每 5 s 静默刷新当前资料列表，离开页面或全部 ready 后停止。
  useEffect(() => {
    if (!selectedCourseId || !hasProcessing) return;
    const timer = window.setInterval(() => {
      void fetchDocuments(selectedCourseId, { silent: true });
    }, 5_000);
    return () => window.clearInterval(timer);
  }, [selectedCourseId, hasProcessing, fetchDocuments]);

  useEffect(() => {
    if (autoUploadHandled.current || searchParams.get('upload') !== '1' || !selectedCourseId)
      return;
    autoUploadHandled.current = true;
    setUploadOpen(true);
    const next = new URLSearchParams(searchParams);
    next.delete('upload');
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams, selectedCourseId]);

  const handleSemesterSave = async (payload: SemesterCreate | SemesterUpdate): Promise<void> => {
    if (semesterModal.editing) {
      await updateSemester(semesterModal.editing.id, payload as SemesterUpdate);
      message.success('学期已更新');
    } else {
      await createSemester(payload as SemesterCreate);
      message.success('学期已创建');
    }
  };

  const handleCourseSave = async (payload: CourseCreate | CourseUpdate): Promise<void> => {
    if (courseModal.editing) {
      await updateCourse(courseModal.editing.id, payload as CourseUpdate);
      message.success('课程已更新');
    } else {
      await createCourse(payload as CourseCreate);
      message.success('课程已创建');
    }
  };

  const handleDeleteSemester = async (semester: Semester): Promise<void> => {
    setActionError(null);
    try {
      await deleteSemester(semester.id);
      setActionError(null);
      message.success('学期已删除');
    } catch (error) {
      setActionError(toApiError(error));
      message.error(`删除失败：${toApiError(error).message}`);
    }
  };

  const handleDeleteCourse = async (course: Course): Promise<void> => {
    setActionError(null);
    try {
      await deleteCourse(course.id);
      setActionError(null);
      message.success('课程已删除');
    } catch (error) {
      setActionError(toApiError(error));
      message.error(`删除失败：${toApiError(error).message}`);
    }
  };

  const handleRetry = async (doc: DocumentListItem): Promise<void> => {
    if (retryingId) return;
    setRetryingId(doc.id);
    try {
      const result = await reindexDocument(doc.id);
      setWatchedTasks((current) =>
        current.includes(result.task.id) ? current : [...current, result.task.id],
      );
    message.success('已开始重新整理资料');
      await refreshAll();
    } catch (error) {
    message.error(`重新整理失败：${toApiError(error).message}`);
    } finally {
      setRetryingId(null);
    }
  };

  const handleTaskSettled =
    (taskId: string) =>
    (task: Task): void => {
      setWatchedTasks((current) => current.filter((id) => id !== taskId));
      if (task.status === 'succeeded') {
    message.success('资料已重新整理好');
      } else if (task.status === 'failed') {
        const failure = getTaskError(task);
    message.error(`重新整理失败：${failure.message ?? '暂时没有详细原因'}`);
      } else {
    message.info('已取消重新整理');
      }
      void refreshAll();
    };

  const handleTaskError =
    (taskId: string) =>
    (error: ApiError): void => {
      setWatchedTasks((current) => current.filter((id) => id !== taskId));
      message.error(`任务状态查询失败：${error.message}（${error.code}）`);
      void refreshAll();
    };

  const handleStudyPackageImported = async (
    result: StudySiteImportResponse,
    target: { semesterId: string; courseId: string },
  ): Promise<void> => {
    let { semesterId, courseId } = target;
    if (result.duplicate) {
      // 幂等命中时页面属于原有资料记录：切到那条记录所在的学期/课程，而不是所选的新课程。
      try {
        const existing = await getDocument(result.site.document_id);
        semesterId = existing.semester_id ?? semesterId;
        courseId = existing.course_id;
      } catch {
        // 详情读取失败不阻断刷新；仍保留导入成功结果并刷新当前资料库。
      }
    }
    if (semesterId !== selectedSemesterId) await selectSemester(semesterId);
    if (courseId !== selectedCourseId) await selectCourse(courseId);
    await refreshAll();
  };

  const hasActiveFilters = Boolean(
    documentFilters.docType || documentFilters.status || documentFilters.keyword.trim(),
  );

  return (
    <div className={shared.page}>
      {watchedTasks.map((taskId) => (
        <TaskWatcher
          key={taskId}
          taskId={taskId}
          onSettled={handleTaskSettled(taskId)}
          onError={handleTaskError(taskId)}
        />
      ))}

      <header className={shared.pageHeader}>
        <div className={shared.pageHeaderText}>
          <h1 className={shared.pageTitle}>资料库</h1>
          <p className={shared.pageSubtitle}>按学期和课程放好资料，剩下的交给学脉通。</p>
        </div>
        <div className={shared.headerActions}>
          <ModeBadge mode={mode} compact />
          <Button
            type="primary"
            icon={<Plus size={16} aria-hidden="true" />}
            onClick={() => setSemesterModal({ open: true, editing: null })}
          >
            新建学期
          </Button>
        </div>
      </header>

      {errors.semesters && semesters.length > 0 && (
        <Alert
          type="error"
          showIcon
          message="学期列表刷新失败，当前显示上一次成功结果"
          description={`${errors.semesters.code} · ${errors.semesters.message}`}
          action={
            <Button size="small" onClick={() => void refreshAll()}>
              重试
            </Button>
          }
        />
      )}
      {actionError && (
        <Alert
          type="error"
          showIcon
          closable
          onClose={() => setActionError(null)}
          message="操作失败，数据未变更"
          description={`${actionError.code} · ${actionError.message}`}
        />
      )}

      <div className={styles.workspace}>
        <section className={`${styles.panel} ${styles.semesterPanel}`} aria-label="学期列表">
          <div className={styles.panelHead}>
            <div className={styles.panelTitleWrap}>
              <GraduationCap size={17} aria-hidden="true" />
              <h2>学期</h2>
              <span className={styles.count}>{semesters.length}</span>
            </div>
          </div>
          <div className={styles.scrollArea}>
            {loading.semesters && semesters.length === 0 ? (
              <LoadingState label="正在加载学期" rows={4} />
            ) : errors.semesters && semesters.length === 0 ? (
              <ErrorState
                error={errors.semesters}
                title="学期加载失败"
                compact
                onRetry={() => void fetchSemesters()}
              />
            ) : semesters.length === 0 ? (
              <EmptyState
                title="创建你的第一个学期"
                description="先建立学期，再添加课程与资料。"
                compact
                action={
                  <Button
                    type="primary"
                    size="small"
                    icon={<Plus size={14} aria-hidden="true" />}
                    onClick={() => setSemesterModal({ open: true, editing: null })}
                  >
                    新建学期
                  </Button>
                }
              />
            ) : (
              <ul className={styles.itemList}>
                {semesters.map((semester) => {
                  const active = semester.id === selectedSemesterId;
                  return (
                    <li
                      key={semester.id}
                      className={`${styles.listItem} ${active ? styles.active : ''}`}
                    >
                      <div className={styles.itemRow}>
                        <button
                          type="button"
                          className={styles.selectButton}
                          aria-pressed={active}
                          aria-label={`选择学期 ${semester.name}`}
                          onClick={() => void selectSemester(semester.id)}
                        >
                          <span className={styles.itemTitle}>{semester.name}</span>
                          <span className={styles.itemSub}>
                            {semester.academic_year} · {semester.course_count} 门课程
                          </span>
                        </button>
                        <div className={styles.itemActions}>
                          <Tooltip title="编辑学期">
                            <Button
                              type="text"
                              size="small"
                              icon={<Pencil size={13} aria-hidden="true" />}
                              aria-label={`编辑学期 ${semester.name}`}
                              onClick={() => setSemesterModal({ open: true, editing: semester })}
                            />
                          </Tooltip>
                          <Popconfirm
                            title={`确认删除学期“${semester.name}”？`}
                            description="仅当学期下没有课程时可删除；删除后不可恢复。"
                            okText="确认删除"
                            cancelText="取消"
                            onConfirm={() => handleDeleteSemester(semester)}
                          >
                            <Button
                              type="text"
                              size="small"
                              danger
                              icon={<Trash2 size={13} aria-hidden="true" />}
                              aria-label={`删除学期 ${semester.name}`}
                            />
                          </Popconfirm>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>

        <section className={`${styles.panel} ${styles.coursePanel}`} aria-label="课程列表">
          <div className={styles.panelHead}>
            <div className={styles.panelTitleWrap}>
              <BookOpen size={17} aria-hidden="true" />
              <h2>课程</h2>
              <span className={styles.count}>{courses.length}</span>
            </div>
            <Tooltip title={selectedSemesterId ? '新建课程' : '请先选择学期'}>
              <Button
                type="text"
                size="small"
                icon={<Plus size={15} aria-hidden="true" />}
                aria-label="新建课程"
                disabled={!selectedSemesterId}
                onClick={() => setCourseModal({ open: true, editing: null })}
              />
            </Tooltip>
          </div>
          <div className={styles.searchRow}>
            <Input.Search
              key={selectedSemesterId ?? 'no-semester'}
              defaultValue={courseKeyword}
              allowClear
              disabled={!selectedSemesterId}
              placeholder="筛选课程名称或教师"
              aria-label="筛选课程"
              prefix={<Search size={14} aria-hidden="true" />}
              onSearch={(value) => void fetchCourses(selectedSemesterId, value, null)}
            />
          </div>
          <div className={styles.scrollArea}>
            {!selectedSemesterId ? (
              <EmptyState title="先选择或创建学期" description="课程会归属于选中的学期。" compact />
            ) : loading.courses && courses.length === 0 ? (
              <LoadingState label="正在加载课程" rows={4} />
            ) : errors.courses && courses.length === 0 ? (
              <ErrorState
                error={errors.courses}
                title="课程加载失败"
                compact
                onRetry={() => void fetchCourses(selectedSemesterId, courseKeyword)}
              />
            ) : courses.length === 0 ? (
              <EmptyState
                title={courseKeyword.trim() ? '没有匹配的课程' : '该学期还没有课程'}
                description={
                  courseKeyword.trim()
                    ? '可清空搜索关键词后重试。'
                    : '创建课程后即可归档这门课的学习资料。'
                }
                compact
                action={
                  courseKeyword.trim() ? (
                    <Button
                      size="small"
                      onClick={() => void fetchCourses(selectedSemesterId, '', null)}
                    >
                      清空筛选
                    </Button>
                  ) : (
                    <Button
                      size="small"
                      type="primary"
                      icon={<Plus size={14} aria-hidden="true" />}
                      onClick={() => setCourseModal({ open: true, editing: null })}
                    >
                      新建课程
                    </Button>
                  )
                }
              />
            ) : (
              <ul className={styles.itemList}>
                {courses.map((course) => {
                  const active = course.id === selectedCourseId;
                  return (
                    <li
                      key={course.id}
                      className={`${styles.listItem} ${active ? styles.active : ''}`}
                    >
                      <div className={styles.itemRow}>
                        <button
                          type="button"
                          className={styles.selectButton}
                          aria-pressed={active}
                          aria-label={`选择课程 ${course.name}`}
                          onClick={() => void selectCourse(course.id)}
                        >
                          <span className={styles.itemTitle}>{course.name}</span>
                          <span className={styles.itemSub}>
                            {[course.code, course.teacher].filter(Boolean).join(' · ') ||
                              '未填写课程代码与教师'}
                          </span>
                          <span className={styles.itemMeta}>
                            资料 {course.document_count ?? '—'} · 概念 {course.concept_count ?? '—'}
                          </span>
                        </button>
                        <div className={styles.itemActions}>
                          <Tooltip title="编辑课程">
                            <Button
                              type="text"
                              size="small"
                              icon={<Pencil size={13} aria-hidden="true" />}
                              aria-label={`编辑课程 ${course.name}`}
                              onClick={() => setCourseModal({ open: true, editing: course })}
                            />
                          </Tooltip>
                          <Popconfirm
                            title={`确认删除课程“${course.name}”？`}
                            description="仅当课程下没有资料时可删除；删除后不可恢复。"
                            okText="确认删除"
                            cancelText="取消"
                            onConfirm={() => handleDeleteCourse(course)}
                          >
                            <Button
                              type="text"
                              size="small"
                              danger
                              icon={<Trash2 size={13} aria-hidden="true" />}
                              aria-label={`删除课程 ${course.name}`}
                            />
                          </Popconfirm>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>

        <section className={`${styles.panel} ${styles.documentPanel}`} aria-label="资料列表">
          <div className={styles.docHead}>
            <div className={styles.docHeadMain}>
              <div className={styles.panelTitleWrap}>
                <FileText size={17} aria-hidden="true" />
                <h2>资料</h2>
                <span className={styles.count}>{documentsTotal}</span>
              </div>
              <div className={styles.docSub}>
                {selectedCourse && selectedSemester
                  ? `${selectedSemester.name} / ${selectedCourse.name}`
                  : '选择课程后查看其资料'}
              </div>
            </div>
            <div className={styles.docHeadActions}>
              <Tooltip title={selectedCourse ? '导入别人分享的学习包（不调用模型）' : '请先选择课程'}>
                <Button
                  icon={<PackageOpen size={15} aria-hidden="true" />}
                  disabled={!selectedCourseId}
                  onClick={() => setImportOpen(true)}
                >
                  导入学习包 ZIP
                </Button>
              </Tooltip>
              <Tooltip title={selectedCourse ? '上传资料' : '请先选择课程'}>
                <Button
                  type="primary"
                  icon={<Upload size={15} aria-hidden="true" />}
                  disabled={!selectedCourseId}
                  onClick={() => setUploadOpen(true)}
                >
                  上传资料
                </Button>
              </Tooltip>
            </div>
          </div>

          <div className={styles.filters} aria-label="资料筛选">
            <Input.Search
              className={styles.keywordSearch}
              value={docKeyword}
              allowClear
              disabled={!selectedCourseId}
              placeholder="搜索资料标题、课程或学期"
              aria-label="搜索资料"
              prefix={<Search size={14} aria-hidden="true" />}
              onChange={(event) => {
                const value = event.target.value;
                setDocKeyword(value);
                if (value === '') void setDocumentFilters({ keyword: '' });
              }}
              onSearch={(value) => void setDocumentFilters({ keyword: value })}
            />
            <Button
              size="small"
              icon={<SlidersHorizontal size={13} aria-hidden="true" />}
              type={docFiltersOpen || hasActiveFilters ? 'default' : 'text'}
              disabled={!selectedCourseId}
              onClick={() => setDocFiltersOpen((value) => !value)}
            >
              筛选{docFiltersOpen ? ' ▴' : ' ▾'}
            </Button>
            {hasActiveFilters && (
              <Button
                type="link"
                size="small"
                onClick={() =>
                  void setDocumentFilters({ docType: undefined, status: undefined, keyword: '' })
                }
              >
                清除筛选
              </Button>
            )}
          </div>
          {docFiltersOpen && (
            <div className={styles.filterPanel}>
              <Select<DocType>
                className={styles.filterSelect}
                aria-label="按资料类型筛选"
                placeholder="全部类型"
                allowClear
                disabled={!selectedCourseId}
                value={documentFilters.docType}
                onChange={(value) => void setDocumentFilters({ docType: value })}
                options={(Object.keys(DOC_TYPE_LABEL) as DocType[]).map((value) => ({
                  value,
                  label: DOC_TYPE_LABEL[value],
                }))}
              />
              <Select<DocumentStatus>
                className={styles.filterSelect}
                aria-label="按资料状态筛选"
                placeholder="全部状态"
                allowClear
                disabled={!selectedCourseId}
                value={documentFilters.status}
                onChange={(value) => void setDocumentFilters({ status: value })}
                options={(Object.keys(DOC_STATUS_LABEL) as DocumentStatus[]).map((value) => ({
                  value,
                  label: DOC_STATUS_LABEL[value],
                }))}
              />
            </div>
          )}

          <div className={`${styles.scrollArea} ${styles.docScroll}`}>
            {!selectedCourseId ? (
              <EmptyState
                title="请选择一门课程"
                description="资料按课程归档。先在中间栏选择课程，或创建新课程来上传资料。"
                compact
              />
            ) : loading.documents && documents.length === 0 ? (
              <LoadingState label="正在加载资料" rows={5} />
            ) : errors.documents && documents.length === 0 ? (
              <ErrorState
                error={errors.documents}
                title="资料加载失败"
                onRetry={() => void fetchDocuments(selectedCourseId)}
              />
            ) : documents.length === 0 ? (
              <EmptyState
                title={hasActiveFilters ? '没有符合筛选条件的资料' : '这门课还没有资料'}
                description={
                  hasActiveFilters
                    ? '可清除或调整筛选条件后重试。'
                    : '上传第一份资料，开始积累可溯源的学习档案。'
                }
                action={
                  hasActiveFilters ? (
                    <Button
                      size="small"
                      onClick={() =>
                        void setDocumentFilters({
                          docType: undefined,
                          status: undefined,
                          keyword: '',
                        })
                      }
                    >
                      清除筛选
                    </Button>
                  ) : (
                    <Button
                      type="primary"
                      size="small"
                      icon={<Upload size={14} aria-hidden="true" />}
                      onClick={() => setUploadOpen(true)}
                    >
                      上传第一份资料
                    </Button>
                  )
                }
              />
            ) : (
              <div className={styles.docList}>
                {documents.map((doc) => {
                  const version = doc.current_version;
                  const status = version?.status ?? 'pending';
                  const site = doc.study_site ?? null;
                  const isImportedSiteDoc = Boolean(site) && !version;
                  return (
                    <article key={doc.id} className={styles.docCard}>
                      <div className={styles.docCardMain}>
                        <span className={styles.docIcon} aria-hidden="true">
                          <FileText size={19} />
                        </span>
                        <div className={styles.docInfo}>
                          <div className={styles.docTitleRow}>
                            <h3 className={styles.docTitle}>{doc.title}</h3>
                            {isImportedSiteDoc ? (
                              <Tag className={styles.studyTag}>学习网页</Tag>
                            ) : (
                              <DocumentStatusBadge
                                status={status}
                                taskStatus={version?.current_task_status}
                              />
                            )}
                          </div>
                          <div className={styles.docMeta}>
                            <Tag className={styles.typeTag}>
                              {isImportedSiteDoc ? '导入学习网页' : DOC_TYPE_LABEL[doc.doc_type]}
                            </Tag>
                            <span>
                              {isImportedSiteDoc
                                ? '仅学习页面 · 不参与原文检索'
                                : `更新于 ${formatDateTime(doc.updated_at)}`}
                            </span>
                          </div>
                          {site && (
                            <div className={styles.docFoot}>
                              <span className={styles.docUpdated}>
                                学习网页 · {site.section_count} 章 / {site.question_count} 题
                                {site.origin === 'imported' ? ' · 导入包' : ' · 已缓存'}
                              </span>
                            </div>
                          )}
                          {status === 'failed' && (
                            <div className={styles.docFoot}>
                              <span className={styles.failureText}>
                                {version?.error_message || '处理失败，请稍后重试'}
                              </span>
                            </div>
                          )}
                        </div>
                      </div>
                      <div className={styles.docActions}>
                        <Link to={`/library/documents/${doc.id}`} className={styles.detailLink}>
                          查看详情
                        </Link>
                        {status === 'failed' && (
                          <Button
                            size="small"
                            icon={<RefreshCw size={13} aria-hidden="true" />}
                            loading={retryingId === doc.id}
                            disabled={retryingId !== null}
                            onClick={() => void handleRetry(doc)}
                          >
                            重试索引
                          </Button>
                        )}
                        <StudySiteActions document={doc} onChanged={refreshAll} />
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
            {errors.documents && documents.length > 0 && (
              <div className={styles.inlineError}>
                <Alert
                  type="warning"
                  showIcon
                  message="刷新资料列表失败，当前显示上一次结果"
                  description={`${errors.documents.code} · ${errors.documents.message}`}
                />
              </div>
            )}
          </div>
        </section>
      </div>

      <SemesterFormModal
        open={semesterModal.open}
        semester={semesterModal.editing}
        onCancel={() => setSemesterModal({ open: false, editing: null })}
        onSave={handleSemesterSave}
      />
      <CourseFormModal
        open={courseModal.open}
        semesterId={selectedSemesterId}
        course={courseModal.editing}
        onCancel={() => setCourseModal({ open: false, editing: null })}
        onSave={handleCourseSave}
      />
      <UploadModal
        open={uploadOpen}
        courseId={selectedCourseId}
        courseName={selectedCourse?.name}
        maxUploadMb={maxUploadMb}
        onCancel={() => setUploadOpen(false)}
        onCompleted={refreshAll}
        onOpenExisting={(documentId) => {
          setUploadOpen(false);
          navigate(`/library/documents/${documentId}`);
        }}
      />
      <ImportStudyPackageModal
        open={importOpen}
        semesters={semesters}
        defaultSemesterId={selectedSemesterId}
        defaultCourseId={selectedCourseId}
        onCancel={() => setImportOpen(false)}
        onImported={handleStudyPackageImported}
      />
    </div>
  );
}
