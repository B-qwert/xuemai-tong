/** Mock 适配器与 API 错误契约测试。测试模式默认 Mock；真实路径单独显式验证。 */

import { describe, expect, it, vi } from 'vitest';

import { apiRequest, getApiMode, http } from '@/api/client';
import { createCourse, deleteCourse, listCourses, updateCourse } from '@/api/courses';
import { getCitation } from '@/api/citations';
import {
  getDocument,
  listDocumentChunks,
  listDocuments,
  reindexDocument,
  uploadDocument,
} from '@/api/documents';
import { getGraph } from '@/api/graph';
import { createSemester, deleteSemester, listSemesters } from '@/api/semesters';
import { getTask } from '@/api/tasks';

const ML_COURSE_ID = 'crs_01HQ0000000000000000011';
const ML_SEMESTER_ID = 'sem_01HQ0000000000000000003';
const DATA_STRUCTURE_SEMESTER_ID = 'sem_01HQ0000000000000000001';

function fileOf(name: string, content = '# 模拟笔记\n\n这是测试用自制内容。'): File {
  return new File([content], name, { type: 'text/markdown' });
}

describe('Mock 模式与真实模式边界', () => {
  it('Vitest 模式明确使用 Mock 适配器', () => {
    expect(getApiMode()).toBe('mock');
  });

  it('真实模式请求失败直接抛错，不回退到 Mock 数据', async () => {
    const requestSpy = vi.spyOn(http, 'request').mockRejectedValueOnce({
      code: 'NETWORK_ERROR',
      message: '无法连接后端服务，请确认服务已启动。',
    });
    await expect(apiRequest({ url: '/semesters' }, 'real')).rejects.toMatchObject({
      code: 'NETWORK_ERROR',
    });
    expect(requestSpy).toHaveBeenCalledTimes(1);
    requestSpy.mockRestore();
  });
});

describe('Mock 学期与课程 CRUD', () => {
  it('读取种子数据：3 个学期、6 门课程、8 份文档', async () => {
    expect((await listSemesters()).total).toBe(3);
    expect((await listCourses()).total).toBe(6);
    expect((await listDocuments({ page_size: 100 })).total).toBe(8);
  });

  it('创建学期、创建课程、编辑课程成功后才改变状态', async () => {
    const semester = await createSemester({
      name: '2026-2027学年第一学期',
      academic_year: '2026-2027',
      term_no: 1,
      note: '前端测试创建',
    });
    expect(semester.course_count).toBe(0);
    const page = await listSemesters();
    expect(page.items[0]?.id).toBe(semester.id);

    const course = await createCourse({
      semester_id: semester.id,
      name: '编译原理',
      code: 'CS301',
      credit: 3,
    });
    expect(course.semester_id).toBe(semester.id);
    expect(
      (await listCourses({ semester_id: semester.id })).items.map((item) => item.name),
    ).toEqual(['编译原理']);

    const updated = await updateCourse(course.id, {
      teacher: '测试教师',
      credit: 3.5,
      description: '词法与语法分析',
    });
    expect(updated.teacher).toBe('测试教师');
    expect(updated.credit).toBe(3.5);
    expect(updated.description).toBe('词法与语法分析');

    await deleteCourse(course.id);
    expect((await listCourses({ semester_id: semester.id })).total).toBe(0);
    await deleteSemester(semester.id);
    expect((await listSemesters()).total).toBe(3);
  });

  it('删除仍有课程的学期返回 409，不静默删除', async () => {
    await expect(deleteSemester(DATA_STRUCTURE_SEMESTER_ID)).rejects.toMatchObject({
      code: 'SEMESTER_HAS_COURSES',
      status: 409,
    });
    expect((await listSemesters()).total).toBe(3);
  });

  it('同名课程返回 409 COURSE_NAME_EXISTS，原列表不变', async () => {
    await expect(
      createCourse({ semester_id: ML_SEMESTER_ID, name: '机器学习' }),
    ).rejects.toMatchObject({
      code: 'COURSE_NAME_EXISTS',
      status: 409,
    });
    expect((await listCourses({ semester_id: ML_SEMESTER_ID })).total).toBe(2);
  });

  it('删除仍有资料的课程返回 409 COURSE_HAS_DOCUMENTS', async () => {
    await expect(deleteCourse(ML_COURSE_ID)).rejects.toMatchObject({
      code: 'COURSE_HAS_DOCUMENTS',
      status: 409,
    });
  });
});

