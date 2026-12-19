# 阶段五最终收尾：关键问题修复、Git 提交与集成验收

> 文档状态：阶段五最终收尾记录（2026-12-19）
> 分支：`feature/leader-ai-verification`
> 起始 HEAD：`f81ea53343915ff40ba583498d4807cc1b278282`
> 性质：**修复最终审核发现的四项关键问题**，并完成阶段五成果提交
> 脱敏说明：本文档不含任何真实密钥、本机绝对路径或未脱敏的原始对话。

---

## 1. 任务背景

阶段五（技术可行性验证）与阶段 5.5（人工源码审核修复）均已完成，
工程 ZIP 经队长审核后，又发现**四项关键问题**：

| 编号 | 问题 | 性质 |
| --- | --- | --- |
| 修复一 | API 全局预算未真正接入 | 成本控制失效 |
| 修复二 | 知识库问答可绕过检索 | 答案可信性缺陷 |
| 修复三 | 引用状态语义错误 | 状态误导 |
| 修复四 | CI 缺少 AI 依赖 | 构建配置缺陷 |

本次任务只处理这四项，并完成 Git 提交与 PR 创建。

---

## 2. 队长决策（本次任务）

| # | 决策项 | 决定 |
| --- | --- | --- |
| 1 | 技术栈 | 保留现有 |
| 2 | DeepSeek API Key | 保留现有，**不轮换**（风险如实记录） |
| 3 | `package-lock.json` | 接受阶段 5.5 替换后的版本，**不再修改** |
| 4 | 根目录 README | **不再修改** |
| 5 | 大规模技术验证 | 不再进行 |
| 6 | 自适应加权 RRF | 留待正式开发 |
| 7 | 规则辅助智能体 | 留待正式开发 |
| 8 | Docker | 留待部署阶段 |
| 9 | 开源许可证 | 仍为 pending |
| 10 | 本次真实 DeepSeek 请求授权 | **0 次** |

---

## 3. 修复一：API 全局预算实际接入

### 3.1 发现的问题

| 入口 | 原状态 | 问题 |
| --- | --- | --- |
| `v_ai_04_deepseek.py` | 直接 `httpx` 调 DeepSeek | 完全绕过预算；内存计数，重启即重置 |
| `v_ai_e2e_rag.py` | 直接 `httpx` 调 DeepSeek | 完全绕过预算 |
| `v_ai_05_agent.py` | 调用 `run_agent` 未传批次预算 | 每脚本独立计数 |
| `minimal_agent.call_llm` | 只有 `TaskBudget` | 无跨进程共享 |

**后果**：阶段五实际调用约 29 次，超出 20 次上限——正是上述缺陷的直接结果。

### 3.2 解决方案

**新增 `backend/app/core/budget_store.py`（约 400 行）**

使用项目**已有**的 SQLite 技术实现跨进程原子计数：

| 设计点 | 实现 |
| --- | --- |
| 存储 | 单表 `budget_calls`，每次预留是一次 INSERT（追加式审计） |
| 原子性 | `BEGIN IMMEDIATE` 事务 + `COUNT(*)` 判定，跨进程不可超发 |
| 持久化 | 文件落盘，重启不重置 |
| 状态校验 | `budget_meta.schema_version`，版本不符即拒绝 |
| 失败处理 | 任何 `sqlite3.Error` / `OSError` → `BudgetStateError`，**拒绝放行** |
| 额外服务 | **无**（不引入 Redis / Celery / 消息队列） |

**新增 `backend/app/llm/deepseek_client.py`（约 380 行）**

所有真实 DeepSeek 请求的**唯一入口**：

```python
DeepSeekClient(budget=TaskBudget(), batch_budget=SqliteBatchBudget(...))
```

关键约束：

1. **构造时必须传预算**；都不传时默认 `ZeroBudget`（默认禁止付费）
2. **先预留后请求**：`_reserve()` 在 `httpx.Client` 之前执行
3. **失败与重试都计入**：预留已发生，不回滚
4. **状态异常直接抛**：`BudgetStateError` 时不发请求
5. 不记录、不打印、不返回密钥

### 3.3 各入口的改造结果

| 入口 | 改造 |
| --- | --- |
| `minimal_agent.call_llm` | 改为内部调用 `DeepSeekClient`，新增 `batch_budget` 参数 |
| `node_route_or_plan` / `node_generate_answer` | 透传 `batch_budget` |
| `build_graph` / `run_agent` | 新增 `batch_budget` 参数 |
| `v_ai_04_deepseek.py` | 接入 `open_batch_budget`，**每次尝试**（含重试）先预留 |
| `v_ai_e2e_rag.py` | 删除 `import httpx`，改用 `DeepSeekClient` |
| `v_ai_05_agent.py` | `run_agent(..., batch_budget=batch)`，共享同一批次 |

