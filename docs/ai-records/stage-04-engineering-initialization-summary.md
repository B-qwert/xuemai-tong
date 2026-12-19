# 阶段四：GitHub 与工程初始化 · AI 辅助开发记录

> 记录日期：2026-12-19
> 阶段：阶段四（GitHub 与工程初始化）
> 记录性质：**任务级总结**，不是完整原始对话记录


> **脱敏说明**：本文档中的本机绝对路径（工作目录、Python 安装路径等）
> 已替换为通用占位符（如 `<项目父目录>`、`<Python 安装目录>`），
> **其余实测数据（版本号、测试结果、耗时等）保持原样，未做任何修改**。

---

## 0. 记录性质声明

| 项 | 说明 |
| --- | --- |
| 本文档是什么 | 阶段四任务的**结构化总结**，由 AI 助手在任务结束时整理 |
| 本文档不是什么 | **不是**完整的原始对话记录，**不包含**逐轮交互全文 |
| 原始记录 | 未导出、未提交（已在 `.gitignore` 排除 `docs/ai-records/raw/`） |
| 数据真实性 | 所有命令输出、测试结果均为**实际执行**的真实结果 |
| 未验证内容 | 已明确标注"未验证" |

**为什么不做完整原始记录**：原始对话包含大量中间探索与无关内容，直接提交会稀释信息密度，且可能意外包含敏感片段。本文档保留**可复现的关键信息**。

---

## 1. 任务概述

| 项 | 内容 |
| --- | --- |
| 任务名称 | 阶段四：GitHub 与工程初始化 |
| 任务目标 | 设计收尾、AI 规范统一、工程初始化、前后端骨架、依赖配置、测试框架、协作准备、阶段五验证准备 |
| 执行日期 | 2026-12-19 |
| 执行环境 | Windows，Python 3.12.10，Node v24.16.0，uv 0.14.0 |
| 是否涉及 Git 写入 | ❌ **否**（未执行任何 `git add` / `commit` / `push`） |
| 是否创建密钥 | ❌ **否**（只创建 `.env.example` 占位模板） |

---

## 2. AI 工具说明

| 项 | 内容 |
| --- | --- |
| 工具类型 | AI 编程助手（DeepSeek Harness 桌面客户端） |
| 模型 | deepseek-v4.1-flash |
| 工具版本 | **未能确认具体客户端版本号**（界面未显示，不编造） |
| 使用方式 | 通过桌面客户端的对话界面，逐任务交互 |
| 上下文提供 | 通过 `@` 引用文件 + 直接粘贴文档内容 |
| 会话方式 | 单会话连续执行，中途因上下文长度触发过压缩 |

> **★ 诚实说明**：本记录**不声称**知道客户端的确切版本号。上表中的模型名称为客户端显示值。

---

## 3. 执行环境（实测）

| 项 | 实测值 | 确认命令 |
| --- | --- | --- |
| 工作目录 | `<项目父目录>\xuemai-tong`（已脱敏） | `Get-Location` |
| 操作系统 | Windows（版本未记录具体 build） | — |
| Python | **3.12.10** | `python --version` |
| Python 路径 | `<Python 安装目录>\python.exe`（已脱敏） | `Get-Command python` |
| Node.js | **v24.16.0** | `node --version` |
| npm | **11.17.0** | `npm --version` |
| uv | **0.14.0**（5fa93ac02 2026-12-17） | `uv --version` |
| Git | 已安装，空仓库，分支 `main`，无提交 | `git status` |
| origin | `https://github.com/B-qwert/xuemai-tong.git` | `git remote -v` |
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU，8188 MiB，驱动 616.56 | `nvidia-smi` |
| Ollama | 0.40.22，服务 `http://127.0.0.1:11434` 可访问 | `ollama --version` |
| Embedding 模型 | `qwen3-embedding:0.6b`，639 MB，Q8_0 | `ollama list` |
| Docker CLI | 29.7.2 | `docker --version` |
| Docker daemon | ❌ 未运行 | 连接失败 |
| 磁盘可用（D） | 329.2 GB | — |

