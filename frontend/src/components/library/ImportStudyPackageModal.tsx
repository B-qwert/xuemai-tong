/**
 * 导入学习包 ZIP：选择 .zip → 选择归入的学期/课程 → 上传。
 * 服务端完整校验后幂等导入，永远不调用模型；失败时展示后端返回的中文错误。
 */

import { useEffect, useState } from 'react';
import { Alert, Button, Modal, Progress, Select, Upload, message } from 'antd';
import { FileArchive, UploadCloud } from 'lucide-react';

import { getApiMode, isAbortedError, toApiError, type ApiError } from '@/api/client';
import { listCourses } from '@/api/courses';
import { importStudySitePackage } from '@/api/studySites';
import type { Course, Semester, StudySiteImportResponse } from '@/types/library';
import { formatFileSize } from '@/utils/format';

import styles from './ImportStudyPackageModal.module.css';

interface ImportStudyPackageModalProps {
  open: boolean;
  semesters: Semester[];
  defaultSemesterId: string | null;
  defaultCourseId: string | null;
  onCancel: () => void;
  onImported: (
    result: StudySiteImportResponse,
    target: { semesterId: string; courseId: string },
  ) => void | Promise<void>;
}

export function ImportStudyPackageModal({
  open,
  semesters,
  defaultSemesterId,
  defaultCourseId,
  onCancel,
  onImported,
}: ImportStudyPackageModalProps): React.ReactElement {
  const mode = getApiMode();
  const [semesterId, setSemesterId] = useState<string | null>(defaultSemesterId);
  const [courseId, setCourseId] = useState<string | null>(defaultCourseId);
  const [courses, setCourses] = useState<Course[]>([]);
  const [coursesLoading, setCoursesLoading] = useState(false);
  const [coursesError, setCoursesError] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [percent, setPercent] = useState<number | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (!open) return;
    setSemesterId(defaultSemesterId);
    setCourseId(defaultCourseId);
    setFile(null);
    setFileError(null);
    setError(null);
    setImporting(false);
    setPercent(null);
    setCoursesError(null);
  }, [open, defaultSemesterId, defaultCourseId]);

  useEffect(() => {
    if (!open || !semesterId) {
      setCourses([]);
      return;
    }
    const controller = new AbortController();
    setCoursesLoading(true);
    setCoursesError(null);
    void listCourses({ semester_id: semesterId, page_size: 100 }, controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        setCourses(page.items);
        setCourseId((previous) => {
          if (previous && page.items.some((course) => course.id === previous)) return previous;
          const preferred =
            semesterId === defaultSemesterId && defaultCourseId ? defaultCourseId : null;
          if (preferred && page.items.some((course) => course.id === preferred)) return preferred;
          return page.items[0]?.id ?? null;
        });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || isAbortedError(err)) return;
        setCourses([]);
        setCourseId(null);
        setCoursesError(toApiError(err).message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setCoursesLoading(false);
      });
    return () => controller.abort();
  }, [open, semesterId, defaultSemesterId, defaultCourseId]);

  const pickFile = (candidate: File): boolean => {
    setError(null);
    setPercent(null);
    setFileError(null);
    if (!candidate.name.toLowerCase().endsWith('.zip')) {
      setFile(null);
      setFileError('请选择 .zip 格式的学习包文件');
      return false;
    }
    if (candidate.size === 0) {
      setFile(null);
      setFileError('学习包是空文件，请重新导出后再导入');
      return false;
    }
    setFile(candidate);
    return false;
  };

  const handleImport = async (): Promise<void> => {
    if (importing) return;
    if (!file) {
      setFileError('请先选择学习包 ZIP 文件');
      return;
    }
    if (!semesterId || !courseId) {
      setError({ code: 'VALIDATION_ERROR', message: '请选择要归入的学期和课程' });
      return;
    }
    if (mode === 'mock') {
      setError({
        code: 'STUDY_SITE_MOCK',
        message: 'Mock 模拟模式不会真实导入学习包，请切换到真实 API 模式后使用。',
      });
      return;
    }
    setImporting(true);
    setError(null);
    setPercent(0);
    try {
      const result = await importStudySitePackage(file, courseId, {
        onProgress: (value) => setPercent(value),
      });
      message.success(result.message);
      await onImported(result, { semesterId, courseId });
      onCancel();
    } catch (err) {
      if (!isAbortedError(err)) setError(toApiError(err));
    } finally {
      setImporting(false);
    }
  };

  return (
    <Modal
      open={open}
      title="导入学习包 ZIP"
      width={560}
      destroyOnHidden
      maskClosable={!importing}
      closable={!importing}
      onCancel={() => {
        if (!importing) onCancel();
      }}
      footer={[
        <Button key="cancel" disabled={importing} onClick={onCancel}>
          取消
        </Button>,
        <Button
          key="import"
          type="primary"
          icon={<FileArchive size={15} aria-hidden="true" />}
          loading={importing}
          disabled={!file || !courseId || !semesterId}
          onClick={() => void handleImport()}
        >
          {importing ? '正在校验并导入…' : '导入学习包'}
        </Button>,
      ]}
    >
      <div className={styles.body}>
        <p className={styles.lead}>
          导入别人分享的学习包，会直接复用其中的讲解、题目与解答，<strong>不调用模型</strong>
          。导入后作为一条“导入学习网页”资料出现在资料库里，只承载学习网页，不是可检索的原文资料。
        </p>

        <label className={styles.label} htmlFor="study-package-file">
          学习包文件（.zip）
        </label>
        <Upload.Dragger
          id="study-package-file"
          accept=".zip,application/zip"
          maxCount={1}
          disabled={importing}
          fileList={
            file ? [{ uid: 'study-package', name: file.name, size: file.size, status: 'done' }] : []
          }
          beforeUpload={(candidate) => pickFile(candidate as File)}
          onRemove={() => {
            if (importing) return false;
            setFile(null);
            setFileError(null);
            setPercent(null);
            return false;
          }}
        >
          <p className={styles.uploadIcon} aria-hidden="true">
            <UploadCloud size={24} />
          </p>
          <p className={styles.uploadTitle}>点击选择，或把学习包 ZIP 拖到这里</p>
          <p className={styles.uploadHint}>
            仅接受学脉通导出的学习包；≤ 50 MB。损坏、缺清单、路径不安全或版本不符的包会被拒绝。
          </p>
        </Upload.Dragger>
        {fileError && (
          <p className={styles.fieldError} role="alert">
            {fileError}
          </p>
        )}
        {file && (
          <p className={styles.fileMeta}>
            已选择：{file.name}（{formatFileSize(file.size)}）
          </p>
        )}

        <div className={styles.targetGrid}>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="study-package-semester">
              归入学期
            </label>
            <Select<string>
              id="study-package-semester"
              className={styles.select}
              placeholder="选择学期"
              value={semesterId ?? undefined}
              disabled={importing || semesters.length === 0}
              onChange={(value) => {
                setSemesterId(value);
                setCourseId(null);
              }}
              options={semesters.map((semester) => ({ value: semester.id, label: semester.name }))}
            />
          </div>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="study-package-course">
              归入课程
            </label>
            <Select<string>
              id="study-package-course"
              className={styles.select}
              placeholder={coursesLoading ? '正在加载课程…' : '选择课程'}
              value={courseId ?? undefined}
              loading={coursesLoading}
              disabled={importing || coursesLoading || !semesterId || courses.length === 0}
              onChange={(value) => setCourseId(value)}
              options={courses.map((course) => ({ value: course.id, label: course.name }))}
            />
          </div>
        </div>
        {coursesError && (
          <p className={styles.fieldError} role="alert">
            课程列表加载失败：{coursesError}
          </p>
        )}
        {!coursesLoading && !coursesError && semesterId && courses.length === 0 && (
          <p className={styles.fieldError}>该学期还没有课程，请先新建课程再导入学习包。</p>
        )}

        {importing && (
          <div className={styles.progress}>
            <Progress percent={percent ?? 0} size="small" status="active" />
            <span>正在上传并校验 manifest、文件哈希与路径安全，请稍候…</span>
          </div>
        )}

        {error && (
          <Alert
            type="error"
            showIcon
            message="导入失败，未创建任何学习网页"
            description={error.message}
            className={styles.alert}
          />
        )}
      </div>
    </Modal>
  );
}
