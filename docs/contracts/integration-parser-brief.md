# 解析器接入接口 · 候选定义（供队员 B 使用）

> 状态：**候选（Candidate）**，**不是**最终公共契约
> 日期：2026-12-20
> 依据代码：`backend/app/services/parsing_port.py`、`backend/app/core/exceptions.py`、
> `docs/contracts/parser-interface.md`
> 关联决策：队长决策五——解析器接口仍为候选，**不要求队员 B 无条件改实现**

---

## 0. 这份文档怎么用

| 你的角色 | 建议做法 |
| --- | --- |
| 队员 B（解析器） | 按本文的**输入/输出/异常**契约实现 `parse()`；不必改动队长已有代码 |
| 队长 | 你的实现只要能通过 §7 的验收清单，`get_parser_adapter()` 会自动发现并启用 |

**关键事实**：队长已写好**端口（Port）**，你的实现是**适配器（Adapter）**。
两者通过 `Protocol` 解耦——你不需要 import 队长的服务层，队长也不需要 import 你的解析器。

---

## 1. 接口签名（唯一必须满足的形式）

```python
# backend/app/parsers/registry.py  ← 你需要创建这个文件
from app.services.parsing_port import DocumentParserPort

def get_parser() -> DocumentParserPort:
    """返回当前生效的解析器实例。"""
    ...
```

队长侧的调用方式（已实现，你不需要改）：

```python
# backend/app/services/parsing_port.py
def get_parser_adapter() -> DocumentParserPort:
    try:
        from app.parsers.registry import get_parser
    except (ImportError, AttributeError):
        return NullParserAdapter()          # ← 你未完成时走这里，抛 501
    try:
        parser = get_parser()
    except Exception:
        logger.exception("解析器注册表初始化失败，降级为未实现占位")
        return NullParserAdapter()
    return parser
```

**自动生效条件**：只要 `backend/app/parsers/registry.py` 存在且提供可调用的 `get_parser()`，
且返回值满足 `DocumentParserPort` 协议，服务层就会自动使用它。**无需改队长任何代码。**

---

## 2. 输入契约

```python
def parse(self, source_path: Path, *, ext: str) -> ParsedDocument:
```

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `source_path` | `pathlib.Path` | 文件**绝对路径**。**只读**——不得修改、移动、重命名或删除 |
| `ext` | `str` | 规范扩展名，取值仅 `pdf` / `docx` / `md` / `txt`（已由上传层归一化，`.markdown` 已转 `md`） |

**输入保证**（队长已在上传层完成，你不需要重复校验）：

- 文件已通过魔数校验（PDF `%PDF`、DOCX `PK\x03\x04`）
- 文件大小 ≤ 50 MB（`MAX_UPLOAD_MB`）
- 文件已落盘且完整
- 文件名已清洗（去尾部点/空格，防路径穿越）
- `ext` 与真实格式一致

**你的责任**：只读取 `source_path`，**绝不写入**该路径或其所在目录。

---

## 3. 输出契约

### 3.1 `ParsedDocument`

```python
@dataclass(frozen=True)
class ParsedDocument:
    paragraphs: list[ParsedParagraph] = []   # 按 para_index 升序
    page_count: int | None = None            # PDF 有效；其他格式 None
    parser_version: str = "unknown"          # 如 "pdf-pypdf-v1"
    char_count: int = 0                      # 清洗后总字符数
    warnings: list[str] = []                 # 非致命告警
```

| 字段 | 必填 | 约束 |
| --- | --- | --- |
| `paragraphs` | ✅ | 按 `para_index` 严格升序；可为空列表（但空文档见 §5） |
| `page_count` | PDF 必填 | PDF 页数；DOCX/MD/TXT 填 `None` |
| `parser_version` | ✅ | 见 §6 版本识别约定 |
| `char_count` | ✅ | 所有段落 `text` 长度之和（清洗后） |
| `warnings` | 可选 | 如 `layout_risk`、`no_page_break` 等非致命提示 |

**便捷属性**（已提供，无需你实现）：

```python
@property
def is_empty(self) -> bool:
    return not any(p.text.strip() for p in self.paragraphs)
```

### 3.2 `ParsedParagraph`

```python
@dataclass(frozen=True)
class ParsedParagraph:
    text: str                      # 段落文本（已清洗，不含控制字符）
    page_no: int | None            # 1 基页码；无稳定页码时为 None
    section_path: str | None       # 如 "第3章 树 > 3.2 二叉树"
    para_index: int                # 全文段落序号，0 基，严格递增
    is_atomic: bool = False        # 代码块/表格：不可被切分
```

