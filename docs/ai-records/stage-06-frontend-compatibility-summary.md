# 阶段六 · 队员 C · 前端最终接口兼容性修复总结

> 日期：2026-12-20
> 分支：`feature/frontend-workspace`；HEAD：`1a02b01a54da22e1674bbc824d57f57fd40551b8`
> AI 工具：DeepSeek Harness（当前会话，沿用 `deepseek-v4.1-flash` 模型）；未记录到独立的工具版本号。
> 范围：仅做真实后端接入前的前端兼容性修复与既有后端能力的基础操作入口；未重新设计 UI、未进入阶段七、未调用真实后端。

## 0. 结论与验证性质

- 本轮所有新功能、错误分支和交互均在 **Mock 构建 / 测试替身** 下验证（playwright 使用独立 `dist-mock` 与 `vite preview`）；**没有与真实后端联调**，没有真实 SSE、真实 PDF Range/206、真实 RAG/Agent/图谱/引用详情结果。
- 原有 22 张截图仍保留在仓库外的 `stage-06-screenshots/` 目录，未移动、未覆盖；本轮新增 3 张必要截图（`compat-*.png`）。原 97 项 Vitest、5 项 Playwright 是上一轮的历史结果；本轮重新执行的是完整 Vitest（包含新增测试）和与修改相关的 Playwright 用例。
- 本轮没有执行 `git add/commit/push/merge/rebase/reset/restore/stash/clean`，没有切换分支、删除分支或创建 PR。

## 1. 本轮实际完成的兼容修复

