# 团队协作规范（CONTRIBUTING）

> 面向**零编程基础队员**的中文协作指南。
> 如果你从没用过 Git，从第 1 节开始按顺序读；有经验的直接跳到需要的章节。
>
> **当前状态**：仓库尚无首次提交，分支尚未创建。本文档描述的流程将在队长验收并授权后启用。

---

## 目录

1. [第一次使用前：环境准备](#1-第一次使用前环境准备)
2. [Git 分支策略](#2-git-分支策略)
3. [日常协作流程（8 步）](#3-日常协作流程8-步)
4. [命令速查（Windows PowerShell）](#4-命令速查windows-powershell)
5. [代码审核规则](#5-代码审核规则)
6. [如何处理代码冲突](#6-如何处理代码冲突)
7. [如何同步队长更新的接口契约](#7-如何同步队长更新的接口契约)
8. [AI 辅助开发规范](#8-ai-辅助开发规范)
9. [常见问题](#9-常见问题)
10. [红线清单](#10-红线清单)

---

## 1. 第一次使用前：环境准备

### 1.1 必装软件

| 软件 | 版本要求 | 检查命令 | 用途 |
| --- | --- | --- | --- |
| Git | 2.40+ | `git --version` | 版本控制 |
| Python | **3.12** | `python --version` | 后端 |
| uv | 0.5+ | `uv --version` | Python 依赖管理 |
| Node.js | 20+ | `node --version` | 前端 |
| npm | 10+ | `npm --version` | 前端依赖管理 |

### 1.2 配置 Git 身份（只需一次）

```powershell
git config --global user.name "你的名字"
git config --global user.email "你的邮箱@example.com"
```

> ⚠️ 邮箱建议用 GitHub 账号绑定的邮箱，否则提交记录不会关联到你的账号。

### 1.3 配置换行符（Windows 必做）

```powershell
git config --global core.autocrlf input
```

> 项目已用 `.gitattributes` 统一换行为 LF，这条配置是双保险。

### 1.4 克隆仓库

```powershell
# 先进入你希望存放项目的目录（示例用通用占位符）
cd <你的工作目录>
git clone https://github.com/B-qwert/xuemai-tong.git
cd xuemai-tong
```

> 如果目录已存在，**不要重复克隆**，直接 `cd` 进去。

### 1.5 安装项目依赖

```powershell
# 后端
cd backend
uv sync
cd ..

# 前端
cd frontend
npm install
cd ..
```

### 1.6 验证环境

```powershell
# 后端测试
cd backend
uv run pytest -q
cd ..

# 前端测试
cd frontend
npm test -- --run
cd ..
```

能跑通就说明环境 OK。

---

## 2. Git 分支策略

### 2.1 分支模型（轻量，不是 Git Flow）

```
main                    ← 稳定交付分支，只接受已审核的合并
 └── develop            ← 团队集成分支，日常合并到这里
      ├── feature/leader-<功能>      队长
      ├── feature/parser-<功能>      队员 B
      ├── feature/frontend-<功能>    队员 C
      └── fix/<问题>                 任何人修 bug
```

### 2.2 各分支说明

| 分支 | 谁能推 | 说明 |
| --- | --- | --- |
| `main` | **没人直接推** | 只通过 PR 从 `develop` 合并；由队长操作 |
| `develop` | **没人直接推** | 只通过 PR 从 feature 分支合并 |
| `feature/leader-*` | 队长 | 后端核心、RAG、智能体、图谱 |
| `feature/parser-*` | 队员 B | 解析器、样例数据、评估集 |
| `feature/frontend-*` | 队员 C | 页面、组件、可视化 |
| `fix/*` | 任何人 | 缺陷修复 |

### 2.3 分支命名示例

```
feature/leader-rag-retrieval
feature/leader-agent-graph
feature/parser-pdf-pypdf
feature/parser-docx
feature/frontend-chat-page
feature/frontend-graph-view
fix/citation-page-offset
fix/upload-timeout
```

> **规则**：全小写，用 `-` 连接，不要中文，不要空格。

### 2.4 不要做的事

- ❌ 不要直接往 `main` 或 `develop` 推代码
- ❌ 不要用 `git push -f`（强制推送会覆盖别人的工作）
- ❌ 不要创建 `dev`、`test`、`release` 等额外分支（保持简单）
- ❌ 不要在一个分支里做多个不相关的任务

---

## 3. 日常协作流程（8 步）

### 第 1 步：切换到 develop 并拉取最新

```powershell
git checkout develop
git pull origin develop
```

> **作用**：确保你从最新的代码开始，减少后面冲突。

### 第 2 步：创建自己的功能分支

```powershell
git checkout -b feature/frontend-chat-page
```

> 分支名按第 2.3 节的规则取。

### 第 3 步：写代码

在**自己负责的目录**里改（见 `AGENTS.md` 第 4 节）。用 AI 辅助时按第 8 节的规范提供上下文。

### 第 4 步：查看自己改了什么

```powershell
# 看哪些文件被改了
git status

# 看具体改了什么内容
git diff

# 只看某个文件
git diff frontend/src/pages/ChatPage.tsx
```

> **重要**：提交前**一定要**看一眼 `git status`，确认没有意外改到别人的文件，也没有 `.env`、`*.db` 这类不该提交的东西。

### 第 5 步：运行测试（必做）

```powershell
# 如果你改的是后端
cd backend
uv run ruff check .
uv run pytest -q
cd ..

# 如果你改的是前端
cd frontend
npm run lint
npm run typecheck
npm test -- --run
cd ..
```

> **测试不通过就不许提交。** 不要"先提交再说"。

### 第 6 步：提交代码

```powershell
# 添加你改的文件（必须一个一个指定，不要用 git add .）
git add frontend/src/pages/ChatPage.tsx
git add frontend/src/components/MessageList.tsx

# 提交
git commit -m "feat(frontend): 实现问答页消息列表"
```

**提交信息格式**：

```
<类型>(<范围>): <简短描述>

类型：feat / fix / docs / test / refactor / chore
范围：backend / frontend / parser / rag / agent / graph / docs / ci
```

**好例子**：
- `feat(parser): 实现 pypdf PDF 解析器`
- `fix(frontend): 修复引用页码偏移一位`
- `docs(planning): 更新任务清单状态`
- `test(rag): 补充 RRF 融合单元测试`

**坏例子**：
- `更新` （太模糊）
- `fix bug` （没说修什么）
- `改了一堆东西` （无法审查）

### 第 7 步：推送自己的分支

```powershell
git push -u origin feature/frontend-chat-page
```

> 第一次推送要加 `-u`，之后直接 `git push` 即可。

### 第 8 步：创建 Pull Request（PR）

1. 打开 https://github.com/B-qwert/xuemai-tong
2. 会看到黄色提示 "Compare & pull request"，点它
3. **base 分支选 `develop`**（不是 main！）
4. 填写 PR 描述（见第 5.2 节模板）
5. 点 "Create pull request"
6. 在群里 @ 队长 请求审核

---

## 4. 命令速查（Windows PowerShell）

### 4.1 查看状态

| 目的 | 命令 |
| --- | --- |
| 当前在哪个分支 | `git branch --show-current` |
| 有哪些分支 | `git branch -a` |
| 工作区状态 | `git status` |
| 改了哪些内容 | `git diff` |
| 已暂存的内容 | `git diff --staged` |
| 最近 5 次提交 | `git log --oneline -5` |
| 远程地址 | `git remote -v` |

### 4.2 切换与同步

| 目的 | 命令 |
| --- | --- |
| 切换到 develop | `git checkout develop` |
| 拉取最新 | `git pull origin develop` |
| 创建并切换到新分支 | `git checkout -b feature/xxx` |
| 切回上一个分支 | `git checkout -` |

### 4.3 提交

| 目的 | 命令 |
| --- | --- |
| 添加单个文件 | `git add path/to/file.py` |
| 添加某目录下所有改动 | `git add frontend/src/` |
| 提交 | `git commit -m "feat(xxx): 说明"` |
| 推送（首次） | `git push -u origin 分支名` |
| 推送（后续） | `git push` |

### 4.4 撤销（小心使用）

| 目的 | 命令 | 风险 |
| --- | --- | --- |
| 撤销**未暂存**的改动 | `git checkout -- 文件名` | ⚠️ 改动会丢失 |
| 取消暂存（保留改动） | `git restore --staged 文件名` | 安全 |
| 修改最后一次提交信息 | `git commit --amend -m "新信息"` | ⚠️ 仅限未推送 |
| 放弃所有本地改动 | `git reset --hard` | 🔴 **危险，会丢失所有未提交工作** |

> **不确定时先问队长**，不要自己 `reset --hard`。

### 4.5 查看某个文件的历史

```powershell
git log --oneline -- frontend/src/pages/ChatPage.tsx
git diff HEAD~1 -- frontend/src/pages/ChatPage.tsx
```

---

## 5. 代码审核规则

### 5.1 谁能合并

| 目标分支 | 谁可以合并 |
| --- | --- |
| `main` | **仅队长** |
| `develop` | 队长，或队长授权的队员 |
| feature → develop | 队长审核后合并 |

### 5.2 什么必须队长审核

| 类型 | 举例 |
| --- | --- |
| **公共接口** | `docs/contracts/openapi.yaml`、`backend/app/schemas/` |
| **数据库结构** | `backend/app/models/` |
| **核心架构** | `backend/app/{rag,agent,knowledge_graph}/` |
| **配置与安全** | `.env.example`、`.gitignore`、`core/config.py` |
| **依赖变更** | `pyproject.toml`、`package.json` |
| **CI 配置** | `.github/workflows/` |

### 5.3 什么可以简化审核

| 类型 | 说明 |
| --- | --- |
| 纯文档修改 | 队员 B 的技术报告、队员 C 的设计报告 |
| 前端样式调整 | 不影响数据结构的 CSS/布局 |
| 测试补充 | 新增测试文件 |
| 样例数据 | `sample-data/` 下的合成样例 |

> 即使简化审核，**仍要提 PR**，不能直接推 `develop`。

### 5.4 PR 描述模板（复制即用）

```markdown
## 任务编号
T-808

## 修改内容
实现智能问答页的 SSE 流式渲染与消息列表组件。

## 修改文件
- `frontend/src/api/sse.ts`（新增）
- `frontend/src/stores/chatStore.ts`（新增）
- `frontend/src/pages/ChatPage.tsx`（修改）

## 测试结果
- [x] `npm run lint` 通过
- [x] `npm run typecheck` 通过
- [x] `npm test -- --run` 通过（12 个用例）
- [ ] 手动验证：需后端接口就绪后补充

## 已知问题
- 暂未处理 SSE 断线重连，标记为 TODO。

## AI 辅助开发说明
- 工具：Claude Code
- 提供了 `AGENTS.md` + `docs/architecture/08-frontend-design.md` §5.5
- AI 生成 sse.ts 的解析逻辑，我调整了跨 chunk 分割的处理

## 截图
（涉及 UI 时必附）
```

### 5.5 审核时限

| 项 | 要求 |
| --- | --- |
| 队长响应 | 24 小时内 |
| 队员修改 | 收到意见后 24 小时内 |
| 长期未审 | 在群里提醒，不要自行合并 |

---

## 6. 如何处理代码冲突

### 6.1 什么时候会冲突

两个人改了**同一个文件的同一行**，Git 不知道听谁的。

### 6.2 冲突的样子

```
<<<<<<< HEAD
你写的代码
=======
别人写的代码
>>>>>>> feature/xxx
```

### 6.3 解决步骤

**第 1 步：先更新 develop**

```powershell
git checkout develop
git pull origin develop
```

**第 2 步：切回你的分支，合并 develop**

```powershell
git checkout feature/frontend-chat-page
git merge develop
```

**第 3 步：Git 会告诉你哪些文件冲突**

```
CONFLICT (content): Merge conflict in frontend/src/pages/ChatPage.tsx
```

**第 4 步：打开冲突文件，手工选择保留哪部分**

- 删掉 `<<<<<<<`、`=======`、`>>>>>>>` 这三行标记
- 保留你想要的代码（可能是你的、别人的、或两者合并）
- **不确定就两个都留**，然后问对方

**第 5 步：标记为已解决并提交**

```powershell
git add frontend/src/pages/ChatPage.tsx
git commit -m "merge: 解决 ChatPage 冲突"
git push
```

### 6.4 避免冲突的好习惯

| 习惯 | 说明 |
| --- | --- |
| 每天开工先 `git pull` | 减少落后量 |
| 小步提交 | 一次改 1~2 个文件，别攒一周 |
| 只改自己目录 | 别动别人的文件 |
| 大改前先沟通 | 在群里说"我要改 xxx 文件" |
| 公共文件由队长改 | 如 `openapi.yaml` |

### 6.5 冲突太复杂怎么办

```powershell
# 放弃这次合并，回到合并前状态
git merge --abort
```

然后**找队长帮你解决**，不要硬扛。

---

## 7. 如何同步队长更新的接口契约

队长改了 `docs/contracts/openapi.yaml` 后，你需要同步到自己的代码。

### 7.1 拉取最新 develop

```powershell
git checkout develop
git pull origin develop
```

### 7.2 查看契约变更

```powershell
# 看最近哪些提交动了契约
git log --oneline -10 -- docs/contracts/openapi.yaml

# 看具体改了什么
git diff HEAD~5 -- docs/contracts/openapi.yaml
```

### 7.3 前端：更新类型定义

| 契约变化 | 你需要改 |
| --- | --- |
| 新增字段 | `frontend/src/types/*.ts` 加字段 |
| 字段改名 | 全局搜索旧名，全部替换 |
| 字段删除 | 删除类型定义与使用处 |
| 新增接口 | `frontend/src/api/*.ts` 加方法 |
| Mock 变化 | 检查 `docs/contracts/mock/` 是否需同步 |

### 7.4 后端：更新 Schema

| 契约变化 | 你需要改 |
| --- | --- |
| 请求/响应字段 | `backend/app/schemas/` |
| 新接口 | `backend/app/api/` |
| 错误码 | `backend/app/core/exceptions.py` |

### 7.5 同步后必须做的事

```powershell
# 确认没漏改
git status

# 跑测试
cd frontend && npm run typecheck && cd ..
cd backend && uv run pytest -q && cd ..
```

> **契约是唯一真相源**。代码与契约不一致时，**以契约为准**。

---

## 8. AI 辅助开发规范

### 8.1 给 AI 提供什么（★ 最重要）

**不要**只发一句"帮我写个解析器"，这会导致返工。

**每次提问必须包含**：

| # | 内容 | 示例 |
| --- | --- | --- |
| 1 | **`AGENTS.md` 全文** | 复制粘贴 |
| 2 | **当前任务编号** | "T-301 PDF 解析器" |
| 3 | **相关设计文档章节** | `04-rag-design.md` §2.3.1 |
| 4 | **API 契约**（如涉及接口） | `openapi.yaml` 相关片段 |
| 5 | **允许修改的目录** | "只能改 `backend/app/parsers/pdf_parser.py`" |
| 6 | **已有代码** | 贴 `base.py` 骨架 |
| 7 | **验收标准** | "返回 ParsedDocument，页码 1 基" |

### 8.2 提问模板（复制即用）

```
【项目】
学脉通——跨学期个人资料的RAG知识脉络引擎
（已附 AGENTS.md 全文，请严格遵守其中的技术栈与安全约束）

【任务】
T-301：实现 pypdf PDF 解析器

【必须先读的文档】
docs/architecture/04-rag-design.md 的 §2.3.1（PDF 解析策略）

【允许修改的文件】
仅 backend/app/parsers/pdf_parser.py
不要修改 base.py、不要新增依赖

【已有代码】
（粘贴 backend/app/parsers/base.py 全文）

【要求】
1. 实现 PDFParser 类，继承 BaseParser
2. 使用 pypdf，不用 PyMuPDF
3. 返回 ParsedDocument，每个段落带 page_no（1 基）
4. 加密 PDF 抛 ParseEncryptedError
5. 无文本层抛 ParseNoTextLayerError
6. 类型注解完整，docstring 说明已知局限

【验收标准】
1. 能解析单栏 PDF，页码正确
2. 加密 PDF 正确报错
3. 扫描件正确识别

【期望输出】
1. 先说明实现思路（5 行内）
2. 再给完整代码
3. 最后给 3 个 pytest 测试用例
```

### 8.3 AI 使用红线

| 编号 | 红线 |
| --- | --- |
| AI-R1 | **禁止**把真实 API Key、真实课程资料、他人隐私粘贴给 AI |
| AI-R2 | **禁止**直接提交未经运行验证的 AI 生成代码 |
| AI-R3 | **禁止**提交自己看不懂的代码（必须能解释每一行） |
| AI-R4 | **禁止**让 AI 改核心算法（RRF、引用校验、状态图）而不经队长评审 |
| AI-R5 | **禁止**用 AI 编造测试结果、性能数据 |
| AI-R6 | **禁止**让 AI 生成 `.env` 真实值 |
| AI-R7 | 引入新依赖必须人工确认（AI 常推荐不必要的依赖） |
| AI-R8 | **禁止**让 AI 擅自修改 `AGENTS.md` 的技术栈或安全约束 |

### 8.4 必须保存交互记录

**每次**用 AI 完成非平凡任务（> 50 行代码或涉及算法），在 `docs/ai-records/` 下记录：

```markdown
## 2026-12-22 T-301 PDF 解析器

- 使用工具：Claude Code（模型 claude-sonnet-4.5）
- 任务：实现 pypdf PDF 解析器
- 输入上下文：
  - AGENTS.md 全文
  - 04-rag-design.md §2.3.1
  - backend/app/parsers/base.py
- 输出：backend/app/parsers/pdf_parser.py（约 120 行）
- 人工修改：
  - AI 用了 page.extract_text() 但没处理空页，我加了判空
  - AI 把页码写成 0 基，我改成 1 基
- 验证方式：
  - `uv run pytest tests/unit/test_parsers.py -v` → 3 passed
  - 手动解析 2 个真实 PDF，页码核对正确
- 遗留问题：
  - 双栏 PDF 段落可能乱序，待后续处理
```

> **队员 B 负责汇总**所有成员的记录到《AI辅助编程交互记录文档》。

### 8.5 AI 生成的代码必须检查

| 检查项 | 常见问题 |
| --- | --- |
| 是否引入未批准依赖 | AI 常"顺手"加 `numpy`、`pandas` |
| 是否有硬编码 | 绝对路径、URL、密钥、魔法数字 |
| 异常处理 | 裸 `except:`、吞异常 |
| 安全漏洞 | SQL 拼接、路径穿越 |
| 文件位置 | 放错目录 |
| 是否有测试 | 核心逻辑必须有 |
| 过度设计 | 不必要的抽象层 |
| 注释准确性 | AI 注释常与逻辑不符 |
| **是否违反 AGENTS.md** | 技术栈、安全红线 |

---

## 9. 常见问题

### Q1：`git pull` 报错 "Your local changes would be overwritten"

**原因**：你有未提交的改动，pull 会覆盖。

**解决**：
```powershell
# 方案 A：先提交
git add 你的文件
git commit -m "wip: 暂存"
git pull origin develop

# 方案 B：临时保存
git stash
git pull origin develop
git stash pop
```

### Q2：`git push` 报错 "rejected - non-fast-forward"

**原因**：远程有你本地没有的提交。

**解决**：
```powershell
git pull origin 你的分支名
# 解决可能的冲突
git push
```

**不要**用 `git push -f`。

### Q3：我提交了不该提交的文件（比如 `.env`）

**立即**：
1. 在群里**马上**告诉队长
2. 队长会吊销相关密钥
3. 队长决定是否清理 Git 历史

**预防**：提交前一定看 `git status`。

### Q4：我不小心删了文件

```powershell
# 如果还没提交
git checkout -- 被删的文件

# 如果已提交删除，想恢复
git log --oneline -- 文件路径
git checkout <commit-hash> -- 文件路径
```

### Q5：我的分支落后 develop 很多

```powershell
git checkout develop
git pull origin develop
git checkout 你的分支
git merge develop
```

### Q6：`uv sync` 很慢或失败

```powershell
# 1. 先探测官方源是否可用
try { (Invoke-WebRequest "https://pypi.org/simple/" -Method Head -TimeoutSec 20 -UseBasicParsing).StatusCode } catch { "FAIL" }

# 2. 若可用，直接重试（延迟高但能成功）
uv sync --extra dev

# 3. 若失败或太慢，临时改用镜像（只对当前终端生效，不要写进任何文件）
$env:UV_DEFAULT_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
uv sync --extra dev
```

> ⚠️ **不要把镜像源写进 `pyproject.toml`、`uv.lock` 或任何配置文件**。
> 锁定文件必须指向官方源，否则 CI 和境外网络的队员会安装失败。
> 详见根目录 README 的 Q9 / Q10。

### Q7：前端 `npm install` 卡住

```powershell
# 1. 先探测官方 registry
try { (Invoke-WebRequest "https://registry.npmjs.org/react" -Method Head -TimeoutSec 20 -UseBasicParsing).StatusCode } catch { "FAIL" }

# 2. 清理缓存重试
npm cache clean --force
npm install

# 3. 若失败或太慢，临时改用镜像（只对当前终端生效）
$env:npm_config_registry = "https://registry.npmmirror.com"
npm install
```

> ⚠️ 同样**不要把镜像写进 `.npmrc` 或 `package-lock.json`**。

### Q8：端口被占用

```powershell
# 查谁占用了 8000
netstat -ano | findstr :8000

# 查进程名
tasklist | findstr <PID>

# 不要随便 kill 未知进程，先问队长
```

### Q9：看不懂报错

1. 把**完整报错**（含堆栈）复制
2. 附上 `AGENTS.md` + 相关代码，问 AI
3. 30 分钟没解决，问队长

**不要**把报错截图发给 AI（文字更易处理）。

### Q10：我改不动了，想放弃

告诉队长。队长有全项目修改权限，可以接手。**不要**自己硬撑到截止日期。

---

## 10. 红线清单

> 违反任一条都会造成严重后果，务必牢记。

### 10.1 Git 红线

| # | 禁止 |
| --- | --- |
| G1 | `git push -f`（强制推送） |
| G2 | 直接推 `main` 或 `develop` |
| G3 | `git add .`（必须指定文件） |
| G4 | `git reset --hard`（除非明确知道后果） |
| G5 | 提交 `.env`、`*.db`、模型权重、真实资料 |
| G6 | 删除他人已提交的文件或测试 |

### 10.2 安全红线

| # | 禁止 |
| --- | --- |
| S1 | 硬编码 API Key |
| S2 | 把 Key 写进前端代码或 `VITE_*` 变量 |
| S3 | 把真实 Key 粘贴给 AI |
| S4 | 提交真实课程资料/他人隐私 |
| S5 | 把服务绑定到 `0.0.0.0` |
| S6 | 宣称"完全本地化""数据不出本机" |

### 10.3 诚信红线

| # | 禁止 |
| --- | --- |
| H1 | 编造测试结果 |
| H2 | 编造实验数据、性能数字、覆盖率 |
| H3 | 把计划功能说成已实现 |
| H4 | 伪造 AI 工具版本或交互记录 |
| H5 | 未跑测试就说"测试通过" |

### 10.4 技术红线

| # | 禁止 |
| --- | --- |
| T1 | 擅自更换核心技术栈（见 `AGENTS.md` §2.1） |
| T2 | 擅自改公共接口（`openapi.yaml`、`schemas/`） |
| T3 | 擅自新增依赖（须队长同意） |
| T4 | 破坏四条核心不变量（见 `AGENTS.md` §8.3） |

---

## 11. 求助渠道

| 情况 | 找谁 | 方式 |
| --- | --- | --- |
| Git 操作不会 | 队长 | 群里问，或屏幕共享 |
| 环境装不上 | 队长 | 提供完整报错 |
| 代码看不懂 | 先问 AI，30 分钟无果找队长 | — |
| 任务做不完 | **尽早**告诉队长 | 不要拖到最后一天 |
| 发现安全问题 | **立即**告诉队长 | 不要在群里公开细节 |
| 文档疑问 | 对应负责人 | 见 `docs/planning/team-division.md` |

---

## 12. 相关文档

- [AGENTS.md](AGENTS.md) — AI 编程助手入口（**必读**）
- [README.md](README.md) — 项目总览
- [任务分工](docs/planning/team-division.md)
- [任务清单](docs/planning/task-backlog.md)
- [开发排期](docs/planning/development-roadmap.md)
- [验收标准](docs/planning/acceptance-criteria.md)
- [开发规范](docs/architecture/10-development-standards.md)

---

> 本文档中的命令**仅为说明**，不代表当前已授权执行 Git 写入操作。
> 首次提交、分支创建与远程推送将在队长验收后统一进行。
