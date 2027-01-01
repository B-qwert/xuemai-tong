# 新版前端 UI 整合报告（frontend-ui-upgrade）

- 报告日期：2027-01-01
- 仓库：`https://github.com/B-qwert/xuemai-tong.git`（`B-qwert/xuemai-tong`）
- 整合人：AI 工程助手（TraeCode）
- 结论摘要：新版 UI 已基于 `origin/develop` 最新基线完成整合，冲突逐个按业务语义解决；`typecheck`、`lint`、`build`、`format:check` 与 29 个测试文件 / 247 项自动化测试全部通过；真实 API 模式下完成浏览器逐页验收（1366×768、1920×1080），无布局溢出、错位、遮挡或按钮失效。尚未推送到远程，也未合并到 `develop` 或 `main`。

---

## 1. 原始分支和整合分支信息

| 项目 | 值 |
| --- | --- |
| 远程仓库 | `origin` → `https://github.com/B-qwert/xuemai-tong.git` |
| 新版 UI 分支 | `origin/feature/frontend-ui-simplification` |
| 当前开发基线 | `origin/develop` |
| 整合工作分支 | `integration/frontend-ui-upgrade`（从 `origin/develop` 创建，本地分支） |
| 整合方式 | 在 `integration/frontend-ui-upgrade` 上合并 `origin/feature/frontend-ui-simplification`，保留 develop 业务逻辑，不覆盖、不重置、不删除任何现有分支 |
| 是否推送 | 否（按要求未推送；未尝试绕过任何远程认证） |
| 是否合并到 develop / main | 否 |

整合前检查结果：

- 起始工作区位于 `feature/leader-system-integration`，存在一个与本任务无关的未跟踪目录 `docs/competition/project-plan/`，整合全程未纳入、未修改。
- `git fetch origin --prune` 成功，`origin/develop` 更新至 `dc886f1`，并取得 `origin/feature/frontend-ui-simplification`。
- 以 `origin/develop` 创建并切换到 `integration/frontend-ui-upgrade` 后再执行合并。

## 2. 整合前后的 Git 提交基线

整合前（整合基线）：

| 分支 | 提交 | 说明 |
| --- | --- | --- |
| `origin/develop` | `dc886f1` | `Merge pull request #20 from B-qwert/docs/stage09-project-status-refresh` |
| `origin/feature/frontend-ui-simplification` | `4a36f13` | `feat(frontend): simplify interface and rewrite user-facing copy` |
| 两者共同祖先（merge-base） | `5454c7b` | 阶段八历史范围隔离提交 |

整合后：

| 提交 | 说明 |
| --- | --- |
| `590d732` | `merge: integrate frontend UI simplification onto develop baseline`（合并提交，父提交 `dc886f1` + `4a36f13`） |
| 本报告所在文档提交 | `docs: add frontend UI integration report`（紧随合并提交之后，仅新增本报告） |

说明：

- `develop`、`main`、`feature/frontend-ui-simplification` 等既有分支未被移动、重置或删除。
- 整合分支未推送到远程，后续可通过 PR 合并到 `develop`。
- 整合期间未修改任何历史验收材料、冻结需求、Binding、实验结果或 SHA256 清单。

## 3. 修改及新增文件清单

相对 `origin/develop`，合并提交 `590d732` 共变更 68 个文件；本报告新增 1 个文件。未新增任何前端业务源码或类型文件。

### 新增（1，来自新版 UI 分支说明文档）

- `docs/ai-records/stage-08-frontend-ui-simplification.md`

### 修改（67）

**API（3）**

- `frontend/src/api/client.ts`
- `frontend/src/api/historyVersions.ts`
- `frontend/src/api/sse.ts`

**Store（2）**

- `frontend/src/stores/chatStore.ts`
- `frontend/src/stores/graphStore.ts`

**Utils（4，Types 无变更）**

- `frontend/src/utils/chatTrust.ts`
- `frontend/src/utils/graph.ts`
- `frontend/src/utils/labels.ts`
- `frontend/src/utils/upload.ts`