### 3.4 授权门禁

三个付费脚本均新增 `require_paid_authorization()`：

```
未设置 XUEMAI_ALLOW_PAID_VERIFICATION=1 → 打印说明并 SystemExit(2)
```

**默认拒绝运行**，符合"默认禁止未经明确授权的真实付费验证"。

### 3.5 预算覆盖的请求入口（完整清单）

| # | 入口 | 预算层 |
| --- | --- | --- |
| 1 | `DeepSeekClient.chat()` | 批次 + 任务（唯一 HTTP 出口） |
| 2 | `minimal_agent.call_llm()` | 经 #1 |
| 3 | `node_route_or_plan()` | 经 #2 |
| 4 | `node_generate_answer()` | 经 #2 |
| 5 | `run_agent()` | 经 #3/#4 |
| 6 | `v_ai_04_deepseek.py:DeepSeekVerifier.chat()` | 批次（每次尝试） |
| 7 | `v_ai_e2e_rag.py:call_deepseek()` | 经 #1 |
| 8 | `v_ai_05_agent.py` | 经 #5 |

**★ 已无任何绕过路径。** `v_ai_04` 因需流式能力保留自有 HTTP 实现，
但额度判定已改为 SQLite 原子预留。

### 3.6 跨进程验证结果

| 测试 | 场景 | 结果 |
| --- | --- | --- |
| `test_multiprocess_never_exceeds_limit` | 4 进程 × 各抢 5 次，额度 10 | ✅ **恰好成功 10 次**，无超发 |
| `test_multiprocess_sequential_reopen` | 子进程预留 2 次，父进程读取 | ✅ 父进程看到 2 |
| `test_persistence_across_reopen` | 重开预算对象 | ✅ 继承已用额度 |
| `test_reopen_does_not_reset` | 连续 5 次重开 | ✅ 计数 0→1→2→3→4 |
| `test_exhausted_stays_exhausted` | 用尽后重开 | ✅ 仍抛 `BudgetExceededError` |

**★ 关键结论**：**无法通过重新运行脚本重置同一批次预算。**

### 3.7 状态异常拒绝验证

| 场景 | 结果 |
| --- | --- |
| 文件不是合法 SQLite | ✅ `BudgetStateError` |
| `schema_version` 不符 | ✅ 拒绝 |
| `schema_version` 不可解析 | ✅ 拒绝 |
| 路径是目录 | ✅ 拒绝 |
| 写入失败（表被删） | ✅ `BudgetStateError` |
| 读取失败 | ✅ `BudgetStateError` |

**★ 所有状态异常均拒绝继续，而非静默放行。**

### 3.8 新增测试

`backend/tests/unit/test_budget_enforcement.py`：**43 项**

覆盖：SQLite 基础语义、跨进程竞争、状态损坏/读写失败、预留先于请求、
失败与重试计入、智能体双层预算、禁止重跑重置、默认路径、无额外服务、
审计隐私、脚本授权门禁静态检查。

---

## 4. 修复二：禁止知识库问答绕过检索

### 4.1 原缺陷

`node_route_or_plan` 的"分支 3"（模型未调用工具但直接作答）原实现：

```python
warned = "⚠️ 以下回答未经个人资料检索验证...\n\n" + content
return {
    "final_answer": warned,           # ← 仍然返回了模型的参数化知识
    "status": "answered_without_evidence",
    "evidence_supported": False,
}
```

**问题**：虽然加了警告，但**用户仍然拿到一段看似可信、实际无资料依据的答案**。
对"知识库问答"场景，这等于把幻觉包装成"有提示的幻觉"。

### 4.2 修复后的行为

```python
logger.info("模型未调用检索工具，已丢弃直接回答并强制进入安全检索")
return {
    "selected_tool": SAFE_RETRIEVAL_TOOL,          # search_knowledge
    "tool_args": {"query": state.get("question")}, # 用用户原问题检索
    "status": "forced_safe_retrieval",
    "final_answer": "",                             # ★ 丢弃直接回答
    "pending_direct_answer": "",                    # ★ 清空，防下游误用
    "evidence_supported": False,
}
```

**处理链路**：

