## 2026-12-24 阶段八第一轮队长A：显式历史可信范围与固定 RAG 适配器

- 使用工具：DeepSeek Harness 会话内编码代理（模型标识 `deepseek-v4.1-flash`；不编造 Harness 版本）。
- 任务：在不提交、不推送、不合并、不调用真实付费模型、不执行正式实验的边界内，
  补齐 Chat/Agent 显式历史版本可信范围，提供内部固定 RAG 实验适配器，并做离线/真实本地
  Ollama 工程验证。
- 输入上下文：`AGENTS.md`、阶段七最终交付/交接、OpenAPI、`evaluation/EXPERIMENTS.md`、
  `evaluation/datasets/v6-frozen/META.json`、`evaluation/STAGE08_HISTORY_SCOPE_TASK.md`
  以及现有 Chat/Agent/retrieval/citation/budget 实现。
- 输出：
  - 新增 `backend/app/rag/retrieval/history_scope.py`、`backend/app/agent/answer_prompt.py`、
    `backend/app/experiments/{__init__,fixed_rag}.py`。
  - 修改 `backend/app/{schemas/chat,schemas/search,services/chat_service,api/v1/chat,api/v1/search,agent/production,rag/retrieval/hybrid,llm/deepseek_client}.py`
    及 OpenAPI/07 接口文档。共享 frontend 未修改。
  - 新增/更新阶段八离线、API、真实 Ollama 工程测试及外部四份报告。
- 人工修改：由代理按本轮授权直接修改；未提交、未推送、未合并、未改冻结数据/真实库/前端/
  依赖锁文件；未启用真实付费调用。
- 验证方式：默认后端全量 `1761 tests / 0 failed / 0 errors / 15 skipped`；真实本地
  Ollama 集成 `14 passed`；Ruff check/format、OpenAPI 7/7、Mock sync 17/17 通过。
  q014/q028 使用新隔离运行时的真实 v3 映射（新 UUID，不是旧固定值），并做真实 Ollama
  embedding 工程验证；模型回答仅使用受控替身/MockTransport，不计正式实验。
- 遗留问题：无真实 DeepSeek 复测；B 尚未接入批量执行器、C 尚未适配可选 scope 字段；
  `trace_knowledge` 在显式历史模式下只做同范围检索、不返回未按版本建模的图谱关系；
  Git CLI fetch 因网络失败，远程提交/树已通过 GitHub REST API 独立核对。
  详细证据与需队长确认事项见仓库外 `stage-08-leader-work/round-01/` 四份报告。