**页面及样式（10）**

- `frontend/src/pages/ChatPage.tsx`、`ChatPage.module.css`
- `frontend/src/pages/DashboardPage.tsx`、`DashboardPage.module.css`
- `frontend/src/pages/DocumentDetailPage.tsx`、`DocumentDetailPage.module.css`
- `frontend/src/pages/GraphPage.tsx`、`GraphPage.module.css`
- `frontend/src/pages/LibraryPage.tsx`、`LibraryPage.module.css`

**组件（22）**

- `frontend/src/components/chat/AgentTracePanel.tsx`
- `frontend/src/components/chat/ChatInput.tsx`
- `frontend/src/components/chat/ChatSidebar.tsx`
- `frontend/src/components/chat/HistoryScopeControl.tsx`
- `frontend/src/components/chat/KnowledgePanel.tsx`
- `frontend/src/components/chat/MarkdownRenderer.tsx`
- `frontend/src/components/chat/MessageList.tsx`
- `frontend/src/components/citations/CitationDrawer.tsx`
- `frontend/src/components/citations/PdfViewer.tsx`（仅 Prettier 格式化）
- `frontend/src/components/common/ModeBadge.tsx`
- `frontend/src/components/common/ModeBanner.tsx`
- `frontend/src/components/common/PrivacyNotice.tsx`、`PrivacyNotice.module.css`
- `frontend/src/components/common/TaskProgress.tsx`
- `frontend/src/components/graph/ConceptTimelineDrawer.tsx`
- `frontend/src/components/graph/GraphCanvas.tsx`
- `frontend/src/components/graph/GraphLegend.tsx`
- `frontend/src/components/graph/PrerequisiteForm.tsx`（仅 Prettier 格式化）
- `frontend/src/components/layout/PrivacyFooter.tsx`
- `frontend/src/components/library/DocumentEditModal.tsx`
- `frontend/src/components/library/SemesterFormModal.tsx`
- `frontend/src/components/library/UploadModal.tsx`、`UploadModal.module.css`

**布局与全局样式（4）**

- `frontend/src/layouts/ChatLayout.tsx`、`ChatLayout.module.css`
- `frontend/src/layouts/MainLayout.tsx`
- `frontend/src/styles/shared.module.css`
- `frontend/src/index.css`

**自动化测试（20，全部为同步新 UI 文案/控件并保留原断言意图）**

- `frontend/tests/api-contract-compat.test.ts`
- `frontend/tests/app.test.tsx`
- `frontend/tests/chat-lifecycle.test.tsx`
- `frontend/tests/chat-store-run-failure.test.ts`
- `frontend/tests/chat-store.test.ts`
- `frontend/tests/chat.test.tsx`
- `frontend/tests/document-detail-compat.test.tsx`
- `frontend/tests/document-operations.test.tsx`
- `frontend/tests/graph.test.tsx`
- `frontend/tests/history-citation.test.tsx`
- `frontend/tests/history-scope-ui.test.tsx`
- `frontend/tests/stage06-status-labels.test.ts`
- `frontend/tests/stage07-ai-trust.test.ts`
- `frontend/tests/stage07-citation-snapshot.test.tsx`
- `frontend/tests/stage07-message-trust.test.tsx`
- `frontend/tests/stage07-stat-compat.test.tsx`
- `frontend/tests/task-compat.test.tsx`
- `frontend/tests/ui-states.test.tsx`
- `frontend/tests/upload-retry-compat.test.tsx`
- `frontend/tests/upload.test.tsx`

**新增交付物（1）**

- `docs/ai-records/frontend-ui-integration-report.md`（本报告）

## 4. 冲突文件及具体解决方案

本次合并实际产生冲突的文件共 2 个，均逐个按功能语义解决，未使用 `ours`/`theirs` 整文件覆盖。

### 4.1 `frontend/src/components/citations/CitationDrawer.tsx`

