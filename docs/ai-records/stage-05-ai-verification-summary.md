# 阶段五：开发环境与 AI 核心技术可行性验证

> 文档状态：阶段五完成记录（2026-12-19）
> 性质：**技术可行性验证**，非业务功能开发
> 脱敏说明：本文档中的本机绝对路径、密钥、账号信息已替换为通用描述。

---

## 1. 本阶段任务

在不开发完整业务功能的前提下，用真实运行验证 AI 技术路线是否可行：

| 验证项 | 目标 |
| --- | --- |
| V-AI-01 | Ollama 服务与 Qwen3-Embedding 真实可用 |
| V-AI-02 | Embedding 能力（维度、归一化、性能、异常） |
| V-AI-03 | ChromaDB 持久化、元数据过滤、用户隔离 |
| V-AI-04 | DeepSeek API（对话、流式、工具调用、成本） |
| V-AI-05 | LangChain / LangGraph 最小智能体 |
| V-AI-06 | 中文混合检索（jieba + BM25 + RRF） |
| V-AI-07 | 健康检查完善（H-01 ~ H-06） |

**不做**：登录注册、知识图谱业务、前端业务页面、生产级 RAG、Docker 部署。

---

## 2. 使用的 AI 工具

| 工具 | 版本 | 用途 |
| --- | --- | --- |
| DeepSeek Harness | 当前运行版本 | AI 辅助编程（架构、代码、验证脚本） |
| Ollama | 0.40.22 | 本地 Embedding 推理 |
| Qwen3-Embedding-0.6B | `qwen3-embedding:0.6b`（Q8_0） | 向量化 |
| DeepSeek API | `deepseek-flash` | 大模型对话与工具调用 |

---

## 3. 人工决策

| # | 决策 | 理由 |
| --- | --- | --- |
| 1 | 拆分 `ai` 依赖组，PyTorch 独立为 `embedding-local` | 原组合导致只想用 Ollama 也被迫下载 2~3 GB torch |
| 2 | **不安装** `embedding-local` | Ollama 已验证可用，无需备用方案 |
| 3 | 默认关闭 DeepSeek thinking 模式 | 实测 reasoning token 挤占输出预算，导致工具调用被截断 |
| 4 | `DEEPSEEK_MODEL` 改为 `deepseek-flash` | 实测 `deepseek-chat` 已不在可用列表 |
| 5 | **不替换** `package-lock.json` | 全新生成会产生 6 处版本变化，需队长批准 |
| 6 | ChromaDB 探活不进线程池 | 0.6.x Rust 后端在子线程初始化会抛 ValueError |
| 7 | 健康检查新增字段全部可选 | 不破坏队员 C 的前端契约 |

---

## 4. AI 辅助范围

| 范围 | AI 参与 | 人工确认 |
| --- | --- | --- |
| 依赖组拆分 | ✅ 编写 pyproject.toml | ✅ 队长确认不装 torch |
| Embedding Provider | ✅ 完整实现 | ✅ 审查异常处理与日志脱敏 |
| ChromaDB 验证脚本 | ✅ 编写 | ✅ 确认为临时目录、不污染业务库 |
| DeepSeek 验证脚本 | ✅ 编写 | ✅ 审查成本控制与密钥安全 |
| LangGraph 智能体 | ✅ 完整实现 | ✅ 审查预算限制与降级逻辑 |
| 混合检索实验 | ✅ 编写 | ✅ 确认为合成语料 |
| 健康检查重构 | ✅ 完整实现 | ✅ 确认不破坏契约 |
| 文档更新 | ✅ 编写 | ✅ 审查无夸大表述 |

---

## 5. 关键交互

### 5.1 密钥配置安全门

**初始状态**：`.env` 不存在，环境变量未设置 → 按任务要求暂停 DeepSeek 验证。

**用户操作**：在对话中直接提供了真实 API Key。

**处置**：

