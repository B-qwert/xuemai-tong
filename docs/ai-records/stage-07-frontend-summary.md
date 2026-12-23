# 阶段七 · 成员 C · 前端 AI 知识工作空间首轮开发总结

> 日期：2026-12-21（Asia/Shanghai）
> 工作分支：`feature/frontend-ai-workspace`（从已核验 `origin/develop@79ea9e94f45140c7e5f5db912c434f1dee95d1d2` 创建）
> 状态：**首轮前端开发与 Mock 验证完成，等待总协调审核与队长真实 AI 接口交付。**
> 范围：仅修改前端源码、前端测试与自己的阶段七记录；未修改后端、评测、样例资料、共享 OpenAPI、共享 Mock、依赖或锁文件。
> **第二轮补记（2026-12-22）**：已按队长交接契约完成真实接口兼容与收尾，详见本文件 §9。
> §1–§8 保留首轮事实；其中“done.status 可含 fallback_*”“失效但文件 flag 为真仍可归档打开”
> 等首轮假设已被第二轮实际契约取代，第二轮以 §9 与仓库外 `stage-07-frontend-round2-report.md` 为准。

## 1. 基线与约束

- 远端：`origin = https://github.com/B-qwert/xuemai-tong.git`。
- 操作前基线：阶段六正式分支 `feature/frontend-workspace@f8c5138` 保留；工作区仅有未跟踪的
  `stage-06-frontend-git-delivery.md`，本轮完整保留。
- 执行 `git fetch origin` 后，`origin/develop` 为 `79ea9e94f45140c7e5f5db912c434f1dee95d1d2`，
  `origin/main` 为 `c65c01d0392a478cc96d6eda409df53843fd751f`，与任务给定阶段六稳定基线一致。
- 本轮以 `git switch -c feature/frontend-ai-workspace origin/develop` 创建并切换分支；
  HEAD 与 `origin/develop` 均为 `79ea9e9`。
- 环境：Node.js `v24.16.0`、npm `11.13.0`、git `2.54.0.windows.1`；复用已有 `node_modules` 与系统 Edge，
  未执行 `npm ci` 或依赖升级。
- `frontend/package.json` 与 `frontend/package-lock.json` 均未改动（SHA-256 与基线一致）。
- **没有执行** `git add`、`commit`、`push`、PR、merge、rebase、reset、stash、clean、强推或删除分支。
  本总结写出后处于未跟踪状态；没有暂存内容。

## 2. 实际完成内容

### 2.1 问答工作空间（任务 A）

- 保留现有 `ChatPage`、三栏 `ChatLayout`、`chatStore` 与资料管理页面，不新增第二套全局状态。
- 新建会话、历史会话切换、标题重命名/删除、发送、停止、重新生成、刷新恢复与 404 会话状态继续可用。
- 检索范围补充 `doc_types` 多选（课件/笔记/文献/习题/其他）；仍发送现有契约字段
  `semester_ids`、`course_ids`、`doc_types`，不增加未定义参数。
- `streamSeq/sessionLoadSeq/traceSeq` 与 `AbortController` 保留；发送中拒绝重复提交；
  切会话、新建会话、页面卸载均取消或隔离旧流；迟到的旧事件不会覆盖当前消息。
- 流式期间禁用旧消息的“查看执行轨迹”，`loadTrace` 同时兜底拒绝覆盖 live trace。
- `stopStreaming` 与网络错误的 `streamStatus` 区分：主动取消为 `canceled` + `stopped=true`、
  不显示网络错误文案；网络/协议错误为 `error`。
- 停止或流中断时保留已接收正文与**已到达的引用摘要**，未收到 `done` 的消息保持“未完成”，
  不显示完成成功；页面文案继续说明：本地停止只中止客户端接收，不保证后端停止 LLM 或撤销落库。
- 历史会话加载后从最后一条用户消息恢复 `lastQuestion`，使历史失败/降级消息的“重试”可用；
  历史没有保存当次筛选参数，`lastFilters` 仍为空，不虚称恢复筛选。
- 真实模式错误标题区分“后端 AI 接口尚未接入”、模型服务不可用、检索不可用、预算耗尽、请求超时、
  协议错误等；HTTP 404 未接入时明确提示**不会自动回退 Mock**。
- Mock 模式下仅当前标签页使用 `sessionStorage` 恢复模拟会话（`xuemai-mock-chat-runtime-v1`），
  真实对话与完整资料不写浏览器存储；localStorage 仍只保存界面偏好、隐私确认与图谱筛选。

### 2.2 SSE 协议与错误处理（任务 B）

- `api/sse.ts` 改为逐行增量解析：
  - 支持 UTF-8 多字节字符跨字节分片（沿用 `TextDecoder(stream:true)`）；
  - 支持 LF/CRLF/CR、CRLF 在块边界拆开、混合换行、空行分派、多事件同块、多行 `data`、注释/心跳；
  - `finish()` 延续兼容未以空行结尾的已收 `data`，但业务层仍必须看到完整 `done`；
  - 取消/卸载会取消 reader；取消与网络错误返回不同 code。
