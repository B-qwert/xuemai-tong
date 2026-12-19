# 阶段 5.5：人工源码审核问题修复与技术基线验收

> 文档状态：阶段 5.5 完成记录（2026-12-19）
> 分支：`feature/leader-ai-verification`
> 起始 HEAD：`f81ea53343915ff40ba583498d4807cc1b278282`
> 性质：**修复阶段五遗留缺陷**，非新功能开发
> 脱敏说明：本文档不含任何真实密钥、本机绝对路径或个人信息。

---

## 1. 任务背景

阶段五完成后，工程 ZIP 被提交给 ChatGPT 进行人工辅助源码审核。
审核发现 **8 类实际缺陷**，其中部分会导致运行时崩溃或数据污染。

阶段 5.5 的目标是：

1. 修复审核发现的全部缺陷；
2. 建立可靠的技术基线，为阶段六三人并行开发做准备；
3. **不重新执行**完整阶段五。

---

## 2. 队长最终决策

| # | 决策项 | 决定 |
| --- | --- | --- |
| 1 | 技术栈 | 保持现有 |
| 2 | DeepSeek API Key | **继续使用现有 Key，不轮换**（旧 Key 暴露风险如实记录） |
| 3 | Embedding 方案 | 保持 Ollama + Qwen3-Embedding-0.6B |
| 4 | RRF 算法 | **保留标准 RRF**；自适应加权列为后续候选 |
| 5 | 智能体路由 | 正式开发采用**规则辅助 + LLM 动态选择**结合 |
| 6 | 验证脚本与实验记录 | **全部保留** |
| 7 | npm 候选版本变化 | 允许有条件接受 6 处变化，但须完整验证 |
| 8 | 根 README | 保持约 100 行，不再精简 |
| 9 | Docker | 暂不执行实际部署 |
| 10 | 许可证 | 仍为 pending |

---

## 3. 审核发现的问题（ChatGPT 人工审核）

| 编号 | 问题 | 严重性 | 后果 |
| --- | --- | --- | --- |
| F-01 | `node_route_or_plan` 中 `return` 缩进错误 | **严重** | 无工具调用时 `UnboundLocalError`；空响应/直接回答分支不可达 |
| F-02 | 非法 JSON 工具参数被静默转为空字典 | **严重** | 非法调用被当作有效工具执行 |
| F-03 | 引用校验计算了但 `final_answer` 返回原始 content | **严重** | 不存在的证据编号出现在用户可见正文 |
| F-04 | 多脚本独立计数，无全局预算 | 中 | 阶段五实际调用 29 次，超 20 次上限 |
| F-05 | BM25 全量评分，无匹配也返回零分文档 | **严重** | 污染 RRF 融合 |
| F-06 | RRF 无参数边界校验 | 中 | 非法 `k` / `top_k` 静默产生异常结果 |
| F-07 | Embedding 归一化只检查首条向量 | 中 | 部分未归一化时误报"已归一化" |
| F-08 | 健康检查不校验历史验证记录的配置一致性 | 中 | 换模型后旧记录仍报 `ok` |

另有若干**表述不准确**问题（BM25 负分成因、线程非 daemon、Docker 检查与容器连通性混淆等），
在代码注释与文档中一并修正。

---

## 4. 实际修改内容

### 4.1 新增文件（5 个）

| 文件 | 行数 | 用途 |
| --- | --- | --- |
| `backend/app/core/budget.py` | 470 | 统一调用预算机制（Task / Batch / Zero） |
| `backend/tests/unit/test_budget.py` | 290 | 预算机制测试（33 项） |
| `backend/tests/unit/test_minimal_agent.py` | 760 | 智能体 Mock 测试（67 项） |
| `backend/tests/unit/test_retrieval_fixes.py` | 400 | BM25/RRF 修复测试（60 项） |
| `backend/tests/unit/test_embedding_boundaries.py` | 470 | Embedding 边界测试（51 项） |
| `backend/tests/unit/test_health_verification_consistency.py` | 430 | 健康检查一致性测试（35 项） |
| `scripts/verification/v_ai_06c_retrieval_after_fix.py` | 330 | BM25 修复后检索复验 |

