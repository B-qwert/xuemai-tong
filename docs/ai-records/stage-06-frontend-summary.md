# 阶段六 AI 开发记录 · 队员 C · 前端开发与知识可视化

> 日期：2026-12-20　分支：`feature/frontend-workspace`　基线：`1a02b01a54da22e1674bbc824d57f57fd40551b8`
>
> 本记录依据实际执行的命令、测试输出与真实浏览器截图整理；所有 Mock 演示均不等同于正式后端联调。

## 1. AI 工具、模型与环境

| 项 | 实际情况 |
| --- | --- |
| AI 编程工具 | DeepSeek Harness（DSH）会话内编码代理（DSH 安装版本界面未提供，未编造） |
| AI 模型 | `deepseek-v4.1-flash`（主代理及继承当前模型的只读研究子代理） |
| 主代理承担 | 阅读约束、类型/API/状态/布局/页面/测试实现、运行检查、截图、记录 |
| 只读研究子代理 | 分别梳理协作规划、架构/引用/图谱约束、OpenAPI 与 Mock 对照；不修改文件 |
| 人工决策 | 用户提供任务单、优先级、权限边界与“继续”推进；没有人工代码修改；技术实现方案由 AI 在授权范围内完成 |
| 操作系统 | Windows 11 家庭版 中文版，10.0.26300.0 / Build 26300 |
| 磁盘 | C: 初始可用约 210.9 GB |
| Git | 2.54.0.windows.1 |
| Node.js | v24.16.0（仓库无 `engines`；CI 为 Node 22；`frontend/README.md` 要求 ≥20） |
| npm | 11.13.0（本机 `npm.ps1` 被执行策略阻止，改用 `npm.cmd`，未修改 PowerShell 策略） |
| 浏览器 | Microsoft Edge 159.0.4402.55（Playwright `channel: 'msedge'`，未下载浏览器） |
| 实际依赖版本 | React 19.3.1、Ant Design 5.29.3、Vite 6.4.6、pdfjs-dist 4.10.38、Playwright 1.66.1（均来自已有锁定依赖） |
| 新安装工具 | 无。未安装 Python 后端、uv、Ollama、Embedding 模型、Docker，未使用任何 DeepSeek API Key |

首次环境与 Git 记录：

- 当前工作目录为空；在该目录下克隆到项目目录 `xuemai-tong`。
- GitHub API 只读检查 HTTP 200；第一次 `git ls-remote` 连接被重置，重试成功；确认 `main=3268fc3…`、`develop=1a02b01…`。
- 克隆默认落在 main；创建本地 `develop` 跟踪分支并 `merge --ff-only origin/develop` 后 HEAD 为 `1a02b01a54da22e1674bbc824d57f57fd40551b8`。工作区干净，创建 `feature/frontend-workspace` 前本地/远程均无同名分支。
- `npm ci`：新增 504 个 packages，退出码 0。仅有 `whatwg-encoding`、`glob`、`eslint` 等上游 deprecated 警告；之后检查 `frontend/package.json`、`frontend/package-lock.json` 未被修改。

## 2. 阅读依据

直接或通过只读研究子代理摘要核对：

- `AGENTS.md`、`CONTRIBUTING.md`、`README.md`、`docs/README.md`、`frontend/README.md`、`.github/workflows/frontend-ci.yml`。
- 前端设计全文：`docs/architecture/08-frontend-design.md`（路由、三栏布局、问答状态机、引用、图谱、响应式、状态设计）。
- 系统/RAG/智能体/图谱相关：`docs/architecture/02-system-architecture.md`（§9.5–9.7 隐私、发送上下文边界）、`04-rag-design.md`（分数语义、引用校验）、`05-agent-design.md`（公开轨迹与三工具）、`06-knowledge-graph-design.md`（关系语义、先修证据、Cytoscape 编码）。
- 契约与数据：`docs/contracts/openapi.yaml`（路径、响应、schema）、`docs/architecture/07-api-contract.md`、`docs/contracts/mock/*.json`、`mock/README.md`、`mock/index.ts`；另读了阶段五最终集成/修复记录中关于安全降级的说明。
- 规划与验收：`docs/planning/team-division.md`、`task-backlog.md`、`acceptance-criteria.md`、`development-roadmap.md`；`frontend/package.json`、`package-lock.json`、`frontend/src/` 原有代码与测试/配置、`frontend/.env.example`、`vite.config.ts`、`tsconfig*.json`。
- 现有前端基线（修改前）：ESLint 0、typecheck 0、Vitest 13 passed。