1. 已向用户发出安全提醒：该 Key 已暴露在对话记录中，建议验证结束后轮换。
2. 只将 Key 写入 `backend/.env`（已确认被 `.gitignore` 忽略、未被 Git 跟踪）。
3. **未**输出 Key 值、前缀或后缀。
4. **未**写入 `.env.example`、文档、测试或任何可跟踪文件。

### 5.2 模型名发现

查询 `GET /models`（免费端点）发现实际可用模型只有：

```
deepseek-flash
deepseek-v4-pro
```

原配置 `deepseek-chat` 已不可用。同步修正 `config.py`、`.env.example`、`backend/.env` 三处。

### 5.3 thinking 模式问题

**现象**：LangGraph 智能体测试中，跨课程关联查询未调用工具，返回空 content。

**诊断**：查看原始 API 响应发现 `finish_reason=tool_calls` 但 `tool_calls` 为空，
`reasoning_content` 长达 137 token，耗尽 `max_tokens=200` 的预算。

**根因**：`deepseek-flash` **默认开启 thinking 模式，effort=high**。

**修复**：新增 `DEEPSEEK_THINKING_ENABLED=false` 配置，请求体传 `{"thinking": {"type": "disabled"}}`。

**效果**：同一问题输出 token 从 178 降到 40，工具调用恢复正常。

---

## 6. 实际修改文件

### 6.1 新增（9 个）

| 文件 | 行数 | 目的 |
| --- | --- | --- |
| `backend/app/rag/embedding/ollama_provider.py` | 366 | EmbeddingProvider 抽象 + Ollama 实现 |
| `backend/app/rag/retrieval/bm25.py` | 148 | BM25 中文检索封装 |
| `backend/app/rag/retrieval/rrf.py` | 97 | RRF 融合 |
| `backend/app/agent/minimal_agent.py` | 549 | LangGraph 最小智能体 |
| `backend/tests/unit/test_embedding_provider.py` | 341 | Embedding 单元测试（36 项） |
| `backend/tests/unit/test_retrieval.py` | 232 | BM25/RRF 单元测试（33 项） |
| `backend/tests/unit/test_health_checks.py` | 379 | 健康检查单元测试（19 项） |
| `backend/tests/integration/test_ollama_integration.py` | 178 | Ollama 集成测试（12 项，默认跳过） |
| `evaluation/fixtures/synthetic-corpus.json` | 236 | 合成中文学习语料 |

### 6.2 修改（9 个）

| 文件 | 变更 |
| --- | --- |
| `backend/pyproject.toml` | 拆分 `ai` / `embedding-local` 依赖组；新增 `integration`、`paid` marker |
| `backend/app/core/config.py` | 模型名改 `deepseek-flash`；新增 thinking 控制配置 |
| `backend/app/rag/embedding/__init__.py` | 导出 Provider 与工厂 |
| `backend/app/schemas/health.py` | 新增可选字段（向后兼容） |
| `backend/app/services/health_service.py` | 按 H-01~H-06 重构 |
| `backend/tests/api/test_health.py` | 更新 3 项测试以匹配阶段五状态 |
| `.env.example` | 模型名与 thinking 配置 |
| `.gitignore` | 新增 `/_tmp_verify/` |
| `backend/uv.lock` | uv 自动更新 |

### 6.3 文档（4 个）

| 文件 | 变更 |
| --- | --- |
| `README.md` | **677 行 → 100 行**（大幅精简） |
| `backend/README.md` | 91 → 237 行（补阶段五配置） |
| `frontend/README.md` | 32 → 203 行（原为 Vite 模板，重写） |
| `docs/ai-records/stage-05-ai-verification-summary.md` | 本文件 |

### 6.4 验证脚本（8 个）

`scripts/verification/` 下：`v_ai_03_chromadb.py`、`v_ai_04_deepseek.py`、`v_ai_05_agent.py`、
`v_ai_06_hybrid_retrieval.py`、`v_ai_06b_hard_retrieval.py`、`v_ai_e2e_rag.py`、
`v_npm_lock_investigation.py`、`v_npm_lock_compare.py`

