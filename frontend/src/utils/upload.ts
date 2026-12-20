/** 上传前的前端体验校验。后端必须独立做安全校验，前端校验不能替代后端。 */

export const ALLOWED_UPLOAD_EXTENSIONS = ['pdf', 'docx', 'md', 'txt'] as const;
export const DEFAULT_MAX_UPLOAD_MB = 50;
export const UPLOAD_ACCEPT = '.pdf,.docx,.md,.txt';

export type AllowedUploadExt = (typeof ALLOWED_UPLOAD_EXTENSIONS)[number];

export function getFileExtension(fileName: string): string | null {
  const dot = fileName.lastIndexOf('.');
  if (dot < 0 || dot === fileName.length - 1) return null;
  return fileName.slice(dot + 1).toLowerCase();
}

export function isAllowedUploadExt(ext: string | null): ext is AllowedUploadExt {
  return ext !== null && (ALLOWED_UPLOAD_EXTENSIONS as readonly string[]).includes(ext);
}

/**
 * 返回 null 表示通过；否则返回面向用户的中文原因。
 * maxSizeMB 来自后端 settings.limits.max_upload_mb（读取失败时使用契约默认 50）。
 */
export function validateUploadFile(
  file: { name: string; size: number },
  maxSizeMB = DEFAULT_MAX_UPLOAD_MB,
): string | null {
  if (!isAllowedUploadExt(getFileExtension(file.name))) {
    return '仅支持 PDF、DOCX、Markdown（.md）和 TXT 文件。';
  }
  if (file.size <= 0) {
    return '所选文件为空，请重新选择。';
  }
  if (file.size > maxSizeMB * 1024 * 1024) {
    return `文件大小超过限制（最大 ${maxSizeMB} MB）。`;
  }
  return null;
}

/** 仅用于展示经过校验的扩展名，不参与业务判断。 */
export function normalizeTitleFromFile(fileName: string): string {
  const dot = fileName.lastIndexOf('.');
  return (dot > 0 ? fileName.slice(0, dot) : fileName).slice(0, 200);
}

/** 真实模式不得使用“模拟哈希去重”措辞；Mock 才明确提示验证方式。 */
export function duplicateUploadNotice(mock: boolean): { title: string; detail: string } {
  return mock
    ? {
        title: '该文件已存在（Mock 模拟去重）',
        detail: 'Mock 仅以同名同大小模拟重复文件，没有创建重复文档。',
      }
    : {
        title: '该文件已存在',
        detail: '后端检测到相同内容的文件，没有创建重复文档。',
      };
}