- `api/chat.ts` 对十类已知事件做运行时字段校验，校验失败为 `SSE_PROTOCOL_ERROR`，不再只靠 TS 断言：
  - 必填 run/session/message/工具/步骤/索引/数值/布尔/枚举/数组等；
  - `citation` 的可选信任字段、`done` 的信任字段与 `error` 两种形状分别防御式收窄；
  - 未知事件忽略以兼容未来扩展；非法 JSON 直接协议错误，页面捕获为失败消息。
- 状态机：
  - 第一个已知事件必须是 `agent_start`；重复 `agent_start` 拒绝；
  - `done` 先暂存，**连接正常结束且其后没有已知业务事件**才交付给 store；
  - 缺失 `done`、`done` 后额外业务事件、重复 `done`、`done.run_id` 与 `agent_start.run_id`
    不一致均拒绝，不把回答交付为完整成功；
  - `error` 可出现在任意位置，同时兼容扁平 `{code,message,recoverable}` 与统一信封
    `{error:{code,message,details,request_id}}`；统一信封缺 `recoverable` 时按不可恢复处理；
  - `error` 后仍可收到 `done`，但 `done` 不能把它“洗成成功”；store 由 `deriveFinalMessageOutcome`
    判定：不可恢复错误→失败，可恢复错误或 `done.degraded`→降级；
  - 空回答不保持 `completed`；`citation_status=mixed/invalid`、`evidence_supported=false` 或非 null
    `degraded_reason` 均降级；`fallback_invalid_citations` / `citation_status=invalid` 时清空被拒绝正文
    与引用列表，不把非法内容继续当证据；
  - 手动重试仍调用同一个 `/chat/stream`；是否幂等/是否新增轮次待后端确认，不在前端声称幂等。

### 2.3 Agent 工具执行展示（任务 C）

- `plan_ready` 只展示公开计划摘要（工具中文名、`args_summary`、步骤）；不展示隐藏思维链、完整提示词、
  系统消息或内部堆栈。`AgentRun.public_plan` 仅为本次浏览器会话从 SSE 汇总，不冒充后端轨迹字段。
- 每个工具步骤继续展示：中文名、状态、执行目的、公开参数摘要、合法结果摘要、耗时、证据数量/错误；
  三个 P0 工具映射为历史知识检索、跨学期脉络追踪、原文证据定位。
- `tool_start` 才进入“执行中”；`tool_result` 才变为完成/失败；没有固定动画伪造执行，也不假设每题都调三个工具。
- 后端未给 `count` 时显示“后端未提供证据数量（不推算）”；`ok=false` 显示失败与错误摘要；
  流已结束但仍为 `running` 的步骤显示“状态未确认（流已结束）”，不改成成功。
- 对公开文本增加截断与敏感模式清理（`sk-*`、Bearer、api_key/password/secret/token/cookie 样式、
  `<think>` 段），只作展示防御，不替代后端脱敏责任。
- AgentRun 加载失败、无步骤、降级状态与 `mock` 模拟标记保留；工具状态只来自真实 SSE 或明确 Mock 事件。

### 2.4 引用卡片与原文定位（任务 D）

- 回答中的 `[n]` 仍只匹配后端 `citation` 事件/消息内 `citations`；缺失显示 `[n?]` 和警告，
  不根据答案文本生成引用。
- 新增 `utils/chatTrust.ts` 统一三件不同的事：
  1. 引用合法性（`is_valid` / `citation_status` / `evidence_supported`）；
  2. 来源文件可访问性（`file_available` 三态：可用/不可用/未提供），不把缺字段误报为不可用；
  3. 语义支持（`semantic_support` 缺失或 `not_checked` 统一显示“语义未核验”；不出现“事实已验证/完全可信”）。
- 右侧 `KnowledgePanel` 在流结束后按 `citation_id` 调 `GET /citations/{id}` 核对详情，逐卡展示
  “引用合法/失效/待核对”“语义未核验”“来源文件可访问/不可用/可用性未提供/详情读取失败”；
  流式中只显示摘要并等待，不假设详情。`citation_status=mixed/invalid` 显示可见警告。
- `MessageList` 对历史/流式消息计算展示状态：即使历史数据把 mixed/invalid/证据失败标成 `completed`，
  页面也按降级显示；缺失 `[n]` 标记给出汇总警告，代码区 `[n]` 不误报；`degraded_reason` 使用中文映射。
- `CitationDrawer`：
  - `is_valid=false` 时明确“引用已失效”，保留后端引用快照与原文件可用性；
  - `file_available=true` 且 `file_url` 存在时，即使引用失效也允许**归档核对**打开原文件；
  - 文件不可用、可用性未提供、`file_url` 缺失分别提示；无可靠预览时不显示 PDF 按钮；
  - PDF 按真实 `page_no` 交给现有本地 worker 的 `PdfViewer`，新窗口外开链接按契约拼 `#page=N`；
  - 无页码时默认第 1 页只用于手动翻阅，文案明确不是后端定位；
  - 非 PDF 仅展示后端章节/段落、文本偏移与摘录，不虚构页码、坐标或高亮；
  - 语义核验文案、`evidence_supported=true` 的限定语与 `citation_status` 警告不再混淆“合法/可访问/已核验”。
