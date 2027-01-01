# 前端界面精简与用户化文案改版

## 2027-01-01 前端界面精简、减少首屏选项与术语翻译

- 使用工具：DeepSeek Harness coding agent、TypeScript、ESLint、Vite、Cordis 浏览器检查（系统 Edge）
- 任务：仅调整前端展示层。减少首屏可见选项，把高级能力收进折叠/抽屉；把涉及功能的内部术语改成普通用户能理解的表达，删除不涉及功能的开发期文字与调试字段；统一页面视觉层级。
- 输入上下文：`AGENTS.md`、`frontend/src` 现有页面、组件、状态与样式、改版前后的浏览器截图。用户明确要求不改后端/接口/数据库，不新增 OCR、分类等功能，不改也不运行测试。
- 输出（全部位于 `frontend/src/`，共 45 个文件）：
  - 全局：`index.css`、`styles/shared.module.css`、`layouts/MainLayout.*`、`layouts/ChatLayout.*`；收起“真实 API”徽标（演示模式仍提示），统一配色、圆角、阴影、间距与导航命名。
  - 首页：重写 `pages/DashboardPage.tsx` 与样式为“主标题 + 上传资料/开始提问 + 三步说明 + 最近资料 + 隐私说明”；移除阶段字样、统计卡、系统状态面板与占位知识脉络预览。
  - 资料库：`pages/LibraryPage.*` 精简页头与卡片信息，资料类型/状态筛选折叠；上传弹窗把标题、资料类型、说明收进“更多设置”；资料详情保留四个页签，父块/子块改为“内容片段/完整段落”并默认收起，删除与重新整理收进“更多”，右栏只留资料基本信息。
  - 智能问答：`pages/ChatPage.*`、`components/chat/*`；检索范围与旧版本选择收进“筛选”抽屉；回答顶部内部范围字段整块移除；回答仅显示“引用编号已核对 · 内容尚未核验”和“查看查找过程”；查找过程不显示 tokens、工具代码与内部字段；引用卡片只保留必要提示。
  - 引用与图谱：`components/citations/CitationDrawer.tsx` 移除版本角色、块 ID、契约字段等；`pages/GraphPage.*` 与 `components/graph/*` 默认只显示知识点及知识关系、隐藏结构节点与连线文字（点击连线后显示）、高级筛选折叠；`stores/graphStore.ts` 在客户端仅在默认精简视图过滤结构节点，不创造节点或关系，并更新筛选持久化键为 `xuemai-graph-filters-v2`。`utils/graph.ts` 调整连线标签与图谱样式，`GraphCanvas.tsx` 调整布局疏密度。
  - 文案与状态：`utils/labels.ts`、`utils/chatTrust.ts`、`utils/upload.ts`、`api/client.ts`、`api/sse.ts`、`api/historyVersions.ts`、`stores/chatStore.ts` 等翻译用户可见状态与错误提示。
- 人工修改：无。用户要求不修改、不运行测试。
- 验证方式：
  - `npm run typecheck`：通过。
  - `npm run lint`：通过（0 警告）。
  - `npm run build`：成功（仅有既有的大分包提示）。
  - 使用系统 Edge 在真实 API 模式（`http://127.0.0.1:5173`）逐页检查：首页、资料库、上传弹窗、资料详情、智能问答空状态、已有真实回答、筛选抽屉、知识脉络；页面正常，控制台仅剩原有 Ant Design 5 与 React 19 兼容性提示。
- 遗留问题：
  - 未修改或运行 `frontend/tests`（用户明确要求不做测试）。部分旧测试断言旧文案与旧控件位置，后续若启用测试需同步更新测试预期。
  - 本次未改动后端、OpenAPI 契约、Mock 数据或数据库；不修复前后端契约缺口。
  - 浏览器控制台仍有既有的 Ant Design 5 / React 19 兼容性提示，本次未处理。
