# 阶段五 AI 环境验证计划

> 文档状态：**计划**（阶段四产物）
> 创建日期：2026-12-19
> 执行阶段：**阶段五**（尚未开始）
> 负责人：队长

---

## 0. 本文档的定位

**这是验证计划，不是验证结果。**

| 项 | 状态 |
| --- | --- |
| 计划是否完成 | ✅ 是（本文档） |
| 验证是否执行 | ❌ **完全未执行** |
| 是否有任何实测数据 | ❌ **无** |

**禁止**引用本文档中的任何"预期值"作为"实测结果"。

---

## 1. 环境基线（阶段四已确认）

| 项 | 实测值 | 确认方式 |
| --- | --- | --- |
| 操作系统 | Windows（版本待记录） | 系统信息 |
| Python | **3.12.10** | `python --version` |
| Python 路径 | `<Python 安装目录>\python.exe`（已脱敏） | `Get-Command python` |
| Node.js | **v24.16.0** | `node --version` |
| npm | **11.17.0** | `npm --version` |
| uv | **0.14.0** | `uv --version` |
| GPU | **NVIDIA GeForce RTX 4060 Laptop GPU** | `nvidia-smi` |
| 显存 | **8188 MiB（约 8 GB）** | `nvidia-smi` |
| 驱动版本 | **616.56** | `nvidia-smi` |
| Ollama | **0.40.22** | `ollama --version` |
| Ollama 服务 | `http://127.0.0.1:11434` **可访问** | `GET /api/version` |
| Embedding 模型 | **`qwen3-embedding:0.6b`** | `ollama list` |
| 模型体积 | **639 MB**（639150858 B） | `ollama list` |
| 量化方式 | **Q8_0** | `ollama show` |
| 模型声明的维度 | **1024** | `ollama show`（**非实测**） |
| 模型声明的上下文长度 | 32768 | `ollama show` |
| 磁盘可用 | **329.2 GB**（D 盘） | — |
| Docker CLI | 29.7.2 | `docker --version` |
| Docker daemon | ❌ **未运行** | 连接失败 |

> **★ 重要区分**：
> - "模型已部署" = ✅ 事实（`ollama list` 可见）
> - "模型维度为 1024" = ⚠️ 模型元信息**声明值**，**未经项目侧实测**
> - "模型调用能力已验证" = ❌ **未验证**

---

## 2. 验证任务清单

| 编号 | 验证项 | 优先级 | 阻塞后续 | 预计耗时 |
| --- | --- | --- | --- | --- |
| **V-AI-01** | PyTorch / CUDA 可用性 | P1 | 仅阻塞备选方案 | 1 h |
| **V-AI-02** | Qwen3-Embedding-0.6B（**Ollama 优先**） | **P0** | **阻塞入库与检索** | 2 h |
| **V-AI-03** | ChromaDB 可用性 | **P0** | **阻塞向量存储** | 1 h |
| **V-AI-04** | DeepSeek API 连通性 | **P0** | **阻塞问答** | 1 h |
| **V-AI-05** | LangChain / LangGraph 可用性 | **P0** | **阻塞智能体** | 1.5 h |
| **V-AI-06** | 混合检索端到端 | **P0** | **阻塞核心链路** | 2 h |
| **V-AI-07** | 健康检查改进（H-01~H-06） | **P0** | 不阻塞功能，但影响可观测性 | 1.5 h |

**总预计**：10 h

---

## 3. V-AI-01：PyTorch / CUDA 可用性

> **优先级**：P1（仅当 Ollama 方案失败时才需要）

### 3.1 验证目标

确认是否能在**当前环境**（Windows + Python 3.12.10 + RTX 4060 + 驱动 616.56）安装可用的 PyTorch + CUDA。

### 3.2 ★ 不得只凭显卡型号猜测

**错误做法**：

| 错误推理 | 为什么错 |
| --- | --- |
| "有 RTX 4060 就一定能用 CUDA" | 驱动版本、CUDA 版本、PyTorch 编译版本必须匹配 |
| "装最新 PyTorch 就行" | 最新版可能不支持当前 CUDA 驱动 |
| "pip install torch 会自动配好" | 默认装的是 CPU 版或特定 CUDA 版，不一定匹配 |

**正确做法**：按实际环境逐步验证。

### 3.3 验证步骤

