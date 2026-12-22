# 阶段七首轮 P0 交付摘要（队长）

> 日期：2026-12-22　分支：`feature/leader-rag-agent`　HEAD：`79ea9e94f45140c7e5f5db912c434f1dee95d1d2`
> 使用工具：DeepSeek Harness 会话内编码代理（运行环境标识 `deepseek-v4.1-flash`；未编造 Harness 版本）。
> 输入上下文：仓库 `AGENTS.md`、阶段七任务书、现有 `budget.py` / `deepseek_client.py` / 嵌入抽象 / SQLite 模型和 OpenAPI。
> 本文件是归档摘要；可外发详细版见 `stage-07-leader-round1-report.md`，字段级交接见 `stage-07-ai-interface-contract.md`。

## 1. 首轮结论

首轮 A–G 的后端主链已落地：真实 Embedding→Chroma→SQLite READY→混合检索→引用快照/定位→确定性概念与相关关系→LangGraph 单 Agent 三工具→会话/SSE 持久化 API。默认离线全量、Ruff、OpenAPI 结构校验通过；真实本地 Ollama 集成通过。

**结论：可作为首轮代码审核材料，尚不应直接合并或进入阶段八。** 原因：未授权/未执行真实付费 DeepSeek 验证；前端 Mock 副本待 C 同步；若干明确的范围保留项见 §14–§16。本轮没有执行 Git 写入、真实 DB 迁移、依赖/锁文件改动、模型下载或前端业务代码修改。

## 2. 基线、分支与保护项

- 开始前工作树有大量未提交基线；本分支 HEAD 保持 `79ea9e94f45140c7e5f5db912c434f1dee95d1d2`，分支 `feature/leader-rag-agent`。未执行 add/commit/push/merge/rebase/reset/stash/clean/delete branch；无 Git 写入。
- 前期曾尝试 `git fetch origin`，连接重置失败；未声称远端已核验。
- 真实数据库 `backend/data/xuemai.db`：SHA256 `e0a9fa9230941d01fe85b10bab835f7302f63b87f9e5d24836b7f5a59d9a0d30`，421888 字节，前后一致。未执行真实迁移/改写业务数据。SQLite 读取检查产生了 `-shm`/零字节 `-wal` 旁文件，主库哈希不变。
- `backend/storage` 未写用户资料；保留既有空目录与 `.gitkeep`。测试全部指向临时 storage/DB/Chroma（最后一次将 TEMP/TMP 指向任务工作目录下的 `temp`）。
- 未跟踪文件 `docs/ai-records/stage-06-leader-git-delivery.md` 保留，SHA256 `31DC698D2861EE273F74C1F1CD05840F5B120B03238F8D2DA0316E43416723FB`。
- 未修改 `frontend/`、`evaluation/`、成员 B 的数据集/脚本或依赖/锁文件。
- 未读取/记录/提交真实 Key；默认测试 `DEEPSEEK_API_KEY=""`。本轮未授权付费调用，未触发任何真实 DeepSeek HTTP 请求。

## 3. 实际实现范围（A–G）

