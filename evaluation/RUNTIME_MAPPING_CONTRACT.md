# 阶段七评估输入输出契约（运行时映射 v3）

> 用途：把评估数据中的**逻辑证据**（`file_id`/`doc_id` + `version_id` + `para_index` + `evidence_quote`）映射到队长真实检索索引中的完整 `version_id` 与 `chunk_id`。
> **阶段六参考分块 `stage6-...` 不是运行时真实 ID**；没有 v3 运行时导出时，`map_evidence.py` 只验证映射算法，输出 scope 明确为 `stage6_reference`。
> v1/v2 导出已废弃；v2 不含 provenance，v3 显式要求 `provenance`，避免把合成样例或未核验映射自动当成真实运行时映射。

## 1. 输入：运行时 chunk 映射 `stage07-runtime-chunk-map-v3`

```json
{
  "schema_version": "stage07-runtime-chunk-map-v3",
  "provenance": "real_runtime",
  "exported_at": "2026-12-22T12:00:00+08:00",
  "git_sha": "<队长检索代码的完整 Git SHA>",
  "index_build_id": "<本次索引构建标识（建议提供，用于判断导出是否已过期）>",
  "dataset_version": "v1-draft",
  "documents": [
    {
      "file_id": "D01",
      "logical_doc_id": "L-2024-2025-1-PROG-LECTURE-01",
      "file_sha256": "fc8b6c026757525ee4813652b07b20166b59cc97596ebdf40eb353562f58e6b0",
      "version_id": "完整运行时 version UUID/ID，不得截断",
      "chunks": [
        {
          "chunk_id": "完整运行时 chunk UUID/ID，不得截断",
          "chunk_type": "child",
          "content": "该 chunk 的完整文本（与索引内文本一致）",
          "section": "第3章 函数与算法初步",
          "page_start": 3,
          "page_end": 3,
          "para_start": 12,
          "para_end": 12,
          "char_offset_start": 70,
          "char_offset_end": 209
        }
      ]
    }
  ]
}
```

### 必填字段与校验

| 字段 | 必填 | 校验/说明 |
| --- | --- | --- |
| `schema_version` | 是 | 必须精确等于 `stage07-runtime-chunk-map-v3`；v1/v2 或其他值会被拒绝 |
| `provenance` | **是** | 只能显式声明为 `real_runtime`、`synthetic_fixture` 或 `external_unverified`；缺失或未知值会被拒绝。只有 `real_runtime` 才能把结果标为真实运行时映射 |
| `documents` | 是 | 数组；缺失或类型错误会被拒绝 |
| `documents[].file_id` | 是 | 必须与阶段六资料清单 `file_id` 一致 |
| `documents[].logical_doc_id` | 是 | 必须与清单中该 `file_id` 的 `logical_doc_id` 一致 |
| `documents[].file_sha256` | 建议（提供时必校验） | 提供后必须与清单 SHA256 一致 |
| `documents[].version_id` | **是** | 完整运行时版本 ID；不得为空、截断或模糊匹配 |
| `chunks[].chunk_id` | **是** | 完整运行时 chunk ID；全局唯一，不得为空、截断或伪造 |
| `chunks[].chunk_type` | 是 | 只能是 `parent` 或 `child`；证据映射以 `child` 为最终块 |
| `chunks[].content` | 是 | 字符串；须与索引中的文本一致，供 quote 精确包含判断 |
| `chunks[].section` / `section_path` | 建议 | 章节信息；数组会被拼成 ` > ` 连接字符串，用于人工复核 |
| `page_start/page_end` | 建议 | 真实页码；DOCX/MD/TXT 无可靠页码时为 `null` |
| `para_start/para_end` | **强烈建议** | 真实段落下标（0 基）；用于避免相同文本在其他段落产生假歧义 |
| `char_offset_start/char_offset_end` | 可选 | 真实块在原文件/清洗文本中的偏移；跨块候选排序使用 |

### 重复资料与多版本