```powershell
# 步骤 1：确认驱动支持的 CUDA 版本
nvidia-smi
# 记录右上角 "CUDA Version: XX.X"（这是驱动支持的最高版本）

# 步骤 2：确认 Python 版本
python --version   # 应为 3.12.10

# 步骤 3：查询 PyTorch 官方对应版本
# 访问 https://pytorch.org/get-started/locally/
# 选择：Windows / pip / Python / 对应 CUDA 版本
# 记录官方给出的安装命令

# 步骤 4：安装（★ 需队长授权，会下载 2~3 GB）
# 不在阶段四执行，此处仅记录命令模板
uv pip install torch --index-url https://download.pytorch.org/whl/cu121

# 步骤 5：验证
python -c "import torch; print('torch:', torch.__version__); print('cuda available:', torch.cuda.is_available()); print('device:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'N/A')"
```

### 3.4 判定标准

| 结果 | 判定 | 后续动作 |
| --- | --- | --- |
| `cuda available: True` 且能分配张量 | ✅ 通过 | 备选方案可用 |
| `cuda available: False` | ⚠️ 部分通过 | 只能用 CPU，性能大幅下降 |
| 安装失败 / 导入报错 | ❌ 失败 | 放弃该备选，依赖 Ollama |

### 3.5 记录要求

必须记录：

- `nvidia-smi` 输出的 CUDA Version
- 实际安装的 torch 版本与 CUDA 版本（如 `2.x.x+cu121`）
- `torch.cuda.is_available()` 的实际返回值
- 一次实际张量运算的耗时（CPU vs GPU）

### 3.6 风险

| 风险 | 应对 |
| --- | --- |
| 下载 2~3 GB 耗时 | 用国内镜像或离线包 |
| 版本不匹配导致 DLL 错误 | 严格按官网命令安装 |
| 与已有环境冲突 | 在独立 venv 中测试 |

---

## 4. V-AI-02：Qwen3-Embedding-0.6B（★ Ollama 优先）

> **优先级**：**P0**（最高）
> **这是阶段五最关键的验证项**

### 4.1 验证目标

确认能通过 **Ollama HTTP API** 稳定调用 `qwen3-embedding:0.6b`，并取得所有必要参数。

### 4.2 验证项清单

| # | 验证项 | 方法 | 通过标准 |
| --- | --- | --- | --- |
| **E-01** | 服务连通性 | `GET /api/version` | 返回 200 + 版本号 |
| **E-02** | 模型存在性 | `GET /api/tags` 或 `ollama list` | 列表中含 `qwen3-embedding:0.6b` |
| **E-03** | **实际向量维度** | `POST /api/embed` 后取 `len(embeddings[0])` | **记录实际值**（不假设 1024） |
| **E-04** | 单条编码 | 编码 1 条短文本 | 返回 1 个向量，无错误 |
| **E-05** | 批量编码 | 编码 16 条文本 | 返回 16 个向量 |
| **E-06** | 批量一致性 | 单条 vs 批量的同一文本向量 | 完全相同（或差异 < 1e-6） |
| **E-07** | **归一化状态** | 计算向量 L2 范数 | 记录是否已归一化（范数≈1 或 ≠1） |
| **E-08** | 查询指令支持 | 加/不加 `Instruct: ...\nQuery: ...` 前缀对比 | 记录是否报错、效果差异 |
| **E-09** | GPU 使用 | `nvidia-smi` 观察编码时显存占用 | 记录是否使用 GPU |
| **E-10** | CPU 降级 | 停用 GPU 或设置 `OLLAMA_NUM_GPU=0` | 仍能返回结果（慢） |
| **E-11** | batch 大小影响 | 测试 8 / 16 / 32 / 64 | 记录耗时与是否 OOM |
| **E-12** | 中文效果 | 编码中文查询与中文文档，算相似度 | 语义相近的相似度应更高 |
| **E-13** | 英文效果 | 同上，英文 | 记录跨语言相似度 |
| **E-14** | 中英跨语言 | 中文查询 vs 英文文档 | 记录相似度（Qwen3 支持多语言） |
| **E-15** | 超长文本 | 输入 8000 字符 | 记录是否截断、是否报错 |
| **E-16** | 空文本 | 输入 `""` | 记录行为（报错 or 返回零向量） |
| **E-17** | 并发表现 | 2 个并发请求 | 记录是否排队、是否 OOM |
| **E-18** | 首次调用延迟 | 冷启动后第一次编码 | 记录秒数（含模型加载） |
| **E-19** | 稳态延迟 | 连续 100 次单条编码 | 记录 P50 / P95 |
| **E-20** | 吞吐量 | 批量编码 1000 条 | 记录 chunk/s |

