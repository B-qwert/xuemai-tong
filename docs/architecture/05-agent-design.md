# 05 LangGraph 智能体设计（Agent Design）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[04 RAG 设计](./04-rag-design.md)、[02 系统架构 §9](./02-system-architecture.md#9-api-密钥与数据安全架构)
> 下游：[06 知识脉络设计](./06-knowledge-graph-design.md)、[07 API 契约](./07-api-contract.md)
> 本文档定义单智能体 + 多工具架构、状态图、工具契约、降级方案与成本控制。

---

## 1. 设计目标与约束

### 1.1 目标

| 编号 | 目标 |
| --- | --- |
| A1 | 根据问题类型**动态选择**工具，而非固定流水线 |
| A2 | 支持多步骤执行（≥2 次工具调用） |
| A3 | 检索结果不足时能判断并**重新检索**，但有硬性次数上限 |
| A4 | 每步执行可追溯（`agent_steps`），前端展示可公开的执行轨迹 |
| A5 | DeepSeek 不可用时**降级可用**，不崩溃 |
| A6 | API 调用次数与 token 消耗可控 |

### 1.2 约束

| 约束 | 说明 |
| --- | --- |
| 单智能体 | 不使用多智能体协作框架（AutoGen/CrewAI），不引入多个 Agent 互相调用 |
| LangGraph 实现 | 状态图显式定义，不使用 AgentExecutor 黑盒 |
| 无隐藏推理展示 | 前端不展示 Chain-of-Thought，只展示工具调用与结果摘要 |
| 成本上限 | 单次问答 LLM 调用 ≤ 3 次，工具调用 ≤ 6 次 |
| 超时 | 单次问答总预算 90 s |

---

## 2. 工具清单（Tool Registry）

### 2.1 工具总览

| 工具名 | 中文名 | 主要意图 | 依赖模块 | 典型耗时 | MVP 优先级 |
| --- | --- | --- | --- | --- | --- |
| `search_knowledge` | 历史知识检索 | 找资料 | RetrievalService | 0.3~1 s | **P0（必做）** |
| `trace_knowledge` | 跨学期知识脉络追踪 | 溯源 | GraphService + RetrievalService | 0.5~2 s | **P0（必做）** |
| `locate_source` | 原文证据定位 | 找原文 | CitationService + DB | 0.1~0.5 s | **P0（必做）** |
| `compare_versions` | 文档版本比较 | 版本差异 | VersionService | 0.5~3 s | P1（视进度） |
| `analyze_application` | 历史知识应用分析 | 知识复用 | RetrievalService + LLM | 1~5 s | P1（视进度） |

**MVP 工具收敛说明**：

- **P0 只交付 3 个工具**（`search_knowledge`、`trace_knowledge`、`locate_source`），覆盖"找资料 / 溯源 / 定位原文"三个核心场景。
- `compare_versions` 与 `analyze_application` 降为 **P1**，按开发进度实现。
- **关键约束**：即使只实现 3 个工具，智能体也**必须**具备真实的动态工具选择能力——即根据问题内容在 3 个工具中选择，而非固定调用顺序。P1 工具未实现时，工具注册表动态缩减，LLM 只看到已注册工具。

**工具注册表的动态性要求**：

| 要求 | 说明 |
| --- | --- |
| 注册表驱动 | LLM 的工具清单从 `TOOL_REGISTRY` 动态生成，未实现的工具不出现在提示中 |
| 降级不伪造 | P1 工具未实现时，若 LLM 仍请求该工具名，返回 `{error: "tool_not_available"}` 并由智能体改用 `search_knowledge` |
| 意图到工具非硬编码 | 意图识别只产出 `intent` 与候选工具集，**最终选择由 LLM 决定**（见 §5.3） |

---

### 2.2 `search_knowledge`

| 项 | 内容 |
| --- | --- |
| **功能** | 在个人资料库中做混合检索，返回相关片段 |
| **输入参数** | 见下表 |
| **输出结构** | `{results: [{chunk_id, text, score, semester, course, document, page, section}], total, filters_applied}` |
| **调用条件** | 意图为 `search`（一般性知识查询）、`apply`（作为应用分析的子步骤）、或任何需要补充证据的场景 |
| **依赖模块** | `RetrievalService.hybrid_search()` |
| **异常处理** | 检索异常 → 返回 `{results: [], error: "..."}`；空结果不视为异常 |
| **超时** | 20 s |
| **重试** | 工具内部不重试（由 Agent 的 `check_evidence` 决定是否重新调用） |

**输入参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `query` | string | ✅ | — | 检索查询（可被 LLM 改写） |
| `semester_ids` | string[] | ❌ | null | 限定学期 |
| `course_ids` | string[] | ❌ | null | 限定课程 |
| `doc_types` | string[] | ❌ | null | 限定文档类型 |
| `top_n` | int | ❌ | 8 | 返回片段数（1~15） |
| `expand_semesters` | bool | ❌ | false | 是否在当前学期无结果时回溯历史学期 |

**输出示例**：

```json
{
  "results": [
    {
      "chunk_id": "c4e8a1b2_00042_child",
      "text": "梯度下降是一种一阶优化算法，通过沿负梯度方向迭代更新参数...",
      "cosine_similarity": 0.7412,
      "bm25_score": 18.42,
      "rrf_score": 0.0328,
      "vector_rank": 1,
      "bm25_rank": 2,
      "hit_sources": ["vector", "bm25"],
      "semester": {"id": "sem_001", "name": "2024-2025学年第一学期"},
      "course": {"id": "crs_001", "name": "机器学习"},
      "document": {"id": "doc_001", "title": "机器学习课件_v2"},
      "page": 42,
      "section": "第5章 优化算法"
    }
  ],
  "total": 8,
  "filters_applied": {"semester_ids": ["sem_001"], "course_ids": null}
}
```

