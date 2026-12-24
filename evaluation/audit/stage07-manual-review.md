# 阶段七人工审核表（40 题）

> 当前状态：`v1-draft` 仍是正式保留的原始版本；`v1-candidate` 只是候选修订。任何题目在人工确认前不得标为 `final`，测试集不用于调参。

## 1. 审核材料

| 文件 | 用途 |
| --- | --- |
| `evaluation/reports/stage07-query-audit.csv` | 逐题审核表，含自动校验、AI 发现、建议、人工决定列（当前全部待填） |
| `evaluation/reports/stage07-query-audit.json` | 同一内容的机器可读版 |
| `evaluation/audit/stage07-query-review-notes.json` | 每题 AI 审核发现、建议动作、优先级、无答案探针词 |
| `evaluation/reports/stage07-parser-inventory.json` | 10 份资料实际解析文本、页码/段落、分块、SHA256 |
| `evaluation/reports/stage07-v1-reference-evidence-map-summary.json` | v1 证据到阶段六参考 chunk 的映射（非正式运行时映射） |
| `evaluation/datasets/v1-candidate/` | 已应用 14 题证据修订的候选版；不得直接当正式版 |
| `evaluation/datasets/v1-candidate/candidate_changes.json` | 候选版每题改了哪些证据及原因 |

## 2. 审核步骤

1. 先看 `stage07-query-audit.csv` 的 `review_priority=high` 行。
2. 打开 `stage07-parser-inventory.json` 中对应 `doc_id` 的 `paragraphs[para_index]`，核对原文、页码/章节。
3. 对每个 high/medium 项决定：保留、补证据、合并重复、扩 quote、改答案要点、改类别、或保留待定。
4. 将决定写入 CSV 的 `human_decision`，并把 `review_status` 改为 `approved` / `needs_revision` / `rejected`（当前列为空/`pending_human_review`）。
5. 如接受候选版修订，再逐题确认 `candidate_changes.json`；如不接受，直接在审核表写明理由。
6. q012、q020 的题型规则需队长确认，不在本轮擅自改类型；测试集（q005、q010、q015、q020、q025、q030、q035、q040）只做确认，不用于调参。

## 3. 高优先级题目（先看）

| 题号 | 类型 | 分区 | 主要问题与建议 |
| --- | --- | --- | --- |
| q005 | cross_semester | test | 程序设计基础 D01 p11 只讲函数封装，没有“函数调用”；需决定改题口径还是保留并标注前提缺直接证据 |
| q006 | cross_semester | tune | 原证据只有第3章标题；建议补 D02 p12-p14，答案要点改为具体算法与复杂度 |
| q009 | cross_semester | tune | 原 D02 p7 是普通二叉树定义，不是 BST 特性；建议补 p9/p10、删 p7、修正答案要点 |
| q012 | cross_semester | tune | 问题只比较同属 2024-2025-1 的 D09/D01，且 qrel 含无关 D02 p13；类别是否改为 multi_hop 需队长确认 |
| q013 | cross_semester | tune | 原证据只有 2025-2026-1；建议补 D01 p7/p9 才构成真实跨学期证据 |
| q014 | multi_hop | tune | D06 p13 quote 只取半句，D07 缺 p13/p15；建议扩 quote 并补 B+ 树/优化器证据 |
| q019 | multi_hop | tune | D04 p1“结构”不支持答案，p7 表格被拆成 3 条；建议删 p1、合并为一条完整表格 |
| q021 | single_hop | tune | 问第3页全部内容，但证据仅 p10/p11；建议补 D01 p12-p14 |
| q033 | single_hop | tune | D04 p7 只取“数组栈/循环队列”单元格，缺链栈；建议合并为完整表格证据 |
| q040 | ambiguous | test | 问题欠定，qrel 只有快排；建议补 D02 p13 并在答案口径中要求澄清 |

## 4. 逐题人工审核表

> `人工决定`列留空，等待成员 B 与队长填写。`AI 建议`仅为候选意见，不是已确认结论。

