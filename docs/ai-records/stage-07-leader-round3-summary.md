# 阶段七第三轮 · 队长核心后端定向收尾与 Git 交付记录

> 日期：2026-12-22
> 分支：`feature/leader-rag-agent`
> 基线 HEAD：`79ea9e94f45140c7e5f5db912c434f1dee95d1d2`（`origin/develop` 核验一致）
> 工具：DeepSeek Harness 会话内编码代理（环境标识 `deepseek-v4.1-flash`；不编造 Harness 版本）
> 性质：队长 A 第三轮定向收尾；用户已明确授权阶段七功能分支的 Git 提交/推送/Draft PR/CI 核验。

## 1. 任务、输入与范围

- 输入上下文：第二轮报告/AI 记录、阶段七真实后端实现、OpenAPI/共享 Mock、阶段六记录
  `docs/ai-records/stage-06-leader-git-delivery.md`、项目 `AGENTS.md` 及现行测试。
- 工作区开始状态：HEAD=阶段六 PR #6 合并基线；19 个 tracked 修改、28 个 untracked；
  依赖 `backend/pyproject.toml`、`backend/uv.lock`、`frontend/package.json`、
  `frontend/package-lock.json` 未改；真实库/正式 storage 未动。
- 范围：P1 工具失败诊断/多工具单项失败隔离；P4 最终回答预算；P5 locate 上下文；
  SSE/引用/图谱/统计/搜索契约复核；共享 Mock 同步 JSON；只读运行时 chunk 导出契约。
- 禁止项遵守：未调用真实 DeepSeek/付费 API；未启用或消耗第二轮剩余 3 次付费额度；
  未改真实 DB/资料/成员 B 数据集/成员 C 前端业务代码/依赖模型；未进入阶段八或合并 PR。

## 2. P1：工具失败诊断与隔离（真实根因未确认）

- 第二轮真实 P1 只保存了 plan 摘要与 `run.degraded_reason=tool_failed`；
  `llm_call_count=1, tool_call_count=1`、无原始异常/tool 入参字段，**无法精确确认根因**
  → 标记 `root_cause_unconfirmed`。代表查询的离线重放正常，不以新增测试冒充缺陷已解决。
- 发现并修复的参数校验缺口：`SearchInput.doc_types` 原来接受任意字符串，可能通过
  plan 校验、扣工具额度后在构造 `SearchRequest(DocType)` 时才失败；现在工具入参按
  `DocType` 严格枚举校验，非法值在扣工具预算前整体拒绝。
- 工具错误新增安全结构化诊断：`error_code/error_category/error_class/reason_code/
  safe_summary/step/tool/recoverable/latency_ms`，以 `tool_result{ok:false,...}` 发出并
  持久化为失败的 `AgentStep`（`input_json` 与 `error_message` 安全摘要）；不记录
  原始异常正文、私有资料、Key、隐藏 CoT。`AgentRun.plan_json.trust` 同时保留
  `error_code/error_message/tool_failures`。
- 同批多工具单项失败不再立即中止其它已排队工具：其余工具继续执行；最终全部失败
  且无证据才 failed `AGENT_TOOL_FAILED`；有其它工具证据则最终 degraded
  `tool_partial_failure`（AgentRun DB 映射 `tool_failed`），合法引用仍可保留。
- 搜索范围补漏：Agent 模型提供的 semester/course/doc_type 过滤只与非空会话绑定范围
  取交集，无交集返回空证据而不扩大成全量检索；服务端 user_id 仍唯一绑定。

## 3. P4：规划与最终回答 token 预算

- 现状调用链：第一/第二轮 `agent_plan` 既做工具决策又可直接输出最终答案（P4 截断即
  发生在第二次 `agent_plan`）。本轮最小必要重构：`agent_plan` 仅决策工具/结束，
  不再接受 planner 的最终回答正文；无工具且有证据时进入 `answer_step` 的唯一
  `agent_answer` 调用。`planner` 仍可看到累积证据、工具历史并动态续工具，未改为固定流程。
- **最终预算：`PLANNER_MAX_TOKENS=450`；`FINAL_ANSWER_MAX_TOKENS=1500`**（工程参数，
  非实验最优值）。LLM≤3、工具≤6、重试≤1、90s 超时和统一预算预留不变；未扩大付费授权。
- `finish_reason=="length"` 的最终回答返回 `MODEL_OUTPUT_TRUNCATED/failed`，不存引用、
  不标 completed；SSE 发 `error` + 唯一 `done failed`，持久化消息同为 failed、无引用。