- **ours（develop）**：`fileLabel` 中页码部分使用 `citationLocationLabel(detail)`，体现后端提供的定位精度（PDF 页码 / 页码范围 / 后端页码 / 章节段落等），属于引用可信度与原文定位功能。
- **theirs（新版 UI）**：改为简化文案 `已定位到第 N 页`，缺失页码时改为 `未提供页码，从第 1 页开始查看`。
- **解决方案**：保留 develop 的 `citationLocationLabel(detail)` 以完整保留定位精度与来源位置校验信息；缺页码兜底文案采用新版 UI 的精简表达，去掉“后端”字样。其余新版 UI 结构（精简抽屉、原文摘录、核对区、预览区分支）完整保留；自动合并进来的 develop 新增属性 `highlightSegments`、`highlightComplete`、`locationPrecision`、`locationReason` 及失效/版本不一致时的打开保护均保留。

### 4.2 `frontend/src/pages/GraphPage.tsx`

- **ours（develop）**：筛选面板内新增 `PrerequisiteForm`（先修关系设定）、`applyError` 提示以及 primary 的 `应用筛选` 按钮。
- **theirs（新版 UI）**：将筛选区域折叠为 `<details>` 高级筛选，并把 `applyError` 与 `应用筛选` 放入折叠内容内。
- **解决方案**：保留新版 UI 的 `<details>` 折叠结构与视觉层级，将 develop 的 `PrerequisiteForm` 一并迁移进折叠筛选面板内（位于 `应用筛选` 之后），同时保留 `applyError`、`handlePrerequisiteChanged`、关系环检测提示、节点/关系详情与证据展示。未删除任何先修关系功能，也未恢复旧版平铺筛选布局。

### 4.3 自动合并但重点复核的文件（无冲突标记）

- `ChatPage.tsx`：新版 UI 布局与筛选抽屉完整保留；develop 的会话切换异步保护（`if (current.activeSessionId === sessionId) return;`）仍在。
- `chatTrust.ts`：develop 的定位精度标签逻辑与新版文案同时保留。
- `GraphPage.tsx` / `HistoryScopeControl.tsx` / `AgentTracePanel.tsx` / `MessageList.tsx` / `KnowledgePanel.tsx` / `UploadModal.tsx` / `DocumentDetailPage.tsx`：逐个检查 develop 新增功能入口（先修表单、历史版本范围选择、引用校验、任务轮询、更多菜单等）均存在，仅按新版 UI 调整展示文案与布局。
- 合并后全局 `git grep` 检查无 `<<<<<<< / ======= / >>>>>>>` 残留。

## 5. 新版 UI 保留情况

以 `feature/frontend-ui-simplification` 为视觉与交互标准，完整保留：

1. **首页**：主标题“把学过的，串起来。”、产品价值说明、上传资料 / 开始提问入口、三步使用说明、统计概览、最近资料、隐私说明区与“再次显示数据使用提示”。旧的统计卡、系统状态面板、阶段占位预览已按新版设计收起。
2. **资料库**：简洁的三栏（学期 / 课程 / 资料）管理布局、筛选折叠、搜索、上传弹窗（拖拽区、更多设置折叠、精简提示）。
3. **智能问答**：简化欢迎空状态、筛选入口收进“查找范围”栏与“筛选”抽屉、对话气泡与回答区、右侧“相关知识点 / 回答引用 / 回答提示”面板、引用卡片、查找过程时间线。
4. **知识图谱**：精简节点与关系渲染、高级筛选折叠、查看范围面板、图谱文字列表、详情栏（节点详情、关系详情与原文依据）。
5. **引用详情**：精简引用抽屉（原文、出处、版本信息、原文摘录/PDF 预览、失效/不可用/版本不一致提示）。
6. **全局布局**：导航栏（首页 / 资料库 / 智能问答 / 知识脉络）、蓝色主色、字体、圆角、阴影、间距与响应式布局；真实 API 模式下不再显示“真实 API”技术徽标，演示模式仍明确提示。

