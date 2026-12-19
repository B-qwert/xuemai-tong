# 阶段四收尾：人工审核问题修复记录

> 文档状态：阶段四收尾（2026-12-19）
> 上游：[阶段四工程初始化总结](./stage-04-engineering-initialization-summary.md)
> 性质：**人工审核结论为"有条件通过"，本文档记录 7 项修复的完整过程**

---

## 0. 本次修复的范围界定

| 做 | 不做 |
| --- | --- |
| 小范围工程修复 | ❌ 重新初始化工程 |
| 修 `.gitignore`、启动入口、文档表述 | ❌ 开发完整业务功能 |
| 补测试与验证计划 | ❌ 进入阶段五 |
| 重建锁定文件（用真实工具） | ❌ 手工替换锁定文件 URL |

**未执行任何 Git 写入操作**（无 `add` / `commit` / `push`）。

---

## 1. 任务一：修复 Git 排除规则

### 1.1 发现的问题（严重）

原 `.gitignore` 第 133 行有一条裸目录规则：

```gitignore
models/
```

**没有前导斜杠的目录名会匹配任意深度**，因此它同时排除了：

- `models/`（模型权重目录，**本意**）
- `backend/app/models/`（**SQLAlchemy ORM 模型，业务源码**）❌

`git check-ignore --no-index` 实测证据：

```
[误排除] backend/app/models/__init__.py  <=  .gitignore:133:models/
[误排除] backend/app/models/document.py  <=  .gitignore:133:models/
```

**后果**：18 张表的 ORM 模型全部无法提交。若首次提交时不修复，
仓库将缺失整个数据层，且 `git status` 不会提示（因为被静默忽略）。

### 1.2 修复方式

将**所有运行时数据目录锚定到具体路径**，只对"业务源码不会使用的扩展名"保留全局规则：

| 原规则 | 新规则 | 理由 |
| --- | --- | --- |
| `models/` | `/models/`、`/backend/storage/models/` | 锚定根级与运行时存储目录 |
| `data/` | `/backend/data/` | 只排除后端运行时数据 |
| `storage/` | `/backend/storage/` | 只排除后端存储 |
| `logs/` | `/backend/logs/` + `*.log` | 目录锚定，扩展名全局 |
| `uploads/` | `/backend/storage/uploads/` | 锚定 |
| `dist/` | `/frontend/dist/` | 锚定前端 |
| `chroma/` | `/backend/data/`（已覆盖） | 向量库在后端数据目录内 |
| `*.pt` `*.bin` `*.safetensors` 等 | **保留全局** | 业务源码不会用这些后缀 |

同时**新增反向保护规则**，明确允许跟踪 15 个业务源码目录：

```gitignore
!backend/app/
!backend/app/models/
!backend/app/services/
!backend/app/parsers/
!backend/app/rag/
!backend/app/agent/
!backend/app/knowledge_graph/
... （共 15 条）
```

### 1.3 实测验证结果

**A. 业务源码必须可跟踪（31 项全部通过）**

| 路径 | 结果 |
| --- | --- |
| `backend/app/models/__init__.py` | ✅ 可跟踪 |
| `backend/app/models/document.py` | ✅ 可跟踪 |
| `backend/app/models/user.py` | ✅ 可跟踪 |
| `backend/app/models/concept.py` | ✅ 可跟踪 |
| `backend/app/services/health_service.py` | ✅ 可跟踪 |
| `backend/app/services/document_service.py` | ✅ 可跟踪 |
| `backend/app/parsers/pdf_parser.py` | ✅ 可跟踪 |
| `backend/app/parsers/base.py` | ✅ 可跟踪 |
| `backend/app/rag/chunking/splitter.py` | ✅ 可跟踪 |
| `backend/app/rag/embedding/base.py` | ✅ 可跟踪 |
| `backend/app/rag/retrieval/rrf.py` | ✅ 可跟踪 |
| `backend/app/rag/citation/binder.py` | ✅ 可跟踪 |
| `backend/app/agent/nodes/planner.py` | ✅ 可跟踪 |
| `backend/app/agent/tools/retrieval_tools.py` | ✅ 可跟踪 |
| `backend/app/knowledge_graph/concept_service.py` | ✅ 可跟踪 |
| `backend/app/api/v1/documents.py` | ✅ 可跟踪 |
| `backend/app/core/config.py` | ✅ 可跟踪 |
| `backend/app/schemas/health.py` | ✅ 可跟踪 |
| `backend/app/llm/deepseek_client.py` | ✅ 可跟踪 |
| `backend/app/utils/paths.py` | ✅ 可跟踪 |
| `backend/app/main.py` | ✅ 可跟踪 |
| `backend/app/launch.py`（本次新增） | ✅ 可跟踪 |
| `backend/tests/unit/test_launch_security.py`（新增） | ✅ 可跟踪 |
| `backend/tests/api/test_health.py` | ✅ 可跟踪 |
| `frontend/src/api/client.ts` | ✅ 可跟踪 |
| `frontend/tests/app.test.tsx` | ✅ 可跟踪 |
| `docs/planning/requirement-task-mapping.md`（新增） | ✅ 可跟踪 |
| `CONTRIBUTING.md`（根目录） | ✅ 可跟踪 |
| `AGENTS.md` | ✅ 可跟踪 |
| `README.md` | ✅ 可跟踪 |
| `.gitignore` | ✅ 可跟踪 |