> **分数字段语义**见 [04 §3.4.1](./04-rag-design.md#341-分数定义-必须严格区分禁止混用)。`rrf_score` **仅用于排序**，不得用于证据充分性阈值比较（见 §4.5）。

---

### 2.3 `trace_knowledge`

| 项 | 内容 |
| --- | --- |
| **功能** | 追踪某个知识概念在不同学期、课程中的出现与演化，返回时间线 |
| **输入参数** | 见下表 |
| **输出结构** | `{concept, occurrences: [{semester, course, document, page, quote, chunk_id}], timeline: [...], related_concepts: [...], cross_semester: bool}` |
| **调用条件** | 意图为 `trace`（问题含"最早/以前/哪学期/演变/发展/前置"等） |
| **依赖模块** | `GraphService.get_concept_timeline()` + `RetrievalService`（概念未命中时回退到检索） |
| **异常处理** | 概念不存在 → 回退到 `search_knowledge` 语义检索；仍无结果 → 返回空并说明 |
| **超时** | 20 s |
| **重试** | 不重试 |

**输入参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `concept_name` | string | ✅ | — | 概念名（可为别名） |
| `semester_ids` | string[] | ❌ | null | 限定范围 |
| `max_occurrences` | int | ❌ | 20 | 最大返回出现次数 |
| `include_related` | bool | ❌ | true | 是否返回相关概念 |

**输出示例**：

```json
{
  "concept": {"id": "cpt_9f3a", "name": "梯度下降", "aliases": ["Gradient Descent", "梯度下降法"]},
  "cross_semester": true,
  "occurrences": [
    {
      "semester": {"id": "sem_001", "name": "2024-2025学年第一学期"},
      "course": {"id": "crs_003", "name": "最优化方法"},
      "document": {"id": "doc_010", "title": "最优化方法讲义"},
      "page": 18,
      "quote": "梯度下降法是最基础的一阶迭代优化方法...",
      "chunk_id": "a1b2c3d4_00018_child"
    },
    {
      "semester": {"id": "sem_003", "name": "2025-2026学年第一学期"},
      "course": {"id": "crs_011", "name": "机器学习"},
      "document": {"id": "doc_025", "title": "机器学习课件_v2"},
      "page": 42,
      "quote": "在训练神经网络时，我们通常使用梯度下降...",
      "chunk_id": "c4e8a1b2_00042_child"
    }
  ],
  "timeline": [
    {"semester": "2024-2025学年第一学期", "count": 3, "first_page": 18},
    {"semester": "2025-2026学年第一学期", "count": 7, "first_page": 42}
  ],
  "related_concepts": [
    {"name": "学习率", "relation": "related_to", "confidence": 0.82},
    {"name": "反向传播", "relation": "prerequisite_of", "confidence": 0.75}
  ]
}
```

---

### 2.4 `compare_versions`

| 项 | 内容 |
| --- | --- |
| **功能** | 比较同一文档的两个版本，输出段落级差异与变更摘要 |
| **输入参数** | 见下表 |
| **输出结构** | `{document, base_version, target_version, stats: {added, removed, modified}, changes: [...], summary}` |
| **调用条件** | 意图为 `compare`（问题含"版本/区别/变化/更新/差异/多了什么"且涉及具体文档） |
| **依赖模块** | `VersionService.compare()`（difflib + RapidFuzz） |
| **异常处理** | 版本数 < 2 → 返回 `{error: "SINGLE_VERSION"}`；版本不存在 → `{error: "VERSION_NOT_FOUND"}` |
| **超时** | 30 s |
| **重试** | 不重试 |

**输入参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `document_id` | string | ❌ | null | 文档 ID（与 `document_title` 二选一） |
| `document_title` | string | ❌ | null | 文档标题（模糊匹配） |
| `base_version_no` | int | ❌ | null | 基线版本号（默认倒数第二版） |
| `target_version_no` | int | ❌ | null | 目标版本号（默认最新版） |
| `max_changes` | int | ❌ | 30 | 最大返回差异条数 |

**输出示例**：

```json
{
  "document": {"id": "doc_001", "title": "数据结构课件"},
  "base_version": {"id": "v1", "version_no": 1, "created_at": "2026-09-01T00:00:00Z"},
  "target_version": {"id": "v3", "version_no": 3, "created_at": "2026-11-15T00:00:00Z"},
  "stats": {"added": 12, "removed": 3, "modified": 5},
  "changes": [
    {
      "type": "added",
      "section": "第7章 图",
      "quote": "7.4 最短路径：Dijkstra 算法的时间复杂度为 O(E log V)...",
      "page": 88
    },
    {
      "type": "modified",
      "section": "第3章 树",
      "base_quote": "二叉树的高度为节点数的对数。",
      "target_quote": "二叉树的高度在最坏情况下为 O(n)，平均为 O(log n)。",
      "page": 25
    }
  ],
  "summary": "第 3 版新增了第 7 章图算法内容，修正了二叉树高度的表述，删除了 3 处过时示例。"
}
```

---

### 2.5 `locate_source`

| 项 | 内容 |
| --- | --- |
| **功能** | 根据片段或引用 ID 定位原文精确位置，返回可跳转的定位信息 |
| **输入参数** | 见下表 |
| **输出结构** | `{found, document, version, page, section, quote, char_range, preview_url}` |
| **调用条件** | 意图为 `locate`（"这句话在哪""第几页""原文是什么"），或作为其他工具的补充（用户要求定位） |
| **依赖模块** | `CitationService.locate()` + DB |
| **异常处理** | chunk 不存在 → `{found: false}`；文件缺失 → `{found: true, file_available: false}` |
| **超时** | 15 s |
| **重试** | 不重试 |

**输入参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `chunk_id` | string | ❌ | null | 直接指定块 |
| `quote_text` | string | ❌ | null | 按文本查找（RapidFuzz 匹配） |
| `document_id` | string | ❌ | null | 限定文档 |
| `citation_id` | string | ❌ | null | 按已有引用定位 |

**输出示例**：

```json
{
  "found": true,
  "document": {"id": "doc_001", "title": "机器学习课件_v2"},
  "version": {"id": "v2", "version_no": 2},
  "page": 42,
  "section": "第5章 优化算法",
  "quote": "梯度下降是一种一阶优化算法，通过沿负梯度方向迭代更新参数。",
  "char_range": {"start": 1280, "end": 1312},
  "file_available": true,
  "preview_url": "/api/v1/documents/doc_001/versions/v2/file#page=42"
}
```

---

### 2.6 `analyze_application`

| 项 | 内容 |
| --- | --- |
| **功能** | 分析历史知识能否应用于当前问题，输出可复用要点、差异点与建议 |
| **输入参数** | 见下表 |
| **输出结构** | `{current_context, reusable_points: [...], gaps: [...], suggestions: [...], citations: [...]}` |
| **调用条件** | 意图为 `apply`（"能不能用""怎么用以前的""迁移到"） |
| **依赖模块** | `RetrievalService` + `LLMService`（一次额外 LLM 调用） |
| **异常处理** | LLM 不可用 → 仅返回检索结果 + 结构化统计，不生成建议 |
| **超时** | 40 s |
| **重试** | LLM 重试 1 次（计入全局上限） |

**输入参数**：

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `current_topic` | string | ✅ | — | 当前学习主题 |
| `historical_query` | string | ✅ | — | 历史检索查询 |
| `course_ids` | string[] | ❌ | null | 限定历史课程范围 |
| `max_points` | int | ❌ | 5 | 最大可复用要点数 |

**输出示例**：

```json
{
  "current_context": "当前在做数据结构课设：实现最短路径算法",
  "reusable_points": [
    {
      "point": "Dijkstra 算法的贪心选择性质与优先队列实现",
      "from": {"semester": "2025-2026学年第一学期", "course": "算法设计与分析", "page": 66},
      "chunk_id": "e5f6a7b8_00066_child"
    }
  ],
  "gaps": ["历史资料未涉及 A* 启发式搜索", "未找到负权边的处理讨论"],
  "suggestions": ["可直接复用优先队列实现思路", "负权边场景需查阅 Bellman-Ford"],
  "citations": [1, 2]
}
```

---

## 3. 工具通用规范

### 3.1 统一接口

```python
class BaseTool(Protocol):
    name: str
    description: str
    parameters_schema: dict          # JSON Schema
    timeout_seconds: float

    async def run(self, args: dict, context: ToolContext) -> ToolResult: ...
```

```python
@dataclass
class ToolResult:
    ok: bool
    data: dict | None
    error_code: str | None
    error_message: str | None
    latency_ms: int
    summary: str                     # 供轨迹展示的一句话摘要
    citation_candidates: list[CitationCandidate]   # 可转为引用的候选
```

### 3.2 超时与异常矩阵

| 工具 | 超时 | 可重试 | 失败降级 |
| --- | --- | --- | --- |
| `search_knowledge` | 20 s | 否（Agent 层决定重调） | 返回空结果 |
| `trace_knowledge` | 20 s | 否 | 回退到 `search_knowledge` |
| `compare_versions` | 30 s | 否 | 返回错误，Agent 告知用户 |
| `locate_source` | 15 s | 否 | 返回 `found: false` |
| `analyze_application` | 40 s | 1 次（LLM） | 返回检索结果，无建议 |

### 3.3 工具参数校验

- 所有参数经 Pydantic 模型校验（`ToolArgs`）。
- LLM 生成的参数若校验失败 → 不执行工具，记录 `INVALID_TOOL_ARGS`，让 Agent 重新规划（计入重试）。
- 参数中禁止出现 SQL、路径、命令（防止注入）；工具内部不使用字符串拼接 SQL。

---

## 4. LangGraph 状态图设计

### 4.1 状态对象（State）

```python
class AgentState(TypedDict):
    # 输入
    run_id: str
    session_id: str
    user_message_id: str
    question: str
    history: list[dict]              # 最近 3 轮 [{role, content}]
    filters: dict                    # {semester_ids, course_ids, doc_types}

    # 分析结果
    intent: str                      # search|trace|compare|locate|apply|chat
    intent_confidence: float
    plan: list[dict]                 # [{step, tool, args}]
    needs_clarification: bool
    clarification_question: str | None

    # 执行
    tool_calls: list[dict]           # 已执行的工具调用记录
    tool_call_count: int
    retry_count: int
    max_retries: int
    max_tool_calls: int
    current_step: int

    # 证据
    evidence: list[dict]             # 汇总的检索片段
    evidence_sufficient: bool
    evidence_score: float
    citation_map: dict[int, dict]    # citation_index -> chunk info

    # 输出
    answer: str
    answer_stream: AsyncIterator | None
    citations: list[dict]
    degraded: bool
    degraded_reason: str | None
    error: str | None

    # 轨迹
    steps: list[dict]                # 待持久化的步骤
    started_at: float
    total_tokens: int
    llm_call_count: int
```

### 4.2 节点定义

| 节点 | 职责 | 输入 | 输出 | LLM 调用 |
| --- | --- | --- | --- | --- |
| `analyze_intent` | 识别意图、抽取过滤条件 | `question`, `history`, `filters` | `intent`, `intent_confidence`, `filters` | ✅ 1 次（结构化） |
| `plan` | 生成工具调用计划 | `intent`, `question` | `plan` | ❌（规则 + 模板） |
| `call_tool` | 执行计划中的下一个工具 | `plan[current_step]` | `tool_calls`, `evidence`, `steps` | ❌ |
| `check_evidence` | 判断证据是否充分 | `evidence`, `intent` | `evidence_sufficient`, `evidence_score` | ❌（规则）/ ✅（可选） |
| `refine_query` | 证据不足时改写查询 | `question`, `evidence`, `retry_count` | `plan`（新的检索计划） | ✅ 1 次（可选） |
| `generate_answer` | 生成答案（流式） | `evidence`, `question` | `answer`, `citations` | ✅ 1 次 |
| `finalize` | 持久化、清理、发 `done` | 全部状态 | `steps` 落库 | ❌ |
| `degrade` | 降级路径 | `error` | `answer`（检索直出）, `degraded=True` | ❌ |

### 4.3 状态流转图

```mermaid
stateDiagram-v2
    [*] --> analyze_intent

    analyze_intent --> plan : 意图明确
    analyze_intent --> degrade : LLM 不可用

    plan --> call_tool : plan 非空
    plan --> generate_answer : 无需工具(chat/元问题)

    call_tool --> check_evidence : 工具执行完成
    call_tool --> degrade : 工具全部失败

    check_evidence --> call_tool : 还有未执行的计划步骤
    check_evidence --> refine_query : 证据不足 且 retry_count < max_retries
    check_evidence --> generate_answer : 证据充分
    check_evidence --> generate_answer : 达到重试上限(标记证据不足)

    refine_query --> call_tool : 新计划生成

    generate_answer --> finalize
    degrade --> finalize
    finalize --> [*]

    note right of check_evidence
        证据充分性规则见 §4.5
        retry_count 上限默认 2
        tool_call_count 上限默认 6
    end note
```

### 4.4 边与条件路由

| 从 | 到 | 条件 |
| --- | --- | --- |
| `analyze_intent` | `plan` | `intent != None` 且 `error == None` |
| `analyze_intent` | `degrade` | LLM 调用失败（超时/401/无 Key） |
| `plan` | `call_tool` | `len(plan) > 0` |
| `plan` | `generate_answer` | `len(plan) == 0`（如纯闲聊、元问题） |
| `call_tool` | `check_evidence` | 工具返回（无论成功失败） |
| `call_tool` | `degrade` | 所有工具均失败且无证据 |
| `check_evidence` | `call_tool` | `current_step < len(plan)` |
| `check_evidence` | `refine_query` | `not evidence_sufficient` 且 `retry_count < max_retries` 且 `tool_call_count < max_tool_calls` |
| `check_evidence` | `generate_answer` | `evidence_sufficient` 或 达到上限 |
| `refine_query` | `call_tool` | 新计划非空 |
| `refine_query` | `generate_answer` | 无法改写（达到上限） |
| `generate_answer` | `finalize` | 总是 |
| `degrade` | `finalize` | 总是 |

### 4.5 证据充分性判定规则

#### 4.5.1 设计原则（为什么不只看 RRF 分数）

**不能**仅用 `rrf_score` 阈值 + 固定条数判断证据充分性，原因：

| 问题 | 说明 |
| --- | --- |
| RRF 是排名分，不是语义分 | 双路都排在 15 名（`2/(60+15)≈0.0267`）可能高于单路排第 1（`1/61≈0.0164`），但前者语义相关性可能更差 |
| 固定条数对小问题不公平 | "梯度下降是什么"只需 1 条高质量证据即可回答，强制要求 3 条会触发无意义重试 |
| 忽略关键词精确命中 | 用户问具体术语时，BM25 单路高排名往往比向量更可靠 |
| 忽略问题覆盖度 | 多条证据可能都只覆盖问题的一半 |

因此改为**四信号轻量判定**，`rrf_score` 只用于**排序**，不直接参与阈值比较。

#### 4.5.2 四信号定义

| 信号 | 来源 | 取值范围 | 作用 |
| --- | --- | --- | --- |
| `semantic_strength` | Top-1 的 `cosine_similarity` | [-1, 1]，实际 [0, 1] | 语义相关强度（主判据） |
| `keyword_hit` | Top-3 中是否存在 `bm25_rank ≤ 5` | bool | 精确术语命中（强证据） |
| `evidence_validity` | 证据是否可用：`version.status='ready'`、`deleted_at IS NULL`、`quote` 非空、文本长度 ≥ 20 字符 | 0~1 比例 | 剔除失效/残缺证据 |
| `coverage` | 问题关键词在 Top-3 证据中的覆盖率（jieba 分词后去停用词，计算命中比例） | [0, 1] | 问题是否被真正覆盖 |

#### 4.5.3 判定算法（默认，零额外 LLM 成本）

```python
def check_evidence_sufficiency(
    evidence: list[RetrievedChunk],
    intent: str,
    query: str,
) -> tuple[bool, dict]:
    """
    返回 (是否充分, 诊断信息)

    注意：
    - rrf_score 只用于 evidence 的既有排序，此处不做阈值比较
    - 所有阈值均为初始实验参数，必须经实验校准（V-13）
    """
    if not evidence:
        return False, {"reason": "no_evidence"}

    # --- 信号 1：语义强度（主判据）---
    sims = [e.cosine_similarity for e in evidence if e.cosine_similarity is not None]
    semantic_strength = max(sims) if sims else 0.0

    # --- 信号 2：关键词精确命中 ---
    keyword_hit = any(
        e.bm25_rank is not None and e.bm25_rank <= KEYWORD_TOP_RANK   # 初始 5
        for e in evidence[:3]
    )

    # --- 信号 3：证据有效性 ---
    valid = [e for e in evidence if _is_valid(e)]
    validity_ratio = len(valid) / len(evidence)
    if not valid:
        return False, {"reason": "all_evidence_invalid"}

    # --- 信号 4：问题覆盖度 ---
    coverage = _keyword_coverage(query, valid[:3])   # jieba 去停用词后命中比例

    # --- 分意图判定 ---
    # 初始阈值（待 V-13 校准），语义为"语义够强 OR 关键词精确命中"
    T = INTENT_THRESHOLDS[intent]        # 见下表
    semantic_ok = semantic_strength >= T["min_semantic"]
    strong_single = (semantic_strength >= T["strong_semantic"]) and validity_ratio >= 1.0

    sufficient = (
        validity_ratio >= T["min_validity"]
        and (
            (semantic_ok and coverage >= T["min_coverage"])   # 语义 + 覆盖都达标
            or keyword_hit                                     # 或关键词精确命中
            or strong_single                                   # 或单条极强证据（允许 1 条支撑简单问题）
        )
    )
    return sufficient, {
        "semantic_strength": round(semantic_strength, 4),
        "keyword_hit": keyword_hit,
        "validity_ratio": round(validity_ratio, 3),
        "coverage": round(coverage, 3),
        "valid_count": len(valid),
    }
```

**分意图阈值表**（★ 全部为**初始实验参数**，未经校准，必须经实验调整）：

| 意图 | `min_semantic` | `strong_semantic` | `min_coverage` | `min_validity` | 设计理由 |
| --- | --- | --- | --- | --- | --- |
| `search` | 0.38 | 0.62 | 0.30 | 1.0 | 一般知识查询，语义门槛中等 |
| `trace` | 0.32 | 0.55 | 0.20 | 1.0 | 概念溯源语义匹配偏松，靠图谱补 |
| `compare` | — | — | — | 1.0 | 只要找到两个版本即可，走独立分支 |
| `locate` | 0.35 | 0.50 | — | 1.0 | 找原文，靠关键词命中为主 |
| `apply` | 0.40 | 0.62 | 0.35 | 1.0 | 应用分析需要更强语义支撑 |

> **重要**：上表数值（0.38 / 0.62 / 0.30 等）**不是**经验证的结论，而是基于"余弦相似度在中文课程语料上通常 0.3~0.7 有区分度"的粗略估计。**必须在阶段四用标注数据校准（V-13）**，校准方法见 [11 §6.4](./11-testing-evaluation.md)。

#### 4.5.4 一条高质量证据即可（允许单证据通过）

`strong_single` 分支显式支持"1 条证据 + 语义极强 + 有效性 100%"直接判定充分。这解决了原设计"必须 ≥3 条"导致简单问题被强行重试的问题。

**保护措施**：`strong_single` 要求 `validity_ratio == 1.0`（不允许有失效证据混入），且仅对 `search` / `trace` / `locate` 开放；`apply` 因需多角度支撑，`strong_single` 强制为 `False`。

#### 4.5.5 证据不足时的行为（★ 禁止编造）

当判定为**不充分**且重试次数已耗尽时：

| 行为 | 具体要求 |
| --- | --- |
| 答案内容 | **必须**明确说明"资料中未找到足够支撑该问题的内容"，并说明缺什么 |
| 引用 | **不得**生成任何引用角标；若模型仍输出 `[n]`，由引用校验器（04 §3.8.4）全部剥离 |
| 降级标记 | `done` 事件 `status="degraded"`，`degraded_reason="insufficient_evidence"` |
| 前端展示 | 显示"证据不足"提示卡片 + 已召回片段列表（标注为"仅供参考，未作为答案依据"） |
| 禁止 | 用模型自身知识补充答案、用模糊表述掩盖证据缺失、伪造引用 |

**LLM 判定版（可选，P1）**：让 LLM 看 Top-3 片段判断"能否回答该问题"，输出 `{sufficient: bool, missing: str}`。成本 +1 次 LLM 调用，默认**关闭**；若开启，该调用**计入** `llm_call_count` 预算（见 §4.6）。

### 4.6 重试与循环保护

| 保护 | 机制 |
| --- | --- |
| `max_retries` | 默认 **1**（`AGENT_MAX_RETRIES`），`refine_query` 次数上限；可通过配置改为 2 |
| `max_tool_calls` | 默认 6（`AGENT_MAX_TOOL_CALLS`），硬上限 |
| `llm_call_count` | 默认 3，超出后禁止调用 LLM，走降级 |
| 总超时 | 90 s（`CHAT_TOTAL_TIMEOUT_SECONDS`），超时强制 `finalize` |
| 死循环检测 | 若连续两次 `refine_query` 生成相同查询 → 直接进入 `generate_answer` |

**默认只重试一次的理由**：重试一次的边际收益最高（通常是查询改写失败导致召回差），第二次重试收益递减且挤压答案生成预算。若实验证明需要，配置项可改为 2（**V-32 待验证**）。

#### 4.6.1 调用预算分配（★ 必须为答案生成保留额度）

| 预算项 | 上限 | 分配说明 |
| --- | --- | --- |
| LLM 调用总数 | **3 次** | ① 意图+首工具合并（1 次）② 答案生成（1 次）③ 备用/重试改写（1 次） |
| 答案生成保留额度 | **至少 1 次** | 任何情况下不得把 3 次全部耗在意图/改写上 |
| 工具调用总数 | 6 次 | 含重试 |
| 总超时 | 90 s | 含所有 LLM + 工具 + DB |

**预算强制执行规则**：

```python
def can_call_llm(purpose: str, state) -> bool:
    """
    purpose: "intent" | "refine" | "answer"
    为答案生成保留额度：若剩余额度 <= 1，则只有 purpose == "answer" 才允许调用
    """
    remaining = MAX_LLM_CALLS - state.llm_call_count
    if purpose == "answer":
        return remaining >= 1
    return remaining >= 2      # 非答案用途必须留 1 次给答案
```

**所有实际 API 请求都计入预算**（★ 关键修订）：

| 请求类型 | 是否计入 `llm_call_count` |
| --- | --- |
| 意图识别（合并首工具） | ✅ 计入 |
| 查询改写（重试） | ✅ 计入 |
| 答案生成 | ✅ 计入 |
| **SDK 自动重试**（网络错误后 `DEEPSEEK_MAX_RETRIES` 触发的重试） | ✅ **计入** |
| **降级路径中的请求**（如 L2 JSON 模式重试） | ✅ **计入** |
| 工具内部的 LLM 调用（如 `analyze_application`） | ✅ 计入 |

> 实现要求：`LLMService` 每次真正发出 HTTP 请求前，必须调用 `budget.consume_llm_call()`；若返回 `False` 则抛出 `BudgetExceededError`，由智能体捕获并走降级。**禁止**在 SDK 层做"透明重试但不计数"。

#### 4.6.2 额度耗尽 / 工具失败 / 网络超时的降级行为

| 触发条件 | 降级行为 | `degraded_reason` | 用户可见结果 |
| --- | --- | --- | --- |
| LLM 额度耗尽（`llm_call_count >= 3`） | 停止调用 LLM，用已有证据返回检索直出 | `budget_exceeded` | 片段列表 + "AI 生成额度已用尽，以下为检索结果" |
| 工具调用次数耗尽（`>= 6`） | 用已有证据生成答案（若有 LLM 额度） | `tool_budget_exceeded` | 答案（可能不完整）+ 提示 |
| 单个工具失败（异常/超时） | 记录 `tool_result.ok=false`，继续后续步骤；若全部工具失败则检索直出 | `tool_failed` | 说明哪个环节失败 |
| 网络超时（总超时 90 s） | 强制 `finalize`，返回已生成的部分答案或检索直出 | `timeout` | 部分答案 + "响应超时" |
| DeepSeek 不可用（连接失败/401/429） | 走 §9 降级矩阵 | `llm_unavailable` / `llm_auth_failed` | 检索直出 + 明确提示 |
| 证据不足（重试耗尽） | 见 §4.5.5 | `insufficient_evidence` | 说明缺什么，**不编造** |
| 工具未实现（P1 工具被请求） | 改用 `search_knowledge` | 不降级，正常继续 | 无感知 |

**统一约束**：以上任何降级都**不得**抛 HTTP 500；SSE 流中通过 `error` 事件（`recoverable=true`）+ `done` 事件（`status="degraded"`）表达。

---

## 5. 意图识别与工具选择策略

### 5.1 意图分类

| 意图 | 触发特征 | 默认工具序列 |
| --- | --- | --- |
| `search` | "是什么""讲讲""有哪些""怎么理解" | `search_knowledge` → (可选) `locate_source` |
| `trace` | "最早""以前""哪学期""演变""前置""先修" | `trace_knowledge` → (无结果) `search_knowledge` |
| `compare` | "版本""区别""变化""更新了什么""差异" | `compare_versions` → (可选) `locate_source` |
| `locate` | "在哪一页""原文""这句话出自" | `locate_source` |
| `apply` | "能不能用""怎么用""迁移""复用" | `search_knowledge` → `analyze_application` |
| `chat` | 问候、系统功能询问、与资料无关 | 无工具，直接回答 |

### 5.2 意图识别实现

**首选：LLM 结构化输出**

```json
{
  "intent": "trace",
  "confidence": 0.88,
  "filters": {"semester_ids": [], "course_ids": ["crs_011"]},
  "entities": {"concept": "梯度下降", "time_hint": "最早"},
  "reason": "用户询问概念的最早出现位置"
}
```

- 使用 `response_format={"type": "json_object"}`（若 DeepSeek 支持）或强约束提示词 + JSON 解析。
- `max_tokens=300`，温度 0。
- 失败 → 降级到规则匹配。

**降级：规则匹配**

| 意图 | 正则/关键词 |
| --- | --- |
| `trace` | `最早|以前|之前|哪学期|大[一二三四]|演变|发展|前置|先修|基础` |
| `compare` | `版本|区别|差异|变化|更新|多了|少了|对比` |
| `locate` | `哪一页|第几页|原文|出自|在哪` |
| `apply` | `能不能用|怎么用|复用|迁移|应用到` |
| `search` | 默认 |
| `chat` | `^(你好|hi|hello|你是谁|怎么用这个系统)` |

### 5.3 动态工具选择示例

| 问题 | 意图 | MVP（3 工具）下的工具序列 | P1 全量后的工具序列 |
| --- | --- | --- | --- |
| "什么是红黑树" | `search` | `search_knowledge` | 同左 |
| "红黑树最早在哪门课学的" | `trace` | `trace_knowledge` →（概念未入库）`search_knowledge` | 同左 |
| "数据结构课件第3版比第1版多了什么" | `compare` | `search_knowledge`（P1 前降级为检索两版本内容） | `compare_versions` → `locate_source` |
| "这句话在第几页" | `locate` | `locate_source` | 同左 |
| "以前学的排序算法能用在这次课设吗" | `apply` | `search_knowledge`（P1 前不单独做应用分析） | `search_knowledge` → `analyze_application` |
| "你好" | `chat` | 无 | 同左 |

**合并意图识别与首次工具选择（★ 减少一次 LLM 调用）**：

原设计需 2 次 LLM 调用（意图识别 1 次 + 规划 1 次）。修订为**一次调用同时产出意图与首个工具调用**：

```json
{
  "intent": "trace",
  "confidence": 0.88,
  "first_tool": "trace_knowledge",
  "first_args": {"concept_name": "梯度下降", "include_related": true},
  "reason": "用户询问概念的最早出现位置"
}
```

这样把"意图识别"与"首次工具选择"合并为 1 次 LLM 调用，为最终答案生成保留更多预算。若合并调用解析失败，降级为"规则匹配意图 + 默认工具"。

> **验证要求**：构造 20 条测试问题，检查工具选择是否符合预期，计算"工具选择正确率"（见 [11 §7](./11-testing-evaluation.md)）。

---

## 6. 执行轨迹记录

### 6.1 轨迹数据结构

每次问答产生 1 条 `agent_runs` + N 条 `agent_steps`。

| `step_type` | 触发 | 记录内容 |
| --- | --- | --- |
| `node` | 进入/离开节点 | `node_name`、耗时 |
| `llm` | LLM 调用 | `node_name`、token 数、耗时 |
| `tool` | 工具调用 | `tool_name`、`input_json`（脱敏）、`output_summary`、耗时、状态 |
| `retrieval` | 检索子步骤 | 检索词、召回数、过滤条件 |

### 6.2 轨迹脱敏规则

| 字段 | 处理 |
| --- | --- |
| `input_json` | 保留参数名与值，但 `query` 截断至 200 字符 |
| `output_summary` | 只存摘要（"召回 8 条片段，最高分 0.032"），**不存全文** |
| 错误信息 | 剥离路径、密钥、堆栈 |
| 不记录 | 模型隐藏推理、完整 prompt、完整上下文 |

### 6.3 前端展示契约

| 展示项 | 来源 | 是否展示 |
| --- | --- | --- |
| 节点名称（"分析问题"） | `agent_steps.node_name` 映射中文 | ✅ |
| 工具名与图标 | `tool_name` | ✅ |
| 工具参数摘要 | `input_json` 提取关键字段 | ✅（如"查询: 梯度下降"） |
| 工具结果摘要 | `output_summary` | ✅（如"找到 8 条资料"） |
| 耗时 | `latency_ms` | ✅ |
| token 消耗 | `prompt_tokens + completion_tokens` | ✅（可折叠） |
| 模型原始推理 | — | ❌ **禁止** |
| 完整 prompt | — | ❌ **禁止** |
| 完整检索上下文 | — | ❌（用户可通过引用查看片段） |

---

## 7. SSE 事件与智能体的对应关系

| 事件 | 触发节点 | 数据 |
| --- | --- | --- |
| `agent_start` | `analyze_intent` 前 | `{run_id, session_id}` |
| `plan_ready` | `plan` 后 | `{intent, plan: [{step, tool}]}` |
| `tool_start` | `call_tool` 前 | `{step, tool, args_summary}` |
| `tool_result` | `call_tool` 后 | `{step, tool, ok, summary, latency_ms, count}` |
| `retrieval_result` | `search_knowledge`/`trace_knowledge` 后 | `{total, top_k, filters}` |
| `citation` | `generate_answer` 中 | `{citation_index, document_title, page, quote}` |
| `graph_update` | `trace_knowledge` 后 / `finalize` | `{nodes, edges}` 或 `{highlight_ids}` |
| `answer_delta` | `generate_answer` 流式 | `{delta}` |
| `error` | 任意节点异常 | `{code, message}` |
| `done` | `finalize` | `{status, total_latency_ms, total_tokens, degraded}` |

详细协议见 [07 API 契约 §4](./07-api-contract.md#4-sse-事件协议)。

---

## 8. DeepSeek 工具调用兼容性验证方案

### 8.1 为什么需要验证

DeepSeek API 对 OpenAI 风格 `tools`/`function calling` 的支持情况需实测确认（模型与版本可能变化）。本项目**不能假设**其一定可用。

### 8.2 三级方案（按优先级）

| 级别 | 方案 | 前提 | 成本 |
| --- | --- | --- | --- |
| **L1** | 原生 Function Calling | DeepSeek 支持 `tools` 参数并返回 `tool_calls` | 最低 |
| **L2** | 结构化输出 + 自解析 | 支持 `response_format={"type":"json_object"}`，模型输出 `{"tool":"...","args":{...}}` | 中 |
| **L3** | 规则驱动 + LLM 仅生成答案 | 不支持上述任一，或调用不稳定 | 最低但灵活性差 |

### 8.3 验证脚本设计（阶段三实现，本阶段仅设计）

```
scripts/verify_deepseek_toolcall.py
  1. 发送带 tools 定义的请求（1 个工具，简单参数）
  2. 断言响应含 tool_calls 且参数可解析
  3. 发送带 response_format=json_object 的请求
  4. 断言返回合法 JSON
  5. 测试流式 + tools 组合是否可用
  6. 输出结果表：{native_toolcall: bool, json_mode: bool, stream_toolcall: bool}
```

**验证项清单**：

| 编号 | 验证项 | 通过标准 |
| --- | --- | --- |
| T1 | `tools` 参数是否被接受 | 不返回 400 |
| T2 | 是否返回 `tool_calls` | 响应含该字段 |
| T3 | 工具参数是否为合法 JSON | `json.loads` 成功 |
| T4 | 多工具选择是否正确 | 给定 3 个工具，问题明确指向 1 个，模型选中正确 |
| T5 | 是否支持 `tool_choice` 强制 | 设置后必定调用指定工具 |
| T6 | 流式模式下是否支持 tools | 流式返回 tool_calls |
| T7 | `response_format=json_object` 是否可用 | 返回合法 JSON |
| T8 | 并行工具调用（parallel_tool_calls） | 可选，不强制 |

### 8.4 适配层设计

```python
class ToolCallAdapter(Protocol):
    async def decide(self, question: str, history: list, tools: list[ToolSpec]) -> list[ToolCall]: ...

class NativeToolCallAdapter(ToolCallAdapter):     # L1
    ...

class JsonToolCallAdapter(ToolCallAdapter):       # L2
    ...

class RuleToolCallAdapter(ToolCallAdapter):       # L3
    ...
```

**运行时选择**：启动时读取 `TOOLCALL_MODE`（`auto`/`native`/`json`/`rule`），`auto` 时按 §8.3 结果自动降级。

#### 8.4.1 MVP 交付范围（★ 不要求三套适配器全部完整实现）

| 适配器 | MVP 要求 | 说明 |
| --- | --- | --- |
| **L1 `NativeToolCallAdapter`** | **必须实现** | 若 V-03 验证 DeepSeek 支持 function calling，这是主路径 |
| **L2 `JsonToolCallAdapter`** | **必须实现（作为兜底）** | L1 不可用时的唯一可用路径，实现成本低（1 次结构化输出 + 解析） |
| **L3 `RuleToolCallAdapter`** | **最小实现即可** | 仅实现"意图→默认工具"的静态映射，不实现复杂的参数抽取 |

**明确不做**：不在 MVP 中实现 L3 的完整参数推断（如从自然语言精确抽取 `semester_ids`），L3 只保证"能选对工具 + 参数用默认值 + 查询用原始问题"。

> **理由**：三套完整适配器是过度设计。L1 主路径 + L2 兜底已能覆盖绝大多数情况；L3 只需保证"永不崩溃"。若 V-03 验证 L1 可用，L2/L3 甚至可以不触发，但代码必须存在以应对现场网络/接口变化。

### 8.5 工具调用不可用时的结构化输出降级方案

**L2 详细设计**：

```
系统提示：
你可以使用以下工具：
1. search_knowledge(query, semester_ids?, course_ids?, top_n?) - 检索历史资料
2. trace_knowledge(concept_name, ...) - 追踪概念跨学期脉络
3. locate_source(quote_text?, chunk_id?, ...) - 定位原文
（compare_versions / analyze_application 为 P1，未实现时不出现在此清单）

请输出严格 JSON（不要 markdown 代码块）：
{"tool": "<工具名>", "args": {...}, "reason": "<一句话>"}
若无需工具，输出 {"tool": null, "reason": "..."}
```

**解析与校验**：

```python
def parse_tool_decision(raw: str, specs: dict) -> ToolCall | None:
    try:
        obj = json.loads(strip_code_fence(raw))
    except json.JSONDecodeError:
        return None                      # 触发规则降级
    tool = obj.get("tool")
    if tool is None:
        return None
    if tool not in specs:
        return None                      # 未知工具 → 规则降级
    try:
        args = specs[tool].args_model(**obj.get("args", {}))
    except ValidationError:
        return None                      # 参数非法 → 规则降级
    return ToolCall(tool=tool, args=args)
```

**降级链**：`L1 失败 → L2 → L2 失败 → L3（规则） → 规则也未命中 → 默认 `search_knowledge`（最通用）**

---

## 9. DeepSeek 不可用时的完整降级方案

### 9.1 降级触发条件

| 条件 | 检测 | `degraded_reason` |
| --- | --- | --- |
| 未配置 Key | `settings.DEEPSEEK_API_KEY` 为空 | `no_api_key` |
| 网络不可达 | 连接异常 | `llm_unavailable` |
| 超时 | `httpx.TimeoutException` | `llm_timeout` |
| 401/403 | HTTP 状态 | `llm_unavailable` |
| 429 重试耗尽 | HTTP 状态 | `llm_unavailable` |
| 402 余额不足 | HTTP 状态 | `budget_exceeded` |
| 每日调用上限 | 计数器 | `budget_exceeded` |

### 9.2 降级行为矩阵

| 阶段 | 正常 | 降级 |
| --- | --- | --- |
| 意图识别 | LLM | 规则匹配（§5.2） |
| 工具选择 | LLM / JSON | 规则映射（意图→默认工具） |
| 检索 | 混合检索 | **不变**（本地能力） |
| 答案生成 | LLM 流式 | **检索结果直出**：按分数排序输出片段 + 元数据，无自然语言总结 |
| 引用 | 后端绑定 | **不变**（检索结果本身即引用） |
| 图谱 | 不变 | **不变** |
| 版本比较 | LLM 摘要 | 统计式摘要（"新增 12 段，删除 3 段，修改 5 段"） |
| 概念抽取 | LLM | 跳过（仅用已有概念） |

### 9.3 降级答案格式

```markdown
> ⚠️ AI 生成服务当前不可用（原因：网络超时）。以下为检索到的原始资料片段，未经过 AI 总结。

**检索到 5 条相关资料：**

**1.** 《机器学习课件_v2》· 2025-2026学年第一学期 · 机器学习 · P42
> 梯度下降是一种一阶优化算法，通过沿负梯度方向迭代更新参数...

**2.** 《最优化方法讲义》· 2024-2025学年第一学期 · 最优化方法 · P18
> 梯度下降法是最基础的一阶迭代优化方法...
```

### 9.4 降级时的 SSE 事件

```
event: agent_start
data: {"run_id": "run_xxx", "degraded_mode": true}

event: tool_start / tool_result（正常）

event: error
data: {"code": "LLM_UNAVAILABLE", "message": "AI 生成服务不可用，已降级为检索结果", "recoverable": true}

event: answer_delta（逐条输出检索片段）

event: citation（每条片段）

event: done
data: {"status": "degraded", "degraded_reason": "llm_timeout"}
```

### 9.5 降级可用性保证

| 功能 | 降级后是否可用 |
| --- | --- |
| 资料管理 | ✅ 完全可用 |
| 文档上传与入库 | ✅ 完全可用 |
| 混合检索 | ✅ 完全可用 |
| 引用与原文定位 | ✅ 完全可用 |
| 知识图谱浏览 | ✅ 可用（已有数据） |
| 版本比较 | ✅ 可用（统计式摘要） |
| 自然语言答案 | ⚠️ 降级为片段直出 |
| 概念自动抽取 | ❌ 不可用（需 LLM） |
| 智能体多步规划 | ⚠️ 降级为规则单步 |

> **演示保障**：答辩现场若无网络，可完整演示"资料管理 → 检索 → 引用 → 图谱"，仅自然语言答案降级。这是 NFR-18 的落地方式。

---

## 10. 成本与调用控制

### 10.1 调用预算

| 场景 | LLM 调用次数 | 工具调用次数 |
| --- | --- | --- |
| 简单检索问题 | 2（意图 + 答案） | 1 |
| 跨学期溯源 | 2~3 | 2~3 |
| 版本比较 | 2（意图 + 摘要） | 1~2 |
| 应用分析 | 3（意图 + 分析 + 答案） | 2 |
| 证据不足重试 | +1（查询改写） | +1~2 |
| **硬上限** | **3** | **6** |

### 10.2 Token 预算

| 项 | 上限 |
| --- | --- |
| 意图识别 prompt | 800 token |
| 意图识别 completion | 300 token |
| 答案生成 prompt | 6000 token |
| 答案生成 completion | 1500 token |
| 查询改写 | 500 + 200 token |
| **单次问答总 token** | **约 9000（估算）** |

### 10.3 成本监控

| 机制 | 实现 |
| --- | --- |
| 每次调用记录 token | `agent_steps.prompt_tokens` / `completion_tokens` |
| 每日统计 | `SELECT SUM(...) FROM agent_steps WHERE created_at >= today` |
| 设置页展示 | 今日调用次数、累计 token |
| 预算熔断 | `DEEPSEEK_DAILY_CALL_LIMIT`（默认 0=不限），超限后所有问答走降级 |
| 告警 | 日志 WARNING（超 80% 预算） |

> **注意**：不实现金额计算（单价变动），只统计 token 与次数。

---

## 11. 智能体正确性评估设计（概要）

| 指标 | 定义 | 测量方式 |
| --- | --- | --- |
| 工具选择正确率 | 选中工具集合与人工标注期望集合的匹配率 | 20 条标注问题 |
| 意图识别准确率 | `intent` 与标注一致的比例 | 同上 |
| 多步执行率 | 轨迹中 `tool_call_count >= 2` 的比例（仅针对需多步的问题） | 轨迹统计 |
| 重试合理性 | 重试后证据分数提升的比例 | 轨迹统计 |
| 轨迹完整性 | `agent_steps` 覆盖所有节点的比例 | 单测 |
| 降级正确性 | 断网场景下 `degraded=true` 且答案非空 | 集成测试 |
| 平均耗时 | 端到端 P50/P95 | 性能测试 |
| 平均 LLM 调用次数 | — | 轨迹统计 |

详见 [11 测试评估 §7](./11-testing-evaluation.md#7-智能体执行正确性评估方案)。

---

## 12. 待验证事项

| 编号 | 事项 | 验证方式 |
| --- | --- | --- |
| V-03 | DeepSeek 原生 function calling 是否可用 | §8.3 脚本 |
| V-13 | 证据充分性四信号阈值（`min_semantic` 0.38 / `strong_semantic` 0.62 / `min_coverage` 0.30 等）是否合理 | 用标注数据统计 `cosine_similarity` 与 `coverage` 分布后校准（方法见 [11 §6.4](./11-testing-evaluation.md)） |
| V-14 | 意图识别准确率（LLM vs 规则） | 20 条标注问题 |
| V-15 | LangGraph 状态图在流式场景下的实现方式（`astream_events` vs 手动分步） | 原型验证 |
| V-16 | 90 s 总预算是否足够（含 2 次工具调用） | 实测 |
| V-32 | 默认重试 1 次是否足够（vs 2 次） | 对比实验：重试 1 次与 2 次的召回改善与耗时 |
| V-33 | 意图识别与首次工具选择合并为 1 次 LLM 调用后，工具选择正确率是否下降 | 20 条标注问题对比 |
| V-34 | `strong_single` 单证据通过是否会导致错误答案 | 标注数据上的假阳性率统计 |

---

## 13. 阶段五实测结论（2026-12-19）

> ★ 本节记录**真实运行结果**。

### 13.1 DeepSeek 工具调用兼容性（对应 §8）

| 项 | 结果 |
| --- | --- |
| 模型 | `deepseek-flash`（`deepseek-chat` 已不可用） |
| 单工具调用 | ✅ 模型正确选择 `search_knowledge` |
| 参数解析 | ✅ `{"query": "梯度下降", "top_k": 5}` |
| 结果回传 | ✅ 基于工具结果生成回答 |
| 流式输出 | ✅ 7 个增量块，首 token 约 1.4~1.8 s |

### 13.2 ★ thinking 模式问题（重要）

**现象**：跨课程关联查询未调用工具，返回空 content，`finish_reason=tool_calls` 但 `tool_calls` 为空。

**根因**：`deepseek-flash` **默认开启 thinking 模式，effort=high**，
`reasoning_content` 消耗 137 token，耗尽 `max_tokens=200` 的预算。

**解决**：请求体传 `{"thinking": {"type": "disabled"}}`，由 `DEEPSEEK_THINKING_ENABLED` 控制。

**效果**：同一问题输出 token 从 178 降到 40，工具调用恢复正常。

> **实现约束**：所有 DeepSeek 调用**默认必须关闭 thinking**，
> 除非明确需要深度推理且已评估成本。

### 13.3 动态工具选择实测

| 案例 | 类型 | 期望工具 | 实际工具 | 匹配 |
| --- | --- | --- | --- | --- |
| T1 | 普通概念查询 | `search_knowledge` | `search_knowledge` | ✅ |
| T2 | 跨课程关联 | `trace_knowledge` | `trace_knowledge` / `search_knowledge` | ⚠️ 不稳定 |
| T3 | 来源定位 | `locate_source` | `locate_source` | ✅ |

**关于 T2 不稳定性（如实记录）**：

- 独立重复测试 4 次，均选 `trace_knowledge`（4/4 一致）
- 但在智能体完整流程中有时选 `search_knowledge`
- 差异来自系统提示词版本不同（独立测试用详细版，智能体用简略版）
- **未调参凑 3/3**，如实记录为"工具选择存在不稳定"

**待优化**：强化智能体的工具选择提示词，或增加规则兜底。

### 13.4 预算与降级

| 约束 | 实测 |
| --- | --- |
| 单次任务 LLM ≤ 3 次 | ✅ 实际 2 次 |
| 单次任务工具 ≤ 6 次 | ✅ 实际 1 次 |
| 最大执行时间 90 s | ✅ 远低于限制 |
| 失败调用计入预算 | ✅ 已实现 |
| 无限循环 | ✅ 有预算硬上限阻断 |

**降级路径**（`fallback` 节点）已实现：未知工具、工具异常、证据不足均会走降级并给出明确状态。

### 13.5 执行轨迹

已验证轨迹事件：`tool_selected`（含 `by="model"` 标记）、`tool_started`、
`tool_completed`、`evidence_evaluated`、`answer_generated`、`fallback_triggered`。

**未记录**模型内部思维链（按设计要求）。

### 13.6 未验证项

| 项 | 原因 |
| --- | --- |
| SSE 事件流 | 需接入正式 API 路由 |
| `trace_knowledge` 真实图谱 | 仅有预设合成关系 |
| 多轮工具调用 | 当前每次任务只调 1 个工具 |
| 智能体异常降级的完整 Mock 测试 | 部分场景未覆盖 |

> 详细记录见 [`docs/ai-records/stage-05-ai-verification-summary.md`](../ai-records/stage-05-ai-verification-summary.md)。

---

## 14. 阶段 5.5 控制流与引用校验修复（2026-12-19）

> ★ 人工源码审核发现 4 类缺陷，已修复并新增 67 项 Mock 测试。

### 14.1 控制流缺陷（F-01）

**缺陷**：`node_route_or_plan` 中 `return` 语句缩进错误。

原代码结构：

```python
if tool_calls:
    tc = tool_calls[0]
    fn = tc.get("function", {})
    try:
        args = json.loads(fn.get("arguments", "{}"))
    except json.JSONDecodeError:
        args = {}
return {                      # ← 缩进错误：这个 return 在 if 之外
    "selected_tool": fn.get("name", ""),   # ← 无工具调用时 fn 未定义
    "tool_args": args,                     # ← args 未定义
    ...
}
# 以下分支全部不可达（死代码）
content = msg.get("content") or ""
if not content.strip():
    return {... "status": "empty_response" ...}
return {... "status": "answered_without_tool" ...}
```

**后果**：

| 场景 | 原行为 |
| --- | --- |
| 模型返回工具调用 | 正常 |
| 模型**不**返回工具调用 | `UnboundLocalError: fn` |
| 模型返回空 content | 崩溃，而非进入降级 |
| 模型直接回答 | 崩溃，而非正常返回 |

**修复**：重构为显式三分支，每条路径都有完整返回结构。

### 14.2 工具参数校验（F-02）

原实现 `except json.JSONDecodeError: args = {}` 把**非法 JSON 静默变成空字典**，
随后仍被当作有效工具调用执行。

新增 `validate_tool_call()`，校验链：

| 检查项 | 失败错误码 |
| --- | --- |
| 工具名非空 | `missing_tool_name` |
| 工具名在已知集合内 | `unknown_tool` |
| 参数是合法 JSON | `args_invalid_json` |
| 参数是 JSON **对象**（非数组/字符串） | `args_not_object` |
| 必填参数存在且为非空字符串 | `missing_required_arg` |
| `top_k` 是整数（非 bool） | `invalid_top_k_type` |
| `top_k` 在 [1, 20] 内 | `invalid_top_k_range` |

**失败后行为**：设置 `status="invalid_tool_call"`，路由到 `fallback` 节点，
向用户返回"资料不足"提示，**不执行**该工具。

### 14.3 引用校验（F-03）

**缺陷**：原代码计算了 `valid_citations` 与 `invalid`，但 `final_answer`
仍直接返回**原始 content**，导致不存在的证据编号出现在用户可见正文。

**修复**：`sanitize_citations()` 净化正文。

| 情形 | 处理 |
| --- | --- |
| 全部引用合法 | 原样返回 |
| 部分引用非法 | 非法标记替换为 `[引用已移除]`，记录到 `invalid_citations` |
| **全部引用非法** | 拒绝该回答，返回"未找到足够依据" |
| 有证据但无引用 | 保留正文，但 `evidence_supported=False` |
| 无证据却生成回答 | 由上游 `fallback` 拦截 |

**★ 关键设计**：非法引用**不静默删除**，而是替换为显式标记
`[引用已移除]`，保留"此处曾有引用"的痕迹，避免用户误以为无引用即无依据。

**新增字段**：`evidence_supported: bool` 明确区分
"引用了合法证据"与"内容确实受证据支持"。

### 14.4 直接回答不得绕过证据约束

**缺陷**：模型可能不调用任何工具，直接凭参数知识回答，
原实现将其标记为 `answered_without_tool` 并当作正常结果返回。

**修复**：改为 `answered_without_evidence`，并：

1. 在回答前插入显式警告：
   > ⚠️ 以下回答**未经个人资料检索验证**，可能不是基于你的课程资料，请勿当作资料原文引用。
2. 设置 `citations=[]`、`evidence_supported=False`
3. 轨迹记录 `note="模型未调用检索工具，回答未经证据支持"`

**能力边界**：本阶段**未**实现"强制模型必须调用工具"的硬约束
（那需要修改提示词策略或加规则路由）。当前是**如实标注**而非**阻止**。
正式开发中的规则辅助路由将解决此问题。

### 14.5 统一预算机制（F-04）

原实现的预算问题：

| 问题 | 原状 | 现状 |
| --- | --- | --- |
| `MAX_SECONDS` 仅定义未使用 | ❌ | ✅ `TaskBudget.check_time()` 每次调用前检查 |
| `MAX_RETRIES` 与实际行为不符 | ❌ 未实现重试 | ✅ `retry` 计数器独立管理 |
| 失败请求未计入 | ❌ | ✅ **先预留后请求**，失败也消耗额度 |
| HTTP 错误归类为预算超限 | ❌ 抛 `BudgetExceededError` | ✅ 抛 `UpstreamCallError`，语义分离 |
| 单次超时未受任务约束 | ❌ | ✅ `clamp_timeout()` 钳制到剩余时间 |
| 多脚本独立计数 | ❌ | ✅ `BatchBudget` 支持共享 + 落盘 |

**★ 时间限制的能力边界（如实说明）**：

同步 HTTP 调用**无法**被强制中断。因此：

- `check_time()` 在**调用前**检查已耗时 → 超时则拒绝新调用
- `clamp_timeout()` 把单次请求超时限制在剩余时间内
- **但**已经在进行中的请求不会被"到点杀死"

这是**协作式超时**（cooperative timeout），**不是硬超时**。
代码与文档均如实标注，未宣称已实现绝对硬超时。

### 14.6 异常降级与全分支可达性（F-06）

状态图所有分支均验证可终止：

| 状态 | 出口 |
| --- | --- |
| `completed` | END |
| `answered_without_evidence` | END |
| `empty_response` | END |
| `invalid_response` | END |
| `invalid_tool_call` | → fallback → END |
| `timeout` / `llm_error` / `budget_exceeded` | END |
| `unknown_tool` / `tool_error` / `tool_budget_exceeded` | → fallback → END |
| `evidence_insufficient` | → fallback → END |

**防御性路由**：若 `route_or_plan` 后既无 `selected_tool` 也未标记终态，
强制走 `fallback`，避免空转。

### 14.7 轨迹语义修正

| 字段 | 语义 |
| --- | --- |
| `seq` | **全局单调递增**事件序号（1 起），非节点内序号 |
| `elapsed_ms` | 相对**任务开始**的毫秒数，非相邻事件间隔 |

新增测试断言：`seq` 严格递增且无重复、`elapsed_ms` 非负、
轨迹中不含密钥形态字符串。

### 14.8 未实现项（如实记录）

| 项 | 原因 |
| --- | --- |
| 规则辅助路由 | 队长决策为正式开发阶段实现 |
| 强制工具调用约束 | 需提示词策略或规则路由配合 |
| 真实知识图谱查询 | `trace_knowledge` 仍基于预设合成表 |
| 多轮工具调用 | 当前每次任务只调 1 个工具 |
| 完整语义事实核验 | 超出"技术验证原型"范围 |

---

## 15. 相关文档

- [02 系统架构 §9](./02-system-architecture.md#9-api-密钥与数据安全架构)（超时、重试、费用控制）
- [04 RAG 设计](./04-rag-design.md)（检索工具底层）
- [06 知识脉络设计](./06-knowledge-graph-design.md)（`trace_knowledge` 底层）
- [07 API 契约 §4](./07-api-contract.md#4-sse-事件协议)（SSE 事件）
- [11 测试评估](./11-testing-evaluation.md)（智能体评估）
