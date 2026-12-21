"""父子文本块切分器单元测试（离线）。"""

from __future__ import annotations

import itertools

import pytest
from app.parsers.base import ParsedDocument, ParsedParagraph, finalize_paragraphs
from app.rag.chunking import (
    ChunkConfig,
    chunk_document,
    content_hash,
    make_chunk_id,
    make_vector_id,
)


def _doc(paragraphs: list[ParsedParagraph], file_type: str = "md") -> ParsedDocument:
    return ParsedDocument(
        file_type=file_type,  # type: ignore[arg-type]
        file_name="a.md",
        paragraphs=finalize_paragraphs(paragraphs),
    )


class TestChunkId:
    """确定性 chunk_id。"""

    def test_format(self) -> None:
        chunk_id = make_chunk_id("c4e8a1b2-aaaa-bbbb", 42, "child")
        assert chunk_id == "c4e8a1b2-aaaa-bbbb_00042_child"

    def test_deterministic_1000_calls(self) -> None:
        results = {make_chunk_id("abcdef12-xxxx", 7, "parent") for _ in range(1000)}
        assert results == {"abcdef12-xxxx_00007_parent"}

    def test_length_stable(self) -> None:
        for chunk_type in ("parent", "child"):
            version_id = "12345678"
            cid = make_chunk_id(version_id, 99999, chunk_type)
            assert len(cid) == len(version_id) + 1 + 5 + 1 + len(chunk_type)

    def test_unique_for_different_triples(self) -> None:
        assert make_chunk_id("abcdef12", 1, "child") != make_chunk_id("abcdef12", 2, "child")
        assert make_chunk_id("abcdef12", 1, "child") != make_chunk_id("abcdef12", 1, "parent")

    def test_versions_with_same_prefix_do_not_collide(self) -> None:
        left = make_chunk_id("a1b2c3d4-1111-aaaa-0000-000000000001", 0, "parent")
        right = make_chunk_id("a1b2c3d4-2222-bbbb-0000-000000000002", 0, "parent")
        assert left != right
        assert left == "a1b2c3d4-1111-aaaa-0000-000000000001_00000_parent"
        assert right == "a1b2c3d4-2222-bbbb-0000-000000000002_00000_parent"

    def test_no_model_or_content_dependence(self) -> None:
        assert make_chunk_id("abcdef12", 1, "child") == "abcdef12_00001_child"

    def test_invalid_arguments(self) -> None:
        with pytest.raises(ValueError):
            make_chunk_id("", 1, "child")
        with pytest.raises(ValueError):
            make_chunk_id("abcdef12", -1, "child")
        with pytest.raises(ValueError):
            make_chunk_id("abcdef12", 1, "other")

    def test_vector_id_equals_chunk_id(self) -> None:
        chunk_id = make_chunk_id("c4e8a1b2-aaaa-bbbb", 1, "child")
        assert make_vector_id(chunk_id) == chunk_id