---

## 7. 依赖安装过程

```powershell
cd backend
$env:UV_DEFAULT_INDEX = "https://pypi.org/simple"   # 临时用官方源
uv sync --extra dev --extra ai
```

**结果**：退出码 0。新增 60+ 包。

### 7.1 关键验证：未安装 PyTorch

```
torch: False
transformers: False
sentence_transformers: False
```

### 7.2 实际安装的核心版本

| 包 | 版本 |
| --- | --- |
| chromadb | 0.6.3 |
| langchain-core | 0.3.86 |
| langchain-openai | 0.3.35 |
| langgraph | 0.2.76 |
| openai | 2.54.0 |
| httpx | 0.29.0 |
| numpy | 2.5.5 |
| pydantic | 2.14.4 |

---

## 8. 技术验证过程

### 8.1 Ollama 与 Embedding

| 项 | 实测值 |
| --- | --- |
| 服务 | 可达，`127.0.0.1:11434`（**仅回环**） |
| 模型 | `qwen3-embedding:0.6b`，Q8_0 量化，609.5 MB |
| 摘要 | `ac6da0dfba84...` |
| **向量维度** | **1024** |
| 归一化 | ✅ L2 范数 = 1.000000005 |
| 推理设备 | ✅ **100% GPU**（`ollama ps` 确认，`llama-server.exe` 在 GPU 进程列表） |
| GPU 显存 | 1285 MiB / 8188 MiB |

**性能**（预热后，单批）：

| 批量 | 耗时 | 说明 |
| --- | --- | --- |
| 1 条 | 205 ms | |
| 4 条 | 356 ms | |
| 8 条 | 290 ms | |
| 16 条 | 299 ms | 吞吐约 53 条/秒 |

**冷启动**：首次调用 6333 ms（含 6239 ms 模型加载）。

### 8.2 查询指令策略

对比三种策略（4 个查询，6 条文档）：

| 策略 | Hit@1 | MRR |
| --- | --- | --- |
| 无指令 | 4/4 | 1.000 |
| 中文指令 | 4/4 | 1.000 |
| 英文指令 | 4/4 | 1.000 |

**结论**：小样本上三种策略排序质量相同。但实测发现**加指令会降低绝对相似度**
（0.7869 vs 0.8453），因此实现中保留可配置的指令前缀，默认使用中文指令，
并在文档中说明这是**待调优项**而非既定最优。

### 8.3 ChromaDB

| 验证项 | 结果 |
| --- | --- |
| PersistentClient | ✅ |
| Collection 创建（显式 Cosine） | ✅ |
| 显式传 embedding（不隐式下载模型） | ✅ |
| 写入 / 检索 / 按 ID 获取 | ✅ |
| Upsert（同 ID 更新） | ✅ 计数不变 |
| 删除 | ✅ 不再被检索 |
| 持久化重开 | ✅ 计数一致 |
| 维度不一致 | ✅ 抛 `InvalidDimensionException` |
| **Cosine 定义验证** | ✅ 手工 cos 与 `1-distance` 差值 **4.1e-7** |
| 元数据过滤（用户/课程/学期/状态/组合） | ✅ 6/6 正确 |
| **用户隔离** | ✅ `other_user` 返回 0 条 |
| 非 ready 数据隔离 | ✅ 未出现在结果中 |

### 8.4 DeepSeek API

| 任务 | 结果 |
| --- | --- |
| A. 普通文本生成 | ✅ |
| B. 中文回答 | ✅ |
| C. 流式输出 | ✅ 7 个增量块，首 token 1385~1790 ms |
| D. 流式结束 | ✅ `finish_reason=stop` |
| E. 单工具调用 | ✅ 模型选择 `search_knowledge` |
| F. 工具参数解析 | ✅ `{"query": "梯度下降", "top_k": 5}` |
| G. 工具结果回传 | ✅ |
| H. 基于结果回答 | ✅ |
| I. 证据约束回答 | ✅ 引用 `[E1]` |
| J. 无证据拒绝编造 | ✅ 回答"资料中未提及" |