## 6. 当前 develop 业务功能保护情况

本次为 UI 升级，未重构业务逻辑。逐项核对结果：

### 6.1 智能问答

- SSE 流式回答：`api/sse.ts` 协议解析与取消逻辑未改，真实后端 SSE 已跑通（默认模型网关关闭时进入安全降级）。
- 停止生成、重新回答：`chatStore` 中止与重试状态机保留；测试覆盖通过。
- 会话创建、切换和历史记录：侧栏历史、会话路由、404 状态与新建会话入口保留。
- 检索范围选择：原顶部三个下拉迁入“筛选查找范围”抽屉（学期 / 课程 / 资料类型），接口参数与过滤逻辑不变；自动化测试验证抽屉内三类 combobox 可用。
- 历史版本检索：`HistoryScopeControl` 在筛选抽屉内保留“查找旧版本”开关、候选版本接口加载、空选禁发、已选版本提示、范围条“含旧版本”、历史版本引用与历史范围提示；测试 `history-scope-ui.test.tsx` 覆盖完整流程。
- 引用编号及引用有效性校验：`MarkdownRenderer` 的缺失引用 `[2?]` 标记、无效引用警告、引用编号解析保留；测试覆盖通过。
- Agent 执行轨迹：`AgentTracePanel` 以“查找过程”呈现步骤、工具用途、状态、参数/结果摘要、证据数量、检索总数与降级原因；底层 `AgentRun` 数据仍完整获取与保存。**注意：按新版 UI 设计，面板不再展示请求范围 / 可信 scope / 实际命中版本 ID、`scoped_retrieval_only` 等内部字段（见第 10 节风险）。**
- 检索信息和降级状态提示：回答顶部/右侧“回答提示”、安全降级状态、历史范围提示均保留。

### 6.2 资料管理

- 学期、课程、资料三级管理：新版三栏布局完整，新增/编辑/删除入口保留。
- 文件上传：上传弹窗、重复文件提示（真实/演示分开）、上传进度与取消保留。
- 文档解析及任务轮询：`TaskProgress` 轮询、任务状态映射、重试与重新处理保留。
- 资料详情：内容摘录 / 版本历史 / 被引用 / 整理记录页签保留（新版更名），文本块父子视图通过“查看方式”切换保留。
- 文档版本管理：版本列表、上传新版本、当前版本标记、失败重试保留；真实 API 验证了 v1/v2 双版本。
- 文档删除、重新整理：保留在右上方“更多”折叠菜单内，确认弹窗与接口调用逻辑未改。
- PDF 原文预览：真实 API 模式下通过资料详情“版本历史 → PDF 预览”打开真实上传 PDF，`PdfViewer` 渲染 canvas 成功（两种分辨率均验证）。

### 6.3 知识图谱

- 知识点及关系展示、跨学期知识关联（`ConceptTimelineDrawer`）、节点详情、关系详情（原文依据、先后顺序、关联类型）、图谱筛选：均保留。
- 图谱与问答之间的关联跳转：`KnowledgePanel` 的“浏览知识脉络”链接与图谱详情跳转代码保留；历史范围受限时不展示当前图谱关系。
- 图谱筛选：高级筛选折叠内保留起点、具体条目、展开层数、置信度、关系类型、所属关系开关与“应用筛选”；先修关系表单已整合进折叠面板。默认精简视图仅显示概念节点及关系，勾选“同时显示所属关系”可恢复完整图谱（真实 API 校验为 4 个条目→9 个条目/8 条关联，演示数据）。

### 6.4 引用可信度