- `PdfViewer` 的 403/404/410 错误分类沿用并保留既有测试；本轮未改 PDF.js worker 或真实 Range 联调方式。

### 2.5 跨学期知识追溯时间线（任务 E）

- 新增 `utils/timeline.ts`：先按全部 `start_date` 时间升序；若日期不完整，只在全部名称可解析时
  按规范学年/学期数字排序；否则保持后端顺序且**不标“最早”**。不按名称字符串字典序。
- 抽屉明确“当前查询概念”及完整概念 ID；把“最早出现”限定为当前资料库、当前查询范围内本接口
  返回且可定位的最早证据，不推断范围外。
- 将“后端报告总出现次数”和“当前响应实际列出的可定位证据数”分开显示，不补齐缺失 occurrence，
  不把报告总数当列表条数。
- 不足两个学期时显示“暂无跨学期证据”空状态，同时保留已返回的单学期证据；
  无记录显示“暂无跨学期证据”空状态。
- 明确“出现”不等于“相关/前置依赖”；前置关系需在图谱关系详情里另外看方向及证据。
- 每条证据展示原文、完整 `chunk_id`、后端页码/章节及资料入口；不自动补课程、学期或资料。

### 2.6 Cytoscape 图谱（任务 F）

- 对齐当前 OpenAPI：`GraphRootType` 接入 `overview`，`root_id` 可为 null。
  `graphStore` 默认范围改为全局概览；请求 `GET /graph` 时 `root_type=overview` 且**省略 root_id**，
  不再默认挑第一门课程冒充全局。
- 图谱页新增“查看全局概览”按钮和根类型“全局概览（不指定根节点）”；非 overview 才显示根选择器，
  未知/无效 URL 参数回退全局时给出说明，不随便选第一节点。
- 学期/课程/概念/资料范围仍使用契约的 `root_type + 完整 root_id` 展开；不发送未定义的
  `semester_id` 或 `course_id` 过滤参数。Mock 只覆盖机器学习课程；其他根无对应样例时真实空图谱。
- 新增“搜索当前图谱概念”，仅匹配已加载节点并选中节点详情，不补造未返回概念；
  切换范围后可重新搜索。
- 关系方向：
  - `related_to` 始终无向、不画箭头，概念详情的相关项不再写“由本概念指向”；
  - `prerequisite_of` 只有 `has_evidence=true` 才允许有向；缺证据/未知端点/未知关系类型不渲染，
    文本列表也复用 `relationDirection`，不再另写排除 `appears_in` 的错误规则；
  - `appears_in` 等有向关系按 relation type 保留方向；结构归属仍无向。
- 关系详情增加严格一致性校验：详情的关系 ID、`relation_type`、source、target 必须与当前图谱边
  完整相等，否则显示“详情与当前图谱边不一致”且不当作证据；不做前缀/截断 ID 或反向查找。
- 关系证据展示完整 `chunk_id`；证据内资料链接使用完整 ID 并 URL 编码；
  未知关系类型不再导致整页崩溃。
- 图谱刷新/失败/空状态、裁剪提示、缩放/拖动/适应画布、文字版节点/关系列表、节点详情与时间线
  继续沿用现有 Cytoscape 实现。
- Mock 适配器支持 `root_type=overview`、返回 `meta.root_id=null` 并复用现有 9 节点 8 边样例；
  其他无对应样例的根返回空，不改共享 Mock 数据副本。

### 2.7 信任、降级、隐私与阶段六回归（任务 G/H/I）

- 明确区分：正常回答、无充分资料（`fallback_no_evidence`）、部分引用（`citation_status=mixed`）、
  引用失效（`is_valid=false`）、语义未核验、模型服务不可用、检索失败、用户取消（`canceled`，
  本地操作）、预算耗尽/限流、请求超时、协议错误与后端未接入。错误标题来自错误 code/status，
  不只匹配中文 message。
- 真实模式与 Mock 模式继续显式隔离：
  - `VITE_USE_MOCK=false` 只走真实 Axios/Fetch；网络/HTTP/协议错误直接显示，无任何自动 Mock 回退；
  - Mock 模式顶部、侧栏、轨迹、时间线、图谱、PDF 演示样张均带明确模拟标识/说明；
  - 不调用 DeepSeek API，不写真实 API Key，不改后端鉴权。
- 隐私说明沿用“本地 Embedding + 云端 LLM，检索片段会发送至 DeepSeek API，不是完全本地化”；
  不清空阶段六已有隐私提示，不宣称所有资料永不离开本机。
- 阶段六资料状态逻辑未重写：`docStatusDisplay`、`current_task_status`、chunking+running 与
  chunking+succeeded 区分、只有 `ready` 可检索、任务轮询与真实模式不回退 Mock 全部保留；
  原有相关测试继续通过。
- 1366×768 与 1920×1080 浏览器回归检查了主要页面/问答/图谱无横向溢出；
  长回答可滚动、引用面板可访问、抽屉/时间线固定宽度打开后截图确认。
  仅调整问答范围栏、提示、图谱搜索与抽屉内容密度，未整体重做视觉。

## 3. 比赛文档素材