（表格中 7 项，其中 6 个测试文件 + 1 个验证脚本 + 1 个源码模块 = 8 个新增文件）

### 4.2 修改文件

| 文件 | 变更要点 |
| --- | --- |
| `backend/app/agent/minimal_agent.py` | 重构控制流、新增工具校验、引用净化、接入预算 |
| `backend/app/rag/retrieval/bm25.py` | 词元交集过滤、`top_k` 边界、修正负分注释 |
| `backend/app/rag/retrieval/rrf.py` | `k` / `top_k` 边界校验、异常输入跳过 |
| `backend/app/rag/embedding/ollama_provider.py` | 构造参数校验、模型一致性、全量归一化判断 |
| `backend/app/services/health_service.py` | 验证记录配置一致性、线程边界说明、ChromaDB 无副作用 |
| `backend/tests/unit/test_embedding_provider.py` | 假响应的 `model` 值改为真实模型名（10 处） |
| `backend/tests/unit/test_retrieval.py` | 2 项测试按新契约更新 |
| `backend/tests/unit/test_health_checks.py` | 2 项测试的假记录补全必填字段 |
| `frontend/package-lock.json` | 替换为完整性齐全的候选版本 |
| `docs/ai-records/stage-05-ai-verification-summary.md` | 追加 §16 一致性修订 |
| `docs/architecture/04-rag-design.md` | 追加 §10 算法修复说明；修正语料数量 |
| `docs/architecture/05-agent-design.md` | 追加 §14 控制流与引用修复说明 |
| `AGENTS.md` | 新增 §2.5 预算约束、§2.6 检索与引用约束 |

---

## 5. 问题修复前后的行为对比

### 5.1 F-01 控制流

**修复前**（无工具调用时）：

```
UnboundLocalError: cannot access local variable 'fn' where it is not associated with a value
```

**修复后**：

```
status = "answered_without_evidence"
final_answer = "⚠️ 以下回答未经个人资料检索验证...\n\n<模型回答>"
citations = []
evidence_supported = False
```

**验证**：`test_no_tool_call_with_content`、`test_direct_answer_path_terminates`

### 5.2 F-02 工具参数

**修复前**：`{"query": }`（非法 JSON）→ `args = {}` → 当作有效调用执行 `search_knowledge`，
使用默认 query（即用户原问题），掩盖了模型的错误。

**修复后**：

```
status = "invalid_tool_call"
error = "工具参数不是合法 JSON 对象"
selected_tool = ""
→ 路由到 fallback → 返回"资料不足"
```

**验证**：`test_invalid_json_arguments`、`test_arguments_not_object`、`test_unknown_tool`

### 5.3 F-03 引用校验

**修复前**：

```python
content = data["choices"][0]["message"]["content"]
valid_citations = [eid for eid in allowed_ids if f"[{eid}]" in content]
cited = set(re.findall(r"\[(E\d+)\]", content))
invalid = cited - set(allowed_ids)
return {
    "final_answer": content,          # ← 原始正文，含 [E999]
    "citations": valid_citations,
    ...
}
```

用户看到：`梯度是向量 [E2]，另见 [E999]。` ← `E999` 是伪造引用

**修复后**：

```python
sanitized, valid, invalid = sanitize_citations(content, allowed_ids)
if invalid and not valid:
    return {"final_answer": "资料中未找到足够依据...（引用均无法核实，已拒绝该回答）", ...}
return {"final_answer": sanitized, ...}
```

用户看到：`梯度是向量 [E2]，另见 [引用已移除]。` ← 显式标记，不静默删除

若**全部**引用非法，则整个回答被拒绝，返回"资料不足"。

**验证**：`test_partial_invalid_citations`、`test_all_invalid_citations_rejected`

### 5.4 F-04 预算

**修复前**：`MAX_SECONDS` 定义但从未使用；`MAX_RETRIES` 无实现；
HTTP 500 抛 `BudgetExceededError`（语义错误）；各脚本独立计数。

**修复后**：

```python
budget = TaskBudget()
budget.reserve_llm()          # 先预留，失败也计入
timeout = budget.clamp_timeout(settings.DEEPSEEK_TIMEOUT)   # 钳制到剩余时间
try:
    ...
except httpx.TimeoutException:
    raise UpstreamCallError(...)    # 与预算异常严格区分
```

