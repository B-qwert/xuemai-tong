/** REST 兼容性纯逻辑：422 防御解析、兼容性文案、未实现子接口识别、版本分页去重。 */

import { describe, expect, it, vi } from 'vitest';

import { apiRequest, http, toApiError } from '@/api/client';
import { listAllDocumentVersions } from '@/api/documents';
import type { DocumentVersionSummary } from '@/types/library';
import { isCitationsEndpointUnavailable } from '@/utils/errors';
import { duplicateUploadNotice } from '@/utils/upload';
import { mergeDocumentVersions } from '@/utils/version';

describe('统一错误解析', () => {
  it('真实模式请求失败只抛出错误，不回落 Mock 数据', async () => {
    const requestSpy = vi.spyOn(http, 'request').mockRejectedValueOnce({
      isAxiosError: true,
      message: 'Network Error',
      code: 'ERR_NETWORK',
    });
    await expect(apiRequest({ url: '/documents/doc_x' }, 'real')).rejects.toMatchObject({
      code: 'NETWORK_ERROR',
    });
    expect(requestSpy).toHaveBeenCalledTimes(1);
    requestSpy.mockRestore();
  });

  it('422 的 FastAPI detail 数组被防御性解析为可读消息，保留 status 与原始 details', () => {
    const error = {
      isAxiosError: true,
      message: 'Request failed with status code 422',
      response: {
        status: 422,
        data: {
          detail: [
            {
              loc: ['body', 'title'],
              msg: 'String should have at most 200 characters',
              type: 'string_too_long',
            },
            { loc: ['body', 'description'], msg: 'Input should be a valid string' },
          ],
        },
      },
    };
    const parsed = toApiError(error);
    expect(parsed).toMatchObject({ code: 'HTTP_422', status: 422 });
    expect(parsed.message).toContain('请求参数校验失败');
    expect(parsed.message).toContain('String should have at most 200 characters');
    expect(parsed.message).toContain('Input should be a valid string');
    expect(parsed.details).toHaveProperty('detail');
  });

  it('统一 error 信封优先于 422 兜底解析，不被改写', () => {
    const parsed = toApiError({
      isAxiosError: true,
      response: {
        status: 400,
        data: {
          error: {
            code: 'VALIDATION_ERROR',
            message: '字段校验失败',
            details: { field: 'title' },
            request_id: 'req_test',
          },
        },
      },
    });
    expect(parsed).toEqual({
      code: 'VALIDATION_ERROR',
      message: '字段校验失败',
      details: { field: 'title' },
      request_id: 'req_test',
      status: 400,
    });
  });

  it('422 detail 不是可识别结构时不崩溃，回退通用错误', () => {
    const parsed = toApiError({
      isAxiosError: true,
      message: 'Request failed with status code 422',
      response: { status: 422, data: { detail: [null, { unexpected: true }] } },
    });
    expect(parsed).toMatchObject({ code: 'HTTP_422', status: 422 });
  });
});

describe('上传重复文案与未实现子接口识别', () => {
  it('真实模式重复上传文案不含“模拟/哈希去重”，Mock 模式明确标注演示', () => {
    const real = duplicateUploadNotice(false);
    expect(real.title).toBe('该文件已存在');
    expect(real.title).not.toMatch(/模拟|哈希/);
    expect(real.detail).not.toMatch(/模拟哈希去重/);
    expect(real.detail).not.toMatch(/演示/);
    const mock = duplicateUploadNotice(true);
    expect(mock.title).toContain('已经存在');
    expect(mock.detail).toContain('演示模式');
  });

  it('只有明确方法/裸路由缺失才归为尚未接入；资源 404 与网络错误仍是普通错误', () => {
    expect(isCitationsEndpointUnavailable({ status: 501, code: 'HTTP_501', message: '' })).toBe(
      true,
    );
    expect(isCitationsEndpointUnavailable({ status: 405, code: 'HTTP_405', message: '' })).toBe(
      true,
    );
    expect(isCitationsEndpointUnavailable({ status: 404, code: 'HTTP_404', message: '' })).toBe(
      true,
    );
    expect(
      isCitationsEndpointUnavailable({
        status: 404,
        code: 'DOCUMENT_NOT_FOUND',
        message: '资料不存在',
        details: { document_id: 'doc_x' },
      }),
    ).toBe(false);
    expect(isCitationsEndpointUnavailable({ code: 'NETWORK_ERROR', message: '网络失败' })).toBe(
      false,
    );
    expect(isCitationsEndpointUnavailable({ status: 500, code: 'HTTP_500', message: '' })).toBe(
      false,
    );
  });
});

describe('版本分页与去重', () => {
  it('Mock 版本接口按 pageSize=1 分页时仍完整返回 3 个版本，无重复', async () => {
    const versions = await listAllDocumentVersions('doc_01HQ0000000000000000001', {
      pageSize: 1,
    });
    expect(versions.map((item) => item.version_no)).toEqual([3, 2, 1]);
    expect(new Set(versions.map((item) => item.id)).size).toBe(3);
  });

  it('合并详情与分页结果以 id 去重，API 版本覆盖同名详情版本，且按版本号倒序', () => {
    const base: DocumentVersionSummary = {
      id: 'ver_a',
      version_no: 1,
      file_name: 'a.pdf',
      file_ext: 'pdf',
      file_size: 1,
      status: 'pending',
      chunk_count: 0,
      created_at: '2026-12-19T00:00:00Z',
    };
    const fromApi: DocumentVersionSummary = { ...base, status: 'ready' };
    const detailExtra: DocumentVersionSummary = {
      ...base,
      id: 'ver_b',
      version_no: 2,
      file_name: 'b.pdf',
      status: 'failed',
    };
    const merged = mergeDocumentVersions(
      [fromApi],
      [base, detailExtra, { ...fromApi, version_no: 1 }],
    );
    expect(merged.map((item) => item.id)).toEqual(['ver_b', 'ver_a']);
    expect(merged.find((item) => item.id === 'ver_a')?.status).toBe('ready');
  });
});