### 4.3 验证脚本（骨架）

```python
"""V-AI-02 Ollama Embedding 验证脚本（骨架，阶段五实现）。"""

import asyncio
import time

import httpx

OLLAMA = "http://127.0.0.1:11434"
MODEL = "qwen3-embedding:0.6b"


async def e01_version() -> str:
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(f"{OLLAMA}/api/version")
        resp.raise_for_status()
        return resp.json()["version"]


async def e03_dimension() -> int:
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{OLLAMA}/api/embed",
            json={"model": MODEL, "input": ["测试文本"]},
        )
        resp.raise_for_status()
        vectors = resp.json()["embeddings"]
        return len(vectors[0])


async def e07_normalization() -> float:
    """返回 L2 范数。≈1 表示已归一化。"""
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{OLLAMA}/api/embed",
            json={"model": MODEL, "input": ["归一化测试"]},
        )
        vec = resp.json()["embeddings"][0]
        return sum(x * x for x in vec) ** 0.5


# ... E-04 ~ E-20 同理
```

> **注意**：以上为骨架示意，**阶段四未执行**。

### 4.4 ★ 维度处理规则

| 规则 | 说明 |
| --- | --- |
| 必须实测 | E-03 得到的值才是唯一可信来源 |
| 不得硬编码 | 代码中不得出现 `1024` 作为维度常量 |
| 写入配置 | 实测后写入 `.env` 的 `EMBEDDING_DIM` |
| 与 Chroma 比对 | 若 collection 已有向量，维度不一致须明确报错 |
| 健康检查上报 | 未实测时 `dim: null` |

### 4.5 失败应对

| 失败情况 | 应对 |
| --- | --- |
| Ollama 服务未启动 | 启动 `ollama serve`；加入启动自检 |
| 模型不存在 | `ollama pull qwen3-embedding:0.6b` |
| 显存不足 | 减小 batch；或 `OLLAMA_NUM_GPU=0` 用 CPU |
| 单条延迟 > 500 ms | 记录；评估是否切换 SentenceTransformers |
| 吞吐 < 50 chunk/s | 同上 |
| 指令前缀报错 | 关闭前缀（置空 `EMBEDDING_QUERY_INSTRUCTION`） |
| 完全不可用 | 切换 `EMBEDDING_PROVIDER=sentence_transformers`，转 V-AI-01 |

---

## 5. V-AI-03：ChromaDB 可用性

### 5.1 验证项

| # | 验证项 | 通过标准 |
| --- | --- | --- |
| C-01 | 安装成功 | `import chromadb` 无错误 |
| C-02 | 持久化目录创建 | `PersistentClient(path=...)` 成功 |
| C-03 | Collection 创建 | `get_or_create_collection` 成功 |
| C-04 | 写入向量 | `add()` 成功，`count()` 增加 |
| C-05 | 维度自适应 | 首次写入后 collection 维度与向量一致 |
| C-06 | metadata 过滤 | `where={"user_id": ...}` 生效 |
| C-07 | 多条件过滤 | `$and` 组合生效 |
| C-08 | 查询 Top-K | `query()` 返回 k 条 |
| C-09 | 距离度量 | 确认默认度量（l2 / cosine / ip） |
| C-10 | 持久化验证 | 重启进程后数据仍在 |
| C-11 | 删除 | `delete(ids=...)` 生效 |
| C-12 | 万级数据性能 | 写入 1 万条后查询耗时 |
| C-13 | 维度不匹配行为 | 写入错误维度时的报错信息 |

### 5.2 关键风险

| 风险 | 说明 |
| --- | --- |
| 维度锁定 | Collection 首次写入后维度固定，换模型需重建 |
| 默认度量 | 默认可能是 L2 而非 cosine，须确认 |
| Windows 路径 | 含中文/空格的路径可能有问题 |
| 版本兼容 | chromadb 与 Python 3.12 的兼容性 |

---

## 6. V-AI-04：DeepSeek API 连通性