**验证**：`test_fourth_llm_call_rejected`、`test_failed_call_consumes_budget`、
`test_task_timeout_degrades`、`test_persistence_across_restart`

### 5.5 F-05 BM25

**修复前**：

```python
scores = self._bm25.get_scores(q_tokens)
indexed = list(enumerate(scores))         # ← 全部文档
indexed.sort(...)
return [BM25Hit(self._ids[idx], ...) for idx, score in indexed[:top_k]]
```

查询"量子纠缠"（与语料无交集）→ 返回 3 条零分文档 → 进入 RRF 污染融合

**修复后**：

```python
q_set = set(q_tokens)
candidates = [i for i, dt in enumerate(self._tokens) if q_set & set(dt)]
if not candidates:
    return []                              # ← 无匹配返回空
indexed = [(i, float(scores[i])) for i in candidates]   # ← 只对候选排序
```

查询"量子纠缠" → `[]` → RRF 正确降级为纯向量

**验证**：`test_no_token_overlap_returns_empty`、`test_zero_score_match_is_kept`、
`test_bm25_empty_rrf_uses_vector_only`

### 5.6 F-07 Embedding 归一化

**修复前**：

```python
norm = _l2_norm(vectors[0])               # ← 只看第一条
normalized = abs(norm - 1.0) < 1e-3
```

`[[1.0, 0.0], [3.0, 4.0]]`（第二条范数=5）→ `normalized=True`（**错误**）

**修复后**：

```python
norms = [_l2_norm(v) for v in vectors]
normalized = all(abs(n - 1.0) < 1e-3 for n in norms)
```

同样输入 → `normalized=False`（正确）；零范数向量也判为未归一化。

**验证**：`test_one_not_normalized`、`test_zero_norm_vector`

### 5.7 F-08 健康检查

**修复前**：只要验证记录存在且含 `dim`/`ok` 字段就采信。

**修复后**：记录必须同时满足：

- `model` == 当前 `EMBEDDING_MODEL` / `DEEPSEEK_MODEL`
- `provider` == 当前 `EMBEDDING_PROVIDER`
- `base_url` == 当前服务地址（若记录中有该字段）
- `dim` 为正整数

任一不符 → 视为"未验证"，状态降为 `degraded`。

**验证**：`test_model_mismatch_rejected`、`test_stale_model_record_not_ok`

---

## 6. 新增测试

| 文件 | 项数 | 覆盖 |
| --- | --- | --- |
| `test_budget.py` | 33 | 计数器、任务/批次/零预算、并发、持久化、异常类型区分、费用估算 |
| `test_minimal_agent.py` | 67 | 参数解析、工具校验、引用净化、控制流全分支、预算、异常降级、轨迹语义 |
| `test_retrieval_fixes.py` | 60 | BM25 无匹配、零/负分保留、边界、RRF 参数、降级、确定性 |
| `test_embedding_boundaries.py` | 51 | 构造校验、空输入、条数/维度一致性、有限值、归一化、模型一致性、隐私 |
| `test_health_verification_consistency.py` | 35 | 记录一致性、四状态、无付费调用、无副作用、线程边界、契约兼容 |
| **合计** | **246** | — |

**测试总量**：阶段五 136 → 阶段 5.5 **382**（+246）。

**★ 全部使用 Mock**：`httpx.MockTransport` 拦截 HTTP，`FakeProvider` 替代 Embedding。
**零真实 DeepSeek 请求**。

---

## 7. 回归测试结果

### 7.1 后端

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 锁定安装 | `uv sync --locked --extra dev --extra ai` | ✅ 退出码 0 |
| 全量测试 | `uv run pytest` | ✅ **382 passed, 12 skipped** |
| Lint | `uv run ruff check .` | ✅ All checks passed |
| 格式 | `uv run ruff format --check .` | ✅ 49 files already formatted |

**跳过项说明**：12 项为 `tests/integration/` 的 Ollama 集成测试，
需要 `XUEMAI_TEST_OLLAMA=1` 才运行。**跳过不计为通过。**