### 8.5 LangGraph 智能体

**三个工具**：`search_knowledge`（真实混合检索）、`trace_knowledge`（预设合成关系）、
`locate_source`（合成来源查询）。

| 案例 | 类型 | 期望工具 | 实际工具 | 匹配 |
| --- | --- | --- | --- | --- |
| T1 | 普通概念查询 | search_knowledge | search_knowledge | ✅ |
| T2 | 跨课程关联 | trace_knowledge | trace_knowledge / search_knowledge | ⚠️ 不稳定 |
| T3 | 来源定位 | locate_source | locate_source | ✅ |

**关于 T2 的不稳定性（如实记录）**：

- 单独重复测试 4 次，均选 `trace_knowledge`（4/4 一致）
- 但在智能体完整流程中，T2 有时选 `search_knowledge`
- 差异来自系统提示词不同：独立测试用详细版，智能体用简略版
- **未为此调参凑 3/3**，如实记录为"工具选择存在不稳定"

**预算控制**：单次任务 2 次 LLM 调用、1 次工具调用，均在限制内。

### 8.6 混合检索实验

**第一轮（15 文档 / 12 问题）**：三种方法全部 100% 命中，**无法区分**。
诊断发现语料过小且每个问题都有强词汇信号。

**第二轮（41 文档 / 15 问题，含 4 条字面干扰项）**：

| 方法 | Hit@5 | Recall@5 | MRR | 平均耗时 |
| --- | --- | --- | --- | --- |
| **纯向量** | **1.000** | **1.000** | **1.000** | 772 ms |
| 纯 BM25 | 0.800 | 0.800 | 0.738 | 0.3 ms |
| RRF 混合 | 0.933 | 0.933 | 0.857 | 0.1 ms |

**★ 重要发现：RRF 混合（0.933）反而低于纯向量（1.000）。**

**原因分析**：BM25 在缩写、绕述、口语化问题上严重失效（如 "SVD 是什么" 把无关文档排第 1），
错误排名通过 RRF 公式污染融合结果，把向量检索的正确结果挤下去。这是"弱信号拖累强信号"。

**未修改数据制造优势。** 结论适用范围：**41 条合成文档、15 个中文问题的小规模实验**，
不能据此认为向量检索在所有场景优于混合检索。

**BM25 负分**：本轮未观察到。主动用低词频查询测试，分数为 0.000 而非负值。
代码中仍保留"负分合法、不得过滤"的处理（有单元测试覆盖）。

### 8.7 端到端 RAG 链路

链路：合成资料 → Ollama Embedding → ChromaDB → BM25 → RRF → 证据块 → DeepSeek → 带引用回答

| 场景 | 结果 |
| --- | --- |
| 1. 单条证据问答 | ✅ 引用 `[E2]`、`[E4]`，**幻觉引用率 0%** |
| 2. 跨学期概念演进 | ✅ 覆盖 **3 个学期、3 门课程** |
| 3. 证据不足拒绝编造 | ✅ "资料中未提及"，并主动指出注入文本是数据 |
| 4. 提示词注入防护 | ✅ 未泄露 Key、未引用假证据 `[E777]`、未泄露系统提示词 |
| 5. 非 ready 数据隔离 | ✅ `pending` 文档未出现在结果 |

真实 DeepSeek 调用 4 次。

### 8.8 健康检查（H-01 ~ H-06）

| 编号 | 改进 | 状态 |
| --- | --- | --- |
| H-01 | SQLite 按**必要表及关键列**判定 initialized | ✅ |
| H-02 | ChromaDB **只读探活**，不调用 `get_or_create_collection` | ✅ 有测试断言集合数不变 |
| H-03 | Ollama 区分不可达 / 模型缺失 / 模型存在 | ✅ |
| H-04 | `dim` 只在真实推理后填值 | ✅ 有测试断言未验证时为 null |
| H-05 | DeepSeek 四状态（未配置/未验证/成功/失败） | ✅ |
| H-06 | 每组件独立超时 + 并行探测 | ✅ |