| 项 | 实际交付 | 主要入口/文件 |
| --- | --- | --- |
| A 真实向量索引 | `ChromaVectorStore` 持久客户端、cosine、显式 `embedding_function=None`、固定 chunk ID；真实 provider 1024 维由返回值校验；staged→published；SQLite `ready` 仅在向量完整且 guard 通过后同事务；失败/取消/删除清向量；无持久 chunks 的旧 fake pipeline 保持不 READY。 | `rag/indexing/store.py`, `rag/indexing/service.py`, `services/task_worker.py`, `services/document_service.py` |
| B 混合检索 | SQLite 为授权主源，仅 owned/未删/当前 ready child；显式 `version_ids` 历史且当前未 ready 不回退；真实向量 + BM25 + RRF；父上下文去重+预算；`/search` 保留旧字段增量扩 `mode/include_history/version_ids`。 | `rag/retrieval/hybrid.py`, `api/v1/search.py`, `schemas/search.py` |
| C 引用与定位 | 后端核验 marker，拒答非法、混合/无引用降级；引用序号按答案原始 marker 保留（只引 [2] 不重编成 [1]）；真实子块 quote/块内偏移；PDF 仅真实页码；快照在软/硬删后保留；活源有效性、文件可用性与下载权限分离。 | `rag/citation/service.py`, `services/chat_service.py`, `schemas/chat.py` |
| D 概念/关系/图谱 | 确定性词典最长匹配；只扫 owned/未删/current READY child；related_to 为无向共现相关、rule、confidence=null、真实证据；不自动推 prerequisite；人工 prerequisite 入口要求证据；timeline 按真实学期排序并标注最早仅为当前资料范围内；overview 可合法为空。 | `knowledge_graph/service.py`, `api/v1/graph.py`, `schemas/knowledge.py` |
| E 单 Agent | LangGraph 状态机；受控动态选择 search/trace/locate 三个工具；Pydantic 严格工具入参；直接回答被丢弃并强制安全 search；证据标签后端分配；资料/问题进入 user 消息；TaskBudget 先预留后调用；真实请求仍只走唯一 DeepSeekClient 入口。 | `agent/production.py` |
| F 持久化 API | session CRUD、消息页、会话内历史、run/steps 脱敏、citation 详情/文档引用；SSE `agent_start` 首、`done` 唯一末态，失败 error+done failed；答案以 24 字符多 delta 输出；未配置/未授权模型时明确失败，不假成功。 | `services/chat_service.py`, `api/v1/{chat,sessions}.py`, `api/v1/router.py` |
| G 契约/测试/文档 | OpenAPI 补增量、共享 SSE Mock 修正、API 文档补章；OpenAI 风格契约校验 7/7；结构与真实测试结果见 §9–§10；报告三份。 | `docs/contracts/openapi.yaml`, `docs/contracts/mock/sse-events.json`, `docs/architecture/07-api-contract.md` |

## 4. 修改/新增文件清单

**修改（11）**：`backend/app/api/v1/router.py`、`backend/app/core/database.py`、`backend/app/rag/citation/__init__.py`、`backend/app/services/document_service.py`、`backend/app/services/task_worker.py`、`backend/tests/api/test_contract_consistency.py`、`backend/tests/api/test_contract_operations.py`、`backend/tests/unit/test_health_checks.py`、`docs/contracts/openapi.yaml`、`docs/contracts/mock/sse-events.json`、`docs/architecture/07-api-contract.md`。

**新增（21 个业务/测试文件）**：
- `backend/app/agent/production.py`
- `backend/app/api/v1/chat.py`、`sessions.py`、`graph.py`、`search.py`
- `backend/app/knowledge_graph/service.py`
- `backend/app/rag/citation/service.py`
- `backend/app/rag/indexing/__init__.py`、`service.py`、`store.py`
- `backend/app/rag/retrieval/hybrid.py`
- `backend/app/schemas/chat.py`、`knowledge.py`、`search.py`
- `backend/app/services/chat_service.py`
- `backend/tests/api/test_stage07_api.py`
- `backend/tests/integration/test_stage07_ollama_index.py`
- `backend/tests/unit/test_stage07_agent.py`、`test_stage07_indexing.py`、`test_stage07_knowledge.py`、`test_stage07_retrieval.py`
- 本摘要 `docs/ai-records/stage-07-leader-summary.md`。
- 未跟踪的原 `docs/ai-records/stage-06-leader-git-delivery.md` 仅保留，未改。

## 5. 接口契约与兼容性变化

- 新增 14 条路径 / 17 个 operation；实际 30 路径 / 42 operation；未实现契约保留的 `/auth/*`、`/documents/{id}/diff` 返回 404。
- SSE 保留 10 类事件；`error` 扁平 `{code,message,recoverable}` 后接唯一 `done`；`plan_ready` 去掉无依据 `confidence`；`citation/done` 增加可信度边界字段（`is_valid/file_available/semantic_support/invalid_citations` 等）。
- `relevance` 仅由真实向量 `cosine_similarity` 阈值映射，无向量/图谱时间线/历史为 `null`，不硬填 medium；它是检索定性档，不是可信度。
- PDF 页码/章节、块内 offset、`semantic_support="not_checked"`、history snapshot 与下载权限边界见 OpenAPI 和接口交接文件。
- 图谱边 `confidence` nullable；related_to 不伪造数值；共现无向。
- 详见 `docs/architecture/07-api-contract.md` §10 与接口交接文件。