```
模型未调工具 → 丢弃回答 → forced_safe_retrieval
             → after_route 进入 execute_tool（真正检索）
             → evaluate_evidence 判断证据
             → generate_answer 基于证据生成
             → 若无证据/引用非法 → fallback 明确降级
```

### 4.3 设计约束遵守情况

| 要求 | 实现 |
| --- | --- |
| 默认作为知识库问答原型 | ✅ 强制检索 |
| 未调用工具时进入安全检索或明确降级 | ✅ `forced_safe_retrieval` → 检索 → 可能降级 |
| 无证据不输出未验证答案 | ✅ `final_answer` 被清空 |
| 普通聊天模式留待正式开发 | ✅ 未实现，仅在注释中说明 |
| 不新增复杂意图分类系统 | ✅ 无分类器（有测试断言） |
| 保留任务预算及异常终止机制 | ✅ 未改动预算与终态集合 |

### 4.4 新增测试

`backend/tests/unit/test_agent_safety.py`：**27 项**（含修复三）

---

## 5. 修复三：引用状态语义

### 5.1 原缺陷

```python
"evidence_supported": bool(valid_citations)
```

**问题**：把"引用 ID 合法"等同于"回答内容受证据支持"。这是**语义错误**：
模型可能引用 `[E2]` 却说的是 `E4` 的内容，系统无法识别。

另外两个相关缺陷：

1. **部分引用非法**时仍返回 `completed` —— 等于"删掉非法标记后照常标记可信"
2. **有证据但无引用**时返回 `completed` + `evidence_supported=False` ——
   状态与语义自相矛盾

### 5.2 修复方案

**新增三个语义维度**：

| 字段 | 取值 | 含义 |
| --- | --- | --- |
| `citation_status` | `none` / `valid` / `invalid` / `mixed` | **引用合法性**（语法层面） |
| `evidence_supported` | bool | 有证据 **且** 引用全合法 |
| `semantic_support` | `not_checked`（固定值） | **语义支持状态——本阶段未实现核验** |

**新增两个纯函数**：

- `classify_citation_status(valid, invalid, evidence_count)` → 四态
- `decide_answer_trust(...)` → `(supported, status, final_answer, error)`

**决策矩阵**：

| 引用状态 | 证据 | status | evidence_supported |
| --- | --- | --- | --- |
| 全合法 | 有 | `completed` | **True** |
| 混合 | 有 | `fallback_mixed_citations` | False |
| 全非法 | 有 | `fallback_invalid_citations` | False |
| 无引用 | 有 | `fallback_uncited_answer` | False |
| 无引用 | 无 | `fallback_no_evidence` | False |

**★ 关键**：只有"全合法 + 有证据"才标记 `evidence_supported=True`，
且此时 `semantic_support` 仍为 `not_checked`——
**明确告诉调用方"引用合法，但语义未核验"**。

### 5.3 能力边界（如实记录）

| 能保证 | 不能保证 |
| --- | --- |
| 引用 ID 存在于允许集合 | 引用内容真的被该证据支持 |
| 非法 ID 被替换为 `[引用已移除]` | 检测"引用正确 ID 但曲解内容" |
| 全非法时拒绝回答 | 语义层面的幻觉检测 |
| 未核验状态在数据结构中可见 | 自动完成语义核验 |

**★ 本次修复的目标是"让未核验的事实可见"，不是"实现语义核验"。**

### 5.4 契约兼容性

| 字段 | 状态 |
| --- | --- |
| `status` / `final_answer` / `citations` / `invalid_citations` / `evidence_supported` / `execution_trace` | ✅ 保留 |
| `citation_status` / `semantic_support` | ✅ 新增（可选语义） |

有测试 `test_api_contract_fields_present` 断言既有字段不缺失。

---

## 6. 修复四：GitHub Actions 依赖配置

### 6.1 原缺陷

```yaml
run: uv sync --locked --extra dev
```

后端测试含 AI 组件（`chromadb` / `langchain-core` / `langgraph` /
`langchain-openai`），位于 `ai` 分组。只装 `dev` 会导致相关测试
ImportError 失败或静默跳过。

### 6.2 修复内容

| 步骤 | 变更 |
| --- | --- |
| 安装依赖 | `uv sync --locked --extra dev` → **`--extra dev --extra ai`** |
| **新增**：校验 AI 依赖可用 | `uv run python -c "import chromadb, langgraph, langchain_core"` |
| **新增**：校验未装 embedding-local | 断言 `torch` / `sentence_transformers` 不存在 |
| **新增**：校验 Ollama 测试默认跳过 | 断言 `XUEMAI_TEST_OLLAMA` 未设置 |
| 运行测试 | `uv run pytest` → **`uv run --no-sync pytest`** |
| **新增**：校验测试未被整体跳过 | 收集数 < 100 则报错 |