## 3. 公共接口确认（以 OpenAPI 为准）

| 领域 | 本阶段采用的契约事实 |
| --- | --- |
| 基础 | Base URL `http://localhost:8000`，API 前缀 `/api/v1`，字段 snake_case，时间 ISO 8601；前端默认 `VITE_API_BASE_URL=/api/v1` 经 Vite 代理 |
| 分页/错误 | `page/page_size` → `items,total,page,page_size,total_pages`；错误 `{error:{code,message,details?,request_id?}}` |
| 学期/课程 | `GET/POST/PATCH/DELETE /semesters`、`/courses`；SemesterCreate 必填 `name,academic_year,term_no`；SemesterUpdate 仅 `name,start_date,end_date,note`；CourseCreate 必填 `semester_id,name`，CourseUpdate 不含 `semester_id`；有下级返回 409 |
| 资料 | `GET /documents` 筛选、排序、分页；`GET /documents/{id}` 含 `versions`；版本摘要含 `status,chunk_count,file_ext,file_size`；`GET /documents/{id}/chunks|citations|tasks` 分页 |
| 上传 | `POST /documents/upload` multipart：`file,course_id` 必填，`title,doc_type,description` 可选；201 新文档 + task，200 duplicate=true + task=null；413/415 等保留后端错误码 |
| 任务 | `GET /tasks/{id}` 返回 `status=queued/running/succeeded/failed/canceled`、`stage=parse/clean/chunk/embed/persist`、`progress` 0–100；2 s 轮询，终态或超时停止，不推算后端百分比 |
| 问答 | `POST /chat/stream` 使用 `question(1~1000)`、可选 `session_id` 与 `semester_ids/course_ids/doc_types`；前端用 Fetch POST + ReadableStream（非 EventSource） |
| SSE | `agent_start` 首、`done` 尾、`error` 后可继续并仍以 `done` 结束；事件字段按 07/08/Mock：`run_id,message_id,step,tool,args_summary,summary,latency_ms,count,page_no,relevance,degraded_reason?` 等 |
| 会话 | `/sessions` CRUD、`/sessions/{id}/messages`；加载历史会话后按 `agent_run_id` 请求 `/agent/runs/{id}` |
| 轨迹 | 只展示公开 node/tool/llm/retrieval 步骤、标签、状态、耗时、token、输出摘要；不展示隐藏推理、完整 prompt/上下文 |
| 引用 | `CitationSummary` 用于 SSE `[n]` 映射；`GET /citations/{id}` 返回 OpenAPI `CitationDetail`：`id,citation_index,quote,is_valid,file_available,file_url,page_no,section_path,relevance,document{...},version{...},semester{...},course{...}`；`semantic_support` 仅作可选读到字段 |
| 文件/PDF | 版本文件 `GET /documents/{id}/versions/{version_id}/file`；引用详情 `file_url` 为相对 `/api/v1/...`，不重复拼前缀；用 `page_no` 前后端传递，PDF.js 只做页级跳转与文字摘要；高亮/坐标未提供则不伪造 |
| 图谱 | `GET /graph` 必须 `root_type + root_id`（semester/course/concept/document），另有 `depth,relation_types,min_confidence,max_nodes=300,max_edges=800,include_structural`；响应 `elements.nodes[].data`、`elements.edges[].data`、`meta`；只由转换函数整理，不生成概念/边 |
| 概念时间线 | `GET /graph/concepts/{id}/timeline`：`concept,cross_semester,timeline[].semester→courses[].course→documents[].document→occurrences[].{chunk_id,page,section,quote},total_occurrences`，按学期升序展示 |
| 版本 diff | `/documents/{id}/diff` 已确认在契约中；按 P1 处理未做独立页面/对比 UI，不影响 P0 |