| 题号 | 类型 | 分区 | 优先级 | AI 建议 | 人工决定 |
| --- | --- | --- | --- | --- | --- |
| q001 | cross_semester | tune | low | 保留；人工确认 D02 p12 的 evidence_quote 是否需扩到整段（含快排复杂度） |  |
| q002 | cross_semester | tune | low | 保留 |  |
| q003 | cross_semester | tune | low | 保留 |  |
| q004 | cross_semester | tune | medium | 补 D02 p14（grade 2）或在答案要点中删去二分查找示例 |  |
| q005 | cross_semester | test | high | 人工决定：改题为“函数与栈的关联”，或保留并标注前提部分无直接证据 |  |
| q006 | cross_semester | tune | high | 补 D02 p12-p14 证据，并把答案要点改为具体算法与复杂度 |  |
| q007 | cross_semester | tune | low | 保留；可考虑人工确认是否将 D07 p17 第二句列为额外答案要点 |  |
| q008 | cross_semester | tune | medium | 补 D02 p12（grade 2），并把 D01 p13 quote 扩为完整句 |  |
| q009 | cross_semester | tune | high | 补 D02 p9/p10，修正答案要点并考虑去掉泛泛的 p7 |  |
| q010 | cross_semester | test | medium | 把 D07 p13 quote 扩为整段（含 B+ 树结构原因），必要时补 D07 p14 |  |
| q011 | cross_semester | tune | medium | 人工确认联系口径；建议补 D07 p14 并把答案要点改为“索引加速有序/范围访问” |  |
| q012 | cross_semester | tune | high | 提交类别修订建议（建议 multi_hop 同文档组对比）；未确认前不得改类别；删 D02 证据和第二答案要点需确认 |  |
| q013 | cross_semester | tune | high | 补 D01 p7/p9 证据，保留 D07 p17 与 D06 p4；补后仍为跨学期 |  |
| q014 | multi_hop | tune | high | D06 p13 quote 扩为整段，补 D07 p13/p15；答案要点与证据同步 |  |
| q015 | multi_hop | test | medium | 删除 D08 p7 或扩为整段并标明非必要；保留 D06 p10/p11 |  |
| q016 | multi_hop | tune | low | 保留 |  |
| q017 | multi_hop | tune | medium | 合并 D05 p5 的 students/courses 两条为一条（quote 用整段表格），避免重复计量 |  |
| q018 | multi_hop | tune | low | 保留；p14 可标 grade 1 或必要证据取决于是否要求覆盖索引 |  |
| q019 | multi_hop | tune | high | 删除 p1，合并 p7 为一条完整表格 quote（含表头与三行） |  |
| q020 | multi_hop | test | medium | 报告分类口径；测试集保持不动，等待队长确认类型规则 |  |
| q021 | single_hop | tune | high | 补 D01 p12-p14（grade 2），保留 p10/p11 |  |
| q022 | single_hop | tune | low | 保留 |  |
| q023 | single_hop | tune | low | 保留 |  |
| q024 | single_hop | tune | low | 保留 |  |
| q025 | single_hop | test | low | 保留 |  |
| q026 | single_hop | tune | low | 保留 |  |
| q027 | single_hop | tune | low | 保留 |  |
| q028 | single_hop | tune | medium | D06 p13 quote 扩为完整段 |  |
| q029 | single_hop | tune | low | 保留 |  |
| q030 | single_hop | test | low | 保留 |  |
| q031 | single_hop | tune | low | 保留（可选收窄 quote） |  |
| q032 | single_hop | tune | low | 保留 |  |
| q033 | single_hop | tune | high | 合并为一条 p7 完整表格 quote（含表头和链栈行） |  |
| q034 | no_answer | tune | low | 保留 no_answer；用探针结果作为报告依据 |  |
| q035 | no_answer | test | medium | 保留 no_answer；人工确认“仅提到 MVCC”不构成回答 |  |
| q036 | no_answer | tune | low | 保留 no_answer |  |
| q037 | no_answer | tune | medium | 保留 no_answer；报告注明部分关键词命中 |  |
| q038 | no_answer | tune | medium | 保留 no_answer；人工确认 DOCX 无遗漏附件 |  |
| q039 | no_answer | tune | low | 保留 no_answer |  |
| q040 | ambiguous | test | high | 补 D02 p13（grade 1/2）并明确可接受的澄清回答；测试集不改类型 |  |

## 5. 无答案题探针

| 题号 | 探针词 | 当前观察 | 结论 |
| --- | --- | --- | --- |
| q034 | Dijkstra / 最短路径 / 图论 | 全文未发现；D02 无图论章节 | 保留 no_answer |
| q035 | 快照读 / MVCC / 多版本并发控制 / undo / ReadView | 仅命中“多版本并发控制”；无实现细节 | 保留 no_answer，需确认“仅提到”不构成回答 |
| q036 | 链表反转 / 反转 / 链表 | D01 无链表；D02 无反转代码 | 保留 no_answer |
| q037 | 红黑树 / 旋转 / 平衡树 | 仅命中“平衡树”概念；无红黑树旋转规则 | 保留 no_answer |
| q038 | 第三范式分解 / 分解例题 / 例题答案 | 作业说明无分解例题答案；需确认 DOCX 无遗漏附件 | 保留 no_answer，待人工确认 |
| q039 | 线性代数 / 特征值 / 矩阵 | 无线性代数课程 | 保留 no_answer |

## 6. 候选版 v1-candidate 状态

- 已应用 14 题、证据 62→71 条的 AI 建议修订；问题文本、type、split 未改。
- 候选版通过 Schema/引用校验：40 题、71 证据、0 error、0 warning；映射到阶段六参考 chunk 71/71 matched，0 ambiguous。
- 这仍不是正式数据集，也不是运行时映射或真实检索结果。审核通过后可另建 `v2`/`final`，不要覆盖 `v1`。