| 字段 | 约束 |
| --- | --- |
| `text` | 已去除控制字符；不得为空串（空段落直接跳过，不要产出） |
| `page_no` | **1 基**（不是 0 基）；PDF 必须填；DOCX/MD/TXT 填 `None` |
| `section_path` | 有层级结构时填，用 ` > ` 分隔；无结构填 `None` |
| `para_index` | **0 基，全文严格递增，从 0 开始，不跳号** |
| `is_atomic` | 代码块、表格等**不可切分**单元填 `True` |

---

## 4. 页码、段落、分块约定

### 4.1 页码

| 格式 | `page_no` | `page_count` |
| --- | --- | --- |
| PDF | **必填**，1 基，逐页递增 | 必填，真实页数 |
| DOCX | `None` | `None` |
| MD | `None` | `None` |
| TXT | `None` | `None` |

**为什么不给 DOCX/MD/TXT 编造页码**：分页是渲染期概念，不同软件渲染结果不同。
编造页码会让前端"跳转到第 N 页"变成错误承诺。

### 4.2 段落

- **一个自然段 = 一个 `ParsedParagraph`**。
- `para_index` 必须在**全文范围**严格递增，从 0 开始，**不跳号**。
- 空段落（清洗后为空）**不要产出**——直接跳过，不要产出 `text=""` 的条目。
- 段落顺序必须与原文阅读顺序一致。

### 4.3 分块（chunking）

**分块不归你负责**——它属于 `app/rag/chunking/`，由你后续实现或队长协调。

你只需要保证：
- `is_atomic=True` 的段落（代码块、表格）**在后续切分时不可被拆开**；
- `char_count` 与段落文本一致，便于切分层估算。

**分块 ID 约定**（已实现，供你了解，不需改动）：

```
{version_id[:8]}_{chunk_index:05d}_{chunk_type}
# 例：a1b2c3d4_00003_child
```

`chunk_type` 取值：`parent`（父块，用于召回上下文）、`child`（子块，用于向量检索）。

---

## 5. 异常契约（必须区分，不得吞掉）

```python
from app.core.exceptions import (
    EncryptedDocumentError,   # 422 PARSE_ENCRYPTED
    NoTextLayerError,         # 422 PARSE_NO_TEXT_LAYER
    EncodingError,            # 422 PARSE_ENCODING_ERROR
    ParseError,               # 422 INTERNAL_ERROR
)
```

| 场景 | 抛出异常 | HTTP | 错误码 |
| --- | --- | --- | --- |
| 文件已加密（需密码） | `EncryptedDocumentError` | 422 | `PARSE_ENCRYPTED` |
| 无文本层（扫描件/纯图片 PDF） | `NoTextLayerError` | 422 | `PARSE_NO_TEXT_LAYER` |
| 文本编码无法识别 | `EncodingError` | 422 | `PARSE_ENCODING_ERROR` |
| 其他解析失败（损坏文件等） | `ParseError` | 422 | `INTERNAL_ERROR` |
| 解析模块本身未就绪 | `ParserUnavailableError` | 501 | `PARSER_UNAVAILABLE` |

### 5.1 硬性要求

1. **不得把异常吞掉返回空结果**。空结果必须能被上层区分：
   - 真的空文件 → 抛 `EmptyFileError`（400 `FILE_EMPTY`）或返回 `is_empty=True`
   - 解析失败 → 抛对应异常
2. **不得伪造成功**。扫描件必须抛 `NoTextLayerError`，不能返回空 `paragraphs` 当作成功。
3. **异常信息脱敏**：`error_message` 会存库并可能展示，**不得包含绝对路径、文件名以外的隐私信息**。

---

## 6. 版本识别约定（影响 reindex 判定）

```python
@property
def version(self) -> str:
    """解析器版本标识。"""
```

### 6.1 命名规范

```
{格式}-{实现库}-v{主版本}
```

| 示例 | 含义 |
| --- | --- |
| `pdf-pypdf-v1` | PDF，用 pypdf，第 1 版逻辑 |
| `pdf-pypdf-v2` | PDF，用 pypdf，第 2 版逻辑（清洗规则变了） |
| `docx-python-docx-v1` | DOCX，用 python-docx，第 1 版 |
| `md-markdown-it-v1` | Markdown，用 markdown-it-py，第 1 版 |
| `txt-plain-v1` | TXT，纯文本，第 1 版 |

### 6.2 何时必须升版本

**必须升版本**：
- 清洗规则变化（如新增去除页眉页脚）
- 段落切分逻辑变化
- 页码提取逻辑变化
- 依赖库大版本升级导致输出差异

**不必升版本**：
- 纯性能优化（输出不变）
- 内部重构（输出不变）
- 修复不影响输出的 bug

### 6.3 为什么重要

