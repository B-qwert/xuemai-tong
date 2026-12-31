# 11 测试与技术研究方案（Testing & Evaluation）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[04 RAG 设计](./04-rag-design.md)、[05 智能体设计](./05-agent-design.md)、[06 知识脉络设计](./06-knowledge-graph-design.md)
> 下游：[12 技术风险](./12-technical-risks.md)、[任务清单](../planning/task-backlog.md)
> **本文档中所有指标目标值均为"待验证的目标"，不是已取得的结果。本阶段未运行任何实验。**

---

## 0. 声明

> **本项目截至 2026-12-19 未进行任何实验，未产生任何性能数据、准确率数据或对比结果。**
> 本文档描述的是**测试与实验的设计方案**。所有指标目标值（如"Recall@5 ≥ 0.7"）为**设定目标**，用于判断实现是否达标，**不得在任何材料中表述为已实现成果**。
> 实验数据需在阶段三、四实际采集后填入 `evaluation/results/`，并在报告中如实标注测试条件。

---

## 1. 测试体系总览

```mermaid
graph TB
    subgraph PYRAMID["测试金字塔"]
        E2E["端到端测试 Playwright<br/>（少量，核心路径）"]
        INT["集成测试 pytest + TestClient<br/>（API 层、入库流程、智能体流程）"]
        UNIT["单元测试 pytest / Vitest<br/>（算法、组件、工具函数）"]
    end
    E2E --> INT --> UNIT

    subgraph SPECIAL["专项评估"]
        RAG["RAG 检索质量"]
        AGT["智能体正确性"]
        CIT["引用准确性"]
        PERF["性能测试"]
    end
```

| 层级 | 工具 | 数量目标 | 执行时机 |
| --- | --- | --- | --- |
| 单元测试（后端） | pytest | ≥ 60 个用例 | 每次 PR |
| 单元测试（前端） | Vitest | ≥ 25 个用例 | 每次 PR |
| 集成测试 | pytest + httpx | ≥ 20 个用例 | 每次 PR |
| 端到端测试 | Playwright | ≥ 6 条核心路径 | 合并到 develop |
| 专项评估 | 自研脚本 | 4 组实验 | 阶段四 |

---

## 2. 单元测试方案

### 2.1 后端单测清单

| 模块 | 测试文件 | 关键用例 |
| --- | --- | --- |
| 切分器 | `test_chunker.py` | 父子块关系、超长段落、代码块不切分、重叠正确、空文本、纯空白 |
| BM25 | `test_bm25.py` | 单term、多term、无命中、IDF 计算、长度归一化 |
| RRF | `test_fusion.py` | 双路命中、单路命中、同分排序、空输入、k 值影响 |
| 分词 | `test_tokenizer.py` | 中文分词、英文保留、停用词过滤、自定义词典 |
| 解析器 | `test_parsers.py` | PDF 页码、DOCX 标题层级、MD 代码块、TXT 分段、加密 PDF 报错 |
| 清洗 | `test_cleaner.py` | 页眉页脚去除、控制符、空白归一化 |
| 引用校验 | `test_citation_validator.py` | 合法编号、非法编号剥离、重复编号、无编号 |
| 上下文构建 | `test_context_builder.py` | token 预算截断、父块扩展、编号分配 |
| 概念规范化 | `test_normalizer.py` | 大小写、全半角、括号、别名合并 |
| 关系判定 | `test_relation_builder.py` | 共现阈值、前置关系必须有证据、去重 |
| 工具参数校验 | `test_tool_args.py` | 合法/非法参数、缺字段、类型错误 |
| 降级逻辑 | `test_degradation.py` | 无 Key、超时、429 的降级路径 |
| 密钥脱敏 | `test_security.py` | `mask_secret`、日志不含密钥、`SecretStr` 行为 |

### 2.2 测试替身（Fixtures）

```python
# tests/conftest.py（设计示意）

@pytest.fixture
def db_session():
    """内存 SQLite，每个测试独立"""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session

@pytest.fixture
def fake_embedder():
    """确定性假向量，避免加载真实模型"""
    class FakeEmbedder:
        dim = 8
        def encode(self, texts: list[str], **kwargs) -> list[list[float]]:
            # 基于文本哈希生成确定性向量
            return [[(hash(t + str(i)) % 100) / 100 for i in range(self.dim)] for t in texts]
    return FakeEmbedder()

@pytest.fixture
def fake_llm():
    """可编程的假 LLM，返回预设响应"""
    class FakeLLM:
        def __init__(self):
            self.responses: list[str] = []
            self.calls: list[dict] = []
        async def chat(self, messages, **kwargs) -> str:
            self.calls.append({"messages": messages, **kwargs})
            return self.responses.pop(0) if self.responses else "默认回答[1]"
    return FakeLLM()

@pytest.fixture
def sample_documents(tmp_path):
    """生成临时样例文件"""
    ...
```

