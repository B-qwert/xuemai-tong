# 阶段八必要集成任务：Agent 显式历史版本检索

登记日期：2026-12-24（阶段七最终收尾，**仅登记，不实现**）

## 1. 已确认的业务要求

- 队长真实人工决策（2026-12-24）：q014 有条件通过，确认 D06(v1)→D07(v2) 为同一合成文档先后版本，保留版本对比题、`multi_hop` 与显式历史范围。
- `q028` 题干明确询问“第1版第4节索引初步”，也要求逐题显式历史范围；不能把 D07 v2 当前证据当作 D06 v1 的等价替代。
- q014 必须限定为 D06、D07 两个**真实运行时 version_id**（本轮 v4 临时运行环境：D06 `945843cc-d823-408e-be2f-c0c0c1be61e0`，D07 `c3dbdc93-2bea-4284-b659-98cce9fc0da1`）；q028 只允许 D06 v1。重建索引/版本后必须从新映射重新取值，不能继续使用旧 ID。
- 默认 current-only 必须保持不变；不能为 q014/q028 全局打开历史检索。

## 2. 当前实现边界（2026-12-24 核验）

| 层 | 现状 |
| --- | --- |
| `SearchRequest` / `POST /api/v1/search` | 已有 `include_history`（默认 false）、`version_ids`；`retrieve(...)` 可接收两参数 |
| `ChatRequest` | 仅 `session_id/question/semester_ids/course_ids/doc_types/stream`，无历史字段 |
| `/chat`、`/chat/stream` | 只能走 Agent，未携带历史范围 |
| Agent `SearchInput` | 无 `include_history/version_ids` |
| `AgentServices` | 无历史范围字段；`search_knowledge` 构造 SearchRequest 时未传；`trace_knowledge` 无显式历史参数 |
| 前端 | 无逐题历史范围控件/请求字段 |
| q014/q028 的可执行性 | `/search` 可显式请求；**`/chat`/Agent 侧当前不可执行**，不能计为成功的普通/Agent 公平历史对照 |

## 3. 阶段八最小实现范围

1. **可信请求范围**：在 `ChatRequest` 增加显式 `include_history: bool = False`、`version_ids: list[str] | None = None`（只对可信前端/API 请求生效）。`include_history=true` 时必须提供非空完整 version_ids；`include_history=false` 时不得接受/隐式扩大 version_ids。默认 current-only 不变。
2. **范围校验**：逐题只允许属于当前用户、当前会话允许的课程/学期范围且 READY 的版本；session 绑定不能由模型扩大；历史版本的引用仍须真实 owned/READY，引用/文件可用性与语义支持分别记录。
3. **持久化/传递**：把验证后的范围绑定到 `PreparedRun` 或 per-run `AgentServices`（不要进程/全局 env 开关）；请求、run 和审计记录保存 `include_history/version_ids`，前端可回显本次范围。
4. **工具一致范围**：`AgentServices.search_knowledge`→`_default_search`→`retrieve` 透传 `include_history/version_ids`；模型的 `SearchInput` 不得扩大范围（只可继承/缩小已绑定范围，越界拒绝）。`trace_knowledge` 要么接受同一历史范围并只返回该范围证据，要么在历史实验中禁用/单列；普通 RAG 与 Agent RAG 必须用同一 version 集合。
5. **定位/引用**：`locate_source` 的结果要保留真实 `citation_id/document_id/version_id/chunk_id`、page/section/file_available/is_valid 等；历史引用合法不等于语义正确；`semantic_support=not_checked` 保持。
6. **SSE/持久化**：终态继续是 `succeeded/failed/degraded`，与消息/AgentRun 状态一致；不把降级标为 succeeded；不泄露隐藏提示/密钥。
7. **测试**：默认 current-only 不含旧版；显式历史按 version_ids 取版本；不能越权/跨用户/空版本/非 READY；两个系统同范围对照；q014/q028 独立历史敏感性；无范围参数时行为与今天完全一致；历史题不作为当前默认实验的普通排名分母。

## 4. 公平对照实验前置条件（未满足）