### 需队长确认的契约 / Mock 缺口

1. **阶段 5.5 字段未进入 OpenAPI/08/Mock**：`semantic_support`（固定 `not_checked`）、`citation_status`、`evidence_supported`、`invalid_citations`、`fallback_mixed_citations` 等 fallback 状态。前端只在响应中存在时作可选展示，缺失时显示“未核验”，不把 `is_valid` 当语义支持；请补契约字段及层级。
2. **图谱概览接口**：08 写首页 `GET /graph` 概览，但 OpenAPI 强制 `root_type/root_id`。前端从后端数据选第一门课程作为真实根节点，不发送无参请求；请确认该展示策略或新增概览契约。
3. **08 的 Citation 类型与 OpenAPI 不一致**：按 OpenAPI `CitationDetail`（`id` + 嵌套对象）实现；08 的扁平 `citation_id/document_title` 仅用于 `CitationSummary`。
4. **SSE 字段/状态口径**：07 用 `page`，OpenAPI/Mock 用 `page_no`，按 `page_no`；`degraded_reason`、`error.code` 枚举在文档间不完全一致，前端按字符串容错；`done.status=succeeded` 映射为 `MessageStatus=completed`；OpenAPI 事件 schema 只给示例，建议补机器可读 schema。
5. **Mock 标识不一致**：`sse-events.json` 的 `graph_update.highlight_ids` 使用 `cpt_9f3a2b1c`、`doc_010`、`doc_025`，但 `graph.json` 节点 ID 为 `cpt_9f3a2b1c4d5e6f70`、完整 `doc_…`。前端在问答右栏显示“收到 3 个高亮标识”，图谱页只对当前范围精确匹配并说明“0/3 匹配”；不做模糊匹配，请统一 Mock。
6. **Mock 先修证据语义可疑**：`rel_e007` 为 `反向传播 → 梯度下降` 的 `prerequisite_of`，但其 `evidence.quote` 写“在理解反向传播之前，需要先掌握梯度下降…”，语义上像反向先修。前端按后端边渲染并展示原文证据，不擅自改数据；请队长复核 Mock 的方向/证据文案。
7. **Mock 静态图谱/任务**：`graph.json` 忽略查询筛选且仅为单课程样本；前端 Mock 适配器只对 `machine learning` 课程根返回样例，其他根为空；`tasks.json` 的 parsing/chunking/embedding 是夹具键而非 status，Mock 内部遵循 `running + stage`。Mock 多工具 SSE 还包含 P1 `analyze_application`，界面明确标注为 Mock P1 示例。
8. **差异语义**：07 与 OpenAPI 对 `removed` 的 `quote/base_quote` 说明不同；本阶段未实现版本对比 UI，留待 P1 澄清。
9. **依赖风险**：Ant Design 5 在 React 19 下控制台提示兼容性 warning；未新增官方 patch 包，需队长决定是否批准依赖或升级。

## 4. 已实现内容

### 布局与页面

- `MainLayout`：浅色学术风工作台，左侧导航（可按 lg 断点收折并记忆）、顶部当前位置、全局 Mock/真实 API 徽标、Mock 警示条、常驻隐私页脚；所有业务页面共用主题与错误边界。
- `ChatLayout`：236px 会话侧栏（导航、历史会话、新建、重命名、删除确认）+ 中央问答 + 312px 引用/知识脉络右栏；<1250px 时右栏收进抽屉。页面固定 100vh，消息区独立滚动，输入区常驻。
- 路由：`/`→`/dashboard`、`/dashboard`、`/library`、`/library/documents/:documentId`、`/chat`、`/chat/:sessionId`、`/graph`、`*`。未创建 P1 的 `/versions`、`/settings`、`/login`。
- 全局状态：加载骨架、内联错误、空状态（说明下一步）、404、会话不存在、资料不存在、React ErrorBoundary；无白屏；错误不只靠颜色，同时有图标和文字。
- 隐私：`PrivacyNotice` 逐条使用 02 §9.7 七条原文 + 本地 Embedding/云端 LLM 说明；首页常驻、页脚、问答首次 Modal；可“重新显示问答前提示”（偏好存 localStorage，不存对话/密钥）。