## 6. 真实 Ollama 验证

- 复用既有 `qwen3-embedding:0.6b`/本地模型，不下载、不改权重；本轮因服务不在线，使用既有 `ollama.exe` 以 `OLLAMA_MODELS=D:\Ollama\OllamaModels` 启动 `serve`（仅本机）。首次此前冷加载约 93s，使用 `EMBEDDING_TIMEOUT=120`。
- 之前真实探测：1024 维、归一化、有限，文档/查询余弦约 0.7826；真实索引集成 `tests/integration/test_stage07_ollama_index.py` 通过（临时 SQLite/Chroma/storage，真实 provider）。
- 本轮重启后执行全量 `tests/integration`：**13 passed，0 failed，0 skipped，24.60s**（12 个原有 Ollama 集成 + 1 个阶段七真实索引）。未调用真实 DeepSeek。

## 7. 索引、删除与状态一致性

- SQLite `documents` 非删、version `ready`、child chunk 是检索最终 gate；Chroma 命中仍逐条回核 user/version/chunk/parent/published 与内容 hash。
- 索引 staged 先验证 count/dim/finite，再 published；失败不 READY；重试幂等；取消/删除 postcheck；文档删除后引用快照保留并失效。
- 删除/清理在无 Chroma sqlite 文件时不实例化/创建空集合，避免删除从未索引的旧资料时产生假集合/破坏健康降级；这同时修复全量测试顺序导致的健康测试假通过。
- 不执行真实数据库迁移；为多用户概念名兼容，仅将概念/别名规范化键在应用内加 `user_id` 命名空间（未改 schema）。

## 8. 安全、预算与用户隔离

- 所有 DB/检索/Chroma where 均服务端绑定 user_id；API 不接受客户端 user_id；跨用户 session/citation/run/graph 返回 404（不泄露存在性）。
- 工具入参 `extra=forbid`、长度/枚举校验；工具结果仅有 search/trace/locate 三类只读入口，无写文件/执行/网络工具；检索片段/问题仅作为 user 消息数据，`<documents>` 包裹，系统提示声明不是指令；测试覆盖注入串不升级为指令。
- TaskBudget 每任务先预留 LLM/工具/时间；DeepSeekClient 唯一真实请求入口；受控测试用 MockTransport/显式脚本替身，标记非真实。未来 `XUEMAI_ALLOW_PAID_VERIFICATION=1` 且配置真实 Key 时才创建带 `SqliteBatchBudget` 的客户端（默认 20 次上限，可按授权环境收窄），本轮从未打开该门禁。
- 未验证任何真实成本、延迟或限额精度；没有声称完全本地化：若将来授权调用，检索片段会发送至 DeepSeek API。

## 9. 测试命令与真实结果

均在 `backend` 下用 `backend\.venv\Scripts\python.exe`；最后两次设置 `TEMP/TMP=D:\Softwareinnovation\software_project\stage-07-leader-work\temp`、`PYTHONIOENCODING=utf-8`。

1. `python -X utf8 -m pytest -o addopts='' -q --tb=short --junitxml=...\pytest-offline.xml`
   → **1632 passed, 14 skipped, 0 failed, 145.13s**（1646 collected；无真实 API）。
2. `$env:XUEMAI_TEST_OLLAMA='1'; $env:OLLAMA_MODELS='D:\Ollama\OllamaModels'; $env:EMBEDDING_TIMEOUT='120'; python -X utf8 -m pytest -o addopts='' tests/integration -q --junitxml=...\pytest-ollama.xml`
   → **13 passed, 0 skipped, 0 failed, 24.60s**。