**原则**：
- 单测**不加载真实模型**（用 `FakeEmbedder`）。
- 单测**不调用真实 API**（用 `FakeLLM`）。
- 单测**不使用真实数据库文件**（用内存 SQLite）。
- 测试执行时间：全量 ≤ 60 s。

### 2.3 覆盖率目标

| 范围 | 目标 |
| --- | --- |
| 整体 | ≥ 50% |
| `rag/`（切分、融合、检索） | ≥ 70% |
| `agent/`（状态图、路由、工具） | ≥ 65% |
| `parsers/` | ≥ 70% |
| `api/` | ≥ 50% |
| `services/` | ≥ 50% |

> 覆盖率是**参考指标**，不是目标本身。核心算法必须有测试，边缘工具函数可放宽。

---

## 3. API 测试方案

### 3.1 测试框架

| 项 | 选择 |
| --- | --- |
| 客户端 | `httpx.AsyncClient` + `ASGITransport`（或 FastAPI `TestClient`） |
| 数据库 | 内存 SQLite，每测试重建 |
| 外部依赖 | 全部 mock（Embedding、LLM、Chroma 用内存实现或临时目录） |

### 3.2 测试用例矩阵

| 接口 | 正常用例 | 异常用例 |
| --- | --- | --- |
| `POST /semesters` | 创建成功 | 重名 409、日期倒置 400、缺字段 400 |
| `GET /semesters` | 列表 + 分页 | 空列表、非法分页参数 |
| `DELETE /semesters/{id}` | 删除成功 204 | 有课程 409、不存在 404 |
| `POST /courses` | 创建成功 | 学期不存在 404、重名 409 |
| `POST /documents/upload` | PDF/DOCX/MD/TXT 各一 | 415、413、404 课程、重复文件 200 |
| `GET /documents` | 过滤 + 分页 | 非法 doc_type、非法 status |
| `GET /documents/{id}` | 含版本列表 | 404 |
| `DELETE /documents/{id}` | 软删 204 | 404 |
| `GET /tasks/{id}` | 各状态 | 404 |
| `POST /search` | 有结果、无结果 | 空 query 400、模型未就绪 503 |
| `POST /chat` | 完整问答 | 会话不存在 404、LLM 降级 |
| `POST /chat/stream` | SSE 事件序列完整 | 流中错误事件、连接中断 |
| `GET /sessions` | 列表 | 空列表 |
| `GET /citations/{id}` | 详情 | 404、文档已删（is_valid=false） |
| `GET /graph` | 各 root_type | 404、depth 超限 400 |
| `GET /documents/{id}/diff` | 正常对比 | 单版本 422、版本不存在 404 |
| `GET /health` | 正常/降级 | — |
| `GET /system/settings` | **断言无密钥字段** | — |

### 3.3 安全专项测试（必须）

| 测试 | 断言 |
| --- | --- |
| `GET /system/settings` 响应 | **不包含** `api_key`、`sk-` 等字段/字符串 |
| 所有接口响应 | 不包含 `DEEPSEEK_API_KEY` 值 |
| 错误响应 | 不含堆栈、不含文件绝对路径 |
| 上传文件名含 `../` | 不产生路径穿越，文件存于哈希路径 |
| 超大请求体 | 返回 413 而非 OOM |

---

## 4. 前端功能测试方案

### 4.1 组件测试（Vitest + Testing Library）

| 组件 | 测试点 |
| --- | --- |
| `AgentTracePanel` | 渲染步骤、状态图标、折叠展开、耗时显示 |
| `CitationBadge` | 点击触发回调、编号显示 |
| `AssistantMessage` | Markdown 渲染、引用角标替换、流式光标 |
| `DocumentCard` | 状态徽章颜色、失败时显示重试 |
| `UploadModal` | 文件类型校验、大小校验、提交 |
| `GraphLegend` | 关系类型与线型对应 |
| `DiffItem` | 新增/删除/修改的样式区分 |
| `EmptyState` / `ErrorState` | 文案与按钮回调 |

### 4.2 SSE 解析测试

