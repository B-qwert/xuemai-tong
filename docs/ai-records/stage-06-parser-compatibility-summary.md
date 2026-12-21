# 阶段六：解析模块最终接口兼容性修复记录

- 日期：2026-12-20
- 项目：学脉通（B-qwert/xuemai-tong），分支 `feature/parser-ingestion`，HEAD `1a02b01a54da22e1674bbc824d57f57fd40551b8`
- 角色：队员 B（解析/清洗/分块/版本识别模块），由 AI 助手在本地工作区完成代码修改与测试
- 授权范围：只做接口兼容性修复，保留原有开发成果；不改服务层、数据库、API、OpenAPI、共享 Mock、成员 C 文件；不调用付费 API、不下载模型、不启 Docker；不执行任何 git 写操作；不进入阶段七

---

## 1. 完整块 ID 修复前后对比

文件：`backend/app/rag/chunking/chunker.py`，函数 `make_chunk_id`。

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 公式 | `f"{version_id[:8]}_{chunk_index:05d}_{chunk_type}"` | `f"{version_id}_{chunk_index:05d}_{chunk_type}"` |
| 前缀 | 仅 `version_id` 前 8 位（32 bit，不同版本可能碰撞） | 完整 `version_id` |
| 示例（version_id = `a1b2c3d4-1111-aaaa-0000-000000000001`） | `a1b2c3d4_00000_parent` | `a1b2c3d4-1111-aaaa-0000-000000000001_00000_parent` |
| 唯一性保证 | 依赖调用方保证前 8 位不重复 | 相同 `version_id`+`chunk_index`+`chunk_type` 必相同；不同 `version_id` 必不同 |
| `parent_id` | `parent_id = make_chunk_id(version_id, parent_index, "parent")`，只截断 8 位 | `parent_id` 指向完整父块 ID；`ChunkResult.child_of(parent_id)` 与 `to_dict()` 序列化保持正确 |
| 随机性 | 无（确定性） | 无（确定性，1000 次调用一致） |
| 索引与排序 | `chunk_index` 全局 0 基递增（父块先分配，子块依次分配） | 不变 |
| `make_vector_id` | 返回 `chunk_id` | 不变 |

`chunk_index` 起点（0）与排序语义、父子分块算法主体（1600/400/80/80/600、原子块不切、尾块合并策略）未变。

## 2. 碰撞回归测试证据

新增在 `backend/tests/unit/test_chunker.py`：

- `TestChunkId.test_versions_with_same_prefix_do_not_collide`：构造 `a1b2c3d4-1111-aaaa-0000-000000000001` 与 `a1b2c3d4-2222-bbbb-0000-000000000002`（前 8 位均为 `a1b2c3d4`），同一 `chunk_index`、`chunk_type` 生成 ID 必须不同，且分别等于各自完整 ID。
- `TestChunking.test_same_prefix_versions_produce_distinct_graph`：两个碰撞版本对同一文档分块，断言两版本 parent+child 的 `chunk_id` 集合互不相交；每个父块 `chunk_id` 以 `f"{version_id}_"` 开头；`child_of(parent.chunk_id)` 能按完整 ID 查回子块；`child.parent_id in parent_ids`；序列化 `to_dict()` 中 `chunk_id`/`parent_id` 携带完整 version 前缀。

实际运行结果：

```powershell
cd backend
uv run pytest tests/unit/test_chunker.py -o addopts="" -q
# 42 passed, 1 warning in 0.40s
```

（warning 为既有 `fastapi.testclient` 的 `StarletteDeprecationWarning`，与本模块无关。）

## 3. 本轮源码修复清单（除块 ID 外）

本轮按"仅在发现阻塞队长适配的缺陷时做最小修复"复核源码，发现并修复了 3 处来源偏移缺陷，均不改变公开接口：

1. **超长普通段落拆分后丢失绝对偏移**（`_split_long_paragraph`）
   - 修复前：拆分出的 `ParsedParagraph` 未复制 `char_offset_start/end`（为 `None`），导致超长段父块/子块的 `char_offset_*` 为 `None`。
   - 修复后：按 `text.find(piece, search_from)` 定位片段在原段落中的起点，`child_start = paragraph.char_offset_start + piece_start`、`child_end = child_start + len(piece)`；并保留 `table_index`/`row_index`/`cell_index`/`extra`。
