# 学脉通 · 前端

> 学脉通——跨学期个人资料的RAG知识脉络引擎 · React 前端

## 当前状态

**阶段四骨架 + 阶段五未改动**。本目录包含：

| 类别 | 内容 | 状态 |
| --- | --- | --- |
| 工程配置 | Vite 6、TypeScript strict、ESLint 9、Prettier | ✅ |
| 布局 | Ant Design 5 主布局（侧边栏 + 内容区） | ✅ |
| 路由 | 4 个页面 + 404 | ✅ |
| 页面 | 首页（健康状态卡片） | ✅ 有内容 |
| 页面 | 资料库 / 问答 / 知识图谱 | ⚠️ **占位页** |
| API 客户端 | Axios 封装 + 健康检查接口 | ✅ |
| 状态管理 | Zustand | ✅ |
| 测试 | Vitest + Testing Library（13 项） | ✅ |

**尚未实现**：文档上传、检索问答、引用展示、图谱可视化、PDF 定位。

> 本阶段（阶段五）**未修改任何前端文件**。

---

## 环境要求

| 项 | 版本 | 实测 |
| --- | --- | --- |
| Node.js | ≥ 20 | v24.16.0 |
| npm | ≥ 10 | 11.17.0 |

**必须使用 npm**（禁止 pnpm / yarn）。

---

## 安装

```powershell
cd frontend
npm ci          # 严格按 package-lock.json 安装
```

> ⚠️ 首次克隆时用 `npm ci`，不要用 `npm install`。
> `npm ci` 会严格按锁定文件安装，不会改动 `package-lock.json`。

### 关于 `package-lock.json` 的完整性

当前锁定文件中 **504/564 个包缺少 `resolved` 与 `integrity` 字段**。

| 项 | 结论 |
| --- | --- |
| `npm ci` 能否安装 | ✅ 可以（已在干净目录实测） |
| 版本是否确定 | ✅ 504 个包版本与锁定记录 100% 一致 |
| CI 是否通过 | ✅ GitHub Actions `npm ci` 步骤 success |
| 风险 | ⚠️ 缺失 integrity 意味着无法做**内容哈希校验**，供应链完整性校验弱化 |

**阶段五专项调查结论**（2026-12-19）：

- 在干净目录执行 `npm install --package-lock-only` → 结果与现有文件**完全相同**（仍 60/564）
- 删除 lock 后从 `package.json` 全新生成 → **564/564 完整**，但会产生 **6 处版本变化**：
  `react-is`、`@ant-design/colors`、`@ant-design/fast-color`、`glob`、`eslint`、`@testing-library/jest-dom`
- 按"不得无授权升级前端依赖"的要求，**未替换**正式锁定文件
- **需队长决定**是否接受这 6 处版本变化

---

## 开发

```powershell
npm run dev          # http://127.0.0.1:5173
```

开发服务器会把 `/api` 代理到 `http://127.0.0.1:8000`（见 `vite.config.ts`）。

### 常用命令

```powershell
npm run dev          # 开发服务器
npm run build        # 生产构建
npm run preview      # 预览构建产物
npm run lint         # ESLint
npm run typecheck    # TypeScript 类型检查（tsc -b --noEmit）
npm run test:run     # Vitest（单次运行）
npm run test         # Vitest（watch 模式）
npm run format       # Prettier
```

---

## 环境变量

复制 `frontend/.env.example` 为 `frontend/.env`（已被 Git 忽略）。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `/api` | 后端 API 前缀 |
| `VITE_USE_MOCK` | `false` | 是否使用 Mock 数据 |
| `VITE_APP_TITLE` | `学脉通` | 页面标题 |

### ⚠️ 前端绝不能有密钥

所有 `VITE_*` 变量都会**打包进产物**，浏览器可见。

| 禁止 | 原因 |
| --- | --- |
| `VITE_DEEPSEEK_API_KEY` | 会暴露给任何访问者 |
| 前端直连 `api.deepseek.com` | 密钥必然泄露 |
| 在代码中硬编码任何 Key | 同上 |

所有 AI 调用**必须**经过后端。

---

## 目录结构

```
frontend/
├── src/
│   ├── api/            Axios 客户端与接口封装
│   │   ├── client.ts   统一请求客户端（拦截器、错误处理）
│   │   └── system.ts   健康检查接口
│   ├── components/     可复用组件
│   │   └── HealthCard.tsx
│   ├── layouts/        布局
│   │   └── MainLayout.tsx
│   ├── pages/          页面
│   │   ├── DashboardPage.tsx   首页（有内容）
│   │   ├── LibraryPage.tsx     资料库（占位）
│   │   ├── ChatPage.tsx        问答（占位）
│   │   ├── GraphPage.tsx       知识图谱（占位）
│   │   ├── PlaceholderPage.tsx 占位页模板
│   │   └── NotFoundPage.tsx    404
│   ├── stores/         Zustand 状态
│   │   └── healthStore.ts
│   ├── types/          TypeScript 类型
│   │   └── health.ts
│   ├── config.ts       运行时配置
│   ├── App.tsx         路由定义
│   ├── main.tsx        入口
│   └── index.css       全局样式
├── tests/              Vitest 测试
├── public/             静态资源
├── vite.config.ts      Vite 配置（含代理）
├── tsconfig.*.json     TypeScript 配置
└── eslint.config.js    ESLint 配置
```

---

## 编码规范

| 规则 | 说明 |
| --- | --- |
| TypeScript `strict: true` | 含 `noUncheckedIndexedAccess` |
| **禁止** `any` | 用 `unknown` + 类型收窄 |
| 函数组件 + Hooks | 不用 class 组件 |
| Zustand | 禁止 Redux / MobX |
| Ant Design 5 + CSS Modules | **禁止** Tailwind |
| 请求统一走 `src/api/client.ts` | 不直接 `fetch` |
| SSE 用独立 Fetch 客户端 | 不走 Axios |

详见 [开发规范](../docs/architecture/10-development-standards.md)。

---

## 测试

```powershell
npm run test:run
```

当前 **13 项测试通过**，覆盖：

- 路由渲染（4 个页面 + 404）
- 布局结构
- 健康状态卡片渲染
- API 客户端错误处理

**未覆盖**：业务交互、表单、图谱可视化、E2E（Playwright 未配置）。

---

## 已知限制

| 限制 | 说明 |
| --- | --- |
| 3 个页面是占位 | 资料库 / 问答 / 图谱均无实际功能 |
| 未接入真实业务接口 | 仅调用健康检查 |
| 无 SSE 客户端 | 流式问答未实现 |
| 无图谱可视化 | Cytoscape.js 未安装 |
| 无 PDF 预览 | PDF.js 未安装 |
| 锁定文件缺 integrity | 见上文，需队长决定 |

---

## 相关文档

- [项目根 README](../README.md)
- [AGENTS.md](../AGENTS.md) — AI 开发约束
- [前端设计](../docs/architecture/08-frontend-design.md)
- [接口契约](../docs/contracts/openapi.yaml)
- [开发规范](../docs/architecture/10-development-standards.md)
