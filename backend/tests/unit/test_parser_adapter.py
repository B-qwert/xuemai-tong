"""阶段六解析适配器测试（★ 使用测试替身，不依赖 B 的真实代码）。

## 为什么用替身

队员 B 的解析器尚未进入本分支。本轮可以：
- 实现适配器边界 ✅
- 用测试替身验证字段映射与异常分级 ✅

但**不得**创建 B 模块的假实现（例如往 `app/parsers/` 写假 `registry.py`），
那会污染工作区并让人误以为"解析器已接入"。

因此本文件用**局部替身对象**（不写入 `app/parsers/`）验证适配层。

## 覆盖点

1. 字段映射：`page` → `page_no`、`section` → `section_path`、
   `kind in (code,table)` → `is_atomic`
2. 原始字段保全：`kind`/`line_*`/`char_offset_*`/`table_*`/`extra` 不丢失
3. `char_count` 口径：`len(full_text)`
4. `warnings` 结构化转换（`ParsedWarning` → 文本，保留 code 与 page）
5. ext 规范化：带点/大写/别名 → 小写无点
6. 模块缺失 vs 初始化失败**必须区分**
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

import pytest
from app.services.parser_adapter import (
    BParserAdapter,
    adapt_document,
    normalize_ext,
    wrap,
)
from app.services.parsing_port import (
    DocumentParserPort,
    NullParserAdapter,
    ParsedDocument,
    ParserInitializationError,
    ParserUnavailableError,
    get_parser_adapter,
)

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 测试替身：模拟队员 B 的实际数据结构
# ---------------------------------------------------------------------------


@dataclass
class FakeWarning:
    """模拟 B 的 ParsedWarning（含 code/message/page）。"""

    code: str
    message: str
    page: int | None = None


@dataclass
class FakeParagraph:
    """模拟 B 的 ParsedParagraph（字段名与 B 一致）。"""

    text: str
    page: int | None = None
    section: str | None = None
    para_index: int = 0
    kind: str = "text"
    level: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    char_offset_start: int | None = None
    char_offset_end: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    cell_index: int | None = None
    extra: dict[str, object] = field(default_factory=dict)


@dataclass
class FakeDocument:
    """模拟 B 的 ParsedDocument（注意：**没有** char_count 字段）。"""

    paragraphs: list[FakeParagraph] = field(default_factory=list)
    file_type: str = "pdf"
    file_name: str = "x.pdf"
    metadata: dict[str, object] = field(default_factory=dict)
    status: str = "ok"
    warnings: list[FakeWarning] = field(default_factory=list)
    text: str | None = None

    @property
    def page_count(self) -> int | None:
        pages = [p.page for p in self.paragraphs if p.page is not None]
        return max(pages) if pages else None

    @property
    def parser_version(self) -> str:
        return "fake-b-v1"


class FakeBParser:
    """模拟 B 的解析器（提供 parse_file 入口）。"""

    version = "fake-b-v1"

    def __init__(self, document: FakeDocument) -> None:
        self._document = document
        self.calls: list[str] = []

    def parse_file(self, path: str | Any, **kwargs: Any) -> FakeDocument:
        self.calls.append("parse_file")
        return self._document

    def parse(self, path: str | Any, *, ext: str = "pdf", **kwargs: Any) -> FakeDocument:
        """端口协议要求的 `parse`（B 的真实实现也有，只是服务层优先用 parse_file）。"""
        self.calls.append("parse")
        return self._document


# ---------------------------------------------------------------------------
# ext 规范化
# ---------------------------------------------------------------------------


class TestNormalizeExt:
    """扩展名规范化（服务层统一口径）。"""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("pdf", "pdf"),
            (".pdf", "pdf"),
            (".PDF", "pdf"),
            ("PDF", "pdf"),
            ("Docx", "docx"),
            ("markdown", "md"),
            (".md", "md"),
            ("text", "txt"),
            ("  .TXT  ", "txt"),
        ],
    )
    def test_normalizes(self, raw: str, expected: str) -> None:
        """带点、大写、别名、空白都能规范化为小写无点。"""
        assert normalize_ext(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "exe", "doc", "html"])
    def test_rejects_unsupported(self, raw: str | None) -> None:
        """不支持的扩展名必须拒绝（不静默放行）。"""
        with pytest.raises(ValueError):
            normalize_ext(raw)


# ---------------------------------------------------------------------------
# 字段映射
# ---------------------------------------------------------------------------


class TestFieldMapping:
    """B 字段 → 端口字段的映射规则。"""

    def test_page_maps_to_page_no(self) -> None:
        """`page` → `page_no`（B 已是 1 基）。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", page=3)])
        result = adapt_document(raw).document
        assert result.paragraphs[0].page_no == 3

    def test_zero_page_becomes_none(self) -> None:
        """页码 0 无效（1 基），应转为 None，不伪造。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", page=0)])
        result = adapt_document(raw).document
        assert result.paragraphs[0].page_no is None

    def test_section_maps_to_section_path(self) -> None:
        """`section` → `section_path`。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", section="第1章 > 1.1")])
        result = adapt_document(raw).document
        assert result.paragraphs[0].section_path == "第1章 > 1.1"

    def test_para_index_preserved(self) -> None:
        """`para_index` 直接保留。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", para_index=7)])
        result = adapt_document(raw).document
        assert result.paragraphs[0].para_index == 7

    @pytest.mark.parametrize(
        ("kind", "expected"),
        [
            ("code", True),
            ("table", True),
            ("text", False),
            ("heading", False),
            ("list", False),
        ],
    )
    def test_kind_derives_is_atomic(self, kind: str, expected: bool) -> None:
        """`kind in (code, table)` → `is_atomic=True`。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", kind=kind)])
        result = adapt_document(raw).document
        assert result.paragraphs[0].is_atomic is expected

    def test_explicit_is_atomic_wins(self) -> None:
        """若 B 显式提供 `is_atomic`，优先采用 B 的判断。"""
        para = FakeParagraph(text="a", kind="text")
        para.__dict__["is_atomic"] = True  # 模拟 B 显式字段
        raw = FakeDocument(paragraphs=[para])
        result = adapt_document(raw).document
        assert result.paragraphs[0].is_atomic is True


