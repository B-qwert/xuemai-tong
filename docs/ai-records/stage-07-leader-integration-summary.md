# 阶段七统一集成 AI 记录（队长 A）

## 2026-12-23 阶段七三人分支统一集成、真实隔离验收与候选数据集修订

- 使用工具：DeepSeek Harness coding agent、Git、pytest、Ruff、Vitest、Playwright（系统 Edge）、本地 Ollama `qwen3-embedding:0.6b`。未调用真实 DeepSeek/付费 API。
- 任务：按项目总协调第三轮明确授权，在 `integration/stage-07` 普通 merge A/B/C 三分支并保留历史；补建 B 的 Draft PR；协调 A/B/C 接口、候选数据集、真实运行时映射 v3、Worker/图谱/检索缺陷；执行可复现验证并推送集成分支、创建→`develop` Draft PR。
- 输入上下文：`AGENTS.md`、阶段七 Runbook/数据集 AI 审核与确认报告、B 第三轮报告、C 最终报告、A 阶段七交付；实际分支 SHA 均以 `git ls-remote` 重核。

### Git / PR 与合并

- 起点：`origin/develop 79ea9e94f45140c7e5f5db912c434f1dee95d1d2`；A `db5a5c48526140e857e70f6bba9b0cf75e74a194`、B `3dbc6cc12bd3c97a6872a40c2cdf9d58b3613097`、C `c7a4edda39d2e0d6d5af272337645ed51565ee55` 与用户预期一致；原 PR A #9、C #8 为 open+draft、head/base 正确。
- B 原无 PR；按授权补建 Draft PR #10（base `develop`，head `feature/parser-evaluation`，SHA 3dbc6cc…）。没有修改三人原始功能分支，没有合并 `develop`/`main`。
- 普通 merge：起点→A `e886e68d3932bf1a95a70bb4ba8a924af39dbc72`→B `dff028af7001a0e5e553a6a52e37688ac7e8fda2`→C `dd4893aaefc9aa774d05c4ccbd86c66debe7c204`。三次 `merge-base --is-ancestor` 均 exit 0。
- C 合并冲突仅 2 个：`frontend/src/mock/mockDatabase.ts`（A/C 独立修复同一 nullable confidence 过滤，保留等价两行实现并保留注释）与 `frontend/tests/chat.test.tsx`（A 旧文案断言 vs C 新信任文案；按 C 的真实组件文案 `语义支持：语义未核验`/`PDF 第 18 页`）。未用 ours/theirs 整文件覆盖。

### 统一集成修复

- 后端 `runtime_chunk_export.py`：保留 v2 兼容函数，新增 `build_runtime_chunk_map_v3(...)`（真实 DB v3、显式 `version_files` 完整 ID/文件名/SHA 绑定、只读 owned/未删/READY、metadata 防伪；支持显式历史版本并标 `is_current`）。新增 2 个单测。
- 发现并修正 Chroma 0.6 `count_records` 在已有 collection 重开时把 `list_collections()` 返回的名字当对象的真实 bug（后端重开进程后统计/健康检查会失败）；兼容字符串/对象，新增回归测试。
- 发现并补齐“文档 READY 触发概念/图谱派生刷新”缺失：worker 在索引验证后以 savepoint 内 best-effort `refresh_user_concepts`，删除资料同事务 best-effort 刷新派生图谱（不动历史 citation 快照）；失败不破坏权威 READY/删除状态。真实隔离导入后自动得到 34 个概念、207 关系（修改前为 0）。新增索引 worker 断言。
- 测试隔离：session-scoped lifespan `client` 会遗留全局 `xuemai-task-worker` 线程，可能与逐测 monkeypatch 的 session factory 发生领取竞态（CI 历史 `test_success_marks_task_succeeded` 失败的时序相符）。测试 fixture 启动后停止该全局 worker，新增断言；未将任何 sleep 或重跑加入产品/测试逻辑。定向 20 轮全部通过，但本地未重现原 CI 失败，**不宣称原根因已被失败重现确认**。
- 评估 `metrics.py`：跨学期覆盖率只取显式 `necessary=true` 的证据，至少两个真实学期才适用；`requires_multi_semester_evidence=false` 的知识关联题不进入该属性统计；输出 `cross_semester_required_evidence_only=true` 与 evaluated query ids。补 6 个接口/指标回归。更新 `test_runner` 给需要跨学期的 fixture 显式 `necessary=true`（缺失不再默认 true）。
- 新增 `evaluation/scripts/build_leader_decisions_candidate.py`，从 v2 生成全新 `v3-candidate`（40 题/71 qrel，32/8，类型计数不变）；不覆盖 v1/v2，不把 AI/队长技术决策写成人工审核。详见 `evaluation/datasets/v3-candidate/`。
- 修正 `evaluation/reports/stage07-parser-inventory.json` 的 SHA 口径：B 在 CRLF 工作副本上算的 D06–D10 哈希与 Git LF 文件不一致（只影响文本文件的 4 个不同 SHA，D09/D10 相同）；重新用标准构建脚本生成，段落/分块/计数不变，真实运行时上传 SHA 与修正盘点一致。历史参考映射仍保留为旧快照，不作为运行时证据。
- 更新 `evaluation/README.md`、`EXPERIMENTS.md`：v3 待冻结状态、q007/q020 跨学期属性、q014 显式历史范围、MRR 0 vs null 口径；新增 `docs/contracts/stage07-runtime-chunk-map-v3.md`，v2 合同标为历史兼容。
- 新增 `.github/workflows/evaluation-ci.yml`：仅 evaluation/parser/chunking 改动触发；锁定 dev 工具、不装 AI/torch/模型、跑 Ruff check/format、86 项 evaluation tests、v3-candidate 审计零告警。既有 backend/frontend CI 路径过滤保持；docs-only 不触发无关流程。
- 新增 `frontend/playwright.integration.config.ts` 和 `frontend/e2e/stage07-real.spec.ts`（9 个真实场景）；主 Playwright config 仅把阶段六/七 real spec 纳入 real project 并在 mock project 忽略，默认 Mock 回归不误跑真实组。

