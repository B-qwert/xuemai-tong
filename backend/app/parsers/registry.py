"""统一资料解析入口（对应设计文档 04 §2.1~§2.3、09 目录结构）。

- ``parse_bytes`` / ``parse_file`` / ``parse`` 按扩展名选择对应解析器。
- 不依赖数据库、FastAPI 路由、ChromaDB 或真实大模型，可独立调用与测试。
- 校验：扩展名白名单、魔数、空文件、大小上限；错误均抛带错误码的 ParseError 子类。
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.parsers.base import (
    BaseParser,
    FileTooLargeError,
    FileType,
    ParseBinaryError,
    ParsedDocument,
    ParsedParagraph,
    ParsedWarning,
    ParseEmptyError,
    ParseEncodingError,
    ParseEncryptedError,
    ParseError,
    ParseFailedError,
    ParseFormatMismatchError,
    ParseNoTextLayerError,
    UnsupportedFormatError,
)
from app.parsers.cleaner import (
    CleanedDocument,
    CleaningStats,
    CleanResult,
    clean_document,
    clean_paragraph,
    clean_text,
    detect_repeated_page_lines,
    is_page_number_line,
    strip_page_noise,
)
from app.parsers.docx_parser import DocxParser
from app.parsers.markdown_parser import MarkdownParser
from app.parsers.pdf_parser import PdfParser
from app.parsers.text_parser import TextParser

logger = logging.getLogger(__name__)

#: 默认最大文件大小（字节），对应设计文档 MAX_UPLOAD_MB 默认 50
DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024

#: 支持扩展名 → 统一文件类型
EXTENSION_TO_TYPE: dict[str, FileType] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "md",
    ".markdown": "md",
    ".txt": "txt",
}

_PDF_MAGIC = b"%PDF"
_ZIP_MAGIC = b"PK\x03\x04"


def normalize_extension(file_name: str) -> str:
    """返回小写扩展名（含点），无扩展名返回空字符串。"""
    return Path(file_name).suffix.lower()


def detect_file_type(file_name: str) -> FileType:
    """按扩展名识别文件类型；不支持则抛出 UnsupportedFormatError。"""
    ext = normalize_extension(file_name)
    file_type = EXTENSION_TO_TYPE.get(ext)
    if file_type is None:
        raise UnsupportedFormatError(
            f"不支持的文件格式：{ext or '(无扩展名)'}；支持 .pdf / .docx / .md / .markdown / .txt"
        )
    return file_type


def _check_magic(file_type: FileType, data: bytes, file_name: str) -> None:
    """按格式校验魔数，不匹配抛出 ParseFormatMismatchError。"""
    if file_type == "pdf":
        if not data.lstrip()[: len(_PDF_MAGIC)] == _PDF_MAGIC:
            raise ParseFormatMismatchError("文件扩展名为 PDF，但内容缺少 %PDF 魔数")
    elif file_type == "docx" and not data.startswith(_ZIP_MAGIC):
        raise ParseFormatMismatchError("文件扩展名为 DOCX，但内容不是 ZIP 格式")
    del file_name


def _select_parser(file_type: FileType) -> BaseParser:
    if file_type == "pdf":
        return PdfParser()
    if file_type == "docx":
        return DocxParser()
    if file_type == "md":
        return MarkdownParser()
    if file_type == "txt":
        return TextParser()
    raise UnsupportedFormatError(f"不支持的文件类型：{file_type}")


def parse_bytes(
    data: bytes,
    file_name: str,
    *,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> ParsedDocument:
    """解析内存中的文件字节。

    Args:
        data: 文件完整字节内容。
        file_name: 用于识别格式并记录在结果中的原始文件名（不参与路径拼接）。
        max_bytes: 允许的最大字节数，默认 50 MB；超过抛 :class:`FileTooLargeError`。
    """
    if data is None:
        raise ParseFailedError("未提供文件内容")
    file_type = detect_file_type(file_name)
    if len(data) == 0:
        raise ParseEmptyError("文件为空（0 字节）")
    if len(data) > max_bytes:
        raise FileTooLargeError(f"文件大小 {len(data)} 字节超过上限 {max_bytes} 字节")
    _check_magic(file_type, data, file_name)
    parser = _select_parser(file_type)
    document = parser.parse_bytes(data, file_name)
    logger.debug(
        "解析完成：type=%s file=%s paragraphs=%d warnings=%d",
        document.file_type,
        document.file_name,
        len(document.paragraphs),
        len(document.warnings),
    )
    return document


def parse_file(
    path: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
    encoding: str | None = None,
) -> ParsedDocument:
    """读取本地文件并解析。

    仅读取文件内容，不写入、不访问网络。``encoding`` 参数保留为调用方
    显式指定编码的扩展点，当前 TXT 解码由 TextParser 内部按顺序探测。
    """
    del encoding
    file_path = Path(path)
    if not file_path.is_file():
        raise ParseFailedError(f"文件不存在或不是普通文件：{file_path.name}")
    file_name = file_path.name
    file_type = detect_file_type(file_name)
    size = file_path.stat().st_size
    if size == 0:
        raise ParseEmptyError("文件为空（0 字节）")
    if size > max_bytes:
        raise FileTooLargeError(f"文件大小 {size} 字节超过上限 {max_bytes} 字节")
    data = file_path.read_bytes()
    _check_magic(file_type, data, file_name)
    parser = _select_parser(file_type)
    return parser.parse_bytes(data, file_name)


def parse(path: str | Path, **kwargs: object) -> ParsedDocument:
    """``parse_file`` 的别名，对应任务卡 T-301 的 ``parse(path) -> ParsedDocument``。"""
    return parse_file(path, **kwargs)  # type: ignore[arg-type]


class ParserRegistry:
    """按文件类型/扩展名选择解析器的注册表。"""

    def __init__(self) -> None:
        self._parsers: dict[FileType, BaseParser] = {}

    @classmethod
    def default(cls) -> ParserRegistry:
        registry = cls()
        registry.register("pdf", PdfParser())
        registry.register("docx", DocxParser())
        registry.register("md", MarkdownParser())
        registry.register("txt", TextParser())
        return registry

    def register(self, file_type: FileType, parser: BaseParser) -> None:
        """注册某类型的解析器。"""
        self._parsers[file_type] = parser

    def get(self, file_type: FileType) -> BaseParser:
        """获取解析器；未注册则抛 UnsupportedFormatError。"""
        parser = self._parsers.get(file_type)
        if parser is None:
            raise UnsupportedFormatError(f"未注册的文件类型：{file_type}")
        return parser

    def parser_for(self, file_name: str) -> BaseParser:
        """按文件名扩展名返回解析器。"""
        return self.get(detect_file_type(file_name))

    def parse_bytes(self, data: bytes, file_name: str) -> ParsedDocument:
        """使用对应解析器解析字节内容。"""
        file_type = detect_file_type(file_name)
        if len(data) == 0:
            raise ParseEmptyError("文件为空（0 字节）")
        _check_magic(file_type, data, file_name)
        return self.get(file_type).parse_bytes(data, file_name)

    def parse_file(self, path: str | Path) -> ParsedDocument:
        """使用对应解析器解析本地文件。"""
        file_path = Path(path)
        if not file_path.is_file():
            raise ParseFailedError(f"文件不存在或不是普通文件：{file_path.name}")
        return self.parse_bytes(file_path.read_bytes(), file_path.name)


__all__ = [
    "DEFAULT_MAX_UPLOAD_BYTES",
    "EXTENSION_TO_TYPE",
    "BaseParser",
    "CleanResult",
    "CleanedDocument",
    "CleaningStats",
    "DocxParser",
    "FileTooLargeError",
    "FileType",
    "MarkdownParser",
    "ParseBinaryError",
    "ParseEmptyError",
    "ParseEncodingError",
    "ParseEncryptedError",
    "ParseError",
    "ParseFailedError",
    "ParseFormatMismatchError",
    "ParseNoTextLayerError",
    "ParsedDocument",
    "ParsedParagraph",
    "ParsedWarning",
    "ParserRegistry",
    "PdfParser",
    "TextParser",
    "UnsupportedFormatError",
    "clean_document",
    "clean_paragraph",
    "clean_text",
    "detect_file_type",
    "detect_repeated_page_lines",
    "is_page_number_line",
    "normalize_extension",
    "parse",
    "parse_bytes",
    "parse_file",
    "strip_page_noise",
]
