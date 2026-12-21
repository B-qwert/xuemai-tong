# 阶段六：解析/清洗/分块/版本识别 实际接口契约核对（队员 B）

> 文档状态：只读核对结果（2026-12-20），供队长统一接口与集成使用。
> 核对方式：直接读取 `backend/app/parsers/*.py`、`backend/app/rag/chunking/*.py` 与单元测试文件，**未修改任何源码/测试/契约/样例/评估**，未重新安装依赖、未运行测试、未执行任何 Git 写操作。
> 说明：本文中所有签名、字段、常量均来自实际源码；"未验证"项指当前测试文件中没有发现直接断言覆盖，而非未实现。

---

## 1. `backend/app/parsers/base.py` 公开类型与数据类

### 1.1 类型别名（第 13–15 行）

```python
FileType = Literal["pdf", "docx", "md", "txt"]
ParagraphKind = Literal["text", "heading", "list", "quote", "code", "table"]
DocumentStatus = Literal["ok", "warning"]
```

### 1.2 `ParsedParagraph`（第 101–123 行，dataclass）

| 字段 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `text` | `str` | 必填 | 段落文本 |
| `para_index` | `int` | `0` | 段落序号（由 `finalize_paragraphs` 重新分配，0 基连续） |
| `page` | `int \| None` | `None` | PDF 为 1 基页码；DOCX/MD/TXT 为 `None` |
| `section` | `str \| None` | `None` | 章节路径，`" > "` 连接 |
| `kind` | `ParagraphKind` | `"text"` | 段落类型 |
| `level` | `int \| None` | `None` | 标题层级（标题段落有效） |
| `line_start` / `line_end` | `int \| None` | `None` | TXT 1 基起止行号 |
| `char_offset_start` / `char_offset_end` | `int \| None` | `None` | `finalize_paragraphs` 按 `"\n\n"` 拼接计算的全文偏移 |
| `table_index` | `int \| None` | `None` | DOCX 表格序号（0 起） |
| `row_index` / `cell_index` | `int \| None` | `None` | 保留字段，当前 DOCX 表格单元格定位放在 `extra["cell_map"]` |
| `extra` | `dict[str, Any]` | `{}` | 扩展信息（见 §3） |

- 属性 `page_start -> int | None`：返回 `self.page`（别名，对齐数据库 `chunks.page_start` 命名）。
- **不存在** `page_no`、`section_path`、`is_atomic` 字段（与队长候选接口差异见 §11）。

### 1.3 `ParsedWarning`（第 126–132 行，dataclass）

```python
@dataclass
class ParsedWarning:
    code: str
    message: str
    page: int | None = None
```

### 1.4 `ParsedDocument`（第 135–165 行，dataclass）

| 字段 / 属性 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `file_type` | `FileType` | 必填 | |
| `file_name` | `str` | 必填 | 原始文件名（仅展示，不拼路径） |
| `paragraphs` | `list[ParsedParagraph]` | `[]` | |
| `metadata` | `dict[str, Any]` | `{}` | 见 §3 各格式元数据 |
| `warnings` | `list[ParsedWarning]` | `[]` | |
| `status` | `DocumentStatus` | `"ok"` | `__post_init__`：有 warnings 且原为 `"ok"` 时自动置 `"warning"` |
| 属性 `text` | `str` | — | `"\n\n".join(p.text for p in self.paragraphs)` |
| 属性 `page_count` | `int \| None` | — | 读 `metadata["page_count"]`，仅 `int` 时返回，否则 `None` |
| 属性 `parser_version` | `str \| None` | — | 读 `metadata["parser_version"]`，仅 `str` 时返回，否则 `None` |

- **不存在** `char_count` 字段/属性（可由 `len(document.text)` 获得）。

### 1.5 `BaseParser`（第 168–175 行，ABC）

```python
class BaseParser(ABC):
    parser_version: str = ""

    @abstractmethod
    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument: ...
```

注意：实际 `PdfParser` / `DocxParser` / `MarkdownParser` / `TextParser` 均**未继承** `BaseParser`，只是结构上提供同名 `parse_bytes` 方法和类属性 `parser_version`（鸭子类型）；`ParserRegistry.register(file_type: FileType, parser: BaseParser)` 接受这些对象。

### 1.6 模块级函数（第 178–191 行）

```python
def finalize_paragraphs(paragraphs: list[ParsedParagraph]) -> list[ParsedParagraph]:
    # 重新分配 para_index=0..n-1；char_offset_start/end 按 "\n\n" 拼接计；
    # 每段后偏移 += 2（即使最后一段也如此）
def normalize_offsets(paragraphs: list[ParsedParagraph]) -> None:
    # 原地调用 finalize_paragraphs
```

---

## 2. `backend/app/parsers/registry.py` 公开函数完整签名

```python
DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024
EXTENSION_TO_TYPE: dict[str, FileType] = {
    ".pdf": "pdf", ".docx": "docx", ".md": "md", ".markdown": "md", ".txt": "txt",
}

def normalize_extension(file_name: str) -> str            # .suffix.lower()
def detect_file_type(file_name: str) -> FileType            # 否则 UnsupportedFormatError
def parse_bytes(data: bytes, file_name: str, *,
                max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES) -> ParsedDocument
def parse_file(path: str | Path, *, max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
               encoding: str | None = None) -> ParsedDocument   # encoding 当前不使用
def parse(path: str | Path, **kwargs: object) -> ParsedDocument  # = parse_file
```

私有函数（未导出）：`_check_magic(file_type: FileType, data: bytes, file_name: str) -> None`、`_select_parser(file_type: FileType) -> BaseParser`。

### 2.1 `parse_bytes` 校验顺序（第 115–132 行）

1. `data is None` → `ParseFailedError("未提供文件内容")`
2. `detect_file_type(file_name)`（扩展名白名单，否则 `UnsupportedFormatError`）
3. `len(data) == 0` → `ParseEmptyError`
4. `len(data) > max_bytes` → `FileTooLargeError`
5. `_check_magic`：PDF 需 `data.lstrip()[:4] == b"%PDF"`；DOCX 需 `data.startswith(b"PK\x03\x04")`；否则 `ParseFormatMismatchError`
6. `_select_parser(file_type).parse_bytes(data, file_name)`

### 2.2 `parse_file`（第 135–160 行）

- 文件不存在/非普通文件 → `ParseFailedError(f"文件不存在或不是普通文件：{file_path.name}")`
- 先按扩展名 `detect_file_type(file_path.name)`；`size == 0` → `ParseEmptyError`；`size > max_bytes` → `FileTooLargeError`；读取后再次 `_check_magic`；再 `parser.parse_bytes`。

### 2.3 `ParserRegistry`（第 168–211 行）

```python
class ParserRegistry:
    def __init__(self) -> None
    @classmethod
    def default(cls) -> ParserRegistry          # 注册 4 种默认解析器
    def register(self, file_type: FileType, parser: BaseParser) -> None
    def get(self, file_type: FileType) -> BaseParser   # 未注册 → UnsupportedFormatError
    def parser_for(self, file_name: str) -> BaseParser
    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument  # 无 max_bytes
    def parse_file(self, path: str | Path) -> ParsedDocument              # 无 max_bytes
```

- **没有模块级函数 `get_parser()`**。队长候选接口 `app.parsers.registry.get_parser()` 当前不存在，需在适配层（队长侧或经授权后新增）提供，见 §12。

### 2.4 模块 `__all__`（第 214–251 行）

导出：常量 `DEFAULT_MAX_UPLOAD_BYTES`、`EXTENSION_TO_TYPE`；类型/异常/数据类 `BaseParser`、`CleanResult`、`CleanedDocument`、`CleaningStats`、`DocxParser`、`FileTooLargeError`、`FileType`、`MarkdownParser`、`ParseBinaryError`、`ParseEmptyError`、`ParseEncodingError`、`ParseEncryptedError`、`ParseError`、`ParseFailedError`、`ParseFormatMismatchError`、`ParseNoTextLayerError`、`ParsedDocument`、`ParsedParagraph`、`ParsedWarning`、`ParserRegistry`、`PdfParser`、`TextParser`、`UnsupportedFormatError`；函数 `clean_document`、`clean_paragraph`、`clean_text`、`detect_file_type`、`detect_repeated_page_lines`、`is_page_number_line`、`normalize_extension`、`parse`、`parse_bytes`、`parse_file`、`strip_page_noise`。

`backend/app/parsers/__init__.py` 在以上之外还导出 cleaning/versioning 的类型与函数（`CompareResult`、`DetectionReport`、`FileRecord`、`compare_records`、`detect_version_relations`、`extract_version_marker`、`normalize_file_name`、`sha256_bytes`、`sha256_stream`）。

---

## 3. 四种格式解析结果的实际数据结构

通用：`parse_bytes`/`parse_file` 返回 `ParsedDocument`，其中 `paragraphs` 均为 `list[ParsedParagraph]`，并经 `finalize_paragraphs` 分配 `para_index` 与 `char_offset_*`。

### 3.1 PDF（`backend/app/parsers/pdf_parser.py`）