- 新增模拟模型：规划阶段截断只作结束信号并继续正式最终回答、正常完成预算区分、
  最终截断、时间耗尽（TASK_TIMEOUT）、最后 LLM 槽保护、独立最终调用只用预留槽。

## 4. P5：locate_source 上下文与工具描述

- 第二轮 P5 回退问题未带有效 citation_id（因 P1 失败走了无引用回退题），模型只选到
  `search_knowledge`；这是**验证问题/上下文不足 + 工具描述/标识未展示**的叠加，
  不能宣称真实模型已能稳定自主选 locate。保留为统一集成阶段待验证。
- 改进：搜索证据快照展示完整 `citation_id/chunk_id/document_id/version_id`；
  locate 参数每个字段和工具描述明确区分 search(按内容)、trace(跨学期/关系)、
  locate(按已有来源标识定位)，强调不能把 [1]/E1 当 citation_id、不得缩写 UUID；
  用户要求定位但暂无来源标识时先 search 取候选，再 locate。定位成功后也保留
  citation_id 到证据上下文。
- `locate_source` 工具结果 `file_url` 仅当 `is_valid && file_available`；失效快照、
  缺失文件或无权限均不返回可访问原文件入口；历史 citation 仅允许 owned/READY/未删。
- 新测试（真实隔离 SQLite 数据 + 模拟模型）：合法 citation_id、合法当前候选三元组、
  未知 ID、跨用户 citation、未在本轮 sources 的真实 UUID、失效快照、缺失文件、
  zero tool budget；所有 fake/模拟模型仍不调用真实付费 API。

## 5. 搜索/SSE/引用/图谱/统计与共享 Mock

- `SearchRequest` 新增可选 `rrf_k`（默认60、1–1000），真实传给 `retrieve`；
  显式 `mode` 覆盖 `use_hybrid`；`doc_types` 严格枚举；bm25/vector 不适用分数为 null
  （已有测试延续），BM25 负分保留，`rrf_score` 非概率/置信度。
- SSE 10 类事件结构经实际运行时 Schema 测试；失败工具现在也发
  `tool_result{ok:false}` 与同一 `step` 的 `tool_start` 关联；`error` 是扁平
  `{code,message,recoverable}`，`done.status` ∈ succeeded/failed/degraded；
  done 后无业务事件。断开流时无法承诺客户端还能收到 done，取消只协作式阻止下一次调用。
- 回答仍为最终引用/来源核验并持久化后的安全分块 `answer_delta`，**不是 token 流**；
  `stream_chat` 底层未接入 HTTP、未真实验证。
- 引用/图谱/统计字段按第二轮契约继续核对：引用索引可间隙、relevance 可 null、
  historical 结构可为 null、is_valid/file_available/semantic_support 独立、
  semantic_support 恒 not_checked；相关边无向、prerequisite 有向且须真证据、
  完整 relation/chunk ID、confidence null、earliest_observed 仅当前库/范围；
  统计真实0返回0、不可获取 null/unavailable，actual_paid_calls 仍 null/unavailable。
- **共享 Mock 同步**：按本轮显式授权，仅把 7 个共享 JSON 逐字节同步至
  `frontend/src/mock/data/`：`chat-response.json`、`citations.json`、
  `graph-concepts.json`、`graph.json`、`session-detail.json`、`sse-events.json`、
  `stats.json`。未改前端 TS/React 业务源码；`check_mock_sync.py` =17/17 一致。

## 6. 评估运行时 Chunk 导出契约

- 仓库内未发现成员 B 的独立 `stage07-runtime-chunk-map-v2` 文件；按本轮列出的 v2
  必需字段实现后端只读适配器 `app/services/runtime_chunk_export.py`：
  `build_runtime_chunk_map(session, *, user_id, document_ids=None)`，契约名
  `stage07-runtime-chunk-map-v2`，说明见 `docs/contracts/stage07-runtime-chunk-map-v2.md`。
- 每条含完整 logical_doc_id/doc_id/document_id、file_id（=真实 DocumentVersion.id，
  本后端无独立文件表，别名不截断）、file_sha256/sha256、version_id、chunk_id、
  parent_chunk_id/parent_id、parent/child 类型、user_id、semester/course 标识与名称、
  page_start/page_end、section_path、para_start/para_end、char_offset、content、
  content_hash、char_count、version_status/is_ready/is_current。不含绝对存储路径。