```typescript
// 设计示意
describe('parseSseChunk', () => {
  it('解析单事件', () => {
    const { events, rest } = parseSseChunk('event: answer_delta\ndata: {"delta":"你好"}\n\n');
    expect(events).toHaveLength(1);
    expect(events[0].event).toBe('answer_delta');
  });
  it('处理跨 chunk 分割', () => {
    const a = parseSseChunk('event: answer_delta\ndata: {"del');
    expect(a.events).toHaveLength(0);
    const b = parseSseChunk(a.rest + 'ta":"你好"}\n\n');
    expect(b.events).toHaveLength(1);
  });
  it('忽略心跳', () => {
    const { events } = parseSseChunk(': heartbeat\n\n');
    expect(events).toHaveLength(0);
  });
});
```

### 4.3 Store 测试

| Store | 测试点 |
| --- | --- |
| `chatStore` | SSE 事件驱动的状态迁移、stopStreaming、错误处理 |
| `libraryStore` | 选择联动（学期→课程→文档）、上传后刷新 |
| `graphStore` | 过滤条件变更触发重查、高亮 |

---

## 5. 端到端测试方案（Playwright）

### 5.1 环境

| 项 | 配置 |
| --- | --- |
| 浏览器 | Chromium（主）、Firefox（可选） |
| 后端 | 真实后端 + 预置演示数据（`scripts/seed_demo_data.py`） |
| LLM | **Mock 模式**（`MOCK_LLM=true`），避免消耗真实 API |
| 数据库 | 独立测试库（`data/e2e.db`） |

### 5.2 核心路径（6 条）

| 编号 | 路径 | 断言 |
| --- | --- | --- |
| E2E-01 | 创建学期 → 创建课程 → 上传文档 → 等待 ready | 文档出现在列表且状态为 ready |
| E2E-02 | 提问 → 接收流式回答 → 出现引用 | 答案非空、引用角标存在 |
| E2E-03 | 点击引用 → 打开抽屉 → 显示元信息 | 抽屉打开、页码正确 |
| E2E-04 | 进入知识脉络 → 选择课程 → 图谱渲染 | 节点数 > 0、图例可见 |
| E2E-05 | 版本追踪 → 选择文档 → 生成对比 | 差异列表非空、统计数字显示 |
| E2E-06 | 设置页 → 查看健康状态 | 组件状态可见、**无密钥明文** |

### 5.3 稳定性策略

| 策略 | 说明 |
| --- | --- |
| 数据隔离 | 每次运行前重置测试库 |
| 等待策略 | 用 `expect.poll` 等待异步状态，不用固定 `sleep` |
| 选择器 | 优先 `data-testid`，其次 role/label |
| 失败截图 | 自动截图保存 `evaluation/results/e2e/` |
| 重试 | 最多 1 次（仅针对网络抖动） |

---

## 6. RAG 检索质量评估方案

### 6.1 评估数据集构建

#### 6.1.1 数据来源

| 来源 | 数量 | 说明 |
| --- | --- | --- |
| 自制样例资料 | 20~30 份 | 覆盖 4 类格式、3 个学期、6 门课程 |
| 公开课程资料 | 可选 | 需确认授权，不提交到仓库 |
| 队员自有资料（脱敏） | 可选 | 仅本地评估，不提交 |

> **本阶段未收集任何数据**。数据集构建在阶段三进行。

#### 6.1.2 查询集设计

| 类型 | 数量 | 示例 |
| --- | --- | --- |
| 事实型（单文档） | 20 | "二叉树的中序遍历顺序是什么" |
| 概念型（跨文档） | 15 | "梯度下降和学习率的关系" |
| 跨学期型 | 15 | "我在大二学的排序算法，和大三的机器学习有什么关系" |
| 版本型 | 5 | "第3版课件新增了什么" |
| 无答案型 | 5 | "量子计算的 Shor 算法原理"（资料中无） |
| **合计** | **60** | — |

#### 6.1.3 标注规则

| 项 | 规则 |
| --- | --- |
| 标注对象 | `(query_id, chunk_id, relevance_grade)` |
| 相关性分级 | 2 = 直接回答；1 = 部分相关/背景；0 = 不相关 |
| 标注人数 | 2 人独立标注，分歧由第 3 人裁决 |
| 一致性 | 计算 Cohen's Kappa，目标 ≥ 0.6 |
| 标注粒度 | chunk 级（子块） |
| 标注工具 | CSV/JSONL 手工标注（`evaluation/datasets/qrels.jsonl`） |
| 无答案型 | 标注为空，评估时检查系统是否声明"未找到" |

**qrels 格式**：

```jsonl
{"query_id": "q001", "chunk_id": "c4e8a1b2_00042_child", "grade": 2}
{"query_id": "q001", "chunk_id": "a1b2c3d4_00018_child", "grade": 1}
```