- 上述 Agent 历史能力实现并测试通过；
- 普通 RAG 与 Agent RAG 使用同一显式 version_ids、相同检索/证据边界、同一工具可用性；
- 真实人员复核 v4 的新题/改题与历史范围，数据集冻结后再另行授权正式实验；
- 在实现前，q014/q028 只能记录为 `history_scope_recorded`/**Agent 侧 blocked**，不能报告成功执行或模型正确率。

本轮未修改上述 API/Agent/前端历史功能；只登记任务和文档。

## 5. 2026-12-24 最终集中修订后的交接版本

- 上述v4运行ID仅留作历史；**最终v5候选**的独立真实运行构建为 `stage07-final-8e9f5654bfd4`：D06 v1=`460985e8-6e59-4613-81e2-5d420df9f226`，D07 v2=`28010239-90e9-4737-9d41-e93dc288bc10`，同Document `77c5b3f0-12f0-4dd2-a391-84845692c360`。v5 `history_scope.version_ids` 仅 q014=[D06,D07]、q028=[D06]；下一轮任一索引重建都必须重新解析，不能复制本段ID。
- v5两轮人工决定：q014保留多版本对比条件；q028保留单一D06旧版。它们都不在已执行公平Agent对照之列。q028必须只允许D06 v1（不能把D07当前版混入）；q014必须同次可选D06+D07对比。其他38题默认仅current，除非以后获授权生成的新候选另有明确范围。
- 阶段八启动前需另获授权并把Agent显式历史实现完成、测试通过、数据集正式冻结；本轮校验只是临时v5运行时和`/search`范围技术探针，不是阶段八结果。

## 6. 正式实验执行器（阶段八待实现/待执行，本轮未做）

1. **批量执行与绑定**：把 `dataset_version`、`META`/queries/qrels文件SHA、`index_build_id`、runtime mapping/diff/code baseline与每个运行结果绑定；执行前拒绝错配或过期索引，运行后写不可变run-info，保存原始结果及SHA。
2. **输入**：只接受`final-consolidation/runtime-eval-input-v5/`同型的真实runtime qrels；普通排名/tune与test分开报告。`type=no_answer/ambiguous`排除普通Hit/MRR分母并分开计数；失败/缺失/未执行/零填充各自列示，不用失败或未执行冒充低分，不删失败题。
3. **隔离**：调优只允许使用tune32；test8只能锁定后一次评估，不允许据test指标改题/调提示词/调参数。不得自动改写原始dataset或复用旧chunk/version IDs。
4. **拒答与引用**：no_answer评价资料库无答案的合理拒答，不扩大为现实世界不存在；引用合法/文件可访问/语义正确分离；`semantic_support`未人工审时不得声称已核验。不得将引用编号/模型自述当语义证据。
5. **人工维度**：答案要点覆盖需要真实可追溯reviewer；时间线/前置关系、歧义路径（澄清 vs 分类）人工判断独立记录。缺人工判断保持not_provided/null，不伪造Kappa/一致率/通过率/姓名。
6. **运行记录**：记录实际模型/提示/检索参数、延迟、调用次数、tokens与费用（无法可靠取得的字段标unavailable，不伪造0）；本地受控替身与真实模型分栏；成本预算/付费授权门禁独立，未授权不得调用真实付费。
7. **当前状态**：本轮只完成工程映射、技术探针、离线evaluator smoke和回归；原生评测器无内建索引过期检测，执行器/正式实验协议未实现未执行。不得以v5探针或synthetic_fixture充当正式成绩。

## 7. 题型操作性定义（正式报告必须遵守）

- `single_hop`：**一个独立证据单元**可以直接支持完整答案；本项目的证据单元最终口径需同时报告逻辑段落和实际检索child chunk；不能只看题面复杂度。
- `multi_hop`：完整回答需要组合**多个独立证据单元**；可来自同一文档不同内容，也可来自不同文档。现阶段它主要表示**多证据综合检索**，不等同于复杂链式逻辑推理，更不等同于“需要调用多个工具”。
- `cross_semester`：主要评价跨学期资料的知识关联与证据综合；`requires_multi_semester_evidence=true`是独立的必要跨学期属性，必须由必要qrel真实覆盖不同semester判定，不能与主类型混算或相加。
- **v5实际局限**：q015按集中决策4暂留`multi_hop`，但其必要D07 p10/p11实际映射到同一child `…_00009_child`（且同parent覆盖整个答案，D08 p7为可选、只部分支持ACID说明）；正式报告不得声称q015需要多个检索child。q018观察到其必要D07p14/p15也在同一child（未授权改类，仅报告）。q019按集中决策3由`multi_hop`改`single_hop`（一个child/段覆盖全表），q016按第二轮改`single_hop`；此后有qrels的普通33题中，每个题的必要证据都在Top10（仅技术探针）。报告每次须列当前实际统计、实际child合并和标签局限，不用标签数量夸大推理能力。

## 8. 2026-12-24 最终修正/G1前交接（v6-candidate）

- **最终候选和语料**：`evaluation/datasets/v6-candidate/`，`frozen=false`、`human_verified=false`，等待G1正式冻结/Git授权。D07已纠正为BCNF超键定义；语料合并指纹 `f8750363dab249256184ef722a327241f83de6a44c2e8bdb1b46bb7167aa6ae8`；D07新SHA `55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc`。旧语料/旧候选从 `evaluation/reports/archive/pre-bcnf-correction-2026-12-24/`可追溯。
- **v6新真实运行时ID（只对本构建有效）**：`index_build_id=stage07-delivery-6cb4287151de`；D06v1=`93552cd1-e7de-4506-ac58-973d7aff1b5b`（current=false）；D07v2=`6a30d751-9ce8-440b-b318-053e35ad6990`（current=true）；同Document=`11ece549-5b1e-47a4-889c-8e26d25c40b2`。v4/v5旧UUID禁止复用。q014/v6仅允许[D06v1,D07v2]、q028仅[D06v1]；下一轮再建索引需重新解析，不可照抄本段。
- **Agent显式历史仍待实现**：ChatRequest→AgentServices→Agent工具→实际检索→引用/定位全链路须透传同一可信version范围并检查用户/READY/current权限。普通RAG与Agent正式比较必须采用相同证据版本；当前只验证了普通`/search`检索接受显式范围，不能声称q014/q028公平Agent对照已执行。
- **正式实验执行器仍待实现/执行**（同上§6）：完整绑定v6 dataset/META/runtime build/语料指纹/provenance；维护tune/test隔离；计失败/未执行/拒答；引用合法、文件可访问、语义支持分离；人工路径/要点/时间线；延迟、调用、tokens、费用记录。实际付费模型本轮0次新增，历史真实复验3/6通过、3/6部分通过，未在纠错后再次真实模型复验。
- **最终题型口径（以本节为准）**：single_hop=一个独立**逻辑资料证据单元**直接支持完整答案；multi_hop=完整回答需综合多个独立**逻辑资料证据单元**（可同文档不同内容或不同文档）；cross_semester=主要评价跨学期知识关联与证据综合；requires_multi_semester_evidence=必要证据真实跨学期；requires_explicit_history=必须访问明确指定的历史版本。题型基于逻辑证据单元，**不随不同实验分块策略自动改变**；实际必要逻辑证据数、不同必要child数、parent覆盖、文档/学期数及历史范围另列为运行时检索难度。
- **q015/q018最终处理**：最终遗留决策2/3明确保留二者`multi_hop`（q015 test、q018 tune），原题/答案/证据不变。v6实际映射q015必要D07p10+p11→同一child `6a30d751…_00009_child`（p9–11），q018必要D07p14+p15→同一child `6a30d751…_00011_child`（p12–15）；各自child和parent均覆盖完整答案。故逻辑段落级多证据综合标签保留，**实际一次child命中就能取得全答**，不得拿multi_hop声称复杂链式推理或必然多child检索；q019/q016仍按已授权保持single_hop。
- **q033**：最终遗留决策1授权最小修订已落实D04p4（数组/链表实现栈队列+分析入栈/出栈/入队/出队时间复杂度），tune/single_hop不变；不是新增逐题人审，不改变累计统计。
- **数据集长期局限**：合成语料/40题规模有限，仅20道不同题有逐题人工判断（8/8测试、12/32调优），不代表全部40题独立人工验证；存在合理共享证据/主题（q004/q008、q009/q002、q029/q016、q023/q040等）；替代证据组表达有限；q040真实人工路径判断未提供；evaluator无完整过期索引自动检测，重建索引必须重新映射。此前其他风险和未完成阶段八、九、十任务不因G1修改。