| 素材主题 | 可写入比赛文档的实际内容 |
| --- | --- |
| AI 工作空间设计 | 左会话/范围、中大回答/公开执行摘要、右证据/引用/知识脉络；复用既有三栏和状态；真实/Mock 显式分离 |
| Agent 过程可视化创新 | 公开计划来自 `plan_ready`，工具状态只来自 `tool_start/tool_result`；展示目的、参数摘要、结果摘要、耗时、证据计数、错误/降级，不展示隐藏推理；未知/未完成状态不补造 |
| 引用可信性 | 引用编号/ID 合法、原文文件可访问、语义支持三件事分开；右侧卡片用详情接口核对；失效快照可核对但不可当当前证据；语义未核验不写“已验证” |
| 跨学期时间线 | 日期/规范学期数字排序；“最早”限定当前资料库与查询范围；报告总数与当前可定位证据数分开；出现≠相关≠有证据先修；空跨学期状态不补齐 |
| 图谱交互 | overview 全局概览不指定 root；非全局根需完整 root_type/root_id；概念搜索；无向相关、证据先修有向；完整 ID 的一致性校验；空图谱与文字列表辅助 |
| 资料溯源 | `[n]` 只由后端引用生成；PDF 用真实 page_no 跳页、不伪造高亮矩形；非 PDF 用章节/段落/quote；文件 403/404/410 有明确错误分类；外部开 PDF 可带 #page=N |
| 用户操作流程 | 进入问答→首次隐私确认→（可选）选范围→发送→看流式状态/轨迹→点引用[n]/右侧卡片→看语义与来源状态→打开原文/PDF 演示→刷新恢复；图谱：全局概览→搜索/选范围→选节点→时间线→选先修边看证据 |
| 前端测试结果 | Vitest 19 文件 181 passed；Mock Playwright 10 passed（阶段六 6 + 阶段七 4）；ESLint/TypeScript/Prettier/生产构建通过；真实 AI E2E 未执行、未计入通过 |
| 已知限制 | 真实 AI 后端/SSE/引用/时间线/图谱尚未交付；仅 Mock/浏览器模拟验证；Mock 固定剧本不等同真实检索/生成；图谱 Mock 只覆盖课程样例、深度不实现完整BFS；无点击“停止”撤销后端生成保证；真实文件权限/404/410未实测 |

> 截图均带 Mock 标识，只能作为前端交互验收证据，不能写成“真实 AI 能力演示”。

## 4. 测试与验收（本轮实际执行）

| 项目 | 命令（frontend 目录） | 实际结果 |
| --- | --- | --- |
| ESLint | `npm.cmd run lint` | 通过，`--max-warnings 0` |
| TypeScript | `npm.cmd run typecheck` | 通过 |
| Prettier | `npm.cmd run format:check` | 通过（`src/**/*.{ts,tsx,css}`） |
| Vitest 完整回归 | `npm.cmd run test:run -- --reporter=dot` | **19 个测试文件，181 passed，0 failed** |
| 生产构建（真实默认） | `npm.cmd run build` | 通过（Vite 6.4.6，3356 modules）；antd chunk 818.40 kB 警告非失败，未升级依赖 |
| Mock Playwright 全量 | `playwright test --project=mock`（`VITE_USE_MOCK=true`，dist-mock+Edge） | **10 passed**：阶段六兼容/回归 6 项 + 新增阶段七 4 项 |
| 真实 E2E | 未执行 | 未启动真实前后端；阶段六历史 9 项仅作历史参考，**本轮不计通过** |
| 真实 AI 联调 | 未执行 | 当前基线真实后端尚无 `/chat/stream`、`/sessions`、`/citations`、`/agent/runs`、`/graph/*` 实现；未调用 DeepSeek、Ollama 或 Docker |

测试中的 `window.getComputedStyle(elt, pseudoElt)` 是 jsdom/Ant Design 既有环境提示，不是页面错误或失败；
Ant Design 5 + React 19 兼容警告沿用阶段六暂缓口径。

新增/强化的测试覆盖包括：

- SSE 跨块 CRLF/LF、多事件/多行 data、UTF-8 字节分片、注释心跳、非法 JSON、十类事件字段不合法、
  未知事件、error 两形状、缺少/重复/尾后 `done`、run_id 不一致、error→done、取消与网络失败、真实模式不回退；
- chatStore 重复提交、取消保留部分回答与已到达引用、切会话旧流隔离、流式中禁止历史轨迹覆盖、
  可恢复/不可恢复 error、空回答、`fallback_invalid_citations` 正文/引用拒绝、历史 `lastQuestion` 恢复；
- Agent 公开计划/工具状态/数量/错误/未知状态、公开文本截断/敏感模式；
- 引用合法性/文件可用性/语义未核验/证据支持区别、缺失 `[n]`、mixed 历史 completed 降级显示、右侧详情核对；
- 时间线日期排序、规范名称排序、不可比较时原顺序且不声称最早、总数与已列证据数分离；
- 图谱 `related_to` 无向、`prerequisite_of` 必须有证据、未知类型/无证据边丢弃、完整关系 ID 严格一致、
  overview 元数据 root_id=null、完整 chunk_id、文字版方向及图谱空/有数据路径。