### 6.1 前置条件

| 项 | 要求 |
| --- | --- |
| API Key | 队长提供（**不得写入代码或提交**） |
| 网络 | 能访问 `api.deepseek.com` |
| 费用 | 已充值或有免费额度 |

### 6.2 验证项

| # | 验证项 | 通过标准 |
| --- | --- | --- |
| D-01 | 基础连通 | `POST /chat/completions` 返回 200 |
| D-02 | 认证 | Key 有效，不返回 401 |
| D-03 | 模型可用 | `deepseek-chat` 可调用 |
| D-04 | **流式输出** | `stream=true` 能逐块接收 |
| D-05 | **工具调用（Function Calling）** | 能返回 `tool_calls` |
| D-06 | 多轮工具调用 | 工具结果回传后能继续 |
| D-07 | JSON 模式 | `response_format={"type":"json_object"}` 可用 |
| D-08 | 中文质量 | 中文回答通顺、无乱码 |
| D-09 | 长上下文 | 输入 8000 字符片段，能正确处理 |
| D-10 | 超时行为 | 设置 5s 超时，确认能正确抛错 |
| D-11 | 错误码 | 无效 Key / 余额不足的返回结构 |
| D-12 | Token 计数 | 响应含 `usage`，可用于费用统计 |
| D-13 | 单次延迟 | 记录 P50 / P95 |
| D-14 | 费用估算 | 记录一次典型问答的 token 消耗 |

### 6.3 ★ 关键验证：工具调用

**这是智能体的技术基础，必须验证。**

| 子项 | 说明 |
| --- | --- |
| D-05a | 单工具调用：给出 1 个工具定义，模型能否正确选择 |
| D-05b | 多工具选择：给出 3 个工具，模型能否选对 |
| D-05c | 参数格式：返回的 `arguments` 是否为合法 JSON |
| D-05d | 不调用：无合适工具时，模型是否直接回答而非强行调用 |
| D-05e | 并行调用：模型是否返回多个 `tool_calls`（本项目是否支持） |

> **若工具调用不可用**：降级为"JSON 输出 + 正则解析"或"规则路由"，需在设计中明确记录。

### 6.4 费用控制验证

| 项 | 验证 |
| --- | --- |
| 单次问答 token 消耗 | 记录输入/输出 token |
| 100 次问答估算费用 | 基于实测单价 |
| 每日上限机制 | 达到 `DEEPSEEK_DAILY_CALL_LIMIT` 后是否拒绝 |

---

## 7. V-AI-05：LangChain / LangGraph 可用性

### 7.1 验证项

| # | 验证项 | 通过标准 |
| --- | --- | --- |
| L-01 | 安装 | `import langgraph` 无错误 |
| L-02 | Python 3.12 兼容 | 无弃用警告导致失败 |
| L-03 | 最小状态图 | 定义 2 节点图，能编译执行 |
| L-04 | 条件边 | 根据 state 走不同分支 |
| L-05 | 循环与上限 | 能设置最大迭代次数 |
| L-06 | 状态持久化 | Checkpointer 可用（如需要） |
| L-07 | 流式输出 | 能逐节点/逐 token 输出 |
| L-08 | 工具节点 | 能在图中调用工具 |
| L-09 | 错误处理 | 节点抛异常时的行为 |
| L-10 | 与 FastAPI 集成 | 异步执行不阻塞事件循环 |

### 7.2 关键风险

| 风险 | 应对 |
| --- | --- |
| LangGraph API 变动快 | 锁定版本，不用最新 |
| 与 Pydantic 2 冲突 | 验证版本组合 |
| 流式输出复杂 | 先用简单方案，后优化 |

---

## 8. V-AI-06：混合检索端到端

### 8.1 验证目标

在**真实数据**上跑通：入库 → 向量化 → BM25 索引 → 混合检索 → RRF 融合。

### 8.2 验证项