1. **资料详情页拆分阻塞**：`DocumentDetailPage` 的核心请求只保留 `getDocument` + `listDocumentTasks`；引用列表和版本列表各自独立请求、状态、取消和重试。引用接口失败不会使资料详情、版本、文本块、任务不可用。
2. **区分“尚未接入”与真实错误**：新增 `isCitationsEndpointUnavailable`（`src/utils/errors.ts`）。只有 405/501、明确的未实现错误码，或没有统一错误信封/业务 details 的裸 `HTTP_404` 才显示“引用记录功能尚未接入”；带 `DOCUMENT_NOT_FOUND` 的信封 404、网络错误、500 等仍是“引用记录加载失败”，保留错误码、消息和重试。引用未加载时侧栏显示“未加载”，不显示为 0 条；成功响应为空时才显示“暂无引用记录”。
3. **版本列表不再依赖 `doc.versions`**：新增 `listAllDocumentVersions`，逐页调用 `GET /documents/{id}/versions`，按 `id` 去重并按 `version_no` 倒序；与详情响应中的 `versions` 合并，详情不带 versions 也可完整显示。某页/某次失败不阻塞主体，有详情版本时以警告提示降级展示，无可用版本时显示独立错误与重试。当前版本只按 `current_version_id`（或现有 `current_version.id`）精确标识，不按“最新版本”猜测。
4. **资料编辑**：新增 `PATCH /documents/{id}` 封装和 `DocumentEditModal`。表单只提交 OpenAPI `DocumentUpdate` 允许的 `title/doc_type/description`（1–200、类型枚举、≤1000），不提交课程/学期/版本；失败留在弹窗显示 code/message，成功刷新详情；Mock 模式有“Mock 模拟操作”说明。
5. **资料软删除**：`deleteDocument(id, hard=false)` 默认不发送 `hard`，仅显式 true 才会带 `hard`（本阶段 UI 从不传入）；详情页 Popconfirm 二次确认，取消不调用 API，确认成功回资料库，失败保留详情并显示内联错误。不默认、不提供永久删除。
6. **新版本上传**：新增 `uploadDocumentVersion` → `POST /documents/{id}/versions`，multipart **只提交 `file`**，不复用新建资料接口，不发送未确认字段；复用既有文件扩展名/空文件/大小校验、实际上传字节进度、120 s 超时、任务轮询（2 s、150 次）及取消机制。重复文件/409 通过上传错误 Alert 显示，不创建虚假成功。成功后刷新详情和版本列表。
7. **Mock 新版本能力**：`MockDatabase.uploadDocumentVersion` 与 `mockApi` 支持新版本上传（仅 `file`）、同资料同名同大小重复 409、新版本 `version_no` 递增、`current_version` 切换、任务创建与 2 s 进度模拟；仅 Mock 适配，不冒充真实内容哈希/真实解析。
8. **任务/资料状态统一**：新增 `utils/task.ts` 统一 stage 归一化与安全错误读取；`getTask`、`listDocumentTasks`、上传/重建索引响应都在 API 层归一化 `stage`。未知阶段变 `unknown`，展示“其他处理阶段”，不崩溃；`TaskBrief` 与完整 `Task` 的形态保留。
9. **任务成功≠可检索**：移除按 task 状态推导资料 `ready` 的旧逻辑。`TaskProgress` 只展示接口给的数值 `progress`；缺失数值不绘制百分比。任务 succeeded 时，只有资料/版本接口明确返回 `documentStatus==='ready'` 才显示“可检索”；否则提示“处理任务已完成，但资料尚未就绪/尚未可检索”或“尚未确认资料索引状态”。
10. **上传重复文案区分**：`duplicateUploadNotice(mock)` 使真实模式只显示“该文件已存在”，不再包含“模拟/哈希去重”；Mock 模式继续明确“Mock 模拟去重”。真实上传 HTTP 200/duplicate=true、201 新文件仍按 `response.duplicate` 分支处理；Axios 接受 201/200/202/204 等 2xx，202 不视为失败。
11. **422 防御解析**：统一错误解析在无统一信封时，额外读取 FastAPI 风格 `detail` 数组/字符串中的 `msg/string`，返回 `HTTP_422` + 可读中文消息 + `details.detail`；统一信封优先、不被改写；422 无法识别时回退通用错误，不崩溃。
12. **文本块来源**：默认 `child`，新增轻量“子块（默认）/父块（上下文）”切换，子块可“查看父块”，父块定位按完整 `parent_id`；卡片显示完整块 ID/父块 ID（不截断、不假设固定 8 位前缀）。无页码时展示真实段落范围与 `section_path` 标题层级；无页码/段落/章节时不伪造页码，仅说明按文本内容或引用摘要定位。引用记录无页码时显示“未提供页码（按引用文本核对）”。
13. **全局概览不再冒充**：Dashboard 删除用首个课程/学期调用 `getGraph` 的概览逻辑，改为明确的“全局知识脉络概览尚待接口确认”占位，说明不把首门课程当全局图谱。`GraphRootType` 预留 `overview`（`types/graph.ts`），GraphPage 仅在 meta 返回 overview 时显示预留提示；本阶段不发送 overview 查询，不开放 faux 根。
14. **未改动的正确能力**：PDF.js 本地 worker、404/403/410 分类、引用来源文件可用性判断、SSE 解析/取消/错误处理、阶段 5.5 可信字段兼容读取、`semantic_support=not_checked`→“语义未核验”、隐藏思维链不展示、plan_ready.confidence 不当事实可信度、Mock 高亮不模糊匹配、不反转 `rel_e007`、17 份 Mock 副本不改动。

## 2. 资料详情独立加载结果

- 核心：`loadDetail` 只 `Promise.all([getDocument, listDocumentTasks])`；核心失败仍走原 404/加载失败语义。
- 引用：`listDocumentCitations` 单独 effect + `citationsReloadKey`；`citations` 初始为 `null`（区分未加载与空数组）。引用错误分两组展示：
  - 明确未实现（见 §1.2）：`Alert` 标题“引用记录功能尚未接入”，说明“不能据此认为这份资料引用数为 0”，保留错误 code/message 与“重新加载引用”按钮；
  - 其它 404 信封/网络/500：`ErrorState` 标题“引用记录加载失败” + 重试，不显示“尚未接入”。
- 引用加载成功且 `items=[]` 才显示“暂无引用记录”；侧栏“被引用记录”在 `doc.citation_count` 缺失且引用未加载时显示“未加载”。
- 版本：独立 `listAllDocumentVersions` effect + `versionsReloadKey`（并随 `reloadTick` 刷新）；`versions` 失败不阻塞主体，详情携带的 versions 作为降级列表并显示黄色刷新失败提示；加载中/空/错误/重试状态独立。新/旧版本按 `id` 合并去重、`version_no` 倒序。
- 新增测试：`tests/document-detail-compat.test.tsx`（独立引用失败不阻塞、未加载不报 0、裸 404 与资源 404/网络错误区分、版本独立/失败降级、当前版本标识、父块/完整 ID/无页码）；`tests/api-contract-compat.test.ts`（分页去重/合并）。