### 6.2 评估指标

| 指标 | 定义 | 目标（待验证） |
| --- | --- | --- |
| **Recall@K** | Top-K 中相关 chunk 数 / 全部相关 chunk 数 | K=5 时 ≥ 0.70 |
| **Hit@K** | Top-K 中是否至少含 1 个相关 chunk | K=5 时 ≥ 0.85 |
| **MRR** | 第一个相关结果的排名倒数均值 | ≥ 0.60 |
| **nDCG@K** | 考虑分级相关性的排序质量 | K=10 时 ≥ 0.65 |
| **无答案识别率** | 无答案问题中正确声明"未找到"的比例 | ≥ 0.80 |

**公式**：

$$\text{Recall@K} = \frac{1}{|Q|}\sum_{q \in Q}\frac{|\text{Rel}_q \cap \text{TopK}_q|}{|\text{Rel}_q|}$$

$$\text{MRR} = \frac{1}{|Q|}\sum_{q \in Q}\frac{1}{\text{rank}_q^{\text{first relevant}}}$$

$$\text{nDCG@K} = \frac{\text{DCG@K}}{\text{IDCG@K}},\quad \text{DCG@K} = \sum_{i=1}^{K}\frac{2^{g_i}-1}{\log_2(i+1)}$$

### 6.3 基线方法

| 基线 | 配置 |
| --- | --- |
| B0 纯向量 | 仅 Qwen Embedding Top-K，无 BM25，无 RRF |
| B1 纯 BM25 | 仅 jieba + BM25 Top-K |
| B2 固定长度切分 + 向量 | 固定 500 字滑窗，无父子块 |
| B3 本项目（混合 + 结构化切分） | 完整方案 |

---

## 7. 智能体执行正确性评估方案

### 7.1 测试用例设计

| 类型 | 数量 | 期望工具 |
| --- | --- | --- |
| 一般检索 | 5 | `search_knowledge` |
| 跨学期溯源 | 5 | `trace_knowledge` |
| 版本比较 | 3 | `compare_versions` |
| 原文定位 | 3 | `locate_source` |
| 知识应用 | 2 | `search_knowledge` + `analyze_application` |
| 无需工具 | 2 | 无 |
| **合计** | **20** | — |

**用例格式**（`evaluation/datasets/agent_cases.jsonl`）：

```jsonl
{"case_id": "a001", "question": "梯度下降最早是在哪门课学的？", "expected_intent": "trace", "expected_tools": ["trace_knowledge"], "must_have_citation": true}
```

### 7.2 评估指标

| 指标 | 定义 | 目标（待验证） |
| --- | --- | --- |
| 意图识别准确率 | 意图与标注一致的比例 | ≥ 0.80 |
| 工具选择正确率 | 实际工具集合与期望集合完全一致的比例 | ≥ 0.70 |
| 工具召回率 | 期望工具中被调用的比例 | ≥ 0.85 |
| 多步执行率 | 需多步的用例中实际调用 ≥2 工具的比例 | ≥ 0.80 |
| 重试合理性 | 低分场景下触发重试且改善的比例 | ≥ 0.60 |
| 平均 LLM 调用次数 | — | ≤ 2.5 |
| 平均工具调用次数 | — | ≤ 2.0 |
| 降级正确率 | 断网场景下正确降级的比例 | 100% |
| 轨迹完整性 | 轨迹包含所有关键节点的比例 | 100% |

### 7.3 评估方法

```python
# 设计示意
async def evaluate_agent(cases: list[AgentCase]) -> AgentReport:
    results = []
    for case in cases:
        run = await run_agent_once(case.question)   # 使用 mock LLM 或真实 LLM
        used_tools = [s.tool_name for s in run.steps if s.step_type == "tool"]
        results.append({
            "case_id": case.case_id,
            "intent_ok": run.intent == case.expected_intent,
            "tools_ok": set(used_tools) == set(case.expected_tools),
            "tool_recall": len(set(used_tools) & set(case.expected_tools)) / max(1, len(case.expected_tools)),
            "llm_calls": run.llm_call_count,
            "tool_calls": run.tool_call_count,
        })
    return aggregate(results)
```

> **成本控制**：20 个用例 × 2~3 次 LLM 调用 ≈ 50 次调用，成本可接受。**需在评估前确认 Key 余额**。

---

## 8. 引用准确性评估方案

### 8.1 评估维度