| # | 验证项 | 通过标准 |
| --- | --- | --- |
| H-01 | 端到端入库 | 10 份文档全部入库成功 |
| H-02 | 向量数量正确 | Chroma count = 子块数 |
| H-03 | BM25 索引构建 | 语料加载成功 |
| H-04 | 纯向量检索 | 返回 Top-K |
| H-05 | 纯 BM25 检索 | 返回 Top-K |
| H-06 | **BM25 负分观察** | 记录是否出现负分、频率 |
| H-07 | RRF 融合 | 融合结果包含两路候选 |
| H-08 | RRF 分数范围 | 符合 `sum(1/(k+rank))` 公式 |
| H-09 | 去重 | 同一 chunk 不重复出现 |
| H-10 | 父子块扩展 | 命中子块能取到父块上下文 |
| H-11 | 元数据过滤 | 按学期/课程过滤生效 |
| H-12 | **用户过滤** | `user_id` 条件生效（P0 单用户也要验证） |
| H-13 | 空结果处理 | 无匹配时返回空数组而非报错 |
| H-14 | 检索耗时 | 记录 P50 / P95 |
| H-15 | 三组对比 | 纯向量 vs 纯 BM25 vs 混合 |

### 8.3 BM25 负分专项（对应 04 §3.3.4）

| 观察项 | 记录内容 |
| --- | --- |
| 是否出现负分 | 是 / 否 |
| 出现频率 | 负分结果占比 |
| 触发条件 | 什么样的查询容易产生负分 |
| 排序是否仍有效 | 负分结果的相关性是否确实更低 |
| 是否需要停用词过滤 | 过滤后负分是否减少 |

---

## 8A. V-AI-07：健康检查改进验证

> **背景**：阶段四的健康检查（`GET /api/v1/health`）是**骨架实现**，
> 只验证了"接口可访问"，其状态判定逻辑存在若干**已知的粗糙之处**。
> 本节列出这些改进项，**全部未实现、未验证**，须在阶段五完成。
>
> 阶段四的实际响应（`status: degraded`）是**正确状态**，不是 bug；
> 但其中的判定依据需要加严。

### 8A.1 改进项清单

| 编号 | 改进项 | 阶段四现状 | 目标状态 | 优先级 |
| --- | --- | --- | --- | --- |
| **H-01** | **SQLite 初始化状态判定** | 只看 `tables` **数量**（当前 0 张表 → `initialized=false`） | 依据**必要表是否齐全**及**实际结构**（列、索引、外键）判定 | P0 |
| **H-02** | **ChromaDB 健康检查的副作用** | 未实现（返回 `degraded`） | 探活时**避免创建集合**等写操作，用只读方式探测 | P0 |
| **H-03** | **Ollama 真实服务状态** | 未探测（`dim=null`） | 区分"服务不可达 / 服务可达但模型未加载 / 模型已加载"三种状态 | P0 |
| **H-04** | **Embedding 模型验证状态** | 返回模型名与 `provider`，但**未验证模型真实存在** | 区分"模型已声明 / 模型已加载 / 已实测出向量" | P0 |
| **H-05** | **DeepSeek 已配置 vs 实际可用** | 仅判断 `DEEPSEEK_API_KEY` 是否非空（`configured`） | 区分"未配置 / 已配置未验证 / 已验证可用 / 验证失败" | P0 |
| **H-06** | **健康检查超时与异常降级** | 无超时控制，组件探测若阻塞会拖慢整个请求 | 每个组件探测设独立超时，超时即降级，**不得让单个组件拖垮整个健康检查** | P1 |

### 8A.2 H-01 详细要求：SQLite 初始化判定

**阶段四做法（不足）**：

```python
# 只数表数量
tables = len(inspector.get_table_names())
initialized = tables > 0
```

**问题**：

| 场景 | 阶段四判定 | 实际应为 |
| --- | --- | --- |
| 空库（0 表） | `initialized=false` ✅ | `false` |
| 只建了 1 张无关表 | `initialized=true` ❌ | `false` |
| 18 张表齐全但缺关键列 | `initialized=true` ❌ | `false` |
| 表齐全、结构正确 | `initialized=true` ✅ | `true` |

**阶段五要求**：

1. 定义**必要表清单**（依据 `03-database-design.md` 的 18 张表）。
2. 检查**每张必要表是否存在**。
3. 抽查**关键列是否存在**（至少主键、外键、状态字段）。
4. 返回结构应包含：`missing_tables: []`、`missing_columns: []`、`schema_version`。
5. **不得**只凭表数量判定。

### 8A.3 H-02 详细要求：ChromaDB 只读探活

**禁止的做法**：

