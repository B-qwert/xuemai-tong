"""解析器端口（Port）——队长与队员 B 的接口契约实现侧。

★ 本文件是**服务层依赖的抽象**，不是解析实现。
   `backend/app/parsers/` 由队员 B 负责，本文件**不**进入该目录。

设计动机：
- 服务层（入库编排）需要"文件 → 结构化段落"的能力。
- 用 `Protocol` 声明契约，服务层只依赖契约，不依赖具体实现。
- 提供 `NullParserAdapter`（**明确标记为未实现**）让服务在解析器缺失时
  返回可诊断的错误，而不是崩溃或伪造成功。

★ 严禁把 `NullParserAdapter` 当作正式解析实现。
   它永远抛 `ParserUnavailableError`，测试中只用于验证"解析器缺失时的行为"。

契约定义（与队员 B 对齐，见 docs/contracts/parser-interface.md）：

```
parse(source_path: Path, *, ext: str) -> ParsedDocument
ParsedDocument:
    paragraphs: list[ParsedParagraph]
    page_count: int | None
    parser_version: str
    char_count: int
ParsedParagraph:
    text: str
    page_no: int | None      # 1 基；DOCX/MD/TXT 为 None
    section_path: str | None
    para_index: int          # 0 基，全文递增
    is_atomic: bool          # 代码块/表格：不可被切分
```

## 阶段六兼容性调整（★ 2026-12-20）

队员 B 的实际实现与本文档原契约存在字段差异。为**不要求 B 重写**，
本端口在服务层做**向后兼容扩展**：

| B 实际字段 | 服务层字段 | 映射规则 |
| --- | --- | --- |
| `page` | `page_no` | 直接赋值（B 已是 1 基） |
| `section` | `section_path` | 直接赋值 |
| `para_index` | `para_index` | 直接赋值 |
| `kind in ("code","table")` | `is_atomic` | 派生 |

**同时保留 B 的原始字段**（`kind`/`level`/`line_start`/`line_end`/
`char_offset_start`/`char_offset_end`/`table_index`/`row_index`/`cell_index`/`extra`），
因为这些是**分块与引用定位所必需**的，不得因"简化"而丢失。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.core.exceptions import AppError
from app.core.logging import get_logger

logger = get_logger(__name__)


class ParserUnavailableError(AppError):
    """解析器尚未就绪（阶段六占位实现的固定行为）。

    ★ 语义：**不是**解析失败，而是"能力尚未提供"。
      与 `PARSE_FAILED` 区分，便于前端与日志判断是配置问题还是文件问题。
    """

    code = "PARSER_UNAVAILABLE"
    http_status = 501
    default_message = "文档解析模块尚未就绪，无法处理该文件"


class ParserInitializationError(AppError):
    """解析器模块存在但初始化失败（★ 阶段六新增）。

    ★ 与 `ParserUnavailableError` 严格区分：
      - `PARSER_UNAVAILABLE`(501) = 模块**不存在**（B 尚未接入）
      - `PARSER_INIT_FAILED`(500) = 模块**存在但坏了**（依赖缺失、配置错误、
        返回 None、不满足协议）

    为什么必须区分：两者都表现为"解析不了"，但排查方向完全不同。
    若混为一谈，运维看到"模块尚未就绪"会去等 B 交付，而真实原因是环境问题。
    """

    code = "PARSER_INIT_FAILED"
    http_status = 500
    default_message = "文档解析模块初始化失败"


class ParagraphKind(StrEnum):
    """段落类型（对齐队员 B 的 `kind` 字段）。

    ★ 只声明**已知**取值；未知值按普通段落处理，不报错
      （避免 B 新增类型时服务层崩溃）。
    """

    TEXT = "text"
    HEADING = "heading"
    CODE = "code"
    TABLE = "table"
    LIST = "list"
    QUOTE = "quote"


#: 视为"不可切分"的段落类型（分块时必须整体保留）
ATOMIC_PARAGRAPH_KINDS: frozenset[str] = frozenset(
    {ParagraphKind.CODE.value, ParagraphKind.TABLE.value}
)


@dataclass(frozen=True)
class ParsedWarning:
    """结构化解析告警（对齐队员 B 的 `ParsedWarning`）。

    ★ 比裸字符串更有用：`code` 可用于统计与告警去重，
      `page` 可定位到具体页，便于前端提示"第 N 页可能有排版风险"。
    """

    code: str
    message: str
    page: int | None = None

    def to_text(self) -> str:
        """转成可读文本（用于日志与旧版 `list[str]` 兼容）。"""
        if self.page is None:
            return f"{self.code}: {self.message}"
        return f"{self.code} (page={self.page}): {self.message}"


@dataclass(frozen=True)
class ParsedParagraph:
    """解析得到的单个段落。

    Attributes:
        text: 段落文本（已做基础清洗，不含控制字符）。
        page_no: 页码（1 基）；无稳定页码的格式为 None。
        section_path: 章节路径，如 `第3章 树 > 3.2 二叉树`。
        para_index: 全文段落序号（0 基，严格递增）。
        is_atomic: 是否为不可切分单元（代码块 / 表格）。
        kind: 段落类型（★ B 原始字段，保留用于分块策略）。
        level: 标题层级（★ B 原始字段，`heading` 时有意义）。
        line_start: 起始行号（★ B 原始字段，源码类文档定位用）。
        line_end: 结束行号（★ B 原始字段）。
        char_offset_start: 段内起始字符偏移（★ B 原始字段，引用高亮用）。
        char_offset_end: 段内结束字符偏移（★ B 原始字段）。
        table_index: 表格序号（★ B 原始字段，`kind='table'` 时有意义）。
        row_index: 表格行号（★ B 原始字段）。
        cell_index: 表格列号（★ B 原始字段）。
        extra: 其他扩展字段（★ B 原始字段，原样保留，不做解释）。

    ★ 阶段六设计原则：**兼容而不简化**。
      `page_no` / `section_path` / `is_atomic` 是服务层的**规范化视图**；
      `kind` / `line_*` / `char_offset_*` / `table_*` / `extra` 是 B 的**原始信息**，
      两者并存，分块与引用可各取所需。**不得**因为有了规范化视图就丢弃原始字段。
    """

    text: str
    page_no: int | None
    section_path: str | None
    para_index: int
    is_atomic: bool = False
    # ---- 以下为 B 原始字段（阶段六新增，全部可选，保证向后兼容）----
    kind: str | None = None
    level: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    char_offset_start: int | None = None
    char_offset_end: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    cell_index: int | None = None
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedDocument:
    """一次解析的完整结果。

    Attributes:
        paragraphs: 段落序列（按 `para_index` 升序）。
        page_count: 页数（PDF 有效；其他格式为 None）。
        parser_version: 解析器版本标识，如 `pdf-pypdf-v1`。
        char_count: 清洗后总字符数。
        warnings: 非致命告警（如 `layout_risk`）。
        file_type: 文件类型（★ B 原始字段，如 `pdf`）。
        file_name: 原始文件名（★ B 原始字段）。
        metadata: 文档元数据（★ B 原始字段，如标题/作者）。
        status: 解析状态（★ B 原始字段，如 `ok`/`partial`）。
        text: 全文文本（★ B 原始字段；`None` 时由 `paragraphs` 拼接）。

    ★ `char_count` 与 B 的 `text` 关系：
      B 没有直接 `char_count` 字段。服务层按**明确口径**计算：
      `char_count = len(document.text)`（清洗后全文长度，Python 字符数，
      不是字节数、不是 UTF-8 编码长度）。适配器负责填充，见 `parser_adapter.py`。
    """

    paragraphs: list[ParsedParagraph] = field(default_factory=list)
    page_count: int | None = None
    parser_version: str = "unknown"
    char_count: int = 0
    warnings: list[str] = field(default_factory=list)
    # ---- 以下为 B 原始字段（阶段六新增，全部可选）----
    file_type: str | None = None
    file_name: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)
    status: str | None = None
    text: str | None = None

    @property
    def is_empty(self) -> bool:
        """是否没有任何有效文本（空文件 / 扫描件）。"""
        return not any(paragraph.text.strip() for paragraph in self.paragraphs)

    @property
    def full_text(self) -> str:
        """全文文本（优先用 B 的 `text`，否则由段落拼接）。

        ★ 拼接口径：段落之间用单个换行符连接，**不加**额外空行。
          这与 `char_count` 的计算口径一致（见类 docstring）。
        """
        if self.text is not None:
            return self.text
        return "\n".join(paragraph.text for paragraph in self.paragraphs)


@runtime_checkable
class DocumentParserPort(Protocol):
    """文档解析器契约（队员 B 的实现须满足）。

    ★ 实现约束（写入契约文档，作为验收依据）：
      1. **只读**输入文件，不得修改或移动它。
      2. 必须按页/按段落保持顺序，`para_index` 严格递增且从 0 开始。
      3. 加密文件抛 `EncryptedDocumentError`；
         无文本层抛 `NoTextLayerError`；
         编码无法识别抛 `EncodingError`。
      4. 不得把异常吞掉返回空结果——空结果必须能被上层区分。
      5. `parser_version` 必须随解析逻辑变化而更新（影响 reindex 判定）。
    """

    @property
    def version(self) -> str:
        """解析器版本标识。"""
        ...

    def parse(self, source_path: Path, *, ext: str) -> ParsedDocument:
        """解析文件。

        Args:
            source_path: 文件绝对路径（只读）。
            ext: 规范扩展名（pdf/docx/md/txt）。

        Returns:
            解析结果。

        Raises:
            EncryptedDocumentError: 文件已加密。
            NoTextLayerError: 无文本层（疑似扫描件）。
            EncodingError: 文本编码无法识别。
            ParseError: 其他解析失败。
        """
        ...


class NullParserAdapter:
    """**未实现**的解析器占位（仅供解析模块完成前联调）。

    ★ 明确标记：这不是正式解析实现。任何调用都会抛
      `ParserUnavailableError`，从而让上传任务以可诊断的方式失败，
      而不是把空内容当作"解析成功"入库。

    ★ 禁止在验收报告或文档中把它描述为"解析器已实现"。
    """

    #: 版本标识明确带 `unimplemented` 前缀，便于日志与数据排查
    version = "unimplemented-null-parser"

    def parse(self, source_path: Path, *, ext: str) -> ParsedDocument:
        """始终拒绝。

        Raises:
            ParserUnavailableError: 永远抛出。
        """
        logger.warning("调用了解析器占位实现（ext=%s），说明队员 B 的解析模块尚未接入", ext)
        raise ParserUnavailableError(
            "文档解析模块尚未就绪，请稍后重试",
            details={"ext": ext, "adapter": "null"},
        )


def _module_exists(module_name: str) -> bool:
    """判断模块**文件**是否存在（不执行导入）。

    ★ 用途：区分"模块不存在"与"模块存在但导入失败"。
      `importlib.util.find_spec` 会执行父包的 `__init__.py`，
      所以这里用更保守的方式：先查 `find_spec`，再确认不是 None。

    注意：`find_spec` 对**已导入**模块返回 spec 而不重新执行；
    对不存在的模块返回 None 或抛 ModuleNotFoundError。
    """
    import importlib.util

    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, AttributeError, ValueError):
        return False
    return spec is not None


def get_parser_adapter() -> DocumentParserPort:
    """获取当前生效的解析器适配器（接队员 B 的**真实**解析模块）。

    ★ 阶段六集成修复（原实现与实际 B 接口不符）：

      原实现假设 B 的 `app.parsers.registry` 提供 `get_parser()` 工厂函数，
      但 B 的**实际公开接口**是三个模块级函数：

        - `parse_bytes(data: bytes, file_name: str, *, max_bytes=...) -> ParsedDocument`
        - `parse_file(path: str | Path, *, max_bytes=..., encoding=None) -> ParsedDocument`
        - `parse(path, **kwargs)`（`parse_file` 的别名）

      B **没有** `get_parser`，也**没有** `BaseParser` 继承体系可供 A 复用。
      原实现因此必然抛 `ParserInitializationError`，导致真实解析永远不可用。

      **修复**：直接按 B 的真实入口构造 `BParserAdapter`（`parser_adapter.py`），
      不再要求 B 提供 A 期望的工厂函数——**不强迫 B 改写自己的公开接口**。

    ★ 异常分级（保持原有语义，不退化）：

      | 情况 | 结果 | HTTP |
      | --- | --- | --- |
      | 模块不存在（B 未合入） | `NullParserAdapter` | 501 |
      | 模块存在但导入失败（依赖缺失） | `ParserInitializationError` | 500 |
      | 模块存在但三个入口都缺失 | `ParserInitializationError` | 500 |

    ★ 真实模块存在时**绝不**静默退回 `NullParserAdapter`：
      否则"解析能力未就绪"会被误报为"B 尚未实现"，掩盖真实故障。
    """
    module_name = "app.parsers.registry"

    # 第一步：模块文件是否存在？不存在 = B 尚未合入，属正常状态。
    if not _module_exists(module_name):
        logger.debug("解析器模块 %s 不存在，使用未实现占位", module_name)
        return NullParserAdapter()

    # 第二步：模块存在，导入。此处失败是**真实故障**，必须暴露。
    #
    # ★ 用 `importlib.import_module` 而非 `from app.parsers import registry`：
    #   后者会走"包属性访问"路径，在 `app.parsers` 已被导入时**不经过**
    #   `sys.modules` 查找，导致测试无法通过替换 `sys.modules` 注入故障，
    #   也让"模块导入失败"这一分支在生产中难以被可靠捕获。
    import importlib

    try:
        registry_module = importlib.import_module(module_name)
    except ImportError as exc:
        # 模块文件在，但内部 import 失败（依赖缺失 / 循环导入）
        logger.exception("解析器模块存在但导入失败（可能是依赖缺失）")
        raise ParserInitializationError(
            "文档解析模块导入失败，请检查依赖是否安装完整",
            details={"module": module_name, "reason": "import_error"},
        ) from exc
    except Exception as exc:
        # 模块顶层代码抛异常（语法错误 / 初始化逻辑错误）
        logger.exception("解析器模块导入时抛出异常")
        raise ParserInitializationError(
            "文档解析模块加载失败",
            details={"module": module_name, "reason": "load_error"},
        ) from exc

    # 第三步：按 B 的真实公开接口选择入口。
    #   ★ 优先 `parse_bytes`：内容寻址存储的文件**没有扩展名**，
    #     必须显式传入原始文件名，否则无法判定格式（见集成报告"无扩展名解析"）。
    #   ★ 其次 `parse_file`（依赖路径名推断格式，仅适用于有扩展名的路径）。
    #   ★ 再次 `parse`（parse_file 的别名）。
    entry_names = ("parse_bytes", "parse_file", "parse")
    available = [name for name in entry_names if callable(getattr(registry_module, name, None))]
    if not available:
        logger.error("解析器模块 %s 未提供任何可用解析入口", module_name)
        raise ParserInitializationError(
            "文档解析模块接口不完整（缺少 parse_bytes / parse_file / parse）",
            details={
                "module": module_name,
                "reason": "missing_parse_entry",
                "expected": list(entry_names),
            },
        )

    # 第四步：构造适配器（延迟导入避免循环依赖）。
    from app.services.parser_adapter import BParserAdapter

    parser_version = getattr(registry_module, "PARSER_VERSION", None) or "b-registry"
    adapter = BParserAdapter(
        registry_module,
        fallback_version=str(parser_version),
        entries=tuple(available),
    )

    # 第五步：校验构造结果（★ 不静默退回占位）。
    if adapter is None:
        logger.error("解析器适配器构造返回 None")
        raise ParserInitializationError(
            "文档解析模块未返回解析器实例",
            details={"module": module_name, "reason": "returned_none"},
        )
    if not isinstance(adapter, DocumentParserPort):
        logger.error("解析器适配器不满足 DocumentParserPort 协议")
        raise ParserInitializationError(
            "文档解析模块返回的对象不满足接口约定",
            details={
                "module": module_name,
                "reason": "protocol_mismatch",
                "type": type(adapter).__name__,
            },
        )

    logger.debug("解析器适配器就绪：entries=%s version=%s", available, parser_version)
    return adapter


__all__ = [
    "ATOMIC_PARAGRAPH_KINDS",
    "DocumentParserPort",
    "NullParserAdapter",
    "ParagraphKind",
    "ParsedDocument",
    "ParsedParagraph",
    "ParsedWarning",
    "ParserInitializationError",
    "ParserUnavailableError",
    "get_parser_adapter",
]
