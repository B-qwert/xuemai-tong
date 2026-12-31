# 06 跨学期知识脉络设计（Knowledge Graph Design）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[03 数据库设计 §3.6-3.9](./03-database-design.md)、[04 RAG 设计](./04-rag-design.md)
> 下游：[07 API 契约 §7](./07-api-contract.md)、[08 前端设计](./08-frontend-design.md)

---

## 1. 设计目标与边界

### 1.1 目标

构建一张**轻量、可验证、可解释**的知识脉络图，回答三类问题：

1. **这个概念我什么时候学过？**（时间维度）
2. **它和哪些概念有关？**（语义维度）
3. **学它之前需要先学什么？**（依赖维度，需证据支撑）

### 1.2 关键设计原则

| 编号 | 原则 |
| --- | --- |
| KG-01 | **区分"语义相关"与"前置依赖"**：向量相似 ≠ 知识依赖，二者在图谱中必须视觉区分 |
| KG-02 | **每条依赖关系必须有证据**：`prerequisite_of` 必须绑定 `evidence_chunk_id` 与原文摘录 |
| KG-03 | **不用图数据库**：SQLite 邻接表 + 应用层遍历足够（节点量 < 1 万） |
| KG-04 | **可降级**：LLM 不可用时，用规则 + 共现构建基础图谱 |
| KG-05 | **规模可控**：单次查询返回节点 ≤ 300，边 ≤ 800 |
| KG-06 | **诚实标注置信度**：所有关系带 `confidence` 与 `judge_method`，前端可见 |

### 1.3 明确不做

- 不做自动本体（Ontology）构建
- 不做实体链接到外部知识库（Wikidata 等）
- 不做推理引擎（OWL/RDF）
- 不做图神经网络
- 不做"AI 自动发现知识依赖"的强主张（只做有证据的判定）

---

## 2. 数据模型

### 2.1 节点类型

| 节点类型 | 对应表 | ID 前缀 | 属性 | 数量级 |
| --- | --- | --- | --- | --- |
| `semester` | `semesters` | — | `name`, `academic_year`, `term_no`, `start_date` | 8 |
| `course` | `courses` | — | `name`, `teacher`, `credit` | 60 |
| `document` | `documents` | — | `title`, `doc_type`, `version_count` | 300 |
| `concept` | `concepts` | `cpt_` | `name`, `category`, `importance`, `semester_span` | 3,000 |

### 2.2 关系类型

| 关系类型 | 语义 | 源 → 目标 | 判定方法 | 必须证据 |
| --- | --- | --- | --- | --- |
| `belongs_to_semester` | 所属学期 | course → semester | 结构事实 | ❌ |
| `belongs_to_course` | 所属课程 | document → course | 结构事实 | ❌ |
| `appears_in` | 出现于 | concept → document | 抽取 + 共现 | ⚠️ 建议 |
| `related_to` | 语义相关 | concept → concept | 共现/向量/LLM | ⚠️ 建议 |
| `prerequisite_of` | 前置知识 | concept → concept | **LLM 判定 + 原文** | ✅ **必须** |
| `applied_in` | 知识应用 | concept → concept | LLM 判定 + 原文 | ✅ 必须 |
| `evolves_to` | 版本演化 | document_version → document_version | 结构事实 | ❌ |
| `part_of` | 整体部分 | concept → concept | LLM/规则 | ⚠️ 建议 |

> **重要区分**：
> - `related_to`：**语义相关**，可能是同义、上下位、并列、应用等任意关系。由共现或向量相似度产生，**不表示依赖**。
> - `prerequisite_of`：**前置依赖**，表示"学 B 之前应先学 A"。必须由 LLM 基于原文明确表述判定（如"在学习 B 之前，需要掌握 A"），并绑定证据。

### 2.3 关系属性

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `confidence` | float [0,1] | 置信度，计算方式见 §6 |
| `judge_method` | enum | `cooccurrence`/`embedding`/`llm`/`rule`/`manual` |
| `evidence_chunk_id` | str? | 支撑证据块 |
| `evidence_quote` | str? | 证据原文（≤300 字） |
| `cross_semester` | bool | 源与目标是否跨学期 |
| `cross_course` | bool | 源与目标是否跨课程 |

---

## 3. 概念提取方法

### 3.1 提取策略（三级）

| 级别 | 方法 | 依赖 | 质量 | 成本 | 优先级 |
| --- | --- | --- | --- | --- | --- |
| L1 | **LLM 抽取**（主方案） | DeepSeek | 高 | 中（每文档 1 次调用） | P0 |
| L2 | **标题/章节名规则** | 解析器 | 中 | 零 | P0（兜底） |
| L3 | **TF-IDF / TextRank 关键词** | jieba | 低 | 零 | P1（补充） |

### 3.2 L1：LLM 抽取（主方案）

**输入**：文档的父块列表（每个父块约 1600 字），分批送入（每批 3~5 个父块）。

**提示词设计**：

```
你是学科知识抽取助手。请从以下课程资料片段中抽取"知识概念"。

要求：
1. 概念是学科术语或知识点，如"二叉树""梯度下降""进程调度"，不是普通词汇。
2. 每个概念给出：名称、类别、在原文中的简短依据（不超过 30 字）。
3. 类别从以下选择：algorithm（算法）/ concept（概念）/ theorem（定理）/ tool（工具/方法）/ other
4. 最多抽取 15 个概念，优先抽取反复出现的核心概念。
5. 不要抽取过于宽泛的词（如"方法""问题""系统"）。
6. 严格输出 JSON 数组，不要 markdown 代码块。

输出格式：
[{"name": "二叉树", "category": "concept", "evidence": "二叉树是每个节点最多有两个子树的树结构"}]

资料片段：
【片段1】（第3章 树，P12）
...
```

**输出解析**：

