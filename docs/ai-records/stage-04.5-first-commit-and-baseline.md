# 阶段 4.5：GitHub 首次提交与团队基线建立

> 文档状态：阶段 4.5 完成记录（2026-12-19）
> 性质：**建立正式 Git 版本历史、推送 GitHub、创建 main/develop 双分支**
> 脱敏说明：本文档中的本机绝对路径已替换为通用占位符，其余实测数据保持原样。

---

## 0. 本阶段边界

| 做 | 不做 |
| --- | --- |
| `git add` / `commit` / `push`（队长明确授权） | ❌ 业务功能开发 |
| 创建 `develop` 分支 | ❌ 进入阶段五 |
| 修复文档脱敏与 CI 命令 | ❌ 邀请协作者 |
| 验证首次 GitHub Actions | ❌ 配置 Secrets / 改仓库设置 |

**未执行**：`push --force`、`reset --hard`、`clean`、`rebase`、删除远程分支、修改提交历史。

---

## 1. 提交前环境检查（实测）

| 项 | 实测值 | 是否符合预期 |
| --- | --- | --- |
| 工作目录 | `<项目父目录>\xuemai-tong` | ✅ |
| Git 仓库根 | `<项目父目录>/xuemai-tong`（已脱敏） | ✅ |
| 当前分支 | `main` | ✅ |
| 暂存区 | 空 | ✅ |
| 本地提交历史 | **无提交**（`fatal: does not have any commits yet`） | ✅ |
| origin | `https://github.com/B-qwert/xuemai-tong.git` | ✅ 与指定仓库一致 |
| 远程分支 | **无任何分支**（API `/branches` 返回空数组） | ✅ 空仓库 |
| 远程提交 | API `/commits` 返回 **409**（空仓库特征） | ✅ |
| Git user.name | `B-qwert` | ✅ 已配置 |
| Git user.email | 已配置（值已隐去，非空即可满足提交要求） | ✅ 已配置 |
| 仓库可见性 | 公开（`private: false`） | 符合审核前提 |
| 默认分支 | `main` | ✅ |
| credential.helper | `manager` | ✅ 使用 Windows 凭据管理器 |

**结论**：环境与预期完全一致，可以继续。

### 1.1 网络访问异常与处置

首次 `git ls-remote` 失败三次：

| 尝试 | 结果 |
| --- | --- |
| 1 | `RPC failed; curl 56 Recv failure: Connection was reset` |
| 2 | `Failed to connect to github.com port 443 after 21092 ms` |
| 3 | 同上（21062 ms） |

但同一时刻 HTTPS 探测正常：

| 目标 | 结果 |
| --- | --- |
| `https://github.com/B-qwert/xuemai-tong`（HEAD） | ✅ HTTP 200，1315 ms |
| `https://api.github.com/repos/B-qwert/xuemai-tong` | ✅ HTTP 200 |

**判断**：不是网络断开，而是 git 的 HTTPS 连接**间歇性**失败。
**处置**：未修改任何 git 网络配置（未设代理、未改 http.version），
采用**重试**策略；正式 push 时**第 1 次即成功**。

---

## 2. 安全检查结果

### 2.1 Git 排除规则（`git check-ignore --no-index` 实测）

**A. 六大业务源码目录必须可跟踪**

| 目录 | 结果 |
| --- | --- |
| `backend/app/models/` | ✅ 可跟踪 |
| `backend/app/services/` | ✅ 可跟踪 |
| `backend/app/parsers/` | ✅ 可跟踪 |
| `backend/app/rag/` | ✅ 可跟踪 |
| `backend/app/agent/` | ✅ 可跟踪 |
| `backend/app/knowledge_graph/` | ✅ 可跟踪 |

**B. 必须排除项（21 项全部通过）**