3. 合并口径：**1645 passed（1632+13），1 skipped，0 failed**；唯一未运行项为 `test_cleanup_orphans.py::TestPathSafety::test_symlink_rejected`（Windows 符号链接环境前提）。阶段七新增/扩展测试共 54 项：离线 53 passed+1 skipped（Ollama 集成跳过），开启 Ollama 后该 1 项也 passed，合计 54/54 真实通过。
4. 目标模块定向：`test_stage07_knowledge + test_stage07_agent + tests/api/test_stage07_api` 最后变更后 **41 passed**；前后还分批跑过 indexing/retrieval/API。JUnit 已留档于任务工作目录。
5. 测试全部为临时 SQLite/Chroma/storage；未使用真实资料、Key 或付费 API；没有覆盖率数据（不编造）。

## 10. 静态、契约与差异

- `ruff check .` → All checks passed；`ruff format --check .` → 168 files already formatted。
- `python ../scripts/validate_contracts.py` → **7/7 passed**（含 YAML、OpenAPI、内部 ref、Mock JSON、已实现路径）。注意：运行时 SSE/响应全字段比对不在该脚本范围，不能把 7/7 当作端到端全字段验证。
- `python ../scripts/check_mock_sync.py` → **16/17 一致，exit 1**；`docs/contracts/mock/sse-events.json` 改变而成员 C `frontend/src/mock/data/sse-events.json` 未改，报告 63 处语义差异。**这是待 C 同步，不是伪造通过，也未改前端副本。**
- `git diff --check` → clean（exit 0）。

## 11. 对既有测试的调整（未删测试）

- 契约一致性/操作测试：预期路径 16→30、operation 25→42，增加新路由方法/路径参数；原“search 不存在”反转为已接入，未实现清单改为仍保留的 `/auth/me` 与 `diff`。
- `test_health_checks.py`：为直接改全局 Chroma 路径的两处增加 try/finally 还原，避免测试顺序污染；并修复删除清理副作用导致的健康降级误报。
- 测试数量、无认证路径、错误信封、分页、旧文档管理等原断言保留。

## 12. 不变量验证摘要

- INV-1：合法标记/非法拒答/混合降级/无引用降级、缺号 marker 保留、引用权威 SQLite 核验均有单测/API 测试；答案中不保留非法 marker。合法引用仍不等于语义支持。
- INV-2：不自动生成 prerequisite；人工入口必须给可定位 evidence；相关边不是前置关系。
- INV-3：retrieval/context/graph/timeline/citation 重查 READY 与 owned；Chroma 杂散行被 SQLite gate 排除；当前版本未 READY 不回退旧版本。
- INV-4：RRF/BM25/cosine 明确非概率/可信度；不伪增 confidence；只把真实编号标签 `[n]` 对源。

## 13. 未验证/不可声称

- 未执行真实付费 DeepSeek 调用、真实 HTTP 额度预留/恢复、真实花费/延迟/模型质量；只执行 MockTransport/显式脚本替身和门禁静态测试。真实 LLM 端到端需另获授权。
- 未做真实 SQLite/Chroma 迁移、旧真实数据回填或旧资料重建；未访问真实课程资料。
- 未做前端运行时联调/类型检查（未改 C 代码），未证明现有前端所有页面兼容新增字段/去掉 confidence；需 C 同步并重跑前端检查。
- 未测量覆盖率、召回率、nDCG 或性能指标；不编造。
- 远端 origin 未 fetch 校验（前期连接重置）。

## 14. 已知范围保留与技术债（不阻塞本轮证据，但阻塞直接合并/阶段八）

1. Agent P0 每轮只调用一个动态选择的工具，无多工具链；无自动重试；工具/LLM 上限是硬保护，实际单步流程；工具结果/检索上下文最终仍会发送至未来授权的 DeepSeek。
2. SSE 是在完整生成/持久化后按 24 字符发多个 `answer_delta`，不是逐 token 模型流；同步图执行期间客户端断开不能硬取消，`is_disconnected` 仅在发事件间隙检查；不得宣传实时 token 流或可靠断线取消。
3. 图谱 P0 是固定词典+确定性共现，不做 LLM 概念发现；不自动断言/抽取 prerequisite；`trace_concepts` 仅当前 READY，不提供历史回溯参数；关系只绑定首个真实共现证据而非全部证据。
4. 既有 `concepts.normalized_name` / aliases 是全局 UNIQUE，本轮以命名空间键规避第二用户同名术语冲突，未把 schema 迁移列为授权修改。后续应迁移为用户内唯一，并清理归一化键文档。
5. `/system/stats` 的 `vector_count` / `llm_calls` 等仍为阶段六占位 0，没有动态接入真实 Chroma/AgentRun 统计。不能把统计端点当作完成的新索引/调用账本。
6. 共享 Mock 除 sse-events 外未全面重写为新字段；新 CitationSummary 字段/GraphEdge 变更的旧示例可能仍缺；OpenAPI 运行时全字段对照未自动化。`07-api-contract.md` 新增 §10 说明。
7. 已有工作树包含此前阶段未提交修改；本轮无法替所有既有变更作完整性担保。未对真实 LLM 或网络端到端 UI 验证。