## 5. 验收截图清单（仓库外独立目录）

目录：`../stage-07-frontend-screenshots/`（相对仓库根），共 **11 张**，未写入仓库、未覆盖阶段六
`../stage-06-screenshots/`（25 张仍保留）。全部是 **Mock 构建 + 系统 Edge** 截图。

| # | 文件 | 视口 / 实际像素 | 内容 |
| --- | --- | --- | --- |
| 1 | stage07-ai-workspace-1366x768.png | 1366×768 | 问答回答、引用范围“笔记”、右侧引用卡片与状态（回答可读，轨迹折叠） |
| 2 | stage07-ai-workspace-1920x1080.png | 1920×1080 | 同会话 1920 宽；展开公开计划/工具轨迹；引用状态 |
| 3 | stage07-citation-trust-1366x768.png | 1366×768 | 引用抽屉：合法、来源可访问、语义未核验、PDF 第 18 页；Mock 演示 PDF 提示 |
| 4 | stage07-mixed-citation-1366x768.png | 1366×768 | mixed 正文警告、安全降级、引用校验警告、失效来源卡 |
| 5 | stage07-invalid-citation-drawer-1366x768.png | 1366×768 | 历史失效引用快照、非法/不可用/未核验、无 PDF 演示按钮 |
| 6 | stage07-no-evidence-degraded-1366x768.png | 1366×768 | 无充分资料降级、0 条检索、公开计划、无引用状态 |
| 7 | stage07-cancelled-stream-1366x768.png | 1366×768 | 用户停止生成、保留部分正文/引用、仅本地取消的边界说明 |
| 8 | stage07-graph-overview-1366x768.png | 1366×1383（1366×768 视口整页） | 全局概览、概念搜索、节点详情、图例；无横向溢出 |
| 9 | stage07-graph-overview-1920x1080.png | 1920×1638（1920×1080 视口整页） | 1920 宽全局概览与节点详情整页 |
| 10 | stage07-graph-timeline-1366x768.png | 1366×768 | 时间线：当前概念、范围最早、报告总数 vs 实际条数、出现≠前置说明 |
| 11 | stage07-graph-edge-evidence-1366x768.png | 1366×1574（1366×768 视口整页） | 有向先修边、完整 chunk_id 与引文、文字版方向 |

## 6. AI 辅助编程记录（人工目标 / AI 方案 / 实际修复 / 验证）

- 使用工具：DeepSeek Harness 编码助手（会话标注 deepseek-v4.1-flash；未伪造额外工具版本）。
- 人工目标（用户输入）：阶段七从 origin/develop 建立新分支，在不重写已验收页面、不改共享契约/后端/
  依赖、不调用真实付费 API 的前提下，完善真实 AI 交互展示、SSE 安全边界、Agent 公开轨迹、引用可信性、
  时间线、图谱与 Mock 验证，并交付报告与截图。
- AI 方案：先只读核验 Git/共享 OpenAPI/Mock/现有源码与测试，列出差距；采用最小侵入方案：
  增强同一条 SSE 解析/解码链与现有 Zustand 状态机；新增纯逻辑 helper；右侧引用卡片复用详情接口；
  图谱对齐 overview 并保持既有 Cytoscape；不引入新依赖或新状态库。
- 人工约束下的拒绝项：没有修改共享 OpenAPI/Mock、后端、package*.json；没有启动/安装
  DeepSeek/Ollama/Docker；没有以 Mock 产物替代真实联调声明；没有自动提交推送。
- 实际修复：
  1. 发现 `decodeChatSseMessage` 只判 JSON 对象，改为逐事件结构校验；
  2. 发现 done 后额外事件被忽略、error 后成功 done 仍可能显示“已完成”，改为缓冲 done 完成条件
     与 `deriveFinalMessageOutcome` 降级/失败映射；
  3. 发现流式中可点旧轨迹覆盖 live trace，加入入口禁用与 store 保护；
  4. 发现停止/失败消息丢失已收到引用，停止/异常路径把已收取的引用摘要保留在失败消息用于核对；
  5. 发现 `is_valid=false` 且 `file_available=true` 被错误禁止打开原文，拆分合法性与文件可用性；
  6. 发现图谱默认选第一课程而非 overview，以及文字版方向与画布不一致，统一契约/转换逻辑并加严格
     relation detail 全 ID 校验；
  7. 发现时间线只信后端顺序，加入日期/规范名称数值排序与不猜“最早”；
  8. 调整旧 E2E 因语义支持文案/PDF 页码文案与 Mock 会话持久恢复导致的过时断言，不削弱既有业务断言。
- 实际测试：见 §4；阶段六状态标签测试仍通过（`frontend/tests/stage06-status-labels.test.ts` 未改逻辑）。
- 遗留问题：真实 AI 后端与契约确认见仓库外 `stage-07-frontend-round1-report.md` 的接口协调表；
  本轮不进入阶段八、不做提交/合并。

## 7. 已知限制与待队长确认（摘要）

- OpenAPI 未给 SSE 每事件机器 schema；`error` 信封 vs 扁平 `recoverable`、`done.status` 是否含
  `fallback_*`、citation summary 信任字段、`invalid_citations` 的元素含义需统一。