- 公开：`PdfParser`（类属性 `parser_version = "pdf-pypdf-v1"`，方法 `parse_bytes(data: bytes, file_name: str) -> ParsedDocument`）；常量 `PDF_MAGIC = b"%PDF"`、`PARSER_VERSION = "pdf-pypdf-v1"`、`NO_TEXT_LAYER_THRESHOLD = 50`。
- 段落：`kind` 仅 `"text"` 或 `"heading"`；`page = page_no`（1 基：`page_index + 1`）；`section = heading.path`；标题有 `level`；**不产生** `code`/`table`/`list`/`quote` 段落，`line_start/line_end` 始终 `None`。
- 无任何段落级 `extra`（默认 `{}`）。
- 处理顺序：
  1. 魔数校验（否则 `ParseFormatMismatchError(code="FORMAT_MISMATCH")`）；
  2. `PdfReader(io.BytesIO(data))` 异常 → `ParseFailedError`；
  3. `reader.is_encrypted` → 尝试 `reader.decrypt("")`，失败或返回 falsy → `ParseEncryptedError("PDF 已加密...")`；
  4. 页数读取失败 → `ParseFailedError`；`page_count == 0` → `ParseFailedError("PDF 不包含任何页面")`；
  5. 逐页 `page.extract_text()`（页异常 → `ParseFailedError(f"第 {page_index + 1} 页文本提取失败：{exc}")`），按行；
  6. 全文件原始提取文本（重排后）`len(raw_text.strip()) < 50` → `ParseNoTextLayerError`；
  7. 空页警告：`ParsedWarning(code="EMPTY_PAGE", message=f"第 {n} 页无可提取文本", page=n)`；
  8. `strip_page_noise(pages_lines)` 过滤跨页重复首/末行（≥60%，至少 2 页）及页首页尾孤立页码行；
  9. 逐页 `_split_page_paragraphs`（按空页、句末标点、≥60 字符行转段、标题行切段；软换行中文直拼/英文补空格；跨页段落断在页边界）；
  10. 过滤噪声后某页有内容但无段落 → 警告 `EMPTY_PAGE_AFTER_NOISE_REMOVAL`（page=n）；
  11. 最终 `paragraphs` 为空 → `ParseNoTextLayerError("PDF 在过滤页眉页脚与页码后无可提取正文")`。
- `metadata`：`{"page_count": int, "parser_version": "pdf-pypdf-v1", "layout_risk": False, "noise_removal": {"repeated_lines": list[str], "header_footer_removed": int, "page_number_removed": int}, "pages_with_text": int}`；`status` 为 `"warning"`（有警告）或 `"ok"`。

### 3.2 DOCX（`backend/app/parsers/docx_parser.py`）

- 公开：`DocxParser`（`parser_version = "docx-v1"`，`parse_bytes(data, file_name)`）；常量 `DOCX_MAGIC = b"PK\x03\x04"`、`PARSER_VERSION = "docx-v1"`。
- 校验：非 ZIP 魔数 → `ParseFormatMismatchError`；ZIP 损坏 → `ParseFailedError`；ZIP 内无 `word/document.xml` → `ParseFormatMismatchError`；`Document(...)` 异常 → `ParseFailedError`；无任何段落/表格 → `ParseFailedError("DOCX 不包含可提取的正文段落或表格")`。注意 `registry._check_magic` 只校验 ZIP 魔数，故 "PK 头但不是 docx 的普通 zip" 在 `DocxParser` 中被判 `ParseFormatMismatchError`。
- 遍历 `doc.element.body.iterchildren()` 按文档顺序处理 `w:p`（`Paragraph`）与 `w:tbl`（`Table`）；**不读取**页眉页脚。
- 段落类型：
  - 标题：样式名匹配 `^(?:Heading|标题)\s*(\d+)$`（忽略大小写）→ `kind="heading"`，`level = min(n, 6)`（n≥1）；`"Title"` → level 1；空文本段落跳过；
  - 列表：样式名含 `"list"`（小写判断）或 `pPr.numPr` 存在 → `kind="list"`；
  - 引用：样式名含 `"quote"` 或"引用" → `kind="quote"`；
  - 其他：`kind="text"`；
  - 表格：`kind="table"`，文本由 `_table_to_markdown` 生成（首行为表头 + `| --- |` 分隔行），`table_index`（0 起，空表跳过但仍自增），`extra = {"table_index", "row_count", "col_count", "cell_map"}`；`cell_map` 每项 `{"row_index", "cell_index", "char_start", "char_end"}`（相对表格文本的字符偏移）。
- 所有段落 `page=None`、`section=heading.path`（`" > "` 连接的标题栈；标题段自身的 `section` 为其更新后的路径）；表格 `section` 为当前标题路径。
- `metadata`：`{"page_count": None, "parser_version": "docx-v1", "table_count": int, "paragraph_count": 非表格段落数, "page_number_available": False}`；`warnings=[]`，`status="ok"`。

### 3.3 Markdown（`backend/app/parsers/markdown_parser.py`）

- 公开：`MarkdownParser`（`parser_version = "md-v1"`，`__init__()` 创建 `MarkdownIt("commonmark", {"html": True, "linkify": False}).enable("table")`，`parse_bytes(data, file_name)`）；常量 `PARSER_VERSION = "md-v1"`。
- 解码：`utf-8-sig` 失败 → `ParseFailedError("Markdown 文件不是有效 UTF-8 编码：...")`；空/纯空白 → `ParseEmptyError("Markdown 文件为空")`；解析后无段落 → `ParseEmptyError("Markdown 文件在解析后不包含任何文本内容")`。
- 段落类型与 `extra`：
  - `heading`（h1–h6 → `level` 1–6）带 `section` 路径与源码行范围 `char_offset_start/end`；
  - `text`（段落 inline；inline 内保留 text、`code_inline`（反引号包裹）、软/硬换行保留为 `\n`、图片保留 alt、`html_inline` 丢弃、链接保留文本丢弃 URL）；
  - `code`（`fence`/`code_block`，文本为 `token.content.rstrip("\n")`，保留原文与缩进），`extra={"info": token.info.strip(), "fenced": bool}`；
  - `table`（`table_open`…匹配闭合，转 Markdown 表格文本）；
  - `list`（`bullet_list_open`/`ordered_list_open` 内每个 inline 一段，逐列表项产生一段）；
  - `quote`（`blockquote_open` 内每个 inline 一段）；
  - `html_block`：不产生段落，追加 `ParsedWarning(code="HTML_BLOCK_SKIPPED", message="已跳过原始 HTML 块（仅保留 Markdown 结构文本）")`；
  - 所有段落 `page=None`。
- `metadata`：`{"page_count": None, "parser_version": "md-v1", "line_count": int, "heading_count": int, "code_block_count": int, "table_count": int, "page_number_available": False}`；有警告时 `status="warning"`。

### 3.4 TXT（`backend/app/parsers/text_parser.py`）

- 公开：`TextParser`（`parser_version = "txt-v1"`，`parse_bytes(data, file_name)`）；常量 `PARSER_VERSION = "txt-v1"`。
- 校验/解码：
  - 空字节 → `ParseEmptyError("文本文件为空")`；
  - `_detect_binary(data)`：带 UTF-16 BOM 时不做字节级判定；否则 `b"\x00"` 出现在前 8192 字节即二进制；或前 4096 字节中 `<0x20` 且不在 `(9,10,12,13)` 的控制字节比例 >5% → `ParseBinaryError("文件内容疑似二进制数据，不是文本文件")`；
  - `_decode` 顺序：UTF-8 BOM → `utf-8-sig`；`ff fe`/`fe ff` → `utf-16`；再 `utf-8`、`gb18030`；任一解码结果前 512 字符中控制字符（`_BINARY_CONTROL_CHARS`：`0x00–0x1F` 除 `\t\n\r\x0c`，外加 `\x7f`）比例 >5% 则跳过该编码；全部失败 → `ParseEncodingError("文本文件无法可靠解码（已尝试 utf-8 / gb18030 / utf-16）：...")`；
  - 换行 `\r\n`/`\r` → `\n`；仅空白 → `ParseEmptyError("文本文件仅包含空白字符，没有可提取内容")`；
  - 解析后无段落 → `ParseEmptyError("文本文件解析后不包含任何内容")`。
- 分段：按空行（`line.strip() == ""`）切块；每块内按行识别标题（`第X章/节/篇` 或 `数字编号 + 空格 + 标题`，长度 ≤60、非句末标点结尾），标题栈维护 `section`；非标题行累积为 `kind="text"` 段落，段内保留原始换行；**不产生** `code`/`table`/`list`/`quote`。
- `line_start`/`line_end`：1 基，指向原文本行号；`para_index` 由 `finalize_paragraphs` 0 基连续；`page=None`。
- `metadata`：`{"page_count": None, "encoding": "utf-8" | "utf-8-sig" | "utf-16" | "gb18030", "parser_version": "txt-v1", "line_count": int, "page_number_available": False}`；`warnings` 当前恒为空列表。

---

## 4. 解析器版本字段与生成规则