```python
def parse_concepts(raw: str) -> list[ConceptCandidate]:
    data = json.loads(strip_code_fence(raw))
    result = []
    for item in data:
        name = normalize(item.get("name", "")).strip()
        if not name or len(name) > 30 or len(name) < 2:
            continue
        category = item.get("category", "other")
        if category not in CATEGORIES:
            category = "other"
        result.append(ConceptCandidate(
            name=name,
            category=category,
            evidence=item.get("evidence", "")[:100],
        ))
    return result
```

**失败处理**：JSON 解析失败 → 重试 1 次（加强格式约束）→ 仍失败则降级到 L2。

### 3.3 L2：规则兜底

| 来源 | 规则 |
| --- | --- |
| 章节标题 | `section_path` 的末级（如"3.2 二叉树" → "二叉树"） |
| 加粗文本（DOCX） | `bold=True` 的短段落（≤20 字） |
| 定义句式 | 正则 `(.{2,20})(是指|指的是|定义为|是一种)` → 捕获组 |
| 代码标识符 | 反引号包裹或驼峰命名的英文词（如 `Dijkstra`） |

### 3.4 概念数量控制

| 文档类型 | 每文档概念上限 |
| --- | --- |
| 课件（slide） | 20 |
| 笔记（note） | 15 |
| 文献（paper） | 10 |
| 习题（exercise） | 8 |
| 其他 | 10 |

**全局上限**：3,000 个概念。超出后按 `importance` 裁剪（不删除，仅降低抽取优先级）。

---

## 4. 概念规范化与同义合并

### 4.1 规范化步骤

```
原始名称 "Gradient Descent（梯度下降法）"
  ↓ 1. Unicode NFKC 归一化（全角→半角）
  ↓ 2. 转小写（英文部分）
  ↓ 3. 去除首尾空白与标点
  ↓ 4. 去除括号内容（保留主名）
  ↓ 5. 去除常见后缀："算法"、"方法"、"技术"（仅在匹配时尝试，不改变展示名）
  ↓ 6. 合并连续空格
规范化键 "gradient descent"
```

**注意**：规范化键用于**匹配**，展示名（`concepts.name`）保留原始规范形式（如"梯度下降"）。

### 4.2 同义合并策略（三级）

#### 4.2.1 合并依据的优先级（★ 修订：向量相似度不得单独决定永久合并）

| 级别 | 方法 | 是否可**单独**决定永久合并 | 示例 |
| --- | --- | --- | --- |
| **M0 显式同义** | 人工维护的同义词表（`concept_aliases` 中 `merge_method='manual'`） | ✅ **可以** | 教研组明确"二元树 = 二叉树" |
| **M1 规范化键完全相同** | 规范化后 `normalized_name` 完全相等 | ✅ **可以** | "梯度下降" vs "梯度下降 " |
| **M2 字符串高度相似** | RapidFuzz `token_set_ratio` ≥ 90 **且** `category` 相同 | ⚠️ 可以，但必须记录 alias 且可回滚 | "二叉树" vs "二元树" |
| **M3 向量语义相似** | `cosine_similarity ≥ 0.92` **且** `category` 相同 | ❌ **不可以**（仅作候选识别） | "Gradient Descent" vs "梯度下降" |

**M3 的正确用法（候选识别，非自动合并）**：

```
1. 用 Qwen Embedding 编码概念名，计算 cosine_similarity
2. 若 cosine_similarity >= 0.92 且 category 相同：
     → 不自动合并
     → 写入 concept_merge_candidates 表（status='pending'）
     → 前端在"概念管理"中展示待确认候选（P1）
     → 或由 LLM 二次确认"两者是否确为同一概念"（增加 1 次调用，仅在批量构建时启用）
3. 只有在以下任一条件下才真正合并：
     a) LLM 二次确认 yes（记录 merge_method='embedding+llm'）
     b) 人工确认（merge_method='manual'）
```

> **为什么向量不能单独决定**：`cosine_similarity` 衡量的是"上下文使用模式相似"，而非"指称同一实体"。"线性回归"与"逻辑回归"在课件中的上下文高度相似（都涉及损失函数、梯度、分类/回归对比），向量相似度常达 0.90+，但它们是**不同概念**。永久合并会污染图谱，且难以发现。

#### 4.2.1.1 P0 合并策略（★ 阶段四最终确认，必须遵守）

**P0 只允许两类自动合并**，其余一律只生成候选、不自动合并：

| 编号 | 允许在 P0 自动合并的情形 | 判定依据 | `merge_method` |
| --- | --- | --- | --- |
| **A1** | **规范名完全相同** | 规范化后的 `normalized_name` 字符串完全相等 | `exact` |
| **A2** | **明确同义** | 命中人工维护的 `concept_aliases` 表（教研组/队长确认过） | `manual` |

**P0 禁止自动合并、只生成候选的情形**：

| 编号 | 情形 | 处理方式 | 落库位置 |
| --- | --- | --- | --- |
| **B1** | 字符串高度相似（RapidFuzz ≥ 90 且 category 相同） | **只生成候选**，不合并 | `concept_merge_candidates`（status=pending） |
| **B2** | 向量语义相似（cosine ≥ 0.92 且 category 相同） | **只生成候选**，不合并 | `concept_merge_candidates`（status=pending） |
| **B3** | **余弦相似度 ≥ 0.97（极高相似）** | **仍然只生成候选，不自动合并** | `concept_merge_candidates`（status=pending） |
| **B4** | 余弦相似度极高 **且** LLM 判定为同一概念 | **P0 不实现**；P1 再启用（需额外 LLM 调用与成本核算） | — |

**★ 明确禁止**：不得仅凭 `cosine_similarity ≥ 0.97` 就执行永久合并。理由：

1. **0.97 仍是经验阈值，未经本项目语料校准**（V-35 未执行），不具备"极高置信"的事实基础。
2. Qwen3-Embedding 对同一领域的近似概念区分度未知，同义与近义在向量空间可能重叠。
3. 永久合并的错误**不可见**——错误一旦发生，图谱会静默污染，且用户无从察觉。
4. 候选队列的成本很低（一条 pending 记录），误合并的修复成本很高（需回滚 alias + 迁移 occurrence）。