| 维度 | 定义 | 检查方式 |
| --- | --- | --- |
| **编号合法性** | 答案中的 `[n]` 是否都有对应引用记录 | 程序校验（100%） |
| **文本一致性** | `quote` 是否确实出现在原文中 | 程序校验（`quote in content` 或 fuzzy ≥ 0.9） |
| **位置准确性** | `page_no` 是否与 PDF 实际内容一致 | 人工抽检 50 条 |
| **内容支撑性** | 引用片段是否真的支持该陈述 | 人工抽检 50 条 |
| **引用覆盖率** | 有事实陈述的句子中带引用的比例 | 程序统计 |

### 8.2 人工抽检规则

| 项 | 规则 |
| --- | --- |
| 抽样量 | 50 条引用（从 ≥ 100 条中随机抽） |
| 标注 | 正确 / 部分正确 / 错误 |
| 判定标准 | 正确 = 片段确实支持陈述且位置准确；部分正确 = 支持但位置偏差；错误 = 不支持或位置错误 |
| 人数 | 1 人标注 + 队长复核 20% |

### 8.3 指标

| 指标 | 公式 | 目标（待验证） |
| --- | --- | --- |
| 引用准确率 | (正确 + 0.5×部分正确) / 总数 | ≥ 0.85 |
| 编号合法率 | 合法编号数 / 总编号数 | 100% |
| 文本一致率 | quote 匹配成功数 / 总数 | ≥ 0.95 |
| 幻觉引用率 | 无对应记录的编号数 / 总编号数 | **0**（强制） |

---

## 9. 性能测试方案

### 9.1 测试环境记录模板

| 项 | 值（**待实测填写**） |
| --- | --- |
| CPU | Intel i7-14650HX (16C/24T) |
| 内存 | 15.71 GB |
| GPU | NVIDIA RTX 4060 Laptop 8GB |
| 存储 | SSD（D 盘，可用 330 GB） |
| OS | Windows 11 (10.0.26300) |
| Python | 3.12.10 |
| Node | 24.16.0 |
| 数据规模 | 文档数 / chunk 数（实测时填写） |
| Embedding 设备 | cuda / cpu（注明） |

### 9.2 性能测试项

| 编号 | 场景 | 指标 | 测量方式 |
| --- | --- | --- | --- |
| P-01 | 单文档入库（50 页 PDF） | 总耗时、各阶段耗时 | 任务记录 `meta_json` |
| P-02 | 批量入库（20 份） | 总耗时、吞吐 | 脚本计时 |
| P-03 | 向量检索 Top-20（N chunk） | P50/P95 延迟 | 循环 100 次 |
| P-04 | BM25 检索 Top-20 | P50/P95 延迟 | 循环 100 次 |
| P-05 | 混合检索端到端 | P50/P95 延迟 | 循环 100 次 |
| P-06 | 问答端到端（含 LLM） | 首 token 延迟、总耗时 | 20 次问答 |
| P-07 | 图谱查询（depth=2，300 节点） | 延迟 | 循环 50 次 |
| P-08 | 前端首屏 | FCP、TTI | Lighthouse |
| P-09 | 前端图谱渲染（300 节点） | 渲染耗时 | Performance API |
| P-10 | 内存占用（后端常驻） | RSS | 任务管理器 / `psutil` |
| P-11 | 显存占用（Embedding） | VRAM | `nvidia-smi` |

### 9.3 数据规模梯度

| 规模 | chunk 数 | 用途 |
| --- | --- | --- |
| S | 1,000 | 冒烟测试 |
| M | 10,000 | 常规评估 |
| L | 40,000 | 容量上限验证 |

> 大规模数据通过脚本生成（`scripts/gen_benchmark_data.py`，阶段三实现），**不使用真实资料**。

### 9.4 结果记录格式

```csv
test_id,scale,device,p50_ms,p95_ms,p99_ms,mean_ms,note
P-03,L,cuda,82,145,210,95,"top_k=20, n_results=20"
P-05,L,cuda,180,320,450,205,"hybrid, top_n=8"
```

保存至 `evaluation/results/perf-YYYYMMDD.csv`。

---

## 10. 对比实验设计

> **四个实验均未执行**。以下为设计。
>
> **优先级说明（★ 修订）**：实验二、三、四分别对应三个核心创新点（混合检索、智能体编排、跨学期关联），为 **P0 必做**。实验一（切分对比）为 **P1**，若工期紧张可只做小样本验证并在报告中如实说明。

### 10.0 实验总体约束（★ 修订）