真实 `.env`、`backend/.env`、`.env.local`、`secrets/`、`.venv/`、`node_modules/`、
`backend/data/`（本地数据库）、`backend/data/chroma/`（向量库）、
`backend/storage/documents/`（私人资料）、`backend/storage/models/`（模型权重）、
`models/`（模型权重目录）、`backend/logs/`（日志）、`frontend/dist/`（构建产物）、
`__pycache__/`、`.pytest_cache/`、`docs/ai-records/raw/`（未脱敏记录）、
`sample-data/private/`（真实课程资料）、`*.tsbuildinfo`、`*.key`、`*.pem`、`*.zip`（本地压缩包）

**结果：21/21 已正确排除。**

> 补充发现：`backend/data/.gitkeep`、`backend/logs/.gitkeep`、`backend/storage/documents/.gitkeep`
> 也被排除。这是**正确行为**——运行时目录不应进仓库，其存在由程序启动时创建。

### 2.2 公开仓库隐私审查（★ 本阶段修复重点）

扫描全工程，发现 **4 个文档包含本机绝对路径**：

| 文件 | 问题 | 处理 |
| --- | --- | --- |
| `CONTRIBUTING.md` | 克隆命令含本机绝对路径 | 改为 `<你的工作目录>` 占位符 |
| `docs/ai-records/stage-02-design-summary.md` | 工作目录、项目根目录 2 处 | 改为 `<项目父目录>` + 添加脱敏说明 |
| `docs/ai-records/stage-04-engineering-initialization-summary.md` | 工作目录、Python 路径 2 处 | 改为 `<项目父目录>`、`<Python 安装目录>` + 添加脱敏说明 |
| `docs/planning/stage-05-ai-verification-plan.md` | Python 路径 1 处 | 改为 `<Python 安装目录>` |

**脱敏原则**：

| 原则 | 说明 |
| --- | --- |
| 只改路径，不改数据 | 版本号、测试结果、耗时、包数量等**实测数据一律保持原样** |
| 明确标记 | 两个 AI 记录文档头部添加"脱敏说明"，说明哪些内容被替换、哪些未动 |
| 不改变真实执行结果 | 脱敏只影响"这台机器叫什么"，不影响"做了什么、结果如何" |

**复扫结果**：

| 检查项 | 结果 |
| --- | --- |
| 本机项目父目录路径 | ✅ 0 处 |
| 本机 Python 安装路径 | ✅ 0 处 |
| 用户主目录路径 | ✅ 0 处 |
| 本机用户名 | ✅ 0 处 |
| 邮箱 / 手机号 / 身份证 / 学号 | ✅ 0 处 |

### 2.3 敏感信息扫描（149 个文本文件）

| 检查项 | 结果 |
| --- | --- |
| `sk-` 密钥 | ✅ 0 命中 |
| Bearer Token | ✅ 0 命中 |
| AWS Access Key | ✅ 0 命中 |
| GitHub Token | ✅ 0 命中 |
| 私钥块 | ✅ 0 命中 |
| Google API Key / Slack Token | ✅ 0 命中 |
| 硬编码 password / api_key | ✅ 0 命中 |
| 真实 `.env` 文件 | ✅ 0 个 |

### 2.4 许可证

**未创建 LICENSE**，GitHub API 确认 `license: null`。
文档中**未宣称**项目已采用任何开源许可证。

---

## 3. 新旧锁定文件对比结果（★ 关键发现）