- 引用有效性检查、来源文件可用性、原文版本一致性校验、无效引用警告、原文定位、历史版本引用保护、证据支持状态展示均保留在接口层、`chatTrust`、`CitationDrawer`、`KnowledgePanel`、`MessageList` 中。
- 版本文件 URL 跨版本绑定校验（历史引用不跳转当前版本、拒绝打开错误版本文件）仍在；真实模式与失效状态的预览保护分支保留。
- **注意：按新版 UI 设计，引用抽屉/知识面板不再显示版本角色 Tag（历史版本/当前版本/版本角色未知）与块 ID、契约字段等内部信息；抽屉仍以“这条引用来自旧版本资料，打开的是当时的版本，而不是最新版。”提示历史版本，并保留失效/文件不可用/版本不一致警告（见第 10 节风险）。**

### 6.5 其他

- 隐私提示及确认：首次进入问答的隐私确认弹窗、记住偏好、页面隐私声明与合规详情保留（文案按新版精简）。
- 演示模式和真实 API 模式：`getApiMode` 逻辑未改；演示模式强制提示且不调用真实接口；真实 API 模式不显示演示徽标、不展示演示样张，直接访问真实后端接口。
- 前后端接口兼容：API 路径、请求/响应字段、错误码适配未改；真实 API 验收已覆盖资料库、详情、版本、PDF、问答、图谱等接口。
- 原有路由及权限逻辑：路由表、404 页面、会话/资料不存在状态保持不变。

## 7. API、Store、类型及工具文件的改动

| 文件 | 改动性质 | 说明 |
| --- | --- | --- |
| `frontend/src/api/client.ts` | 文案/错误提示 | 统一面向用户的错误、网络、超时、取消、上传提示文案；未改请求方法、baseURL、错误结构与业务接口契约 |
| `frontend/src/api/sse.ts` | 文案/错误提示 | 调整停止、连接失败、降级等用户提示；SSE 解析、中止、事件回调逻辑不变 |
| `frontend/src/api/historyVersions.ts` | 文案/错误提示 | 调整历史版本列表/候选加载错误提示；分页接口与数据结构不变 |
| `frontend/src/stores/chatStore.ts` | 文案/状态提示 | 调整范围核对失败、版本失效、重试受阻等用户提示文案；会话、消息、流式状态、范围校验、重试门禁、引用与降级判定逻辑不变 |
| `frontend/src/stores/graphStore.ts` | 默认展示/持久化 | 默认筛选改为精简视图（`includeStructural: false`），本地过滤结构节点/边；筛选持久化键升级到 v2，新增原始图保存与客户端过滤；筛选提交、重置、根节点/关系查询逻辑保留 |
| `frontend/src/utils/chatTrust.ts` | 文案/标签 | 降级兜底文案、语义标签（“内容尚未核验”/`内容核验：x`）、来源可用性标签（“可查看原文/原文暂不可用/原文状态待确认/引用已失效”）、警告文案更新；develop 的 `citationLocationLabel` 定位精度逻辑保留 |
| `frontend/src/utils/labels.ts` | 文案/标签 | 文档状态（如“正在整理内容/已就绪”）、任务阶段（“划分段落”等）、工具名称（“追踪知识脉络/定位原文/分析知识应用”）精简 |
| `frontend/src/utils/graph.ts` | 文案/标签 | 关系名称简化为“先修/普通相关”，图例与提示文案同步调整；关系判定辅助逻辑未改 |
| `frontend/src/utils/upload.ts` | 文案 | 重复文件提示区分真实模式（“该文件已存在”）与演示模式（“演示模式”） |
| `frontend/src/types/*` | 无改动 | 类型契约与 develop 完全一致 |
| `frontend/tests/*` | 测试预期同步 | 20 个测试文件按新 UI 文案与控件位置更新断言；未删除测试用例、未跳过断言；对已被新版 UI 移除的内部字段展示，改为验证“不展示内部字段/不伪造状态”的新断言 |

其它格式化说明：新版 UI 分支存在若干缩进不一致，整合后对受影响源文件执行了 Prettier 格式化（含 develop 既有文件 `PdfViewer.tsx`、`PrerequisiteForm.tsx` 的纯格式改动），`npm run format:check` 已全部通过。

