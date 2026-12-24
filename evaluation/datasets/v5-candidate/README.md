# v5-candidate（阶段七最终集中修订候选，未冻结）

- 由 `v4-candidate` 派生；v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate 保留未覆盖。
- 40题：tune 32 / test 8；**68 qrel**；类型计数：{'ambiguous': 1, 'cross_semester': 12, 'multi_hop': 6, 'no_answer': 6, 'single_hop': 15}。
- `status=FINAL_CANDIDATE_READY_PENDING_HUMAN_CONFIRMATION`；`frozen=false`、`human_verified=false`、`human_review_required=true`、`review_method=ai_assisted`、`reviewer_type=ai`。
- 两轮真实人工：第一轮15题、第二轮10题，共25次判断、18道不同题、重叠7题、第二轮新增q016/q028/q029；已覆盖8测试题、10调优题，22题未逐题人工审。六项集中决策是授权方案，不等同于六道题逐题人工通过。
- 第二轮9题同意保留；q029待重新设计。最终仍需最后人工确认的新题：`q009`、`q029`、`q032`（当前不标人工通过）。
- q016: multi_hop→single_hop；q019: 依据集中决策3条件核验 multi_hop→single_hop；q015暂保留multi_hop并在质量审计披露child级分类局限。
- q004/q008原则上保留（不同评价目标）；q019/q033：q019已改single_hop，q033与q019的答案子集风险已在审计中提出最小修订建议，未获授权不改。
- `requires_explicit_history`仅q014/q028；v5重建索引后在其history_scope补入新的真实version_ids，绝不复用v4旧UUID。
- 决策记录：`round1_decisions_2026_12_24.json`、`round2_decisions_2026_12_24.json`、`central_decisions_2026_12_24.json`、`human_decisions_final_2026_12_24.json`；差异：`candidate_changes.json`；质量审计见仓库外 final-consolidation 报告。
- 这是未冻结候选：不得直接用于正式实验；不得声称已获得全部人工确认。

<!-- final-v5-quality-audit-attached -->
- 全量审计：40题/68 qrel，780无序对；验证0错误、引文/元数据0错误；类型统计与v5 META一致。共享证据段53对、共享实际child103对（仅审计线索，不等于泄漏）。
- 残留实质子集重叠：`q019/q033`（同D04 p7 child，q033答案严格被q019包含）；本轮未获授权重写，最小修订建议见质量审计报告。`q004/q008`、`q007/q013`、`q011/q025`、`q020`、`q023/q040`经专项核验按决定保留。
- 分类局限：q015按集中决策4暂留multi_hop；但实际必要p10/p11映射到同一child（`..._00009_child`），该child已覆盖全答，报告披露不擅改。另记录q018同一child观察，未改类。