| 做法 | 为什么禁止 |
| --- | --- |
| `client.get_or_create_collection("probe")` | **写入副作用**，会真的创建集合 |
| `collection.add(...)` 后 `delete(...)` | 写入后删除，仍会产生 WAL/日志，且并发下不安全 |
| 创建临时集合再删除 | 同上，且可能残留 |

**推荐做法**：

| 做法 | 说明 |
| --- | --- |
| `client.heartbeat()` | 只读探活，无副作用 |
| `client.list_collections()` | 只读，获取已有集合 |
| 检查持久化目录可读 | 文件系统层面探活 |

**验证要求**：探活前后对比集合数量，**必须不变**。

### 8A.4 H-03 / H-04 详细要求：Ollama 与模型状态

需区分的状态（**不得混为一谈**）：

| 状态 | 判定依据 | 健康检查应返回 |
| --- | --- | --- |
| Ollama 服务不可达 | HTTP 连接失败 | `status: error`, `error: "connection refused"` |
| 服务可达但模型未拉取 | `GET /api/tags` 中无该模型 | `status: degraded`, `model_present: false` |
| 模型已存在但未加载 | tags 中有，但 `/api/ps` 中无 | `status: degraded`, `model_loaded: false` |
| 模型已加载 | `/api/ps` 中有 | `status: ok`, `model_loaded: true` |
| 已实测出向量 | 成功调用 `/api/embed` 并拿到向量 | 额外返回 `dim: <实测值>` |

**★ 关键**：`dim` 只在**真正拿到向量后**才填值。仅凭模型元信息声明的维度**不算实测**。

### 8A.5 H-05 详细要求：DeepSeek 状态分层

| 状态 | 判定依据 | 返回 |
| --- | --- | --- |
| 未配置 | `DEEPSEEK_API_KEY` 为空 | `configured: false`, `verified: false` |
| 已配置未验证 | Key 非空，但未发起调用 | `configured: true`, `verified: false` |
| 已验证可用 | 一次最小调用成功 | `configured: true`, `verified: true` |
| 验证失败 | 调用返回 401/403/超时 | `configured: true`, `verified: false`, `error: <脱敏描述>` |

**约束**：

- 健康检查**不得**每次请求都调用 DeepSeek（费用 + 延迟）。
- 验证结果应**缓存**，并提供手动触发验证的独立接口。
- 错误信息**不得**包含 Key 的任何片段。

### 8A.6 H-06 详细要求：超时与降级

| 要求 | 说明 |
| --- | --- |
| 单组件超时 | 每个组件探测设独立超时（建议 1~2 s） |
| 总超时 | 健康检查整体设上限（建议 5 s） |
| 超时即降级 | 超时的组件标为 `degraded`，附 `error: "timeout"`，**不阻塞其他组件** |
| 并发探测 | 组件探测并发执行，而非串行等待 |
| 异常隔离 | 任一组件抛异常**不得**让整个接口 500 |

### 8A.7 阶段五完成标准（H 系列）

| # | 标准 |
| --- | --- |
| 1 | H-01：构造"缺表"和"缺列"场景，健康检查能正确报 `false` |
| 2 | H-02：探活前后 ChromaDB 集合数量不变（实测对比） |
| 3 | H-03：模拟 Ollama 不可达 / 模型缺失 / 正常三种场景，状态正确区分 |
| 4 | H-04：`dim` 只在实测后填值，未实测时为 `null` |
| 5 | H-05：四种 DeepSeek 状态均能正确区分，错误信息不含 Key |
| 6 | H-06：人为制造慢组件，健康检查仍在总超时内返回 |
| 7 | 全部改进有对应单元测试 |

> **阶段四不做**：本节所有改进项**不在阶段四实施**。
> 阶段四不安装 ChromaDB、不调用 Ollama 推理、不调用 DeepSeek API，
> 因此这些状态**无法真实触发**，此时改代码只能是"照文档猜"。

---

## 9. 执行顺序与依赖

```mermaid
graph TD
    A["V-AI-02 连通性 E-01/E-02"] --> B["V-AI-02 维度 E-03"]
    B --> C["V-AI-03 ChromaDB"]
    C --> D["V-AI-02 批量 E-04~E-20"]
    D --> E["V-AI-06 端到端"]
    F["V-AI-04 DeepSeek"] --> G["V-AI-05 LangGraph"]
    G --> E
    H["V-AI-01 PyTorch"] -.->|"仅备选"| B

    style A fill:#ffe0e0
    style B fill:#ffe0e0
    style E fill:#ffe0e0
```