describe('Mock 上传、去重与任务进度', () => {
  it('上传进度来自实际字节回调，后端进度只来自任务接口', async () => {
    const progress: number[] = [];
    const file = fileOf('前端测试-学习笔记.md');
    const response = await uploadDocument(
      file,
      { courseId: ML_COURSE_ID, title: '前端测试资料', doc_type: 'note' },
      (percent) => progress.push(percent),
    );
    expect(response.duplicate).toBe(false);
    expect(response.document.title).toBe('前端测试资料');
    expect(response.version.status).toBe('pending');
    expect(response.task?.status).toBe('queued');
    expect(response.task?.progress).toBe(0);
    expect(progress[0]).toBe(0);
    expect(progress[progress.length - 1]).toBe(100);
    expect(progress.every((value) => value >= 0 && value <= 100)).toBe(true);
    expect(progress.length).toBeGreaterThanOrEqual(2);

    const taskId = response.task?.id ?? '';
    const first = await getTask(taskId);
    expect(first).toMatchObject({ status: 'running', stage: 'parse', progress: 20 });
    expect((await getDocument(response.document.id)).current_version?.status).toBe('parsing');

    const second = await getTask(taskId);
    expect(second).toMatchObject({ status: 'running', stage: 'chunk', progress: 50 });
    const third = await getTask(taskId);
    expect(third).toMatchObject({ status: 'running', stage: 'embed', progress: 80 });
    const fourth = await getTask(taskId);
    expect(fourth).toMatchObject({ status: 'succeeded', stage: 'persist', progress: 100 });
    expect((await getDocument(response.document.id)).current_version?.status).toBe('ready');

    const docs = await listDocuments({ course_id: ML_COURSE_ID, page_size: 100 });
    expect(docs.items.some((item) => item.id === response.document.id)).toBe(true);
  });

  it('同名同大小文件按哈希去重模拟返回 duplicate=true 且不创建任务', async () => {
    const file = fileOf('重复文件.md', '同一份内容');
    const first = await uploadDocument(file, { courseId: ML_COURSE_ID, title: '首次上传' });
    const second = await uploadDocument(fileOf('重复文件.md', '同一份内容'), {
      courseId: ML_COURSE_ID,
      title: '再次上传',
    });
    expect(first.duplicate).toBe(false);
    expect(second.duplicate).toBe(true);
    expect(second.task).toBeNull();
    expect(second.document.id).toBe(first.document.id);
    expect((await listDocuments({ course_id: ML_COURSE_ID, page_size: 100 })).total).toBe(3);
  });

  it('不支持格式返回 415，API 不返回虚假上传成功', async () => {
    const file = new File(['not allowed'], 'malware.exe', { type: 'application/octet-stream' });
    await expect(uploadDocument(file, { courseId: ML_COURSE_ID })).rejects.toMatchObject({
      code: 'UNSUPPORTED_FORMAT',
      status: 415,
    });
    expect((await listDocuments({ course_id: ML_COURSE_ID, page_size: 100 })).total).toBe(2);
  });

  it('失败文档可通过 reindex 模拟重试并推进到 ready', async () => {
    const failed = await getDocument('doc_01HQ0000000000000000071');
    expect(failed.current_version?.status).toBe('failed');
    const result = await reindexDocument(failed.id);
    expect(result.task.status).toBe('queued');
    expect((await getDocument(failed.id)).current_version?.status).toBe('pending');
    for (let i = 0; i < 4; i += 1) await getTask(result.task.id);
    expect((await getDocument(failed.id)).current_version?.status).toBe('ready');
  });

  it('Mock 文档详情与分块来源为已有样例，不凭空伪造 chunk 文本', async () => {
    const doc = await getDocument('doc_01HQ0000000000000000010');
    const chunks = await listDocumentChunks(doc.id, { chunk_type: 'child', page_size: 50 });
    expect(chunks.total).toBe(1);
    expect(chunks.items[0]?.page_start).toBe(18);
    expect(chunks.items[0]?.content).toContain('梯度下降法是最基础的一阶迭代优化方法');
    expect(doc.versions?.[0]?.id).toBe('ver_01HQ0000000000000000010');
  });
});

describe('Mock 引用、错误与图谱查询约束', () => {
  it('引用不存在返回 404 错误信封', async () => {
    await expect(getCitation('cit-not-exist')).rejects.toMatchObject({
      code: 'CITATION_NOT_FOUND',
      status: 404,
    });
  });

  it('失效引用保留快照并标记 is_valid=false、file_available=false', async () => {
    const invalid = await getCitation('cit_01HQ0000000000000000003');
    expect(invalid.is_valid).toBe(false);
    expect(invalid.file_available).toBe(false);
    expect(invalid.file_url).toBeNull();
    expect(invalid.quote).toContain('时间片轮转调度');
  });

  it('图谱按根节点与关系筛选；其他根在 Mock 中返回空而非伪造节点', async () => {
    const overview = await getGraph({ root_type: 'overview', depth: 2 });
    expect(overview.meta.root_type).toBe('overview');
    expect(overview.meta.root_id).toBeNull();
    expect(overview.elements.nodes).toHaveLength(9);
    expect(overview.elements.edges).toHaveLength(8);

    const full = await getGraph({ root_type: 'course', root_id: ML_COURSE_ID, depth: 2 });
    expect(full.elements.nodes).toHaveLength(9);
    expect(full.elements.edges).toHaveLength(8);
    expect(full.meta.node_count).toBe(9);

    const relatedOnly = await getGraph({
      root_type: 'course',
      root_id: ML_COURSE_ID,
      relation_types: 'related_to',
      include_structural: false,
    });
    expect(relatedOnly.elements.edges.every((edge) => edge.data.type === 'related_to')).toBe(true);
    expect(relatedOnly.elements.edges).toHaveLength(2);

    const empty = await getGraph({ root_type: 'semester', root_id: DATA_STRUCTURE_SEMESTER_ID });
    expect(empty.elements.nodes).toEqual([]);
    expect(empty.meta.root_type).toBe('semester');
  });
});