| 解析器 | 类属性 / 常量 | `ParsedDocument.metadata["parser_version"]` | 规则 |
| --- | --- | --- | --- |
| PDF | `PdfParser.parser_version = PARSER_VERSION = "pdf-pypdf-v1"` | 同左 | 固定字符串常量（04 §2.3.1） |
| DOCX | `DocxParser.parser_version = PARSER_VERSION = "docx-v1"` | 同左 | 固定字符串常量 |
| Markdown | `MarkdownParser.parser_version = PARSER_VERSION = "md-v1"` | 同左 | 固定字符串常量 |
| TXT | `TextParser.parser_version = PARSER_VERSION = "txt-v1"` | 同左 | 固定字符串常量 |
| 分块器 | `CHUNKER_VERSION = "chunker-v1"`（仅常量，未写入 Chunk） | — | `Chunk` 无 `chunker_version` 字段 |

`ParsedDocument.parser_version` 是属性（读 metadata），自动返回上面字符串。没有基于时间/版本号的动态生成。

---

## 5. 页码、章节、段落序号、表格、代码块、TXT 行号的实际表示

| 项 | 表示 |
| --- | --- |
| PDF 页码 | `ParsedParagraph.page` 为 `int`，1 基（`page_index + 1`），别名属性 `page_start` |
| 非 PDF 页码 | `None`（DOCX/MD/TXT 全部 `None`；`metadata["page_count"] = None` 且 `page_number_available=False`） |
| 章节 | `ParsedParagraph.section: str \| None`，标题栈以 `" > "` 连接；标题段落自身 `section` 为更新后的完整路径；PDF 用 `_HeadingContext` 栈，DOCX 用 `_HeadingStack`（dict 按 level 排序），MD 用 `_HeadingStack`，TXT 用 `_HeadingStack` |
| 段落序号 | `para_index: int`，0 基连续（`finalize_paragraphs` 遍历 `paragraphs` 按索引重建，清洗后也重建） |
| 表格（DOCX） | 段落 `kind="table"`、`text` 为 Markdown 表格；`table_index`；`extra` 含 `table_index`、`row_count`、`col_count`、`cell_map[{row_index,cell_index,char_start,char_end}]`；`row_index`/`cell_index` 字段本身未填（保留 `None`） |
| 表格（MD） | 段落 `kind="table"`、`text` 为 Markdown 表格（无 `extra` 单元格映射） |
| 代码块 | MD `kind="code"`、`text` 不含围栏标记（fence 内容），`extra={"info","fenced"}`；PDF/DOCX/TXT 无代码块类型 |
| TXT 行号 | `line_start`/`line_end` 为 1 基原始文本行号（含空行计数）；PDF/DOCX/MD 未填行号（`None`） |
| 清洗后再分配 | `clean_document` 输出文档调用 `finalize_paragraphs` 重新分配 `para_index` 和 `char_offset_*`（清洗后文档坐标系） |

---

## 6. 公开异常体系

全部位于 `backend/app/parsers/base.py`（`backend/app/parsers/__init__.py` 与 `registry.py` 亦导出）。继承：`ParseError(Exception)` ← 各子类。

```python
class ParseError(Exception):
    code: str = "PARSE_FAILED"
    http_status: int = 422
    def __init__(self, message: str, *, code: str | None = None, page: int | None = None) -> None
    def to_dict(self) -> dict[str, Any]   # {"code": ..., "message": ...}；page 非 None 时含 "page"
```

| 异常类 | `code` | `http_status` | 触发条件（实际代码） |
| --- | --- | --- | --- |
| `ParseError` | `PARSE_FAILED` | 422 | 基类；构造时可传 `code` 覆盖 |
| `UnsupportedFormatError` | `UNSUPPORTED_FORMAT` | 415 | `detect_file_type`：扩展名不在 `EXTENSION_TO_TYPE`（含无扩展名）；`ParserRegistry.get` 未注册；`_select_parser` 未知类型 |
| `FileTooLargeError` | `FILE_TOO_LARGE` | 413 | `parse_bytes`/`parse_file`：`len(data) > max_bytes` / `size > max_bytes`（默认 50 MB） |
| `ParseEncryptedError` | `PARSE_ENCRYPTED` | 422（继承） | PDF `reader.is_encrypted` 且 `decrypt("")` 抛异常或返回 falsy |
| `ParseNoTextLayerError` | `PARSE_NO_TEXT_LAYER` | 422 | PDF 提取文本 `len(raw_text.strip()) < 50`；或过滤噪声后无任何段落 |
| `ParseEncodingError` | `PARSE_ENCODING_ERROR` | 422 | TXT：`_decode` 全部候选编码失败（含控制字符比例校验） |
| `ParseBinaryError` | `BINARY_CONTENT` | 422 | TXT：`_detect_binary(data)` 为真（无 BOM 且含 NUL 或控制字节比例 >5%） |
| `ParseEmptyError` | `EMPTY_FILE` | 422 | `parse_bytes`：`len(data)==0`；`parse_file`：`size==0`；MD/TXT 空或纯空白；`ParserRegistry.parse_bytes` 空 |
| `ParseFormatMismatchError` | `FORMAT_MISMATCH` | 422 | `_check_magic`（PDF 缺 `%PDF` / DOCX 非 ZIP）；`PdfParser` 魔数；`DocxParser` 非 ZIP 或无 `word/document.xml` |
| `ParseFailedError` | `PARSE_FAILED` | 422 | 文件不存在/非普通文件；PDF 损坏、页数 0、页提取异常；DOCX ZIP 损坏或 `Document()` 异常或无内容；MD 非 UTF-8、解析异常；`parse_bytes(None)` |

说明：`ParseEmptyError` 的文档字符串写"空文件或清洗后无任何内容"，但当前 `cleaner.clean_text` 不清洗空结果抛异常（返回空 `CleanResult`），`chunk_document` 空输入返回空 `ChunkResult`；清洗后空文本在 `clean_document` 中被丢弃而非抛错。

---

## 7. `backend/app/parsers/cleaner.py` 公开接口与偏移约定

### 7.1 常量与数据类

```python
DEFAULT_HEADER_MIN_PAGE_SHARE = 0.6
DEFAULT_HEADER_MAX_LINE_LEN = 100
```

```python
@dataclass
class CleaningStats:
    original_chars: int = 0
    cleaned_chars: int = 0
    unicode_normalized: int = 0
    control_chars_removed: int = 0
    whitespace_collapsed: int = 0
    newline_runs_collapsed: int = 0
    url_emails_removed: int = 0
    header_footer_lines_removed: int = 0
    page_number_lines_removed: int = 0
    paragraphs_removed: int = 0
    def to_dict(self) -> dict[str, int]
```

```python
@dataclass
class CleanResult:
    text: str
    original_text: str
    offset_map: list[int] = field(default_factory=list)
    stats: CleaningStats = field(default_factory=CleaningStats)
    def map_start(self, offset: int) -> int | None
    def map_span(self, start: int, end: int) -> tuple[int, int] | None

@dataclass
class CleanedDocument:
    document: ParsedDocument
    stats: CleaningStats
    paragraph_results: list[CleanResult] = field(default_factory=list)
```

### 7.2 公开函数完整签名

```python
def clean_text(text: str, *, code: bool = False, remove_urls: bool = False,
               preserve_paragraphs: bool = True) -> CleanResult
def clean_paragraph(paragraph: ParsedParagraph, *, remove_urls: bool = False) -> CleanResult
def clean_document(document: ParsedDocument, *, remove_urls: bool = False,
                   remove_repeated_noise: bool = True,
                   remove_page_numbers: bool = True) -> CleanedDocument
def is_page_number_line(line: str) -> bool
def detect_repeated_page_lines(pages_lines: list[list[str]], *,
                               min_page_share: float = 0.6,
                               max_line_len: int = 100) -> set[str]
def strip_page_noise(pages_lines: list[list[str]], *,
                     min_page_share: float = 0.6,
                     max_line_len: int = 100) -> tuple[list[list[str]], dict[str, Any]]
```

### 7.3 各函数行为

- `clean_text`：
  - 变换顺序：换行规范化（`\r\n`/`\r` → `\n`）→ NFC（带组合字符簇）→ 去控制字符（`0x00–0x1F` 除 `\t`、`\n`，外加 `\x7f`）并 `\u3000→" "` → 水平空白折叠 `_collapse_spaces(code=...)` → 若非 `code`：换行折叠 `_collapse_newline_runs(preserve_paragraphs=...)`，并在 `remove_urls=True` 时删除 URL/邮箱（`_URL_RE`、`_EMAIL_RE`）→ 若非 `code` 去首部空白、始终去尾部空白。
  - `_collapse_spaces`：非代码模式去掉每行行首缩进、行尾空白、行内 ≥2 空格/制表符折叠为 1 个空格（单个空格也折叠为 `" "` 且 `collapsed` 只在 ≥2 时计数；行首缩进也计 `collapsed += 1`）；`code=True` 保留缩进与内部空白，只去行尾空白。
  - `_collapse_newline_runs`：`preserve_paragraphs=True` 时连续换行保留 2 个（`\n\n`），否则保留 1 个；`collapsed` 按 run 计数。
  - 空文本返回 `CleanResult(text="", original_text=text, offset_map=[], stats=CleaningStats(original_chars=len(text)))`。
  - 注意：`clean_text` 默认 `preserve_paragraphs=True`；但 `clean_paragraph` 对非 code 传入 `preserve_paragraphs=False`。