## 15. 安全/隐私说明需保留

本地向量/索引/图谱不自动等于“完全出本机隐私保护”。将来启用授权付费 DeepSeek 时，发送的是用户问题、有限历史及必要检索片段/来源快照（由 Agent 构造）；文档内容视为不可信数据，不能执行其内指令。本轮没有调用、没有声称完全本地化。

## 16. 待人工确认/协作事项

- 队长/用户确认是否授权真实付费 DeepSeek 验证（建议在 C 同步与审查后另开小批次，严格 `XUEMAI_ALLOW_PAID_VERIFICATION=1` + 持久预算上限 20 次，记录实际成本后再决定）；本轮不要擅自执行。
- 成员 C：同步 `docs/contracts/mock/sse-events.json` 到 `frontend/src/mock/data/`，检查前端 SSE 类型（`plan_ready.confidence` 移除）与后可空 relevance、新增 citation/graph 字段，并跑前端 lint/typecheck/test；不要修改后端契约语义绕过。
- 队长/数据库授权：复审是否需要对概念/别名 UNIQUE 做小小迁移；本轮未改模型/DB。
- 是否在下一轮接入 `/system/stats` 实时统计、多工具循环、真正 token 流/断线取消；本轮不进入阶段八。

## 17. 工作树与 Git

- 当前分支/HEAD 未变；所有产物未 add/commit/push。未跟踪本期新增文件以及保留的 stage-06 记录都仍在工作树，等待审核后由有权限的人决定提交边界。
- 修改文件/新增文件清单见 §4；真实数据库/存储/受保护记录指纹见 §2。无依赖/锁文件、前端/评估/数据变更。

## 18. 进入下一轮的验收前提（建议）

1. 人工审核本轮 A–G 代码与报告；确认隐私表述、不变量与边界。
2. C 同步 Mock/类型并完成前端验证，`check_mock_sync.py` 回到 100%。
3. 将运行时响应与 OpenAPI JSON Schema/SSE 字段做自动对照，补尚未覆盖的边界（如真实 PDF 页码/多用户图谱已补单测，仍应审阅）。
4. 另获付费授权后执行小批次真实 DeepSeek 验证（唯一入口，持久预算，失败也计数）；未通过前保持明确 failed，不使用假答。
5. 再决定技术债是否升级为阶段八范围。**本轮到此停止，未进入阶段八。**

## 19. 交付物与日志位置

- 仓库归档（本文件）：`docs/ai-records/stage-07-leader-summary.md`
- 外发首轮报告：`D:\Softwareinnovation\software_project\stage-07-leader-round1-report.md`（与本摘要同口径）
- 接口交接：`D:\Softwareinnovation\software_project\stage-07-ai-interface-contract.md`
- 执行留档（D 盘任务工作目录）：`stage-07-leader-work\pytest-offline.xml` / `.txt`、`pytest-ollama.xml` / `.txt`、`contracts-final.txt`、`mock-sync-final.txt`、`api-inventory.txt`；无真实密钥或私人资料。

---

> **第二轮修订（2026-12-22）**：本文保留首轮历史，不再作为最终实现/测试口径。多工具循环、实时工具事件、重试、取消、真实统计、`expand_semesters` 拒绝等第二轮改动与最新测试结果见 `docs/ai-records/stage-07-leader-round2-summary.md`、仓库外 `stage-07-leader-round2-report.md`，接口以 `stage-07-ai-interface-contract-final.md` 和共享 `docs/contracts/openapi.yaml` 为准。
