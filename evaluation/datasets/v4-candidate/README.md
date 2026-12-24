# v4-candidate（阶段七收尾修订候选，未冻结）

来源：`v3-candidate`。保留 v1-draft / v1-candidate / v2-candidate / v3-candidate 原样。

- 40题，tune 32 / test 8；69条 qrel；类型计数：cross_semester 12、multi_hop 8、single_hop 13、no_answer 6、ambiguous 1。
- `frozen=false`、`human_verified=false`、`human_review_required=true`、`review_method=ai_assisted`、`reviewer_type=ai`。15题真实队长抽查记录见 `leader_decisions_2026_12_24.json`；这不是40题全量人工审核。
- 2026-12-24 真实抽查原始统计：同意保留8题、待修订7题。新增/实质改题和未抽查改动共10题仍需再次确认，列表见 `META.json` 的 `requires_human_reconfirmation_query_ids`。
- q003 / q007 / q011 / q020 是待再次确认的新题；q013 按已确认方向落实；q015/q030 经实际原文核验重绑 D07 v2；q016/q028/q029 原未抽查、改动后待复核。
- 只有 q014（D06 v1 + D07 v2）与 q028（D06 v1）需要显式历史范围；真实 version_id 来自独立 v4 临时运行映射，记录在查询的 `history_scope.version_ids`。
- q040 歧义处理允许“请求澄清”或“按资料分算法”，澄清不因缺引用判错；两条 qrel `necessary=false` 表示没有跨路径无条件强制引用；分类路径的证据要求见 `answer_paths`。
- 所有改动、旧/新快照与原因见 `candidate_changes.json`；全量 AI 质量审计和 5 组未自动修改的 follow-up 见 `META.json.quality_audit` 及仓库外 `stage-07-integration-work/final-remediation/v4-quality-audit.json`。

此目录是候选，不应当作冻结数据集用于正式实验；未经再次确认的新题不标记人工通过。