- `clean_paragraph`：`code` → `clean_text(text, code=True, preserve_paragraphs=True)`；其他 → `clean_text(text, code=False, remove_urls=remove_urls, preserve_paragraphs=False)`。
- `clean_document`：
  - 不修改入参（先 `replace(p, extra=dict(p.extra))` 复制列表）；
  - 仅处理有 `page`（非 None）的段落集合，且页数（不同 page 数）>1 时，按页统计首/末非空行，重复检测 `detect_repeated_page_lines`（阈值：`max(2, ceil(min_page_share * page_count))`，即 4 页需 ≥3 页出现、2 页需 ≥2 页）；命中行从段落文本中按行删除（`header_footer_lines_removed` 计数）；`remove_page_numbers=True` 时每页首/末非空段落若为孤立页码行（纯数字 1–4 位）则整段清空并计数（要求该页非空段落数 > 1）；
  - 对每个段落调用 `clean_paragraph`；结果计入总 `CleaningStats`（`original_chars`/`cleaned_chars` 为各段原/清后字符之和；清洗后为空的段落被丢弃并 `paragraphs_removed += 1`）；
  - `paragraph_results` 与噪声过滤后的输入段落**一一对应**（包括被丢弃为空段的那些结果），顺序一致——注意不是与清洗后 `cleaned_paragraphs` 一一对应；
  - 输出新 `ParsedDocument`：`metadata=dict(document.metadata)` 并加 `metadata["cleaning"] = total.to_dict()`；`paragraphs` 重新 `finalize_paragraphs`（`para_index` 连续 0 基、`char_offset` 为清洗后文档坐标）；保留 `warnings`/`status`/`file_type`/`file_name`。
  - 即使 `remove_repeated_noise=False, remove_page_numbers=False` 仍会执行 `clean_paragraph` 等清洗。
- `is_page_number_line(line)`：`line.strip().isdigit()` 且长度 1–4。
- `detect_repeated_page_lines`：`page_count < 2` → 空集；每页取非空行首/尾（2 条候选），`len(key) <= max_line_len`，计数 ≥ 阈值（`max(2, ceil(min_page_share * page_count))`）为重复；返回规范化（`" ".join(line.split())`）后的行集合。
- `strip_page_noise`：返回 `(过滤后 pages_lines, info)`；`info = {"repeated_lines": sorted(set), "header_footer_removed": int, "page_number_removed": int}`；重复行整行移除；孤立页码行仅当该页非空行数 > 1 且位于首/尾时移除。

### 7.4 `offset_map` 方向、坐标系、区间约定

- **方向**：`offset_map[i]` = 清洗后文本 `text` 第 `i` 个字符在**原输入字符串** `original_text` 中的起始字符下标（`int`）。`len(offset_map) == len(text)`。
- **坐标系**：`original_text` 就是传入 `clean_text` / `clean_paragraph` 的那一段字符串（**段级**，不是整篇文档）。NFC/删除/折叠时每个输出字符记录其所属原字符下标（NFC 簇映射到簇首原下标；被删除的字符不出现；折叠保留首个原下标）。
- **区间约定**：半开区间 `[start, end)`；`map_start(offset)`：`offset == len(text)` 时返回 `len(original_text)`（若 `text` 非空），`text` 为空时返回 `None`（代码：`return len(self.original_text) if self.text else None`）；越界/负 → `None`。`map_span(start, end)`：要求 `0 <= start <= end <= len(text)`（否则 `None`）；`start == end` 返回 `(map_start(start), map_start(start))`（基址可能为 `None`）；否则返回 `(offset_map[start], offset_map[end-1] + 1)`。
- **清洗整篇后的坐标系**：`CleanedDocument.document` 内段落的 `char_offset_start/end` 是清洗后文档坐标（`finalize_paragraphs` 以 `"\n\n"` 拼接重算）；若需映射回清洗前全文，需要结合各段 `paragraph_results[i]` 的 `map_span` 与该段清洗前的 `char_offset`（且需自行处理被噪声删除/被清空段落的位置）。
- **方向不可反查**：没有"原文偏移 → 清洗后偏移"的反向映射函数。

---

## 8. `backend/app/rag/chunking/chunker.py` 公开接口

### 8.1 常量（第 27–44 行）

```python
DEFAULT_PARENT_CHUNK_SIZE = 1600
DEFAULT_PARENT_CHUNK_OVERLAP = 0
DEFAULT_CHUNK_SIZE = 400
DEFAULT_CHUNK_OVERLAP = 80
DEFAULT_MIN_CHUNK_SIZE = 80
DEFAULT_MAX_CHUNK_SIZE = 600
CHUNKER_VERSION = "chunker-v1"
SENTENCE_BOUNDARIES = frozenset("。！？；\n.!?;")
TRAILING_CHARS = frozenset("”’」』）)]}\"'")
ChunkType = Literal["parent", "child"]
ATOMIC_KINDS = ("code", "table")
```

### 8.2 `ChunkConfig`（frozen dataclass，第 47–71 行）

字段：`parent_chunk_size=1600`、`parent_chunk_overlap=0`、`chunk_size=400`、`chunk_overlap=80`、`min_chunk_size=80`、`max_chunk_size=600`。`validate()` 规则：
- `parent_chunk_size <= 0` → ValueError
- `chunk_size <= 0` → ValueError
- `chunk_overlap < 0 or chunk_overlap >= chunk_size` → ValueError
- `min_chunk_size < 0` → ValueError
- `max_chunk_size < chunk_size` → ValueError
- `parent_chunk_overlap != 0` → ValueError("当前设计 parent_chunk_overlap 必须为 0")

### 8.3 `Chunk`（dataclass，第 74–116 行）

字段：`chunk_id: str`、`chunk_type: ChunkType`、`chunk_index: int`、`content: str`、`char_count: int`、`parent_id: str | None = None`、`page_start: int | None = None`、`page_end: int | None = None`、`para_start: int | None = None`、`para_end: int | None = None`、`section_path: str | None = None`、`content_hash: str = ""`、`char_offset_start: int | None = None`、`char_offset_end: int | None = None`、`relative_char_offset_start: int | None = None`、`relative_char_offset_end: int | None = None`、`chunk_kind: str = "text"`。`to_dict()` 返回同名字典（全部字段）。

### 8.4 `ChunkResult`（第 119–128 行）

`parents: list[Chunk]`、`children: list[Chunk]`；方法 `child_of(parent_id: str) -> list[Chunk]`（线性过滤 `children`）。

### 8.5 函数

```python
def make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str
    # 校验：version_id 非空；chunk_index >= 0；chunk_type in ("parent","child")
    # 返回 f"{version_id}_{chunk_index:05d}_{chunk_type}"（完整 version_id，不截断）
def make_vector_id(chunk_id: str) -> str  # 原样返回
def content_hash(content: str) -> str     # hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
def chunk_document(document: ParsedDocument, *, version_id: str,
                   config: ChunkConfig | None = None) -> ChunkResult
    # version_id 为空 → ValueError；document.paragraphs 为空 → ChunkResult()
```

私有辅助（未导出）：`_split_sentences`、`_split_long_paragraph`、`_new_parent`、`_build_parents`、`_choose_break`、`_split_children`、`_ParentGroup`。

### 8.6 父子关系与索引

- 父块：`parent_id=None`、`chunk_type="parent"`、`chunk_kind` = 单段落时为该段 `kind`（如 `"heading"`, `"text"`）否则 `"text"`。
- 子块：`parent_id` 指向所属父块 `chunk_id`、`chunk_type="child"`、`chunk_kind` = 单段落父块（原子代码/表格）时为 `code`/`table`；普通父块中多段落时 `"text"`，单段落时为该段 `kind`。
- `chunk_index`：**全局递增**（父块先分配 `global_index`，再为其所有子块依次分配 `global_index++`），跨父块连续、全版本内唯一（与 DB `UNIQUE(version_id, chunk_index)` 兼容）；0 基。
- 子块不跨父块（切分只在父块 `content` 内）。
- 同一 `version_id` + 相同输入/配置 → 相同 `chunk_id` 序列（确定性，无时间戳/随机数/模型名）。

### 8.7 来源字段与偏移定义

- 父块：`page_start = min(段落 page)`（忽略 None；全 None 则 None）、`page_end = max(段落 page)`；`para_start = min(段落 para_index)`、`para_end = max(段落 para_index)`；`section_path = 段组首个段落 section`；`content_hash = content_hash(parent.content)`。
  - 父块文本/绝对偏移（2026-12-20 兼容性修复后）：当 `chunk_document` 收到清洗后文档、所有段落 `char_offset_start/end` 完整，且每段都满足 `document.text[char_offset_start:char_offset_end] == paragraph.text` 时，父块 `content = document.text[first.char_offset_start:last.char_offset_end]`（**保留段落间被跳过的空段落/空隙**，因此 `document.text[char_offset_start:char_offset_end] == parent.content` 与 `parent.char_count == len(parent.content)` 恒成立），`char_offset_start = first.char_offset_start`、`char_offset_end = last.char_offset_end`，`relative_char_offset_*` 为 `None`；`paragraph_spans` 为各段相对首段的 `(p.char_offset_start - first_start, p.char_offset_end - first_start, p)`。
  - 回退路径（偏移不完整或与 `document.text` 不一致，例如手工构造未调用 `finalize_paragraphs` 的段）：父块 `content = "\n\n".join(p.text)`，`paragraph_spans` 按拼接偏移计算，`char_offset_start = first.char_offset_start`（可能为 None），`char_offset_end = last.char_offset_end`（仅当偏移完整，否则 None）；此路径下子块 `char_offset_start/end` 为 `None`（不伪造绝对偏移）。