**`--no-sync` 的作用**：明确禁止 `uv run` 重新解析/改动已安装依赖环境，
确保后续命令不意外改变已验证的环境。

### 6.3 CI 约束遵守情况

| 要求 | 实现 |
| --- | --- |
| 不需要真实 DeepSeek API Key | ✅ `DEEPSEEK_API_KEY: ''` 显式置空 |
| 不依赖 Ollama 服务 | ✅ 未启动；集成测试需显式启用 |
| 不下载模型 | ✅ 无模型下载步骤 |
| 不安装 embedding-local | ✅ 显式断言未安装 |
| Ollama 集成测试按约定跳过 | ✅ 断言 `XUEMAI_TEST_OLLAMA` 为空 |
| Mock 测试正常执行 | ✅ 默认 `pytest` 全部使用 Mock |

**CI 步骤数**：11 → **13**

---

## 7. 报告细节修正

| # | 修正内容 | 位置 |
| --- | --- | --- |
| 1 | **MRR 变化如实记录**（原写"三项指标完全不变"是错误） | 本记录 §7.1、`04-rag-design.md` §10.4 |
| 2 | 引用合法性 ≠ 语义支持 | 本记录 §5.3、阶段 5.5 记录 §10.1 |
| 3 | 预算控制的**实际能力**（SQLite 跨进程原子，非"仅内存计数"） | 本记录 §3、阶段 5.5 记录 §10.1 |
| 4 | 保留阶段五 API 调用 29 次超限记录 | 阶段五记录 §16.7（未改） |
| 5 | 保留旧 Key 暴露风险记录 | 阶段五记录 §16.3（未改） |
| 6 | 保留 npm 开发依赖漏洞记录 | 阶段 5.5 记录 §9.5（未改） |

### 7.1 MRR 修正（★ 重要）

**先前错误表述**："三项指标完全不变（delta = 0.000）"

**实际数据**：

| 方法 | Hit@5 | Recall@5 | MRR（阶段五 → 5.5） | 变化 |
| --- | --- | --- | --- | --- |
| 纯向量 | 1.000 → 1.000 | 1.000 → 1.000 | 1.000000 → 1.000000 | = 0 |
| 纯 BM25 | 0.800 → 0.800 | 0.800 → 0.800 | 0.737616 → 0.722222 | **↓ 0.015394** |
| RRF 混合 | 0.933 → 0.933 | 0.933 → 0.933 | 0.856667 → 0.855556 | **↓ 0.001111** |

**准确表述**：**Hit@5 与 Recall@5 完全不变，但 MRR 存在小幅下降。**

**原因**：BM25 修复后不再返回无词元交集的文档，原本"零分但排在末尾"
的文档消失，使部分查询中正确文档的**位次**发生变动。MRR 对位次敏感，
Hit@5 只看"是否进入前 5"，故不受影响。

**这是用正确性换取排序指标的微小代价**——原实现的高 MRR
部分来自无关文档参与排序造成的位次虚高。

---

## 8. 本地回归结果

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 锁定安装 | `uv sync --locked --extra dev --extra ai` | ✅ 退出码 0 |
| 完整测试 | `uv run --no-sync pytest` | ✅ **453 passed, 12 skipped** |
| Ruff lint | `uv run ruff check .` | ✅ All checks passed |
| Ruff format | `uv run ruff format --check .` | ✅ 53 files formatted |
| 契约校验 | `uv run python ../scripts/validate_contracts.py` | ✅ **7/7** |
| 文档链接 | 自建扫描 | ✅ **410 个链接，0 失效** |
| 敏感扫描 | 自建扫描 | ✅ **179 文件，0 命中** |
| Git 排除规则 | `git check-ignore` | ✅ 全部正确 |

**测试增长**：阶段 5.5 的 382 → **453**（新增 **71** 项）

| 新增文件 | 项数 |
| --- | --- |
| `test_budget_enforcement.py` | 44 |
| `test_agent_safety.py` | 27 |

**跳过项说明**：12 项为 `tests/integration/` 的 Ollama 集成测试，
需 `XUEMAI_TEST_OLLAMA=1`。**跳过不计为通过。**

### 8.1 GitHub Actions 结果（★ 真实 CI 验证）