## 3. 版本列表及新版本上传实现

- 已有 `listDocumentVersions` 被真正调用：`listAllDocumentVersions(documentId,{pageSize=100,signal})` 第一页取 `total_pages`，按页循环请求，遇空页停止，`id` 去重，合并排序；不按 `version_no` 生成版本。
- 详情返回/不返回 `versions` 都兼容：`mergeDocumentVersions(apiVersions, detailVersions)` 以 API 条目优先，详情独有条目补入，按 `version_no` 倒序。`currentVersionId = doc.current_version_id ?? doc.current_version?.id`；`current` 优先取版本接口同 id 记录，否则用详情 current。若都无法匹配，不伪造“当前版本”标签。
- 新版本 UI：`UploadModal` 新增 `uploadMode='version'`、`documentId/documentTitle`，版本模式隐藏标题/类型/说明字段、隐藏课程目标、标题显示“上传新版本”；文件区 aria-label 区分；复用原 `validateUploadFile`、`UPLOAD_ACCEPT`、`maxUploadMb`（`fetchSettings`，失败默认 50 MB）、实际字节进度与 2 s/150 次任务轮询。
- `uploadDocumentVersion(documentId,file,onProgress?,signal?)` 只向 `POST /documents/{id}/versions` append `file`，超时 120000；`UploadResponse` 返回后按 `task` 轮询；不以任何新建资料字段复用 `/documents/upload`。Mock 同资料内同名同大小重复返回 409 `DUPLICATE_FILE`；新版本 `version_no = max+1`，`document.version_count` 增加，`current_version` 切到新版本，新建类型 `ingest` 的任务；测试断言 4 个版本与 `ready`（Mock 推进后）。
- 新版本 Modal 成功路径：`onCompleted` 同时触发详情/版本重新加载；处理完成以 `getDocumentVersionStatus` 读到的实际版本状态为准；如果 `Task.status` 已 succeeded 但资料状态仍 pending/parsing/chunking/embedding，则显示“处理任务已完成，但资料尚未就绪”，不显示可检索。查询版本状态失败显示“尚未确认资料索引状态”。
- 新增测试：`tests/document-operations.test.tsx`（真实 Mock API 下创建 v4、版本列表 [4,3,2,1]、重复 409、格式 415、进度、任务/独立状态；详情页新版本 Modal UI 流程）；`tests/upload-retry-compat.test.tsx`（task succeeded + embedding 不显示可检索）。

## 4. 编辑与软删除功能

- 新组件：`src/components/library/DocumentEditModal.tsx`。字段：资料标题（必填、whitespace、≤200）、资料类型（`DocType` 五项）、资料说明（≤1000，可空）；`DocumentUpdate` 载荷仅此三字段，`description` 空串用于清空（真实后端的空串/ null 语义仍待确认）。提交中禁用防重复；失败保留弹窗并显示 code/message；成功关闭并触发详情刷新。Mock 模式明确显示“Mock 模拟操作”Alert。
- 软删除：详情页页头“删除资料”按钮（危险色）使用 `Popconfirm` 二次确认；标题/说明写明默认仅软删除、保留原始文件和历史版本，不执行永久删除；取消不调用 API；确认调用 `deleteDocument(doc.id)`（没有第二参数/hard）；Mock 的 Popconfirm 说明“仅从浏览器内存移除并标记引用失效”。成功显示消息并导航 `/library`；失败在页面内显示“删除资料失败，数据未变更” + code/message，不离开当前详情。
- 入口均在现有详情页页头，未改整体布局；`/library` 原页面仍保留上传资料等操作。当前没有增加资料永久删除按钮，也不在文件库列表重复加删除入口。
- 新增测试：`tests/document-detail-compat.test.tsx` 的编辑载荷/刷新、取消不删、确认只发软删除、409/失败反馈；`tests/document-operations.test.tsx` 的真实 Mock API 编辑与软删除后 404/列表消失。

## 5. 任务状态及可信度展示

