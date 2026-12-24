# stage07-runtime-chunk-map-v3 — 后端真实运行时导出适配器

日期：2026-12-23（统一集成）。评估侧唯一正式输入契约以
`evaluation/RUNTIME_MAPPING_CONTRACT.md` 为准；本文件只说明后端实际导出入口和
与运行时版本的绑定方式。

## 入口

```python
from app.services.runtime_chunk_export import build_runtime_chunk_map_v3

payload = build_runtime_chunk_map_v3(
    session,
    user_id=owner_id,                       # 服务端绑定用户，绝不取模型入参
    inventory_documents=inventory_docs,     # 阶段六盘点中的 entries；需带 file_id/logical_doc_id/file_sha256/file_name
    version_files={version_uuid: "D01", ...},  # 导入流程保存下来的显式完整 version_id→file_id
    dataset_version="v3-candidate",
    git_sha=full_git_sha,
    index_build_id="stage07-int-...",
)
```

- 函数只读、无 HTTP 路由、不写库、不调用 Embedding/LLM。
- `schema_version` 固定为 `stage07-runtime-chunk-map-v3`，`provenance` 显式固定为
  `real_runtime`；只有真实隔离库导出的产物才可交给 B 的 v3 loader。
- `documents[]` 每个元素带 `file_id`、`logical_doc_id`（来自盘点，不能猜）、
  `file_sha256`、完整 `version_id`、真实文件/元数据与 `chunks[]`。`chunks[]` 为
  该版本真实 parent/child 记录，保留完整 `chunk_id`/`parent_chunk_id`、内容、页码/
  章节/段落范围；非 PDF 页码真实为 `null`。
- 导出前校验用户归属、Document 未删、版本 `status=ready`、`file_name` 和
  `file_sha256` 与盘点逐字一致；不靠标题、SHA 或向量相似度猜绑定。绑定错误直接报错。
- 默认实际实验只应绑定 current READY 版本。`version_files` 也允许显式传入同一逻辑
  文档的历史 READY 版本（仅用于 q014 这类已声明历史范围），导出会保留 `is_current`
  元数据；**导出存在历史版本不等于默认检索范围扩大**。运行时检索仍必须显式传
  `include_history=true` 与 `version_ids=[...]`（见 `SearchRequest`）。
- 返回的 `git_sha`、`index_build_id`、`exported_at`、`dataset_version` 必填且不得为空；
  索引重建后必须重新导出，不能复用旧 ID。
- 本适配器不生成 qrels。由成员 B 的 `map_evidence.py` + `convert_runtime_qrels.py`
  只接受 `provenance=real_runtime`、唯一完整 child、无歧义；转换失败不写部分正式 qrels。

## 隔离集成验证（2026-12-23）

使用真实上传/新版本接口、真实解析/分块、真实本地 `qwen3-embedding:0.6b` 与临时
SQLite/storage/Chroma 生成：

- 8 个唯一物理文件（D01/D02/D04/D05/D06/D07/D08/D09）→ v3 `documents[]` **8 个绑定条目**；
  D06/D07 为同一运行时 Document 的 v1/v2。SQLite 实际为 **7 个 logical Document 行、8 个 DocumentVersion 行、8 个 file_id 绑定**（不要把 `documents[]` 的 8 条目、8 个版本和 7 个逻辑文档混为一个数）。
- 75 chunks：37 parent + 38 child；v2 page/hash 等真实字段随 DB 导出。
- 向量维度实测 1024；检索 Vector/BM25/Hybrid 各返回真实来源；默认 current 排除 D06，
  显式 `include_history=true + version_ids=[D06,D07]` 才召回 v1。
- v3-candidate 的 71 条证据映射 `matched=71`、`runtime_verified=71`、歧义 0、拒绝 0；
  runtime qrels 转换 71/71、无截断 UUID、无参考 chunk ID。

实际产物（真实映射、映射明细、qrels、日志）保存在仓库外
`stage-07-integration-work/runtime-mapping/` 与 `runtime-qrels-v3/`；未提交模型权重、
数据库、向量索引或临时文件。