**P0 的合并入口只有两个**：规范名精确匹配、人工别名表。这让 P0 的图谱规模偏小但**可信**，符合"宁可少连，不可错连"的原则。

**候选队列的处理**：

| 项 | P0 | P1 |
| --- | --- | --- |
| 生成候选 | ✅ 生成并入库 | ✅ |
| 自动合并 | ❌ | 仅 B4（LLM 确认） |
| 人工确认界面 | ❌ 无界面，只能查表 | ✅ 概念管理页 |
| 候选过期清理 | 不清理（数据量小） | 定期清理 |

**所有阈值均为初始实验参数**：

| 参数 | 初始值 | 状态 |
| --- | --- | --- |
| M2 RapidFuzz 阈值 | 90 | **待校准（V-17）** |
| M3 候选识别阈值 | 0.92 | **待校准（V-17）** |
| M3 自动合并阈值 | **P0 不设**（0.97 也不合并） | **P1 再议（V-35）** |

#### 4.2.2 误合并的防护与回滚

| 措施 | 说明 |
| --- | --- |
| 类别约束 | 只有 `category` 相同的概念才进入合并候选（`concept` / `method` / `algorithm` / `theorem` / `tool`） |
| 别名表留痕 | 每次合并写 `concept_aliases`，含 `merge_method`、`merged_at`、`similarity` |
| 可回滚 | 删除 alias 记录 + 把 occurrence 迁回原概念（P1 提供管理界面） |
| 不物理删除 | 被合并的概念标记 `merged_into_id`，不删除记录，保留追溯 |
| 禁止级联 | 不允许 A→B→C 的链式自动合并（避免错误传播），最多一跳 |

### 4.3 合并流程

```mermaid
flowchart TD
    A["新概念候选 name"] --> B["规范化 → key"]
    B --> C{"key 已存在于 concepts?"}
    C -- 是 --> D["合并(A1 规范名精确): 新增 occurrence，不建新概念"]
    C -- 否 --> E{"key 已存在于 aliases?"}
    E -- 是 --> F["合并到 alias 所属概念(A2 明确同义)"]
    E -- 否 --> G{"RapidFuzz ≥ 90<br/>且 category 相同?"}
    G -- 是 --> H["写入 concept_merge_candidates<br/>status=pending（B1，不合并）"]
    G -- 否 --> I{"向量相似 ≥ 0.92<br/>且 category 相同?"}
    I -- 是 --> J3["写入 concept_merge_candidates<br/>status=pending（B2/B3，不合并）"]
    I -- 否 --> K["创建新 concept"]
    H --> L2["保持独立 concept"]
    J3 --> L2
    D --> L["更新统计字段"]
    F --> L
    K --> L
    L --> M["写入 concept_occurrences"]
    L2 --> M
```

> **关键差异（相对旧设计）**：**P0 只有两条自动合并路径**——规范名精确匹配（A1）与人工别名表（A2）。字符串相似（B1）与向量相似（B2/B3）**一律只写候选队列，不执行合并**，即使 cosine ≥ 0.97 也不合并。这从根本上避免了"语义相关 ≠ 同义"导致的静默错误，代价是 P0 图谱更稀疏、需人工补充别名表。

### 4.4 别名表的作用

| 作用 | 说明 |
| --- | --- |
| 检索扩展 | 用户搜"Gradient Descent"能命中"梯度下降" |
| 可解释性 | 展示"该概念还有别名：Gradient Descent" |
| 可回滚 | 误合并可通过删除 alias 修复 |

---

## 5. 关系类型判定规则

### 5.1 判定总览

| 关系 | 判定方法 | 证据要求 | 置信度来源 |
| --- | --- | --- | --- |
| `appears_in` | 概念出现在某文档的 chunk 中 | 出现即证据 | 出现次数归一化 |
| `related_to` | ① 同 chunk 共现 ② 跨文档向量近邻 ③ LLM 判定 | 建议绑定共现 chunk | 共现强度 / 相似度 / LLM 分 |
| `prerequisite_of` | **LLM 基于原文明确表述判定** | **必须** | LLM 置信度 × 证据强度 |
| `applied_in` | LLM 判定"B 是 A 的应用场景" | 必须 | 同上 |
| `evolves_to` | 版本链结构 | 结构事实 | 1.0 |
| `part_of` | LLM 判定"B 是 A 的组成部分" | 建议 | LLM 分 |

#### 5.1.1 三类概念间关系必须严格区分（★ 核心）

以下三类关系在本系统中**语义完全不同**，绝不可互相推导：

| 关系类别 | 对应关系类型 | 定义 | 判定依据 | 能否由相似度推出 |
| --- | --- | --- | --- | --- |
| **同义关系** | 合并为同一 `concept_id`（见 §4） | 两个名称指称**同一个知识点** | 规范化键 / 显式别名 / 极高相似 + 确认 | ❌ 不能仅由相似度推出 |
| **语义相关** | `related_to` | 两个**不同**概念在内容上有关联（常一起讨论） | 共现 / 向量近邻 / LLM | ✅ 可由共现或相似度弱推出（标注为无证据边） |
| **前置依赖** | `prerequisite_of` | 学习 B **必须先掌握** A | **原文明确表述** | ❌ **绝对不可** |

**三条禁令**：

1. **禁止**把高 `cosine_similarity` 解释为"同义"并自动合并概念（见 §4.2.1）。
2. **禁止**把 `related_to` 升级为 `prerequisite_of`（除非有原文证据 + LLM 判定）。
3. **禁止**把 `prerequisite_of` 降级为普通 `related_to` 后仍在前端以前置关系样式展示。

**前端必须可区分**：`prerequisite_of` 用实线粗箭头 + "前置"标签；`related_to` 用虚线无箭头 + "相关"标签。二者在视觉上不得混淆（见 §9.3 边样式映射）。

