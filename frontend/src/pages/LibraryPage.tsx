/**
 * 资料管理页（/library）—— 阶段四占位。
 */

import { PlaceholderPage } from '@/pages/PlaceholderPage';

export function LibraryPage(): React.ReactElement {
  return (
    <PlaceholderPage
      title="资料管理"
      description="按学期 → 课程 → 文档三级组织个人学习资料。"
      owner="队长（后端）/ 队员 C（前端）"
      planned={[
        '学期 CRUD（新增、编辑、删除）',
        '课程 CRUD（归属到学期）',
        '文档上传（PDF / DOCX / Markdown / TXT）',
        '基于 sha256 的重复文件检测',
        '处理进度展示（解析 → 切分 → 向量化 → 就绪）',
        '文档列表与筛选',
      ]}
    />
  );
}