- `/graph` 无 semester_id/course_id 过滤或服务端概念搜索参数；前端只按 root_type+root_id 展开，
  概念搜索仅当前已加载图谱；若要全局服务端搜索/筛选，需要新增契约而非伪造参数。
- `timeline.total_occurrences` 与返回 occurrence 数可不同；是否截断/分页、`start_date=null` 的顺序需明确。
- `related_concepts.direction` 共享 Mock 与边方向不一致；前端不用于 `related_to`，先修只信完整边/详情。
- 文档软删/硬删后 `is_valid`、`file_available` 变化、abort 后是否落库与 done.message_id 保证未明。
- Mock 图谱 depth/部分关系未实现真实 BFS，不把 Mock 空/满当作后端质量；真实文件 403/410、
  Range 206 与真实 AI 能力均未联调。

## 8. Git 工作区状态（本文件生成后）

- 分支 `feature/frontend-ai-workspace`，尚未设置新分支上游；HEAD = `origin/develop` = `79ea9e9`；
- 暂存区为空；没有提交或推送；原阶段六分支/历史截图保留；
- 修改仅限 `frontend/src`、`frontend/tests`、`frontend/e2e` 与本阶段 AI 记录；
  新增本文件后未跟踪项包括本文件、6 个新增前端源码/测试/E2E 文件及操作前已有的
  `stage-06-frontend-git-delivery.md`；
- 完整逐项状态、文件清单与接口协调表以仓库外
  `stage-07-frontend-round1-report.md` 的最终核对为准。

## 9. 第二轮真实接口兼容与收尾（2026-12-22）

> 输入：队长提供的 `stage-07-ai-interface-contract.md`（2026-12-22，交接文档；共享文件尚未经 Git 进入本分支）。
> 边界：继续 `feature/frontend-ai-workspace`，HEAD 仍为 `79ea9e9`；不提交、不推送、不改后端/共享 OpenAPI/共享 Mock/依赖；
> 不调用真实 DeepSeek，不安装 Ollama/Docker。未重新设计页面、未新增搜索页面或非核心功能。

### 9.1 本轮契约修复

- `plan_ready` 运行时解码与 TS 类型移除 `confidence` 必需项；本地旧 Mock 的多余 `confidence` 只被忽略/回放剥离，不写入新事件。
- `done.status` 严格收窄为 `succeeded | failed | degraded`；`fallback_*` 不再作为 done 状态，只作为 `degraded_reason` /
  `citation_status` 等实际降级字段。被拒绝正文的清理依据 `citation_status=invalid`，不再依赖 fallback status。
- `error` 按真实契约为扁平 `{code,message,recoverable}`；解码归一化不再带出旧信封扩展字段（旧信封只保留读取容错）。
- `citation` 事件补充保留 `section_path / chunk_id / document_id / version_id`；`relevance=null`、非连续 `citation_index`
  （不重编号）、`page_no/section_path` 可空均通过；`citation_index` 仍只来自后端事件。
- `CitationDetail` 历史快照允许 `document/version/semester/course=null`；缺失时显示引用快照摘要、版本未提供、
  相关度未提供、语义未核验；子块 char offset 只标为“子块内偏移，不是全文偏移或 PDF 高亮坐标”。
- 历史失效引用（`is_valid=false`）只保留快照；新增 `canAccessCitationFile` 同时要求 `is_valid=true`、
  `file_available=true`、`file_url` 存在，误带 URL 也不渲染下载/PDF 入口；可用性文案明确“引用已失效，不提供文件入口”。
- `GraphEdgeData` / `RelationDetail` 兼容 `confidence: null`（不转 0、不转百分比）；`GraphEdgeData` 增加
  `directed / relation_id / evidence?`，`ConceptRelated.confidence` 可为 null。
- 图谱方向优先按真实 `directed`：`related_to` 无向，若 `directed=true` 则跳过并提示；`prerequisite_of` 必须
  `directed=true` 且有 `has_evidence=true` 或非空 evidence，否则跳过/提示，不把它画成无向或 related。
  其他关系类型尊重后端 `directed=false/true`，缺失才回退原类型元数据；文本列表/详情/画布共用同一规则。
- 选中边请求 `/graph/relations/{relation_id}` 时优先使用完整 `relation_id`（旧 Mock 无该字段才回退 edge.id）；
  详情匹配要求 `detail.id === relationLookupId(edge)`，且精确比较 `relation_type/source.id/target.id`，
  若双方带 `directed` 也要求一致；不一致则不展示证据。
- `ConceptTimeline` 类型增加 `earliest_observed`、`scope_note`（可选以兼容旧 Mock）；抽屉优先展示
  “当前资料范围内最早观察”及后端范围说明，兼容 string/对象摘要；缺失时保留原排序/范围说明，不补造。
- 新增 `types/search.ts` 与 `api/search.ts`：覆盖 `query/top_n/范围/use_hybrid/mode/include_history/version_ids/expand_semesters/rrf_k`
  及 `SearchResponse` 的 `results/chunk_id/content/parent_id/context/rrf_score/hit_sources/vector_rank/bm25_rank/
  cosine_similarity/cosine_distance/bm25_score/学期/课程/资料/版本/page/section/doc_type/filters_applied/timing`。
  `bm25_score` 仅 number|null（允许负数），`cosine_similarity` 可 null；未新增搜索 UI，不显示为可信度百分比。
