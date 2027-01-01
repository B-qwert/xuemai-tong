# 学脉通 · 前端

> 学脉通——跨学期个人资料的 RAG 知识脉络引擎 · React 19 + TypeScript + Vite 前端

## 当前状态（2026-12-31）

阶段六至阶段八已完成 P0 页面、Mock 模式与真实 API 模式、智能问答工作台、引用与图谱交互，并随阶段九整体验收：

- 阶段九结论：`STAGE_09_ACCEPTED_WITH_NONBLOCKING_OBSERVATIONS`（P0 56/56 PASS；P1 5 PASS / 9 DEFERRED；0 阻断缺陷；OBS-01 ～ OBS-10 保留披露）。
- 前端代码与测试随 `origin/develop`（合并提交 `b96da4c`）交付；Frontend CI 在 PR #19 与合并提交上通过（Node 22 · ESLint · tsc · Vitest · 生产构建）。
- **真实联调状态**：Mock 模式与真实 API 模式在代码路径上严格隔离；Mock Playwright 已实际通过；仓库包含 `real` project 的 E2E 脚本，但阶段九验收**未**将浏览器真实前后端全链路联调计为通过——阶段九的真实模型验证（B1/B2）是**后端 HTTP 端到端**，不是通过前端界面完成。

| 能力 | 状态 |
| --- | --- |
| 统一工作台、主导航、Chat 三栏布局、404、错误边界 | ✅ 已实现 |
| 首页统计、最近资料、系统状态、知识脉络预览、隐私声明 | ✅ 已实现 |
| 学期 / 课程 CRUD、筛选、删除确认与失败反馈 | ✅ 已实现 |
| 资料列表、筛选、拖拽上传、进度、任务轮询、重试、详情 | ✅ 已实现 |
| 智能问答、范围选择、Markdown 安全渲染、停止 / 重试 | ✅ 已实现 |
| Fetch + ReadableStream SSE 客户端（跨分片、UTF-8、取消、done 校验） | ✅ 已实现 |
| 智能体公开执行轨迹（不展示隐藏推理） | ✅ 已实现 |
| 引用抽屉、合法性 / 语义未核验提示、页级 PDF.js 预览 | ✅ 已实现（引用 `semantic_support=not_checked` 会明确提示） |
| Cytoscape.js 图谱（先修有向且需证据 / 相关无向）、节点与边详情 | ✅ 已实现 |
| 跨学期概念时间线、学期与课程筛选、文字版图谱 | ✅ 已实现 |
| Mock 模式与真实 API 模式显式区分，真实失败不回退到 Mock | ✅ 已实现 |
| Vitest / Testing Library、Playwright（Edge） | ✅ 已实现 |
| 版本追踪页、独立设置页、登录 / 注册页 | ❌ P1 延期（未创建） |

---

## 技术栈

| 类别 | 技术 |
| --- | --- |
| 框架 / 语言 | React 19 · TypeScript 5.7（`strict: true`）· Vite 6 |
| UI / 路由 / 状态 | Ant Design 5 · React Router 7 · Zustand 5 · CSS Modules |
| 请求 | Axios（REST，`src/api/client.ts`）· Fetch + ReadableStream（SSE，`src/api/sse.ts`） |
| 可视化 / 文档 | Cytoscape.js · PDF.js（pdfjs-dist）· React Markdown · Lucide React |
| 测试 / 质量 | Vitest · Testing Library · Playwright（Edge）· ESLint · Prettier |

**不引入**：Tailwind CSS、Next.js、Redux / MobX、pnpm / yarn。

---

## 环境与安装

- Node.js ≥ 20（CI 使用 Node 22）。
- npm ≥ 10（必须使用 npm，不使用 pnpm / yarn）。
- 浏览器验证使用系统安装的 Microsoft Edge（Playwright `channel: 'msedge'`，不需要额外下载浏览器）。

```powershell
cd frontend
npm ci                # 严格按 package-lock.json 安装，不改动锁定文件
npm run lint          # ESLint，--max-warnings 0
npm run typecheck     # tsc -b --noEmit
npm run test:run      # Vitest 单次运行（默认进入 Mock，不访问真实后端）
npm run build         # 生产构建（默认真实 API 模式）
npm run dev           # 默认 http://127.0.0.1:5173，代理 /api 到 127.0.0.1:8000
```

### 环境变量（全部是公开客户端配置，禁止放任何 API Key）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `/api/v1` | 后端 API 前缀，由 Vite 代理到 `127.0.0.1:8000` |
| `VITE_USE_MOCK` | `false` | 显式切换 Mock / 真实 API 模式 |
| `VITE_MOCK_DELAY` | `220` | Mock REST 模拟延迟（毫秒） |
| `VITE_MOCK_STREAM_SPEED` | `1` | Mock SSE 回放倍率（仅 Mock） |
| `VITE_SHOW_DEBUG_PANEL` | `false` | 预留公开开关，未实现调试分数面板 |

前端不持有 DeepSeek Key，不直连大模型；所有正式问答通过后端 API。

---

## 路由（与 `src/App.tsx` 一致）

| 路径 | 页面 |
| --- | --- |
| `/` → `/dashboard` | 首页概览 |
| `/dashboard` | 统计、快捷入口、最近资料、系统状态、隐私声明 |
| `/library` | 学期 / 课程 / 资料三栏管理 |
| `/library/documents/:documentId` | 资料详情（文本块、版本、引用、任务） |
| `/chat`、`/chat/:sessionId` | 智能问答新会话 / 历史会话（三栏） |
| `/graph` | 知识脉络（图谱、详情、时间线） |
| `*` | 404 |