class TestOriginalFieldsPreserved:
    """★ 原始字段不得因转换而丢失（分块与引用定位需要）。"""

    def test_all_original_fields_kept(self) -> None:
        """kind/level/line/offset/table/extra 全部保留。"""
        para = FakeParagraph(
            text="code line",
            page=2,
            section="附录",
            para_index=5,
            kind="code",
            level=3,
            line_start=10,
            line_end=12,
            char_offset_start=100,
            char_offset_end=109,
            table_index=1,
            row_index=2,
            cell_index=3,
            extra={"lang": "python"},
        )
        result = adapt_document(FakeDocument(paragraphs=[para])).document
        mapped = result.paragraphs[0]

        assert mapped.kind == "code"
        assert mapped.level == 3
        assert mapped.line_start == 10
        assert mapped.line_end == 12
        assert mapped.char_offset_start == 100
        assert mapped.char_offset_end == 109
        assert mapped.table_index == 1
        assert mapped.row_index == 2
        assert mapped.cell_index == 3
        assert mapped.extra == {"lang": "python"}

    def test_document_original_fields_kept(self) -> None:
        """文档级原始字段（file_type/file_name/metadata/status/text）保留。"""
        raw = FakeDocument(
            paragraphs=[FakeParagraph(text="hello")],
            file_type="pdf",
            file_name="讲义.pdf",
            metadata={"author": "张三"},
            status="ok",
            text="hello",
        )
        result = adapt_document(raw).document
        assert result.file_type == "pdf"
        assert result.file_name == "讲义.pdf"
        assert result.metadata == {"author": "张三"}
        assert result.status == "ok"
        assert result.text == "hello"


class TestCharCount:
    """`char_count` 计算口径（B 没有该字段，服务层必须明确计算）。"""

    def test_uses_text_when_provided(self) -> None:
        """优先用 B 的 `text` 长度。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="abc")], text="abcdefgh")
        result = adapt_document(raw).document
        assert result.char_count == 8

    def test_joins_paragraphs_when_text_missing(self) -> None:
        """无 `text` 时按段落拼接（单换行），长度与拼接结果一致。"""
        raw = FakeDocument(
            paragraphs=[
                FakeParagraph(text="abc"),
                FakeParagraph(text="de"),
            ],
            text=None,
        )
        result = adapt_document(raw).document
        assert result.full_text == "abc\nde"
        assert result.char_count == 6

    def test_counts_characters_not_bytes(self) -> None:
        """★ 口径是 Python 字符数，不是 UTF-8 字节数。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="中文")], text="中文")
        result = adapt_document(raw).document
        assert result.char_count == 2  # 不是 6
        assert len("中文".encode()) == 6


