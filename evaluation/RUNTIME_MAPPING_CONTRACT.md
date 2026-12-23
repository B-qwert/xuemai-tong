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