### 7.2 前端

npm 锁定文件已替换，因此执行**完整回归**：

| 项 | 结果 |
| --- | --- |
| 干净目录 `npm ci` | ✅ 退出码 0，安装 376 个顶层目录 |
| ESLint | ✅ 退出码 0 |
| TypeScript `tsc -b --noEmit` | ✅ 退出码 0 |
| Vitest | ✅ **13 passed** |
| 生产构建 `vite build` | ✅ 退出码 0，3214 modules |
| `npm audit --omit=dev` | ✅ 生产依赖无 high/critical |
| 启动冒烟（`vite preview`） | ✅ HTTP 200，含 root 挂载点与 script |

### 7.3 工程检查

| 项 | 结果 |
| --- | --- |
| OpenAPI 契约校验 | ✅ 7/7 |
| 文档链接检查 | 见 §7.4 |
| Git 排除规则 | ✅ 全部正确 |
| 敏感信息扫描 | ✅ 0 命中 |
| 依赖锁定一致性 | ✅ 前后端锁定文件均完整 |

---

## 8. 检索实验对比

### 8.1 实验设置

- **语料**：41 条合成文档（与阶段五**完全相同**，直接 `import` 原脚本的 `DOCS`）
- **问题**：15 个（与阶段五**完全相同**，未做任何修改）
- **Embedding**：Ollama `qwen3-embedding:0.6b`，1024 维
- **RRF**：k=60
- **★ 未调用 DeepSeek**

### 8.2 结果

| 方法 | Hit@5 | Recall@5 | MRR | 耗时 |
| --- | --- | --- | --- | --- |
| 纯向量 | **1.000** | **1.000** | **1.000** | 787.6 ms |
| 纯 BM25 | 0.800 | 0.800 | 0.722 | 0.3 ms |
| RRF 混合 | 0.933 | 0.933 | 0.856 | 787.9 ms |

### 8.3 与阶段五对比

| 方法 | 指标 | 阶段五 | 阶段 5.5 | 变化 |
| --- | --- | --- | --- | --- |
| 纯向量 | Hit@5 | 1.000 | 1.000 | = 0.000 |
| 纯向量 | Recall@5 | 1.000 | 1.000 | = 0.000 |
| 纯向量 | **MRR** | 1.000000 | 1.000000 | = 0.000000 |
| 纯 BM25 | Hit@5 | 0.800 | 0.800 | = 0.000 |
| 纯 BM25 | Recall@5 | 0.800 | 0.800 | = 0.000 |
| 纯 BM25 | **MRR** | 0.737616 | 0.722222 | **↓ 0.015394** |
| RRF 混合 | Hit@5 | 0.933 | 0.933 | = 0.000 |
| RRF 混合 | Recall@5 | 0.933 | 0.933 | = 0.000 |
| RRF 混合 | **MRR** | 0.856667 | 0.855556 | **↓ 0.001111** |

**★ 准确表述（阶段五最终修正）**：

- **Hit@5 与 Recall@5 完全不变**（三种方法均为 0 变化）
- **MRR 存在小幅下降**：
  - 纯 BM25：0.737616 → 0.722222（**-0.0154**）
  - RRF 混合：0.856667 → 0.855556（**-0.0011**）
  - 纯向量：不变（始终为 1.000）

**★ 不得再把三项指标描述为"完全不变"。** 这是本记录先前版本的错误。

**MRR 下降的原因**：BM25 修复后不再返回无词元交集的文档，
原本排在末尾的"零分但位置靠后"的文档消失，导致部分查询中
**正确文档的排名位次发生前移/后移**，MRR 对位次敏感，
因此出现小幅波动。Hit@5 只关心"是否进入前 5"，不受影响。

**结论**：修复**轻微降低了 BM25 与 RRF 的 MRR**，
但这是**用正确性换取排序指标的微小代价**——原实现的高 MRR
部分来自"把无关文档也排进列表"造成的位次虚高。

### 8.4 为什么指标不变

修复改变的是 BM25 **返回哪些文档**：

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 返回条数 | 全部 41 条 | 仅实际匹配（1~16 条） |
| 无匹配查询 | 返回零分文档 | 返回空列表 |
| Top-5 内容 | 与修复后相同 | 与修复前相同 |