- 会话 `listSessionMessages` 保留 `order=asc|desc,page,page_size` 分页并允许测试显式 real 模式；
  `ChatResponse` 真实顶层 `citations: CitationDetail[]`/快照可空字段有契约 fixture 测试，不依赖旧扁平引用结构。
- 统计：`SystemStats` 数值改为可选/可 null；`DashboardPage` 用 `Promise.allSettled` 解耦 `/system/stats` 与资料/设置/健康，
  统计失败仍显示其余概览并提供“重试统计”；四个主卡与辅助统计（向量记录/今日调用/tokens）用 `formatStatCount`，
  **数字 0 显示 0，null/undefined 显示“暂不可用”**，Mock 内部统计更新也不会把未知值强转成 0。
- 界面文案不再暗示逐 Token 实时生成：流式中改为“正在接收回答分块…”，并提示后端可能在回答确定后才分块发送；
  停止按钮提示仍是“只中止本地接收，不代表后端已停止生成或撤销已保存消息”。
- 多工具：保留按 `step` 独立实例的 trace；新增测试覆盖同一工具多步骤、工具失败、无工具轮次、工具中断、
  error→done、旧请求隔离；不以工具名作 key、不假设固定三工具。

### 9.2 共享 Mock 与 OpenAPI 状态

- 本分支 `docs/contracts/openapi.yaml` 与 `docs/contracts/mock/` 未改动（`git diff --name-only -- docs/contracts` 无输出），
  仍是阶段六/首轮的共享副本；没有根据交接报告重写共享文件。
- 本分支 `docs/contracts/mock/sse-events.json` 与 `frontend/src/mock/data/sse-events.json` SHA-256 相同（旧副本，
  前缀 `3D9C7BA8EE2AA670`）；交接文件说明队长已更新 `sse-events.json`（新场景/新字段，且不再含旧 `analyze_application`
  或 `confidence`），但尚未经 Git 交付到本分支，**目前无法精确同步**。
- `frontend/src/mock/mockSse.ts` 仅在回放时剥离旧样例的废弃 `plan_ready.confidence`，并保留前端附加模拟场景；
  未修改 `src/mock/data/*.json` 或共享 Mock。`graph directed/relation_id/confidence:null/evidence`、
  `ConceptTimeline.earliest_observed/scope_note`、搜索响应等新契约形状使用测试内独立 fixture/API stub 验证，
  等待队长最终共享 Mock 文件交付后再同步并跑同步检查、Playwright。
- `frontend-api-status.md` 的旧方法/verify 描述仍未作为实现依据；真实后端本轮未启动、未联调。

### 9.3 本轮测试（实际执行）

| 检查 | 实际结果 |
| --- | --- |
| Vitest | **22 个文件，199 passed，0 failed** |
| ESLint | 通过（`--max-warnings 0`） |
| TypeScript | 通过（`tsc -b --noEmit`） |
| Prettier | 通过（`src/**/*.{ts,tsx,css}`） |
| 生产构建 | 通过（Vite 6.4.6，3357 modules；仅既有 chunk 体积提示，不升级依赖） |
| Mock Playwright（Edge，dist-mock） | **10 passed**（阶段六 6 + 阶段七 4）；首次全量 `stage06-compat` 删除确认曾一次点击超时，单独运行及随后全量重跑均通过，未改该断言 |
| 真实 E2E / 真实 AI 联调 | **未执行，不计通过**；未启动真实后端、未调用付费 API；阶段六历史真实 9 项仍仅为历史参考 |
| 截图 | `stage-07-frontend-screenshots/` 重新由 Mock Playwright 生成 **11 张**，阶段六历史 25 张保留 |

新增第二轮定向测试文件：`round2-contract.test.ts`（搜索/响应/分页/ChatResponse）、`stage07-stat-compat.test.tsx`
（真实 0 与 unknown、统计失败不拖垮概览）、`stage07-citation-snapshot.test.tsx`（null 快照、禁止失效下载）；
并在 SSE、chatStore、信任/图谱测试中补充非连续引用、plan_ready 无 confidence、done 三态、扁平 error、
多工具/重复工具/无工具/中断、置信度 null、directed、relation_id、时间线 helper 等断言。

### 9.4 本轮 AI 辅助记录补充

- 人工目标：总协调已通过首轮 Mock 验收，要求根据队长真实交接契约修复实际接口兼容问题，不扩大范围、不改共享契约。
- AI 做法：以交接文档逐字段核对现有 types/decoder/store/UI，先用独立 fixture/单测表达新契约，再最小化修正兼容代码；
  保留首轮状态隔离、引用可信性与图谱逻辑。未重建共享 Mock、未跑或宣称真实接口联调。
- 实际发现并修复：`plan_ready.confidence` 误为必需；done 状态被错误放宽到 fallback_*；旧失效引用在 `file_available=true`
  时会暴露下载（按新指令改为一律禁止）；图谱未消费 `directed/relation_id` 且 `confidence` 类型不可空；
  时间线未展示 `earliest_observed/scope_note`；系统统计失败会拖垮整个概览且 null 可能被当 0；搜索 API/类型缺失。