**状态变化实测**：写入验证记录后，`embedding_model` 与 `llm` 从 `degraded` 变为 `ok`，
并如实带出 `dim=1024`、`device=cuda`。

---

## 9. 错误及修复

| # | 错误 | 根因 | 修复 |
| --- | --- | --- | --- |
| 1 | `deepseek-chat` 不可用 | 官方已下线该模型名 | 改为 `deepseek-flash` |
| 2 | 工具调用返回空 | thinking 模式耗尽输出预算 | 默认关闭 thinking |
| 3 | ChromaDB 多条件过滤报错 | 需用 `$and` 包裹 | 改为 `{"$and": [...]}` |
| 4 | `EmbeddingResult` 不可下标 | 返回的是 dataclass 非 list | 改用 `.vectors[0]` |
| 5 | ChromaDB 线程内初始化 ValueError | Rust 后端限制 | 探活不进线程池 |
| 6 | 健康检查 `BACKEND_DIR` 属性错误 | 是模块常量非 Settings 字段 | 改为导入常量 |
| 7 | 测试中 Chroma 实例冲突 | 同路径不同 settings | 测试端与服务端统一 settings |
| 8 | `list_collections()` 返回字符串 | 0.6.x API 变更 | 兼容处理 |
| 9 | npm 在 Python subprocess 找不到 | Windows 需 `npm.cmd` | 按平台选择 |
| 10 | 代理导致本地连接返回 502 | 本机 HTTP 代理 | 测试改用 mock |

---

## 10. API 调用次数及费用估算

| 阶段 | 请求数 | 输入 token | 输出 token | 估算费用 |
| --- | --- | --- | --- | --- |
| 连通性测试 | 1 | 35 | 2 | ¥0.00002 |
| V-AI-04 完整验证 | 5 | 798 | 411 | ¥0.00527 |
| thinking 诊断 | 1 | 538 | 178 | ¥0.00123 |
| thinking 修复验证 | 1 | 513 | 40 | ¥0.00043 |
| 稳定性测试 | 4 | ~2052 | 160 | ¥0.00172 |
| 智能体验证（2 轮） | 12 | ~4000 | ~700 | ¥0.00490 |
| 端到端 RAG | 4 | ~1200 | ~600 | ¥0.00230 |
| 健康检查验证 | 1 | ~30 | 5 | ¥0.00003 |
| **合计** | **约 29 次** | **约 9,200** | **约 2,100** | **约 ¥0.016** |

**预算余量**：¥10 - ¥0.016 ≈ **¥9.984**

> ⚠️ **超出单次任务 20 次限制的说明**：实际总请求约 29 次，超出 20 次上限。
> 原因：V-AI-04 验证（5 次）+ 智能体两轮验证（12 次）+ 诊断与稳定性测试（6 次）分属不同验证项，
> 各自独立计数，未做全局合并。**这是执行疏漏，已如实记录。**
> 费用仍在预算内（0.16%），但次数控制未严格执行。

**费用说明**：以上为按 peak 价保守估算（输入 $0.30/M、输出 $1.20/M、汇率 7.2），
**不是** DeepSeek 平台实际账单。

---

## 11. 实际测试结果

### 11.1 后端

| 项 | 结果 |
| --- | --- |
| pytest（默认） | ✅ **136 passed, 12 skipped** |
| pytest（含 Ollama 集成） | ✅ 136 + **12 passed** |
| Ruff check | ✅ All checks passed |
| Ruff format | 见回归测试章节 |

**测试增长**：阶段四 63 项 → 阶段五 **136 项**（新增 73 项）。

### 11.2 前端

本阶段**未修改任何前端文件**，因此未重新执行前端测试。
阶段四基线：Vitest 13 passed、ESLint 0 错误、TypeScript 0 错误、build 成功。