- 子块：`page_start/page_end`、`para_start/para_end` 由 `group.paragraph_spans` 与子块父内相对区间 `[rel_start, rel_end)` 的交叠计算：`span_end <= rel_start or span_start >= rel_end` 视为不交叠；取交叠段落的 `page`/`para_index` 的最小/最大值（无则 `None`）。
- `char_offset_start/end`（子块全文绝对偏移，清洗后文档坐标，半开区间，满足 `document.text[char_offset_start:char_offset_end] == child.content`）：
  - 普通子块：`group.absolute_start + rel_start`、`group.absolute_start + rel_end`；
  - 原子父块（单个代码/表格段落）：`relative_char_offset_start = 0`、`relative_char_offset_end = len(text)`；绝对偏移同公式 `group.absolute_start + rel_*`；内容与偏移区间完全一致；
  - 若父块走回退路径（`offsets_complete=False`），子块绝对偏移为 `None`（仍保留 `parent_id` 与相对偏移）。
- `relative_char_offset_start/end`（子块在父块 `content` 内的相对偏移，半开区间，满足 `parent.content[rel_start:rel_end] == child.content`）：普通切片 `start` 到 `end`（不做前导空白修剪，保留块首空白字符，保证偏移与内容一致）；原子父块如上述。
- `content_hash = content_hash(piece)`（子块内容 sha256 前 16 位）。
- `section_path` 与父块相同（`group.section`）；子块不记录 `parent` 的 chunk_kind 之外的额外类型信息。

### 8.8 切分算法实际行为

1. `_build_parents`：先按相邻段落 `section` 变化分组（相邻同 section 为一组；首段若 `section is None` 也自成组；空段落/纯空白段落跳过）；组内逐段处理：
   - 先 `_split_long_paragraph(paragraph, max_size=parent_chunk_size)`：非原子段落若 `len(text) > 1600` 则按句子边界（`_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？；.!?;\n])")`，并合并紧跟在边界的收尾引号/括号与连续边界）切分，每片 ≤1600，单句 >1600 时按字符硬切 1600；产生的新 `ParsedParagraph` 保留 `para_index`/`page`/`section`/`kind`/`level`/`line_*`/`extra` 以及 `table_index`/`row_index`/`cell_index`，并按其片段在原段落文本中的位置把 `char_offset_start/end` 平移为完整文档坐标（`原段落 char_offset_start + 片段在段内偏移`），因此拆分后的父块绝对偏移仍与 `document.text` 一致；
   - 原子段落（`kind in ("code","table")`）：若当前累积父块非空先提交，然后自身单独成父块（可超 1600），再继续；
   - 普通段落：若当前空则起新组；否则 `current_len + 2 + len(item.text) <= parent_chunk_size` 则追加（`+2` 为 `"\n\n"`），否则提交当前并起新组。
   - 结果：普通父块长度 ≤1600 字符（`content` 含 `\n\n` 连接符；`char_count = len(content)`）；原子父块可超 1600/600。
2. `_split_children`：
   - 单元段原子父块：直接返回 1 个子块（不切断，无论多长）。
   - 普通父块：`start=0`；循环：
     - `_choose_break(text, start, chunk_size=400, max_size=600, min_size=80)`：`ideal_end = min(start+400, len)`；若 `ideal_end >= len` 返回 `len`；否则在 `[min(start + max(1, min(80, 400)), ideal_end]`（即 `[start+80, start+400]`）内**从右向左**找 `text[pos-1] in SENTENCE_BOUNDARIES`，找到即返回该 `pos`；否则在 `(start+400, min(start+600, len)]` 从左向右找第一个边界并返回；都没有则返回 `ideal_end`（硬切 400）。
     - 若 `end <= start`（理论上不发生）用 `min(start+400, len)`。
     - 若 `piece.strip()` 为空则跳过，否则生成子块（相对偏移为切片 `start` 到 `end` 的半开区间，不做前导空白修剪，保证 `parent.content[start:end] == piece`）；
     - `end >= len` 结束；否则 `next_start = end - chunk_overlap`（默认 80），若 `next_start <= start` 则 `next_start = end`；`start = next_start`。
   - **尾块合并**：若 `children` 多于 1 个且最后一个 `char_count < 80`：取 `prev.relative_char_offset_start or 0` 与 `last.relative_char_offset_end or ...` 重新切出 `merged_text = text[prev_start:merged_end]`，仅当 `len(merged_text) <= 600` 时并入前一块（更新 content/char_count/content_hash/relative_char_offset_end 并 `pop`）；否则保留不足 80 字符的尾块（**不为**满足最小值而放弃最大 600 硬上限）。

### 8.9 超长代码块、超长表格、不足 80 字符文本的实际处理

- **超长代码块/表格**（`kind in ("code","table")`，不限格式来源）：
  - 父块：作为单独父块，完整保留，不拆分，**允许 >1600 字符**（实际父块长度 = 该段 `len(text)`）。
  - 子块：该原子父块只生成 **1 个子块**，内容即整段（`char_count = len(parent.content)`），**不切断**；即使 >600 字符子块硬上限也不切；`relative_char_offset_start = 0`、`relative_char_offset_end = len(text)`。
  - 注意：子块 `char_count` 记 `len(text)` 而非 `rel_end - rel_start`。
- **普通超长段落**（>1600，非 code/table）：按句子边界切成 ≤1600 的多片，再每片作为普通段落参与父块累积（每片可能单独成为父块或与后续片段组合到 ≤1600）。
- **不足 80 字符文本**：
  - 作为尾块时：若合并进前一块后 `merged_text ≤ 600` 字符则并入前块；若合并会超过 600 字符，则不合并，保留该短尾块（不丢内容、不违反硬上限）。
  - 作为唯一子块（`children` 数 ≤1）或父块内容即很短：正常保留为 1 个子块（例如整父块 <80 时）。
  - 单个短段落：作为普通段落累积进父块，不会单独被丢弃；父块内若所有子块都 <80 只有尾块合并逻辑适用。
  - **无空块**：`piece.strip()` 为空直接跳过；空输入 `ParsedDocument` 返回空 `ChunkResult()`；纯空白段落不参与父块；`chunk_document` 对 `_choose_break` 返回 `<= start` 有兜底 `min(start+chunk_size, length)`。
  - 注意：父块内若存在短原子块（<80 的 code/table）同样不切、不合并。

---

## 9. `backend/app/parsers/versioning.py` 公开接口

### 9.1 常量

```python
DEFAULT_HASH_CHUNK_SIZE = 8 * 1024
DEFAULT_TEXT_VERSION_THRESHOLD = 0.75
DEFAULT_TEXT_SIMILAR_THRESHOLD = 0.55
DEFAULT_NAME_SIMILARITY_THRESHOLD = 0.80
RelationType = Literal["exact_duplicate", "version_candidate", "similar_not_version", "unrelated"]
```

### 9.2 函数（完整签名）

```python
def sha256_stream(path: str | Path, *, chunk_size: int = DEFAULT_HASH_CHUNK_SIZE) -> str
    # chunk_size <= 0 → ValueError；分块读取计算 SHA-256 十六进制
def sha256_bytes(data: bytes) -> str
def normalize_file_name(file_name: str) -> str
def extract_version_marker(file_name: str) -> str | None
def compare_records(left: FileRecord, right: FileRecord, *,
                    text_version_threshold: float = 0.75,
                    text_similarity_threshold: float = 0.55,
                    name_similarity_threshold: float = 0.80) -> CompareResult
def detect_version_relations(records: list[FileRecord]) -> DetectionReport
```

`normalize_file_name`：NFKC → `Path(name).stem` → 循环剥离末尾/独立的版本标记与副本标记（`_VERSION_MARKERS` + `_COPY_PATTERNS`，见源码 41–54 行：`vN`/`ver N`/`第N版`/`修订|更新|增补|扩充|补充`/`rev|revision|edition|ed|update|final|new`/`(N)`/8 位日期/末尾 1–2 位数字/`copy`/`final|最终版|定稿`）→ 去学期前缀（`\d{4}[-—_]?\d{4}[-—_]?[12]`、`\d{4}[-—_][12]`、`[上下]学期?`、`第[一二]学期`）→ 去空白与标点 → 小写。

`extract_version_marker`：在 `Path(name).stem` 上按 `_VERSION_MARKERS` 顺序搜索，返回第一个匹配的 `strip(" _-")` 文本，无则 `None`。

### 9.3 数据类