- 同一 `file_id` 可以导出多个不同 `version_id` 的 document；**同一 `file_id + version_id` 不能重复**。
- 不同物理文件即使内容完全相同（如 D02/D03、D09/D10），也必须按 `file_id` 分别保存，不能合并。
- `chunk_id` 在整份导出中必须唯一；重复会导致导出被拒绝。
- 证据需要跨版本时，必须显式提供完整 `version_id`；证据未提供且同一文件有多个版本时返回 `runtime_version_ambiguous`，不会自动选择。
- 顶层 `exported_at`、`git_sha`、`index_build_id`、`dataset_version` 是追溯元数据；报告必须记录实际值。索引重建后必须重新导出，不能复用旧 ID。
- `provenance` 必须由导出方显式填写并原样保留；工具不会从文件名、路径或字段推断为 `real_runtime`。`synthetic_fixture` / `external_unverified` 映射的 `runtime_verified` 为 `false`，且必须人工复核，不得作为正式实验运行时就绪证据。
- 只有 `provenance=="real_runtime"` 的 matched、唯一 child chunk、完整 `version_id` 且 `manual_review_required==false` 的映射，才允许经 `convert_runtime_qrels.py` 转成新的运行时 qrels。

### 输入校验的边界

导出文件只做结构、ID 完整性和与阶段六清单的一致性校验。**它不能证明 chunk 文本来自当前生产索引，也不能证明语义正确性**；导出时点和索引构建标识仍需队长确认。

## 2. 映射命令

在队长电脑的仓库根目录下执行（PowerShell）：

```powershell
cd backend
uv run python ../evaluation/scripts/map_evidence.py `
  --dataset-dir ../evaluation/datasets/v1 `
  --inventory ../evaluation/reports/stage07-parser-inventory.json `
  --runtime-map ../evaluation/examples/runtime-chunk-map.v3.example.json `
  --output-dir ../evaluation/reports `
  --prefix stage07-v1-runtime