2. **子块相对偏移与内容不一致**（`_split_children`）
   - 修复前：普通子块 `relative_char_offset_start = start + leading`；原子 code/table 子块使用 `leading` / `len(text.rstrip())`。
   - 修复后：普通子块 `relative_char_offset_start = start`、`relative_char_offset_end = end`（不修剪前导空白）；原子 code/table 子块 `relative_char_offset_start = 0`、`relative_char_offset_end = len(text)`。保证 `parent.content[rel_start:rel_end] == child.content` 与 `document.text[char_start:char_end] == child.content` 恒成立。
3. **含空段落时父块绝对区间与全文不一致**（`_new_parent` / `_build_parents` / `chunk_document`）
   - 修复前：父块内容用 `"\n\n".join(段落文本)` 拼接，`finalize_paragraphs` 跳过的空/纯空白段落在 `document.text` 中占据偏移，导致 `document.text[start:end] != parent.content`。
   - 修复后：当提供 `document.text`、各段偏移完整且每段 `document.text[char_offset_start:char_offset_end] == paragraph.text` 成立时，父块 `content = document.text[first_start:last_end]`（原样保留空隙），`paragraph_spans` 用各段相对首段的真实偏移，`offsets_complete=True`，父块 `char_offset_start/end` 取首/末段偏移，子块绝对偏移 = `group.absolute_start + rel`。偏移不完整时回退原拼接逻辑，且此时子块绝对偏移为 `None`（不伪造）。
   - 同时保留 `chunk_kind` 语义（单段落父块取其 kind，多段落父块 `"text"`）。

4. **清洗去噪声后的段内偏移映射**（`backend/app/parsers/cleaner.py`，本轮此前已接入）
   - 新增 `_strip_repeated_lines(text, repeated) -> tuple[str, list[int], int]`，删除命中重复页眉/页脚行与孤立页码行后重新建立"清洗后段内坐标 → 清洗前段落原文坐标"的 `offset_map`（半开区间），并让 `clean_document` 的 `paragraph_results[i].original_text` 始终等于清洗前段落原文。
   - 被删页眉/页码的段落在 `paragraph_results` 中保留对应项（文本为空），与清洗前段落一一对应（长度相等）。

## 4. 公开接口是否发生变化

**没有删除或重命名任何公开接口。** 具体变化：

| 项 | 变化 |
| --- | --- |
| `make_chunk_id` | 返回值长度变化（完整 `version_id` 前缀）；签名不变：`make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str` |
| `chunk_document` | 签名不变：`chunk_document(document: ParsedDocument, *, version_id: str, config: ChunkConfig \| None = None) -> ChunkResult` |
| `Chunk`/`ChunkConfig`/`ChunkResult` | 字段不变 |
| `parse_file` / `parse_bytes` / `parse` / `ParserRegistry` | 未改；**未**新增 `get_parser()`（按决策不要求）；**未**强制继承 `BaseParser`（现有四解析器已继承 `BaseParser`，行为契约不变） |
| `ParsedDocument` / `ParsedParagraph` / `ParsedWarning` | 字段未改 |
| `clean_text` / `clean_paragraph` / `clean_document` | 签名与默认值未改（`preserve_paragraphs=True` 保留）；去噪声偏移映射修正 |
| `compare_records` / `detect_version_relations` / `FileRecord` | 未改；阈值初值 0.75 / 0.55 / 0.80 保留 |
| `registry.parse_bytes(data, file_name, *, max_bytes=...)` | 未改；显式 `file_name` 用于识别格式与记录，内容寻址无扩展名路径场景已由测试验证 |

## 5. 四格式解析及来源定位验证

本轮新增兼容性测试（`backend/tests/unit/test_parsers.py` 的 `TestEntryCompatibility` 与 `TestSourcePositions`，共 12 个用例）：

