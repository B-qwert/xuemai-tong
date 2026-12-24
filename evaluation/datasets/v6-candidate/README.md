# v6-candidate（阶段七最终修正候选，冻结前待G1授权）

- 由v5-candidate派生；v1-draft/v1-candidate/v2-candidate/v3-candidate/v4-candidate/v5-candidate全部保留未覆盖。
- 40题，tune32/test8；**68 qrel**；类型实际：cross_semester12、multi_hop6、single_hop15、no_answer6、ambiguous1；requires_multi_semester_evidence13；requires_explicit_history仅q014/q028。
- `status=FINAL_CANDIDATE_READY_FOR_G1_FREEZE_AUTHORIZATION`、`frozen=false`、`human_verified=false`；未冻结，等待队长G1。
- q029按最终人工决定B纠正D07合成资料及标准答案：BCNF决定因素必须是关系模式的**超键（Superkey）**，非候选键；题干保持，tune/single_hop/D07当前必要证据保留。旧纠错前D07快照在`evaluation/reports/archive/pre-bcnf-correction-2026-12-24/`；v1-v5旧语料不可宣称无条件复现。
- q009最终A（同意v5新题）、q032最终A（同意v5新题），均不改题；q033按遗留决策1最小修订为D04p4数组/链表实现与分析入栈/出栈/入队/出队复杂度，保持tune/single_hop（原本即single_hop）。
- q015、q018按最终遗留决策2/3保留multi_hop；逻辑段落级多证据综合，实际v6 child/parent覆盖限制见运行时审计，不自动改类。
- 累计逐题人工判断28次/20道不同题（第一轮15+第二轮10+最终新题3；q029重复，q009/q032新增）；8/8测试、12/32调优；20题未逐题人工审核。六项集中与三项遗留授权不计；q033未算新增逐题原文验证。
- 决策文件：`human_decisions_final_v6_2026_12_24.json`、`round3_final_new_question_decisions_2026_12_24.json`、`final_legacy_decisions_2026_12_24.json`、`central_decisions_2026_12_24.json`、前两轮原始文件；差异：`candidate_changes.json`、`corpus_corrections_2026_12_24.json`。
- 本目录只是等待G1的最终修正候选，不是已冻结正式版本。

<!-- v6-final-audit-attached -->
- v6全量审计：40题/68 qrel/780对，validation errors=[], bad quotes=0；类型统计c12/m6/s15/n6/a1。共享证据段52对、共享实际child102对；合并语料指纹 `f8750363dab249256184ef722a327241f83de6a44c2e8bdb1b46bb7167aa6ae8`。
- q029按最终B使用修正后的D07原文与超键答案；q033按遗留1已改D04p4，旧q019/q033实质子集消失（0共享段/child，answer sim0.167）。
- q015、q018按遗留2/3保留multi_hop；v6实际必要段落分别同child00009/00011覆盖全答，报告披露为逻辑段落级多证据分类，不等同多child检索/复杂链式推理。
- 当前docs仅表示待G1整体验收的v6候选，未冻结；frozen=false、human_verified=false。