- `TaskBrief = {id,status,stage?,progress}`；`Task extends TaskBrief` 增加 `version_id,document_id?: string|null,task_type,attempt,error_code?,error_message?,meta?,created_at,started_at?,finished_at?`。`document_id` 现在兼容 null。
- `TaskStage = 'parse'|'clean'|'chunk'|'embed'|'persist'|'unknown'`；API 层处理别名：
  `parse/parsing→parse`、`clean→clean`、`chunk/chunking→chunk`、`embed/embedding→embed`、`persist→persist`，未知字符串→`unknown`。
  `taskStageLabel` 负责统一中文文案，各组件不再各自判断 stage；未知显示“其他处理阶段”，缺失显示“等待开始”。
- `getTaskError(task)` 统一安全读取 `error_code/error_message`（TaskBrief 缺字段或类型不对返回 null）；UploadModal 的失败文案、DocumentDetail 的任务失败 Alert、LibraryPage 的 TaskWatcher 失败消息均使用它，不再直接访问 `task.error_message` 作为唯一来源。`TaskBrief` 终态若运行时有错误字段也可显示，缺字段时显示“后端未说明原因”。
- `TaskProgress` 保留任务状态与索引状态两个独立标签；`progress` 只显示后端数值（不存在/非有限数显示“后端未提供数值进度”且不绘制进度条）；succeeded 且资料非 ready 时显示明确提示；succeeded + ready 才显示可检索。上传进度（浏览器已发送字节百分比）与任务进度（2 s 后 GET 的 `progress`）继续分开。
- 重试区分：任务查询失败/超时 → “重试查询”调用 `pollTask(同一 taskId)`，不调用 reindex；任务 `failed` → “重新索引（重试）”才调用 `reindexDocument(documentId, versionId)` 并轮询新 task。网络错误不自动触发重建索引，不自动重复创建任务。
- 可信度字段未改：`ChatMessage`、`CitationDetail`、`done` 继续可选读取 `citation_status/evidence_supported/semantic_support/invalid_citations` 和 `degraded_reason`；`semantic_support=not_checked`/缺失显示“语义未核验”；引用合法性与事实核验分开。SSE 10 个事件名、解析、本地取消“后端未停止”说明保持不变。
- 新增测试：`tests/task-compat.test.tsx`、`tests/upload-retry-compat.test.tsx`（详见 §7）。

## 6. 修改文件清单（本轮）

> 以下不含上两轮已存在但本轮未改的文件；本轮只写源码、前端测试、e2e 测试与本总结/上轮记录文件。

### 修改（源码、测试、e2e）

`frontend/src/api/client.ts`（422 详情解析）
`frontend/src/api/documents.ts`（编辑/软删除/新版本上传/独立版本分页/版本状态/任务归一化/全量版本合并）
`frontend/src/api/tasks.ts`（任务归一化）
`frontend/src/types/library.ts`（`TaskStage.unknown`、`document_id` null、`DocumentUpdate`）
`frontend/src/types/graph.ts`（预留 `overview` root 类型）
`frontend/src/utils/labels.ts`（unknown/`taskStageLabel`）
`frontend/src/utils/upload.ts`（真实/Mock 重复上传文案区分）
`frontend/src/utils/task.ts`（新增）
`frontend/src/utils/version.ts`（新增合并去重）
`frontend/src/utils/errors.ts`（新增未实现子接口识别）
`frontend/src/stores/graphStore.ts`（根筛选类型使用 GraphNodeType，overview 不开放）
`frontend/src/components/common/TaskProgress.tsx` + `.module.css`（progress 防护、索引未就绪提示）
`frontend/src/components/library/DocumentEditModal.tsx`（新增）
`frontend/src/components/library/UploadModal.tsx`（版本模式、任务/资料状态、重复文案、重试语义、实际进度）
`frontend/src/mock/mockDatabase.ts`（Mock 新版本上传/409/详情更新说明校验，不改 fixtures）
`frontend/src/mock/mockApi.ts`（`/documents/{id}/versions` 的上传进度路径）
`frontend/src/pages/DashboardPage.tsx`（去掉首课程冒充概览，改为占位）
`frontend/src/pages/GraphPage.tsx`（overview 类型兼容/不开放）
`frontend/src/pages/DocumentDetailPage.tsx`（独立引用/版本加载、编辑/软删除/新版本入口、父块与完整 ID、无页码来源、移除未就绪推导）
`frontend/src/pages/DocumentDetailPage.module.css`（父块工具栏/引用/焦点轻量样式）
`frontend/src/pages/LibraryPage.tsx`（任务失败消息使用安全错误读取）
`frontend/e2e/stage06.spec.ts`（Dashboard 概览断言改为占位，不等待不存在 canvas）
`frontend/e2e/stage06-compat.spec.ts`（新增本轮 Mock 构建关键页面验证）