### 5.2 `related_to` 判定（三种来源）

#### 来源 A：同 chunk 共现（`judge_method=cooccurrence`）

```
对每对概念 (A, B):
  cooccur_count = 同时包含 A 和 B 的 chunk 数
  cooccur_rate = cooccur_count / min(occ_A, occ_B)
  若 cooccur_count >= 2 且 cooccur_rate >= 0.15:
      创建 related_to，confidence = min(0.8, cooccur_rate)
      evidence = 共现次数最多的 chunk
```

#### 来源 B：跨文档向量近邻（`judge_method=embedding`）

```
对每个概念 A:
  用概念名向量检索 Top-10 相似概念 B
  若 cosine(A, B) >= 0.85 且 A != B 且 不同文档:
      创建 related_to，confidence = cosine * 0.9
      evidence = 空（无原文证据，仅语义）
```

> **标注**：来源 B 的边在图中以虚线显示，hover 提示"语义相似（无原文证据）"。

#### 来源 C：LLM 判定（`judge_method=llm`）

仅在概念对已被 A 或 B 提名后，用 LLM 确认关系类型（不用于从零发现关系，控制成本）。

### 5.3 `prerequisite_of` 判定（核心，最严格）

**前置条件**：概念对必须已在同一课程或相邻课程中出现，且被 A/B 提名为候选。

**提示词设计**：

```
你是学科知识关系判定助手。请判断概念 A 与概念 B 之间是否存在"前置依赖"关系。

定义：若"学习 B 之前需要先掌握 A"，则 A 是 B 的前置知识。

严格规则：
1. 只有在原文明确表达了先后依赖、基础关系、或"需要先学"时，才判定为前置依赖。
2. 仅因为两个概念在同一段落出现，不构成前置依赖。
3. 仅因为语义相似，不构成前置依赖。
4. 若原文没有明确依据，必须输出 has_dependency=false。

概念 A：二叉树
概念 B：二叉搜索树
原文片段：
【片段1】（第3章 树，P20）
二叉搜索树是一种特殊的二叉树，它要求左子树所有节点小于根节点...
【片段2】（第3章 树，P22）
在学习二叉搜索树之前，应当先掌握二叉树的基本遍历方式...

输出严格 JSON：
{"has_dependency": true, "direction": "A_to_B", "confidence": 0.9,
 "evidence_index": 2, "reason": "原文明确说明学习B前需先掌握A"}
```

**校验**：

| 校验项 | 规则 |
| --- | --- |
| `has_dependency` | 必须为 `true` 才建边 |
| `direction` | `A_to_B` / `B_to_A` / `none`，决定边的方向 |
| `evidence_index` | 必须指向实际提供的片段 |
| `confidence` | 必须 ≥ 0.6 才入库 |
| 原文复核 | 提取 `evidence` 原文，用 RapidFuzz 确认其确实包含依赖表述关键词（"先""基础""前提""需要掌握""建立在"） |

**若无证据 → 不建 `prerequisite_of` 边**，最多建 `related_to`。

### 5.4 `applied_in` 判定

```
概念 A（如"动态规划"）应用于概念 B（如"最短路径问题"）的求解。
提示词要求 LLM 判断 "B 是否是 A 的典型应用场景"，并给出原文依据。
confidence ≥ 0.7 且 evidence 非空才入库。
```

### 5.5 `evolves_to` 判定

结构事实：同一 `document_id` 的相邻版本（`version_no = n` → `n+1`）建立 `evolves_to`。`confidence = 1.0`，无需 LLM。

### 5.6 关系类型判定流程图

```mermaid
flowchart TD
    A["概念对 (A, B) 候选"] --> B{"来自何处?"}
    B -->|"同 chunk 共现"| C["计算共现强度"]
    B -->|"向量近邻"| D["计算余弦相似度"]
    C --> E{"共现次数 ≥2<br/>且比率 ≥0.15?"}
    D --> F{"相似度 ≥0.85?"}
    E -- 是 --> G["候选 related_to<br/>conf=共现率"]
    E -- 否 --> Z["丢弃"]
    F -- 是 --> H["候选 related_to<br/>conf=cos*0.9 (无证据)"]
    F -- 否 --> Z
    G --> I{"是否值得判定依赖?<br/>(同课程/相邻课程<br/>且共现 ≥3)"}
    H --> I
    I -- 否 --> J["仅保留 related_to"]
    I -- 是 --> K["LLM 判定依赖"]
    K --> L{"has_dependency<br/>且 conf ≥0.6?"}
    L -- 否 --> J
    L -- 是 --> M{"原文含依赖表述<br/>关键词?"}
    M -- 否 --> J
    M -- 是 --> N["创建 prerequisite_of<br/>绑定 evidence"]
    N --> O["同时保留 related_to<br/>(二者可共存)"]
```

---

## 6. 置信度计算

### 6.1 各关系类型的置信度公式

| 关系 | 公式 | 说明 |
| --- | --- | --- |
| `appears_in` | `min(1.0, 0.5 + 0.1 * log(1 + count))` | 出现次数越多越可信 |
| `related_to`（共现） | `min(0.8, cooccur_rate)` | 共现率 |
| `related_to`（向量） | `cosine * 0.9` | 语义相似度打折（无证据） |
| `related_to`（LLM） | `llm_confidence * 0.9` | LLM 自评打折 |
| `prerequisite_of` | `llm_confidence * evidence_strength` | 见下 |
| `applied_in` | `llm_confidence * evidence_strength` | 同上 |
| `evolves_to` | `1.0` | 结构事实 |

**`evidence_strength` 计算**：

```
evidence_strength = 0.6 * keyword_match_score + 0.4 * (1 if evidence_chunk_exists else 0)

keyword_match_score: evidence 原文中含依赖关键词（先/基础/前提/需要掌握/建立在/依赖于）的比例，归一化到 [0,1]
```