### 学期 / 课程 / 资料 / 上传

- 三栏资料管理：学期、课程、资料；自动选择、API keyword 搜索、类型/状态筛选、刷新、列表加载/错误/空态。
- 学期/课程 Modal 表单：必填、trim、长度、学年格式与范围、日期先后、学分范围、排序整数校验；编辑锁定不可改字段；提交中禁用与 `submittingRef` 防重复；失败在弹窗内显示后端 code/message；成功后才关闭并刷新。
- 删除确认（Popconfirm）：取消不删；确认删除调用 API；409 仍在页面显示“操作失败，数据未变更 + code/message”，不静默显示成功。表单提示与 API 错误均保留真实后端错误展示路径。
- 上传 Modal：拖拽/选择、前端扩展名/大小/空文件校验（以后端为最终校验）；实际字节进度（仅有 total 时显示，不伪造）；multipart 字段按 OpenAPI；201 新文档、200 duplicate 分别展示；Mock duplicate 用同名同大小模拟哈希去重。
- 任务：upload 返回 task → 每 2s GET `/tasks/{id}`，展示服务端 progress/stage/status；区分“上传进度 / 后端处理进度 / 索引状态”；失败显示错误并提供重新索引/重试；取消/关闭会 abort 上传与控制轮询；列表有非 ready 文档时每 5s 静默刷新；组件卸载清理。
- 资料详情：文本块分页、版本记录（只读、PDF/原文件入口）、引用记录与所在会话链接、处理任务；当前任务进度与失败重试；概念/被引统计；Mock 缺失数据明确说明，不生成伪文本块。
- 删除旧阶段四占位页、HealthCard、healthStore，避免遗留“尚未实现”旧文案；原测试中“占位未实现”断言改写为新功能断言，未减少覆盖。

### 问答、SSE、轨迹、引用、PDF

- `ChatPage`：欢迎页/示例问题（填入输入框）、范围选择（学期/课程，随 ChatRequest 数组发送）、输入（Enter 发送/Shift+Enter 换行、1000 字）、发送/停止生成、重试/重新生成、新会话 URL 同步与历史恢复、失效会话 404。
- `chatStore`：Zustand 流式状态机（idle/connecting/streaming/completed/degraded/error）、AbortController、递增请求序号防旧流/旧会话覆盖；`done` 最终化消息，`error` 后继续等 `done`；取消只中止本地读取并保留已收文本，不宣称后端已撤销。
- `api/sse.ts`：独立 Fetch + ReadableStream 客户端；增量 SSE 解析（CRLF/LF/空行、注释心跳、多行 data、多 data 事件、不完整缓冲、UTF-8 TextDecoder(stream:true) 跨字节分片）；`done` 未收到视为协议错误；HTTP 错误透传统一错误；网络断开/取消有独立提示；读器/取消监听/卸载清理。
- Mock SSE 使用同一解析器回放 `sse-events.json`，并用 19 字节切片穿过中文；`agent_start`/`done` 校验；明确在 UI 多处标记 Mock 固定剧本；Mock 任务/流式不访问网络、不调用任何模型 API。
- `AgentTracePanel`：默认折叠、执行中展开；工具名/中文标签/用途、参数摘要（截断）、状态图标+文字、耗时、结果摘要、检索证据数量、总 token/耗时/意图、安全降级说明；只展示公开字段，不显示隐藏推理/prompt；历史通过 `/agent/runs/{id}`，“查看执行轨迹”按钮可展开当前面板；P1 Mock 工具标注。
- `MarkdownRenderer`：ReactMarkdown，`skipHtml`，无 `dangerouslySetInnerHTML`；链接只允许 http/https（外链 target=_blank + rel noopener noreferrer nofollow），图片不加载远程资源；代码块/行内代码不替换 `[n]`；引用 `[n]` 只匹配后端 citations，缺失时显示 `[n?]` 与“引用缺失”，流式未到达显示“尚未确认”；自定义组件用 useMemo 稳定，避免流式 delta/点击导致引用按钮卸载。
- `CitationDrawer`：加载/错误/重试；合法/失效/文件不可用/`file_url` 缺失分别处理；展示资料、课程、学期、版本、页码/页级定位、章节/段落、相关度 high/medium/low、证据支持标记、引用合法性和原文摘要；语义事实固定按“未核验”理解；不使用百分比/RRF 展示；真实模式按版本扩展名决定 PDF.js 或非 PDF 文本段/原文件入口；Mock 明确提示并给出独立 PDF.js 演示样张。
- `PdfViewer`：本地 `pdfjs-dist` 4.10.38 + `pdf.worker.min.mjs?url` 打包（无 CDN）；加载、渲染、404/403/410/密码/损坏/网络错误分类；初始页码 clamp；上一页/下一页/输入跳转/越界提示/缩放/重试；过期渲染取消、清理 loadingTask/PDF 文档/renderTask、卸载销毁；只页级定位，不伪造坐标/高亮。