按设计不创建 P1 的 `/versions`、`/settings`、`/login`。隐私声明与脱敏状态已移入首页和问答首次提示。

---

## API 调用方式

| 模块 | 说明 |
| --- | --- |
| `src/api/client.ts` | Axios 实例、统一错误处理、Mock / 真实模式显式切换（`VITE_USE_MOCK`） |
| `src/api/sse.ts` | 独立 Fetch + ReadableStream SSE 客户端（跨分片、UTF-8 解码、取消、`done` 校验） |
| `src/api/*.ts` | 按资源封装的 API：semesters、courses、documents、tasks、search、chat、sessions、citations、graph、agent、system、historyVersions |

**Mock 模式与真实 API 模式的区别（必须严格区分）**：

- Mock 模式（`VITE_USE_MOCK=true`）：页面顶部和侧栏显示"Mock 模拟模式 / Mock 模拟"；所有样例、上传、任务、问答、图谱均为模拟；Mock 数据是 `src/mock/data/` 下对 `docs/contracts/mock` 的只读副本，仅由 `src/mock/` 内存适配器消费，不是正式后端契约，也不是真实后端返回结果。
- 真实模式（`VITE_USE_MOCK=false` 或未设置）：只走真实 Axios / Fetch；网络、HTTP 或协议错误直接展示，**不回退到 Mock**。
- Mock 上传不会真正存储或解析文件；Mock 任务进度只演示状态机；问答在 Mock 模式回放固定 SSE 剧本，范围筛选与回答内容不会真实联动；PDF.js 在 Mock 模式下提供独立内置英文演示样张，明确标注不是引用原文。

---

## 目录

```text
frontend/
├── src/
│   ├── api/          Axios REST 客户端、统一错误、Fetch SSE 客户端、各资源 API
│   ├── components/   chat / citations / graph / library / common / layout 组件
│   ├── hooks/        useTaskPolling（2s 轮询，卸载/切换时清理）
│   ├── layouts/      MainLayout、ChatLayout
│   ├── mock/         内存 Mock 数据库、路由适配器、SSE 回放、只读 fixture 副本
│   ├── pages/        Dashboard / Library / DocumentDetail / Chat / Graph / NotFound
│   ├── stores/       appStore、libraryStore、chatStore、graphStore（Zustand）
│   ├── styles/       共享 CSS Modules
│   ├── types/        与 OpenAPI 对齐的前端类型
│   └── utils/        标签、格式化、上传校验、图谱转换、PDF 纯逻辑
├── tests/            Vitest + Testing Library（30 个测试文件）
├── e2e/              Playwright 用例（mock 与 real 两组）
├── public/           favicon、内置 PDF.js 演示样张（非课程资料）
├── playwright.config.ts              # mock / real 两个 project
└── playwright.integration.config.ts  # 真实前后端联调配置
```

---

## 测试与构建

```powershell
npm run lint
npm run typecheck
npm run test:run
npm run build
npm run test:e2e      # 使用 Edge；mock project 自动构建 dist-mock 并启动仅本机预览
```

- `mock` project：使用 `VITE_USE_MOCK=true` 的构建产物，不需要后端；阶段七记录为 Mock Playwright 通过。
- `real` project：需要**外部已启动**的真实前后端（`127.0.0.1:8000` + `127.0.0.1:5173`），阶段九验收未将其计为通过。
- 截图输出到仓库外目录（可用 `XUEMAI_SCREENSHOT_DIR` 覆盖），不会自动提交。
- Ant Design 5 在 React 19 下会在浏览器控制台提示兼容性 warning；未擅自新增依赖。
- 历史执行记录与未完成事项见 [`docs/ai-records/stage-06-frontend-summary.md`](../docs/ai-records/stage-06-frontend-summary.md)、[`stage-07-frontend-summary.md`](../docs/ai-records/stage-07-frontend-summary.md)。

---

## 当前真实联调情况与已知限制

| 项 | 事实 |
| --- | --- |
| 浏览器真实前后端联调 | 未在阶段九验收中计为通过；`real` E2E 脚本存在但需要外部真实前后端，验收证据以 Mock Playwright 与后端 HTTP E2E 为主 |
| 真实模型问答 | 阶段九真实模型验证（B1/B2）通过后端 HTTP 完成，未通过浏览器界面完成真实 DeepSeek 全链路 |
| PDF 原文预览 | Mock 模式使用内置演示样张；真实 PDF Range 206 与真实文件端点未在阶段九验收中作为通过项 |
| 语义支持 | 引用 `semantic_support=not_checked`，前端会提示"语义未核验"，不得表述为语义支持已验证 |
| P1 页面 | `/versions`、`/settings`、`/login` 按设计不创建；P1 9 项维持 DEFERRED |
| 后端未注册路由 | `/auth/*`、`/documents/{id}/diff` 在契约中存在但后端未注册，前端不得依赖 |
| 安全测试 | R16 130 项安全测试全部 `NOT_EXECUTED`；`D25_R16_BLOCKED_PENDING_FIX`，`R16-BLOCK-01` ～ `R16-BLOCK-04` 均未关闭 |
| CI 覆盖范围 | Frontend CI 只运行 ESLint / tsc / Vitest / 生产构建，不运行 Playwright，不连接真实后端 |

---

## 相关文档

- [项目根 README](../README.md)
- [backend/README.md](../backend/README.md)
- [docs/README.md](../docs/README.md)
- [08 前端设计](../docs/architecture/08-frontend-design.md)（历史设计基线）
- [OpenAPI 契约](../docs/contracts/openapi.yaml)