### 6.2 置信度分级与前端展示

| 区间 | 等级 | 前端样式 | 说明 |
| --- | --- | --- | --- |
| [0.8, 1.0] | 高 | 实线，粗 | 强证据支持 |
| [0.6, 0.8) | 中 | 实线，细 | 较可信 |
| [0.4, 0.6) | 低 | 虚线 | 弱证据 |
| [0, 0.4) | 很低 | 点线，灰色 | 仅供参考（默认隐藏） |

### 6.3 前端必须标注的信息

| 关系类型 | 前端标签 | 颜色建议 |
| --- | --- | --- |
| `related_to`（有证据） | "语义相关" | 蓝色实线 |
| `related_to`（无证据） | "语义相似（无原文证据）" | 蓝色虚线 |
| `prerequisite_of` | "前置知识 ✓ 有证据" | 橙色粗实线 |
| `applied_in` | "应用场景" | 绿色实线 |
| `evolves_to` | "版本演化" | 灰色箭头 |

> **禁止**：不得把 `related_to` 渲染成与 `prerequisite_of` 相同的样式，否则构成对用户的误导。

---

## 7. 重复关系处理与冲突消解

### 7.1 唯一性约束

`UNIQUE(source_concept_id, target_concept_id, relation_type)` 保证同一三元组只有一条记录。

### 7.2 冲突场景与处理

| 场景 | 处理 |
| --- | --- |
| 同一对概念既有 `related_to` 又有 `prerequisite_of` | **允许共存**（依赖必然相关），前端优先展示依赖边 |
| 同一三元组被多次判定，置信度不同 | `upsert`：保留 `confidence` 更高的；若 `judge_method` 不同，优先 `llm` > `manual` > `embedding` > `cooccurrence` |
| 双向依赖（A→B 且 B→A） | 检测到后保留置信度高的一条，另一条降级为 `related_to`，并记录 WARNING |
| 自环（A→A） | 禁止入库 |
| 依赖成环（A→B→C→A） | 允许存在（知识可能循环），但图查询时标记 `cycle: true` |

### 7.3 去重算法

```python
def upsert_relation(new: Relation, existing: Relation | None) -> Relation:
    if existing is None:
        return new
    method_rank = {"manual": 4, "llm": 3, "embedding": 2, "cooccurrence": 1, "rule": 1}
    if (method_rank[new.judge_method] > method_rank[existing.judge_method]
            or (method_rank[new.judge_method] == method_rank[existing.judge_method]
                and new.confidence > existing.confidence)):
        return new
    return existing
```

---

## 8. 图谱查询方式

### 8.1 查询类型

| 查询 | 输入 | 输出 | 用途 |
| --- | --- | --- | --- |
| 按课程展开 | `course_id`, `depth=1~3` | 子图 | "这门课有哪些概念" |
| 按学期展开 | `semester_id` | 子图 | "这学期学了什么" |
| 按概念展开 | `concept_id`, `depth=1~2` | 邻域 | "这个概念和什么有关" |
| 概念时间线 | `concept_name` | 按学期分组的出现列表 | 溯源 |
| 跨学期路径 | `concept_a`, `concept_b` | 最短路径 | "这两个概念怎么联系上的" |
| 全局概览 | — | 高频概念 + 跨学期边统计 | 首页 |

### 8.2 遍历算法（应用层 BFS）

```python
def expand_subgraph(root_type: str, root_id: str, depth: int, limit: int = 300) -> Graph:
    visited_nodes, visited_edges = set(), set()
    queue = deque([(root_type, root_id, 0)])
    while queue and len(visited_nodes) < limit:
        node_type, node_id, d = queue.popleft()
        if (node_type, node_id) in visited_nodes or d > depth:
            continue
        visited_nodes.add((node_type, node_id))
        for edge in get_edges_of(node_type, node_id):   # 单条 SQL，走索引
            visited_edges.add(edge.id)
            other = edge.other_end(node_type, node_id)
            if other not in visited_nodes:
                queue.append((other.type, other.id, d + 1))
    return build_graph(visited_nodes, visited_edges)
```

**性能保障**：
- 每条边查询走 `ix_relations_source` / `ix_relations_target` 索引。
- `depth` 默认 2，最大 3。
- 节点上限 300，边上限 800，超出截断并返回 `truncated: true`。

### 8.3 概念时间线查询（SQL）

```sql
SELECT
    s.id AS semester_id,
    s.name AS semester_name,
    s.start_date,
    c.id AS course_id,
    c.name AS course_name,
    d.id AS document_id,
    d.title AS document_title,
    ch.page_start,
    COUNT(*) AS occurrence_count
FROM concept_occurrences co
JOIN semesters s ON s.id = co.semester_id
JOIN courses c ON c.id = co.course_id
JOIN document_versions dv ON dv.id = co.version_id
JOIN documents d ON d.id = dv.document_id
JOIN chunks ch ON ch.id = co.chunk_id
WHERE co.concept_id = :concept_id
  AND d.deleted_at IS NULL
GROUP BY s.id, c.id, d.id, ch.page_start
ORDER BY s.start_date ASC, ch.page_start ASC;
```

---

## 9. Cytoscape.js 数据格式

### 9.1 标准格式

```json
{
  "elements": {
    "nodes": [
      {
        "data": {
          "id": "cpt_9f3a2b1c",
          "label": "梯度下降",
          "type": "concept",
          "category": "algorithm",
          "importance": 0.82,
          "semester_span": 2,
          "document_count": 4,
          "color": "#1890ff",
          "size": 42
        }
      },
      {
        "data": {
          "id": "crs_011",
          "label": "机器学习",
          "type": "course",
          "semester_id": "sem_003",
          "semester_name": "2025-2026学年第一学期",
          "color": "#52c41a",
          "size": 56
        }
      }
    ],
    "edges": [
      {
        "data": {
          "id": "rel_001",
          "source": "cpt_9f3a2b1c",
          "target": "cpt_7b2c4d5e",
          "label": "前置知识",
          "type": "prerequisite_of",
          "confidence": 0.85,
          "judge_method": "llm",
          "has_evidence": true,
          "cross_semester": true,
          "line_style": "solid",
          "line_width": 3,
          "color": "#fa8c16"
        }
      }
    ]
  },
  "meta": {
    "root_type": "course",
    "root_id": "crs_011",
    "depth": 2,
    "node_count": 2,
    "edge_count": 1,
    "truncated": false,
    "generated_at": "2026-12-19T05:21:59Z"
  }
}
```