### 新增测试

`frontend/tests/document-detail-compat.test.tsx`
`frontend/tests/document-operations.test.tsx`
`frontend/tests/api-contract-compat.test.ts`
`frontend/tests/task-compat.test.tsx`
`frontend/tests/upload-retry-compat.test.tsx`

### 新增/更新记录

`docs/ai-records/stage-06-frontend-compatibility-summary.md`（本文件）
上一轮 `docs/ai-records/stage-06-frontend-summary.md`、`stage-06-frontend-actual-contract.md` 保留未改。
未改 `frontend/package.json`、`frontend/package-lock.json`、`backend/`、`docs/contracts/`、`docs/architecture/`、`docs/planning/`、`sample-data/`、`evaluation/`、根公共配置、GitHub Actions；未改共享 `docs/contracts/mock/`，未改 17 份前端 Mock JSON 副本（读取核对 SHA-256 仍与共享源一致）。

## 7. 完整测试和构建结果（本轮实际执行）

| 命令 | 实际结果 |
| --- | --- |
| `npm.cmd run lint` | 退出 0，`eslint . --max-warnings 0`，0 warning/error（最终） |
| `npm.cmd run typecheck` | 退出 0，`tsc -b --noEmit`（最终） |
| `npm.cmd run test:run -- --reporter=verbose` | **15 test files passed，129 passed / 0 failed / 0 skipped**；Vitest 3.2.7；Duration 248.23s（`maxWorkers:2`，这是 jsdom+AntD 的真实耗时） |
| `npm.cmd run build`（默认生产模式，未设置 `VITE_USE_MOCK`） | 退出 0，Vite 6.4.6，✓ built in 18.51s；有 `antd` chunk 818.40 kB > 700 kB **非失败警告**；无 TS 错误 |
| Playwright：`playwright test e2e/stage06-compat.spec.ts --reporter=list`（Mock 构建，Edge） | **1 passed（14.4s；整次 49.2s）**，覆盖 Dashboard 占位、详情编辑、独立版本、新版本上传、软删除取消/确认；三张 compat 截图新生成 |
| Playwright 回归：`--grep=两种桌面分辨率`（旧 spec，截图输出到临时目录） | **1 passed（22.2s；整次 1.0m）**，两分辨率主要页面无横向溢出；没有覆盖原 22 张 |
| Playwright 回归：`--grep=资料管理`（旧 spec，截图输出到临时目录） | **1 passed（17.4s；整次 49.9s）**，资料表单、删除确认、上传到“模拟处理完成”；没有覆盖原 22 张 |
| Mock 构建说明 | 上述 Playwright 通过 `playwright.config.ts` 的 `webServer` 自动构建 `dist-mock` 并以 `vite preview --port 5174` 预览；**均不是正式后端联调** |

> 注：上一轮旧的 “97 项 Vitest / 5 项 Playwright / 生产构建通过” 是历史结果；本轮完整 Vitest 扩展到 129 项（新增 32 项），本轮没有重新执行旧 5 条 E2E 的全部，只执行了与本轮修改直接相关的 2 条旧 E2E 和新增 1 条。全部测试都真实执行过上述命令。

### 新增测试覆盖对应