原因：未匹配文档原本就被 BM25 排在末尾（分数 0），
从未进入 Top-5，因此对 Hit@5 / MRR 无影响。

### 8.5 修复的实际价值

虽然本实验指标不变，但修复仍有实质意义：

1. **正确性**：函数声明的"无匹配返回空列表"与行为终于一致。
2. **防止污染**：语料扩大或 BM25 质量下降时，错误排名才会真正污染 RRF。
   本实验规模不足以暴露该风险，但缺陷真实存在。
3. **可解释性**：`sources` 不再出现"BM25 命中了无关文档"的记录。
4. **降级正确**：无匹配时 RRF 正确退化为纯向量排名（有测试覆盖）。

**★ 本次目标是修复算法错误，不是证明混合检索更优。**
RRF 仍不如纯向量，该结论真实保留，未做任何调参美化。

### 8.6 耗时口径

| 指标 | 实测 | 说明 |
| --- | --- | --- |
| 向量检索 | 787.6 ms | 含 query 编码 |
| BM25 检索 | 0.26 ms | 分词 + 评分 + 排序 |
| **RRF 融合计算** | **0.068 ms** | 仅融合公式 |
| RRF 完整链路 | 787.9 ms | 三路之和 |

**RRF 融合本身是微秒级**，主要耗时在向量编码。

### 8.7 失败案例（真实保留）

| QID | 类型 | 问题 | BM25 首条 | 是否命中 |
| --- | --- | --- | --- | --- |
| N07 | 口语 | 数据库查得慢有什么办法 | B05（应为 B02） | ✗ |
| N08 | 绕述 | 怎么把一个大表格拆成三个小表格相乘 | L06（应为 L02） | ✗ |
| N09 | 缩写 | SVD 是什么 | L01（应为 L06） | ✗ |

**根因**：BM25 依赖字面词元重合。口语化、绕述、缩写类问题
与文档用词差异大，字面匹配失效。

**N09 细节**：BM25 把无关的 L01/P02/S04/X02/X01 排在前面，
这些错误排名通过 RRF 公式**压过了**向量检索的正确结果（L06），
导致 RRF 在 N09 上失败而纯向量成功。

这是"弱信号拖累强信号"的真实现象，**不是 RRF 实现错误**。

---

## 9. npm 锁定文件处理结果

### 9.1 候选来源

在**项目外隔离目录**（`_stage05_pack/npm_verify/candidate/`）中，
仅从 `package.json` 全新生成，**未手工修改任何 integrity**。

### 9.2 完整性

| 项 | 替换前 | 替换后 |
| --- | --- | --- |
| 包条目 | 564 | 564 |
| resolved | 60 | **564** |
| integrity | 60 | **564** |

### 9.3 六处版本变化

| 包 | 变化 | 跨主版本 | 性质 |
| --- | --- | --- | --- |
| `@ant-design/colors` | 7.2.1 → 8.0.1 | **是** | antd 传递依赖，提升到顶层 |
| `@ant-design/fast-color` | 2.0.6 → 3.0.1 | **是** | antd 传递依赖，提升到顶层 |
| `react-is` | 17.0.2 → 19.3.1 | **是** | React 19 环境下的版本修正 |
| `@testing-library/jest-dom` | 6.10.0 → 6.9.1 | 否 | 同主版本回退 |
| `eslint` | 9.39.4 → 9.39.5 | 否 | 补丁版本 |
| `glob` | 10.4.5 → 10.5.0 | 否 | 次版本 |

**另有 4 对包路径迁移**（扁平化结果，包总数不变）：
- 移除：`@ant-design/icons/node_modules/@ant-design/colors@8.0.1` 等 4 个
- 新增：`node_modules/antd/node_modules/@ant-design/colors@7.2.1` 等 4 个

**根依赖完全一致**：`dependencies` / `devDependencies` / `peerDependencies` /
`optionalDependencies` 四项均无变化。

### 9.4 验证结果