| 约束 | 要求 |
| --- | --- |
| **标注先于实验** | 每个实验开始前，其查询集的标注（qrels）必须完成并通过双人复核；**禁止**边跑边补标注 |
| **样本量** | 查询集 **30~50 条**（原 60 条下调，降低标注负担）；实验三智能体用例 20 条 |
| **参数消融收敛** | 只保留必要消融：切分子块大小（4 档）、RRF k 值（4 档）。**取消**其他参数网格搜索 |
| **共同评价标准** | 所有切分策略使用**同一套原文证据判定标准**（见 §10.0.1），避免"换切分换标准" |
| **调参/测试分离** | 从查询集中划出 20% 作为**最终测试集**，调参只用剩余 80%；最终报告只报测试集结果 |
| **元数据记录** | 每个实验必须记录：数据集版本、代码 commit、模型名与版本、全部参数、原始结果 JSON |
| **示例数字标注** | 文档中任何性能数字必须标注「示例」或「目标」，**不得**混为实测 |

#### 10.0.1 统一的原文证据判定标准

所有实验的"检索是否命中"均按同一标准判定，与切分策略无关：

| 判定项 | 规则 |
| --- | --- |
| 命中单元 | **原文段落**（不是 chunk）。chunk 命中后映射回其覆盖的原文段落 |
| 命中条件 | 检索返回的 chunk 覆盖了标注的**任一**目标段落，即记为命中 |
| 段落边界 | 以源文档的自然段为准（PDF 按版面段落，MD 按段落，DOCX 按段落） |
| 部分覆盖 | 若 chunk 覆盖目标段落 ≥ 50% 字符，记为命中 |
| 跨页段落 | 只要覆盖到起始页，记为命中 |
| 去重 | 同一目标段落被多个 chunk 命中，只计一次 |

> **为什么用原文段落而非 chunk**：不同切分策略产生不同 chunk，若以 chunk 为单位评价，等于"用切分方式本身定义正确答案"，实验失去意义。

#### 10.0.2 数据集版本与标注管理

| 项 | 规定 |
| --- | --- |
| 版本命名 | `datasets/v1`、`v2`…，每次标注变更即升版本 |
| 文件结构 | `queries.jsonl`（查询）、`qrels.jsonl`（相关性标注）、`META.json`（版本、日期、标注人） |
| 标注人数 | 2 人独立标注，不一致处讨论裁决，记录 Kappa |
| 冻结规则 | 实验开始后数据集**冻结**，不得修改；如需修改则升版本并重跑 |
| 调参/测试划分 | `META.json` 中标记 `split: "tune"` / `"test"` |

#### 10.0.3 实验与标注的依赖顺序（★ 强制）

```mermaid
graph LR
    A["T-902 构建查询集<br/>（30~50 条）"] --> B["T-903 双人标注 qrels"]
    B --> C{"标注一致性<br/>Kappa ≥ 0.6?"}
    C -- 否 --> B
    C -- 是 --> D["冻结 datasets/v1"]
    D --> E["实验二 混合检索"]
    D --> F["实验三 智能体"]
    D --> G["实验四 跨学期"]
    D --> H["实验一 切分（P1）"]
    E --> I["结果归档"]
    F --> I
    G --> I
    H --> I
```

> **禁止**：在标注未完成时启动任何正式实验。违反将导致结果不可用于报告。

### 10.1 实验一：固定长度切分 vs 结构化多粒度切分（**P1，工期紧张可降级**）

| 项 | 内容 |
| --- | --- |
| **优先级** | **P1**（非核心创新点；若工期不足，只做 15 条小样本并在报告说明） |
| **假设** | 结构化父子块切分在 Recall@5 与 MRR 上优于固定长度切分 |
| **自变量** | 切分策略（固定 500 字滑窗 vs 结构化父子块） |
| **控制变量** | 同一数据集、同一 Embedding 模型、同一检索参数（Top-20）、同一查询集（30~50 条） |
| **因变量** | Recall@5、Hit@5、MRR、nDCG@10、平均 chunk 长度 |
| **基线** | 固定 500 字 / overlap 50 |
| **实验组** | 结构化父块 1600 / 子块 400 / overlap 80 |
| **附加** | 子块大小消融：**仅 300 / 400 / 600**（3 档，取消 500） |
| **预期结论** | 结构化切分召回更高，但 chunk 数更多（存储成本） |
| **风险** | 若差异不显著，需如实报告"未观察到显著差异" |

### 10.2 实验二：单一向量检索 vs BM25 + 向量 + RRF（**P0 必做**）