### 图谱与时间线

- `GraphPage`：根类型/根节点筛选、depth 1–3、min_confidence 0–1、关系类型复选（普通相关、先修、应用、演进、组成）、结构边开关；参数按 OpenAPI 传 `relation_types`、`include_structural`、`max_nodes=300`、`max_edges=800`；应用筛选；根选项并行从后端读取；首根策略如上待确认。
- `GraphCanvas`：Cytoscape.js；节点类型同时用形状/颜色/标签编码；普通相关无箭头（`related_to` 永不画成先修）；先修橙色粗实线有向箭头、仅 `has_evidence=true` 才展示，缺证据边会被转换层丢弃并提示；结构边、应用/演进/组成各自线型/方向；选择高亮、拖动、滚轮、缩放控件/适应画布、ResizeObserver、销毁监听器/实例；布局始终 `animate:false`（不播动画，确保性能）；大画布 fit 自动缩放上限 1.45（紧凑预览 1.05），仍可手动放大；文字版节点/关系列表供键盘操作。
- 节点详情：概念从 `/graph/concepts/{id}` 加载描述/别名/出现学期/相关概念；资料/课程/学期提供资料库/详情入口；概念可打开时间线。边详情：`/graph/relations/{id}` 加载原文证据、来源资料链接；404 只显示边字段并说明“无独立证据详情”，不推断证据。
- `ConceptTimelineDrawer`：按 OpenAPI 学期升序，标签跨学期出现/单学期，source 说明，首次出现仅指返回时间线最早记录；课程→资料→出现位置（页码、章节、chunk_id、quote）、资料链接；加载/错误/空态；Mock 合成样例警示。
- 图例（节点形状/颜色、关系线型/箭头文字说明）；空图谱、裁剪提示、高亮精确匹配说明、加载/错误重试。

### API / 状态 / Mock

- `src/api/`：Axios 统一 REST 客户端（`apiRequest`）、错误归一化（`ApiError` code/message/status/details/request_id）、超时/网络/取消分类；Axios 仅 REST；Fetch 独立 SSE；各资源 endpoint 封装在 api 模块，不在组件里重复直写网络。
- `src/mock/`：`MockDatabase` 内存 CRUD、上传/去重/任务状态机、会话/引用/概念/关系；`mockApi.ts` 延迟/取消/上传进度；`mockSse.ts` 固定剧本回放并提交会话；仅显式 Mock 模式动态导入，真实错误直接抛出，不回退；Mock 上传/任务/问答/图谱均在 UI 标注为模拟。
- Mock fixture：将仓库 `docs/contracts/mock` 的 17 个 JSON 原样复制到 `frontend/src/mock/data/`（其他 3 个未用文件未保留）供 Vitest/独立构建读取，来源 `develop@1a02b01`；不改共享 Mock、不声明为正式契约。
- Zustand：`appStore`（仅折叠与隐私偏好，localStorage）、`libraryStore`（三级列表与 CRUD，序号防竞态）、`chatStore`（当前会话/流式/轨迹，不持久化）、`graphStore`（数据/筛选/选中，仅筛选持久化）；局部表单/弹窗/上传进度用 React 本地 state。
- 生产构建默认真实模式；错误状态可见， `VITE_*` 仅公开配置，无 Key、无直连 `api.deepseek.com`、无 localStorage 密钥。