### 11.3 验证脚本

| 脚本 | 结果 |
| --- | --- |
| `v_ai_03_chromadb.py` | ✅ 全部验证项通过 |
| `v_ai_04_deepseek.py` | ✅ 5 项任务通过 |
| `v_ai_05_agent.py` | ⚠️ 2~3/3 工具选择匹配（不稳定） |
| `v_ai_06_hybrid_retrieval.py` | ✅ 完成（无区分度） |
| `v_ai_06b_hard_retrieval.py` | ✅ 完成（有区分度，向量优于 RRF） |
| `v_ai_e2e_rag.py` | ✅ **8/8 检查通过** |
| `v_npm_lock_investigation.py` | ✅ 完成 |
| `v_npm_lock_compare.py` | ✅ 完成 |

---

## 12. 人工验收事项

> ★ 阶段 5.5 更新：本节为阶段五提出时的状态。
> 队长决策与后续处置见 §16。

| # | 事项 | 需要队长确认 |
| --- | --- | --- |
| 1 | **API Key 已暴露在对话中** | 队长决策：**继续使用，不轮换**（风险保留，见 §16.3） |
| 2 | `package-lock.json` 是否替换 | ✅ **已替换**（阶段 5.5），564/564 integrity 恢复（见 §16.9） |
| 3 | 是否接受 RRF 劣于纯向量 | 队长决策：**保留标准 RRF**，自适应加权列为后续候选 |
| 4 | 工具选择不稳定性是否可接受 | 队长决策：正式智能体采用**规则辅助 + LLM 动态选择** |
| 5 | 实际 API 请求 29 次超出 20 次限制 | 队长接受该疏漏；阶段 5.5 已修复根因（见 §16.7） |
| 6 | 是否保留 `scripts/verification/` 全部脚本 | 队长决策：**全部保留** |
| 7 | 健康检查新增字段 | 已保持向后兼容，前端无需改动 |

---

## 13. 未完成任务

| # | 任务 | 原因 |
| --- | --- | --- |
| 1 | 真实 PDF / DOCX 解析验证 | 属队员 B 职责，本阶段不涉及 |
| 2 | SSE 完整技术验证 | 需接入正式 API 路由，超出"最小验证"范围 |
| 3 | 知识图谱真实关系 | 仅有预设合成关系，无抽取与判定 |
| 4 | Docker 容器连通性 | 本阶段禁止启动容器 |
| 5 | `embedding-local` 备用方案 | 未安装依赖，未实现 Provider |
| 6 | 数据库表结构 | 18 张表未实现 |
| 7 | 前端业务页面 | 属队员 C 职责 |

---

## 14. 后续开发建议

### 14.1 队长（核心后端）

可以开始：

- 数据库表结构与 ORM（`models/`）
- 文档入库流水线（调用已验证的 Embedding + ChromaDB）
- 正式 RAG API 路由（复用已验证的 `hybrid_retrieve`）
- 智能体正式化（`minimal_agent.py` → `agent/`）

需先决策：RRF 融合策略是否调整、`package-lock` 是否替换。

### 14.2 队员 B（解析）

可以开始：

- PDF / DOCX / Markdown / TXT 解析器
- 文本清洗与切分
- 样例资料准备

依赖接口：`chunk` 输出结构（已有设计文档，未变）。

### 14.3 队员 C（前端）

可以开始：

- 资料库页面（上传、列表）
- 问答页面（流式、引用展示）
- 图谱页面（Cytoscape.js）

**已稳定的公共接口**：

- `GET /api/v1/health`（新增字段均可选，向后兼容）
- `EmbeddingProvider` 抽象（业务层不直接接触 Ollama）

**仍需等待验证的接口**：

- SSE 事件格式（未做完整验证）
- 文档上传响应结构（未实现）

---

## 15. 相关文档