**结果：31/31 可跟踪**

**B. 敏感/运行时路径必须排除（14 项全部通过）**

| 路径 | 命中规则 | 结果 |
| --- | --- | --- |
| `.env` | `.env` | ✅ 已排除 |
| `backend/.env` | `.env` | ✅ 已排除 |
| `backend/.venv/Lib/x.py` | `.venv/` | ✅ 已排除 |
| `frontend/node_modules/a.js` | `node_modules/` | ✅ 已排除 |
| `backend/data/xuemai.db` | `/backend/data/` | ✅ 已排除 |
| `backend/storage/documents/a.pdf` | `/backend/storage/` | ✅ 已排除 |
| `backend/storage/models/m.bin` | `/backend/storage/` | ✅ 已排除 |
| `backend/logs/app.log` | `/backend/logs/` | ✅ 已排除 |
| `frontend/dist/index.html` | `/frontend/dist/` | ✅ 已排除 |
| `backend/__pycache__/x.pyc` | `__pycache__/` | ✅ 已排除 |
| `docs/ai-records/raw/x.txt` | `/docs/ai-records/raw/` | ✅ 已排除 |
| `sample-data/private/x.pdf` | `/sample-data/private/` | ✅ 已排除 |
| `models/x.safetensors` | `/models/` | ✅ 已排除 |
| `frontend/tsconfig.app.tsbuildinfo` | `*.tsbuildinfo` | ✅ 已排除 |

**结果：14/14 已排除**

---

## 2. 任务二：完善镜像源说明

### 2.1 发现的问题

人工审核指出：**锁定文件包含镜像源地址**，与"不把镜像源写死"的表述矛盾。

实测确认：

| 文件 | 修复前 | 镜像源 URL 数 |
| --- | --- | --- |
| `backend/uv.lock` | 全部指向清华 | **1139 处** `pypi.tuna.tsinghua.edu.cn` |
| `frontend/package-lock.json` | 大部分指向 npmmirror | **564 处** `registry.npmmirror.com` |

**这是真实矛盾**：文档说"不写死镜像"，但锁定文件里全是镜像。

### 2.2 重新探测网络（关键发现）

先复核官方源是否真的不可用：

| 源 | 结果 | 延迟 |
| --- | --- | --- |
| `pypi.org/simple/` | ✅ **HTTP 200** | ~6050 ms |
| `registry.npmjs.org/react` | ✅ **HTTP 200** | ~950 ms |
| 清华镜像 | ✅ HTTP 200 | ~145 ms |
| npmmirror | ✅ HTTP 200 | ~239 ms |

**结论修正**：官方源**当前可用**，只是慢。之前"官方源不可用"的判断**不成立**。

### 2.3 ★ 关于 EOF 的准确表述（人工审核明确要求）

| 可以确定 | 不能确定 |
| --- | --- |
| 那次 `pypi.org` 连接**失败了**（报 EOF） | ❌ ~~"原因是跨境链路干扰"~~ |
| 同一时刻两个国内镜像可用（200） | ❌ ~~"官方源不可用"~~ |
| 本地网络未断开 | ❌ ~~"镜像应长期作为默认源"~~ |
| 不是 DNS 解析失败（否则报主机名错误） | — |

**EOF 只证明连接失败，不证明根因。** 可能原因包括：临时网络抖动、
TLS 握手被中断、代理/防火墙策略、CDN 节点异常、客户端超时设置过短。
本项目**没有做进一步取证**，因此不对根因下结论。

