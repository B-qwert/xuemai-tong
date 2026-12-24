# v6-frozen — 阶段七正式冻结数据集（G1授权）

- **冻结时间**：`2026-12-24T19:49:49+08:00`（Asia/Shanghai）。
- **冻结授权**：队长在审阅 final-delivery 四份报告后，于本轮任务输入明确授予G1：接受验收、冻结v6-candidate为v6-frozen、按范围commit/push及更新PR/CI。授权不含合并develop/main或阶段八。
- **来源**：`evaluation/datasets/v6-candidate/`；v1-draft（目录v1）、v1-candidate、v2-candidate、v3-candidate、v4-candidate、v5-candidate、v6-candidate均保留未覆盖。
- **身份**：`dataset_version=v6-frozen`、`version=v6-frozen`、`status=FROZEN_STAGE_07_G1_AUTHORIZED`、`frozen=true`；`human_verified=false`（全量独立人工验证未完成，不因冻结改为true）。
- **内容**：40题，tune32/test8，68逻辑qrel；类型cross_semester12、multi_hop6、single_hop15、no_answer6、ambiguous1；requires_multi_semester_evidence13；requires_explicit_history仅q014/q028。冻结前后queries/qrels字节一致；未改题干、答案、题型、split、grade、necessary。
- **语料**：D07已纠错BCNF为超基（Superkey）定义，合并语料指纹`f8750363dab249256184ef722a327241f83de6a44c2e8bdb1b46bb7167aa6ae8`；旧语料/旧候选保持历史快照 `evaluation/reports/archive/pre-bcnf-correction-2026-12-24/`。
- **运行时绑定**：仍为v6-candidate构建的真实索引`stage07-delivery-6cb4287151de`（未重建、未伪造新构建）；只对queries/qrels完全相同的内容进行G1正式冻结。历史q014=[D06v1,D07v2]、q028=[D06v1]运行时UUID仅对该构建有效；再建索引必须重新映射，不可复用。
- **评价输入**：正式派生目录 `stage-07-integration-work/g1-delivery/runtime-eval-input-v6-frozen/`（META/version与PROVENANCE同步v6-frozen）；运行时qrels原样绑定同索引，逻辑qrels仍不含运行时UUID。
- **局限**：20道不同题未逐题人审；q015/q016/q018/q019等分类与人工统计详见META；multi_hop为逻辑证据综合分类，q015/q018当前单child覆盖完整答案的局限继续披露。正式实验未执行。
