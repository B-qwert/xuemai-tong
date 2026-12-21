"""工具层测试：ID 生成、时间、文件名清洗、解析端口。

覆盖（任务要求第 15 项）：
- 确定性 `chunk_id`（重复 1000 次一致）
- ULID 单调性与格式
- UTC ISO 时间格式（带 `Z`）
- 文件名清洗与路径穿越防护
- 解析端口占位实现（明确未实现，不得冒充正式解析）
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.utils.ids import (
    make_chunk_id,
    make_concept_id,
    make_prefixed_id,
    make_vector_id,
    new_ulid,
    new_uuid,
)
from app.utils.time import parse_iso, to_iso_z, utc_now, utc_now_iso

pytestmark = pytest.mark.unit


class TestChunkId:
    """确定性 chunk_id（03 §6.4 硬约束）。"""

    def test_format(self) -> None:
        """格式为 `{完整version_id}_{index:05d}_{type}`（★ 阶段六：不再截断）。"""
        chunk_id = make_chunk_id("c4e8a1b2-1111-4222-8333-444455556666", 42, "child")
        assert chunk_id == "c4e8a1b2-1111-4222-8333-444455556666_00042_child"

    def test_deterministic_1000_times(self) -> None:
        """★ 相同三元组连续 1000 次生成结果一致。"""
        results = {
            make_chunk_id("abcdef12-3456-4789-8abc-def012345678", 7, "parent") for _ in range(1000)
        }
        assert len(results) == 1

    def test_unique_across_triples(self) -> None:
        """不同三元组不碰撞。"""
        version = "abcdef12-3456-4789-8abc-def012345678"
        ids = {
            make_chunk_id(version, index, kind)
            for index in range(50)
            for kind in ("parent", "child")
        }
        assert len(ids) == 100

    def test_length_stable(self) -> None:
        """★ 长度固定 = len(version_id) + 1 + 5 + 1 + len(type)。"""
        parent_id = make_chunk_id("12345678-0000-0000-0000-000000000000", 0, "parent")
        child_id = make_chunk_id("12345678-0000-0000-0000-000000000000", 99999, "child")
        assert len(parent_id) == 36 + 1 + 5 + 1 + len("parent")
        assert len(child_id) == 36 + 1 + 5 + 1 + len("child")

    def test_no_cross_version_collision(self) -> None:
        """★ 阶段六新增：UUID 前 8 位相同的两个版本**不得**产生相同 chunk_id。

        这是原实现（截断 8 位）的真实缺陷：
          make_chunk_id("a1b2c3d4-1111-...", 0, "child")
          make_chunk_id("a1b2c3d4-2222-...", 0, "child")
        原实现都返回 "a1b2c3d4_00000_child"，而 chunks.id 是全局主键，
        后一个版本的块无法入库。
        """
        v1 = "a1b2c3d4-1111-4000-8000-000000000001"
        v2 = "a1b2c3d4-2222-4000-8000-000000000002"
        assert make_chunk_id(v1, 0, "child") != make_chunk_id(v2, 0, "child")

    def test_id_fits_column_limit(self) -> None:
        """★ 完整 version_id 的 ID 长度必须远小于列上限 200。"""
        from app.models.base import LEN_MEDIUM

        chunk_id = make_chunk_id("12345678-0000-0000-0000-000000000000", 99999, "parent")
        assert len(chunk_id) < LEN_MEDIUM
        assert len(chunk_id) == 49

    def test_no_model_or_time_dependency(self) -> None:
        """★ 不含模型信息与时间戳（换模型不影响引用）。"""
        chunk_id = make_chunk_id("12345678-0000-0000-0000-000000000000", 1, "child")
        assert "qwen" not in chunk_id.lower()
        assert "embed" not in chunk_id.lower()
        # 不含 4 位年份样式的时间戳
        assert not re.search(r"20\d{2}", chunk_id)

    def test_rejects_bad_arguments(self) -> None:
        """非法参数被拒绝。"""
        with pytest.raises(ValueError):
            make_chunk_id("short", 0, "child")
        with pytest.raises(ValueError):
            make_chunk_id("12345678-0000", -1, "child")
        with pytest.raises(ValueError):
            make_chunk_id("12345678-0000", 0, "grandchild")

    def test_vector_id_equals_chunk_id(self) -> None:
        """Chroma 向量 ID 与 chunk_id 一致（无需映射表）。"""
        chunk_id = make_chunk_id("12345678-0000-0000-0000-000000000000", 3, "child")
        assert make_vector_id(chunk_id) == chunk_id


class TestUlidAndUuid:
    """ULID 与 UUID 生成。"""

    def test_ulid_length_and_charset(self) -> None:
        """26 字符 Crockford Base32（不含 I/L/O/U）。"""
        value = new_ulid()
        assert len(value) == 26
        assert re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", value)

    def test_ulid_time_ordered(self) -> None:
        """★ 同一毫秒内按字典序递增；跨毫秒严格递增。"""
        first = new_ulid(timestamp_ms=1_700_000_000_000)
        second = new_ulid(timestamp_ms=1_700_000_001_000)
        assert first < second

    def test_ulid_rejects_out_of_range(self) -> None:
        """超范围时间戳被拒绝。"""
        with pytest.raises(ValueError):
            new_ulid(timestamp_ms=-1)
        with pytest.raises(ValueError):
            new_ulid(timestamp_ms=1 << 48)

    def test_uuid_format(self) -> None:
        """UUID v4 格式（36 字符）。"""
        value = new_uuid()
        assert len(value) == 36
        assert value.count("-") == 4

    def test_prefixed_id(self) -> None:
        """带前缀 ID 格式正确。"""
        task_id = make_prefixed_id("task")
        assert task_id.startswith("task_")
        assert len(task_id) == len("task_") + 26

    def test_prefixed_id_rejects_bad_prefix(self) -> None:
        """空前缀或含下划线的前缀被拒绝。"""
        with pytest.raises(ValueError):
            make_prefixed_id("")
        with pytest.raises(ValueError):
            make_prefixed_id("bad_prefix")

    def test_concept_id_format(self) -> None:
        """概念 ID 为 `cpt_` + 16 位十六进制。"""
        value = make_concept_id()
        assert re.fullmatch(r"cpt_[0-9a-f]{16}", value)


class TestTime:
    """UTC ISO 时间。"""

    def test_utc_now_iso_ends_with_z(self) -> None:
        """★ 时间字符串带 `Z` 后缀（03 §3 通用约定）。"""
        assert utc_now_iso().endswith("Z")

    def test_utc_now_iso_format(self) -> None:
        """格式为 `YYYY-MM-DDTHH:MM:SSZ`。"""
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", utc_now_iso())

    def test_to_iso_z_from_naive(self) -> None:
        """naive datetime 按 UTC 解释，不猜测本地时区。"""
        naive = datetime(2026, 12, 19, 5, 21, 59)
        assert to_iso_z(naive) == "2026-12-19T05:21:59Z"

    def test_to_iso_z_from_aware(self) -> None:
        """aware datetime 转换到 UTC。"""
        aware = datetime(2026, 12, 19, 13, 21, 59, tzinfo=UTC)
        assert to_iso_z(aware) == "2026-12-19T13:21:59Z"

    def test_parse_iso_accepts_z_and_offset(self) -> None:
        """解析兼容 `Z` 与 `+00:00`。"""
        from_z = parse_iso("2026-12-19T05:21:59Z")
        from_offset = parse_iso("2026-12-19T05:21:59+00:00")
        assert from_z == from_offset
        assert from_z.tzinfo is not None

    def test_roundtrip(self) -> None:
        """生成与解析可往返。"""
        moment = utc_now()
        assert parse_iso(to_iso_z(moment)).replace(microsecond=0) == moment.replace(microsecond=0)


class TestFilenameSafety:
    """文件名清洗。"""

    def test_strips_path_components(self) -> None:
        """去掉目录部分。"""
        from app.utils.files import sanitize_filename

        assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
        assert sanitize_filename("C:\\Windows\\evil.pdf") == "evil.pdf"

    def test_removes_control_characters(self) -> None:
        """去掉控制字符。"""
        from app.utils.files import sanitize_filename

        cleaned = sanitize_filename("bad\x00\x01name.txt")
        assert all(ch.isprintable() for ch in cleaned)

    def test_truncates_long_names(self) -> None:
        """超长名截断但保留扩展名。"""
        from app.utils.files import MAX_FILENAME_LENGTH, sanitize_filename

        cleaned = sanitize_filename("x" * 500 + ".pdf")
        assert len(cleaned) <= MAX_FILENAME_LENGTH
        assert cleaned.endswith(".pdf")

    def test_empty_fallback(self) -> None:
        """空名回退为占位。"""
        from app.utils.files import sanitize_filename

        assert sanitize_filename("") == "未命名文件"
        assert sanitize_filename(None) == "未命名文件"

    def test_extension_normalization(self) -> None:
        """`.markdown` → `md`；大小写归一。"""
        from app.utils.files import normalize_extension

        assert normalize_extension("a.MARKDOWN") == "md"
        assert normalize_extension("a.PDF") == "pdf"
        assert normalize_extension("dir/a.docx") == "docx"

    def test_extension_rejects_unsupported(self) -> None:
        """非法扩展名抛 415 类异常。"""
        from app.core.exceptions import UnsupportedFormatError
        from app.utils.files import normalize_extension

        for bad in ("a.exe", "a", "a.", "", None):
            with pytest.raises(UnsupportedFormatError):
                normalize_extension(bad)


class TestStoragePath:
    """存储路径与穿越防护。"""

    def test_relative_path_layout(self) -> None:
        """`documents/{sha[:2]}/{sha}.{ext}`。"""
        from app.utils.files import storage_relative_path

        sha = "ab" + "0" * 62
        assert storage_relative_path(sha, "pdf") == f"documents/ab/{sha}.pdf"

    def test_rejects_bad_sha_length(self) -> None:
        """sha256 长度必须为 64。"""
        from app.utils.files import storage_relative_path

        with pytest.raises(ValueError):
            storage_relative_path("short", "pdf")

    def test_resolve_within_root(self, tmp_path: Path) -> None:
        """合法相对路径正确解析。"""
        from app.utils.files import resolve_storage_path

        resolved = resolve_storage_path(tmp_path, "documents/ab/x.pdf")
        assert resolved.is_relative_to(tmp_path.resolve())

    def test_resolve_rejects_escape(self, tmp_path: Path) -> None:
        """★ 逃出根目录的路径被拒绝。"""
        from app.core.exceptions import ValidationFailedError
        from app.utils.files import resolve_storage_path

        for bad in ("../outside.txt", "../../etc/passwd", "a/../../b.txt"):
            with pytest.raises(ValidationFailedError):
                resolve_storage_path(tmp_path, bad)


class TestParserPort:
    """解析端口占位实现（明确未实现，不得冒充正式解析）。"""

    def test_null_adapter_always_raises(self, tmp_path: Path) -> None:
        """★ 占位实现永远抛 `ParserUnavailableError`（不得伪造成功）。"""
        from app.services.parsing_port import NullParserAdapter, ParserUnavailableError

        adapter = NullParserAdapter()
        with pytest.raises(ParserUnavailableError):
            adapter.parse(tmp_path / "x.pdf", ext="pdf")

    def test_null_adapter_version_is_marked(self) -> None:
        """★ 版本标识明确带 `unimplemented` 前缀。"""
        from app.services.parsing_port import NullParserAdapter

        assert "unimplemented" in NullParserAdapter.version

    def test_parser_unavailable_is_not_parse_failure(self) -> None:
        """`PARSER_UNAVAILABLE` 与 `PARSE_FAILED` 是不同错误码。"""
        from app.services.parsing_port import ParserUnavailableError

        assert ParserUnavailableError.code == "PARSER_UNAVAILABLE"
        assert ParserUnavailableError.http_status == 501

    def test_get_parser_adapter_falls_back_to_null(self) -> None:
        """解析模块不存在时降级为占位实现（不阻止服务启动）。"""
        from app.services.parsing_port import NullParserAdapter, get_parser_adapter

        adapter = get_parser_adapter()
        # 队员 B 尚未提交 registry 时为 NullParserAdapter
        assert adapter is not None
        if isinstance(adapter, NullParserAdapter):
            assert "unimplemented" in adapter.version

    def test_parsed_document_is_empty_flag(self) -> None:
        """`is_empty` 正确识别空文本。"""
        from app.services.parsing_port import ParsedDocument, ParsedParagraph

        empty = ParsedDocument(paragraphs=[])
        assert empty.is_empty is True

        whitespace = ParsedDocument(paragraphs=[ParsedParagraph("   ", 1, None, 0)])
        assert whitespace.is_empty is True

        filled = ParsedDocument(paragraphs=[ParsedParagraph("有内容", 1, "第1章", 0)])
        assert filled.is_empty is False