**已修正的表述**：删除了原文中"符合常见的跨境链路干扰特征"这一断言。

### 2.4 重建锁定文件（用真实工具，非手工替换）

**后端**：

```powershell
$env:UV_DEFAULT_INDEX = "https://pypi.org/simple"
$env:UV_HTTP_TIMEOUT = "120"
cd backend
uv lock --refresh
```

结果：`Resolved 176 packages in 8.31s`

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 大小 | 347,589 字节 | **341,722 字节** |
| 下载源 | 清华 1139 处 | **`files.pythonhosted.org` 964 处 + `pypi.org` 175 处** |
| 包数量 | 176 | 176（**未变**） |

验证：`uv sync --extra dev --frozen` → 退出码 0 ✅

**前端**：

第一次尝试 `npm install --package-lock-only` **失败**（仍残留 504 处 npmmirror）。
排查发现根因：`node_modules/.package-lock.json` 缓存了旧的 resolved URL。

```powershell
Remove-Item node_modules\.package-lock.json, package-lock.json -Force
npm cache clean --force
npm install --package-lock-only --registry=https://registry.npmjs.org/
```

结果：

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 大小 | 291,265 字节 | 291,025 字节 |
| npmmirror | **564 处** | **0 处** ✅ |
| 官方 registry | 0 处 | 60 处 |
| 包数量 | 565 | 565（**未变**） |

验证：`npm ci --registry=https://registry.npmjs.org/` → 退出码 0 ✅

### 2.5 明确区分两个概念（写入 README）

| 概念 | 是什么 | 是否进仓库 |
| --- | --- | --- |
| **临时镜像配置** | `$env:UV_DEFAULT_INDEX`、`--registry=` 等命令级参数 | ❌ 否，仅当前终端 |
| **锁定文件 resolved URL** | `uv.lock` / `package-lock.json` 中每个包的实际下载地址 | ✅ 是，决定他人从哪下载 |

### 2.6 CI 网络环境问题

**修复前风险**：锁定文件写死国内镜像 → GitHub Actions（境外）安装会失败。

**修复后**：锁定文件指向官方源，CI 可正常工作。

**新增防护**（两个工作流各加一步）：

```yaml
- name: 校验锁定文件使用官方源
  run: |
    if grep -qE 'tuna\.tsinghua|aliyun|npmmirror|mirrors\.' uv.lock; then
      echo "::error::uv.lock 包含镜像源地址，必须用官方源重新生成"
      exit 1
    fi
```

防止未来有人再次把镜像写进锁定文件。

### 2.7 文档修正清单

| 文件 | 修改 |
| --- | --- |
| `README.md` | Q9 整节重写（探测方法、两次实测对比、EOF 准确表述）；新增 Q10（锁定文件源说明）；原 Q10 改为 Q11 |
| `docs/ai-records/stage-04-engineering-initialization-summary.md` | §5.1.1 重写（区分"可确定"与"不可确定"）；§5.2 补充锁定文件重建说明；错误表第 1 行补实测依据 |
| `CONTRIBUTING.md` | Q6/Q7 重写（先探测再切换、禁止写进配置文件） |

---

## 3. 任务三：完善本地启动安全

### 3.1 发现的问题

原 `backend/app/main.py` 的 `_check_binding_safety()` 只在 `HOST=0.0.0.0` 时**打印警告**，仍会启动。

**更严重的问题**：这个检查是**形式化的**——它在 FastAPI 的 `lifespan` 里读
`settings.HOST`，但**应用无法控制 uvicorn 实际绑定的地址**。
用户完全可以用 `uvicorn app.main:app --host 0.0.0.0` 绕过它。

### 3.2 修复方案：新增统一启动入口

新建 `backend/app/launch.py`，在**真正调用 `uvicorn.run()` 之前**校验：

```python
def is_loopback(host: str) -> bool:
    """判断是否仅本机可访问（127.0.0.0/8、::1、localhost、::ffff:127.0.0.1）"""

def validate_binding(host: str, *, allow_non_loopback: bool) -> None:
    """非回环地址且未授权 → 抛 InsecureBindingError"""
```

**拒绝时的行为**：抛异常 + 返回退出码 **2**，**不启动服务**。

错误信息包含三条可行方案：