- 引用接口失败不阻塞资料详情：`document-detail-compat` 裸 404、资源 404、网络错误三个场景。
- 独立版本列表加载：`document-detail-compat` 不带 versions 仍加载、接口失败降级；`api-contract-compat` 分页/去重。
- 编辑、软删除、新版本上传：`document-detail-compat`（UI 载荷/确认/失败）、`document-operations`（真实 Mock API 与详情 UI 流程）。
- TaskBrief/Task 兼容、stage 别名/未知、错误安全读取：`task-compat`。
- 任务完成但资料未 ready：`task-compat` 的 `TaskProgress`、`upload-retry-compat` 的 UploadModal。
- 真实模式错误不回退 Mock：`api-contract-compat` 新增用例 + 既有 `mock-api.test.ts`。
- 真实/模拟重复上传文案：`api-contract-compat` 的 `duplicateUploadNotice(true/false)`。
- 404、410 等错误：既有 `pdf-viewer.test.tsx` 已覆盖 `classifyPdfError`（404/403/410/密码/损坏/网络）和 404 文件提示；`document-detail-compat` 新增资源 404 与裸路由 404 的区分；未改 PDF 行为。
- 完整块 ID、无页码来源：`document-detail-compat` 的长 `parent_/child_` ID、段落、章节路径、父块查看。
- 任务查询失败不触发重复 reindex：`upload-retry-compat`。

## 8. 关键页面验证证据

- 新截图（仓库外 `stage-06-screenshots/` 目录，1366×768）：`compat-dashboard-overview-1366x768.png`（Dashboard 占位，不含图谱 canvas）、`compat-document-detail-actions-1366x768.png`（编辑后的标题、v3/v2/v1、编辑/上传新版本/删除资料/重新索引按钮，无横向溢出）、`compat-document-version-upload-1366x768.png`（新版本 Modal，仅文件选择，未出现标题/类型/说明字段）。
- 原 22 张截图文件名、位置、数量均保留（目录共 25 张：22 旧 + 3 新）。旧 E2E 回归使用临时 `XUEMAI_SCREENSHOT_DIR`，故未覆盖旧文件。
- 本轮实际执行页面行为：Dashboard 显示“全局知识脉络概览尚待接口确认”；在 `doc_01HQ0000000000000000001` 编辑标题、上传 `数据结构兼容性补充.md` 后在版本记录看到 v4/新文件；删除确认可取消、确认后回到 `/library`；无 `pageerror`、无横向溢出（上述 Playwright 断言）。
- 所有截图均为实际 Playwright 页面截图，不是 AI 效果图；没有生成或修改真实后端内容。

## 9. 仍需队长确认的字段/语义

1. **新版本响应/当前版本**：真实 `POST /documents/{id}/versions` 是否按当前 OpenAPI 返回 `UploadResponse`（含 `task`/`version`/`duplicate`）；新版本是否立即成为 `current_version_id`，以及新版本解析中时 `current_version.status` 的准确取值。前端不伪造 ready，仅读真实资料/版本状态。
2. **错误路由判定**：未实现引用接口的裸 `HTTP_404` 识别规则目前仅针对无 `details`/无 `request_id`、非统一信封的 404，以及 405/501/明确的未实现码；如果真实后端用其他错误信封/错误码表示路由未接入，请告知，后续只改这处分类器。
3. **`TaskBrief` 终态错误字段**：真实 `GET /tasks/{id}` 是否始终返回完整 `Task`（含 `task_type,error_code,error_message,attempt,created_at`）；`TaskBrief` 是否仅用于上传响应。当前用安全读取，若 TaskBrief 无错误字段则只显示通用失败原因。
4. **阶段枚举最终版**：`parse/parsing`、`chunk/chunking`、`embed/embedding` 已归一化；`stage` 最终枚举（是否含 clean/persist 之外的名称）待队长统一后收敛。未知阶段目前显示“其他处理阶段”。
5. **`DocumentUpdate.description`**：OpenAPI 为 string，不提供 nullable；编辑清空时前端发送空字符串（不是 null）。需要确认真实后端是清空还是保留/转 null；上传 `description` 空白时仍未发送（旧行为不变）。
6. **`Course.credit=null`**：按原实现，编辑表单清空不会发送 `credit:null`（发送省略字段），未擅自改业务含义；如需要支持清空学分，请确认后更新契约与表单。
7. **`GET /documents/{id}/versions` 分页**：前端按 `total_pages` 逐页读取并以 `id` 去重；请确认真实返回与排序。`GET /documents/{id}` 若不带 `versions`，现已独立补齐。
8. **阶段 5.5 字段**：`semantic_support/citation_status/evidence_supported/invalid_citations/fallback_*` 仍按可选字段兼容读取；缺失显示未核验，未改契约。待正式补契约后再确认字段层级/枚举。
9. **真实 PDF Range**：前端不改手动 Range；真实联调需 dev proxy/same-origin reverse proxy；`vite preview` 不代理 `/api`。206 未实测，不能宣称已通过。