---

## 4. 队长决策（本阶段确认）

| # | 决策 | 影响 |
| --- | --- | --- |
| 1 | **PDF 库改用 pypdf**（弃 PyMuPDF） | 规避 AGPL；解析质量下降须如实说明 |
| 2 | **暂不创建 LICENSE** | 开源许可证未定；公开仓库 ≠ 已授权 |
| 3 | **采用功能裁剪**（225 h → 200 h） | 裁剪 11 项候选，合计 31.5 h |
| 4 | **P0 单用户但必须做 user_id 过滤** | 24 个落点清单，禁止信任客户端 user_id |
| 5 | **Embedding 优先用 Ollama** | 不装 PyTorch；保留 SentenceTransformers 备选 |
| 6 | **Docker 为 P1，但初始化须兼容** | 不创建误导性可运行配置 |
| 7 | **不得用 Mock 冒充实时推理** | 所有未实现功能必须标注 |

---

## 5. 关键命令与真实结果

### 5.1 uv 安装（多次失败后成功）

| 尝试 | 命令 | 结果 |
| --- | --- | --- |
| 1 | `pip install --user uv` | ❌ `ReadTimeoutError`（files.pythonhosted.org） |
| 2 | `python -m pip install --user uv --timeout 120 --retries 3` | ❌ 同样超时（运行约 15 分钟后失败） |
| 3 | `winget install --id astral-sh.uv` | ✅ **成功**，安装 uv 0.14.0 |

**结论**：首次安装时 PyPI 连接失败，改用 winget 成功。后续依赖安装临时改用清华镜像加速。

#### 5.1.1 网络连通性诊断（实测，2026-12-19）

为确认超时是网络问题而非配置问题，对三个源做了连通性探测：

| 目标源 | 探测 URL | 结果 | 响应 |
| --- | --- | --- | --- |
| **PyPI 官方** | `https://pypi.org/simple/` | ❌ **失败** | `从传输流收到意外的 EOF 或 0 个字节` |
| **清华镜像** | `https://pypi.tuna.tsinghua.edu.cn/simple/` | ✅ **成功** | HTTP **200** |
| **阿里云镜像** | `https://mirrors.aliyun.com/pypi/simple/` | ✅ **成功** | HTTP **200** |

**可以确定的事实**：

| 事实 | 依据 |
| --- | --- |
| 那次 `pypi.org` 连接确实失败了 | 报 `EOF`，pip 两次重试均超时 |
| 同一时刻两个国内镜像可用 | 均返回 HTTP 200 |
| 本地网络未断开 | 镜像可达说明外网连通 |
| 不是 DNS 解析失败 | 若 DNS 失败会报"无法解析主机名"，而非 EOF |

**★ 不能确定的事（不得作为结论陈述）**：

| 不得断言 | 原因 |
| --- | --- |
| ~~"原因是跨境链路干扰"~~ | EOF 只证明连接失败，**不能证明根因**。可能是临时抖动、TLS 中断、代理策略、CDN 异常、客户端超时过短等 |
| ~~"官方源不可用"~~ | 约 1 小时后复核，`pypi.org` 返回 200（延迟约 6 s），说明只是**间歇性**问题 |
| ~~"镜像应长期作为默认源"~~ | 镜像可用 ≠ 应固化进仓库；锁定文件应指向官方源 |

**复核结果（同日稍后，重建锁定时）**：

| 源 | 结果 | 延迟 |
| --- | --- | --- |
| `pypi.org` | ✅ HTTP 200 | ~6050 ms |
| `registry.npmjs.org` | ✅ HTTP 200 | ~950 ms |
| 清华镜像 | ✅ HTTP 200 | ~145 ms |
| npmmirror | ✅ HTTP 200 | ~239 ms |

> **结论修正**：这是**间歇性连接问题**，而非"官方源永久不可用"。
> 镜像的价值是**降低延迟**（约快 4~40 倍），不是"唯一可用通路"。

**采取的应对（分两层，必须区分）**：