备份位置：`<项目父目录>\_lock_backup_stage04fix\`（项目外）

### 3.1 uv.lock

| 项 | 备份（镜像源版） | 当前（官方源版） | 差异 |
| --- | --- | --- | --- |
| 包数量 | 176 | 176 | **0** |
| lock version | 1 | 1 | 0 |
| revision | 5 | 5 | 0 |
| 仅旧有 / 仅新有 | — | — | **0 / 0** |
| **同名包版本变化** | — | — | **0** ✅ |
| **依赖关系变化** | — | — | **0** ✅ |
| 下载源 | `pypi.tuna.tsinghua.edu.cn` 154 + 无 sdist 22 | `files.pythonhosted.org` 154 + 无 sdist 22 | **仅主机名变化** |

**结论**：**包名、版本、依赖关系完全一致**，唯一变化是下载源主机名。
不是"仅凭包数量一致"，而是逐包比对了 `(name, version)` 元组与 `dependencies` 列表。

### 3.2 package-lock.json（发现异常并已核实）

| 项 | 备份（镜像源版） | 当前（官方源版） |
| --- | --- | --- |
| 包数量 | 565 | 565 |
| lockfileVersion | 3 | 3 |
| **版本变化** | — | **0** ✅ |
| **resolved 覆盖** | 564/565 | **60/565** ⚠️ |
| **integrity 覆盖** | 564/565 | **60/565** ⚠️ |
| 下载源 | `registry.npmmirror.com` 564 | `registry.npmjs.org` 60 |

**★ 发现的异常**：当前 lock 有 **504 个包缺失 `resolved` 与 `integrity`**。

**根因排查**：

| 实验 | 结果 | 结论 |
| --- | --- | --- |
| 在已有 `node_modules` 的目录 `npm install --package-lock-only` | resolved 60/564 | 复现 |
| 清 `node_modules/.package-lock.json` 后重建 | 仍 60/564 | 非该缓存导致 |
| `npm cache clean --force` 后重建 | 仍 60/564 | 非全局缓存导致 |
| **在全新空目录（无 node_modules）生成** | **resolved 564/564，integrity 564/564** | ✅ **根因确认** |

**结论**：这是 **npm 11.17.0 的行为**——当目录中已存在 `node_modules` 时，
`npm install --package-lock-only` 会复用本地已安装包的元数据，
不再写入 `resolved`/`integrity`。**全新目录生成则完整**。

**对可用性的实际验证**（不是推测）：

| 验证项 | 方法 | 结果 |
| --- | --- | --- |
| `npm ci` 能否安装 | 在**干净目录**用当前 lock 执行 | ✅ 退出码 0 |
| 安装结果是否完整 | 检查 7 个关键包 | ✅ react@19.3.1、antd@5.29.3、vite@6.4.6、typescript@5.7.3、vitest@3.2.7、axios@1.22.0、zustand@5.1.0 全部存在 |
| 版本是否确定 | 逐个比对 lock 记录与实际 `package.json` | ✅ **504 个包全部一致，0 处不匹配** |
| GitHub Actions 实测 | Frontend CI 的 `npm ci` 步骤 | ✅ **success** |

**处置决定**：

> **未重新生成锁定文件。**
>
> 理由：
> 1. 任务明确要求"**不擅自重新生成锁定文件**"；
> 2. 重新生成会导致 **6 个包版本升级**（见下），属于范围外变更；
> 3. 当前 lock 经实测**可正常安装、版本确定、CI 通过**。
>
> **风险如实记录**：缺失 `integrity` 意味着 npm 无法对 504 个包做**内容哈希校验**，
> 存在供应链完整性校验弱化的风险。**建议阶段五处理**（见 §9 待办）。

**若重新生成会产生的变化**（已在临时目录实测，未应用到项目）：

| 包 | 当前 | 重新生成后 |
| --- | --- | --- |
| `react-is` | 17.0.2 | 19.3.1 |
| `@ant-design/fast-color` | 2.0.6 | 3.0.1 |
| `glob` | 10.4.5 | 10.5.0 |
| `@ant-design/colors` | 7.2.1 | 8.0.1 |
| `eslint` | 9.39.4 | 9.39.5 |
| `@testing-library/jest-dom` | 6.10.0 | 6.9.1 |

这 6 处变化说明"重新生成"并非零风险，故保持现状。

### 3.3 锁定文件可用性验证（实际执行）

| 命令 | 结果 |
| --- | --- |
| `uv sync --locked --extra dev` | ✅ 退出码 0，Resolved 176 packages |
| `npm ci` | ✅ 退出码 0，安装完整 |

---

## 4. CI 命令修正（★ 本阶段修复）

### 4.1 问题

`backend-ci.yml` 原使用 `uv sync --frozen --extra dev`。

| 参数 | 行为 | 问题 |
| --- | --- | --- |
| `--frozen` | 只读取锁文件，**不检查锁文件是否与 `pyproject.toml` 一致** | 若 `pyproject.toml` 加了依赖但忘记 `uv lock`，CI 会**静默通过** |
| `--locked` | **断言锁文件与项目配置保持一致**，不一致则失败 | 更严格，能捕获遗漏 |

### 4.2 修正

```yaml
- name: 按锁定文件安装依赖
  # --locked：断言 uv.lock 与 pyproject.toml 保持一致，不一致则失败
  # 与 --frozen 的区别：--frozen 只读取锁文件、不检查其是否已过期；
  # --locked 会校验锁文件仍与项目配置匹配，更严格，故优先使用。
  run: uv sync --locked --extra dev