```
拒绝启动：HOST='0.0.0.0' 不是回环地址，且未获授权。

本系统为本地单用户设计，且【没有登录认证】，监听非回环地址会让局域网内任何人读取你的全部学习资料。

可选做法：
  1. 改回本地访问（推荐）：在 .env 中设置 HOST=127.0.0.1
  2. 确需局域网访问：显式授权
       .env 中设置 ALLOW_LAN_ACCESS=true
       或启动时加 --allow-non-loopback
  3. Docker 容器内部：容器需监听 0.0.0.0，
     但宿主机端口映射必须写 127.0.0.1:8000:8000
```

### 3.3 main.py 的调整

- 删除 `_check_binding_safety()`（形式化检查）
- 改为 `_log_startup_config()`：只打印配置状态，**不再声称做了安全校验**
- `__main__` 改为调用 `app.launch.main()`，避免绕过
- CORS 注释明确写"**不是身份认证**"

### 3.4 新增测试（35 个）

`backend/tests/unit/test_launch_security.py`：

| 测试类 | 覆盖 |
| --- | --- |
| `TestIsLoopback` | 8 个回环地址（含 `::ffff:127.0.0.1`、带方括号 IPv6）+ 10 个非回环地址 |
| `TestValidateBinding` | 回环免授权、0.0.0.0 拒绝、局域网 IP 拒绝、授权后允许、错误信息含"没有登录认证"与 Docker 提示 |
| `TestLaunchEntry` | `--host 0.0.0.0` 返回码 2、局域网 IP 返回码 2、参数解析 |
| `TestDefaultConfigSecurity` | 默认 HOST 是回环、默认 ALLOW_LAN_ACCESS=false、**CORS 不是认证** |

### 3.5 实测验证

| 测试 | 命令 | 结果 |
| --- | --- | --- |
| 以 0.0.0.0 启动 | `python -m app.launch --host 0.0.0.0` | ✅ **拒绝，退出码 2** |
| 以回环启动 | `python -m app.launch --port 8000` | ✅ 正常，健康检查 200 |
| 实际监听地址 | `Get-NetTCPConnection -LocalPort 8000` | ✅ **127.0.0.1:8000**（非 0.0.0.0） |

### 3.6 Docker 兼容性保留

设计文档 `13-docker-deployment-draft.md` 中的 `--host 0.0.0.0` **保留不变**，
因为容器有独立网络命名空间，容器内监听 0.0.0.0 是正确做法。
安全边界由**宿主机端口映射**控制：`127.0.0.1:8000:8000`。

---

## 4. 任务四：整理团队协作规范

### 4.1 移动 CONTRIBUTING.md

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 位置 | `docs/planning/CONTRIBUTING.md` | **`CONTRIBUTING.md`（根目录）** |
| 内部 `AGENTS.md` 链接 | `../AGENTS.md`（解析为 `docs/AGENTS.md`，**错误**） | `AGENTS.md` ✅ |
| 内部 `README.md` 链接 | `../README.md`（解析为 `docs/README.md`，**错误**） | `README.md` ✅ |
| 内部 planning 文档链接 | `./team-division.md` | `docs/planning/team-division.md` ✅ |

共修正 **7 处**相对链接。

### 4.2 同步修正外部引用

| 文件 | 修改 |
| --- | --- |
| `README.md` | 2 处 `./docs/planning/CONTRIBUTING.md` → `./CONTRIBUTING.md` |
| `AGENTS.md` | 引用改为根目录（重写时已处理） |

### 4.3 精简 AGENTS.md

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 行数 | 347 行 | **330 行** |
| 字符数 | 9,261 | 9,240 |

**精简方式**（不是简单删减）：

| 原内容 | 处理 |
| --- | --- |
| 完整目录树（42 行） | 压缩为 20 行职责说明，完整树指向 `09-project-structure.md` |
| 编码规范细则 | 保留要点，完整规范指向 `10-development-standards.md` |
| 分散的安全条目 | 新增 **§9.7 启动与网络暴露**（本次修复内容） |
| 依赖管理 | 新增"锁定文件必须指向官方源"约束 |

**明确保留的内容**（人工审核要求）：
项目名称、技术栈、三人分工、目录权限、Git 授权、安全要求、测试规范、AI 记录要求 —— **全部保留**。

**未为追求行数而删除必要约束**：精简的只是"与详细设计文档重复的描述性内容"，
所有**约束性条款**一条未删。

---

## 5. 任务五：健康检查后续改进