| 项 | 内容 |
| --- | --- |
| **假设** | 混合检索在含专有名词的查询上显著优于纯向量 |
| **自变量** | 检索策略（向量 / BM25 / 混合 RRF） |
| **控制变量** | 同一 chunk 库、同一查询集、同一 Top-K |
| **因变量** | Recall@5、MRR、nDCG@10；按查询类型分组（术语型 vs 语义型） |
| **基线** | B0 纯向量、B1 纯 BM25 |
| **实验组** | B3 RRF（k=60，权重 1:1） |
| **附加** | RRF k 值消融：**仅 30 / 60 / 100**（3 档，取消 10） |
| **预期结论** | 混合优于单路；术语型查询上 BM25 贡献明显 |
| **风险** | RRF 可能在语义型查询上略逊于纯向量 |

### 10.3 实验三：普通 RAG vs 智能体增强 RAG（**P0 必做**）

| 项 | 内容 |
| --- | --- |
| **假设** | 智能体在需要多工具的问题上优于固定单轮 RAG |
| **自变量** | 是否使用智能体编排 |
| **控制变量** | 同一检索后端、同一 LLM、同一查询集（20 条智能体用例） |
| **因变量** | 答案正确率（人工评分 0/1/2）、引用准确率、平均 LLM 调用次数、平均耗时 |
| **基线** | 固定流水线：检索 → 生成（1 次 LLM） |
| **实验组** | LangGraph 智能体（动态工具） |
| **评分** | 2 人独立评分，分歧裁决 |
| **预期结论** | 复杂问题（溯源、版本、应用）上智能体明显更好；简单问题上成本更高 |
| **风险** | 智能体可能过度调用工具，导致延迟增加 |

### 10.4 实验四：普通独立检索 vs 跨学期关联检索（**P0 必做**）

| 项 | 内容 |
| --- | --- |
| **假设** | 跨学期关联检索在溯源类问题上显著优于普通检索 |
| **自变量** | 是否启用时间感知检索（`expand_semesters` + 概念时间线） |
| **控制变量** | 同一库、同一 LLM、同一溯源查询集（15 条） |
| **因变量** | 溯源完整率（是否找到最早出现）、Recall@5、引用准确率 |
| **基线** | 普通 RRF 检索（无学期回溯、无概念聚合） |
| **实验组** | `trace_knowledge` + 时间线聚合 |
| **预期结论** | 跨学期检索能找到更早的出现位置，溯源完整率显著提升 |
| **风险** | 若概念抽取质量差，跨学期检索可能不如普通检索 |

### 10.5 实验记录模板

```markdown
## 实验编号：EXP-02
## 实验名称：混合检索对比
## 执行日期：YYYY-MM-DD
## 执行人：<姓名>
## 代码版本：git commit <hash>
## 数据集版本：datasets v1（60 queries, 40k chunks）
## 环境：见 §9.1

### 配置
| 组别 | 配置 |
| --- | --- |
| B0 | vector only, top_k=20 |
| B1 | bm25 only, top_k=20 |
| B3 | rrf(vector, bm25), k=60 |

### 结果
| 组别 | Recall@5 | Hit@5 | MRR | nDCG@10 |
| --- | --- | --- | --- | --- |
| B0 | — | — | — | — |
| B1 | — | — | — | — |
| B3 | — | — | — | — |

### 分析
（如实描述，不夸大）

### 结论
（是否支持假设）

### 局限
（样本量、标注主观性等）
```

> **空表格的含义**：本阶段实验**未执行**，表格留空。阶段四填写真实数据。

---

## 11. 实验数据与标注管理

### 11.1 目录规范

```
evaluation/
├── datasets/
│   ├── v1/
│   │   ├── queries.jsonl
│   │   ├── qrels.jsonl
│   │   ├── agent_cases.jsonl
│   │   └── README.md          # 数据集说明、版本、构建日期
├── results/
│   ├── retrieval-YYYYMMDD.json
│   ├── agent-YYYYMMDD.json
│   ├── citation-YYYYMMDD.json
│   └── perf-YYYYMMDD.csv
└── reports/
    ├── EXP-01-chunking.md
    ├── EXP-02-hybrid.md
    ├── EXP-03-agent.md
    └── EXP-04-cross-semester.md
```

### 11.2 数据版本管理

| 项 | 规则 |
| --- | --- |
| 版本号 | `v1`, `v2`... 数据集结构或内容变更时升级 |
| 变更记录 | 在 `datasets/vN/README.md` 记录 |
| 可复现性 | 实验报告必须注明数据集版本与代码 commit |
| 脱敏 | 所有查询与标注不含真实姓名、学号 |

### 11.3 标注质量控制