```python
@dataclass
class FileRecord:
    file_name: str
    sha256: str = ""
    text: str = ""
    document_key: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)

@dataclass
class CompareResult:
    left_name: str
    right_name: str
    relation: RelationType = "unrelated"
    sha256_equal: bool = False
    name_similarity: float = 0.0
    normalized_name_equal: bool = False
    version_marker_left: str | None = None
    version_marker_right: str | None = None
    sequence_similarity: float = 0.0
    rapidfuzz_ratio: float = 0.0
    rapidfuzz_token_set_ratio: float = 0.0
    text_similarity: float = 0.0
    reasons: list[str] = field(default_factory=list)
    requires_confirmation: bool = False
    is_auto_merge: bool = False
    def to_dict(self) -> dict[str, object]

@dataclass
class DetectionReport:
    exact_duplicates: list[list[str]] = field(default_factory=list)
    version_candidates: list[CompareResult] = field(default_factory=list)
    similar_not_version: list[CompareResult] = field(default_factory=list)
    counted_pairs: int = 0
    def to_dict(self) -> dict[str, object]
```

### 9.4 评分字段、阈值含义

- 评分字段：
  - `name_similarity = fuzz.ratio(left_name, right_name) / 100.0`（原始文件名，含扩展名）；
  - `sequence_similarity = difflib.SequenceMatcher(None, left_text, right_text, autojunk=False).ratio()`（文本先做 NFKC + 空白折叠 `_normalize_text_for_similarity`）；
  - `rapidfuzz_ratio = fuzz.ratio(left_text, right_text) / 100.0`；
  - `rapidfuzz_token_set_ratio = fuzz.token_set_ratio(left_text, right_text) / 100.0`；
  - `text_similarity = 0.5 * sequence_similarity + 0.3 * rapidfuzz_ratio + 0.2 * rapidfuzz_token_set_ratio`（仅当双方文本均非空；否则 0）。
- 阈值：
  - `text_version_threshold = 0.75`：较高文本相似度阈值（用于与"规范化名相同/版本标记不同"共同判 `version_candidate`）；
  - `text_similarity_threshold = 0.55`：较低文本相似度阈值（结合名称相似与实际版本线索判候选；无版本线索则 `similar_not_version`）；
  - `name_similarity_threshold = 0.80`：名称相似度阈值。
- 判定顺序（实际代码 199–284 行）：
  1. 双方均无 sha256 且无文本 → `unrelated`，`reasons=["缺少 sha256 与文本内容，无法判断关系"]`；
  2. 双方 sha256 非空且相等 → `exact_duplicate`，`sha256_equal=True`，`reasons=["SHA-256 完全相同"]`；
  3. 计算规范化名称相等（`normalized_name_equal`）、版本标记（`extract_version_marker`）、名称/文本相似度；
  4. `markers_differ = 双方 marker 非 None 且不等`；`has_version_hint = 任一 marker 非 None 或 markers_differ`；`name_is_close = normalized_name_equal or name_similarity >= 0.80`；
  5. 若 `text_similarity >= 0.75` 且（`markers_differ` 或 `normalized_name_equal`）→ `version_candidate`，`requires_confirmation=True`；
  6. 否则若 `text_similarity >= 0.55` 且 `name_is_close` 且 `has_version_hint` 且 `not normalized_name_equal` → `version_candidate`，`requires_confirmation=True`；
  7. 否则若 `text_similarity >= 0.55` → `similar_not_version`，`requires_confirmation=False`；
  8. 否则 `unrelated`。
  - 同名不同内容且文本相似度不达标 → `unrelated`（不是精确重复）。
- 确认机制：`version_candidate` 一律 `requires_confirmation=True`；`is_auto_merge` 在 `to_dict()` 中被强制写为 `False`（`"is_auto_merge": False`），构造默认亦为 False；模块不写数据库、不合并、不删除旧版本。
- `detect_version_relations`：先按 sha256 分组 `exact_duplicates`（仅 sha 非空且组长度 >1）；再按输入顺序两两组合（`i<j`）调用 `compare_records`，`counted_pairs += 1`；`exact_duplicate` 跳过；`version_candidate` 用 `tuple(sorted((left.file_name, right.file_name)))` 去重后加入；`similar_not_version` 全部加入（未去重）。
- `FileRecord.document_key`、`metadata` 当前未被任何比较逻辑使用（保留字段）。

---

## 10. 与队长候选接口的逐字段差异表

| 项 | 队长候选 | 实际实现（源码事实） | 差异/影响 |
| --- | --- | --- | --- |
| 入口函数 | `parse(self, source_path: Path, *, ext: str) -> ParsedDocument`（通过 `app.parsers.registry.get_parser()` 获取适配器） | 模块级 `parse_file(path: str \| Path, *, max_bytes=..., encoding=None) -> ParsedDocument`、`parse(path, **kwargs)`；无 `ext` 参数，格式由文件名扩展名识别；无 `get_parser()` 函数/适配器类 | 需适配层：提供 `get_parser()`（返回带 `parse(source_path, *, ext)` 的适配器对象），或在队长侧用 `parse_file` 包装 |
| `ParsedDocument.paragraphs` | `list[...]` | `list[ParsedParagraph]` | 一致 |
| `ParsedDocument.page_count` | 字段 | 只读 property（来自 `metadata["page_count"]`，仅 `int` 返回） | 可读；不可直接作为 dataclass 字段写入（如需构造需写 metadata） |
| `ParsedDocument.parser_version` | 字段 | 只读 property（来自 `metadata["parser_version"]`） | 同上 |
| `ParsedDocument.char_count` | 字段 | **不存在** | 需适配：`len(document.text)` 或清洗后 `len`；如需字段建议队长确认后再加 |
| `ParsedDocument.warnings` | 字段 | `list[ParsedWarning]`（`code`/`message`/`page` 对象，非字符串） | 类型差异；适配层可按需转 `to_dict` 或 `f"{code}: {message}"`；需队长确认期望类型 |
| `ParsedDocument` 其他字段 | 无 | 另有 `file_type`、`file_name`、`metadata`、`status` | 额外信息，超集 |
| `ParsedParagraph.text` | 字段 | `text: str` | 一致 |
| `ParsedParagraph.page_no` | 字段 | **不存在**；实际为 `page: int \| None`（另有 property `page_start`） | 需适配：`page_no = paragraph.page` |
| `ParsedParagraph.section_path` | 字段 | **不存在**；实际为 `section: str \| None` | 需适配：`section_path = paragraph.section` |
| `ParsedParagraph.para_index` | 字段，0 基连续递增 | `para_index: int`，`finalize_paragraphs` 0 基连续（清洗后重建） | 一致 |
| `ParsedParagraph.is_atomic` | 字段 | **不存在**；可由 `kind in ("code","table")`（与 `ATOMIC_KINDS` 一致）推导 | 需适配：计算属性；注意 PDF/DOCX 普通段落/表格/代码块的实际 `kind` 分布（DOCX 表格为 `"table"`，MD 代码块为 `"code"`，PDF 无 code/table） |
| `ParsedParagraph` 其他字段 | 无 | `kind`、`level`、`line_start/line_end`、`char_offset_start/end`、`table_index`、`row_index`、`cell_index`、`extra` | 额外来源定位信息 |
| PDF 页码 | 1 基 | `page` 1 基（`page_index + 1`） | 一致 |
| 非 PDF 页码 | `None` | `None`（`metadata["page_count"]=None`、`page_number_available=False`） | 一致 |
| 解析器选择 | 通过 `get_parser()` | `detect_file_type(file_name)` / `ParserRegistry.default().parser_for(file_name)` | 适配层实现 `get_parser()` |

---

## 11. 最小适配方案（可不改原实现）

原则：保留全部现有解析器、清洗、分块、版本识别代码不动；只在**队长服务层适配**（或经授权后新增一个薄适配模块）完成字段映射。

1. **`get_parser()` 适配**（新代码，放队长侧或允许后新增 `app/parsers/adapter.py`）：
   ```python
   from pathlib import Path
   from app.parsers.registry import parse_file

   class _ParserAdapter:
       def parse(self, source_path: Path, *, ext: str) -> ParsedDocument:
           # 现有入口按文件名扩展名识别；若无扩展名，可复制临时文件或调用 detect_file_type(ext)
           document = parse_file(source_path)
           return _to_candidate(document)

   def get_parser() -> _ParserAdapter:
       return _ParserAdapter()
   ```
   - 若 `source_path` 无扩展名而 `ext` 为 `.pdf` 等，现有 `parse_file` 会抛 `UnsupportedFormatError`；最小方案是调用方先 `detect_file_type(f"{source_path.name}{ext}")` 并把数据走 `parse_bytes(data, f"file{ext}")`（或由适配层在内存中传 `file_name=f"file{ext}"`），**不需要改 `parse_file`**。
2. **字段映射**（不改 dataclass）：
   - `page_no` ← `paragraph.page`；`section_path` ← `paragraph.section`；`is_atomic` ← `paragraph.kind in ("code", "table")`；`char_count` ← `len(document.text)`（或清洗后文档文本长度）；`warnings` 若队长要字符串，则 `f"{w.code}: {w.message}"`，否则直接 `document.warnings`（对象）。
   - 建议队长基于实际字段名更新候选契约（`page`/`section`/`kind`/`is_atomic` 推导），或由适配层统一转成候选名称；两者都无需改解析器。