- **显式文件名**：`parse_bytes(blob.read_bytes(), explicit_name)` 对 pdf/docx/md/txt 四种格式均能按显式文件名识别；无扩展名 `file_name` 抛 `UnsupportedFormatError`（415）；`doc.file_name` 原样记录显式名。
- **状态与版本**：各格式 `parser_version` 与 `metadata["parser_version"]` 一致（`pdf-pypdf-v1`/`docx-v1`/`md-v1`/`txt-v1`）；有警告时 `status == "warning"`。
- **异常码**：`EMPTY_FILE`(422)、`FILE_TOO_LARGE`(413)、`UNSUPPORTED_FORMAT`(415)、`PARSE_ENCRYPTED`、`PARSE_NO_TEXT_LAYER`、`PARSE_ENCODING_ERROR`、`FORMAT_MISMATCH` 均有断言；空页 PDF 返回 `EMPTY_PAGE` 警告。
- **异常信息安全**：加密 PDF、无文本层 PDF、格式不匹配、缺失文件四类异常的 `str(exc)` 均不包含 `tmp_path` 或嵌套目录名（如 `private_student_data`），也不包含原文内容（缺失文件仅报文件名 `missing.txt`）。
- **来源定位规则**：
  - PDF 页码从 1 开始（两页文档 `[p.page for p in paragraphs] == [1, 2]`，无 0）；DOCX/MD/TXT 所有段落 `page is None`；
  - 四格式 `para_index` 均 0 基连续（`list(range(len))`）；
  - `section` 与 `kind` 保留真实信息（MD 示例断言 `heading/text/code/table` 与 `"第一章 > 1.1 引言"`）；TXT 保留 `line_start`/`line_end`（1 基）与章节；
  - DOCX 表格 `extra["table_index"]/["row_count"]/["col_count"]` 与 `cell_map` 均为半开区间，断言 `table.text[cell["char_start"]:cell["char_end"]]` 等于单元格文本（首格 `"名称"`、末格 `"根-左-右"`）；
  - 四格式每段 `document.text[char_offset_start:char_offset_end] == paragraph.text` 成立。

## 6. 清洗偏移与分块规则验证

新增 `backend/tests/unit/test_cleaner.py` 的 `TestCleanDocumentTraceability`（7 个用例）：

- `paragraph_results` 长度等于清洗前段落数，且每项 `original_text` 等于清洗前对应段落原文；
- 去重复页眉行后，`offset_map` 逐字符满足 `original_text[source] == text[index]`；`map_span(0, len)` 的起点落在原页眉行之后（`>= len("某大学讲义\n")`），`start` 处字符与原文本首字符一致，切片内不含页眉文字；
- 被删除的孤立页码段在 `paragraph_results` 中保留为空文本项（`original_text == "1"` / `"2"`）；
- `map_span(start, end)` 为半开区间（`end - start == len(清洗后切片)`，映射源切片等于清洗后切片）；`map_start` 越界（-1、len+1）返回 `None`；
- 清洗后文档段落 `para_index` 连续且 `document.text[char_offset_start:char_offset_end] == paragraph.text`；
- `offset_map` 方向为"清洗后段内 → 清洗前段内"（全角空格/空白折叠示例）。

新增 `backend/tests/unit/test_chunker.py` 的 `TestChunkSourceOffsets`（10 个用例）：

- 含空段落/纯空白段落的文档：父块与子块 `document.text[char_offset_start:char_offset_end] == content`，`char_count == len(content)`；
- 空段 gap 下：`parent.content[rel_start:rel_end] == child.content`；
- 超长段落（`"x" * 3500`）拆分为 3 个父块，覆盖 0..3500、首尾对齐、每块及每个子块绝对区间与 `document.text` 一致；
- 前置段落之后的超长段落拆分同样保持一致；
- 超长代码块（>600）：单个父块 + 单个子块，`relative_char_offset_start=0`、`relative_char_offset_end=len(code)`、绝对区间与全文一致（**超长原子 block 保留为阶段七向量化需要处理的边界，本轮不提前实现向量业务**）；
- 超长表格（>600，120 行）：单个父块 + 单个子块，`char_count > 600`，不拆分；
- 短文档：单父块、单子块、`parent_id` 正确、绝对区间 `0..len(doc.text)`；
- `chunk_overlap=0`：子块首尾无间隙、拼接等于父块内容；
- 跨页（page 1/2）：子块 `page_start=1`、`page_end=2`、`para_start=0`、`para_end=1`，绝对区间与全文一致；
- 章节边界：两个父块各自绝对区间与 `document.text` 精确一致。

分块参数保持：父块 1600 字符、子块 400 字符、重叠 80 字符、普通子块 80–600 字符；原子块与短尾块例外按设计保留。

## 7. 版本识别状态