## 8. typecheck、lint、build 和自动化测试结果

均在 `frontend/` 目录执行，最终代码状态结果如下：

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 类型检查 | `npm run typecheck` | 通过（`tsc -b --noEmit`，无错误） |
| Lint | `npm run lint` | 通过（`eslint . --max-warnings 0`，0 error / 0 warning） |
| 生产构建 | `npm run build` | 通过（`vite build`，22.96s；仅既有 chunk 体积提示：antd 等 vendor chunk > 700 kB，非阻断） |
| 代码格式 | `npm run format:check` | 通过（All matched files use Prettier code style） |
| 自动化测试 | `npm run test:run` | 29 个测试文件，247 项测试全部通过（145.41s） |

失败判定与处理过程：

- 初始合并后前端测试有 66 项失败（20 个文件）。逐项检查确认全部由新版 UI 的文案/控件位置变化引起（如状态标签、工具名称、引用抽屉、筛选抽屉、上传弹窗、首页改版等），未发现业务逻辑异常。
- 采用“同步测试预期到新 UI、保留原断言意图”的方式修复：例如将旧文案断言改为新文案、将下拉选择改为抽屉交互、将已收起的内部字段断言改为“不展示内部字段/不伪造状态”的断言；未通过删除测试、跳过断言或修改业务逻辑掩盖失败。
- 修复后 247 项测试全部通过，且随后执行 Prettier 格式化后再次完整复跑，结果一致通过。

## 9. 浏览器真实页面验收结果

### 9.1 验收环境（真实 API 模式）