| 层级 | 做法 | 是否进入仓库 |
| --- | --- | --- |
| **临时加速** | 命令级设置 `UV_DEFAULT_INDEX` / `npm_config_registry` | ❌ 否，仅当前终端 |
| **固化来源** | 锁定文件中的 resolved URL | ✅ 是，**必须是官方源** |

**当时犯的错误（已修复，见 `stage-04-review-fix-summary.md`）**：

生成锁定时使用了镜像源，导致 `uv.lock` 的 1139 个 URL 全部指向清华、
`package-lock.json` 有 564 处指向 npmmirror。这与"不把镜像源写死"的表述矛盾。

**修复方式**：用真实工具重新生成，未手工替换 URL：

| 文件 | 命令 | 结果 |
| --- | --- | --- |
| `uv.lock` | `UV_DEFAULT_INDEX=https://pypi.org/simple uv lock --refresh` | 964 处 `files.pythonhosted.org` + 175 处 `pypi.org` |
| `package-lock.json` | 删除 `node_modules/.package-lock.json` 缓存后 `npm install --package-lock-only --registry=https://registry.npmjs.org/` | npmmirror 归零 |

> **对团队的意义**：队员若遇到安装慢，可**临时**设镜像；但**不得**把镜像提交进锁定文件。
> CI 环境（GitHub Actions）默认能直连官方源，写死镜像会导致 CI 失败。

### 5.2 后端依赖安装

```powershell
# 临时加速（仅当前终端，不写入仓库）
$env:UV_DEFAULT_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
cd backend
uv sync --extra dev
```

**结果**：✅ 成功，Resolved 176 packages，生成 `uv.lock`

> ⚠️ 当时生成的 `uv.lock` 记录了清华镜像 URL（347,589 字节）。
> **阶段四收尾时已用官方源重新生成**（341,722 字节），见 §5.1.1。

**遇到的两个错误**：

| 错误 | 原因 | 修复 |
| --- | --- | --- |
| `OSError: Readme file does not exist: README.md` | `pyproject.toml` 声明了 `readme = "README.md"` 但文件不存在 | 创建 `backend/README.md` |
| `warning: Ignoring unsupported Python request '3.12'` | `.python-version` 文件带 UTF-8 BOM | 用 `UTF8Encoding($false)` 重写，去除 BOM |

### 5.3 后端测试

```powershell
uv run pytest -q
```

**结果**：✅ **28 passed**（`tests/unit/test_app_basics.py` 11 个 + `tests/api/test_health.py` 17 个）

**警告**（非失败）：

```
StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated;
install `httpx2` instead.
```

> 该警告来自 starlette 1.11.1，不影响测试通过。已记录，暂不处理（升级会引入新风险）。

### 5.4 后端代码检查

```powershell
uv run ruff check .
uv run ruff format --check .
```

**首次结果**：❌ 28 errors（全部为 `__init__.py` 的 BOM 与缺失换行）

**修复**：用 Python 脚本批量去除 BOM 并统一内容格式

**修复后**：✅ All checks passed；✅ 31 files already formatted

### 5.5 前端依赖安装

```powershell
$env:npm_config_registry = "https://registry.npmmirror.com"
cd frontend
npm install
```

**结果**：✅ added 497 packages in 2m

**遇到的问题**：

| 问题 | 原因 | 修复 |
| --- | --- | --- |
| Vite 脚手架生成 oxlint 而非 ESLint | create-vite v9 默认变更 | 重写 `package.json`，改用 ESLint |
| vitest 2.1.9 自带 vite 5.4.21，与项目 vite 6.4.6 冲突（类型报错） | 版本不匹配 | 升级 `vitest@^3.2.0` + `@vitest/coverage-v8@^3.2.0` |
| `vite.config.ts` 中 `test` 字段类型报错 | `vite` 的 `defineConfig` 不认识 `test` | 改用 `vitest/config` 的 `defineConfig` |
| 缺少 `@ant-design/icons` | 布局用到图标 | `npm install @ant-design/icons` |

### 5.6 前端测试

```powershell
npx vitest run
```

**首次结果**：❌ 3 failed / 10 passed

