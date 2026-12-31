## 2026-12-31 阶段九 R4：D-03 跨版本去重与 FR-KGP-01/05 P0 修复

- 使用工具：DeepSeek Harness（DSH）当前会话；模型 deepseek-v4.1-flash；未读取或输出真实 API Key。
- 任务：接续 R3 独立验收，修复 D-03 跨版本去重；补齐 FR-KGP-01 概念抽取与 FR-KGP-05 人工先修关系；记录 FR-AGT-01 冲突等待裁决；完成零付费补充实验与回归验证。
- 输入上下文：R2 README/修复总报告/D-01~D-03/测试索引/实验基线影响；R3 README/总报告/56 项 P0 矩阵/D-03 复现/P0 调查/SHA256/final-status；冻结 `docs/architecture/01-requirements.md`、`04-rag-design.md §3.7`、`06-knowledge-graph-design.md`、`07-api-contract.md`；Git 规则 `AGENTS.md`；R2/R3 源码。
- 输出：
  - 后端/契约：`backend/app/rag/retrieval/dedup.py`、`hybrid.py`、`knowledge_graph/service.py`、`api/v1/graph.py`、`schemas/chat.py`、`schemas/knowledge.py`、`docs/contracts/openapi.yaml`、`docs/architecture/07-api-contract.md`；
  - 前端：`frontend/src/components/graph/PrerequisiteForm.tsx`、`PrerequisiteForm.module.css`、`frontend/src/utils/prerequisiteEvidence.ts`、`frontend/src/api/graph.ts`、`frontend/src/pages/GraphPage.tsx`、`frontend/src/types/graph.ts`；
  - 测试：`backend/tests/unit/test_r4_*.py`（4 文件）、`backend/tests/api/test_r4_graph_api.py`、`frontend/tests/prerequisite-form.test.tsx`；更新 2 个契约测试、1 个 R2 pipeline 旧跨版本断言。
- 人工修改：无；本轮全部为 DSH 开发修改。
- 验证方式：
  - 后端子集/全量：最终 **1905 collected / 1873 passed / 32 skipped / 0 failed（343.96s）**；真实本地 Ollama 条件 **14 passed（72.38s，与全量跳过中的 14 项重合，不重复相加）**；
  - Evaluation **164 passed（44.94s）**；前端 **29 files / 247 tests passed（336.07s）**；ESLint/TypeScript/生产 build 退出 0（build 24.51s，既有 AntD chunk-size 警告）；
  - Ruff check/format 通过（278 files）；OpenAPI **7/7**，Mock **17/17**；
  - R4 真实隔离 API **21/21 PASS**（真实 SQLite/Chroma/本地 Ollama；chat/Agent/LLM 未调用；真实 DeepSeek HTTP=0/0 CNY）；
  - 真实 Edge E2E **1 passed（9.2s）**，两张真实截图；Plan-A 合成实验 16 查询 × BM25/Hybrid，R2 before vs R4 after，32 个 query/mode 对比；
  - 历史资产：M18/R1/R2/R3 清单、F5/F6、Binding、冻结数据集、D22、主工作树/项目计划保持；R4 未提交。
- 遗留问题：FR-AGT-01 `compare_versions` P0/P1 原文冲突等待队长选择 A/B；FR-KGP-01 的 20 概念人工相关性抽样未执行（需非开发者）；真实 DeepSeek 模型答案/工具选择验证未授权；既有 `content_hash` 64 位 vs 设计 16 位技术债未改；未重跑正式 Tune/Test、未创建新 Binding、未 commit/push。
- 交付：`stage-09-final-acceptance-work/round-04-p0-repair/` 的 README、报告、最终状态、证据、日志、截图、SHA256 清单；未进入阶段十。