- 算法未改：`backend/app/parsers/versioning.py`，保持 SHA-256 流式（8KB 块）精确去重与版本候选识别；阈值保持初值 `DEFAULT_TEXT_VERSION_THRESHOLD=0.75`、`DEFAULT_TEXT_SIMILAR_THRESHOLD=0.55`、`DEFAULT_NAME_SIMILARITY_THRESHOLD=0.80`，未做无依据调参。
- 关系明确区分：`exact_duplicate`（SHA-256 相同）→ `version_candidate`（文本相似且存在版本线索或规范化名相同/不同）→ `similar_not_version` → `unrelated`。
- 候选必须人工确认：`CompareResult.requires_confirmation`、`is_auto_merge=False`；不自动合并或删除版本，不操作数据库。
- 文本相似度仅用于候选排序与人工确认依据，**不是经校准的置信概率**；正式阈值校准与实验留待后续评估阶段。
- 评估数据集保持 `draft`（10 份合成资料、40 题草案），本轮未改、未新增正式实验结果、未使用真实私人资料。

## 8. 修改文件清单（本轮）

| 状态 | 文件 | 说明 |
| --- | --- | --- |
| 修改 | `backend/app/rag/chunking/chunker.py` | 完整 version_id 块 ID；3 处来源偏移修复 |
| 修改 | `backend/app/parsers/cleaner.py` | 去噪声行偏移映射与 `paragraph_results.original_text` 修正 |
| 修改 | `backend/tests/unit/test_chunker.py` | 完整 ID 断言 + 同前缀碰撞回归 + `TestChunkSourceOffsets`（10 用例） |
| 修改 | `backend/tests/unit/test_cleaner.py` | 新增 `TestCleanDocumentTraceability`（7 用例） |
| 修改 | `backend/tests/unit/test_parsers.py` | 新增 `TestEntryCompatibility`（6 用例）与 `TestSourcePositions`（6 用例） |
| 修改 | `docs/ai-records/stage-06-parser-actual-contract.md` | 同步完整块 ID、偏移语义、空段 gap、测试计数与未验证项 |
| 修改 | `docs/ai-records/stage-06-parser-summary.md` | 同步 `chunk_id` 决策表述与兼容性修复说明 |
| 新增 | `docs/ai-records/stage-06-parser-compatibility-summary.md` | 本文件 |

未修改：`backend/pyproject.toml`、`backend/uv.lock`、任何 `api`/`core`/`models`/`schemas`/`services`/`llm`/`agent`/`frontend`/`docs/contracts` 文件、`.github/workflows`。未删除任何既有测试、未降低断言。

## 9. 实际测试结果

```powershell
$env:Path="C:\Users\ASUS\.local\bin;$env:Path"
cd backend

# 本模块全部测试（三个文件）
uv run pytest tests/unit/test_parsers.py tests/unit/test_cleaner.py tests/unit/test_chunker.py -o addopts="" -q
# 138 passed, 1 warning in 0.82s

# 分文件
uv run pytest tests/unit/test_parsers.py -o addopts="" -q   # 65 passed, 1 warning in 0.87s
uv run pytest tests/unit/test_cleaner.py -o addopts="" -q   # 31 passed, 1 warning in 0.40s
uv run pytest tests/unit/test_chunker.py -o addopts="" -q   # 42 passed, 1 warning in 0.40s

# Ruff（本模块相关 15 个文件）
uv run ruff check app/parsers app/rag/chunking tests/unit/test_parsers.py tests/unit/test_cleaner.py tests/unit/test_chunker.py tests/unit/_parser_helpers.py
# All checks passed!
uv run ruff format --check app/parsers app/rag/chunking tests/unit/test_parsers.py tests/unit/test_cleaner.py tests/unit/test_chunker.py tests/unit/_parser_helpers.py
# 15 files already formatted
```

说明：
- 唯一 warning 为 `.venv/Lib/site-packages/fastapi/testclient.py:1` 的 `StarletteDeprecationWarning`（`Using httpx with starlette.testclient is deprecated`），与解析模块无关。
- 修复后 138 个用例相较此前 107 个新增 31 个（parsers +12、cleaner +7、chunker +12，含 2 个碰撞回归）。
- 测试全部离线执行：不调用付费 API、不访问网络、模型未下载、未启动 Docker、未使用真实私人资料。
- 测试命令未使用 `-p no:warnings` 隐藏 warning，未跳过任何本应通过的测试。

## 10. 完整后端回归尚未执行的原因