在 `docs/planning/stage-05-ai-verification-plan.md` 新增 **§8A V-AI-07**：

| 编号 | 改进项 | 阶段四现状 |
| --- | --- | --- |
| **H-01** | SQLite 初始化依据**必要表及实际结构**，而非表数量 | 只数 `len(tables) > 0` |
| **H-02** | ChromaDB 探活**避免创建集合**等写副作用 | 未实现 |
| **H-03** | Ollama 真实服务状态（不可达/未加载/已加载三态） | 未探测 |
| **H-04** | 模型验证状态（声明/已加载/已实测出向量） | `dim=null` |
| **H-05** | DeepSeek 已配置 vs 实际可用（四态） | 仅判 Key 非空 |
| **H-06** | 健康检查超时与异常降级 | 无超时控制 |

每项均给出：现状、目标状态、判定依据、完成标准。

**明确标注**：这些改进**不在阶段四实施**，因为阶段四不装 ChromaDB、
不调用 Ollama 推理、不调用 DeepSeek API，此时改代码只能是"照文档猜"。

---

## 6. 任务六：需求与任务映射

新建 `docs/planning/requirement-task-mapping.md`，核实三项风险：

| 风险 | 结论 |
| --- | --- |
| **R-1 核心需求无对应任务** | ✅ **未发现**，10 项 P0 功能全部有任务 |
| **R-2 任务无验收标准** | ✅ 基本具备，12 个关键任务有独立标准 |
| **R-3 已裁剪功能仍列 P0** | ⚠️ **发现 3 处，已修正** |

### 6.1 发现的 3 处问题及修正

| # | 任务 | 原描述 | 修正后 |
| --- | --- | --- | --- |
| P-1 | T-602 | 概念规范化与合并（**M0/M1/M2 + M3 候选**） | 概念规范化与合并（**仅 M0/M1**；M2/M3 已裁剪，见 C-02） |
| P-2 | T-603 | 关系构建（共现/向量/LLM） | 关系构建（**7 种关系**；2 来源，`applied_in` 与 LLM 来源已裁剪，见 C-07/C-11） |
| P-3 | T-909 | E2E 测试（**6 条**核心路径） | E2E 测试（**4 条**核心路径；已裁剪，见 C-10） |

**未扩大项目范围**，仅补充范围说明。

---

## 7. 任务七：回归检查结果（全部真实执行）

| # | 检查项 | 命令 | 结果 |
| --- | --- | --- | --- |
| 1 | 后端 pytest | `uv run pytest` | ✅ **63 passed**, 0 failed（0.695 s） |
| 2 | Ruff lint | `uv run ruff check .` | ✅ All checks passed（修复 10 个后） |
| 3 | Ruff format | `uv run ruff format --check .` | ✅ 34 files already formatted |
| 4 | 前端 ESLint | `npx eslint . --max-warnings 0` | ✅ 退出码 0 |
| 5 | TypeScript | `npx tsc -b --noEmit` | ✅ 退出码 0 |
| 6 | Vitest | `npx vitest run` | ✅ **13 passed**（1 file，9.13 s） |
| 7 | 生产构建 | `npm run build` | ✅ 3214 modules，8.76 s |
| 8 | 契约校验 | `validate_contracts.py` | ✅ **7/7 通过** |
| 9 | Git 排除规则 | `git check-ignore --no-index` | ✅ 31/31 源码可跟踪，14/14 敏感排除 |
| 10 | 文档链接 | 自建脚本 | ✅ **413 个链接，0 失效** |
| 11 | 敏感信息 | 自建脚本 | ✅ 148 文件，**0 命中**，0 个真实 `.env` |

### 7.1 回归中发现的并已修复的问题

| 问题 | 原因 | 修复 |
| --- | --- | --- |
| Ruff 10 个错误 | 新增代码中 `# noqa: ARG001` / `S104` 等指令对应的规则**未启用** | `ruff check --fix` 自动移除 |
| Ruff format 2 个文件 | 新增 `launch.py` 与 `main.py` 有长行 | `ruff format` 格式化 |

### 7.2 未执行的检查及原因

| 未执行 | 原因 |
| --- | --- |
| E2E（Playwright） | 依赖真实业务功能，阶段四无业务 |
| 覆盖率统计 | 未配置 `--cov`，且阶段四代码量小，意义有限 |
| GitHub Actions | **未推送仓库，从未运行** |
| Docker 构建 | daemon 未运行 |
| 性能测试 | 无业务逻辑 |