- 复验：见 9.3；残留事项见仓库外 `stage-07-frontend-round2-report.md`（共享 Mock 交付后同步、真实联调前提、风险）。

## 10. 第三轮交付前检查与 Git 交付记录（2026-12-22）

> 依据：第二轮独立开发通过总协调验收；进入阶段七第三轮最终检查与本人功能分支 Git 交付。
> 第三轮没有再新增业务功能、页面、依赖或契约；仅做交付前契约复核、定向稳定性检查、完整自动化测试、记录更新与 Git 交付。

### 10.1 交付前契约复核

- 复核通过，未发现需要修改的明确缺陷，因此第三轮未改业务源码/测试：
  - `plan_ready` 不依赖 `confidence`；`done.status` 仅 `succeeded/failed/degraded`；
    `error` 真实扁平结构 `{code,message,recoverable}`；done 后业务事件/重复 done/缺 done/run_id 不一致有协议错误。
  - 多工具/重复工具按 `step_index` 保留实例；无工具/工具失败/中断均覆盖；旧流与新流序号隔离；
    文案为“正在接收回答分块”而非逐 Token 实时；本地取消不宣称停止后端模型。
  - 引用 `citation_index` 不重编号、`relevance=null`、空 document/version 快照、非法引用禁止下载/PDF、
    合法性/文件可用性/语义未核验独立；char offset 仅子块内偏移。
  - 图谱 `related_to` 无向、`prerequisite_of` 有向且需证据、异常关系不合法渲染；`relation_id/chunk_id`
    完整匹配，不截断/反向；`confidence=null` 不转成 0/百分比；`earliest_observed` 兼容结构但不假定为最终 schema。
  - 搜索类型保留 `mode/include_history/version_ids` 等；`mode` 优先级由后端执行，前端不猜测或覆盖；
    `rrf_k` 默认与合法范围待最终共享契约；未把任何分数写为可信度百分比。
  - 真实 0 与 null/undefined 分开；统计失败不拖垮其他概览；真实模式失败不回退 Mock。
- 共享 OpenAPI/Mock 仍未通过统一集成/本分支交付：未修改 `docs/contracts/`，未修改 `src/mock/data/*.json`，
  未按报告重建共享 Mock；最终契约同步与真实 AI 联调仍等待队长。

### 10.2 偶发删除确认弹窗超时定向稳定性

- 第三轮对 `frontend/e2e/stage06-compat.spec.ts`（包含“删除资料→确认弹窗→取消→再确认删除→回资料列表”）
  以 `playwright test e2e/stage06-compat.spec.ts --project=mock --repeat-each=10 --workers=1` 连续重复。
- 实际结果：**10 passed / 0 failed（约 2.0 分钟）**。每次验证弹窗标题可见、取消后页面保持、第二次删除后
  出现“确认删除”按钮、确认后回到 `/library`，均未复现第二轮的一次点击超时。
- 用例在删除确认附近没有依赖固定等待的业务步骤（唯一固定等待在上传/截图处，非删除按钮前置条件）；
  未发现业务状态未完成的证据。本轮未删除断言、未跳过测试、未延长超时、未用强制点击；
  **偶发问题根因未确认，保留风险观察**。

### 10.3 第三轮最终测试结果

| 项目 | 实际结果 |
| --- | --- |
| ESLint / TypeScript / Prettier | 通过 |
| 完整 Vitest | **22 个文件，199 passed，0 failed** |
| 生产构建 | 通过（Vite 6.4.6，3357 modules，仅既有 chunk 体积警告） |
| 全部 Mock Playwright（dist-mock + Edge，1366×768/1920×1080） | **10 passed / 0 failed**（阶段六 6 + 阶段七 4） |
| 删除确认定向重复 | **10 passed / 0 failed**（`--repeat-each=10`） |
| 真实 E2E / 真实 AI 联调 | **未执行，不计通过**（未启动真实后端/Ollama，未调用真实 DeepSeek） |
| 共享契约同步 | **尚未完成**；`docs/contracts/openapi.yaml` 与共享 Mock 仍待统一集成；本地 Mock JSON 未改 |

### 10.4 Git 交付（已获本轮授权）

- 分支：`feature/frontend-ai-workspace`；提交前 HEAD 为 `79ea9e94f45140c7e5f5db912c434f1dee95d1d2`。
- 仅暂存经审查的前端源码、测试、E2E 与阶段七 AI 总结；**不暂存/不删除**操作前已有的
  `docs/ai-records/stage-06-frontend-git-delivery.md`，不暂存仓库外报告/report、截图、dist、node_modules、临时文件。
- 不修改 `backend/`、`evaluation/`、`sample-data/`、共享 OpenAPI/Mock、`package.json`/`package-lock.json`；
  不合并 PR、不改 main/develop、不进入阶段八。
- 最终提交 SHA、远端 SHA、Draft PR URL 与 CI 状态以仓库外
  `stage-07-frontend-final-delivery-report.md` 的实际核验结果为准；该报告不加入提交。