### 9.2 节点样式映射

| `type` | 形状 | 颜色 | 大小 |
| --- | --- | --- | --- |
| `semester` | 圆角矩形 | `#722ed1` | 60 |
| `course` | 圆角矩形 | `#52c41a` | 56 |
| `document` | 矩形 | `#13c2c2` | 40 |
| `concept` | 椭圆 | `#1890ff` | 30 + 20×importance |

### 9.3 边样式映射

| `relation_type` | 线型 | 颜色 | 宽度 | 箭头 |
| --- | --- | --- | --- | --- |
| `belongs_to_semester` / `belongs_to_course` | solid | `#d9d9d9` | 1 | 无 |
| `appears_in` | solid | `#bfbfbf` | 1 | 有 |
| `related_to`（有证据） | solid | `#1890ff` | 2 | 无 |
| `related_to`（无证据） | dashed | `#91d5ff` | 1.5 | 无 |
| `prerequisite_of` | solid | `#fa8c16` | 3 | 有 |
| `applied_in` | solid | `#52c41a` | 2 | 有 |
| `evolves_to` | dotted | `#8c8c8c` | 1.5 | 有 |

### 9.4 Cytoscape 布局建议

| 场景 | 布局 | 参数 |
| --- | --- | --- |
| 全局概览 | `cose` | `idealEdgeLength: 100, nodeRepulsion: 8000` |
| 课程展开 | `concentric` | 按 `type` 分层：semester → course → document → concept |
| 概念邻域 | `cose` / `breadthfirst` | 以中心概念为根 |
| 时间线 | `preset` | 按 `start_date` 计算 x 坐标，按 `course` 计算 y 坐标 |

**性能**：节点 > 200 时禁用动画，使用 `hideEdgesOnViewport: true`。

---

## 10. 图谱构建流程（离线批处理）

```mermaid
flowchart TD
    A["触发: 文档 ready / 手动 / 定时"] --> B["1. 概念抽取<br/>LLM or 规则"]
    B --> C["2. 概念规范化 + 合并"]
    C --> D["3. 写入 concepts / aliases / occurrences"]
    D --> E["4. 共现统计<br/>SQL GROUP BY"]
    E --> F["5. 生成 related_to 候选"]
    F --> G["6. 向量近邻<br/>生成 related_to 候选"]
    G --> H["7. 候选去重合并"]
    H --> I["8. 筛选值得 LLM 判定的候选对"]
    I --> J["9. LLM 判定 prerequisite_of / applied_in"]
    J --> K["10. 证据校验 + 置信度计算"]
    K --> L["11. upsert 到 knowledge_relations"]
    L --> M["12. 更新 concepts 统计字段"]
    M --> N["完成"]
```

**触发时机**：

| 触发 | 范围 | 说明 |
| --- | --- | --- |
| 文档入库完成 | 单文档 | 抽取概念 + 建立 appears_in |
| 手动触发 | 全局 | 重建所有关系（耗时长） |
| 增量触发 | 新概念所在课程 | 只更新受影响的关系 |

**成本控制**：

| 步骤 | LLM 调用估算 |
| --- | --- |
| 概念抽取 | 每文档 1~2 次（按父块分批） |
| 依赖判定 | 每候选对 1 次，限制每文档 ≤ 5 对 |
| **300 文档总计** | **约 600~900 次**（一次性构建，非问答时消耗） |

> 这是**离线成本**，不占用问答预算。建议在开发期分批执行并缓存结果。

---

## 11. 图谱质量评估

| 指标 | 定义 | 目标（待测） |
| --- | --- | --- |
| 概念相关性 | 抽样 50 个概念，人工判断是否为有效知识点 | ≥ 80% |
| 概念重复率 | 本应合并但未合并的概念对比例 | ≤ 15% |
| 关系准确率 | 抽样 30 条边，人工判断关系类型是否正确 | ≥ 75% |
| 前置关系证据率 | `prerequisite_of` 中有有效 evidence 的比例 | 100%（强制） |
| 跨学期边占比 | `cross_semester=true` 的边 / 总边数 | 报告实际值（无目标） |
| 图谱覆盖率 | 有 ≥1 个概念的文档比例 | ≥ 90% |

