"""文档解析公共类型与异常定义。

本模块只依赖标准库，不依赖数据库、FastAPI、向量库或大模型。
所有解析器统一返回 :class:`ParsedDocument`，异常均带可识别的 ``code``。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

FileType = Literal["pdf", "docx", "md", "txt"]
ParagraphKind = Literal["text", "heading", "list", "quote", "code", "table"]
DocumentStatus = Literal["ok", "warning"]


class ParseError(Exception):
    """解析异常基类，所有子类都携带稳定错误码。"""

    code: str = "PARSE_FAILED"
    http_status: int = 422

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        page: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.page = page
        if code is not None:
            self.code = code

    def to_dict(self) -> dict[str, Any]:
        """转换为可序列化的错误结构。"""
        data: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.page is not None:
            data["page"] = self.page
        return data


class UnsupportedFormatError(ParseError):
    """不支持的文件格式。"""

    code = "UNSUPPORTED_FORMAT"
    http_status = 415


class FileTooLargeError(ParseError):
    """文件超过大小限制。"""

    code = "FILE_TOO_LARGE"
    http_status = 413


class ParseEncryptedError(ParseError):
    """加密 PDF 无法解析。"""

    code = "PARSE_ENCRYPTED"


class ParseNoTextLayerError(ParseError):
    """无文本层（疑似扫描件或图片型 PDF）。"""

    code = "PARSE_NO_TEXT_LAYER"


class ParseEncodingError(ParseError):
    """文本文件无法可靠解码。"""

    code = "PARSE_ENCODING_ERROR"


class ParseBinaryError(ParseError):
    """扩展名为文本但内容是二进制文件。"""

    code = "BINARY_CONTENT"


class ParseEmptyError(ParseError):
    """空文件或清洗后无任何内容。"""

    code = "EMPTY_FILE"


class ParseFormatMismatchError(ParseError):
    """文件扩展名与内容魔数不匹配。"""

    code = "FORMAT_MISMATCH"


class ParseFailedError(ParseError):
    """解析失败（损坏文件等）。"""

    code = "PARSE_FAILED"


@dataclass
class ParsedParagraph:
    """解析得到的结构化段落。"""

    text: str
    para_index: int = 0
    page: int | None = None
    section: str | None = None
    kind: ParagraphKind = "text"
    level: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    char_offset_start: int | None = None
    char_offset_end: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    cell_index: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def page_start(self) -> int | None:
        """页码别名（与数据库 chunks.page_start 命名一致）。"""
        return self.page


@dataclass
class ParsedWarning:
    """解析警告（不阻断解析，但必须显式返回）。"""

    code: str
    message: str
    page: int | None = None


@dataclass
class ParsedDocument:
    """统一解析结果。"""

    file_type: FileType
    file_name: str
    paragraphs: list[ParsedParagraph] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[ParsedWarning] = field(default_factory=list)
    status: DocumentStatus = "ok"

    def __post_init__(self) -> None:
        if self.warnings and self.status == "ok":
            self.status = "warning"

    @property
    def text(self) -> str:
        """按段落拼接的全文（段落间以两个换行分隔）。"""
        return "\n\n".join(paragraph.text for paragraph in self.paragraphs)

    @property
    def page_count(self) -> int | None:
        """页数（仅 PDF 有可靠页数）。"""
        value = self.metadata.get("page_count")
        return value if isinstance(value, int) else None

    @property
    def parser_version(self) -> str | None:
        """解析器版本。"""
        value = self.metadata.get("parser_version")
        return value if isinstance(value, str) else None


class BaseParser(ABC):
    """解析器抽象基类。"""

    parser_version: str = ""

    @abstractmethod
    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument:
        """解析文件字节并返回统一结果。"""


def finalize_paragraphs(paragraphs: list[ParsedParagraph]) -> list[ParsedParagraph]:
    """分配段落序号与全文（'\\n\\n' 拼接）字符偏移。"""
    offset = 0
    for index, paragraph in enumerate(paragraphs):
        paragraph.para_index = index
        paragraph.char_offset_start = offset
        paragraph.char_offset_end = offset + len(paragraph.text)
        offset = paragraph.char_offset_end + 2
    return paragraphs


def normalize_offsets(paragraphs: list[ParsedParagraph]) -> None:
    """重新计算段落序号与字符偏移（原地修改）。"""
    finalize_paragraphs(paragraphs)