---

## 8. 修改文件清单

### 8.1 新增（4 个）

| 文件 | 说明 |
| --- | --- |
| `backend/app/launch.py` | 统一启动入口 + 监听地址安全校验（约 200 行） |
| `backend/tests/unit/test_launch_security.py` | 35 个安全测试 |
| `docs/planning/requirement-task-mapping.md` | P0 需求与任务映射 |
| `docs/ai-records/stage-04-review-fix-summary.md` | **本文件** |

### 8.2 修改（10 个）

| 文件 | 修改内容 |
| --- | --- |
| `.gitignore` | **重写**，运行时目录锚定 + 15 条反向保护 |
| `AGENTS.md` | 精简至 330 行，新增 §9.7 启动安全 |
| `README.md` | Q9 重写、新增 Q10、新增 §4.3 启动安全说明、启动命令改为 `python -m app.launch` |
| `CONTRIBUTING.md` | **从 `docs/planning/` 移到根目录**，修正 7 处链接，Q6/Q7 重写 |
| `backend/app/main.py` | 删除形式化检查，`__main__` 改走 `app.launch` |
| `backend/README.md` | 启动命令更新 |
| `.github/workflows/backend-ci.yml` | 新增"校验锁定文件使用官方源"步骤 |
| `.github/workflows/frontend-ci.yml` | 同上 |
| `docs/planning/stage-05-ai-verification-plan.md` | 新增 §8A V-AI-07（H-01~H-06） |
| `docs/planning/task-backlog.md` | T-602/T-603/T-909 补范围说明 |
| `docs/ai-records/stage-04-engineering-initialization-summary.md` | §5.1.1 重写（EOF 准确表述）、§5.2 补锁定文件重建 |

### 8.3 重新生成（2 个，真实工具执行）

| 文件 | 命令 | 变化 |
| --- | --- | --- |
| `backend/uv.lock` | `uv lock --refresh`（官方源） | 347,589 → 341,722 字节，镜像源 1139 → 0 |
| `frontend/package-lock.json` | `npm install --package-lock-only`（官方 registry） | 291,265 → 291,025 字节，npmmirror 564 → 0 |

### 8.4 删除（1 个）

| 文件 | 原因 |
| --- | --- |
| `docs/planning/CONTRIBUTING.md` | 移动到根目录（内容保留） |

---

## 9. 六项审核问题处理结果汇总

| # | 审核问题 | 处理结果 | 验证 |
| --- | --- | --- | --- |
| 1 | Git 排除规则误排除业务源码 | ✅ **已修复**（`models/` 等改为锚定路径 + 15 条反向保护） | `git check-ignore --no-index` 31/31 通过 |
| 2 | 锁定文件含镜像源，与文档矛盾 | ✅ **已修复**（用官方源重建两个锁定文件） | 镜像源 1139→0、564→0 |
| 3 | 启动安全仅警告不阻止 | ✅ **已修复**（新增 `app.launch`，非回环拒绝启动退出码 2） | 实测退出码 2 + 35 个单测 |
| 4 | CONTRIBUTING.md 位置不当 | ✅ **已修复**（移到根目录 + 修正 7 处链接） | 413 链接 0 失效 |
| 5 | 健康检查改进未记录 | ✅ **已记录**（阶段五 V-AI-07，H-01~H-06） | 文档已建 |
| 6 | 需求与任务映射缺失 | ✅ **已建立**（新增映射文档 + 修正 3 处范围说明） | 三项风险已核实 |

---

## 10. 剩余问题与未验证项

### 10.1 仍未解决的问题

| # | 问题 | 影响 | 建议 |
| --- | --- | --- | --- |
| 1 | Mock-Schema 一致性**仅校验 2 个**，19 个未纳入 | 契约校验覆盖不全 | 阶段五补自动化校验 |
| 2 | GitHub Actions **从未运行** | 无法确认 CI 配置正确 | 首次提交后立即观察 |
| 3 | 健康检查的 H-01~H-06 **均未实现** | 状态判定粗糙 | 阶段五执行 |
| 4 | 前端无 E2E 测试 | 无端到端保障 | 阶段六 |
| 5 | Docker 配置未验证（daemon 未运行） | 部署路径未确认 | 阶段七 |
| 6 | pypdf 实际解析效果未验证 | 解析质量未知 | 阶段五 |