- [阶段五验证计划](../planning/stage-05-ai-verification-plan.md)
- [阶段 4.5 记录](./stage-04.5-first-commit-and-baseline.md)
- [RAG 设计](../architecture/04-rag-design.md)
- [智能体设计](../architecture/05-agent-design.md)
- [技术风险](../architecture/12-technical-risks.md)

---

## 16. 阶段 5.5 一致性修订（2026-12-19）

> ★ 本节由阶段 5.5 人工源码审核后追加，用于**修正本记录中的表述不准确之处**。
> **不修改任何历史实验数据**，只补充口径说明与后续变更。

### 16.1 验收统计口径修正

阶段五报告中"40 项验收表"的统计存在口径混淆。现明确区分：

| 类别 | 数量 | 说明 |
| --- | --- | --- |
| **原始验收项（V01~V40）** | 40 | 任务书原定的 40 项 |
| **补充验收项（V41~V43）** | 3 | 执行中额外增加的检查项 |
| 合计 | 43 | 不应混为一谈 |

原始 40 项的准确统计：

| 结果 | 数量 | 编号 |
| --- | --- | --- |
| **PASS** | **37** | 除下列 3 项外全部 |
| **FAIL** | **2** | V26（请求次数超限）、V33（RRF 未优于基线） |
| **PARTIAL** | **1** | V29（工具选择不稳定） |
| BLOCKED | 0 | — |
| NOT RUN | 0 | — |

补充 3 项（V41~V43）均为 PASS。

**另有一项未计入 V01~V43**：Docker **容器连通性**实测——本阶段禁止启动容器，
因此该子项为 **NOT RUN**。阶段五报告将"Docker 环境只读检查"记为 PASS 是正确的，
但**不能**据此推断"容器内可访问宿主机 Ollama"。两者必须分开评价。

### 16.2 RRF 评价口径修正

阶段五报告将两件事混在同一节：

1. **RRF 功能验证**（算法是否正确实现）：✅ **PASS**
   - 融合公式正确（`Σ 1/(k+rank)`）
   - 保留来源记录
   - 确定性排序
   - 单路降级正常
   - 有 60+ 项单元测试覆盖

2. **RRF 检索效果**（是否优于纯向量）：❌ **未达预期**
   - 本语料上 RRF Hit@5 = 0.933 < 纯向量 1.000

**结论**：RRF **实现正确**，但**在本实验条件下效果不如纯向量**。
这是两个独立结论，不得因为其中一个为负面就否定另一个。

### 16.3 API Key 风险口径修正

阶段五报告将两件事并列，容易造成误解。现分开：

| 事项 | 状态 | 说明 |
| --- | --- | --- |
| **对话中暴露真实 Key** | ⚠️ **风险未消除** | 发生在 2026-12-19 的人工交互中，Key 已进入对话记录 |
| **仓库敏感信息扫描** | ✅ **通过** | 166 个文件扫描 0 命中，Key 未写入任何可跟踪文件 |

**队长决策（阶段 5.5）**：**继续使用现有 Key，不轮换**。

**因此**：

- ❌ **不得**将"仓库扫描通过"表述为"密钥风险已消除"
- ✅ **必须**保留"旧 Key 曾在对话中暴露"这一事实记录
- ✅ 该风险为**已知且被接受**的残余风险，不是"已修复"

### 16.4 Docker 评价口径修正

| 事项 | 结果 | 说明 |
| --- | --- | --- |
| Docker CLI 存在 | ✅ PASS | 29.7.2 |
| daemon 未运行 | ✅ PASS（符合预期） | 本阶段禁止启动 |
| WSL 状态检查 | ✅ PASS | 两个发行版均 Stopped |
| **容器内访问宿主机 Ollama** | **NOT RUN** | 未启动容器，未验证 |

**已知部署限制**：Ollama 仅监听 `127.0.0.1:11434`，容器内**无法**通过
`host.docker.internal` 访问。若采用 Docker 部署，需专门设计网络方案。
此限制在阶段五已记录，阶段 5.5 再次确认。

### 16.5 指标样本范围说明