- 当前环境缺 MSVC 构建工具，安装 `ai` 依赖时编译 `chroma-hnswlib==0.7.6` 失败（`error: Microsoft Visual C++ 14.0 or greater is required`），且 `langgraph` 缺失导致 3 个既有测试文件无法收集（`ModuleNotFoundError: No module named 'langgraph'`），另有 4 个健康检查用例因缺 `chromadb` 失败。
- 按本轮要求：不重新安装 MSVC、不反复安装失败的 AI 依赖、不修改 `pyproject.toml`/`uv.lock`，因此完整后端回归（含基线 453 passed/12 skipped 对照）交由队长在集成环境统一执行。
- 本轮未报告任何未运行的测试为通过；上述可运行范围之外的测试明确标记为"未运行"。

## 11. 当前 Git 状态

```powershell
git branch --show-current   # feature/parser-ingestion
git rev-parse HEAD          # 1a02b01a54da22e1674bbc824d57f57fd40551b8
git diff --stat             # 3 files changed, 180 insertions(+), 15 deletions(-)
                            # backend/app/parsers/__init__.py、backend/app/rag/chunking/__init__.py、sample-data/README.md
git status --short          # 3 个已修改 + 29 个未跟踪（本模块源码/测试/样例/评估/文档，含本文件）
```

- 未执行 `git add`/`commit`/`push`/`merge`/`rebase`/`reset`/`restore`/`stash`/`clean`，未切换分支。
- 本轮修改的 `chunker.py`、`cleaner.py`、三个测试文件与两份文档均为未跟踪新文件或已跟踪文件的修改，等待队长验收后再决定提交。
- `backend/uv.lock`、`backend/pyproject.toml` 无 diff。

## 12. 是否具备提交及创建 PR 的条件

**具备提交与创建 PR 的条件（需队长授权并在集成环境完成全量回归后由队长或授权人执行）：**

- 本模块 138 个离线测试全部通过，Ruff `check` 与 `format --check` 通过。
- 公开接口无破坏性变化；`make_chunk_id` 仅为修正碰撞缺陷的返回值变化，且已更新文档与测试。
- 未改任何禁止修改的文件，未改依赖与锁定文件，未删除既有测试。
- 提交前建议队长确认：
  1. 在集成环境（安装 `ai` 组后）执行完整后端回归并对照基线 453 passed/12 skipped；
  2. 确认 PR 说明中需 @ 的跨模块事项（`rag/chunking/` 新增、`parsers/versioning.py` 放置方案）；
  3. 确认 `make_chunk_id` 长度变化对既有数据库/Chroma 中 `chunk_id` 无历史数据影响（阶段六尚未正式入库）。

## 13. 队长接入注意事项

1. 内容寻址存储路径无扩展名时，调用 `parse_bytes(data, file_name=f"file{ext}")` 或 `parse_bytes(data, original_file_name)`；直接对无扩展名路径调用 `parse_file` 会抛 `UnsupportedFormatError`（415），这是按扩展名识别的既有约定。
2. 入库顺序建议：`parse_file/parse_bytes` → `clean_document` → `chunk_document(document, version_id=...)` → `compare_records`/`detect_version_relations`（人工确认后落库）。
3. `clean_document` 返回的 `CleanedDocument.document` 才是后续分块使用的清洗后文档；`paragraph_results[i].map_span(start, end)` 映射到清洗前段落原文坐标（半开区间），**不是**原文件字节偏移或 PDF 坐标。
4. `chunk_document` 的 `version_id` 必须是完整版本 ID 字符串（用于 `chunk_id` 前缀）；数据库 `chunks.id` 与 Chroma `id` 保持同一字符串。
5. 超长原子块（超长代码块/表格）会生成超过 600 字符的单个子块，属于阶段七嵌入策略需要处理的边界（不切断、不伪造来源），接入向量化时需注意分批或截断策略。
6. `ParserRegistry.parse_bytes` 不检查 `max_bytes`（大小限制在 `parse_bytes`/`parse_file` 入口）；接入层如有大小限制需求应调用 `parse_bytes`/`parse_file`。
7. 版本候选仅返回候选与依据，`requires_confirmation=True`、`is_auto_merge=False`，不应自动合并或删除旧版本；文本相似度不是置信概率。
8. 完整后端回归由队长在集成环境执行；本机缺 `chromadb`/`langgraph` 不构成本模块缺陷。