- 只返回服务端限定用户、未软删、current READY 版本的真实完整 ID parent/child 行；
  不做前缀/模糊/截断映射，不写库、不运行正式 40 题、不改成员 B 数据/脚本。

## 7. 本轮验证结果（真实执行）

- 最终离线全量（隔离临时 SQLite/storage，默认不启用 Ollama/付费）：
  `pytest -o addopts='' -q --tb=short --junitxml=...\pytest-round3-final-offline.xml`
  → **1706 tests: 1692 passed, 14 skipped, 0 failed, 0 errors, 0 xfailed/xpassed；
  109.34s**。14 skipped = 13 Ollama integration 条件 skip + 1 Windows symlink。
  阶段七相关 114 项（离线 113 passed +1 integration skip）；本轮新增 25 项
  （19 个 round3 agent/policy +3 个 export +3 个 API 诊断/SSE/部分失败）。
- 真实本地 Ollama 集成（显式 `XUEMAI_TEST_OLLAMA=1`，临时目录、无下载）：
  `pytest tests/integration -q --junitxml=...\pytest-round3-final-ollama.xml`
  → **13 passed, 0 skipped, 0 failed；32.21s**；阶段七的跳过集成项通过。
  独立合并去重后：**1706 unique tests → 1705 passed, 1 skipped (symlink), 0 failed**。
- `ruff check .` → All checks passed；`ruff format --check .` → 177 files formatted；
  `validate_contracts.py` → 7/7；`check_mock_sync.py` → 17/17；`git diff --check` exit0。
- 真实 DB `backend/data/xuemai.db` SHA256 仍为
  `e0a9fa9230941d01fe85b10bab835f7302f63b87f9e5d24836b7f5a59d9a0d30`（421888 字节）；
  backend/storage 仅 `.gitkeep`；依赖/锁文件未改；未打印/写入 Key。
- **本轮没有真实 DeepSeek/付费模型调用**。第二轮 17/20 次真实 DeepSeek 结果仍只是
  历史记录，不并入本轮模拟/离线通过与真实 Ollama 计数。历史剩余3次额度未使用。

## 8. Git 交付

- 用户已明确授权本轮 `git add/commit/push` 及以 develop 为目标创建 Draft PR/CI 核验。
- 提交和远端信息在仓库外 `D:\Softwareinnovation\software_project\stage-07-leader-final-delivery-report.md`
  最终记录（避免在提交文件中嵌入自身提交 SHA/CI URL 的不稳定自引用）。
- 未合并 PR、未修改 main/develop、未强推/删除分支/重写历史、未进入阶段八。

## 9. 首次 CI 后的一次定向修复（Frontend CI）

- 首次代码提交 `d423345385e605da5da45754ee90a195f58e781a` 已推送，Draft PR #9 已创建；
  Backend CI（Ruff/pytest/契约/Mock 同步）通过；Frontend CI 的 ESLint/tsc 通过，
  Vitest 因共享 Mock 同步后的 4 个旧断言失败（图谱边数、语义核验文案、旧降级场景）。
- 根因：共享图谱 Mock 的 `belongs_to_course` 仍是旧的反向 course→document，且
  `mockDatabase.ts` 把 confidence=null 的关系误当作低于 min_confidence；旧 SSE
  `scenario_degraded` 还混用了 error/failed 与旧可恢复语义。不是前端页面业务源码缺陷。
- 一次定向修复（仅共享 Mock JSON、其字节相同的前端副本、`mockDatabase.ts` 过滤一行、
  `tests/sse.test.ts`/`tests/chat.test.tsx` 两处过时断言）：
  - `graph.json` 两条结构边改回 document→course，可被按 course 根遍历到；
  - 共享 chat/citations/graph-concepts/session-detail/sse 的 chunk_id 统一为带完整
    mock version 的完整标识，不再使用 8 字符截断占位；
  - `sse-events.json` degraded 场景改为无 error、done(degraded) 的真实安全降级；
    multi_tool 场景改为一次 plan 两工具、2 次顺序 tool_start/result、graph_update、
    done.tool_call_count=2；
  - `mockDatabase.ts` 只对非 null confidence 应用 min_confidence，null/缺失不得被误删；
  - 未改前端页面组件/路由/类型，未改后端业务源码。
- 修复后本地验证：后端全量再跑 **1706 tests = 1692 passed / 14 skipped / 0 failed**；
  Ruff 177 files、validate_contracts 7/7、check_mock_sync 17/17、git diff --check 通过；
  `npm run test:run` **16 files / 144 tests passed**（约117.7s）。随后提交并再次核验 CI。