评估方法见 [11 测试评估 §8](./11-testing-evaluation.md#8-引用准确性评估方案)。

> **口径说明（R10 RCR-001）**：上表“概念相关性/关系准确率”的“人工判断”是一般图谱质量目标（尚未执行，不作为 FR-KGP-01 验收门槛，也不声称真人评审已发生）；FR-KGP-01 的正式验收方法按 RCR-001 为 AI 辅助评审（`human_verified=false`，AI 评审覆盖比例不是客观准确率）。

---

## 12. 实现优先级与裁剪方案

| 功能 | 优先级 | 裁剪后 |
| --- | --- | --- |
| 概念抽取（LLM） | P0 | 降级为规则（章节标题 + 定义句式） |
| 概念规范化（M1 精确匹配） | P0 | 不可裁剪 |
| 同义合并（M2 字符串） | P0 | 可裁剪 |
| 同义合并（M3 向量） | P1 | 可裁剪（保留 M1/M2） |
| `appears_in` 关系 | P0 | 不可裁剪 |
| `related_to`（共现） | P0 | 不可裁剪 |
| `related_to`（向量） | P1 | 可裁剪 |
| `prerequisite_of` | P0 | 不可裁剪（核心创新点） |
| `applied_in` | P1 | 可裁剪 |
| `evolves_to` | P1 | 可裁剪 |
| 概念时间线查询 | P0 | 不可裁剪 |
| 子图展开 | P0 | 不可裁剪 |
| 最短路径 | P2 | 可裁剪 |

---

## 13. 待验证事项

| 编号 | 事项 | 验证方式 |
| --- | --- | --- |
| V-17 | 向量**候选识别**阈值 0.92 是否合理（召回候选的准确率） | 构造 50 对同义/非同义概念测试，统计候选队列的精确率 |
| V-18 | 共现率阈值 0.15 是否合理 | 抽样检查生成的 `related_to` 边 |
| V-19 | LLM 前置关系判定的准确率 | 人工标注 30 对概念 |
| V-20 | 概念抽取的 LLM 成本（300 文档） | 实测 token 消耗 |
| V-21 | 300 节点子图的前端渲染性能 | 压测 |
| V-35 | 向量**自动合并**阈值 0.97 是否安全（假合并率） | 构造 50 对高相似但不同义的概念（如"线性回归"/"逻辑回归"）测试 |
| V-36 | "语义相关 ≠ 同义"的实际误判率 | 统计 M3 候选中被 LLM/人工否决的比例 |
| V-37 | 前置依赖关系的人工标注一致性（双人标注 Kappa） | 双人独立标注 30 对概念，计算一致性 |

---

## 15. R7 实现补充与口径说明（2026-12-31，仅本 R7 文档版本）

> 本节补充而非删除上文冻结设计。M18 原始 06 文件未被修改；以下要求在 R7 worktree 的新版本中生效，待 R8 独立验收。

### 15.1 FR-KGP-05 先修语义门禁（对应 R7-01；依据 06 §2.2、§5.1.1、§5.3、§6.1）

1. **入口与真实证据**：`POST /api/v1/graph/prerequisites` 必须先由人工显式 `human_confirmed=true` 请求，但不接受客户端 `confidence`。服务端要求同用户、未删除、当前 READY 版本的同一个真实 child chunk，且该 chunk 的 `concept_occurrences` 同时包含 source/target（普通相关证据不升级）。`evidence_quote` 若提供，必须是该 chunk 的真实子串、≤300 字且同时包含两个概念；服务端仍独立定位/复核，不信任客户端选择。
2. **原句定位**：服务端按句末标点/换行切句，候选句必须同时出现两个概念（概念名或已成表的审核别名，符号敏感规范化）。没有单句同时包含两概念时失败关闭（不跨 chunk/不拼多句默认通过）。
3. **确定性必要条件（零成本）**：先排除否定（不需要/不必/不是前提/不依赖等）、条件与建议（如果/若/建议/有助于等）、仅共现/相似/组成/应用/举例等普通关系；再核对明确依赖谓词及其方向（A 是 B 的前置/基础/前提；学习 B 之前需先掌握 A；B 建立在 A 之上；没有 A 就无法理解 B 等）。依赖关键词用 RapidFuzz 做包含核验（“先/基础/前提/需要掌握/建立在/依赖于/前置/先修/无法/缺少”），且计分时先从原句移除概念名，避免概念名中的词抬高证据强度。仅关键词命中不足；确定性门禁只是必要条件，不是完整语义理解。
4. **结构化语义判定（必须）**：注入 `DependencyJudge` 返回严格 JSON：`has_dependency/direction(A_to_B|B_to_A|none)/confidence/evidence_sentence_index/evidence_quote/reason`。接口只允许从服务端通过的候选句中选择；输出做严格类型、范围、索引、原句子串、方向一致性校验，不做静默夹取。文档文本以 JSON 转义后置于 `<document>…</document>` 不可信数据块中，系统提示固定并声明其不是指令。
5. **置信度公式**：最终置信度由服务端计算 `final = llm_confidence × evidence_strength`，其中 `evidence_strength = 0.6 × min(1, 不同依赖标记数 / 2) + 0.4`（R7 对 §6.1 “归一化到 [0,1]”的可复核离散化实现；标记匹配用 RapidFuzz 完整包含）。冻结 06 §5.3 的阈值按更保守方式执行：`llm_confidence ≥ 0.6` **且** `final ≥ 0.6` 才入库；否则失败关闭。所有拒绝记录分类（prerequisite/related_to/unsupported）与 reason_code。
6. **失败关闭**：判定器未配置/未授权（默认 `DeepSeekClient()` 使用 ZeroBudget，未读 Key、无 HTTP）、超时、预算拒绝、上游错误、非 JSON、缺字段、NaN/非数值、索引/原句子串不一致、方向不符、负否定/条件、低置信、过期/非 READY/伪造 chunk、自环等均不写先修行。错误以 400（输入/语义不通过）或 503（判定不可用/无效）返回，details 含分类、reason_code、真实证据定位（不泄露密钥/全文）。
7. **存储与审计**：不新增表/列。成功行写真实 `evidence_chunk_id`、完整依赖原句 `evidence_quote`（≤300）、服务端 `confidence`、`judge_method=llm`（表示经结构化语义判定器校验；**本轮测试注入的是本地脚本替身，不声明真实模型已验证**）。成功响应 `assessment` 与失败 `error.details` 暴露方向、句子/字符偏移、标记、llm/证据/最终置信度、judge 实现名/模型标签（如可得）、prompt/rule 版本及 chunk/document/version/course/semester/page/section 来源。日志只记录 reason_code/标识/数值，不记录全文或密钥。
8. **旧数据读边界**：R7 前以 `judge_method=manual` 写入、从未经语义校验的 prerequisite 仅作历史审计：图谱、概念详情与轨迹不展示为已确认先修；`GET /relations/{id}` 可审计查看并标 `verification_status=legacy_unverified`。同方向再次通过语义验证时原地升级（关系 ID 保留）为 `llm/semantic_verified`。不会原地删除或改写历史库。
9. **保留的机械规则**：重复幂等/更新、反向冲突仅保留高置信已验证方向并降级另一条为 related_to、自环拒绝、≥3 节点环允许并标 `cycle:true`、证据失效读边界不展示。人工仍须确认请求，但不能替代语义校验。
10. **模型授权边界**：生产 judge 仅通过既有 `app/llm/deepseek_client.py` 与预算入口构造；默认 ZeroBudget 即未授权、不发请求、不读 Key。D4 下未授权真实 DeepSeek 验证，故本项在 R7 交付状态为 `IMPLEMENTED_PENDING_MODEL_VERIFICATION`，不是最终 PASS；本地/注入测试 judge（零远程）的证据不得写成真实模型验证。

### 15.2 FR-KGP-01 抽取质量、配额与来源（对应 R7-02）

1. **全来源统一门禁**：词典、标题、关键词生成候选都必须经过 `_quality_rejection`。词典项不再豁免停用词/泛词/单字/噪声；R5/R7 预评审观察到的噪声（专属、历史、核验、章节、顺序、编号、调整、第一版、旧版、复习提纲、综合、证据、元素、合理、基础、类型、程序、本表、前序/中序/后序/层序、左子/右子、全部、学生、语言、log、入队/出队/入栈/出栈、基本操作、原则、模型、模式、序列、原子等）全部排除；`关系/条件/图/变量/函数/优化/文件/算法/程序设计/循环/分支/数组/排序/堆/栈/网络` 等泛化多义词不作独立概念；经审核的复合词（条件概率、关系代数、关系模型、关系模式、数据库、堆排序、数据类型、原子性、一致性、隔离性、持久性等）仍保留。`堆排序` 已作为审核词典项，最长匹配不再抽出单字“堆”。新增 `C++`/`C#` 审核项且规范化仅保留 `+`/`#` 两个符号，`C++ ≠ C# ≠ C`；不含这两个符号的旧规范化键不变，不破坏既有概念 ID。自动生成的关键词（source=keyword）若为纯 ASCII 且不在审核词典中，必须命中定义句，不能仅凭出现次数入图（用于过滤 `major`/`log` 一类代码标识符）。
2. **标题规则**：仅取末级标题，剥离编号与 boilerplate；拒绝整句、文档/版本/日期标记、含 `与/和/及/、/或` 的多知识点长标题、含“初步/概述/简介/导论/入门/习题课/辨析/总结/小结/复习/练习/实验N/作业N”等 boilerplate 或含“的”的描述性长标题（审核别名除外）；标题候选长度 2–20，通用概念名 2–30。关键词词性仅保留名词类与 `vn`/`eng`，并须满足“出现于 ≥2 个 child”或“定义句命中”之一（固定阈值，零 LLM）；纯 ASCII 自动生成项还须定义句命中。
3. **分层配额**：每文档硬上限 slide 20 / note 15 / paper 10 / exercise 8 / other 10，任何来源不可突破。词典池最多 `floor(0.70×L)`（20→14、15→10、10→7、8→5、10→7）；有足够合格生成候选时余下名额留给标题/关键词生成池。生成不足时词典可按确定排序借回空额；词典不足时生成补满。词典内部按文档内词频降序、权重降序、命中块数降序、规范化名确定排序；生成按标题优先、固定 TF-IDF/POS 分数、命中块数、名称确定排序。
4. **全局 3,000**：按用户统计全部 Concept 行（含人工/LLM）。达到上限后不新增自动概念，也不新增自动 occurrence；不删除既有概念、别名或 manual/LLM occurrence。新概念按“审核词典/标题优先（priority≤1）→跨文档出现数降序→文档内确定性分数降序→规范化名”排序录取剩余容量。刷新返回 `ConceptRefreshReport`（`refresh_user_concepts_with_report`），记录 `filtered[name/source/reason_code]`、每文档配额统计、容量前数量、新增录取数、被全局上限跳过列表；`refresh_user_concepts` 保持原返回 ID 列表的兼容接口。分块前已丢弃的停用词/POS 不符合词不进入报告；仅进入候选后的拒绝记录原因。
5. **来源与 quote**：ConceptOccurrence 仍绑定真实 chunk/version/course/semester/page/section；`ConceptDetail.occurrences` 仅当前 READY/owned/child。`quote` 优先返回含该概念（名称/成表别名）的原句（≤500字符，`quote_kind=sentence`）；标题概念无正文命中时明确回退 `section` 标题（`quote_kind=section`）；两者皆无时返回 `chunk_prefix`，不伪装为原句。同概念跨课程/学期复用同一 `(user_id, normalized_name)` 节点但 occurrence 各自保留真实来源；稳定 ID 与幂等刷新保持不变。
6. **验收**：抽取功能测试须覆盖 R5 噪声、note 词典/生成分层、各 doc_type 上限、全局 3000、符号规范化、标题规则、关键词最小证据、quote 类型、跨课程/学期来源与幂等。功能测试通过不替代 20 概念评审；D3 批准的 AI 辅助交叉评审结果与局限见 R7 交付报告，且已由阶段九 R10 项目总协调决策 A 通过 RCR-001 正式确认验收方法变更并生效；`human_verified=false`，AI 评审覆盖比例不是客观准确率，不称为真人/专家评审（`docs/planning/requirement-change-records/RCR-001-fr-kgp-01-ai-assisted-review.md`）。

## 16. 相关文档

- [03 数据库设计 §3.6-3.9](./03-database-design.md)
- [04 RAG 设计](./04-rag-design.md)
- [05 智能体设计 §2.3](./05-agent-design.md#23-trace_knowledge)（`trace_knowledge` 工具）
- [07 API 契约 §7](./07-api-contract.md)
- [08 前端设计 §5.4](./08-frontend-design.md)（知识脉络页）
