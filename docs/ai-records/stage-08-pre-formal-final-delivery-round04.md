# 2026-12-26 阶段八正式实验前最终安全复核与增量交付（第 04 轮）

- 使用工具：DeepSeek Harness（会话模型标识：`deepseek-v4.1-flash`）。
- 任务：按总协调 D5–D9 完成最终定向安全复核、增量 Git 交付、新 HEAD CI、正式来源重新绑定与四题最终计划准备；禁止真实付费、真实DeepSeek调用、正式实验和 PR 合并。
- 输入上下文：上一轮六份验收报告及未提交七文件 diff、Chroma/SQLite runtime export 与 mapping、ProductionAgent/DeepSeekClient/Stage08 adapter、公开 DeepSeek 官方模型价格与思考模式文档（2026-12-26 再次核验）。
- 新增最小安全修复：
  - `backend/app/services/runtime_binding.py` 与 `backend/app/rag/indexing/store.py`：导出/校验实际存储向量的 float32 内容摘要；恢复时验证 collection 名与 cosine、向量数量及精确 ID 集合、维度、完整关键 metadata、SQLite/export 对应关系和实际向量内容；新增只在已存在 collection 上读取 metadata 的方法。
  - `evaluation/xuemai_eval/leader_adapter.py`：隔离 marker 升级 v2，保存并复用实际向量内容摘要；恢复前执行真实 SQLite/Chroma 内容完整性校验；初次隔离在目录就位后验证，失败不留未验证目标。
  - `evaluation/xuemai_eval/source_binding.py`：来源守卫核对向量内容摘要键集、格式和聚合指纹。
  - `backend/app/agent/production.py` 与 `backend/app/experiments/stage08_adapter.py`：普通产品默认仍保留一次瞬态重试；正式实验 Agent 显式关闭未知结果重试（无状态码网络/解析异常及可能已转发的 502/504 网关结果），仅保留既有受预算约束的显式瞬时状态重试。
  - `evaluation/xuemai_eval/source_binding.py`：正式来源守卫在 `provenance_mode_and_export_trust` 中按实际 tracked 文件重算 source fingerprint 并与 provenance/export 比对，补上“同步篡改标记并重签包 manifest 仍拒绝”的负向缺口；检查总数保持 13。
- 新增/更新确定性测试：runtime 完整性负向、ProductionAgent 正式重试策略、Stage08 adapter 真实接线、runtime binding 新导出向量摘要断言。
- 人工修改：无。所有修改为本代理按 D5 实施并等待总协调复核。
- 验证方式（最终代码状态）：Backend 全量 1814 tests（1783 passed、31 skipped）；Ollama 专项 15 passed；Evaluation 160 passed；Frontend 241 passed 与静态检查；OpenAPI 7/7；Mock 17/17；本地真实 loopback HTTP 异常/重试/预算探针 23/23；隔离 runtime 内容恢复正向与 10 项负向全部符合预期；受影响 G13 十二场景真实 loopback HTTP 矩阵 12/12 PASS。冻结数据和原始 runtime 哈希保持不变；原工作区真实 DB/项目计划书未由本代理写入。真实 DeepSeek 调用与正式实验均为 0。
- 遗留问题与边界：真实付费四题工程验证及完整 tune/test 未授权；工作树最终交付与正式绑定结果见仓库外 `stage-08-integration-work/pre-formal-final-delivery/reports/`。本记录不构成付费授权。