**建议顺序**：

1. **V-AI-02 E-01/E-02/E-03**（最先，维度是所有后续的前提）
2. **V-AI-03 ChromaDB**（验证维度能否写入）
3. **V-AI-02 其余项**（性能、效果）
4. **V-AI-04 DeepSeek**（可并行）
5. **V-AI-05 LangGraph**（依赖 D-05 工具调用结论）
6. **V-AI-06 端到端**（依赖以上全部）
7. **V-AI-01 PyTorch**（仅当需要备选时）

---

## 10. 验证记录模板

每个验证项完成后填写：

```markdown
### V-AI-02 E-03 实际向量维度

| 项 | 内容 |
| --- | --- |
| 执行时间 | 2026-12-XX HH:MM |
| 执行人 | XXX |
| 命令/脚本 | `python scripts/verify_embedding.py --check dim` |
| 实际输出 | `dim = XXXX` |
| 是否通过 | ✅ / ❌ |
| 备注 | — |
```

---

## 11. 阶段五完成标准

| # | 标准 |
| --- | --- |
| 1 | V-AI-02 全部 20 项有明确结论（通过/失败/不适用） |
| 2 | **实际向量维度已确认并写入配置** |
| 3 | V-AI-03 ChromaDB 能写入并检索 |
| 4 | V-AI-04 工具调用结论明确（可用/不可用/降级方案） |
| 5 | V-AI-05 最小状态图能跑通 |
| 6 | V-AI-06 端到端链路跑通 |
| 7 | 所有耗时/吞吐数据为**实测值** |
| 8 | 失败项有明确的应对方案 |
| 9 | 验证记录归档到 `docs/ai-records/` |
| 10 | **V-AI-07 的 H-01~H-06 全部完成并有单测** |

---

## 12. 明确不做的事

| 不做 | 原因 |
| --- | --- |
| 下载其他 Embedding 模型 | 只用已部署的 `qwen3-embedding:0.6b` |
| 调用大量 DeepSeek API | 费用控制，只做必要验证 |
| 调优模型参数 | 阶段五只验证可用性，不调优 |
| 大规模数据测试 | 只用 10~50 份文档验证 |
| 多 GPU / 分布式 | 单机单卡 |
| 生产级压测 | 阶段七再做 |

---

## 13. 相关文档

- [04 RAG 设计 §2.7](../architecture/04-rag-design.md)（Embedding 抽象与 Ollama 实现）
- [12 技术风险 §R-03](../architecture/12-technical-risks.md)（Embedding 风险）
- [11 测试与评估](../architecture/11-testing-evaluation.md)
- [AGENTS.md](../../AGENTS.md)
- [根 README](../../README.md)

---

## 14. 阶段 4.5 移交的待办事项（★ 未实施）

> 以下事项由阶段 4.5（GitHub 首次提交）审查时记录，
> **阶段 4.5 未实施任何一项**，全部移交阶段五处理。

| 编号 | 待办事项 | 现状 | 阶段五要求 |
| --- | --- | --- | --- |
| **T-01** | **依赖分层拆分** | `pyproject.toml` 目前只有 `ai` 一个 extra，把 ChromaDB、LangChain、LangGraph、PyTorch 混在一起 | 拆为独立 extra：`chroma`、`langchain`、`langgraph`、`torch`（备用），避免"只装 ChromaDB 却被迫装 PyTorch" |
| **T-02** | **Ollama 作为默认 Embedding Provider** | 代码已有 `EmbeddingProvider` 抽象，但未接入真实实现 | 阶段五优先实现并验证 Ollama Provider，作为**默认** |
| **T-03** | **Sentence Transformers 作为备用 Provider** | 仅在设计文档中提及 | 仅在 Ollama 无法满足时启用；需独立 extra，不默认安装 |
| **T-04** | **优先验证已有 Ollama 服务** | 环境已有 `qwen3-embedding:0.6b`（639 MB） | **不得重复下载模型**；先探测 `http://127.0.0.1:11434` 与 `/api/tags` |
| **T-05** | **修正 V-AI-01 中过时的 CUDA 安装流程** | §3 仍按"先装 PyTorch"写 | 改为**条件触发**：仅当 Ollama 方案失败时才安装 PyTorch，避免无条件下载 2~3 GB |