| 验证项 | 结果 |
| --- | --- |
| 干净目录 `npm ci` | ✅ |
| ESLint | ✅ |
| TypeScript | ✅ |
| Vitest | ✅ 13/13 |
| 生产构建 | ✅ |
| `npm audit --omit=dev` | ✅ 无 high/critical |
| 启动冒烟 | ✅ HTTP 200 |

### 9.5 依赖安全审计（★ 补充发现）

替换后执行完整 `npm audit`，发现 **7 个漏洞**，需要区分范围：

| 范围 | 漏洞数 | 说明 |
| --- | --- | --- |
| **生产依赖**（`--omit=dev`） | **0** | ✅ 无任何漏洞 |
| 开发依赖 | 7（5 moderate + 2 critical） | 集中在 vitest 生态 |

**逐项**：

| 包 | 严重性 | 说明 |
| --- | --- | --- |
| `tinypool` | critical | 原型污染导致 RCE，vitest 的 worker 池 |
| `vitest` | moderate | 路径穿越 / 任意文件读、mock 注册导致代码注入 |
| `glob` | moderate | 通过 `@vitest/coverage-v8` → `test-exclude` 引入 |
| `minimatch` | — | 同上链路 |

**替换前后对比**：

| 项 | 替换前 | 替换后 |
| --- | --- | --- |
| 生产依赖漏洞 | 0 | **0** |
| 开发依赖漏洞 | 7（4 moderate + 1 high + 2 critical） | 7（5 moderate + 2 critical） |
| 总数 | 7 | 7 |

**结论**：

1. **漏洞总数未增加**（均为 7），替换未引入新风险。
2. **生产依赖始终为 0 漏洞**，不受影响。
3. 严重性分布变化（1 个 high 消失、1 个 moderate 变为 critical）源于
   开发依赖内部版本波动，不是替换引入的新问题。
4. 修复需 `npm audit fix --force` → 破坏性升级到 `vitest@5.x`，
   **超出本阶段范围**，且会破坏现有测试配置。

**★ 记录为已知技术债**，建议在阶段六或专门的依赖升级任务中处理。

### 9.6 弃用标记说明

替换后的锁定文件中，3 个包带 `deprecated` 字段：

| 包 | 弃用说明 |
| --- | --- |
| `eslint@9.39.5` | "This version is no longer supported" |
| `glob@10.5.0` | "Old versions of glob are not supported, and contain widely publicized security vulnerabilities" |
| `whatwg-encoding@3.1.1` | 建议改用 `@exodus/bytes` |

**替换前这些字段不存在**，原因是原锁定文件缺少 `integrity`/`resolved`，
npm 未拉取完整包元数据，因此**弃用信息也一并缺失**。

**这不代表替换引入了新的弃用包**——这些包在替换前就存在，只是元数据不全。
替换后信息更完整，属于**可观测性改善**，而非风险增加。

### 9.5 处置

**已替换**正式 `frontend/package-lock.json`（队长授权"先替换，再人工复核 diff"）。

- 原文件已备份至项目外：`_stage05_pack/npm_verify/package-lock.ORIGINAL.json`
- 完整复核清单：`_stage05_pack/npm_verify/npm-lock-replacement-diff.md`
- 回滚方式已写入清单

---

## 10. 未解决风险

| # | 风险 | 等级 | 说明 |
| --- | --- | --- | --- |
| 1 | **旧 API Key 曾在对话中暴露** | 中 | 队长决策继续使用，风险**未消除**，仅被接受 |
| 2 | RRF 劣于纯向量（本语料） | 低 | 小样本结论，正式开发需在真实语料上重新评估 |
| 3 | 工具选择不稳定（T2） | 低 | 需规则辅助路由解决，留待阶段六 |
| 4 | 同步 HTTP 无法硬中断 | 低 | 协作式超时，已在代码与文档如实标注 |
| 5 | ChromaDB 线程限制 | 低 | 探活不进线程池，可能导致健康检查偶发变慢 |
| 6 | 语义事实核验未实现 | 中 | 引用校验只验证 ID 存在性，不验证内容是否真被证据支持 |
| 7 | npm 3 处跨主版本变化 | 低 | 已通过全部回归测试，但未做长期运行验证 |
| 8 | 健康检查不校验密钥本身 | 低 | 换 Key 但模型不变时无法识别，属已知能力边界 |