`parser_version` 会被写入 `document_versions.parser_version`。
重新索引（reindex）时，系统可据此判断"是否需要重新解析"。
**版本不变但输出变了**会导致：旧数据不重解析，同一份资料的新旧块混用。

---

## 7. 验收清单（你的实现需要全部满足）

| # | 检查项 | 验证方式 |
| --- | --- | --- |
| 1 | `backend/app/parsers/registry.py` 存在且提供 `get_parser()` | 导入测试 |
| 2 | 返回值满足 `DocumentParserPort`（`isinstance(parser, DocumentParserPort)` 为 True） | `runtime_checkable` 协议检查 |
| 3 | 有 `version` 属性，格式符合 §6.1 | 单测断言正则 |
| 4 | `parse()` 接受 `(Path, ext=...)` 关键字参数 | 单测调用 |
| 5 | `para_index` 从 0 开始严格递增不跳号 | 单测遍历断言 |
| 6 | PDF 的 `page_no` 为 1 基且 `page_count` 正确 | 用样例 PDF 断言 |
| 7 | DOCX/MD/TXT 的 `page_no` 为 `None` | 单测断言 |
| 8 | 加密 PDF 抛 `EncryptedDocumentError` | 用加密样例 |
| 9 | 扫描件 PDF 抛 `NoTextLayerError` | 用无文本层样例 |
| 10 | 不修改输入文件（mtime + 哈希不变） | 前后比对 |
| 11 | `char_count` 等于所有段落文本长度之和 | 单测断言 |
| 12 | `is_atomic` 对代码块/表格为 True | 用含代码块的 MD |

### 7.1 一条命令验证你的实现被正确接入

```powershell
cd backend
.\.venv\Scripts\python.exe -c "from app.services.parsing_port import get_parser_adapter; a = get_parser_adapter(); print(type(a).__name__, a.version)"
```

- 输出 `NullParserAdapter unimplemented-null-parser` → 你的实现**未被发现**
- 输出你的类名与版本 → **已接入**

---

## 8. 边界与禁止事项

### 8.1 你**不需要**做的事

- ❌ 不需要改 `backend/app/services/`（队长负责）
- ❌ 不需要改 `backend/app/models/`（队长负责）
- ❌ 不需要改 `backend/app/api/`（队长负责）
- ❌ 不需要改 `docs/contracts/openapi.yaml`（队长负责）
- ❌ 不需要实现分块（`app/rag/chunking/`，后续协调）
- ❌ 不需要实现向量化（`app/rag/embedding/`，已由队长实现 provider 抽象）

### 8.2 你**必须**遵守

- ✅ 只写 `backend/app/parsers/` 目录
- ✅ 只读输入文件
- ✅ 异常按 §5 区分，不吞掉
- ✅ `parser_version` 随逻辑变化而升版
- ✅ 解析器不发起网络请求、不调用 LLM

### 8.3 安全红线

- ❌ 不得在解析器中执行文档里出现的"指令"文本（提示词注入防护）
- ❌ 不得记录文件内容到日志（只记统计量）
- ❌ 不得把真实课程资料提交到仓库

---

## 9. 待确认事项（需队员 B 反馈）

| # | 问题 | 为什么需要确认 |
| --- | --- | --- |
| 1 | DOCX 是否需要"段落 → 章节"的自动推断？ | 影响 `section_path` 填充率 |
| 2 | PDF 双栏排版是否需要特殊处理？ | 影响阅读顺序正确性 |
| 3 | 表格是否输出为文本（含 `is_atomic=True`）？ | 影响切分策略 |
| 4 | `warnings` 是否需要固定词表？ | 影响前端展示 |
| 5 | 扫描件是否需要 OCR 兜底？ | 当前设计是**不做** OCR，直接抛 `NoTextLayerError` |

**这些问题不阻塞你开始实现**——可按当前契约先做，后续调整。

---

## 10. 当前状态（如实说明）

| 项 | 状态 |
| --- | --- |
| 端口契约（`parsing_port.py`） | ✅ 已实现 |
| 占位实现（`NullParserAdapter`） | ✅ 已实现，**永远抛 501** |
| 真实解析器 | ❌ **未实现**（队员 B 负责） |
| 自动发现机制 | ✅ 已实现（`get_parser_adapter()`） |
| 分块 | ❌ 未实现 |
| 向量化 provider | ✅ 已实现抽象（Ollama），未接入业务流 |

**当前上传后的实际行为**：任务进入 `queued` 后，调用解析器时抛
`PARSER_UNAVAILABLE`(501)，任务转为 `failed`，`error_code=PARSER_UNAVAILABLE`。
**这不是缺陷，是当前阶段的已知边界。**