**失败原因**：`getByText('资料管理')` 匹配到多个元素（页面标题 + 侧边菜单项）

**修复**：改用 `getByRole('heading', { name: '资料管理' })`

**修复后**：✅ **13 passed**

### 5.7 前端构建

```powershell
npm run build
```

**首次结果**：✅ 成功，但有警告 `Generated an empty chunk: "graph" / "pdf"`

**原因**：`manualChunks` 中配置了 `cytoscape` / `pdfjs-dist`，但占位页尚未引用它们

**修复**：移除这两个手动分块，加 `chunkSizeWarningLimit: 700`

**修复后**：✅ 成功，3214 modules，17.56 s，无警告

产物：

| 文件 | 大小 | gzip |
| --- | --- | --- |
| `index.html` | 0.88 kB | 0.51 kB |
| `index-*.css` | 0.34 kB | 0.27 kB |
| `react-*.js` | 39.42 kB | 14.23 kB |
| `index-*.js` | 302.84 kB | 102.10 kB |
| `antd-*.js` | 571.11 kB | 180.08 kB |

### 5.8 前后端联调验证

**启动后端**：

```powershell
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**启动前端**：

```powershell
npm run dev
```

**验证结果**：

| 检查 | 结果 |
| --- | --- |
| 前端首页 `http://127.0.0.1:5173/` | ✅ 200 |
| 后端健康检查 `http://127.0.0.1:8000/api/v1/health` | ✅ 200，`status: degraded` |
| **前端代理转发** `http://127.0.0.1:5173/api/v1/health` | ✅ 200，正确透传后端响应 |

健康检查真实响应：

```json
{
  "status": "degraded",
  "version": "0.1.0",
  "timestamp": "2026-12-19T07:11:13.028790Z",
  "components": {
    "database": { "status": "ok", "latency_ms": 27, "tables": 0, "initialized": false },
    "vector_store": { "status": "degraded", "latency_ms": null, "count": null },
    "embedding_model": {
      "status": "degraded", "latency_ms": null,
      "device": null, "model": "qwen3-embedding:0.6b",
      "dim": null, "provider": "ollama"
    },
    "llm": { "status": "error", "latency_ms": null, "configured": false, "error": "DEEPSEEK_API_KEY not set" }
  }
}
```

**验证后已停止自己启动的两个进程，端口 8000 与 5173 均已释放。**

### 5.9 契约校验

```powershell
cd backend
uv run python ../scripts/validate_contracts.py
```

**首次结果**：❌ 失败，`PointerToNowhere: '/components/schemas/ComponentStatus' does not exist`

**原因**：直接 `jsonschema.validate(schema=子schema)` 时，`allOf` 中的内部 `$ref` 缺少解析上下文

**修复**：用 `referencing.Registry` 注册完整文档作为解析根，`$ref` 指向 `urn:xuemai:openapi#/components/schemas/...`

**修复后**：

```
[PASS] YAML 语法解析 — openapi.yaml 解析成功
[PASS] OpenAPI 规范校验 — 版本 3.1.0
[PASS] 内部 $ref 可解析 — 内部引用 253 处，外部引用 0 处
[PASS] Mock JSON 语法 — 20 个文件全部可解析
[PASS] Mock 与 Schema 一致性 — 已校验 2 个: ['health.ok', 'health.degraded_no_key']；未纳入自动校验 19 个
[PASS] 后端路由与契约一致性 — 已实现 1 个契约路径: ['/api/v1/health']
[PASS] 无废弃 nullable 关键字 — 0 处

结果: 7 项通过, 0 项失败, 共 7 项
```

**过程中修正的两个问题**：

| 问题 | 修复 |
| --- | --- |
| Mock 文件名是 `health.json`（容器文件），不是 `health-ok.json` | 映射改为 `{"health": {"ok": "HealthResponse", "degraded_no_key": "HealthResponse"}}` |
| 后端路由获取用 `app.routes` 得到延迟对象 `_IncludedRouter`（Starlette 1.11） | 改用 `app.openapi()["paths"]` |

