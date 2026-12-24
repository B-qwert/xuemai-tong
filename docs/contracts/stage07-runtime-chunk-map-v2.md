# stage07-runtime-chunk-map-v2 — 后端运行时 Chunk 导出契约

> **集成后状态（2026-12-23）**：v2 仅为历史兼容导出，不满足成员 B 最终
> `stage07-runtime-chunk-map-v3` 的 `schema_version/provenance/documents[].chunks[]`
> 契约，**不得再用于正式评估映射或转换为运行时 qrels**。当前导出入口见
> `docs/contracts/stage07-runtime-chunk-map-v3.md` 与
> `evaluation/RUNTIME_MAPPING_CONTRACT.md`。`build_runtime_chunk_map` 保留用于既有测试。

日期：2026-12-22。实现入口：`backend/app/services/runtime_chunk_export.py` 的
`build_runtime_chunk_map(session, *, user_id, document_ids=None)`。

这是供成员 B 评估侧读取的**只读导出适配器**，不是 HTTP API、不运行评估、不写库。
它只返回当前服务端绑定用户拥有、未软删除、`current_version_id` 指向的 READY
DocumentVersion 的全部真实 parent/child Chunk；不读历史版本、不跨用户。

```python
from app.services.runtime_chunk_export import build_runtime_chunk_map

export = build_runtime_chunk_map(session, user_id=owner_id)
# {"contract":"stage07-runtime-chunk-map-v2","exported_at":"...","user_id":owner_id,
#  "scope":{"user_scoped":true,"only_current_ready":true,"document_ids":null},
#  "stats":{"documents":1,"versions":1,"chunks":2,"parents":1,"children":1},
#  "chunks":[ ... ]}
# document_ids=None 表示所有；显式 [] 返回空；给定的列表严格按完整 document UUID。
```

## 1. 每个 `chunks[]` 记录的字段

| 字段 | 类型 | 来源/含义 |
| --- | --- | --- |
| `logical_doc_id` / `doc_id` / `document_id` | string | 均为 `documents.id` 的完整 UUID；逻辑文档与运行时文档标识相同，不靠标题/模糊匹配。 |
| `file_id` | string | `document_versions.id` 的完整 UUID。当前 schema 没有独立文件表，DocumentVersion 就是文件版本记录；该别名不截断。 |
| `file_sha256` / `sha256` | string | `document_versions.sha256`，真实文件内容 SHA256；测试数据不冒充真实文件。 |
| `version_id` | string | `document_versions.id` 完整 UUID。 |
| `version_no`、`version_status`、`is_ready`、`is_current` | int/string/bool | 版本号、真实状态；导出只含 `status="ready"` 且 current。 |
| `user_id` | string | 服务端绑定的归属用户；不是模型/客户端可控输入。 |
| `semester_id`、`semester_name`、`academic_year`、`term_no` | string/int | 真实学期行。 |
| `course_id`、`course_name` | string | 真实课程行。 |
| `document_title`、`doc_type` | string | 真实 Document 元数据。 |
| `file_name`、`file_ext`、`file_size` | string/int | 文件版本元数据；不导出服务器 `file_path`。 |
| `chunk_id` | string | `chunks.id` 完整值；当前生产生成器保留完整 version UUID，**不截断**。 |
| `parent_chunk_id` / `parent_id` | string/null | parent 行是 null；child 行是真实 parent 的完整 `chunk_id`。 |
| `chunk_type`、`chunk_index` | string/int | `parent` / `child` 与版本内序号。 |
| `page_start`、`page_end` | int/null | Chunk 的真实页码范围（非 PDF 可为 null）。 |
| `section_path` | string/null | Chunk 章节路径。 |
| `para_start`、`para_end` | int/null | Chunk 的段落范围。 |
| `char_offset_start`、`char_offset_end` | int/null | 子块内字符偏移（不是全文偏移/PDF 高亮坐标）。 |
| `char_count`、`content_hash`、`content` | int/string | 实际 Chunk 原文及真实长度/哈希；原文为实际入库文本。 |

## 2. 映射规则与限制

- 只读、服务端 `user_id` 限定，所有 JOIN 同时限定 owner 与 READY/current/未删；
  不提供跨用户管理导出。
- 不截断任何 UUID/Chunk ID；不使用前缀匹配、标题模糊匹配或向量最近邻制造文档映射。
  正式证据映射用完整 `logical_doc_id`→`version_id`→`chunk_id`→`parent_chunk_id`。
- `file_id=version_id` 是本后端文件版本记录的实际 ID 别名；下游不得把它当另一个独立表。
- 返回值是当前真实数据库状态；导出前后若资料被删除/重建，下一次导出自然不同。它不是
  下载入口，不含绝对存储路径或 API Key。
- 仅完善导出契约，不执行正式 40 题实验，不改成员 B 数据集/脚本/结果，不改真实业务库。
