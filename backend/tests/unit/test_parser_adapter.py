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

        # ★ 阶段六集成后 `app.parsers.registry` 已在 `sys.modules` 缓存，
        #   拦截 `builtins.__import__` 不再生效（模块直接从缓存返回）。
        #   改为把 `sys.modules["app.parsers.registry"]` 换成一个
        #   访问属性即抛 ImportError 的代理对象——模拟"模块内部 import 失败"。

        class _BrokenModule:
            """任何属性访问都抛 ImportError，模拟依赖缺失。"""

            def __getattr__(self, name: str) -> Any:
                raise ImportError(f"模拟依赖缺失：{name}")

        monkeypatch.setitem(sys.modules, "app.parsers.registry", _BrokenModule())

        with pytest.raises(ParserInitializationError) as excinfo:
            parsing_port.get_parser_adapter()
        assert excinfo.value.code == "PARSER_INIT_FAILED"
        assert excinfo.value.http_status == 500
        assert "import_error" in str(excinfo.value.details)

    def test_missing_all_entries_raises_init_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 模块存在但三个入口全缺失 → 初始化失败（不得静默退回占位）。

        ★ 阶段六集成修复后，A 不再要求 B 提供 `get_parser()` 工厂，
          而是直接使用 B 的真实公开入口 `parse_bytes` / `parse_file` / `parse`。
          因此"接口不完整"的判定条件变为"三个入口都不存在"。

        ★ 测试策略：不注入假模块（`app.parsers.__init__` 会 re-export 真实符号，
          注入空模块会先在包初始化阶段失败，测不到目标分支）。
          改为直接对真实 registry 模块打补丁，临时移除三个入口。
        """
        import app.parsers.registry as real_registry
        from app.services import parsing_port

        monkeypatch.setattr(parsing_port, "_module_exists", lambda name: True)

        # 临时移除三个解析入口（monkeypatch 会自动恢复）
        for entry in ("parse_bytes", "parse_file", "parse"):
            monkeypatch.delattr(real_registry, entry, raising=False)

        with pytest.raises(ParserInitializationError) as excinfo:
            parsing_port.get_parser_adapter()
        assert "missing_parse_entry" in str(excinfo.value.details)

    def test_real_registry_returns_adapter(self) -> None:
        """★ 真实 B 模块存在时，必须返回可用的适配器（不得返回占位）。

        ★ 这是集成后的核心断言：真实解析模块已合入，
          `get_parser_adapter()` 必须真正接上它。
        """
        from app.services import parsing_port

        adapter = parsing_port.get_parser_adapter()
        assert not isinstance(adapter, NullParserAdapter), (
            "真实解析模块已合入，不得静默退回 NullParserAdapter"
        )
        assert isinstance(adapter, parsing_port.DocumentParserPort)
        assert adapter.version

    def test_adapter_uses_real_b_entries(self) -> None:
        """★ 适配器必须记录 B 的真实可用入口。"""
        from app.services import parsing_port

        adapter = parsing_port.get_parser_adapter()
        entries = getattr(adapter, "_entries", ())
        assert "parse_bytes" in entries, "B 提供 parse_bytes，适配器应优先使用它"

    def test_parse_bytes_called_with_file_name(self, tmp_path: Any) -> None:
        """★ 无扩展名路径必须用 `parse_bytes(data, file_name)` 并显式传文件名。

        ★ 这是集成时发现的真实缺陷：内容寻址存储的路径没有扩展名，
          只传路径会让 B 的 `detect_file_type` 失败。
        """
        from app.services.parser_adapter import BParserAdapter

        calls: list[tuple[bytes, str]] = []

        class Registry:
            @staticmethod
            def parse_bytes(data: bytes, file_name: str, **_: Any) -> FakeDocument:
                calls.append((data, file_name))
                return FakeDocument()

        adapter = BParserAdapter(Registry(), entries=("parse_bytes",))
        stored = tmp_path / "cfa3189e4b2d"  # 无扩展名，模拟内容寻址路径
        stored.write_bytes(b"%PDF-1.4 fake")

        adapter.parse(stored, ext="pdf", file_name="真实讲义.pdf")

        assert len(calls) == 1
        data, name = calls[0]
        assert data == b"%PDF-1.4 fake"
        assert name == "真实讲义.pdf", "必须传原始文件名，而不是 SHA 存储名"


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
    """★ 确保 B 的模块是**真实实现**，而非测试或服务层伪造的桩。

    ★ 阶段六集成后的语义变化：
      集成前，这两个模块**不存在**，测试断言"不存在"以证明没有造假。
      集成后，B 的真实模块已合入，断言必须反转：
      检查它们**存在且是真实实现**（有实际代码、导出真实入口），
      而不是空壳或桩。
    """

    def test_parsers_registry_is_real(self) -> None:
        """`app/parsers/registry.py` 必须是 B 的真实实现（非空壳桩）。"""
        from pathlib import Path

        import app.parsers.registry as registry

        path = Path(registry.__file__)
        assert path.exists(), "B 的 registry 模块应已合入"
        assert path.stat().st_size > 2000, "registry 不应是空壳桩"

        # 真实入口必须存在且可调用
        for entry in ("parse_bytes", "parse_file", "parse", "detect_file_type"):
            assert callable(getattr(registry, entry, None)), f"缺少真实入口 {entry}"

        # 真实实现应有解析器类
        assert hasattr(registry, "PdfParser")
        assert hasattr(registry, "DocxParser")
        assert hasattr(registry, "MarkdownParser")
        assert hasattr(registry, "TextParser")

    def test_chunker_is_real(self) -> None:
        """`app/rag/chunking/chunker.py` 必须是 B 的真实实现（非空壳桩）。"""
        from pathlib import Path

        import app.rag.chunking.chunker as chunker

        path = Path(chunker.__file__)
        assert path.exists(), "B 的 chunker 模块应已合入"
        assert path.stat().st_size > 5000, "chunker 不应是空壳桩"

        assert callable(getattr(chunker, "chunk_document", None))
        assert callable(getattr(chunker, "make_chunk_id", None))
        assert hasattr(chunker, "ChunkConfig")

    def test_chunker_not_duplicated_in_services(self) -> None:
        """★ 服务层不得另建一套分块算法（避免两套算法并行）。"""
        from pathlib import Path

        services_dir = Path(__file__).resolve().parents[2] / "app" / "services"
        # 服务层只允许"调用"分块器，不允许定义 `chunk_document` 实现
        for py_file in services_dir.glob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            assert "def chunk_document(" not in text, (
                f"{py_file.name} 定义了 chunk_document，与 B 的分块器重复"
            )

    def test_parsed_document_defaults(self) -> None:
        """`ParsedDocument` 默认值符合契约（空列表、None、0、unknown）。"""
        doc = ParsedDocument()
        assert doc.paragraphs == []
        assert doc.page_count is None
        assert doc.parser_version == "unknown"
        assert doc.char_count == 0
        assert doc.warnings == []
        assert doc.is_empty is True