- 后端：`uv run python -m app.launch` 启动真实 FastAPI 后端（`http://127.0.0.1:8000`），使用真实代码与真实 SQLite/Chroma/Ollama 链路；为避免污染仓库内旧数据库，通过环境变量将 `SQLITE_PATH`、`CHROMA_PERSIST_DIR`、`DOCUMENT_STORAGE_DIR`、`LOG_DIR` 指向隔离临时目录 `D:\Softwareinnovation\software_project\tmp-ui-acceptance\`。
- 说明：仓库内原有 `backend/data/xuemai.db` 为空且结构陈旧（缺少 `document_versions.user_id`、`citations.source_available/version_no` 列，导致 `/system/stats` 500）；本次验收未迁移/修改该文件。
- 数据准备：通过真实 HTTP 接口创建 1 个学期（2025-2026学年第一学期）、1 门课程（数据库原理），上传 `sample-data/public` 中 Markdown（并上传第二版本）与 PDF 样例，等待真实任务队列完成（本地 Ollama `qwen3-embedding:0.6b` 嵌入）：最终 2 份资料、3 个版本、36 个文本块、24 个知识点、51 条关系、18 条向量记录。
- 大模型：验收进程显式清空 `DEEPSEEK_API_KEY`，且未开启 `XUEMAI_ALLOW_PAID_VERIFICATION` 付费验证网关（与项目默认一致），全程未产生任何付费 API 调用（后端日志确认 `CallNotAuthorizedError`）。
- 前端：`npm run dev -- --host 127.0.0.1 --port 5173` 启动，真实模式（未使用 Mock 开关）。
- 浏览器：Playwright + 本机 Microsoft Edge，分别以 `1366×768`、`1920×1080` 视口逐页访问并截图检查。

### 9.2 逐页验收结果

| 页面 / 场景 | 1366×768 | 1920×1080 | 结果与说明 |
| --- | --- | --- | --- |
| 首页 | ✅ | ✅ | 主标题、价值说明、上传/提问入口、三步说明、统计概览（1 门课程 / 2 份资料 / 24 个知识点）、最近资料（2 条已就绪）、隐私区均正常；`scrollOverflow=0`；真实模式无演示徽标 |
| 资料库 | ✅ | ✅ | 学期/课程/资料三栏数据真实加载；资料卡片、就绪状态、筛选入口正常；无溢出 |
| 上传弹窗 | ✅ | ✅ | 弹窗居中（640×415），拖拽区、提示、更多设置折叠、取消/开始上传按钮正常，无遮挡 |
| 资料详情（Markdown，双版本） | ✅ | ✅ | 页头操作（编辑信息/上传新版本/更多）、内容摘录 7 个片段、父块/子块展示、版本历史切换正常 |
| PDF 原文预览 | ✅ | ✅ | 版本历史页点击“PDF 预览”打开真实 PDF 文件，PDF.js canvas 成功渲染（canvas=1），页码/缩放工具栏正常；样例 PDF 中文显示为乱码（见风险） |
| 智能问答空状态 | ✅ | ✅ | 欢迎语、示例问题、输入框、查找范围栏（全部资料 + 筛选）、右侧相关知识/回答引用/回答提示面板正常；真实模式无演示提示 |
| 问答筛选抽屉 | ✅ | ✅ | 学期/课程/资料类型下拉、查找旧版本入口、只查最新版本提示、完成按钮正常，无溢出遮挡 |
| 智能问答真实回答（真实 API 链路） | ⚠️ | ⚠️ | 真实 SSE 请求已发出并完成；因默认关闭付费模型网关，后端返回模型不可用，页面正确呈现“模型服务不可用 / AI 生成服务暂不可用，当前未生成基于模型的回答”、降级提示、未完成状态与重试入口，无崩溃或布局异常；**未生成真实模型回答**（未调用付费 API） |
| Agent 查找过程 | ✅ | ✅ | 通过“查看查找过程”展开，显示查找过程、耗时、说明“不展示模型的内部思考”、失败步骤与降级结果，布局正常 |
| 引用详情及 PDF 原文 | ⚠️ 部分 | ⚠️ 部分 | 真实回答降级无引用，因此无法在真实模式中打开聊天引用抽屉；PDF 原文已通过真实资料详情预览单独验证。引用抽屉的引用有效性/失效/版本不一致/历史版本保护由 20 个前端测试文件中的阶段七/引用场景测试覆盖（演示数据） |
| 知识图谱 | ✅ | ✅ | 点击“查看全部知识脉络”后加载真实图谱（20 个条目、51 条关联），节点/关系渲染、搜索、折叠高级筛选、图例正常；无页面溢出 |
| 节点详情 | ✅ | ✅ | 点击概念节点“堆排序”后详情栏显示类别、跨学期出现、关联资料数、出现学期（2025-2026学年第一学期）、相关概念（快速排序/关键字/时间复杂度/二叉树）、跨学期时间线按钮；详情面板内部滚动（clientHeight 436 / scrollHeight 534，`overflow-y:auto`），内容可完整查看 |
| 关系详情 | ✅ | ✅ | 点击关系“时间复杂度 — 关键字”后显示普通相关（无向）、`related_to`、含义说明、关联类型、先后顺序、原文依据及真实片段引用；布局正常 |

布局检查补充：

- 全部页面 `document.documentElement.scrollWidth - window.innerWidth = 0`，未发现横向滚动或可见元素越界。
- 截图逐页人工核对：无错位、溢出、遮挡、按钮失效；上传弹窗、筛选抽屉、PDF 预览弹窗均在视口内；图谱详情栏通过内部滚动访问完整内容，非截断缺陷。
- 浏览器控制台仅见重复的 `[API] ABORTED: 请求已取消。`（路由切换/请求取消时的主动中止日志）与 Ant Design v5 React 19 兼容性 warning，未捕获未处理异常导致的白屏或交互失效。
- 验收审计产物保留在 `D:\Softwareinnovation\software_project\tmp-ui-acceptance\`（`shots/` 截图、`acceptance-results.json`、`seed_real_api.py`、`ui_acceptance.cjs`、`graph_detail_check.cjs`）。

## 10. 尚未解决的问题和风险

1. **真实大模型回答与真实引用未端到端验证**：项目默认关闭付费验证网关（`XUEMAI_ALLOW_PAID_VERIFICATION` 未开启），本次验收遵守不调用付费 API 的原则，因此真实模式下问答按设计安全降级，未能获得模型生成的真实回答与真实引用，也就无法在真实模式打开引用抽屉；引用抽屉与引用可信度 UI 目前由自动化测试（演示/契约场景）覆盖。若需要真实模型端到端验收，需队长/负责人明确授权开启付费网关与预算批次后单独执行。
2. **仓库内既有本地数据库陈旧且为空**：`backend/data/xuemai.db` 缺少新列，直接启动时 `/system/stats` 等接口会 500；本次未修改该文件（验收使用隔离临时库）。建议后续在明确授权下迁移或重建本地开发库。
3. **新版 UI 对内部透明字段的简化需产品确认**：`AgentTracePanel` 不再展示请求范围 / 可信 scope / 实际命中版本 ID / `scoped_retrieval_only` 标识；`MessageList` 不再展示范围回显明细；`KnowledgePanel` / `CitationDrawer` 移除版本角色 Tag、块 ID、契约字段等。相关业务数据仍由后端与 store 计算保存，引用有效性与历史版本保护逻辑未删除；但若验收标准要求这些字段必须在界面可见，需要在新版 UI 中以折叠“更多信息”等形式补回。
4. **图谱默认视图行为变化**：`graphStore` 默认 `includeStructural: false`，默认仅展示概念节点与关系，需在折叠高级筛选中勾选“同时显示所属关系”才能看到学期/课程/资料节点；这是新版 UI 设计选择，已通过真实 API 验证开关可用，但与旧版默认行为不同。
5. **样例 PDF 中文乱码**：真实上传的样例 PDF 在 PDF.js 中中文显示为乱码（canvas 与工具栏正常，页码/翻转正常），初步判断为样例文件自身字体/CMap 编码问题，非本次 UI 整合引入的布局或代码问题；建议后续用真实中文 PDF 复核或重新生成样例文件。
6. **未运行仓库既有 Playwright E2E 套件**：本次仅运行 Vitest 自动化测试并执行了自建真实 API 浏览器验收脚本；仓库中面向历史阶段的 E2E 脚本可能需要适配新 UI 后另行运行，尤其涉及真实付费模型或特定种子数据。
7. **未推送远程、未合并**：分支 `integration/frontend-ui-upgrade` 仅存在于本地；若远程推送需要认证/权限，未做任何绕过，需由具备权限的成员推送并发起 PR。

## 11. 是否具备合并到 develop 的条件

**结论：具备技术合并条件，建议通过 PR 合并到 `develop`；合并前建议确认第 10 节第 1、3 项产品/验收口径。**

依据：

- 基于最新 `origin/develop` 整合，两个冲突已按业务语义逐一解决；develop 既有业务逻辑与修复均保留，并有自动化测试覆盖。
- `typecheck`、`lint`、`build`、`format:check` 全部通过；29 个测试文件 / 247 项测试全部通过。
- 真实 API 浏览器验收覆盖首页、资料库、上传弹窗、资料详情、PDF 预览、问答空状态、筛选抽屉、真实 SSE 降级、查找过程、知识图谱、节点/关系详情，两种分辨率下无布局与交互缺陷。
- 未直接合并到 `main`，未直接推送到 `develop`，未改动任何历史资产。

后续 PR 建议：

- 源分支 `integration/frontend-ui-upgrade` → 目标分支 `develop`，标题建议：`feat(frontend): 整合新版 UI 升级（保留 develop 业务逻辑）`。
- PR 描述中附本报告链接，并重点说明：隐藏内部范围字段/版本角色 Tag 的 UI 简化、图谱默认精简视图、以及真实付费模型端到端验证尚待授权执行。
- 合并前建议在 PR CI 中再次运行 `npm run typecheck`、`npm run lint`、`npm run build`、`npm run test:run`，并在需要时运行针对新 UI 更新后的 Playwright E2E 套件。