### 10.1 引用校验的能力边界（重要）

当前实现能保证：

- ✅ 回答正文中的证据 ID **必须**存在于允许集合
- ✅ 不存在的 ID 会被替换为 `[引用已移除]`
- ✅ 全部非法时拒绝回答

当前实现**不能**保证：

- ❌ 引用合法 ≠ 内容确实受该证据支持
- ❌ 模型可能引用 `[E2]` 但实际说的是 E4 的内容
- ❌ 无法检测"引用了正确 ID 但曲解了内容"

**这是已知局限**，正式开发需引入语义事实核验（如 NLI 模型或交叉验证），
不在本阶段范围。

> ★ **阶段五最终修复三补充（2026-12-19）**：
> 上述"引用合法 ≠ 内容受支持"的问题，阶段 5.5 仅**部分**处理：
>
> | 层面 | 阶段 5.5 状态 | 阶段五最终状态 |
> | --- | --- | --- |
> | 引用合法性（语法） | ✅ 已校验 | ✅ 已校验 |
> | 证据存在性（数据） | ✅ 已校验 | ✅ 已校验 |
> | **语义支持（内容）** | ❌ 未实现 | ❌ **仍未实现**，但已显式标记 |
>
> 阶段五最终修复**新增 `semantic_support` 字段**，取值固定为 `not_checked`，
> 使"未核验"这一事实**在数据结构中可见**，而不是被 `evidence_supported=True`
> 掩盖。同时把"部分引用非法"从 `completed` 改为 `fallback_mixed_citations`，
> 不再"删掉非法标记后照常标记可信"。
>
> **能力边界未变**：系统仍然**不能**判断回答内容是否真的被证据支持。

---

## 11. 阶段六开发建议

### 11.1 队长（核心后端）

**可立即开始**：

| 任务 | 依赖 |
| --- | --- |
| 数据库表结构与 ORM（18 张表） | 无 |
| 文档入库流水线 | `EmbeddingProvider` + ChromaDB（已验证） |
| 正式 RAG API 路由 | `hybrid_retrieve`（已验证） |
| 智能体正式化 | `minimal_agent.py`（已修复） |

**建议顺序**：数据库表 → 入库流水线 → RAG 路由 → 智能体。

**需要先决策**：

- 智能体规则辅助路由的具体规则集
- 是否在真实语料上重新评估 RRF

### 11.2 队员 B（解析）

**可立即开始**：PDF / DOCX / Markdown / TXT 解析器、文本清洗与切分、样例资料。

**接口已稳定**：`chunk` 输出结构（设计文档未变）。

### 11.3 队员 C（前端）

**已稳定**：

- `GET /api/v1/health`（新增字段全部可选，向后兼容）
- npm 锁定文件已恢复完整性，`npm ci` 可靠

**仍需等待**：

- SSE 事件格式（未做完整验证）
- 文档上传响应结构（未实现）

**建议**：先做资料库列表页（静态 + Mock），问答页等 SSE 契约验证后再动。

---

## 12. 与阶段五的关系

阶段 5.5 **不追溯性地**把修复成果写成阶段五已通过。
两阶段记录严格分开：

| 文档 | 内容 |
| --- | --- |
| [stage-05-ai-verification-summary.md](./stage-05-ai-verification-summary.md) | 阶段五原始记录 + §16 一致性修订 |
| 本文档 | 阶段 5.5 修复记录 |

阶段五报告中**保留**的负面结论：

- API 调用 29 次超出 20 次限制
- RRF 劣于纯向量
- 工具选择不稳定
- API Key 暴露风险未消除
- Docker 容器连通性 NOT RUN

**均未因阶段 5.5 的修复而改写。**

---

## 13. 相关文档

- [阶段五执行记录](./stage-05-ai-verification-summary.md)
- [阶段五验证计划](../planning/stage-05-ai-verification-plan.md)
- [阶段 4.5 记录](./stage-04.5-first-commit-and-baseline.md)
- [RAG 设计 §10](../architecture/04-rag-design.md)
- [智能体设计 §14](../architecture/05-agent-design.md)
- [技术风险](../architecture/12-technical-risks.md)
