## 2026-12-25 阶段八第二轮队长 A 正式开发（接口收敛 / 实验适配 / 运行时绑定）

- 使用工具：DeepSeek Harness 当前会话工具（未提供可核验的版本号，不作版本猜测）
- 任务：落实 D1–D21；完成共享契约、后端增量、D06–D10 生成器确定性文本写出、阶段八只读运行时绑定导出、真实实验 Adapter（exp1/exp2/exp3）、工程验证与报告。
- 输入上下文：阶段八第一/第二轮前置六份调查报告、B/C 四份报告与接口需求、当前第一轮未提交实现（11 modified + 10 untracked）、阶段七冻结凭证/原隔离 runtime、`AGENTS.md`、OpenAPI/API 契约文档。前置与 B/C 源码边界以实际文件为准。
- 输出（实际修改/新增，未提交）：
  - 共享契约：`docs/contracts/openapi.yaml`、`docs/architecture/07-api-contract.md`；仓库外 `stage-08-leader-work/round-02/stage-08-round-02-shared-contract.md`。
  - 后端：`backend/app/schemas/{chat,search}.py`、`backend/app/services/{chat_service,runtime_binding}.py`、`backend/app/agent/{answer_prompt,production}.py`、`backend/app/experiments/{fixed_rag,stage08_adapter}.py`、`backend/app/rag/citation/service.py`、`backend/app/rag/retrieval/{history_scope,hybrid}.py`、`backend/app/knowledge_graph/service.py`、`backend/app/api/v1/search.py`、`backend/app/core/{error_handlers,cost_guard}.py`、`backend/app/llm/deepseek_client.py`。
  - 生成器：`sample-data/generate_samples.py`（D06–D10 文本改用 UTF-8/LF 字节写出；文本常量/正文未改；支持 root 参数到临时目录；PDF/DOCX 未改/未宣称跨平台确定性）。
  - 测试：`backend/tests/unit/test_stage08_{round2_contract,generator_bytes,adapter,cost_guard}.py`、`backend/tests/integration/test_stage08_runtime_binding.py`、`backend/tests/api/test_stage08_chat_history.py`（新增用例）。
  - 仓库外绑定包：`stage-08-leader-work/round-02/runtime-binding-v6-frozen-dirty-engineering/`；六份 round-02 报告与证据目录。
- 关键行为：`scope` 唯一规范；`done.scope`（含 failed/worker 异常）、`AgentRun.requested_scope/requested_filters/retrieved_version_ids`（plan_json 无迁移）、`retrieval_result.retrieved_version_ids`、Citation `is_current`、错误 details reason_code/空白校验、Agent 实验 top_n≤10（默认产品不变）、`trace_concepts` optional retrieval_top_n；Fixed/Agent 真实 adapter；只读 runtime exporter/PROVENANCE；新增可选 `Stage08CostGuard`（`DeepSeekClient(cost_guard=...)`，SQLite 保守预留/结算，非流式，仅实验注入）与 MockTransport 预算测试；修复 cosine distance 极小负数容差（测试 double 暴露的实际数值问题）。
- 人工修改：由本轮代理按用户授权直接编写；未改 evaluation/frontend/v6-frozen/原 runtime/真实 DB/storage；未做 Git add/commit/push/merge/reset/stash/tag；未调用真实 DeepSeek，未执行正式实验。
- 验证：Ruff check/format; `scripts/validate_contracts.py`（7/7）与 `check_mock_sync.py`（17/17）; 新单测/适配器测试；真实 runtime 绑定测试；真实 Ollama stage08 条件集成测试（1 passed）；第二轮完成时完整 `pytest -q` 最终结果 1783 tests / 0 failed / 0 errors / 15 skipped（默认测试；skipped 为未启用 Ollama 条件项与符号链接环境；真实 Ollama 条件项另行实跑通过）。最终收尾复测见 `stage-08-leader-work/git-delivery/`。实际命令/退出码/报告路径见 `stage-08-leader-work/round-02/evidence` 与最终报告。
- 遗留/风险：本轮 worktree dirty，绑定包仅 `engineering_validation_only` / `formal_experiment_ready=false`；正式运行需后续授权 clean commit、重生成/核验 stage08 绑定；B 仍需改其旧 v5 index_build_id 与 qrels 40-query 误写契约、接入新 Adapter/新 schema；C 仍需前端类型/解码同步；未做真实付费、正式实验或真实前后端联调；PDF/DOCX 跨平台字节未验证/不在声称范围。
- 最终收尾审核（2026-12-25）：新增共享-only 示例 `docs/contracts/mock/stage08-round-02-final-fields.example.json`（既有 17 个前端引用 Mock 未改/同步仍 17/17）；OpenAPI `retrieval_result.requested_top_n` 补齐；`Stage08CostGuard` 修正自定义费率结算、非有限配置拒绝并新增跨实例并发预留测试；其余累计成果进入 Git 交付，详见仓库外 `stage-08-leader-work/git-delivery/` 四份报告。