class TestChunking:
    """父子分块行为。"""

    VERSION = "abcdef1234567890"

    def test_every_child_has_parent(self) -> None:
        paragraphs = [
            ParsedParagraph(
                text=f"第{i}段内容，用于测试父子关联。" * 10, section="章节", kind="text"
            )
            for i in range(8)
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        assert result.parents
        assert result.children
        parent_ids = {p.chunk_id for p in result.parents}
        for parent in result.parents:
            assert parent.parent_id is None
            assert parent.chunk_type == "parent"
        for child in result.children:
            assert child.parent_id in parent_ids
            assert child.chunk_type == "child"

    def test_empty_input(self) -> None:
        result = chunk_document(_doc([]), version_id=self.VERSION)
        assert result.parents == [] and result.children == []

    def test_whitespace_only_input(self) -> None:
        result = chunk_document(
            _doc([ParsedParagraph(text="   \n  ", kind="text")]), version_id=self.VERSION
        )
        assert result.parents == [] and result.children == []

    def test_no_empty_chunks(self) -> None:
        paragraphs = [
            ParsedParagraph(text="第一段。" * 50, kind="text"),
            ParsedParagraph(text="   ", kind="text"),
            ParsedParagraph(text="第二段。" * 50, kind="text"),
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        for chunk in result.parents + result.children:
            assert chunk.content.strip()
            assert chunk.char_count == len(chunk.content)

    def test_deterministic_repeat(self) -> None:
        paragraphs = [ParsedParagraph(text="数据结构与算法。" * 40, section="第1章", kind="text")]
        doc = _doc(paragraphs)
        first = chunk_document(doc, version_id=self.VERSION)
        second = chunk_document(doc, version_id=self.VERSION)
        assert [c.chunk_id for c in first.parents + first.children] == [
            c.chunk_id for c in second.parents + second.children
        ]

    def test_version_id_changes_ids(self) -> None:
        doc = _doc([ParsedParagraph(text="内容。" * 100, kind="text")])
        a = chunk_document(doc, version_id="11111111-aaaa")
        b = chunk_document(doc, version_id="22222222-bbbb")
        assert a.children[0].chunk_id != b.children[0].chunk_id

    def test_same_prefix_versions_produce_distinct_graph(self) -> None:
        """前 8 位相同、完整值不同的版本不得产生任何块 ID 碰撞，父子引用保持正确。"""
        doc = _doc(
            [
                ParsedParagraph(text="第一段内容。" * 60, section="第一章", kind="text"),
                ParsedParagraph(text="第二段内容。" * 60, section="第二章", kind="text"),
            ]
        )
        left_version = "a1b2c3d4-1111-aaaa-0000-000000000001"
        right_version = "a1b2c3d4-2222-bbbb-0000-000000000002"
        left = chunk_document(doc, version_id=left_version)
        right = chunk_document(doc, version_id=right_version)

        left_ids = {c.chunk_id for c in left.parents + left.children}
        right_ids = {c.chunk_id for c in right.parents + right.children}
        assert left_ids.isdisjoint(right_ids)

        for result, version_id in ((left, left_version), (right, right_version)):
            parent_ids = {p.chunk_id for p in result.parents}
            for parent in result.parents:
                assert parent.chunk_id.startswith(f"{version_id}_")
                assert result.child_of(parent.chunk_id)
            for child in result.children:
                assert child.parent_id in parent_ids
                assert child.parent_id.startswith(f"{version_id}_")
                assert child.chunk_id.startswith(f"{version_id}_")
                assert child in result.child_of(child.parent_id)
            serialized = [c.to_dict() for c in result.parents + result.children]
            assert all(str(item["chunk_id"]).startswith(f"{version_id}_") for item in serialized)
            for item in serialized:
                if item["parent_id"] is not None:
                    assert str(item["parent_id"]).startswith(f"{version_id}_")

    def test_chunk_index_unique_within_version(self) -> None:
        paragraphs = [
            ParsedParagraph(text="段落。" * 100, section=f"节{i}", kind="text") for i in range(3)
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        indexes = [c.chunk_index for c in result.parents + result.children]
        assert len(indexes) == len(set(indexes))

    def test_section_boundary_not_crossed(self) -> None:
        paragraphs = [
            ParsedParagraph(text="甲" * 200, section="第一章", kind="text"),
            ParsedParagraph(text="乙" * 200, section="第二章", kind="text"),
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        assert len(result.parents) == 2
        assert result.parents[0].section_path == "第一章"
        assert result.parents[1].section_path == "第二章"

    def test_parent_size_target(self) -> None:
        paragraphs = [
            ParsedParagraph(text=f"第{i}段内容。" * 15, section="章节", kind="text")
            for i in range(20)
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        assert all(p.char_count <= 1600 for p in result.parents)
        assert len(result.parents) >= 2

    def test_children_target_size_and_overlap(self) -> None:
        text = "这是一个用于测试切分的句子，每个句子长度适中。" * 80
        result = chunk_document(
            _doc([ParsedParagraph(text=text, kind="text")]), version_id=self.VERSION
        )
        assert len(result.children) >= 2
        cfg = ChunkConfig()
        for child in result.children:
            assert child.char_count <= cfg.max_chunk_size
        # 重叠：后一块起始位置应小于前一块结束位置
        ordered = sorted(result.children, key=lambda c: c.relative_char_offset_start or 0)
        for prev, curr in itertools.pairwise(ordered):
            assert curr.relative_char_offset_start is not None
            assert prev.relative_char_offset_end is not None
            if curr.parent_id == prev.parent_id:
                assert curr.relative_char_offset_start < prev.relative_char_offset_end

    def test_parent_never_crossed_by_child(self) -> None:
        paragraphs = [
            ParsedParagraph(text="段落内容。" * 200, section=f"章节{i}", kind="text")
            for i in range(3)
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        for parent in result.parents:
            for child in result.child_of(parent.chunk_id):
                rel_start = child.relative_char_offset_start or 0
                rel_end = child.relative_char_offset_end or (len(parent.content))
                assert parent.content[rel_start:rel_end] == child.content

    def test_long_paragraph_split(self) -> None:
        text = "很长的段落。" * 600  # 3600 chars > 1600
        result = chunk_document(
            _doc([ParsedParagraph(text=text, kind="text")]), version_id=self.VERSION
        )
        assert len(result.parents) >= 3
        assert all(p.char_count <= 1600 for p in result.parents)
        # 所有父块拼接后覆盖全部句子
        combined = "".join(p.content for p in result.parents)
        assert combined.count("很长的段落。") >= 600

    def test_long_paragraph_without_sentence_boundary(self) -> None:
        text = "x" * 3500
        result = chunk_document(
            _doc([ParsedParagraph(text=text, kind="text")]), version_id=self.VERSION
        )
        assert len(result.parents) >= 3
        assert all(p.char_count <= 1600 for p in result.parents)
        assert all(c.char_count <= 600 for c in result.children)
        assert "".join(p.content for p in result.parents).count("x") == 3500

    def test_code_block_atomic(self) -> None:
        code = "def f():\n" + "\n".join(f"    print({i})" for i in range(100))
        assert len(code) > 600
        paragraphs = [
            ParsedParagraph(text="前文内容。" * 50, kind="text"),
            ParsedParagraph(text=code, kind="code"),
            ParsedParagraph(text="后文内容。" * 50, kind="text"),
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        code_children = [c for c in result.children if c.chunk_kind == "code"]
        assert len(code_children) == 1
        assert code_children[0].content == code
        parents_code = [p for p in result.parents if p.chunk_kind == "code"]
        assert len(parents_code) == 1
        assert parents_code[0].content == code

    def test_table_atomic(self) -> None:
        table = "| 名称 | 说明 |\n| --- | --- |\n" + "\n".join(
            f"| 行{i} | 内容{i} |" for i in range(80)
        )
        result = chunk_document(
            _doc([ParsedParagraph(text=table, kind="table")]), version_id=self.VERSION
        )
        tables = [c for c in result.children if c.chunk_kind == "table"]
        assert len(tables) == 1
        assert tables[0].content == table

    def test_source_metadata_preserved(self) -> None:
        paragraphs = [
            ParsedParagraph(text="第一页内容。" * 40, page=1, section="第1章", kind="text"),
            ParsedParagraph(text="第二页内容。" * 40, page=2, section="第1章", kind="text"),
        ]
        result = chunk_document(_doc(paragraphs, "pdf"), version_id=self.VERSION)
        for chunk in result.children:
            assert chunk.section_path == "第1章"
            assert chunk.para_start is not None
            assert chunk.page_start is not None
        pages = {c.page_start for c in result.children}
        assert {1, 2} <= pages

    def test_child_page_range_cross_page(self) -> None:
        paragraphs = [
            ParsedParagraph(text="第一页短句。", page=1, section="章", kind="text"),
            ParsedParagraph(text="第二页短句。", page=2, section="章", kind="text"),
        ]
        result = chunk_document(_doc(paragraphs, "pdf"), version_id=self.VERSION)
        child = result.children[0]
        assert child.page_start == 1
        assert child.page_end == 2

    def test_content_hash_sha256_prefix(self) -> None:
        assert content_hash("abc") == "ba7816bf8f01cfea"
        result = chunk_document(
            _doc([ParsedParagraph(text="abc", kind="text")]), version_id=self.VERSION
        )
        assert result.children[0].content_hash == content_hash("abc")

    def test_mixed_chinese_english_code(self) -> None:
        paragraphs = [
            ParsedParagraph(text="Python 是一种语言。Binary tree 是数据结构。" * 40, kind="text"),
            ParsedParagraph(text="def x():\n    return 1", kind="code"),
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        assert result.children
        assert any("Python" in c.content for c in result.children)

    def test_config_validation(self) -> None:
        with pytest.raises(ValueError):
            ChunkConfig(chunk_overlap=-1).validate()
        with pytest.raises(ValueError):
            ChunkConfig(chunk_size=100, chunk_overlap=100).validate()
        with pytest.raises(ValueError):
            ChunkConfig(parent_chunk_overlap=10).validate()

    def test_invalid_version_id(self) -> None:
        with pytest.raises(ValueError):
            chunk_document(_doc([ParsedParagraph(text="abc", kind="text")]), version_id="")

    def test_short_tail_merged_under_max(self) -> None:
        cfg = ChunkConfig()
        text = "句子。" * 120  # 360 chars -> single child
        result = chunk_document(
            _doc([ParsedParagraph(text=text, kind="text")]), version_id=self.VERSION
        )
        assert len(result.children) == 1
        assert result.children[0].char_count == len(text)
        del cfg

    def test_to_dict(self) -> None:
        result = chunk_document(
            _doc([ParsedParagraph(text="abc。", kind="text")]), version_id=self.VERSION
        )
        data = result.children[0].to_dict()
        assert data["chunk_type"] == "child"
        assert data["content"] == "abc。"


class TestChunkSourceOffsets:
    """清洗后字符偏移与来源定位兼容性回归。"""

    VERSION = "a1b2c3d4-1111-aaaa-0000-000000000001"

    def test_blank_paragraph_gap_keeps_absolute_slice_exact(self) -> None:
        """跳过的空/纯空白段落在 full text 中占据偏移，父子块绝对区间仍与全文一致。"""
        paragraphs = [
            ParsedParagraph(text="第一段内容。" * 20, section="章", kind="text"),
            ParsedParagraph(text="", section="章", kind="text"),
            ParsedParagraph(text="   ", section="章", kind="text"),
            ParsedParagraph(text="第二段内容。" * 20, section="章", kind="text"),
        ]
        doc = _doc(paragraphs)
        result = chunk_document(doc, version_id=self.VERSION)
        assert result.parents and result.children
        for chunk in result.parents + result.children:
            assert chunk.char_offset_start is not None
            assert chunk.char_offset_end is not None
            assert doc.text[chunk.char_offset_start : chunk.char_offset_end] == chunk.content
            assert chunk.char_count == len(chunk.content)
        assert len(result.parents) == 1
        parent = result.parents[0]
        assert parent.char_offset_start == 0
        assert parent.char_offset_end == len(doc.text)

    def test_blank_gap_parent_content_equals_relative_slice(self) -> None:
        paragraphs = [
            ParsedParagraph(text="第一段内容。" * 20, section="章", kind="text"),
            ParsedParagraph(text="", section="章", kind="text"),
            ParsedParagraph(text="第二段内容。" * 20, section="章", kind="text"),
        ]
        result = chunk_document(_doc(paragraphs), version_id=self.VERSION)
        for parent in result.parents:
            assert "\n\n" in parent.content
            for child in result.child_of(parent.chunk_id):
                rel_start = child.relative_char_offset_start or 0
                rel_end = child.relative_char_offset_end or len(parent.content)
                assert parent.content[rel_start:rel_end] == child.content

    def test_long_paragraph_split_keeps_document_offsets(self) -> None:
        text = "x" * 3500
        doc = _doc([ParsedParagraph(text=text, section="章", kind="text")])
        result = chunk_document(doc, version_id=self.VERSION)
        assert len(result.parents) >= 3
        offsets = [(p.char_offset_start, p.char_offset_end) for p in result.parents]
        assert offsets[0][0] == 0
        assert offsets[-1][1] == 3500
        for parent in result.parents:
            assert parent.char_offset_start is not None and parent.char_offset_end is not None
            assert doc.text[parent.char_offset_start : parent.char_offset_end] == parent.content
        for child in result.children:
            assert child.char_offset_start is not None and child.char_offset_end is not None
            assert doc.text[child.char_offset_start : child.char_offset_end] == child.content

    def test_long_paragraph_split_after_previous_paragraph(self) -> None:
        paragraphs = [
            ParsedParagraph(text="前置段落内容。" * 30, section="章", kind="text"),
            ParsedParagraph(text="x" * 3000, section="章", kind="text"),
        ]
        doc = _doc(paragraphs)
        result = chunk_document(doc, version_id=self.VERSION)
        for chunk in result.parents + result.children:
            assert chunk.char_offset_start is not None and chunk.char_offset_end is not None
            assert doc.text[chunk.char_offset_start : chunk.char_offset_end] == chunk.content

    def test_atomic_code_offsets_cover_whole_block(self) -> None:
        code = "def f():\n" + "\n".join(f"    print({i})" for i in range(100))
        paragraphs = [
            ParsedParagraph(text="前文内容。" * 50, section="章", kind="text"),
            ParsedParagraph(text=code, section="章", kind="code"),
            ParsedParagraph(text="后文内容。" * 50, section="章", kind="text"),
        ]
        doc = _doc(paragraphs)
        result = chunk_document(doc, version_id=self.VERSION)
        code_parents = [p for p in result.parents if p.chunk_kind == "code"]
        assert len(code_parents) == 1
        assert code_parents[0].content == code
        assert code_parents[0].char_count == len(code)
        code_children = list(result.child_of(code_parents[0].chunk_id))
        assert len(code_children) == 1
        child = code_children[0]
        assert child.relative_char_offset_start == 0
        assert child.relative_char_offset_end == len(code)
        assert doc.text[child.char_offset_start : child.char_offset_end] == code

    def test_oversized_atomic_table_stays_single_child(self) -> None:
        table = "| 名称 | 说明 |\n| --- | --- |\n" + "\n".join(
            f"| 行{i} | 内容{i} |" for i in range(120)
        )
        assert len(table) > 600
        doc = _doc([ParsedParagraph(text=table, section="表", kind="table")])
        result = chunk_document(doc, version_id=self.VERSION)
        table_parents = [p for p in result.parents if p.chunk_kind == "table"]
        assert len(table_parents) == 1
        table_children = result.child_of(table_parents[0].chunk_id)
        assert len(table_children) == 1
        assert table_children[0].content == table
        assert table_children[0].char_count > 600
        assert (
            doc.text[table_children[0].char_offset_start : table_children[0].char_offset_end]
            == table
        )

    def test_short_document_single_parent_single_child(self) -> None:
        doc = _doc([ParsedParagraph(text="简短内容。", section="章", kind="text")])
        result = chunk_document(doc, version_id=self.VERSION)
        assert len(result.parents) == 1 and len(result.children) == 1
        child = result.children[0]
        assert child.parent_id == result.parents[0].chunk_id
        assert child.char_offset_start == 0
        assert child.char_offset_end == len(doc.text)

    def test_zero_overlap_children_cover_text_without_gap(self) -> None:
        cfg = ChunkConfig(chunk_overlap=0)
        text = "这是一个用于测试切分的句子，每个句子长度适中。" * 40
        doc = _doc([ParsedParagraph(text=text, section="章", kind="text")])
        result = chunk_document(doc, version_id=self.VERSION, config=cfg)
        ordered = sorted(result.children, key=lambda c: c.relative_char_offset_start or 0)
        assert len(ordered) >= 2
        for prev, curr in itertools.pairwise(ordered):
            assert prev.relative_char_offset_end == curr.relative_char_offset_start
        assert "".join(c.content for c in ordered) == result.parents[0].content

    def test_cross_page_child_offsets_and_pages(self) -> None:
        paragraphs = [
            ParsedParagraph(text="第一页内容。" * 30, page=1, section="章", kind="text"),
            ParsedParagraph(text="第二页内容。" * 30, page=2, section="章", kind="text"),
        ]
        doc = _doc(paragraphs, "pdf")
        result = chunk_document(doc, version_id=self.VERSION)
        child = result.children[0]
        assert child.parent_id == result.parents[0].chunk_id
        assert child.page_start == 1
        assert child.page_end == 2
        assert doc.text[child.char_offset_start : child.char_offset_end] == child.content
        para_start = child.para_start
        para_end = child.para_end
        assert para_start == 0 and para_end == 1

    def test_section_boundary_parents_have_exact_offsets(self) -> None:
        paragraphs = [
            ParsedParagraph(text="甲" * 200, section="第一章", kind="text"),
            ParsedParagraph(text="乙" * 200, section="第二章", kind="text"),
        ]
        doc = _doc(paragraphs)
        result = chunk_document(doc, version_id=self.VERSION)
        assert len(result.parents) == 2
        for parent in result.parents:
            assert doc.text[parent.char_offset_start : parent.char_offset_end] == parent.content