```

### 4.3 实际验证

| 验证 | 结果 |
| --- | --- |
| 本地执行 `uv sync --locked --extra dev` | ✅ 退出码 0 |
| GitHub Actions 步骤 5「按锁定文件安装依赖」 | ✅ **success** |

**未通过重新生成锁定文件来掩盖不一致问题。**

---

## 5. 最终回归测试结果（本阶段实际执行）

| # | 检查项 | 命令 | 结果 |
| --- | --- | --- | --- |
| 1 | 后端 pytest | `uv run pytest` | ✅ **63 passed**, 0 failed, 0 skipped（0.588 s） |
| 2 | Ruff lint | `uv run ruff check .` | ✅ All checks passed |
| 3 | Ruff format | `uv run ruff format --check .` | ✅ 34 files already formatted |
| 4 | 前端 ESLint | `npx eslint . --max-warnings 0` | ✅ 退出码 0 |
| 5 | TypeScript | `npx tsc -b --noEmit` | ✅ 退出码 0 |
| 6 | Vitest | `npx vitest run` | ✅ **13 passed**（7.48 s） |
| 7 | 生产构建 | `npm run build` | ✅ 3214 modules，7.48 s |
| 8 | 契约校验 | `validate_contracts.py` | ✅ **7/7 通过** |
| 9 | 文档链接 | 自建脚本 | ✅ **420 个，0 失效** |
| 10 | Git 排除规则 | `git check-ignore --no-index` | ✅ 6/6 源码可跟踪，21/21 敏感排除 |
| 11 | 敏感信息 | 自建脚本 | ✅ 149 文件，0 命中 |

> 说明：上述均为**本阶段实际执行**，非复用历史结果。

### 5.1 安全启动确认

| 项 | 确认 |
| --- | --- |
| 正式启动命令 | `uv run python -m app.launch --reload` ✅ |
| 文档是否夸大 | ✅ 未将 `app.launch` 描述为"无法绕过的身份认证"或"完整安全边界" |
| 文档实际表述 | README §4.3 明确写"**CORS 不是身份认证**"，`app.launch` 只做**监听地址校验** |
| 是否扩大模块范围 | ✅ 未扩大 |

---

## 6. 五次提交详情

| # | Commit | 提交信息 | 文件数 | 行数 |
| --- | --- | --- | --- | --- |
| 1 | **`6184545`** | `chore: initialize repository configuration` | 5 | +557 |
| 2 | **`1abfdd8`** | `docs: add architecture and project planning` | 67 | +28,161 |
| 3 | **`f4bf9ef`** | `feat: initialize FastAPI backend scaffold` | 38 | +4,412 |
| 4 | **`51aa990`** | `feat: initialize React frontend scaffold` | 32 | +8,588 |
| 5 | **`a049628`** | `ci: add workflows and contract validation` | 3 | +516 |

**合计**：145 个文件，约 42,234 行。

### 6.1 提交一：`6184545`

**文件**：`.gitignore` `.gitattributes` `.editorconfig` `.env.example` `.dockerignore`

### 6.2 提交二：`1abfdd8`

**文件（67）**：`AGENTS.md` `CONTRIBUTING.md` `README.md` + `docs/`（49）+ `evaluation/`（4）+ `sample-data/`（5）

含：14 篇设计文档、openapi.yaml + 20 个 Mock、6 篇规划文档、六份比赛文档目录、
4 篇脱敏 AI 记录、样例与评估说明。

### 6.3 提交三：`f4bf9ef`

**文件（38）**：后端全部源码 + 测试 + `pyproject.toml` + `uv.lock`（2755 行）+ `.python-version` + `README.md`

**关键验证**：`backend/app/models/__init__.py`、`services/`、`parsers/`、`rag/`、
`agent/`、`knowledge_graph/`、`launch.py` **全部在列**（确认 gitignore 修复生效）。

### 6.4 提交四：`51aa990`

**文件（32）**：前端全部源码 + 测试 + `package.json` + `package-lock.json`（7192 行）+ 配置文件

### 6.5 提交五：`a049628`

**文件（3）**：`.github/workflows/backend-ci.yml`、`frontend-ci.yml`、`scripts/validate_contracts.py`

---

## 7. 推送与分支结果

### 7.1 main 推送

| 项 | 值 |
| --- | --- |
| 命令 | `git push -u origin main` |
| 尝试次数 | **1 次成功** |
| 本地 HEAD | `a0496283f4801118c7ca47b0bd4c2efb981dc2ef` |
| 远程 HEAD（API） | `a0496283f4801118c7ca47b0bd4c2efb981dc2ef` |
| 远程 HEAD（ls-remote） | `a0496283f4801118c7ca47b0bd4c2efb981dc2ef` |
| **一致性** | ✅ **完全一致** |

**未使用强制推送。**

### 7.2 develop 创建与推送

| 项 | 值 |
| --- | --- |
| 创建命令 | `git switch -c develop` |
| 推送命令 | `git push -u origin develop` |
| 尝试次数 | **1 次成功** |

### 7.3 分支对应关系

| 本地分支 | 远程分支 | 提交哈希 | upstream |
| --- | --- | --- | --- |
| `main` | `origin/main` | `a049628` | ✅ 已配置 |
| `develop` | `origin/develop` | `a049628` | ✅ 已配置 |

**当前工作分支**：`develop` ✅

两分支初始提交哈希**完全一致**（`a049628`），符合预期。

**未创建任何队员功能分支**（按要求留待实际开发时创建）。

---

## 8. GitHub Actions 实际运行状态

### 8.1 触发情况

推送 `main` 后**两个工作流均被触发**：

| 工作流 | 触发分支 | 事件 | 状态 | 结论 | 耗时 |
| --- | --- | --- | --- | --- | --- |
| **Backend CI** | `main` | push | completed | ✅ **success** | 约 25 s |
| **Frontend CI** | `main` | push | completed | ✅ **success** | 约 55 s |

**运行链接**：
- Backend CI：https://github.com/B-qwert/xuemai-tong/actions/runs/50467679511
- Frontend CI：https://github.com/B-qwert/xuemai-tong/actions/runs/50467679493

### 8.2 Backend CI 步骤（全部 success）

| # | 步骤 | 结果 |
| --- | --- | --- |
| 1 | Set up job | ✅ |
| 2 | 检出代码 | ✅ |
| 3 | 安装 uv | ✅ |
| 4 | 安装 Python 3.12 | ✅ |
| 5 | **按锁定文件安装依赖**（`--locked`） | ✅ |
| 6 | **校验锁定文件使用官方源** | ✅ |
| 7 | 代码检查（Ruff lint） | ✅ |
| 8 | 代码格式检查（Ruff format） | ✅ |
| 9 | 运行测试 | ✅ |
| 10 | 校验 OpenAPI 契约 | ✅ |

### 8.3 Frontend CI 步骤（全部 success）

| # | 步骤 | 结果 |
| --- | --- | --- |
| 1 | Set up job | ✅ |
| 2 | 检出代码 | ✅ |
| 3 | 安装 Node.js | ✅ |
| 4 | **按锁定文件安装依赖**（`npm ci`） | ✅ |
| 5 | **校验锁定文件使用官方源** | ✅ |
| 6 | 代码检查（ESLint） | ✅ |
| 7 | 类型检查（tsc） | ✅ |
| 8 | 运行测试 | ✅ |
| 9 | 生产构建 | ✅ |

### 8.4 关于 develop 分支

推送 `develop` 后**未产生新的 CI 运行**（总运行数仍为 2）。

**原因**：两个工作流的 `paths` 过滤器限定为源码/契约变更；
`develop` 与 `main` 指向同一提交，内容无差异，GitHub 未重复触发。

**这不代表 CI 失败**，而是**没有新内容需要验证**。

### 8.5 重要说明

> 上述结论基于 **GitHub API 实际查询**（`/actions/runs`、`/actions/runs/{id}/jobs`），
> **不是**"工作流文件存在"的推断。

---

## 9. 阶段五移交的待办事项（本阶段未实施）

| # | 待办 | 说明 |
| --- | --- | --- |
| T-01 | 依赖分层拆分 | `ai` extra 目前混装 ChromaDB/LangChain/LangGraph/PyTorch，应拆分 |
| T-02 | Ollama 作为默认 Embedding Provider | 已有抽象，需接入真实实现 |
| T-03 | Sentence Transformers 作为备用 | 仅 Ollama 失败时启用 |
| T-04 | 优先验证已有 Ollama 服务 | 环境已有 `qwen3-embedding:0.6b`，**不得重复下载** |
| T-05 | 修正 V-AI-01 的 CUDA 安装流程 | 改为条件触发，禁止无条件安装 PyTorch |
| **T-06** | **修复 package-lock.json 缺失 integrity** | 在**全新空目录**重新生成（可恢复 564/564），需先评估 6 个包的版本升级影响 |

> T-01~T-05 已写入 `docs/planning/stage-05-ai-verification-plan.md` §14。
> **T-06 为本阶段新发现**，建议一并纳入阶段五。

---

## 10. 协作基线说明

| 项 | 状态 |
| --- | --- |
| 协作者邀请 | 队长已发出（本阶段**未重复邀请**，未修改权限） |
| 邀请接受状态 | ⚠️ **无法查询**（API 返回 401，需管理员权限）→ 待队长网页确认 |
| 分支策略 | `main`（稳定）/ `develop`（集成分支）/ `feature/*`（功能分支） |
| 功能分支命名 | 队员 B：`feature/parser-*`；队员 C：`feature/frontend-*`；队长：`feature/leader-*` |
| 日常开发目标 | **禁止直接推 `main`**，一律推功能分支并提 PR |

---

## 11. 遗留问题

| # | 问题 | 影响 | 建议 |
| --- | --- | --- | --- |
| 1 | `package-lock.json` 504 个包缺 `integrity` | 供应链完整性校验弱化 | 阶段五在干净目录重新生成（T-06） |
| 2 | 协作者接受状态无法查询 | 无法确认队员是否已加入 | 队长网页确认 |
| 3 | `develop` 未触发 CI | 首次 develop 无独立验证记录 | 下次 develop 有实质变更时自然触发 |
| 4 | 分支保护规则未配置 | 可被直接推送 | 队长按需在网页配置（本阶段未授权） |
| 5 | 未配置 GitHub Secrets | CI 不使用密钥，暂无需求 | 阶段五如需真实 API 再配置 |

---

## 12. 本次执行统计

| 项 | 数值 |
| --- | --- |
| 提交次数 | 5 |
| 推送次数 | 2（main + develop），各 1 次成功 |
| 跟踪文件 | 145 |
| 代码/文档行数 | 约 42,234 |
| 后端测试 | 63 passed |
| 前端测试 | 13 passed |
| CI 工作流 | 2 个，均 success |
| 脱敏文件 | 4 个 |
| CI 配置修正 | 1 处（`--frozen` → `--locked`） |

---

## 13. 相关文档

- [AGENTS.md](../../AGENTS.md)
- [CONTRIBUTING.md](../../CONTRIBUTING.md)
- [阶段四收尾修复记录](./stage-04-review-fix-summary.md)
- [阶段五 AI 验证计划](../planning/stage-05-ai-verification-plan.md) §14
