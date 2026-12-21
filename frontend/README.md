# 学脉通 · 前端（阶段六）

> 学脉通——跨学期个人资料的 RAG 知识脉络引擎 · React 19 + TypeScript + Vite 前端

## 当前状态

阶段六已实现 P0 业务页面与交互，为后续正式后端联调做好准备。

| 能力                                                                | 状态 |
| ------------------------------------------------------------------- | ---- |
| 统一工作台、主导航、Chat 三栏布局、404、错误边界                    | ✅   |
| 首页统计、最近资料、系统状态、知识脉络预览、隐私声明                | ✅   |
| 学期 / 课程 CRUD、筛选、删除确认与失败反馈                          | ✅   |
| 资料列表、筛选、拖拽上传、进度、任务轮询、重试、详情                | ✅   |
| 智能问答、范围选择、Markdown 安全渲染、停止 / 重试                  | ✅   |
| Fetch + ReadableStream SSE 客户端（跨分片、UTF-8、取消、done 校验） | ✅   |
| 智能体公开执行轨迹（不展示隐藏推理）                                | ✅   |
| 引用抽屉、合法性 / 语义未核验提示、页级 PDF.js 预览                 | ✅   |
| Cytoscape.js 图谱（先修有向且需证据 / 相关无向）、节点与边详情      | ✅   |
| 跨学期概念时间线、学期与课程筛选、文字版图谱                        | ✅   |
| Mock 模式与真实 API 模式显式区分，真实失败不回退到 Mock             | ✅   |
| Vitest / Testing Library、Playwright（Edge）                        | ✅   |

**未验证**：与正式后端路由的真实联调、真实文件（PDF/DOCX/MD/TXT）分析与上传任务。
当前仓库的后端业务接口仍未完整实现；Mock 展示成功不代表真实业务已联通。

## 环境与安装

- Node.js ≥ 20（CI 使用 Node 22；本机验证 Node 24.16.0）。
- npm ≥ 10（本机验证 npm 11.13.0；必须使用 npm，不使用 pnpm / yarn）。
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

### Mock 演示模式

在终端临时设置环境变量（或在被 Git 忽略的 `.env.local` 中设置）：

```powershell
$env:VITE_USE_MOCK = 'true'
$env:VITE_MOCK_DELAY = '220'
$env:VITE_MOCK_STREAM_SPEED = '1'
npm run dev
```

- 页面顶部和侧栏会显示“Mock 模拟模式 / Mock 模拟”；所有样例、上传、任务、问答、图谱均为模拟。
- Mock 数据是 `src/mock/data/` 下对 `docs/contracts/mock` 的只读副本（来源：`develop@1a02b01`），
  仅由 `src/mock/` 内存适配器消费，不修改共享 Mock，也不是正式后端契约。
- 真实模式（`VITE_USE_MOCK=false` 或未设置）请求失败时直接展示错误，不回退到 Mock。
- Mock 上传不会真正存储或解析文件；Mock“上传进度”是模拟字节进度；真实模式的上传进度来自浏览器实际字节。
- Mock 任务进度由任务接口模拟返回（仅演示状态机），真实后端进度以 `GET /tasks/{id}` 为准。
- 问答在 Mock 模式回放仓库固定 SSE 剧本；输入范围筛选与回答内容不会真实联动。
- PDF.js 在 Mock 模式下不加载真实引用文件；引用抽屉提供 **独立的内置英文演示样张** 验证翻页/跳转/缩放，明确标注不是引用原文。

### 环境变量（全部是公开客户端配置，禁止放任何 API Key）

| 变量                     | 默认      | 说明                                           |
| ------------------------ | --------- | ---------------------------------------------- |
| `VITE_API_BASE_URL`      | `/api/v1` | 后端 API 前缀，由 Vite 代理到 `127.0.0.1:8000` |
| `VITE_USE_MOCK`          | `false`   | 显式切换 Mock / 真实 API 模式                  |
| `VITE_MOCK_DELAY`        | `220`     | Mock REST 模拟延迟（毫秒）                     |
| `VITE_MOCK_STREAM_SPEED` | `1`       | Mock SSE 回放倍率（仅 Mock）                   |
| `VITE_SHOW_DEBUG_PANEL`  | `false`   | 预留公开开关，阶段六未实现调试分数面板         |

前端不持有 DeepSeek Key，不直连大模型；所有正式问答通过后端 API。

## 路由

| 路径                             | 页面                                     |
| -------------------------------- | ---------------------------------------- |
| `/` → `/dashboard`               | 首页概览                                 |
| `/dashboard`                     | 统计、快捷入口、最近资料、系统状态、隐私 |
| `/library`                       | 学期 / 课程 / 资料三栏管理               |
| `/library/documents/:documentId` | 资料详情（文本块、版本、引用、任务）     |
| `/chat`、`/chat/:sessionId`      | 智能问答新会话 / 历史会话（三栏）        |
| `/graph`                         | 知识脉络（图谱、详情、时间线）           |
| `*`                              | 404                                      |

按设计不创建 P1 的 `/versions`、`/settings`、`/login`。隐私声明与脱敏状态已移入首页和问答首次提示。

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
├── tests/            Vitest + Testing Library（97 项）
├── e2e/              Playwright（5 条真实 Edge 交互，Mock 构建）
├── public/           favicon、内置 PDF.js 演示样张（非课程资料）
└── playwright.config.ts
```

## 测试与截图

```powershell
npm run lint
npm run typecheck
npm run test:run
npm run build
npm run test:e2e      # 使用 Edge；配置会自动构建 dist-mock 并启动仅本机预览
```

- `npm run test:e2e` 的截图默认保存在仓库外的 `../stage-06-screenshots/`（可用 `XUEMAI_SCREENSHOT_DIR` 覆盖），不会自动提交。
- 本阶段真实执行记录、截图清单、未完成事项与待队长确认问题见
  [`docs/ai-records/stage-06-frontend-summary.md`](../docs/ai-records/stage-06-frontend-summary.md)。
- 若需要真实后端：另行启动 `127.0.0.1:8000` 的 FastAPI 服务；本阶段未启动、未联调。
- Ant Design 5 在 React 19 下会在浏览器控制台提示兼容性 warning；没有擅自新增依赖，留待队长决定是否引入官方兼容包或升级。