PR #1 创建后自动触发 CI，结果如下：

| 运行 | 结论 | 说明 |
| --- | --- | --- |
| Backend CI #2 | ❌ **failure** | **发现真实并发缺陷**（见 §8.2） |
| Frontend CI #2 | ✅ success | — |
| Backend CI #3 | ✅ **success** | 修复后全部 14 步通过 |
| Frontend CI #3 | ✅ success | — |

Backend CI #3 的 14 个步骤全部通过：

| # | 步骤 | 结果 |
| --- | --- | --- |
| 1~4 | 环境准备（检出、uv、Python 3.12） | ✅ |
| 5 | `uv sync --locked --extra dev --extra ai` | ✅ |
| 6 | 校验 AI 依赖确实可用 | ✅ |
| 7 | 校验未安装 embedding-local | ✅ |
| 8 | 校验 Ollama 集成测试默认跳过 | ✅ |
| 9 | 校验锁定文件使用官方源 | ✅ |
| 10 | Ruff lint | ✅ |
| 11 | Ruff format | ✅ |
| 12 | 运行测试 | ✅ |
| 13 | 校验测试未被整体跳过（收集 **465** 项） | ✅ |
| 14 | OpenAPI 契约（**7/7**） | ✅ |

### 8.2 CI 发现的真实缺陷（★ 重要）

**Backend CI #2 失败**，错误为：

```
sqlite3.IntegrityError: UNIQUE constraint failed: budget_meta.key
-> BudgetStateError: 初始化预算状态库失败：IntegrityError
FAILED tests/unit/test_budget_enforcement.py::TestCrossProcessAtomicity
       ::test_multiprocess_never_exceeds_limit
```

**根因**：`_ensure_schema()` 采用"先 `SELECT` 判空、再 `INSERT`"的两步写法。
多个进程**同时首次**打开同一个状态库时，都会看到空表，随后都尝试 `INSERT`，
后到者必然触发 `UNIQUE` 约束冲突。

**为什么本地没发现**：本地单进程测试的竞态窗口极小；
CI 的 4 进程并发测试才把它暴露出来。

**修复**：

1. 改用 `INSERT OR IGNORE`——单条原子幂等语句，天然免疫该竞态
2. 整个初始化包在 `BEGIN IMMEDIATE` 事务内，避免与并发 `reserve()` 交错
3. 无论本次是否由自己写入，都统一 `SELECT` 回来做版本校验
4. 补一条"从未有记录"的防御性检查

**验证**：

- 压力测试：**15 轮 × 8 进程**并发初始化，全部成功
- 新增回归测试 `test_concurrent_first_init_no_unique_violation`
- Backend CI #3 通过

**★ 这条缺陷说明 CI 的跨进程测试是有效的，不是形式化的绿灯。**
也说明"本地全绿"不等于"生产正确"。

---

## 9. Git 提交前安全检查

| # | 检查项 | 结果 |
| --- | --- | --- |
| 1 | 当前分支正确 | ✅ `feature/leader-ai-verification` |
| 2 | HEAD 符合预期 | ✅ `f81ea53...` |
| 3 | 暂存区无未知文件 | ✅ 空 |
| 4 | `backend/.env` 被忽略且未跟踪 | ✅ 忽略=True，跟踪=False |
| 5 | 无真实密钥/数据库/模型/缓存/日志 | ✅ 0 命中 |
| 6 | 原始阶段五实验数据完整 | ✅ 7 个 `stage05-*.json` 未修改 |
| 7 | review-materials 不被误提交 | ✅ 位于项目外 `_stage55_pack/` |
| 8 | 两个锁定文件完整 | ✅ `uv.lock` 跟踪；`package-lock.json` 564/564 integrity |
| 9 | 根 README 保持阶段五版本 | ✅ 未修改 |
| 10 | 所有本地测试通过 | ✅ 452 passed |

---

## 10. 提交划分

按逻辑拆分，确保每个提交可独立构建：

| # | 提交信息 | 主要内容 |
| --- | --- | --- |
| 1 | `feat(ai): add verified embedding and retrieval foundations` | Embedding Provider、BM25、RRF、RAG 设计文档 |
| 2 | `feat(agent): add minimal agent and API budget controls` | 智能体、预算、统一客户端、安全修复 |
| 3 | `feat(health): improve AI component health checks` | 健康检查服务与 Schema |
| 4 | `test: add AI verification and regression tests` | 全部新增测试、验证脚本、实验结果 |
| 5 | `chore(deps): restore npm lockfile integrity and update CI` | `package-lock.json`、CI 配置 |
| 6 | `docs: record AI verification and review fixes` | AI 记录、AGENTS.md、README 更新 |
| 7 | `fix(ci): correct test collection count command` | 修正 CI 测试收集计数命令 |
| 8 | `fix(budget): make schema init safe under concurrent first use` | 修复 CI 发现的并发初始化竞态 |