| 措施 | 说明 |
| --- | --- |
| 双人标注 | 2 人独立标注，计算 Kappa |
| 分歧裁决 | Kappa < 0.6 时重新讨论标注规则 |
| 标注指南 | 编写 `evaluation/datasets/ANNOTATION_GUIDE.md` |
| 抽查复核 | 队长复核 20% |

---

## 12. 测试执行计划

| 阶段 | 时间 | 内容 |
| --- | --- | --- |
| 阶段三（开发期） | 12-20 ~ 12-26 | 单测随代码提交；集成测试每日运行 |
| 阶段三末 | 12-26 | E2E 测试首次全量运行 |
| 阶段四（联调） | 12-27 ~ 12-29 | 性能测试、对比实验 |
| 阶段四末 | 12-29 | 结果整理、报告撰写 |
| 冻结后 | 12-30 | 仅缺陷修复，不新增测试 |

> **风险**：对比实验耗时较长（尤其实验三需要人工评分），可能压缩。裁剪方案见 [12 §7](./12-technical-risks.md#7-进度风险与裁剪方案)。

---

## 13. 待验证事项

| 编号 | 事项 | 验证阶段 |
| --- | --- | --- |
| V-22 | **30~50 条**查询集是否足够支撑统计结论 | 阶段四（若不足，报告需声明局限） |
| V-23 | 标注一致性 Kappa 是否达标 | 阶段四 |
| V-24 | 智能体评估的 LLM 调用成本 | 阶段四 |
| V-25 | 40k chunk 压测是否会导致内存不足 | 阶段四 |
| V-26 | Playwright 在 Windows 下的稳定性 | 阶段三末 |
| V-43 | 原文段落级命中判定标准（§10.0.1）在实际数据上是否可操作 | 阶段四标注时 |
| V-44 | 调参/测试 80/20 划分后，测试集样本量是否过小 | 阶段四 |
| V-45 | 实验一降为 P1 后，创新点论证是否仍充分 | 阶段四报告撰写时 |

---

## 14. 相关文档

- [04 RAG 设计](./04-rag-design.md)（待验证参数）
- [05 智能体设计 §11](./05-agent-design.md)（评估概要）
- [06 知识脉络设计 §11](./06-knowledge-graph-design.md)（图谱评估）
- [12 技术风险](./12-technical-risks.md)
- [开发排期](../planning/development-roadmap.md)

## 15. R7 协调修复测试规范增量（2026-12-31）

1. **FR-KGP-05（R7-01）**：默认 `pytest` 使用本地注入脚本 judge（零远程）验证原句/方向/否定/条件/普通相关/不完整句/方向颠倒/过期版本/非 READY/伪造 chunk/低置信/重复/自环/依赖环/判定器未配置或超时/非 JSON/索引或引文不合法/提示注入；同时保留 R4 冲突/环/失效/跨用户机械回归。真实本地 HTTP 测试和 Edge 使用同一注入测试 judge，明确不称为真实 DeepSeek 验证。默认生产边界 ZeroBudget 的 503 失败关闭测试必须存在；真实模型真实输出单独授权（D4 未授权，不执行）。
2. **FR-KGP-01（R7-02）**：新增噪声词/词典泛词排除、词典/生成分层配额（note 19 词典+合格生成）、各 doc_type 硬上限、用户级 3,000（含不删除人工 occurrence）、符号敏感规范化、标题规则、关键词最小证据、quote_kind、跨课程/学期来源与幂等；`refresh_user_concepts_with_report` 的过滤原因和配额统计需有断言。功能测试通过后冻结 20 个样本与 SHA256，按 D3 做 AI 辅助两独立评分+第三仲裁，报告 `human_verified=false`；该方法变更已由 R10 项目总协调决策 A 通过 RCR-001 正式确认生效（见 `docs/planning/requirement-change-records/RCR-001-fr-kgp-01-ai-assisted-review.md`），AI 评审覆盖比例不得写成客观准确率。
3. **D-03（R7-04）**：单元覆盖普通 current、显式单历史、显式多版本 exact/near 保留、版本内去重、current 缺失/歧义/非 READY、不同文档、阈值=95、Top-K 回补/审计、确定性；真实隔离 API 以本地 Ollama embedding 上传两版本并验证三种请求模式，零 DeepSeek。原 R4 的 near current 优先断言迁移为高分保留并记录理由；R4 before/after 原始结果不改。
4. **测试报告口径**：必须披露 collected/passed/failed/skipped/未执行/耗时/跳过原因；skipped 不计 passed；Mock/本地注入 judge/真实本地 API 分开陈述；不得把 R4/R5 历史数字当作 R7 本轮结果。