```

不带 `--runtime-map` 时只能得到 `verification_scope='stage6_reference'` 的参考映射，不能称为正式运行时证据映射。示例文件中的 ID 均为示例，不能用于真实实验。

### 输出 Schema

`<prefix>-evidence-map.jsonl` 每行一条证据映射结果，主要字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `evidence_key` | string | `query_id:source_doc_id:para_index:index`，仅用于去重/定位 |
| `query_id` | string | 原问题 ID |
| `source_doc_id` | string | 原始证据中的 `doc_id`/`file_id` |
| `file_id` / `logical_doc_id` / `file_sha256` | string/null | 解析后的资料身份 |
| `version_id` | string/null | 证据指定或唯一确定的完整版本 ID |
| `requested_chunk_id` | string/null | 证据原样提供的 chunk ID |
| `page` / `section` / `para_index` | 原始值 | 证据定位字段 |
| `match_status` | enum | 见下一节 |
| `matched_chunk_id` | string/null | 唯一匹配时的完整 chunk ID；歧义时为 `null` |
| `matched_chunk_ids` | string[] | `matched` / `ambiguous_chunk` / `spans_multiple_chunks` 的全部精确候选 |
| `candidate_chunk_ids` | string[] | 精确候选（与 `matched_chunk_ids` 在歧义/跨块时相同） |
| `matched_chunk_content` | string/null | 唯一匹配的 chunk 文本，供人工复核 |
| `matched_chunk_section` | string/null | 唯一匹配的 chunk 章节 |
| `unmatched_reason` | string/null | 未匹配、歧义、版本或 chunk 校验失败的原因 |
| `issues` | string[] | 段落/页码/章节不一致、逻辑别名等需人工复核的信息 |
| `manual_review_required` | boolean | 未匹配、歧义、跨块或任何定位不一致均为 `true` |
| `verification_scope` | enum | `runtime`、`runtime_synthetic`、`runtime_external_unverified` 或 `stage6_reference` |
| `runtime_map_provenance` | string/null | 原样保留导出顶层 provenance；参考映射为 `null` |
| `runtime_verified` | boolean | 仅在 `provenance=real_runtime` 且唯一匹配时为 `true`；**不表示语义正确** |

`match_status` 集合：

- `matched`：唯一确定。
- `ambiguous_chunk`：多个 child chunk 精确包含 quote；不自动选第一个。
- `spans_multiple_chunks`：quote 跨多个 child chunk；不自动分配单一 ID。
- `paragraph_matched_no_chunk`：quote 在段落中存在，但未在任何 child chunk 中精确出现。
- `ambiguous_document`：按 file_id/logical_doc_id/SHA256 解析到多个物理文件，且没有唯一完整 version_id。
- `runtime_version_ambiguous` / `runtime_version_mismatch` / `runtime_missing_document`：版本未唯一确定、版本不存在、缺失运行时文档。
- `chunk_id_not_in_version` / `chunk_id_mismatch`：完整 chunk ID 不存在，或存在但不包含 quote。
- `unmatched_doc` / `unmatched_quote` / `unmatched_empty_quote`：资料、quote 未匹配或 quote 为空。

**确定性规则**：只按文件/逻辑资料/SHA256 找资料；quote 只允许空白归一化后的**精确匹配**；不接受模糊相似度，不截断 UUID/ID，不自动回退到参考 chunk。

### 输出示例（仅演示结构，ID 为虚构）

```json
{"query_id":"q001","file_id":"D01","logical_doc_id":"L-...","version_id":"ver-...","match_status":"matched","matched_chunk_id":"chunk-...","matched_chunk_ids":["chunk-..."],"candidate_chunk_ids":["chunk-..."],"verification_scope":"runtime","runtime_map_provenance":"real_runtime","runtime_verified":true,"manual_review_required":false}
```

## 3. 评估工具输入文件 Schema

### 3.1 数据集（`evaluation/datasets/v1/`）

- `queries.jsonl`：每行至少 `id`、`query`、`type`、`split`、`expected_answer_points`（数组）、`expected_evidence`（数组）。`expected_evidence[]` 含 `doc_id`、`semester`、`course`、`page`、`section`、`para_index`、`evidence_quote`、`grade`、`necessary`。真实运行时映射前 `chunk_id` 保持 `null`。
- `qrels.jsonl`：每行至少 `query_id`、`doc_id`、`grade`；运行时版本还必须含完整 `chunk_id` 与 `version_id`。`necessary=true` 只标在必要证据上。
- `META.json`：至少 `version`、查询数、类型/划分计数、版本状态、已知限制。
- `evaluation/docs_manifest.json`：`documents[]` 含 `file_id`、`logical_doc_id`、`file_sha256`、`semester`、`course`、`page_count`、`duplicate_of`、`version_relation` 等。

> **运行时 qrels 与证据映射输出的关系（重要）**：`map_evidence.py` 只输出 `*-evidence-map.jsonl` / summary / manual-review CSV，**不会回写或自动生成 `qrels.jsonl`**。`evaluate_retrieval.py` 和 `evaluate_answers.py` 读取的是 `--dataset-dir/qrels.jsonl`。正式分块级实验前，必须先把 `provenance=real_runtime` 的 v3 证据映射与原始 qrels 交给 `convert_runtime_qrels.py`：
>
> ```powershell
> cd backend
> uv run python ../evaluation/scripts/convert_runtime_qrels.py `
>   --qrels ../evaluation/datasets/v1/qrels.jsonl `
>   --mapping-jsonl ../evaluation/results/stage07-v1-runtime-evidence-map.jsonl `
>   --output-qrels ../evaluation/results/stage07-v1-runtime/qrels.jsonl `
>   --output-report ../evaluation/results/stage07-v1-runtime/runtime-qrels-report.json
> ```
>
> 转换器只接受 `provenance=real_runtime`、`match_status=matched`、唯一 child chunk、完整 `version_id` 且 `manual_review_required=false` 的行；遇到缺失、歧义、跨块、父块或 provenance 非真实运行时即拒绝，不猜 ID、不写部分 qrels。输出 qrels 保留原始字段，并显式记录 `version_id`、`chunk_id`、`verification_scope`、`runtime_map_provenance`。**不得修改 `v1-draft`/`v1-candidate`/`v2-candidate`，不得用阶段六参考 chunk ID 冒充运行时 qrels。** 结构示例见 `evaluation/examples/runtime-qrels.example.jsonl`；示例中的 ID 均为虚构占位符，`provenance` 不得自动标为真实运行时。
>
> **正式运行时输入目录（2026-12-23 收尾核对）**：`evaluate_retrieval.py` / `evaluate_answers.py` 只有 `--dataset-dir`，没有独立 `--qrels` 参数；`load_dataset(dataset_dir)` 固定读取该目录的 `queries.jsonl`、`qrels.jsonl`、`META.json`。因此正式评分前，应在仓库外新建一个**派生评估输入目录**（例如 `stage-07-integration-work/runtime-eval-input-v3/`）：复制待冻结且已批准的 `queries.jsonl`/`META.json`，把 `convert_runtime_qrels.py` 的完整 runtime qrels 复制为该目录的 `qrels.jsonl`，再用 `--dataset-dir` 指向该目录。不要将 runtime qrels 写回 v3-candidate，更不要把原始 `chunk_id=null` 的候选 qrels 当正式分块级输入。离线受控 smoke 已验证：runtime qrels 产生 34 个有评估的 chunk 指标（fixture 结果，不是真实实验）；原始 qrels 的 chunk 指标为 `null`、`has_chunk_qrels=false`、`ranking_metric_counts.chunk=0`。
>
> **构建一致性**：输出 qrels 行携带完整 `version_id`/`chunk_id`、`verification_scope=runtime`、`runtime_map_provenance=real_runtime`，但不内嵌 `git_sha`/`index_build_id`；`evaluate_*.py` 也不会自动校验这些字段。正式运行的最小纪律是：保留 v3 map 的 `dataset_version`/`git_sha`/`exported_at`/`index_build_id` 与 `runtime-ingestion-state`/run-info 一并归档；确认 `dataset_version` 与冻结数据版本相等、`git_sha` 与检索代码版本相等、同一 `index_build_id` 的索引/映射/qrels 成套使用；重建索引或重建 documents/versions 后重新导出/映射/转换，旧构建 ID 的 chunk_id 不能混用。**收尾实测**：`evaluate_retrieval.py` CLI 不传 `valid_chunk_ids`；旧/未知 chunk ID 不会被匹配（该题 hit=0、MRR=0/排名为零），但 `invalid_id_count` 不会增加，CLI 不会主动报错或拒绝整份旧构建结果。因此 `git_sha`/`index_build_id`/qrels 与结果文件成套的人工或包装器前置校验仍是必要的；不能只靠最终指标发现旧 ID 混用。

### 3.2 检索/回答结果（`stage07-retrieval-result-v1`）

每行一条 JSON：

```json
{
  "query_id": "q001",
  "status": "ok",
  "ranked_chunk_ids": ["完整 chunk ID"],
  "ranked_doc_ids": ["D01"],
  "latency_ms": 120,
  "answer": "可选：系统生成的回答",
  "citations": [{"chunk_id": "完整 chunk ID"}],
  "refused": false,
  "llm_calls": 0,
  "tool_calls": 0,
  "tokens": 0,
  "cost": 0.0
}
```

- `status` 只能是 `ok` / `failed` / `not_executed`。
- `ok` 至少要有排名字段（`ranked_chunk_ids`/`chunk_ids`/`retrieved_chunk_ids`/`ranked_doc_ids`/`doc_ids`/`retrieved_doc_ids`）或回答字段（`answer`/`citations`/`refused`）。
- 缺少某题的结果会记为 `missing`；`failed` 不进入排名均值；`not_executed` 明确标记未运行。
- 若只提供 `ranked_chunk_ids`，不自动猜 `ranked_doc_ids`；需要同时给 `ranked_doc_ids`，或有经确认的 chunk→doc 映射代码路径。
- 运行时 ID 必须原样完整；不得用截断 UUID 或模糊匹配。`citations[].chunk_id` 必须来自实际检索/回答系统，不能由评估工具生成。

### 3.3 人工答案要点审核

```json
{"query_id":"q001","point_id":"p1","status":"covered","reviewer":"成员B","note":""}
```

`status` 只能为 `covered` / `partial` / `missing` / `wrong`；`reviewer` 记真实审核人，不能由脚本填写或模拟。**人工审核缺失时返回 `not_provided`，不得当作通过。**

### 3.4 跨学期时间线/前置关系人工审核

```json
{"query_id":"q001","timeline_correct":true,"false_prerequisite_claim":false,"course_located":true,"evidence_supported":true,"reviewer":"成员B","note":""}
```

该文件用于实验三的人工审核，不是自动指标输入；`timeline_correct` 只表示证据支持的时间线是否正确，`false_prerequisite_claim` 表示是否错误宣称前置关系，`evidence_supported` 表示回答/结论有真实证据支持。审核人必须为真实人员，缺失时不得伪造。

## 4. 与队长的交付约定

1. 资料清单与 SHA256 以 `evaluation/reports/stage07-parser-inventory.json` 为准；若运行时资料 ID 与 `D01` 等 ID 不同，必须在映射导出中显式给出对应关系，不得让评估工具猜测。
2. 每个 `chunk_id` 必须在本次导出中唯一；同一 `file_id` 可有多个完整 `version_id`，但 `file_id + version_id` 不得重复。
3. 队长需提供 `exported_at`、`git_sha`、`index_build_id`、使用的资料权威文件；评估报告记录这些值。
4. 评估工具只读导出文件，不访问/修改真实数据库，不调用模型或付费 API。
5. 真实运行时 ID 尚未提供时，不得伪造或把阶段六参考 ID 写成正式 ID；评估报告必须明确标注 `pending_runtime_mapping`/`stage6_reference`。
6. 任何 `provenance` 必须由队长导出方显式声明并保留；评估工具不得改为 `real_runtime`，也不得把 `synthetic_fixture` / `external_unverified` 写入正式运行时结果。

## 5. v4 收尾修复的独立真实运行环境（2026-12-24）

- 独立目录：`stage-07-integration-work/final-remediation/runtime-v4-data/`（SQLite、临时storage、Chroma、logs）；真实上传/新版本/Git/SHA与解析分块经实际服务/worker完成，使用真实本地 Ollama `qwen3-embedding:0.6b`。无真实付费模型调用。
- `index_build_id=stage07-remediation-20b9dd36f39c`；8个唯一物理文件映射，75 chunks（37 parent/38 child），D06→D07为同一Document的v1→v2，D03/D10是精确重复文件经运行时去重未重复上传；实际映射 `final-remediation/runtime-mapping/stage07-v4-runtime-chunk-map.json`（schema仍是`stage07-runtime-chunk-map-v3`）。
- v4逻辑qrels 69条经 `map_evidence.py --runtime-map ...` 全部 matched=69 / runtime_verified=69 / ambiguous=0 / unmatched=0 / manual_review_required=0；再经 `convert_runtime_qrels.py` 转换69/69、拒绝0，输出 `final-remediation/runtime-qrels-v4/qrels.jsonl`。正式派生输入目录为 `final-remediation/runtime-eval-input-v4/`（queries/META + runtime qrels；原始v4-candidate未被改写为运行时ID）。
- 显式历史范围仅 `q014`（D06 v1 + D07 v2）与 `q028`（D06 v1）；runtime version IDs为：D06 `945843cc-d823-408e-be2f-c0c0c1be61e0`，D07 `c3dbdc93-2bea-4284-b659-98cce9fc0da1`（source `runtime-ingestion-state-v4.json`）。默认current-only对q014/q028的技术探针不含D06；显式历史检索可同时返回D06/D07（q014）或D06（q028）。技术探针不是正式实验，不据此调参。
- 任何重建索引/重新上传生成新version_id后，必须重新导出映射→映射证据→转换qrels并更新history_scope版本ID；不能沿用旧构建ID的chunk/version ID。v3的运行环境和历史数据集保持未覆盖。

## 6. v5最终候选的独立真实运行环境（2026-12-24）

- 目录：`stage-07-integration-work/final-consolidation/runtime-v5-data/`（独立 SQLite/storage/Chroma/logs；真实上传/版本/解析/分块/真实Ollama `qwen3-embedding:0.6b` 1024维）。`index_build_id=stage07-final-8e9f5654bfd4`；`dataset_version=v5-candidate`；8文件绑定、8版本、7逻辑Document、75 chunks（37 parent/38 child）、vector_count38、SQLite searchable current-child=31。Git基线 `6f9a5a32…` + 未提交工作区；导出时diff摘要与全部新v5 version/chunk IDs记录在`runtime-ingestion-state-v5.json`/`runtime-mapping/stage07-v5-runtime-chunk-map.json`。
- 新运行时的D06v1/D07v2真实版本：D06 `460985e8-6e59-4613-81e2-5d420df9f226`（is_current=false）；D07 `28010239-90e9-4737-9d41-e93dc288bc10`（is_current=true）；同Document `77c5b3f0-12f0-4dd2-a391-84845692c360`。**v4的version/chunk IDs在v5均为旧构建，未复用（检查交集为空）。** `history_scope.version_ids`仅 q014=[D06,D07]、q028=[D06]，只在真实v5派生输入出现。
- v5逻辑qrels68条→真实运行时映射：**matched68 / runtime_verified68 / ambiguous0 / unmatched0 / manual_review0**；转换 **converted68 / rejected0**，输出 `final-consolidation/runtime-qrels-v5/qrels.jsonl`。注意首稿q029的D08 p5在真实v5映射为两个child同时精确包含而`ambiguous_chunk`（已保留首轮日志）——已将其依据重新设计为D07p8 BCNF，q032改用D08p3关系模型；最终68/68才记全部通过。不得把首稿失败掩盖或作为成功。
- 真实派生评测输入：`final-consolidation/runtime-eval-input-v5/`（queries/META + runtime qrels，`PROVENANCE.json`中映射/查询/元数据SHA及构建ID）。evaluator只有`--dataset-dir`；必须指向该派生目录；raw v5-candidate的qrels `chunk_id=null`不能提供chunk级输入（synthetic_fixture smoke：runtime输入有33个chunk指标查询、raw输入chunk指标0/null）。evaluator当前不会自动校验索引过期/旧构建：使用前必须由本契约核对映射、构建ID、git/preimage、资料SHA与state一致。
- v5验证：`issues=[]`、`evidence_in_scope_reachable=true`；68条runtime qrel指向实际child、parent存在且同version；默认current-only top20对q014/q028均不含D06；显式历史q014必要4条映射到D06/D07（其中D07p13/p14/p15为同一child，重复命中同一chunk不等多跳）、q028必要1条仅D06。v5普通题33/33有qrel者在Top10命中全部必要child（技术探针、非正式实验，未调参）。
- **重建索引/上传新版本/换分块必须重跑全新ingestion→导出新mapping→map_evidence→convert_runtime_qrels→派生输入→校验并重新附history version_ids**。不可手动拼UUID；不可拿v4或任何旧构建ID冒充v5；对q029类似第一轮`ambiguous_chunk`必须拒绝映射或修正数据后再出；不得将失败标成通过。清晰区分本工程验证、真实模型复验和正式40题对照实验。

## 7. v6最终修正候选的独立真实运行环境（2026-12-24，G1前）

- **必须重建原因**：D07合成资料已作授权专业知识纠错，旧语料D07 SHA-256 `3ba3709f…`→新 `55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc`。v5运行时的version/chunk/build ID不得复用；旧语料快照/索引/映射/报告全部保留并明确仅为历史。
- 新隔离环境：`stage-07-integration-work/final-delivery/runtime-v6-data/`；`index_build_id=stage07-delivery-6cb4287151de`；`dataset_version=v6-candidate`；真实本地Ollama `qwen3-embedding:0.6b` 实测1024维；独立SQLite/storage/Chroma `xuemai_stage07_final_delivery_v6`。实际8文件绑定/8版本/7逻辑Document/75chunks(37parent+38child)/vector_count38；SQLite可检索current child31。D03/D10精确重复去重；D06v1/D07v2同Document；D08独立相似文档。
- 新D06/D07真实version IDs：D06v1 `93552cd1-e7de-4506-ac58-973d7aff1b5b`（current=false），D07v2 `6a30d751-9ce8-440b-b318-053e35ad6990`（current=true）；同Document `11ece549-5b1e-47a4-889c-8e26d25c40b2`。与v5版本/chunk交集为空（独立核验）；v6派生input仅q014用这两个ID、q028仅D06。
- v6逻辑qrels68 → `map_evidence` **matched68/runtime_verified68/ambiguous0/unmatched0/manual_review0**；`convert_runtime_qrels` **converted68/rejected0**；`runtime-qrels-v6/qrels.jsonl`68行、映射到20个不同child（多段同child正常）。所有必要child/parent/version/current/scope检查 `issues=[]`。
- 真实派生评价输入 `final-delivery/runtime-eval-input-v6/`（queries、META、runtime qrels、PROVENANCE）；PROVENANCE绑定v6 runtime build、mapping/qrels/queries/meta hash、合并语料指纹 `f8750363dab249256184ef722a327241f83de6a44c2e8bdb1b46bb7167aa6ae8`、D07新SHA、盘点/manifest SHA。raw `v6-candidate/qrels.jsonl`仍为可移植逻辑qrels(chunk_id=null)，不能直接当chunk指标输入。合成fixture smoke验证runtime派生输入有33个chunk指标查询，raw逻辑输入chunk指标0/null；不是正式实验指标。
- 默认current-only top20 q014/q028均不含D06；显式Top10 q014包含D06+D07、q028仅D06；无越界version。普通有qrel33题必要证据Top10全部命中（仅技术探针、未调参、不是正式结果）。
- **q015/q018 分类与检索难度分离**：按最终遗留决策2/3保留multi_hop（逻辑上各需综合两个独立证据段）。v6实际：q015的D07p10+p11均映射同一child `6a30d751…_00009_child`（覆盖p9–11），q018的D07p14+p15均映射同一child `6a30d751…_00011_child`（覆盖p12–15）；各自child及parent已覆盖完整答案。因此一次child命中即可取得完整证据；报告需披露这个运行时分块局限，不能把multi_hop解释为复杂链式推理或必定多次检索。题型分类按逻辑证据单位判定，不随分块策略自动改；运行时难度另列。
- **q029/q033**：q029用D07p8 corrected superkey原始段落；q033用D04p4（数组/链表实现栈队列+分析入栈/出栈/入队/出队复杂度），field均为grade2 necessary，独立唯一child可完整支持；不再用旧D04p7表。D07p8仍被q016/q029共用同一child（`6a30d751…_00007_child`）。
- **过期索引检查**：evaluator仍无自动过期检测；正式使用前必须核对dataset版本、runtime build、mapping/qrels、语料指纹、工作区状态和PROVENANCE。任何后续重建/修改D07等均需重跑独立隔离ingestion→mapping→conversion→derived input→history IDs，不能沿用本报告UUID。本v6运行时/探针仅为冻结前技术验收。

**G1后正式冻结（2026-12-24T19:49:49+08:00）**：`evaluation/datasets/v6-frozen/` 是v6-candidate的G1授权正式冻结，`frozen=true`。queries/qrels字节与v6-candidate相同，**未重建索引**，仍绑定真实构建 `stage07-delivery-6cb4287151de`；不是新索引或新实验。正式派生评价输入在仓库外 `stage-07-integration-work/g1-delivery/runtime-eval-input-v6-frozen/`，PROVENANCE绑定frozen META/freeze receipt/相同runtime qrels。逻辑qrels仍chunk_id=null；运行时IDs只对原构建有效，下一轮任何重建必须重新导出映射，不能把v6-frozen目录改名当新索引。