---

## 6. 关键文件修改

### 6.1 新增文件

| 类别 | 文件 |
| --- | --- |
| **根配置** | `.gitignore`、`.gitattributes`、`.editorconfig`、`.env.example`、`.dockerignore` |
| **根文档** | `README.md`、`AGENTS.md`、`CONTRIBUTING.md`（在 `docs/planning/`） |
| **后端工程** | `backend/pyproject.toml`、`backend/.python-version`、`backend/README.md`、`backend/uv.lock`（自动生成） |
| **后端代码** | `app/main.py`、`app/core/config.py`、`app/core/logging.py`、`app/schemas/health.py`、`app/services/health_service.py`、`app/api/v1/health.py`、`app/api/v1/router.py`、各包 `__init__.py`（21 个） |
| **后端测试** | `tests/conftest.py`、`tests/unit/test_app_basics.py`、`tests/api/test_health.py` |
| **前端工程** | `frontend/package.json`、`frontend/package-lock.json`（自动生成）、`frontend/vite.config.ts`、`frontend/tsconfig*.json`、`frontend/eslint.config.js`、`frontend/.prettierrc.json`、`frontend/.prettierignore`、`frontend/.env.example`、`frontend/index.html` |
| **前端代码** | `src/main.tsx`、`src/App.tsx`、`src/config.ts`、`src/vite-env.d.ts`、`src/index.css`、`src/api/client.ts`、`src/api/system.ts`、`src/types/health.ts`、`src/stores/healthStore.ts`、`src/components/HealthCard.tsx`、`src/layouts/MainLayout.tsx`、`src/pages/*.tsx`（6 个）、`public/favicon.svg` |
| **前端测试** | `tests/setup.ts`、`tests/app.test.tsx` |
| **CI** | `.github/workflows/backend-ci.yml`、`.github/workflows/frontend-ci.yml` |
| **脚本** | `scripts/validate_contracts.py` |
| **数据目录** | `sample-data/README.md`、`evaluation/README.md` |
| **比赛文档** | `docs/competition/README.md` + 6 个子目录的 `README.md` |
| **AI 记录** | 本文件 |

### 6.2 修改文件

| 文件 | 修改内容 |
| --- | --- |
| `docs/architecture/04-rag-design.md` | ① §2.7 整节重写（Ollama 优先 + EmbeddingProvider 抽象 + 备选方案）；② §2.8 批量策略改为统一接口；③ **新增 §3.3.4 BM25 负分说明** |
| `docs/architecture/12-technical-risks.md` | ① §6.3 依赖许可证表更新（pypdf/rank-bm25/Ollama）；② **新增 §6.4 项目许可证暂不创建**；③ R-03 增加现状更新与两个子风险 |
| `docs/architecture/06-knowledge-graph-design.md` | ① **新增 §4.2.1.1 P0 合并策略**（只允许规范名 + 明确同义）；② 修正合并流程图（去掉 0.97 自动合并） |
| `docs/architecture/03-database-design.md` | ① 修正"P0 不加 user_id 过滤"的错误表述；② **新增 §16.4.1 P0 必须带 user_id 过滤**；③ **新增 §16.6.1 24 个过滤落点清单**；④ **新增 §16.9 P0 必须做的用户工作** |
| `docs/architecture/02-system-architecture.md` | ① §6.1 整节重写（Ollama 外部服务架构 + 备选实现）；② 修正 `fitz` 异常为 `pypdf.errors` |
| `docs/architecture/09-project-structure.md` | ① 依赖 `pymupdf` → `pypdf`；② 新增依赖表；③ Dockerfile 系统依赖调整 |
| `docs/planning/development-roadmap.md` | ① **修正 13 处错误的星期标注**；② **新增日期校验说明**；③ **新增 §1.1 六份文档排期**；④ **新增 §4.2 功能裁剪清单（11 项，31.5 h）** |
| `docs/README.md` | ① 5 处 PyMuPDF → pypdf；② 更新 Ollama 说明；③ Q-20/Q-30 标记为已关闭 |
| `docs/contracts/openapi.yaml` | ① `bm25_score` 移除 `minimum: 0`；② 补充负分说明 |
| `docs/contracts/mock/search-response.json` | 追加 BM25 负分样例（`bm25_score: -2.31`） |

