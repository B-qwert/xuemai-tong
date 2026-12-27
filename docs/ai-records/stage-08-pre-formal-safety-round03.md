# 2026-12-26 阶段八正式实验前安全收尾（第 03 轮工程记录）

- 使用工具：DeepSeek Harness（会话模型标识：`deepseek-v4.1-flash`）。
- 任务：按总协调 D1–D4 进行正式实验前安全收尾与授权预检；禁止真实付费、正式实验和 Git 提交/推送/合并。
- 输入上下文：阶段八统一集成报告、`evaluation/xuemai_eval/{formal_runner,leader_adapter}.py`、`app/core/{cost_guard,budget_store}.py`、`app/llm/deepseek_client.py`、冻结 v6 数据与旧 formal binding 只读元数据、DeepSeek 官方公开价格/思考模式文档（2026-12-26）。
- 产出（外部证据目录 `stage-08-integration-work/pre-formal-safety/`）：真实 loopback HTTP 故障替身与矩阵（F01–F12）、G12 可控 usage 探针、四题 tune 待授权草案及 Runner 指纹、dirty engineering binding 与六份报告。
- 代码修改（未提交）：
  - `formal_runner.py`：新增 optional `selected_query_ids`，canonical 顺序并纳入归一化/指纹/恢复/报告；非法选择阻断；exp3 交集；修正 `records_executed` 不把隔离派生的 unknown 回执当作本轮执行。
  - `leader_adapter.py`：隔离 runtime 恢复复用 identity marker；允许 Chroma 正常运行时改写，非 Chroma 文件（包括 runtime.sqlite3/storage）仍逐文件原 SHA 校验，marker 缺失/篡改仍 fail-closed。
  - 对应 Evaluation 新增/更新确定性测试；Backend 增加 cost guard 实际出站 JSON 字节等长测试。
  - `docs/architecture/07-api-contract.md` 增补 §10.10；本记录。
- 人工修改：无。以上为代理按本轮任务上下文直接实现的代码与测试修改，尚待总协调审阅及另行授权 Git 交付。
- 验证方式：最终状态 Backend 1797 tests（skip 31）、Evaluation 160 passed、Frontend 241 passed；Ruff/format/lint/typecheck/build/契约 7/7/Mock 17/17；Ollama integration 15 passed；G13 真实 HTTP 故障注入 12/12 PASS；G12 loopback 可控 usage 探针全通过；冻结数据、原始 runtime、原真实 DB 未变。详见仓库外 `pre-formal-safety/reports/` 及证据 JSON。
- 遗留问题：修改未提交，旧 formal binding/旧远端 CI 不再覆盖新代码；须后续授权 Git 交付、新 HEAD CI、重新生成 formal binding 并重算正式计划指纹。G12 残余风险按 D1 接受，不代表供应商账单绝对上限；真实付费未授权、未发生。