3. **保留** `parse_file`/`parse_bytes`/`parse` 原签名不变；`preserve_paragraphs=True` 默认；不碰 `clean_document` 的 `paragraph_results` 语义。
4. **块 ID 截断碰撞（已修复）**：原 `make_chunk_id` 用 `version_id[:8]` 作前缀，8 位仅 32 bit，不同 `version_id` 前 8 位相同即冲突。按阶段六最终接口兼容性修复要求，已改为完整 `version_id`：`f"{version_id}_{chunk_index:05d}_{chunk_type}"`，并新增前 8 位相同的两个版本 ID 的碰撞回归测试（`test_chunker.py::TestChunkId.test_versions_with_same_prefix_do_not_collide` 与 `TestChunking.test_same_prefix_versions_produce_distinct_graph`）；`parent_id` 引用完整父块 ID。
5. **版本识别接入**：`compare_records`/`detect_version_relations` 为纯函数，队长服务层可在拿到 `FileRecord(file_name, sha256=sha256_stream(path), text=...)` 后调用；候选结果 `requires_confirmation=True`，业务层决定是否落库。
6. **不需要适配的部分**：四种解析器内部结构、清洗偏移映射、父子分块算法、版本评分算法，均可直接使用。

### 11.1 调用示例（真实签名）

```python
from pathlib import Path
from app.parsers import parse, parse_file, parse_bytes, detect_file_type, clean_document
from app.parsers.cleaner import clean_text, clean_paragraph
from app.rag.chunking import chunk_document, ChunkConfig, make_chunk_id
from app.parsers.versioning import (FileRecord, sha256_stream, normalize_file_name,
                                    compare_records, detect_version_relations)

doc = parse(Path("sample-data/public/pdf/2024-2025-1_程序设计基础_讲义_01.pdf"))
# doc.file_type == "pdf"；doc.page_count；doc.parser_version；doc.status；doc.warnings
for p in doc.paragraphs:
    p.text, p.para_index, p.page, p.section, p.kind, p.level, p.char_offset_start

cleaned = clean_document(doc)
cleaned_doc = cleaned.document
cleaned.stats.to_dict()
cleaned.paragraph_results[0].map_span(0, 10)  # 清洗后段内区间 → 该段清洗前区间

chunks = chunk_document(cleaned_doc, version_id="abcd1234-...", config=ChunkConfig())
# chunks.parents[i].chunk_id == make_chunk_id(version_id, chunks.parents[i].chunk_index, "parent")
# chunks.children[j].parent_id == 父块 chunk_id；chunks.child_of(parent_id)

record_a = FileRecord(file_name="a_v1.md", sha256=sha256_stream(path_a), text=doc_a.text)
record_b = FileRecord(file_name="a_v2.md", sha256=sha256_stream(path_b), text=doc_b.text)
result = compare_records(record_a, record_b)   # result.relation / result.text_similarity / result.reasons
report = detect_version_relations([record_a, record_b])
```

---

## 12. 现有测试覆盖与未直接验证项

测试文件（全部新增，属于队员 B 授权目录）：
- `backend/tests/unit/test_parsers.py`（65 个用例，2026-12-20 兼容性修复后新增 `TestEntryCompatibility` 6 个与 `TestSourcePositions` 6 个）：`TestUnifiedEntry`（扩展名/types、415、空、413、PDF/DOCX 魔数不匹配、`ParserRegistry.default` 的 `parser_for`、`parse_file` 文件不存在、`parse` 别名）、`TestPdfParser`（多页页码、中英文、空页警告、章节 section、页眉过滤、无文本层、短文本、加密、损坏、直调 `parse_bytes`）、`TestDocxParser`（标题/段落/表格/列表/顺序、无页码、损坏、空）、`TestMarkdownParser`（标题 section、代码块、列表表格、引用链接、图片 alt、行内代码、空、提示注入视为数据）、`TestTextParser`（UTF-8/BOM/GB18030/UTF-16/CRLF/不可解码/二进制/空/行号标题/直调）、`TestVersioning`（sha 流式、同名不同内容、异名精确重复、版本候选 ×2、相似非版本、无关、批量、规范化名、无自动合并）、`TestEntryCompatibility`（显式原始文件名解析四格式/无扩展名报 415/`file_name` 原样记录/各格式 parser_version/全部错误码与 warnings status/异常不泄露路径或原文）、`TestSourcePositions`（PDF 页码 1 基与 para_index 连续、非 PDF 页码 None、section/kind、DOCX `cell_map` 半开区间与表内文本一致、TXT 行号与章节、四格式段落偏移与 `document.text` 一致）。
- `backend/tests/unit/test_cleaner.py`（31 个用例）：`TestCleanText`（13）、`TestOffsetMap`（4）、`TestPageNoise`（5）、`TestCleanDocument`（4）、`TestCleanDocumentTraceability`（7：`paragraph_results` 与清洗前段落一一对应、去页眉/页码后 `offset_map` 逐字符指向原文、被删页码段保留空结果、半开区间与 `map_span`、清洗后段落偏移连续、偏移方向、`map_start` 越界）。
- `backend/tests/unit/test_chunker.py`（42 个用例）：`TestChunkId`（8）、`TestChunking`（24）、`TestChunkSourceOffsets`（10：空段落 gap 绝对切片精确、gap 父块相对切片、超长段连续偏移、前置段落后超长段偏移、原子 code 0..len、超长 table 单子块 >600、短文档单父单子、overlap=0 无间隙、跨页子块 page/para、章节边界精确偏移）。
- 辅助：`backend/tests/unit/_parser_helpers.py`（合成 PDF/DOCX/ZIP/加密 PDF 生成）。

已由测试断言覆盖的接口：上述各测试名称直接对应的函数与字段（含 `make_chunk_id` 1000 次确定性、`map_span`/`map_start`/越界、`detect_repeated_page_lines`/`strip_page_noise`/`is_page_number_line`、`clean_document` 不修改入参并保留来源字段、`Chunk.to_dict`、配置校验、空/纯空白输入、跨页段落来源范围等）。

**未发现直接断言覆盖（"未验证"项，非未实现）**：
- `ParseError.to_dict()`、`http_status` 大部分异常子类的 HTTP 状态（除 415/413 与 `FILE_TOO_LARGE`/`UNSUPPORTED_FORMAT` 码、`PARSE_ENCRYPTED`/`PARSE_NO_TEXT_LAYER`/`BINARY_CONTENT` 码有测试外）；
- `ParseEncodingError` 的 `code` 有断言（`test_undecodable_raises`），但 TXT 的"编码检测控制字符比例 >5% 时跳过该编码"分支未见专门用例（只有二进制与不可解码用例）；
- `normalize_offsets`、`finalize_paragraphs` 直接调用；
- `ParserRegistry.register`/`get`/`parse_bytes`/`parse_file` 的自定义注册与错误路径（仅测了 `default()` + `parser_for`）；
- `clean_document` 中 `remove_page_numbers` 为 False 的组合仍未专门覆盖；`clean_paragraph` 独立调用已有 `test_clean_paragraph_code`；
- `content_hash` 独立断言？`test_content_hash_sha256_prefix` 在 `TestChunking` 中用 `chunk.content_hash` 断言，`content_hash` 函数本身或 `make_vector_id` 有 `test_vector_id_equals_chunk_id` 覆盖；
- `DEFAULT_*` 常量的值断言（部分通过行为测试如父块 ≤1600、子块 ≤600、重叠 80）；
- `_split_sentences`、`TRAILING_CHARS`、`markdown` 表格单元格定位等内部细节无直接断言；DOCX `extra["cell_map"]` 精度与半开区间已由 `TestSourcePositions.test_docx_table_cell_offsets_are_half_open_and_inside_table_text` 覆盖；
- `paragraph_results` 与清洗前段落一一对应、去噪声后 `offset_map` 指向原段落原文坐标已由 `TestCleanDocumentTraceability` 覆盖（2026-12-20 兼容性修复新增）；`metadata["cleaning"]` 与 `stats` 相等仍未见直接断言；
- 版本识别 `FileRecord.document_key`/`metadata` 未使用、`detect_version_relations` 的 `version_candidate` 去重分支仅有名称含一对候选用例（`test_detect_version_relations`）。
- 队长的服务层适配器、入库、向量化均不在本模块测试范围内；完整后端回归（含 ChromaDB/LangGraph 依赖）本轮未在本机执行，由队长在集成环境统一执行。

> 以上"未发现直接断言"基于对测试函数名的清点与已读测试文件内容；`test_cleaner.py`、`test_chunker.py` 的测试体已读过部分，未逐行核对全部断言。

---

## 13. 完整工作区文件清单（统一展开未跟踪文件）

核对时刻（只读命令）：`git branch --show-current` → `feature/parser-ingestion`；`git rev-parse HEAD` → `1a02b01a54da22e1674bbc824d57f57fd40551b8`；`git diff --stat` → `3 files changed, 180 insertions(+), 15 deletions(-)`。