### 6.3 自动生成（非手写）

| 文件 | 生成方式 | 大小 |
| --- | --- | --- |
| `backend/uv.lock` | `uv sync` | 347,589 字节 |
| `frontend/package-lock.json` | `npm install` | — |
| `frontend/dist/*` | `npm run build` | 已 gitignore |

---

## 7. 遇到的错误与解决（汇总）

| # | 错误 | 根本原因 | 解决 | 耗时 |
| --- | --- | --- | --- | --- |
| 1 | pip 安装 uv 超时（2 次） | **PyPI 官方源连接被中断**（实测：pypi.org 返回 `意外 EOF`，清华/阿里云均 200） | 改用 `winget install astral-sh.uv`；后续依赖走清华镜像 | ~25 min |
| 2 | uv 忽略 `.python-version` | 文件带 UTF-8 BOM | 用 `UTF8Encoding($false)` 重写 | ~5 min |
| 3 | `Readme file does not exist` | 声明了 readme 但文件不存在 | 创建 `backend/README.md` | ~3 min |
| 4 | Ruff 28 errors（BOM + 无换行） | PowerShell `Set-Content -Encoding utf8` 会加 BOM | Python 脚本批量去除 | ~8 min |
| 5 | vitest 与 vite 版本冲突 | vitest 2.x 依赖 vite 5，项目用 vite 6 | 升级 vitest 到 3.x | ~10 min |
| 6 | `test` 字段类型报错 | `vite` 的 defineConfig 不含 test | 改用 `vitest/config` | ~5 min |
| 7 | 前端测试 3 个失败 | `getByText` 匹配多元素 | 改用 `getByRole('heading')` | ~8 min |
| 8 | 构建产生空 chunk | manualChunks 配了未引用的库 | 移除该配置 | ~5 min |
| 9 | 契约校验 `PointerToNowhere` | jsonschema 缺少 `$ref` 解析上下文 | 用 `referencing.Registry` | ~15 min |
| 10 | 后端路由列表为空 | Starlette 1.11 用延迟路由对象 | 改用 `app.openapi()` | ~8 min |
| 11 | 前端脚手架默认用 oxlint | create-vite v9 默认变更，与项目要求的 ESLint 不符 | 重写 `package.json`，改用 ESLint | ~6 min |
| 12 | 缺少 `@ant-design/icons` | 布局用了图标但未在依赖中声明 | `npm install @ant-design/icons` | ~2 min |
| 13 | 文档 397 个相对链接中 4 处失效 | `CONTRIBUTING.md` 实际在 `docs/planning/` 下；锚点大小写/下划线不符 | 修正路径与锚点，复验 0 失效 | ~6 min |

**总耗时中，约 60% 花在环境与依赖问题上**，而非业务代码。这是零基础团队的真实情况，值得记录。

**错误分类统计**：

| 类别 | 数量 | 说明 |
| --- | --- | --- |
| 网络 / 源可达性 | 1 | PyPI 连接中断（唯一的环境性阻塞） |
| 编码 / BOM | 2 | PowerShell 默认 UTF-8 带 BOM 引发两处问题 |
| 依赖版本兼容 | 2 | vitest↔vite、create-vite 默认值 |
| 框架 API 变化 | 2 | Starlette 延迟路由、Vite defineConfig 类型 |
| 库使用细节 | 2 | jsonschema `$ref` 上下文、manualChunks 空 chunk |
| 测试写法 | 1 | 选择器匹配多元素 |
| 文档一致性 | 1 | 链接路径与锚点 |
| 配置声明缺失 | 2 | readme 文件、图标依赖 |

> **规律**：真正"写业务代码"没有出错，**全部 13 个错误都来自工程配置、环境与工具链**。
> 这印证了阶段四做工程初始化的必要性——这些问题若留到功能开发阶段才发现，会严重打乱节奏。