## 5. 实际执行记录

| 命令 / 检查 | 实际结果 |
| --- | --- |
| `npm.cmd ci` | 退出 0；added 504 packages；有 deprecated 警告，无 audit fix、无 install、未改 lock |
| 修改前 `npm.cmd run lint` / `typecheck` / `test:run` | 0 / 0 / **13 passed**（基线） |
| `npm.cmd run lint`（最终） | 退出 0，`--max-warnings 0` |
| `npm.cmd run typecheck`（最终） | 退出 0 |
| `npm.cmd run test:run`（最终） | **10 test files passed，97 passed / 0 failed / 0 skipped**；Vitest 3.2.7，耗时 178.68s（本机 jsdom + AntD 较慢；`maxWorkers:2` 降低并发争用，未放宽断言） |
| `npm.cmd run build`（最终，真实模式默认） | 退出 0；`tsc -b && vite build`，✓ built in 10.78s；有 antd chunk >700 kB 警告（807.95 kB，gzip 255.36 kB），非失败 |
| `npm.cmd run test:e2e -- --reporter=list`（最终） | **5 passed（1.6m）**；Edge 159，系统浏览器，无下载；自动构建 `dist-mock` + `vite preview` 127.0.0.1:5174；见下 |
| 真实模式无后端浏览器检查（最终 dist，5175） | 徽标“真实 API”；无“Mock 模拟模式”条、无 Mock 示例掩码；显示“概览加载失败 HTTP_500…”与重试；无 pageerror；截图保存 `stage-06-screenshots/real-mode-dashboard-no-backend-1366x768.png` |

### Vitest 覆盖（97 项，10 文件）

- `app.test.tsx`：路由重定向、主导航/当前页、概览数据/模式/隐私、资料三级列表/详情/不存在、问答欢迎/历史/不存在、图谱页、404、旧占位文案清理；保留并改写原 3 个 API 配置断言。
- `mock-api.test.ts`：Mock/真实模式、CRUD、409 冲突、上传格式 415、重复文件、上传实际字节进度、任务服务端进度到 ready、reindex、引用 404/失效、图谱筛选/空根；真实模式失败不调用 Mock。
- `library-forms.test.tsx`：学期必填/学年格式/日期先后/成功载荷/编辑只提交可改字段/失败/防重复；课程必填/学分范围/创建载荷/失败。
- `upload.test.tsx`：扩展名、大小、空文件、拖拽选择后的 UI 错误、后端 404 失败、上传成功到“模拟可检索”与 `onCompleted`、状态/清理。
- `sse.test.ts`：解析（分片/CRLF/多事件/多行 data/心跳/尾包）、逐字节 UTF-8、Fetch 正常/HTTP 错误/网络/Abort/协议错误、`streamChat` Mock 正常、error→degraded done、引用与 run 持久化。
- `markdown.test.tsx`：脚本/原始 HTML 剥离、javascript: 链接、外链 rel、图片不加载、有效引用点击、缺失/流式未确认引用、代码块内 `[n]` 不转换。
- `chat.test.tsx`：新会话发送→流式回答→引用抽屉→时间线/轨迹；首次隐私提示；失效引用；AgentTracePanel 工具/数量/失败/降级/P1 标注。
- `pdf-viewer.test.tsx`：页码 clamp/翻页/输入解析、错误分类、相对 URL；mock PDF.js 下 initialPage、翻页、越界提示、缩放、卸载取消/销毁、404 UI。
- `graph.test.tsx`：转换（相关无向、先修有向须证据、缺证据/悬空丢弃）、节点形状；图例；ConceptTimelineDrawer 两学期升序、首次出现、来源/资料链接、404 错误。
- `ui-states.test.tsx`：Mock/真实 ModeBadge、ModeBanner 仅 Mock、空/错状态；资料页 Popconfirm 取消不删、确认后 409 失败内联提示且列表保留。

### Playwright 5 条（Edge）

