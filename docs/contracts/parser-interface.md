# 解析器接口约定（给队员 B）

> 文档状态：阶段六新增（2026-12-20）
> 面向对象：队员 B（解析模块负责人）
> 契约唯一真相源：`docs/contracts/openapi.yaml`（本文档不改变任何公共契约）

---

## 1. 这份文档解决什么问题

队长已完成资料上传、存储、任务状态机与数据库模型。**解析尚未实现**——
目前 `app/services/parsing_port.py` 里的 `NullParserAdapter` 永远抛
`ParserUnavailableError`（HTTP 501 / `PARSER_UNAVAILABLE`）。

你实现解析模块后，后端**不需要改业务代码**，只需让下面这个函数可用：

```python
# app/parsers/registry.py
def get_parser(ext: str) -> DocumentParser:
    """按扩展名返回解析器实例。"""
```

`app/services/parsing_port.py` 的 `get_parser_adapter()` 会用延迟导入方式尝试加载它；
加载失败时降级为 `NullParserAdapter`（服务不会因此启动失败）。

---

## 2. 你需要实现的接口

```python
from typing import Protocol

class DocumentParserPort(Protocol):
    """文档解析端口。"""

    @property
    def version(self) -> str:
        """解析器版本标识，例如 'pypdf-5.1'。用于可追溯性。"""
        ...

    def parse(self, path: Path, *, ext: str) -> ParsedDocument:
        """解析文件，返回按顺序排列的段落列表。

        Args:
            path: 文件的绝对路径（内容寻址存储，文件名是 sha256）。
            ext: 归一化后的扩展名，取值 pdf / docx / md / txt。

        Returns:
            ParsedDocument。

        Raises:
            ParserUnavailableError: 解析器不可用（不要用它表示"文件解析失败"）。
            ParseFailedError: 文件损坏、加密、无文本层等真实解析失败。
        """
        ...
```

### 2.1 数据结构（已在 `parsing_port.py` 定义，直接用）

```python
@dataclass(frozen=True)
class ParsedParagraph:
    text: str                 # 段落文本（已清洗，不含页眉页脚）
    page_no: int | None       # 1 基页码；MD/TXT 为 None
    section_path: str | None  # 章节路径，如 "第3章 > 3.2 二叉树"
    order: int                # 段落顺序（0 起，严格递增）


@dataclass(frozen=True)
class ParsedDocument:
    paragraphs: list[ParsedParagraph]
    page_count: int | None = None
    title: str | None = None

    @property
    def is_empty(self) -> bool:
        """是否无有效文本（全空白也算空）。"""
```

---

## 3. 硬性要求

| # | 要求 | 原因 |
| --- | --- | --- |
| 1 | **禁止**用 `ParserUnavailableError` 表示"文件解析失败" | 两者语义不同：前者是"功能未就绪"(501)，后者是"这份文件解析不了"(422) |
| 2 | 扫描版 PDF 无文本层 → 抛 `ParseFailedError(code="PARSE_NO_TEXT_LAYER")` | 契约 07 §3.4.4 已定义该错误码 |
| 3 | 加密 PDF → `ParseFailedError(code="PARSE_ENCRYPTED")` | 同上 |
| 4 | 编码错误 → `ParseFailedError(code="PARSE_ENCODING_ERROR")` | 同上 |
| 5 | `order` 必须从 0 开始严格递增，不得跳号 | 切分与引用定位依赖它 |
| 6 | `page_no` 对 PDF 必须是 1 基真实页码 | 引用卡片要能跳转 PDF 对应页 |
| 7 | 段落文本要清洗（去页眉页脚、去多余空行），但**不得改写正文措辞** | 引用 `quote` 必须能在原文找到 |
| 8 | 单文件解析耗时上限 60 s，超时抛 `ParseFailedError(code="PARSE_TIMEOUT")` | 防止任务永久挂起 |
| 9 | **禁止**在解析层写数据库、写向量库 | 解析只做纯函数式转换，便于单测 |
| 10 | **禁止**引入 `PyMuPDF`（AGPL） | 已定 `pypdf`（BSD-3） |

---

## 4. 当前后端已有的能力（你可以直接用）

| 能力 | 位置 | 说明 |
| --- | --- | --- |
| 文件已落盘 | `utils/files.py` | 路径 `storage/documents/{sha256[:2]}/{sha256}.{ext}`，DB 存相对路径 `documents/...` |
| 解析绝对路径 | `utils/files.resolve_storage_path(root, rel)` | 已做路径穿越防护 |
| 魔数校验 | `utils/files.validate_magic` | PDF `%PDF`、DOCX `PK\x03\x04`；**你不需要重复校验** |
| 扩展名归一 | `utils/files.normalize_extension` | `.markdown` → `md` |
| 任务记录 | `services/task_service.py` | `stage` 取值 `parse/clean/chunk/embed/persist` |
| 版本状态 | `models/document.py` | `pending/parsing/chunking/embedding/ready/failed` |
| 错误码 | `core/constants.py` | 全部 `ERR_*` 常量 |

### 4.1 任务进度上报（建议用法）

```python
from app.services import task_service

task_service.update_progress(
    session, task_id=task.id, user_id=user_id,
    stage="parse", progress=20, meta={"page_count": 42},
)
```

状态转换规则（`core/constants.TASK_STATUS_TRANSITIONS`）：

```
queued → running → succeeded | failed
queued → canceled
running → canceled
```

终态不可回退；非法转换抛 `TaskConflictError`（409）。

---

## 5. 你交付后会发生什么

1. `get_parser_adapter()` 自动返回你的实现（延迟导入成功即切换）。
2. `app/services/parsing_port.py` 的 `NullParserAdapter` 保留，作为无解析器时的安全降级。
3. 队长会在下一阶段把解析接到任务执行器（`parse → clean → chunk → embed → persist`）。

**你不需要改**：路由、schema、model、service、`main.py`。

---

## 6. 建议的测试（放在 `backend/tests/unit/test_parsers.py`）

| 用例 | 断言 |
| --- | --- |
| 正常 PDF | `paragraphs` 非空、`page_no` 从 1 开始、`order` 连续 |
| 扫描版 PDF | 抛 `ParseFailedError`，`code == "PARSE_NO_TEXT_LAYER"` |
| 加密 PDF | 抛 `ParseFailedError`，`code == "PARSE_ENCRYPTED"` |
| 空 DOCX | `is_empty is True` |
| MD 章节识别 | `section_path` 正确反映标题层级 |
| 超长文件 | 超时抛 `PARSE_TIMEOUT` |
| 段落顺序 | `order` 严格递增无跳号 |

**测试必须离线**：用 `tmp_path` 造文件，不依赖网络、不依赖真实课程资料。

---

## 7. 边界与禁止

- 只修改 `backend/app/parsers/`、`backend/tests/unit/test_parsers.py`、`sample-data/`、`evaluation/`。
- **禁止**修改 `app/models/`、`app/schemas/`、`app/api/`、`docs/contracts/openapi.yaml`。
- **禁止**在解析层引入新依赖而不先告知队长（`pypdf`、`python-docx`、`markdown-it-py` 已在技术栈内）。
- **禁止**把真实课程资料提交到仓库（`sample-data/` 只用合成或已授权脱敏样本）。

---

## 8. 需要队长协调的事项

如果实现过程中发现**必须**修改以下任一项，请先停下并说明原因：

- `ParsedParagraph` / `ParsedDocument` 的字段不够用
- 需要新的错误码
- 需要解析器返回图片/表格结构（当前设计只返回文本段落）

这些属于公共接口，改动需要同步契约、模型与前端类型。