---

## 8. 实际测试结果（真实执行）

| 项 | 命令 | 结果 | 执行时间 |
| --- | --- | --- | --- |
| 后端测试 | `uv run pytest -q` | ✅ **28 passed** | 2026-12-19 |
| 后端 Lint | `uv run ruff check .` | ✅ All checks passed | 同上 |
| 后端格式 | `uv run ruff format --check .` | ✅ 31 files already formatted | 同上 |
| 前端测试 | `npx vitest run` | ✅ **13 passed**（1 file） | 同上 |
| 前端 Lint | `npx eslint . --max-warnings 0` | ✅ 通过（退出码 0） | 同上 |
| 前端类型 | `npx tsc -b --noEmit` | ✅ 通过（无输出） | 同上 |
| 前端构建 | `npm run build` | ✅ 成功（3214 modules，17.56 s） | 同上 |
| 契约校验 | `validate_contracts.py` | ✅ 7 项全通过 | 同上 |
| 后端启动 | `uvicorn app.main:app` | ✅ 成功，健康检查 200 | 同上 |
| 前端启动 | `npm run dev` | ✅ 成功，首页 200 | 同上 |
| 前后端代理 | `GET :5173/api/v1/health` | ✅ 正确透传 | 同上 |

**未执行的测试**：

| 项 | 原因 |
| --- | --- |
| Playwright E2E | 依赖真实功能，阶段五后 |
| 覆盖率统计 | 阶段四未要求，且代码量小意义有限 |
| 性能测试 | 无业务逻辑可测 |
| AI 相关测试 | 阶段五 |
| GitHub Actions | 未推送，无法触发 |

---

## 9. 未完成事项

| # | 事项 | 原因 | 计划 |
| --- | --- | --- | --- |
| 1 | **Git 首次提交** | 需队长审核授权 | 队长审核后 |
| 2 | **推送到 GitHub** | 同上 | 同上 |
| 3 | **分支创建**（develop 等） | 同上 | 同上 |
| 4 | 数据库 18 张表 | 属阶段六功能开发 | 阶段六 |
| 5 | 文档解析器 | 同上 | 阶段六（队员 B） |
| 6 | EmbeddingProvider 实现 | 属阶段五 | 阶段五 |
| 7 | 所有 AI 环境验证 | 属阶段五 | 阶段五 |
| 8 | Docker Compose 配置 | P1，且 daemon 未运行 | P1 |
| 9 | 六份比赛文档正文 | 12-20 起陆续开始 | 见排期 |
| 10 | 样例数据生成 | 阶段五（队员 B） | 阶段五 |
| 11 | 评估数据集与实验 | 阶段七 | 阶段七 |
| 12 | 需求 P0 ↔ 任务 P0 映射表 | 阶段三遗留 | 待补 |

---

## 10. 未验证事项（明确标注）

| # | 未验证项 | 风险 |
| --- | --- | --- |
| 1 | **Ollama `/api/embed` 实际调用** | 完全未测，可能不兼容 |
| 2 | **实际向量维度** | 模型声明 1024，但未实测 |
| 3 | **Ollama 指令前缀支持** | 未知 |
| 4 | **Embedding 性能（延迟/吞吐）** | 完全未测 |
| 5 | **DeepSeek API 连通性与工具调用** | 完全未测 |
| 6 | **ChromaDB 安装与使用** | 未安装 |
| 7 | **LangGraph 可用性** | 未安装 |
| 8 | **PyTorch/CUDA 兼容性** | 未安装 |
| 9 | **Docker 部署** | daemon 未运行，未验证 |
| 10 | **GitHub Actions 是否通过** | 未推送，从未运行 |
| 11 | **pypdf 实际解析效果** | 未用真实 PDF 测试 |
| 12 | **前后端在真实功能下的联调** | 只有健康检查 |

---

## 11. 人工审核事项

> 以下需队长**逐项确认**，AI 不能自行决定。

### 11.1 必须确认（阻塞后续）