class TestWarnings:
    """告警转换（结构化 → 文本，保留 code 与 page）。"""

    def test_structured_warning_keeps_code_and_page(self) -> None:
        """`ParsedWarning` 的 code 与 page 必须体现在文本中。"""
        raw = FakeDocument(
            paragraphs=[FakeParagraph(text="a")],
            warnings=[FakeWarning(code="layout_risk", message="疑似分栏", page=4)],
        )
        result = adapt_document(raw).document
        assert len(result.warnings) == 1
        assert "layout_risk" in result.warnings[0]
        assert "page=4" in result.warnings[0]

    def test_plain_string_warning_preserved(self) -> None:
        """纯字符串告警原样保留（兼容旧格式）。"""
        raw = FakeDocument(
            paragraphs=[FakeParagraph(text="a")],
            warnings=["简单告警"],
        )
        result = adapt_document(raw).document
        assert result.warnings == ["简单告警"]

    def test_empty_warnings(self) -> None:
        """无告警时为空列表。"""
        result = adapt_document(FakeDocument(paragraphs=[FakeParagraph(text="a")])).document
        assert result.warnings == []


class TestPageCount:
    """页数推断。"""

    def test_from_property(self) -> None:
        """优先用 B 的 `page_count`。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", page=5)])
        result = adapt_document(raw).document
        assert result.page_count == 5

    def test_none_when_no_pages(self) -> None:
        """无页码格式（DOCX/MD/TXT）→ None，不伪造。"""
        raw = FakeDocument(paragraphs=[FakeParagraph(text="a", page=None)])
        result = adapt_document(raw).document
        assert result.page_count is None


# ---------------------------------------------------------------------------
# 适配器包装
# ---------------------------------------------------------------------------


class TestBParserAdapter:
    """`BParserAdapter` 的入口选择与协议满足。"""

    def test_satisfies_port_protocol(self) -> None:
        """包装后必须满足 `DocumentParserPort`。"""
        adapter = BParserAdapter(FakeBParser(FakeDocument()))
        assert isinstance(adapter, DocumentParserPort)

    def test_uses_parse_file_entry(self, tmp_path: Any) -> None:
        """优先用 `parse_file`（内容寻址路径无扩展名，需内容嗅探）。"""
        parser = FakeBParser(FakeDocument(paragraphs=[FakeParagraph(text="a")]))
        adapter = BParserAdapter(parser)
        source = tmp_path / "no_extension_file"
        source.write_bytes(b"x")

        adapter.parse(source, ext="pdf")
        assert parser.calls == ["parse_file"]

    def test_version_from_parser(self) -> None:
        """版本标识取自 B 的 `version`。"""
        adapter = BParserAdapter(FakeBParser(FakeDocument()))
        assert adapter.version == "fake-b-v1"

    def test_wrap_avoids_double_wrapping(self) -> None:
        """已满足协议的对象不重复包装。"""
        already = NullParserAdapter()
        assert wrap(already) is already

    def test_wrap_none_raises(self) -> None:
        """传入 None 必须抛初始化错误，不得静默降级。"""
        with pytest.raises(ParserInitializationError):
            wrap(None)


# ---------------------------------------------------------------------------
# 异常分级（★ 核心：模块缺失 vs 初始化失败）
# ---------------------------------------------------------------------------


class TestParserDiscovery:
    """解析器自动发现：必须区分"未接入"与"坏了"。"""

    def test_missing_module_returns_null_adapter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """模块不存在 → `NullParserAdapter`（501，正确语义）。"""
        # ★ patch 目标是 `parsing_port` 内的 `_module_exists`（`get_parser_adapter` 在那）
        from app.services import parsing_port

        monkeypatch.setattr(parsing_port, "_module_exists", lambda name: False)
        adapter = get_parser_adapter()
        assert isinstance(adapter, NullParserAdapter)

    def test_null_adapter_raises_unavailable(self, tmp_path: Any) -> None:
        """占位实现必须抛 `PARSER_UNAVAILABLE`（501），不得伪造成功。"""
        adapter = NullParserAdapter()
        with pytest.raises(ParserUnavailableError) as excinfo:
            adapter.parse(tmp_path / "x.pdf", ext="pdf")
        assert excinfo.value.code == "PARSER_UNAVAILABLE"
        assert excinfo.value.http_status == 501

    def test_import_error_raises_init_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 模块存在但导入失败 → `PARSER_INIT_FAILED`（500），不得降级为 501。"""
        from app.services import parsing_port

        monkeypatch.setattr(parsing_port, "_module_exists", lambda name: True)

        broken = ModuleType("app.parsers.registry")
        # 模拟导入时抛 ImportError：通过 sys.modules 注入一个会抛异常的模块不可行，
        # 改为让 import 语句失败——用 meta path 拦截。
        import builtins

        real_import = builtins.__import__

        def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "app.parsers.registry":
                raise ImportError("模拟依赖缺失")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        with pytest.raises(ParserInitializationError) as excinfo:
            parsing_port.get_parser_adapter()
        assert excinfo.value.code == "PARSER_INIT_FAILED"
        assert excinfo.value.http_status == 500
        assert broken is not None  # 仅避免未使用告警

    def test_returns_none_raises_init_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ `get_parser()` 返回 None → 初始化失败（原实现会静默返回 None）。"""
        from app.services import parsing_port

        monkeypatch.setattr(parsing_port, "_module_exists", lambda name: True)

        fake_registry = ModuleType("app.parsers.registry")
        fake_registry.get_parser = lambda: None  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "app.parsers.registry", fake_registry)

        with pytest.raises(ParserInitializationError) as excinfo:
            parsing_port.get_parser_adapter()
        assert "returned_none" in str(excinfo.value.details)

    def test_protocol_mismatch_raises_init_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 返回对象不满足协议 → 初始化失败。"""
        from app.services import parsing_port

        monkeypatch.setattr(parsing_port, "_module_exists", lambda name: True)

        fake_registry = ModuleType("app.parsers.registry")
        fake_registry.get_parser = lambda: object()  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "app.parsers.registry", fake_registry)

        with pytest.raises(ParserInitializationError) as excinfo:
            parsing_port.get_parser_adapter()
        assert "protocol_mismatch" in str(excinfo.value.details)

    def test_valid_parser_returned(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """返回满足协议的对象 → 直接使用。"""
        from app.services import parsing_port

        monkeypatch.setattr(parsing_port, "_module_exists", lambda name: True)

        fake_registry = ModuleType("app.parsers.registry")
        parser = FakeBParser(FakeDocument())
        fake_registry.get_parser = lambda: parser  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "app.parsers.registry", fake_registry)

        assert parsing_port.get_parser_adapter() is parser