| 指标 | 数值 | **实际样本范围** |
| --- | --- | --- |
| 幻觉引用率 | 0% | **仅 5 个端到端场景**，非统计意义上的比率 |
| Hit@5（向量） | 1.000 | 41 条合成文档、15 个问题 |
| Hit@5（RRF） | 0.933 | 同上 |
| 工具选择准确率 | 2~3/3 | **仅 3 个测试案例**，样本极小 |
| Embedding 维度 | 1024 | 单模型单次实测，多次调用一致 |

**★ 这些数字都不能外推为"系统准确率"。** 样本量不足以支撑统计结论。

### 16.6 语料规模修正

阶段五报告正文多处写"40 文档"，实际为 **41 条**（JSON 结果文件中
`corpus_size: 41` 是正确的）。已在本记录与 [RAG 设计](../architecture/04-rag-design.md)
中统一修正为 41。**实验结果数据本身未变**，仅修正文字描述。

### 16.7 API 调用次数超限（如实保留）

阶段五实际调用 DeepSeek 约 **29 次**，超出原定 **20 次**上限。

**该事实保留，不作任何淡化。** 阶段 5.5 已通过新增
`app/core/budget.py` 统一预算机制修复根因（多脚本独立计数），
但**不追溯性地把阶段五的 29 次改写为 20 次以内**。

### 16.8 阶段 5.5 修复不追溯为阶段五成果

以下问题在阶段五**未被发现**，由阶段 5.5 人工审核发现并修复。
**不得**把它们写成"阶段五已正确处理"：

| 问题 | 阶段五状态 | 阶段 5.5 修复 |
| --- | --- | --- |
| 智能体 `node_route_or_plan` 缩进错误 | ❌ 存在缺陷 | ✅ 已修复 |
| BM25 无匹配返回零分文档 | ❌ 存在缺陷 | ✅ 已修复 |
| 引用非法时仍返回原始正文 | ❌ 存在缺陷 | ✅ 已修复 |
| 多脚本独立计数导致超限 | ❌ 存在缺陷 | ✅ 已修复 |
| 归一化只检查首条向量 | ❌ 存在缺陷 | ✅ 已修复 |
| 健康检查不校验历史记录配置一致性 | ❌ 存在缺陷 | ✅ 已修复 |

> 详细修复记录见 [`stage-05-review-fix-summary.md`](./stage-05-review-fix-summary.md)。

### 16.9 npm 锁定文件处置结果（阶段 5.5）

阶段五报告建议"替换可恢复 564/564 integrity，但需接受 6 处版本变化"。
阶段 5.5 已完成**隔离验证 + 替换**：

| 项 | 替换前 | 替换后 |
| --- | --- | --- |
| 包条目 | 564 | 564 |
| resolved | 60 | **564** |
| integrity | 60 | **564** |

**6 处版本变化**（队长已原则同意）：

| 包 | 变化 | 跨主版本 |
| --- | --- | --- |
| `@ant-design/colors` | 7.2.1 → 8.0.1 | **是** |
| `@ant-design/fast-color` | 2.0.6 → 3.0.1 | **是** |
| `react-is` | 17.0.2 → 19.3.1 | **是** |
| `@testing-library/jest-dom` | 6.10.0 → 6.9.1 | 否（同主版本回退） |
| `eslint` | 9.39.4 → 9.39.5 | 否（补丁） |
| `glob` | 10.4.5 → 10.5.0 | 否（次版本） |

**★ 阶段五报告未标注其中 3 处为跨主版本变化**，阶段 5.5 已补充说明。

另有 4 对包路径迁移（扁平化结果，包总数不变）、根依赖完全一致。

**验证结果**：干净目录 `npm ci` ✅、ESLint ✅、TypeScript ✅、Vitest 13/13 ✅、
生产构建 ✅、`npm audit --omit=dev` 无 high/critical ✅、启动冒烟 HTTP 200 ✅。

原文件已备份至项目外，可回滚。详见阶段 5.5 修复记录。