1. 1366×768 / 1920×1080：Dashboard、Library、DocumentDetail、Graph、Chat 欢迎/一次流式回答截图；`documentElement/body.scrollWidth <= clientWidth` 检查均通过。
2. 资料管理：新建学期/课程表单校验、上传合成 Markdown、显示“上传完成”“模拟处理完成：可检索”、关闭后资料卡片出现、课程删除确认取消、学期删除确认 409 错误内联反馈。
3. 智能问答：范围选择（实际 AntD 下拉层可见选项点击）、发送示例、流式完成、展开轨迹（工具/证据数量）、点引用打开抽屉（页级定位/语义未核验/原文）、打开独立 PDF.js 演示样张并验证下一页、跳第 4 页、125% 缩放。
4. 停止生成：等到部分答案后点击“停止生成”，显示停止说明与“重新生成”，部分内容保留；重新生成后完成。
5. 图谱：实际 Cytoscape 画布加载、放大/缩小/适应、文字版选“梯度下降”节点→概念详情与时间线（两学期、首次出现、来源）、选先修边看证据、选普通相关边看无向说明。

曾有 E2E 测试定位问题（AntD 两字按钮自动插空格、虚拟列表隐藏 role=option、Select 不把选中文本放进内部 input、1366 下提示说明被响应式隐藏），只修正测试定位或等待，不修改产品语义；最终 5 passed。曾因在 Vitest 运行期间同时开 Vite dev，Windows 文件 watcher 对 Vitest 临时文件报 `EBUSY`；后续浏览器测试改用静态 `vite preview` 的 Mock 构建，不修改用户系统或产品功能。

## 6. 修复过的问题（如实记录）

- 初始 PowerShell 禁止 `npm.ps1`：使用 `npm.cmd`，未放宽执行策略。
- Vitest 拒绝读取 frontend 外 `?raw` Mock：复制为前端只读 fixture 副本，不改共享数据/不推广为契约。
- 资料页无课程时 store 残留无效字段（类型检查发现）：清理实现，typecheck 恢复 0。
- AntD InputNumber 对超 20 学分自动夹断，导致“校验错误”不出现：去掉 min/max 自动夹断，由明确校验拒绝；避免静默把 25 改成 20。
- PDF 跳转越界提示被 `goToPage` 立即清空：保留越界 notice；PDF 测试中的 jsdom `scrollTo` 未实现：改为设置 `scrollTop`。
- 点击引用/打开抽屉导致 Markdown 自定义 `a` 组件重建、旧按钮脱离 DOM / 点击丢失：`MarkdownRenderer` 用 `useMemo` 稳定 components；长测说明流式重渲染时保持引用目标稳定。
- 消息下方“查看执行轨迹”只请求 run 而不展开面板：增加 `openSignal`，点击后展开。
- 图谱大屏自动 fit 放大到 227% 节点/标签过大：自动 fit 上限 1.45（预览 1.05），手动缩放仍可继续；1366/1920 截图复核。
- 测试偶发 5s/20s/60s 超时：jsdom+AntD 交互耗时，调整为 `maxWorkers:2` 与合理测试超时；未跳过/删除断言。
- 保留的 console 警告：AntD v5 + React 19 兼容性 warning（未引入新依赖）；构建 antd chunk >700 kB（非失败）。

## 7. 截图（真实运行页面，仓库外）

目录（仓库外工作目录下）：`stage-06-screenshots/`（未提交，避免未经授权提交大量截图）

- 两分辨率：`dashboard-1366x768.png`、`dashboard-1920x1080.png`、`library-1366x768.png`、`library-1920x1080.png`、`document-detail-1366x768.png`、`document-detail-1920x1080.png`、`graph-1366x768.png`、`graph-1920x1080.png`、`chat-welcome-1366x768.png`、`chat-welcome-1920x1080.png`、`chat-1366x768.png`、`chat-1920x1080.png`。
- 关键交互：`chat-trace-1366x768.png`、`chat-citation-1366x768.png`、`chat-pdf-demo-1366x768.png`、`chat-stopped-1366x768.png`、`graph-timeline-1366x768.png`、`graph-edge-evidence-1366x768.png`、`graph-related-edge-1366x768.png`、`library-upload-complete-1366x768.png`、`library-delete-blocked-1366x768.png`。
- 真实模式无后端：`real-mode-dashboard-no-backend-1366x768.png`。
- 全部由 Playwright 对实际运行页面捕获；未使用 AI 效果图；不含真实个人资料/真实密钥；Mock PDF 样张为自制英文演示，明确“非引用原文”。