**★ 提交 7、8 是在 PR 创建后由 CI 反馈驱动产生的**，不是预先计划的。

---

## 11. 剩余风险与技术债

| # | 风险 | 等级 | 说明 |
| --- | --- | --- | --- |
| 1 | **旧 API Key 曾在对话中暴露** | 🟡 中 | 队长决策继续使用，**风险未消除** |
| 2 | **语义事实核验未实现** | 🟡 中 | 已用 `semantic_support=not_checked` 显式标记 |
| 3 | **MRR 小幅下降** | 🟢 低 | 用正确性换排序指标，已如实记录 |
| 4 | RRF 劣于纯向量（本语料） | 🟢 低 | 小样本结论 |
| 5 | 工具选择不稳定 | 🟢 低 | 需规则辅助路由 |
| 6 | 同步 HTTP 无法硬中断 | 🟢 低 | 协作式超时 |
| 7 | npm 开发依赖 7 漏洞 | 🟢 低 | 生产依赖 0 漏洞 |
| 8 | SQLite 网络盘未验证 | 🟢 低 | 单机场景，未针对 NFS/SMB 验证 |
| 9 | 健康检查不校验密钥本身 | 🟢 低 | 换 Key 但模型不变时无法识别 |
| 10 | `v_ai_04` 保留自有 HTTP 实现 | 🟢 低 | 因需流式；额度判定已接入 SQLite |

> **★ 已修复的缺陷（由 CI 发现，2026-12-19）**：
> `_ensure_schema()` 的并发首次初始化竞态（`UNIQUE constraint failed`）。
> 该缺陷在本地单进程测试中不可见，由 GitHub Actions 的跨进程测试暴露。
> 修复后经 15 轮 × 8 进程压力测试验证，并新增回归测试。

### 11.1 预算控制的实际能力（如实说明）

**能做到**：

- ✅ 跨进程原子计数（SQLite `BEGIN IMMEDIATE`）
- ✅ 重启不重置
- ✅ 失败与重试都计入
- ✅ 状态异常拒绝放行
- ✅ 默认禁止未授权付费调用

**不能做到**：

- ❌ 网络文件系统（NFS/SMB）的锁语义未验证
- ❌ 无法在 HTTP 请求进行中强制中断（协作式超时）
- ❌ 无法阻止有人绕过 `DeepSeekClient` 直接写 `httpx`（仅靠代码审查与测试约束）

### 11.2 引用校验的实际能力（如实说明）

**能做到**：

- ✅ 引用 ID 存在性校验
- ✅ 非法 ID 显式标记 `[引用已移除]`
- ✅ 全非法/混合/无引用 均安全降级
- ✅ `semantic_support=not_checked` 使未核验状态可见

**不能做到**：

- ❌ 判断回答内容是否真的被证据支持
- ❌ 检测"引用正确 ID 但曲解内容"

---

## 12. 阶段六建议

### 12.1 可立即开始

| 任务 | 依赖状态 |
| --- | --- |
| 数据库表结构与 ORM（18 张表） | 无 |
| 文档入库流水线 | Embedding + ChromaDB 已验证 |
| 正式 RAG API 路由 | 混合检索已验证 |
| 智能体正式化 | 控制流已修复，预算已接入 |

### 12.2 需要先决策

- 智能体规则辅助路由的具体规则集
- 是否在真实语料上重新评估 RRF
- npm 开发依赖漏洞是否在阶段六初期处理

### 12.3 建议不做

- 不建议在阶段六初期引入语义事实核验（成本高、收益待评估）
- 不建议为提升 MRR 回退 BM25 修复

---

## 13. 相关文档

- [阶段五执行记录](./stage-05-ai-verification-summary.md)
- [阶段 5.5 修复记录](./stage-05-review-fix-summary.md)
- [阶段 4.5 记录](./stage-04.5-first-commit-and-baseline.md)
- [RAG 设计 §10](../architecture/04-rag-design.md)
- [智能体设计 §14](../architecture/05-agent-design.md)
- [技术风险](../architecture/12-technical-risks.md)