| # | 事项 | 说明 |
| --- | --- | --- |
| 1 | **是否授权 Git 首次提交** | 涉及 40+ 文件，需确认内容无误 |
| 2 | **是否创建 develop 分支** | 分支策略需确认 |
| 3 | **是否推送远程** | 公开仓库，需确认无敏感内容 |
| 4 | **pypdf 替换是否最终确认** | 已在文档中定案，需队长签字 |
| 5 | **功能裁剪 11 项是否接受** | 影响交付范围 |
| 6 | **六份文档排期是否可行** | 涉及队员实际时间 |

### 11.2 建议确认

| # | 事项 |
| --- | --- |
| 7 | `AGENTS.md` 内容是否完整、是否有遗漏约束 |
| 8 | `CONTRIBUTING.md` 是否适合零基础队员 |
| 9 | `README.md` 的诚实性表述是否到位 |
| 10 | 健康检查的 `degraded` 状态是否符合预期 |
| 11 | 前端 4 个页面的占位设计是否合适 |
| 12 | CI 配置是否会在首次推送时失败（依赖版本） |

### 11.3 需要队长决策的新问题

| # | 问题 | 背景 |
| --- | --- | --- |
| Q-31 | 是否接受 `degraded` 作为阶段四的默认健康状态？ | 这是诚实反映，但演示时可能被误认为故障 |
| Q-32 | 是否需要为 `degraded` 状态增加前端更醒目的说明？ | 当前已有 Alert，是否足够 |
| Q-33 | 三人实际可用工时是否确认为 90/55/55？ | 阻塞排期可信度 |
| Q-34 | 官方比赛模板是否已获取？ | 影响六份文档格式 |

---

## 12. 经验总结

### 12.1 AI 有效的场景

| 场景 | 说明 |
| --- | --- |
| 生成标准化配置 | `.gitignore`、`tsconfig.json`、`eslint.config.js` 等 |
| 编写样板代码 | FastAPI 路由、Pydantic 模型、React 组件骨架 |
| 设计文档结构化修订 | 按指令重写特定章节 |
| 排查报错 | 根据堆栈定位原因（如 BOM 导致 uv 忽略版本文件） |
| 批量文本处理 | 13 处星期标注的一次性修正 |

### 12.2 AI 容易出错的场景

| 场景 | 说明 |
| --- | --- |
| **依赖版本兼容** | vitest 2.x 与 vite 6 的冲突，AI 首次未预见 |
| **框架新版本 API 变化** | Starlette 1.11 的延迟路由对象，AI 用了旧方法 |
| **库的深层 API** | jsonschema 的 `$ref` 解析上下文，需两次修正 |
| **脚手架默认值** | create-vite v9 默认用 oxlint，与项目要求不符 |
| **跨平台细节** | PowerShell 的 `-Encoding utf8` 会加 BOM |

### 12.3 对后续的启示

| # | 启示 |
| --- | --- |
| 1 | **环境问题占比高**：预留足够时间，不要低估 |
| 2 | **版本必须锁定**：`uv.lock` / `package-lock.json` 是关键 |
| 3 | **网络需备选方案**：PyPI 直连不可靠，镜像源必要 |
| 4 | **AI 生成后必须实跑**：本文档中 10 个错误全部是实跑发现的 |
| 5 | **诚实标注未验证项**：避免后续误以为已验证 |

---

## 13. 相关文档

- [AGENTS.md](../../AGENTS.md) — AI 编程助手入口
- [根 README](../../README.md) — 项目总览与状态
- [阶段五 AI 验证计划](../planning/stage-05-ai-verification-plan.md)
- [开发排期](../planning/development-roadmap.md)
- [技术风险](../architecture/12-technical-risks.md)
- [阶段三修订总结](./stage-03-design-revision-summary.md)（历史记录）

---

> **本记录的真实性声明**
>
> - 所有命令、输出、测试结果均为**实际执行**所得
> - 所有"未验证"项均已明确标注
> - 未编造任何性能数据、覆盖率或用户数
> - AI 工具版本未能确认，已如实说明而非猜测
> - 本文件**不包含**任何真实密钥、真实课程资料或他人隐私