## 10. 等待共享 Mock 同步的事项

- 队长负责共享 Mock 修复：`cpt_9f3a2b1c` → `cpt_9f3a2b1c4d5e6f70`；`rel_e007` 先修边方向与证据语义统一。当前工作区尚未收到修复后的共享 Mock；**未修改 `docs/contracts/mock/`，未自行修改 17 份前端 Mock 副本，未增加模糊 ID 匹配，未反转先修边**。
- 本轮核对：17 份 `frontend/src/mock/data/*.json` 与共享 `docs/contracts/mock` 同名文件 SHA-256 全部一致（mismatches=0）；仍为手工副本，无自动同步脚本。
- 待共享 Mock 进入集成分支后，按队长授权统一同步并重新核对哈希与相关测试；目前没有以本轮前端改动掩盖、纠正或绕开共享数据错误。

## 11. 真实联调尚未完成的范围

- 真实后端本轮只按队长报告与现有 OpenAPI 核对，**没有启动或请求真实后端**；所有编辑、软删除、新版本上传、任务状态、引用失败/版本失败降级均是 Mock/测试替身验证。
- 未完成真正接口联调：认证/CORS 部署、真实学期/课程/资料/上传/版本上传/文件下载、真实解析器、实际任务与 `error_code`、真实文件 404/410/206、RAG/检索、SSE `/chat/stream`、会话、引用详情、AgentRun、全量图谱/概念/关系/时间线、版本对比。留待阶段七或队长统一安排。
- 真实后端未确认的字段/行为见 §9；未确认前不更改其业务含义。

## 12. 当前 Git 状态

- 当前分支 `feature/frontend-workspace`；HEAD `1a02b01a54da22e1674bbc824d57f57fd40551b8`（与任务基线一致）。
- 本轮开始前：`M=16`、`D=3`、`??=54`，`status` 共 73 条记录，未跟踪文件 117 个（含前两轮的全部开发成果）；所有原有成果均保留。
- **写入本总结后**：`M=16`、`D=3`、`??=60`，`git status --porcelain=v1` 共 **79 条记录**，逐文件展开未跟踪文件 **128 个**（新增内容包含本轮源码/测试/总结；旧 22 张截图仍在仓库外，不在 Git 状态中）。
- `frontend/package.json`、`frontend/package-lock.json` 无改动；`backend/`、`docs/contracts/`、`docs/architecture/`、`docs/planning/`、`sample-data/`、`evaluation/`、`.github/` 无改动；17 份 Mock JSON 与共享源哈希一致，未改共享 Mock。
- 本轮仅使用只读 `git branch/rev-parse/status/diff/ls-files`；没有执行任何 Git 写操作、没有 commit/push/PR。`git diff --check` 退出 0（读取时）。

## 13. 是否具备提交及创建 PR 的条件

**当前不具备立即提交或创建 PR 的条件**：

- 根据本轮操作限制，未获得 `git add/commit/push` 或 PR 授权，必须等待队长验收与后续 Git 授权；
- 共享 Mock 的高亮 ID / `rel_e007` 尚未收到修复同步，最终契约字段（阶段 5.5、stage 枚举、description/credit=null、新版本响应/当前版本行为）仍待队长确认，真实后端与 Range 等联调未完成；
- **已完成的部分**：本地源码修复与新增测试通过，TypeScript/ESLint/完整 Vitest/生产构建通过，Mock 构建新增与相关 Playwright 验证通过，关键截图已保留；可在队长审核与明确 Git 授权后再提交/创建 PR。

## 14. 附：本轮日志（仓库外，仅作本机核验记录）

仓库外工作目录下的日志：`vitest-compat-full.log`、`playwright-compat-2.log`、`playwright-compat-regression-visual.log`、`playwright-compat-regression-library.log`、`compat-production-build.log`。这些日志不是 Git 交付物，未提交。
