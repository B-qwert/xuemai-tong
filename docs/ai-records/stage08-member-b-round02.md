## 2026-12-25 阶段八第二轮成员 B P0 开发

- 使用工具：DeepSeek Harness 对话内编码助手（模型：deepseek-v4.1-flash）；未三处伪造或推断 CLI/IDE 版本号。
- 任务：在不调用真实付费 API、不执行正式实验的前提下，完成 D06/D08–D10 权威原始字节恢复、v6-frozen 审计与来源绑定守卫、三项 P0 实验的正式 runner 契约、独立预算预检、逐题持久化中断恢复及离线回归。
- 输入上下文：用户提供的 `stage-08-round-02-shared-contract.md`、`stage-08-leader-round-02-experiment-adapter-contract.md`、`stage-08-leader-round-02-runtime-binding-report.md`、`runtime-binding-v6-frozen-dirty-engineering` 工程绑定包；仓库内 `AGENTS.md`、`evaluation/` 既有实现及 `docs/architecture/11-testing-evaluation.md`。
- 输出：仓库内 `evaluation/xuemai_eval/{formal_runner,leader_adapter,run_guard,source_binding,v6_frozen_audit}.py`、对应 tests、`evaluation/scripts/{audit_v6_frozen,run_formal_experiments}.py`，以及仓库外 `stage-08-member-b-work/round-02/` 六份报告和 evidence。
- 人工修改：无直接人工改码。依据用户明确授权对 D06、D08–D10 做二进制安全换行恢复；C 代码、A 后端业务、冻结数据集、锁文件均未改。
- 验证方式：2026-12-25 在 `xuemai-tong` 下执行 `uv run --project backend ruff check evaluation`（exit 0，All checks passed）、`ruff format --check evaluation`（exit 0，69 files already formatted）、`pytest -q evaluation/tests`（140 passed in 6.09s，0 failed/skipped/xfail），并运行 v6 审计（ok=true，12 checks）与来源绑定验证（engineering ok=true，13 checks；formal ok=false，2 个预期拒绝原因）。
- 历史 lint 债处理：为让既有 Evaluation CI 的 `ruff check ../evaluation` 全目录门禁实际通过，在 B 主责的 `evaluation/` 内清理了既有 83 条 Ruff 诊断：RUF100 未使用 noqa、整目录 Ruff format、49 条 safe/unsafe 自动修复及 1 处 `PLC0206` 迭代键手动改 `.items()`；为保持既有异常 API，13 处 `TRY004` 建议以显式 `noqa: TRY004` 保留 `ValueError`（实测改为 `TypeError` 会破坏 `test_invalid_path_judgment_is_rejected[clarification-yes-x]`）。共触及 38 个既有 tracked Python 文件，均为 `evaluation/` 范围内 lint/格式修复。
- 遗留问题：本地没有 A 最新源码（`backend/app/experiments/stage08_adapter.py`、`app/core/cost_guard.py`、支持 cost_guard 的 `DeepSeekClient` 不存在），真实 Adapter 联调仅完成契约级接线与 fake 注入测试，须在统一集成环境补跑；真实付费和正式实验调用均为 0。真实 SQLite/Chroma 未在本地打开，binding 包验证为只读导出 JSON 交叉核验。