### 10.2 本次修复引入的新风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| `app.launch` 增加了启动复杂度 | 队员可能仍习惯 `uvicorn` 直接启动 | 文档已明确推荐方式；`main.py` 的 `__main__` 也走 launch |
| 锁定文件重新生成后依赖版本可能微变 | 实际未变（176 / 565 包数量一致） | 已用 `--frozen` / `npm ci` 验证可安装 |
| `npm cache clean --force` 清空了全局缓存 | 后续安装会重新下载 | 不影响正确性，仅影响一次速度 |

### 10.3 明确未做的事

| 不做 | 原因 |
| --- | --- |
| `git add` / `commit` / `push` | **任务明确禁止** |
| 创建真实 `.env` | 任务明确禁止 |
| 安装 ChromaDB / PyTorch 等重型依赖 | 任务明确禁止 |
| 调用 Ollama 推理 / DeepSeek API | 任务明确禁止 |
| 进入阶段五 | 任务明确禁止 |
| 修改 GitHub 仓库设置 | 任务明确禁止 |
| 改变核心技术栈 | 任务明确禁止 |

---

## 11. Git 当前状态

```
分支:        main
提交数:      0（空仓库，从未提交）
暂存区:      空（未执行任何 git add）
未跟踪文件:  15 项
remote:      origin https://github.com/B-qwert/xuemai-tong.git
LICENSE:     不存在（按队长要求不创建）
```

**未跟踪项**：`.dockerignore` `.editorconfig` `.env.example` `.gitattributes`
`.github/` `.gitignore` `AGENTS.md` `CONTRIBUTING.md` `README.md`
`backend/` `docs/` `evaluation/` `frontend/` `sample-data/` `scripts/`

---

## 12. 是否具备首次提交条件

### 12.1 条件核对

| # | 条件 | 状态 | 说明 |
| --- | --- | --- | --- |
| 1 | `.gitignore` 不误排除业务源码 | ✅ | 31/31 源码可跟踪 |
| 2 | 敏感文件被正确排除 | ✅ | 14/14 已排除 |
| 3 | 无真实密钥文件 | ✅ | 148 文件扫描 0 命中 |
| 4 | 锁定文件指向官方源 | ✅ | 镜像源 0 处 |
| 5 | 后端测试通过 | ✅ | 63 passed |
| 6 | 前端测试通过 | ✅ | 13 passed |
| 7 | Lint / 格式 / 类型检查通过 | ✅ | 全部退出码 0 |
| 8 | 生产构建成功 | ✅ | 3214 modules |
| 9 | 契约校验通过 | ✅ | 7/7 |
| 10 | 文档链接有效 | ✅ | 413 个，0 失效 |
| 11 | 启动安全有强制保护 | ✅ | 非回环拒绝，退出码 2 |
| 12 | 团队规范完整 | ✅ | AGENTS.md + CONTRIBUTING.md |

### 12.2 结论

> **✅ 技术上已具备首次提交条件。**
>
> 但**是否提交、何时提交、提交到哪个分支，需队长明确授权**。
> 本次任务**未执行任何 Git 写入操作**。

### 12.3 建议的首次提交方式（供队长参考，未执行）

```powershell
# 建议分批提交，便于回溯
git add .gitignore .gitattributes .editorconfig .env.example .dockerignore
git commit -m "chore: 添加工程配置文件与 Git 排除规则"

git add AGENTS.md CONTRIBUTING.md README.md
git commit -m "docs: 添加项目入口、协作规范与说明文档"

git add backend/ docs/contracts/ scripts/
git commit -m "feat(backend): 初始化 FastAPI 工程骨架与健康检查"

git add frontend/
git commit -m "feat(frontend): 初始化 React 工程骨架与页面框架"

git add docs/ .github/ sample-data/ evaluation/
git commit -m "docs: 添加设计文档、CI 配置与目录占位"
```

> ⚠️ 上述命令**未执行**，仅供队长决策参考。

---

## 13. 相关文档

- [阶段四工程初始化总结](./stage-04-engineering-initialization-summary.md)
- [阶段五 AI 验证计划](../planning/stage-05-ai-verification-plan.md) §8A
- [需求与任务映射](../planning/requirement-task-mapping.md)
- [AGENTS.md](../../AGENTS.md) §9.7
- [CONTRIBUTING.md](../../CONTRIBUTING.md)
- [根 README](../../README.md) Q9 / Q10
