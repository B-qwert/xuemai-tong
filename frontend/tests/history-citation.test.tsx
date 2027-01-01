/** 阶段八第二轮引用：角色只取最终契约 is_current；精确文件地址与语义状态独立。 */

import { render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { CitationDrawer } from '@/components/citations/CitationDrawer';
import type { CitationDetail, CitationSummary } from '@/types/chat';
import {
  canOpenCitationVersionFile,
  citationFileTargetsVersion,
  resolveCitationSummaryRole,
  resolveCitationVersionRole,
} from '@/utils/citationSource';

const getCitationMock = vi.hoisted(() => vi.fn());

vi.mock('@/api/citations', () => ({ getCitation: getCitationMock }));

const STRUCTURE_DOC = 'doc_01HQ0000000000000000001';
const V1 = 'ver_01HQ0000000000000000001';
const V3 = 'ver_01HQ0000000000000000003';

const SUMMARY: CitationSummary = {
  citation_index: 1,
  citation_id: 'cit_history_fixture',
  document_title: '数据结构课件',
  course_name: '数据结构',
  semester_name: '2024-2025学年第一学期',
  is_current: false,
};

function detailFor(
  versionId: string,
  versionNo = 1,
  isCurrent: boolean | null | undefined = false,
): CitationDetail {
  return {
    id: 'cit_history_fixture',
    message_id: 'msg_history_fixture',
    citation_index: 1,
    chunk_id: `chunk_${versionId}_fixture`,
    document: { id: STRUCTURE_DOC, title: '数据结构课件', doc_type: 'slide' },
    version: {
      id: versionId,
      version_no: versionNo,
      file_ext: 'pdf',
      ...(isCurrent !== undefined ? { is_current: isCurrent } : {}),
    },
    semester: { id: 'sem_01HQ0000000000000000001', name: '2024-2025学年第一学期' },
    course: { id: 'crs_01HQ0000000000000000001', name: '数据结构' },
    page_no: null,
    section_path: null,
    quote: '仅用于核对版本角色与文件地址的测试摘录。',
    char_offset_start: 0,
    char_offset_end: 20,
    relevance: null,
    is_valid: true,
    file_available: true,
    file_url: `/api/v1/documents/${STRUCTURE_DOC}/versions/${versionId}/file`,
    semantic_support: 'not_checked',
    created_at: '2026-12-24T00:00:00Z',
  };
}

function detailWithoutCurrent(versionId: string, versionNo = 1): CitationDetail {
  const detail = detailFor(versionId, versionNo);
  if (detail.version) delete detail.version.is_current;
  return detail;
}

beforeEach(() => {
  getCitationMock.mockReset();
});

describe('引用版本角色只取最终权威 is_current', () => {
  it('CitationDetail 嵌套 version.is_current：true 当前、false 历史、null/缺失未知，仅按版本号不推断', () => {
    expect(resolveCitationVersionRole(detailFor(V1, 2, false))).toMatchObject({
      role: 'historical',
      source: 'citation_detail',
      reason: null,
    });
    expect(resolveCitationVersionRole(detailFor(V1, 1, true))).toMatchObject({
      role: 'current',
      source: 'citation_detail',
      reason: null,
    });
    expect(resolveCitationVersionRole(detailFor(V1, 1, null))).toMatchObject({
      role: 'unknown',
      source: 'unknown',
    });
    expect(resolveCitationVersionRole(detailFor(V1, 1, null)).reason).toContain('is_current=null');
    expect(resolveCitationVersionRole(detailWithoutCurrent(V1))).toMatchObject({
      role: 'unknown',
      source: 'unknown',
    });
    expect(resolveCitationVersionRole(detailWithoutCurrent(V1)).reason).toContain('旧接口未提供');
    // 即使没有 document 元数据，也不能改用 current_version_id/version_no 猜测；直接读权威布尔值。
    expect(resolveCitationVersionRole({ ...detailFor(V1, 1, true), document: null }).role).toBe(
      'current',
    );
    expect(resolveCitationVersionRole({ ...detailFor(V1), version: null }).role).toBe('unknown');
  });

  it('CitationSummary.is_current 位于顶层，与 CitationDetail 的嵌套结构分别读取', () => {
    expect(resolveCitationSummaryRole({ is_current: true })).toMatchObject({
      role: 'current',
      source: 'citation_summary',
    });
    expect(resolveCitationSummaryRole({ is_current: false })).toMatchObject({
      role: 'historical',
      source: 'citation_summary',
    });
    expect(resolveCitationSummaryRole({ is_current: null }).role).toBe('unknown');
    expect(resolveCitationSummaryRole({}).role).toBe('unknown');
    expect(resolveCitationSummaryRole({}).reason).toContain('旧引用事件未提供 is_current');
  });

  it('file_url 必须精确包含引用的 document_id + version_id；不得用当前版本或重拼 URL 代替', () => {
    const old = detailFor(V1);
    expect(citationFileTargetsVersion(old)).toBe(true);
    expect(canOpenCitationVersionFile(old)).toBe(true);
    const currentUrl = `/api/v1/documents/${STRUCTURE_DOC}/versions/${V3}/file`;
    expect(citationFileTargetsVersion({ ...old, file_url: currentUrl })).toBe(false);
    expect(canOpenCitationVersionFile({ ...old, file_url: currentUrl })).toBe(false);
    expect(
      citationFileTargetsVersion({ ...old, file_url: `https://example.test/other/${V1}` }),
    ).toBe(false);
    const samePathExternal = `https://example.test/api/v1/documents/${STRUCTURE_DOC}/versions/${V1}/file`;
    expect(citationFileTargetsVersion({ ...old, file_url: samePathExternal })).toBe(false);
    expect(canOpenCitationVersionFile({ ...old, file_url: samePathExternal })).toBe(false);
    expect(
      citationFileTargetsVersion({
        ...old,
        file_url: `//example.test/api/v1/documents/${STRUCTURE_DOC}/versions/${V1}/file`,
      }),
    ).toBe(false);
    expect(
      citationFileTargetsVersion({
        ...old,
        file_url: `\\example.test\\api\\v1\\documents\\${STRUCTURE_DOC}\\versions\\${V1}\\file`,
      }),
    ).toBe(false);
    expect(
      citationFileTargetsVersion({
        ...old,
        file_url: `https://user:pass@example.test/api/v1/documents/${STRUCTURE_DOC}/versions/${V1}/file`,
      }),
    ).toBe(false);
    expect(
      citationFileTargetsVersion({
        ...old,
        file_url: `/documents/${STRUCTURE_DOC}/versions/${V1}/file`,
      }),
    ).toBe(false);
    expect(
      citationFileTargetsVersion({
        ...old,
        file_url: `${old.file_url}/extra`,
      }),
    ).toBe(false);
    expect(
      citationFileTargetsVersion({
        ...old,
        file_url: new URL(old.file_url!, window.location.origin).toString(),
      }),
    ).toBe(true);
    expect(
      citationFileTargetsVersion({
        ...old,
        document: null,
        version: null,
        file_url: currentUrl,
      }),
    ).toBe(false);
    expect(
      canOpenCitationVersionFile({
        ...old,
        is_valid: false,
        file_available: true,
        file_url: old.file_url,
      }),
    ).toBe(false);
    expect(
      canOpenCitationVersionFile({
        ...old,
        is_valid: true,
        file_available: true,
        file_url: old.file_url,
      }),
    ).toBe(true);
  });
});

describe('历史引用抽屉按权威字段展示', () => {
  it('历史版本、当前版本、null 与旧字段缺失四种状态分别展示，不把未知当作历史或当前', async () => {
    getCitationMock.mockResolvedValueOnce(detailFor(V1, 1, false));
    const first = render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);
    expect(
      await screen.findByText('这条引用来自旧版本资料，打开的是当时的版本，而不是最新版。'),
    ).toBeInTheDocument();
    expect(screen.getByText('演示模式：不能打开真实原文')).toBeInTheDocument();
    expect(screen.queryByText('引用已失效')).not.toBeInTheDocument();
    expect(screen.getAllByText(/内容尚未核验/).length).toBeGreaterThan(0);
    first.unmount();

    getCitationMock.mockResolvedValueOnce(detailFor(V3, 3, true));
    const second = render(
      <CitationDrawer citation={{ ...SUMMARY, is_current: true }} onClose={vi.fn()} />,
    );
    expect(await screen.findByText('演示模式：不能打开真实原文')).toBeInTheDocument();
    expect(screen.queryByText(/这条引用来自旧版本资料/)).not.toBeInTheDocument();
    second.unmount();

    getCitationMock.mockResolvedValueOnce(detailFor(V1, 1, null));
    const third = render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);
    expect(await screen.findByText('演示模式：不能打开真实原文')).toBeInTheDocument();
    expect(screen.queryByText(/这条引用来自旧版本资料/)).not.toBeInTheDocument();
    third.unmount();

    getCitationMock.mockResolvedValueOnce(detailWithoutCurrent(V1));
    const fourth = render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);
    expect(await screen.findByText('演示模式：不能打开真实原文')).toBeInTheDocument();
    expect(screen.queryByText(/这条引用来自旧版本资料/)).not.toBeInTheDocument();
    fourth.unmount();
  });

  it('版本文件 URL 指向当前版本时拒绝打开，不用 Mock 样张或当前文件伪造历史定位', async () => {
    const currentUrl = `/api/v1/documents/${STRUCTURE_DOC}/versions/${V3}/file`;
    getCitationMock.mockResolvedValueOnce({ ...detailFor(V1), file_url: currentUrl });
    render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);
    expect(
      await screen.findByText('这条引用来自旧版本资料，打开的是当时的版本，而不是最新版。'),
    ).toBeInTheDocument();
    expect(screen.getByText('原文文件与当前引用的版本不一致')).toBeInTheDocument();
    expect(
      screen.getByText('为避免打开错误版本，这里不提供原文文件，只展示当时的原文摘录。'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /打开 PDF\.js 演示样张/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /打开来源文件|在新窗口打开原文件/ })).toBeNull();
    await waitFor(() =>
      expect(screen.queryByText(/在新窗口打开原文件（第/)).not.toBeInTheDocument(),
    );
  });

  it('引用仍有效但来源文件不可访问时，单独显示文件不可用并保留内容未核验', async () => {
    getCitationMock.mockResolvedValueOnce({
      ...detailFor(V1),
      file_available: false,
      file_url: null,
    });
    render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByText('原文文件暂时无法打开')).toBeInTheDocument();
    expect(within(drawer).getByText('下面仍保留当时的原文摘录，可供核对。')).toBeInTheDocument();
    expect(within(drawer).getByText(/内容尚未核验/)).toBeInTheDocument();
    expect(within(drawer).queryByRole('button', { name: /打开 PDF\.js 演示样张/ })).toBeNull();
  });

  it('旧引用字段缺失时安全 Unknown；is_valid=true 也不解释为语义正确', async () => {
    getCitationMock.mockResolvedValueOnce({
      ...detailWithoutCurrent(V1),
      is_valid: true,
      semantic_support: 'not_checked',
    });
    render(<CitationDrawer citation={SUMMARY} onClose={vi.fn()} />);
    expect(await screen.findByText('演示模式：不能打开真实原文')).toBeInTheDocument();
    expect(screen.queryByText(/这条引用来自旧版本资料/)).not.toBeInTheDocument();
    expect(screen.getAllByText(/内容尚未核验/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/内容核验：/)).not.toBeInTheDocument();
  });
});
