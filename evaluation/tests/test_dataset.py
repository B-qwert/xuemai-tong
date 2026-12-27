"""评估数据集 Schema、唯一性与划分隔离测试。"""

from __future__ import annotations

from pathlib import Path

from xuemai_eval.dataset import load_dataset, validate_dataset


def _qrel(
    query_id: str, doc_id: str, chunk_id: str | None = None, **extra: object
) -> dict[str, object]:
    row: dict[str, object] = {
        "query_id": query_id,
        "doc_id": doc_id,
        "file_name": f"{doc_id}.md",
        "para_index": 1,
        "grade": 2,
        "evidence_quote": "alpha",
        "chunk_id": chunk_id,
        "status": "pending",
    }
    row.update(extra)
    return row


def _queries() -> list[dict[str, object]]:
    return [
        {"id": "q1", "query": "什么是 alpha？", "type": "single_hop", "split": "tune"},
        {
            "id": "q2",
            "query": "alpha 在哪些学期出现？",
            "type": "cross_semester",
            "split": "test",
            "expected_evidence": [
                {
                    "doc_id": "D1",
                    "para_index": 1,
                    "grade": 2,
                    "semester": "2024-2025-1",
                },
                {
                    "doc_id": "D2",
                    "para_index": 2,
                    "grade": 2,
                    "semester": "2025-2026-1",
                },
            ],
        },
        {
            "id": "q3",
            "query": "资料中有 beta 吗？",
            "type": "no_answer",
            "split": "tune",
        },
    ]


def _qrels() -> list[dict[str, object]]:
    return [
        _qrel("q1", "D1", "c1"),
        _qrel("q2", "D1", "c1", para_index=1, semester="2024-2025-1"),
        _qrel("q2", "D2", "c2", para_index=2, semester="2025-2026-1"),
    ]


def test_valid_schema_unique_ids_and_split_counts() -> None:
    report = validate_dataset(_queries(), _qrels())
    assert report.ok, report.errors
    assert report.query_count == 3
    assert report.qrel_count == 3
    assert report.type_counts["single_hop"] == 1
    assert report.type_counts["no_answer"] == 1
    assert report.split_counts == {"tune": 2, "test": 1}
    # 每个 query 只属于一个 split；q2 与 q1/q3 不共享 query_id。
    assert report.type_split_counts["cross_semester"] == {"test": 1}


def test_duplicate_query_id_is_rejected() -> None:
    queries = [
        *_queries(),
        {"id": "q1", "query": "重复", "type": "single_hop", "split": "tune"},
    ]
    report = validate_dataset(queries, _qrels())
    assert not report.ok
    assert any("不唯一" in error for error in report.errors)


def test_invalid_type_and_split_are_rejected() -> None:
    queries = [
        {"id": "q1", "query": "x", "type": "not_a_type", "split": "test"},
        {"id": "q2", "query": "y", "type": "single_hop", "split": "validation"},
    ]
    report = validate_dataset(queries, [])
    assert not report.ok
    assert any("非法 type" in error for error in report.errors)
    assert any("非法 split" in error for error in report.errors)


def test_no_answer_must_not_have_evidence() -> None:
    report = validate_dataset(_queries(), [*_qrels(), _qrel("q3", "D1", "c1")])
    assert not report.ok
    assert any("no_answer 题不应有 qrel 证据" in error for error in report.errors)


def test_cross_semester_warning_uses_real_evidence_semesters() -> None:
    queries = _queries()
    queries[1]["expected_evidence"] = [
        {"doc_id": "D1", "para_index": 1, "grade": 2, "semester": "2024-2025-1"}
    ]
    qrels = [
        _qrel("q1", "D1", "c1"),
        _qrel("q2", "D1", "c1", para_index=1),
    ]
    report = validate_dataset(queries, qrels)
    assert report.ok, report.errors
    assert any("cross_semester" in warning for warning in report.warnings)


def test_duplicate_documents_are_not_independent() -> None:
    docs = {
        "D1": {"file_id": "D1", "file_name": "D1.md", "duplicate_of": None},
        "D2": {"file_id": "D2", "file_name": "D2.md", "duplicate_of": "D1"},
    }
    report = validate_dataset(_queries(), _qrels(), docs=docs)
    assert ("D2", "D1") in report.duplicate_doc_pairs


def test_qrel_unknown_document_is_rejected() -> None:
    docs = {"D1": {"file_id": "D1", "file_name": "D1.md"}}
    report = validate_dataset(_queries(), _qrels(), docs=docs)
    assert not report.ok
    assert any("未知 doc_id" in error for error in report.errors)


def test_missing_required_fields_are_errors() -> None:
    report = validate_dataset([{"id": "q1", "query": "x", "type": "single_hop"}], [])
    assert not report.ok
    assert any("缺少字段" in error for error in report.errors)

    report2 = validate_dataset(_queries(), [{"query_id": "q1", "doc_id": "D1"}])
    assert not report2.ok
    assert any("缺少字段" in error for error in report2.errors)


def test_load_dataset_roundtrip(tmp_path: Path) -> None:
    import json

    root = tmp_path / "v"
    root.mkdir()
    (root / "queries.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in _queries()) + "\n",
        encoding="utf-8",
    )
    (root / "qrels.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in _qrels()) + "\n",
        encoding="utf-8",
    )
    (root / "META.json").write_text(
        json.dumps({"version": "test-draft"}, ensure_ascii=False), encoding="utf-8"
    )
    queries, qrels, meta = load_dataset(root)
    assert len(queries) == 3
    assert len(qrels) == 3
    assert meta["version"] == "test-draft"