### 13.1 已跟踪修改（3 项）

| 状态 | 路径 |
| --- | --- |
| M | `backend/app/parsers/__init__.py` |
| M | `backend/app/rag/chunking/__init__.py` |
| M | `sample-data/README.md` |

### 13.2 未跟踪（统一展开，共 30 项）

**项目成果 — 源代码（9 项）**
1. `backend/app/parsers/base.py`
2. `backend/app/parsers/cleaner.py`
3. `backend/app/parsers/docx_parser.py`
4. `backend/app/parsers/markdown_parser.py`
5. `backend/app/parsers/pdf_parser.py`
6. `backend/app/parsers/registry.py`
7. `backend/app/parsers/text_parser.py`
8. `backend/app/parsers/versioning.py`
9. `backend/app/rag/chunking/chunker.py`

**项目成果 — 测试（4 项）**
10. `backend/tests/unit/_parser_helpers.py`
11. `backend/tests/unit/test_chunker.py`
12. `backend/tests/unit/test_cleaner.py`
13. `backend/tests/unit/test_parsers.py`

**项目成果 — 文档（1 项）**
14. `docs/ai-records/stage-06-parser-summary.md`

**项目成果 — 评估数据与脚本（6 项）**
15. `evaluation/datasets/v1/META.json`
16. `evaluation/datasets/v1/README.md`
17. `evaluation/datasets/v1/qrels.jsonl`
18. `evaluation/datasets/v1/queries.jsonl`
19. `evaluation/scripts/build_parser_eval_dataset.py`

**项目成果 — 合成样例与生成脚本（10 项，含脚本 1 + 样例 9；注：样例为 D01–D10 共 10 个文件但 git 未跟踪计数按文件）**
20. `sample-data/generate_samples.py`
21. `sample-data/public/docx/2024-2025-2_数据结构_实验指导_01.docx`
22. `sample-data/public/docx/2025-2026-1_数据库原理_作业说明_01.docx`
23. `sample-data/public/markdown/2025-2026-1_数据库原理_易混概念辨析_01.md`
24. `sample-data/public/markdown/2025-2026-1_数据库原理_笔记_01.md`
25. `sample-data/public/markdown/2025-2026-1_数据库原理_笔记_02.md`
26. `sample-data/public/pdf/2024-2025-1_程序设计基础_讲义_01.pdf`
27. `sample-data/public/pdf/2024-2025-2_数据结构_课件_01.pdf`
28. `sample-data/public/pdf/2024-2025-2_数据结构_课件_02.pdf`
29. `sample-data/public/txt/2024-2025-1_程序设计基础_笔记_01.txt`
30. `sample-data/public/txt/2024-2025-1_程序设计基础_笔记_02.txt`

> 以上 3 修改 + 30 未跟踪 = 33 条状态记录（对应之前"3 项已跟踪修改、30 项未跟踪"口径；此前报告曾写"3 修改 + 27 未跟踪"，系未展开目录/计数口径差异，以本次 `git status --porcelain -uall` 为准）。未发现临时文件、`.env`、`.db`、`.venv` 等被跟踪为未跟踪项目（`.venv` 已被 `.gitignore` 忽略，未出现在状态中）。

### 13.3 Git 状态（只读）

```text
## feature/parser-ingestion  (HEAD 1a02b01a54da22e1674bbc824d57f57fd40551b8)
 M backend/app/parsers/__init__.py
 M backend/app/rag/chunking/__init__.py
 M sample-data/README.md
?? （上表 30 项未跟踪文件）
```

未执行任何 `git add`/`commit`/`push`/`merge`/`rebase`/`reset`/`restore`/`stash`/`clean`/切分支。

---

## 14. AI 依赖安装失败的现有证据与回归建议

### 14.1 已有证据（本会话内实际执行过）

1. 执行 `uv sync --extra dev --extra ai --python 3.12` 时构建 `chroma-hnswlib==0.7.6` 失败，错误关键行：
   - `error: Failed to build chroma-hnswlib==0.7.6`
   - `error: Microsoft Visual C++ 14.0 or greater is required.`
   （原因：当前 Windows 环境缺少 MSVC 构建工具；未安装 MSVC，未改 `pyproject.toml`/`uv.lock`。）
2. 因 `ai` 组未安装，3 个既有测试文件在收集阶段失败：
   - `tests/unit/test_agent_safety.py`
   - `tests/unit/test_budget_enforcement.py`
   - `tests/unit/test_minimal_agent.py`
   错误：`ModuleNotFoundError: No module named 'langgraph'`。
3. 既有健康检查 4 个用例失败（缺 `chromadb`）：
   - `tests/unit/test_health_checks.py::TestVectorStoreHealth::test_probe_does_not_create_collection`
   - `tests/unit/test_health_checks.py::TestVectorStoreHealth::test_existing_collection_reported`
   - `tests/unit/test_health_verification_consistency.py::TestVectorStoreNoSideEffect::test_nonexistent_dir_not_created`
   - `tests/unit/test_health_verification_consistency.py::TestVectorStoreNoSideEffect::test_existing_empty_dir_no_collection`
   - 其中之一断言：`assert status.collection_exists is False`，实际 `None`（`VectorStoreStatus(status=ComponentState.DEGRADED, latency_ms=None, count=None, collection_exists=None)`）。
   - 关键堆栈/错误：`ModuleNotFoundError: No module named 'chromadb'`（`import chromadb` 于 `tests/unit/test_health_verification_consistency.py:350`）。
4. 在忽略 3 个 langgraph 测试文件后的既有回归结果（当时）：`4 failed, 418 passed, 12 skipped in 41.66s`；`tests/api tests/integration`：`16 passed, 12 skipped`。
5. 本模块 107 个测试在该环境全部通过（不依赖 `ai`/`langgraph`/`chromadb`）。

### 14.2 后续统一回归建议（由队长侧决定执行）

- 在具备 MSVC Build Tools（Visual C++ 14.0+）的 Windows 或 Linux/CI runner 上安装 `ai` 组（`uv sync --extra dev --extra ai`，锁定文件不变），再执行全量 `uv run pytest -q`、`uv run ruff check .`、`uv run ruff format --check .`，以获得与基线 453 passed/12 skipped 的对照。
- 不要为绕过构建失败而改写 `uv.lock`、升级依赖或把 ai 依赖永久移出；不安装 `embedding-local`。
- 若 CI 已提供 `ai` 依赖（GitHub Actions 前后端 CI 通过），以 CI 结果为准更可靠；本地缺 MSVC 属于环境问题而非代码缺陷。
- 需队长确认：健康检查 4 个用例是依赖环境缺失，还是需要测试侧对缺 `chromadb` 做 `skipif`（涉及既有测试，队员 B 不修改）。

---

## 15. 待确认问题清单（转发队长）

1. 候选 `ParsedDocument` 是否补充 `char_count`/`warnings` 类型定义；是否接受用适配层计算 `char_count = len(document.text)`？
2. 候选 `ParsedParagraph` 是否改用实际字段名 `page`/`section`，或由适配层映射为 `page_no`/`section_path`？`is_atomic` 是否由 `kind in ("code","table")` 推导？
3. `app.parsers.registry.get_parser()` 当前不存在：是由队长在服务层新增薄适配（不改现有解析器），还是经授权在 `registry.py` 增加 `get_parser()`（须明确返回类型与 `parse(source_path, *, ext)` 签名）？
4. `parse(source_path, *, ext)` 中 `ext` 的格式约定（带点 `.pdf` 还是 `pdf`）与 `source_path` 无扩展名时的处理方式。
5. 块 ID 截断碰撞：**已授权并修复**（见 §10 第 4 点），`make_chunk_id` 现使用完整 `version_id`。
6. `clean_paragraph` 对非代码段使用 `preserve_paragraphs=False`（段内连续换行折叠为单换行）与 `clean_text` 默认 `preserve_paragraphs=True` 不一致，是否符合队长预期？`clean_document` 中 `paragraph_results` 与噪声过滤后段落一一对应、与清洗后段落不一一对应的语义是否可接受？
7. 版本识别阈值初值 0.75/0.55/0.80 是否需要按真实样例校准；`detect_version_relations` 对 `similar_not_version` 不去重是否需要调整（仅影响输出列表规模）。
8. `PdfParser`/`DocxParser`/`MarkdownParser`/`TextParser` 未继承 `BaseParser`（仅鸭子类型）——是否要求统一改为继承（涉及现有实现，本次未改）？
9. 既有健康检查 4 用例缺 `chromadb`、3 个测试文件缺 `langgraph`：是否由队长在具备 MSVC 的环境统一回归，或调整测试跳过条件？

---

## 16. 本次任务约束确认

- 只读核对源码与 Git 状态；仅新增本文档。
- 未修改 `backend/app/parsers/`、`backend/app/rag/chunking/`、`cleaner.py`、`versioning.py`、任何测试、样例、评估数据、公共契约。
- 未安装依赖/MSVC、未改 `pyproject.toml`/`uv.lock`、未调用模型 API、未运行新测试、未执行任何 Git 写操作、未切分支、未进入阶段七。