### 14.1 T-05 的详细说明

§3（V-AI-01 PyTorch / CUDA）当前描述的流程假设"需要装 PyTorch"。
但本项目 **P0 默认走 Ollama**，PyTorch 只是备选。因此：

| 原流程（需修正） | 修正后 |
| --- | --- |
| 先验证 CUDA → 装 PyTorch → 验证 GPU | 先验证 **Ollama 可用性**（V-AI-02）→ 仅在失败时才走 PyTorch 路径 |
| 无条件安装 PyTorch | **禁止**无条件安装；必须先有"Ollama 不可用"的实测证据 |

---

## 15. 阶段五执行结果（2026-12-19）

> ★ **本节记录实际执行结果**。上文 §1~§13 是计划，以本节为准。

### 15.1 T-01 ~ T-05 完成情况

| 编号 | 待办事项 | 状态 | 实际做法 |
| --- | --- | --- | --- |
| **T-01** | 依赖分层拆分 | ✅ **完成** | 拆为 `ai`（chromadb/langchain-core/langgraph/langchain-openai）与 `embedding-local`（torch/transformers/sentence-transformers）。**未按原计划拆成 4 个 extra**，因为 langchain 系三者互相依赖，拆开无实际收益 |
| **T-02** | Ollama 作为默认 Provider | ✅ **完成** | `app/rag/embedding/ollama_provider.py`，已验证真实调用 |
| **T-03** | Sentence Transformers 备用 | ⏸️ **仅保留设计** | 依赖组已定义但**未安装**、**未实现 Provider** |
| **T-04** | 优先验证已有 Ollama | ✅ **完成** | 直接使用已有 `qwen3-embedding:0.6b`，**未下载任何模型** |
| **T-05** | 修正 V-AI-01 CUDA 流程 | ✅ **完成** | 已改为 Ollama 优先；**未安装 PyTorch/CUDA** |

### 15.2 关键实测数据

| 项 | 实测值 |
| --- | --- |
| Embedding 模型 | `qwen3-embedding:0.6b`（Q8_0，609.5 MB） |
| **向量维度** | **1024** |
| 归一化 | 是（L2 范数 ≈ 1.0） |
| 推理设备 | **100% GPU**（RTX 4060 Laptop，显存 1285 MiB） |
| 预热后批量耗时 | 1/4/8/16 条 → 205/356/290/299 ms |
| 冷启动 | 约 6.3 s |
| ChromaDB | 0.6.3，Cosine 距离验证差值 4.1e-7 |
| DeepSeek 模型 | `deepseek-flash`（`deepseek-chat` 已不可用） |
| DeepSeek 费用 | 约 ¥0.016（预算 ¥10） |
| 后端测试 | **136 passed + 12 skipped** |

### 15.3 与原计划的偏差

| 偏差 | 原因 | 影响 |
| --- | --- | --- |
| `deepseek-chat` → `deepseek-flash` | 官方已下线旧模型名 | 配置三处同步更新 |
| 默认关闭 thinking 模式 | 默认 effort=high 挤占工具调用预算 | 输出 token 从 178 降到 40 |
| ChromaDB 探活不进线程池 | 0.6.x Rust 后端子线程初始化抛 ValueError | 改为直接调用 + try/except |
| RRF 混合未优于纯向量 | BM25 在缩写/绕述/口语化问题上严重失效 | 如实记录，未调参制造优势 |
| 工具选择不完全稳定 | T2 在智能体流程中有时选错工具 | 如实记录，未凑 3/3 |
| 实际 API 请求约 29 次 | 分属不同验证项，未做全局合并计数 | **超出 20 次上限**，已如实记录 |

### 15.4 未完成项

| 项 | 原因 |
| --- | --- |
| 真实 PDF/DOCX 解析 | 属队员 B 职责 |
| SSE 完整验证 | 需接入正式路由，超出最小验证范围 |
| 知识图谱真实关系 | 仅有预设合成关系 |
| Docker 容器连通性 | 本阶段禁止启动容器 |
| `embedding-local` 实现 | 未安装依赖 |
| 数据库表结构 | 18 张表未实现 |

> 完整记录见 [`docs/ai-records/stage-05-ai-verification-summary.md`](../ai-records/stage-05-ai-verification-summary.md)。