### 数据集 / 运行时验证事实

- v3 核心变更：q005 D01 p11 grade 1→2（直接支持必要要点）；q007 必要证据仅 D07 p17(2025-2026-1)，保留跨学期知识关联但不属于必须跨学期证据；q010 问题/要点新增 D07 p13 的 B+ 树结构、范围查询/排序（避免只答 D02 p10）；q011 报告描述按原文纠正（p17 是课程关联，p17 不含联合/覆盖索引，相关在 D07 p14）；q012 multi_hop 确认；q013 四类覆盖复核不增补；q014 D06/D07 由生成脚本/标题/扩展内容确认先后版本，保留并仅对该题显式历史检索；q020 主类 multi_hop + 跨学期属性；q035 保留 no_answer、限定当前资料是否提供 MVCC 快照读实现细节；q040 保留 ambiguous/允许澄清或分情况。`human_verified=false`、`frozen=false`。
- 唯一物理文件隔离导入：D01,D02,D04,D05,D06,D07,D08,D09 共 8 个绑定；D06 通过真实 `upload_version` 被 D07 覆盖为同文档 v1→v2（neutral title）；D03/D10 与 D02/D09 内容完全相同，被真实上传去重，不虚构独立 ID、不引用它们。75 个真实 chunks（37 parent/38 child）。
- v3 真实导出：`provenance=real_runtime`，8 个文件绑定，全 ID；映射 `matched=71, runtime_verified=71, ambiguous=0, manual_review_required=0`；转 runtime qrels 71/71、拒绝 0，所有 row 有完整 chunk/version 且 scope=runtime/provenance=real_runtime。
- 真实本地检索：embedding dim 1024、实际向量记录 38（含历史 D06）；Vector/BM25/Hybrid 各返回真实命中并带 source；默认 current 结果无历史 D06，显式 include_history + 两版 version_ids 同时召回 D06/D07；不跑正式 40 题。
- 真实浏览器（D 盘仓库外隔离 SQLite/storage/Chroma copy，`VITE_USE_MOCK=false`，真实 FastAPI+React，真实 Ollama embedding，localhost 受控 OpenAI-compatible LLM 替身、非 DeepSeek、仅 `127.0.0.1:18080`、新的本地预算 DB）：最终一次 9 测试全过（约 1 min），涵盖上传/解析/真实 embedding READY/新 doc hybrid 检索、多工具 SSE 数据分 9 段、引用、PDF.js 真页、非 PDF 定位、删除失效无下载、无答案、取消/切换、截断断流、自动图谱/时间线、v1/v2 版本、1366/1920 截图与历史恢复。最终成功套件用本地替身 15 次预留调用（`agent_plan`/`agent_answer`），0 次真实 DeepSeek/付费调用；旧已关闭 20 次授权未续用。Mock Playwright 单列 10 passed/18 skipped。

### 测试记录（最终修改后）

- 后端全量（默认、无 Ollama）：`pytest -o addopts='' -q --tb=short --junitxml=…` 结果 **1696 passed, 14 skipped, 647 warnings in 255.54s**；14 skip 是 13 个按 `XUEMAI_TEST_OLLAMA` 跳过的真实集成 + 1 个 Windows symlink。
- 评估全量：**86 passed in 3.76s**（原 73 + 指标回归6 + v3 候选/哈希验证7），JUnit 保存。
- 后端 Ruff check/format：通过（177 files formatted）；evaluation Ruff check/format：通过（43 files）。
- 前端：ESLint/tsc/`format:check`/新增 E2E Prettier 检查通过；Vitest 首次在真实浏览器服务仍占用 CPU 时 `chat.test.tsx` 一次未找到引用按钮 (198/199)，**停止真实服务后未改测试重跑 22 files/199 passed**；生产 build 成功；Mock Playwright 10 passed/18 real skipped。
- 契约：`validate_contracts.py` 退出0；Mock 同步 17/17；新 eval workflow YAML 可解析。
- Worker：修复前 10 轮 `health client + target` 匹配复现路径全过；修复后 20 轮 paired 定向重复全过（每轮2 passed）。CI 历史失败未被本地重现；只声称隔离修复完成，不声称失败根因已实证。

### 真实数据/边界

- 所有临时 DB/storage/Chroma、截图、LLM 替身日志、初始失败重跑均放 D 盘 `stage-07-integration-work/`，未提交；未改真实 `backend/data`/`backend/storage`（以 `git status` 及文件级基线核对为准）。未安装模型/新依赖、未改锁文件、未合并任何 PR、未 push 到原功能分支。
- 正式冻结等待真实人员重点抽查与项目总协调批准；`v3-candidate` 仍非人工批准/非冻结。真实 DeepSeek 定向复验仅给出计划与预算申请（外部报告），本轮未执行。