## 8. 已知缺陷、未完成、待队长确认

- **未与真实后端联调**：本阶段未启动 FastAPI；真实 `/api/v1` 业务路由是否全部存在、鉴权、CORS、SSE 流式、真实上传解析/PDF Range 加载、任务真实进度、真实图谱/时间线、错误码一致性均未实测；不得把 Mock 演示当作正式业务完成。
- PDF.js 的实际加载/翻页/缩放已用本地内置演示样张在 Edge 中验证；真实后端文件、权限/410、不同 PDF 兼容性未实测；PDF 高亮不做（仅页级 + 摘要，未伪造坐标）。
- 未做 P1：`/versions`、`/settings`、`/login`、复杂版本对比、独立检索调试分数面板、高级统计、移动端完整适配；仅按设计移入必要 P0 信息。跨学期时间线无独立整页，在 Graph 节点详情抽屉中提供。
- 真实大图谱（接近 300 节点/800 边）性能、真实后端大数据分页（>100 项当前 UI 仅取前 100 或按分页端点）未压测。
- Mock fixture 副本需人工同步；Mock 图谱高亮 ID / 先修证据文案疑似不一致（见 §3 待确认）。
- 依赖方面：AntD 5 React 19 控制台 warning；AntD chunk 807.95 kB 超过 config 的 700 kB 警告阈值；未擅自安装 patch 或改 chunk 配置（除测试并发 `maxWorkers:2` 外未改构建策略）。

## 9. Git 与文件

- 分支 `feature/frontend-workspace`，基线 `1a02b01a54da22e1674bbc824d57f57fd40551b8`。
- **未 `git add`、未 commit、未 push、未创建 PR、未 merge、未强推、未删除分支**；任务结束保留本地成果等待队长审核。
- 修改/新增仅在 `frontend/` 与自己的 `docs/ai-records/`；未改 `backend/`、`docs/contracts/`、`docs/architecture/`、`docs/planning/`、`sample-data/`、`evaluation/`、根公共配置、GitHub Actions。除 `npm ci` 安装 node_modules 外未改依赖；`frontend/package.json`、`frontend/package-lock.json` 无 diff。
- 实际文件：见仓库当前 `git status --short`（修改/删除 19 个已跟踪文件 + 新增前端文件/自己的记录）；主要新增：`frontend/src/{api,components,hooks,layouts,mock,stores,styles,types,utils}`、`frontend/tests/*`（8 个新测试文件）、`frontend/e2e/*`、`frontend/playwright.config.ts`、`frontend/public/mock-preview.pdf`、`frontend/.gitignore`、`docs/ai-records/stage-06-frontend-summary.md`；修改 `frontend/src` 原 4 页面/布局/入口/配置、`frontend/tests/app.test.tsx`、`frontend/tests/setup.ts`、`frontend/vite.config.ts`、`frontend/README.md`、`frontend/.env.example`；删除旧 `HealthCard.tsx`、`healthStore.ts`、`PlaceholderPage.tsx`。
- `git diff --stat`（本次记录文件加入前）：19 files changed, 3368 insertions(+), 830 deletions(-)；未跟踪包括新增源码/测试/17 个 Mock 副本。新增记录文件后以最终 `git status` 为准。

## 10. 给队员 C 的提醒

- 请**保存本次完整 AI 对话**，用于项目 AI 辅助编程交互记录；不要把原始对话中可能含有的密钥、路径隐私或真实个人资料提交到仓库。
- 下次与队长联调前先确认 §3 的契约问题与 Mock 不一致是否已修复；真实失败时继续保留错误态，绝不要打开 Mock 作为“成功”。
- 队长审核通过并明确授权后，才逐个指定文件 `git add`、提交、推送或创建 PR（PR base 指向 `develop`）；当前未执行任何 Git 写入。