class TestAdaptDocumentEdgeCases:
    """异常输入的处理。"""

    def test_missing_both_paragraphs_and_text_raises(self) -> None:
        """既无 paragraphs 也无 text → 初始化错误（不伪造空文档）。"""

        class Empty:
            pass

        with pytest.raises(ParserInitializationError):
            adapt_document(Empty())

    def test_dict_style_document_supported(self) -> None:
        """B 若返回 dict 也能适配。"""
        raw = {
            "paragraphs": [{"text": "a", "page": 1, "section": "s", "para_index": 0}],
            "text": "a",
            "file_type": "pdf",
        }
        result = adapt_document(raw).document
        assert result.paragraphs[0].page_no == 1
        assert result.char_count == 1

    def test_empty_document_is_empty(self) -> None:
        """空段落列表 → `is_empty=True`。"""
        result = adapt_document(FakeDocument(paragraphs=[])).document
        assert result.is_empty is True

    def test_whitespace_only_is_empty(self) -> None:
        """只有空白 → `is_empty=True`（不当作有内容）。"""
        result = adapt_document(FakeDocument(paragraphs=[FakeParagraph(text="   ")])).document
        assert result.is_empty is True


class TestNoFakeImplementation:
    """★ 确保测试没有污染工作区（不创建 B 的假模块）。"""

    def test_parsers_registry_not_created(self) -> None:
        """`app/parsers/registry.py` 不应因测试而存在。"""
        from pathlib import Path

        import app.parsers

        registry = Path(app.parsers.__file__).parent / "registry.py"
        assert not registry.exists(), "测试不得创建 B 模块的假实现"

    def test_chunker_not_created(self) -> None:
        """`app/rag/chunking/chunker.py` 不应因测试而存在。"""
        from pathlib import Path

        import app.rag.chunking

        chunker = Path(app.rag.chunking.__file__).parent / "chunker.py"
        assert not chunker.exists(), "测试不得创建 B 模块的假实现"

    def test_parsed_document_defaults(self) -> None:
        """`ParsedDocument` 默认值符合契约（空列表、None、0、unknown）。"""
        doc = ParsedDocument()
        assert doc.paragraphs == []
        assert doc.page_count is None
        assert doc.parser_version == "unknown"
        assert doc.char_count == 0
        assert doc.warnings == []
        assert doc.is_empty is True
