"""四组实验准备状态、实验专用固定分块基线及 RRF 融合测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from xuemai_eval.baselines import fixed_chunks_from_document, rrf_fuse
from xuemai_eval.experiments import EXPERIMENT_PROTOCOLS, write_experiment_status


def test_four_experiment_protocols_are_prepared_not_executed() -> None:
    assert set(EXPERIMENT_PROTOCOLS) == {
        "exp1_vector_hybrid",
        "exp2_rag_vs_agent_rag",
        "exp3_retrieval_vs_cross_semester_trace",
        "exp4_fixed_vs_parent_child_chunking",
    }
    for protocol in EXPERIMENT_PROTOCOLS.values():
        assert protocol["status"] == "prepared_not_executed"
        assert protocol["metrics"]
        assert protocol["stop_conditions"]


def test_experiment_status_counts_dataset_types_and_writes_json(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "queries.jsonl").write_text(
        "\n".join(
            json.dumps(row, ensure_ascii=False)
            for row in [
                {"id": "q1", "query": "x", "type": "cross_semester", "split": "test"},
                {"id": "q2", "query": "y", "type": "no_answer", "split": "tune"},
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (dataset / "qrels.jsonl").write_text("", encoding="utf-8")
    (dataset / "META.json").write_text(
        json.dumps({"version": "test-draft"}, ensure_ascii=False), encoding="utf-8"
    )
    target = tmp_path / "status.json"
    status = write_experiment_status(dataset, target)
    assert status["dataset_version"] == "test-draft"
    assert status["dataset_query_count"] == 2
    assert status["type_split_counts"]["cross_semester"] == {"test": 1}
    assert (
        status["experiments"]["exp1_vector_hybrid"]["status"] == "prepared_not_executed"
    )
    loaded = json.loads(target.read_text(encoding="utf-8"))
    assert loaded["schema_version"] == "stage07-experiment-status-v1"


def test_fixed_chunker_is_experiment_only_and_marks_eval_only() -> None:
    document = {
        "file_id": "D1",
        "logical_doc_id": "L1",
        "text": "0123456789ABCDEFGHIJ",
        "paragraphs": [
            {
                "para_index": 1,
                "page": 2,
                "char_offset_start": 0,
                "char_offset_end": 10,
            },
            {
                "para_index": 2,
                "page": 3,
                "char_offset_start": 10,
                "char_offset_end": 20,
            },
        ],
    }
    chunks = fixed_chunks_from_document(document, chunk_size=8, overlap=2)
    assert chunks
    assert all(chunk["eval_only"] is True for chunk in chunks)
    assert all(chunk["chunk_id"].startswith("evalfixed-D1_") for chunk in chunks)
    assert all(chunk["chunk_type"] == "child" for chunk in chunks)
    assert chunks[0]["content"] == "01234567"
    assert chunks[1]["content"] == "6789ABCD"
    assert chunks[0]["para_start"] == 1
    assert chunks[0]["para_end"] == 1
    assert chunks[0]["page_start"] == 2
    assert chunks[1]["page_start"] == 2
    assert chunks[1]["page_end"] == 3
    # 不共享生产 chunk 的 ID 前缀。
    assert all(not chunk["chunk_id"].startswith("stage6-") for chunk in chunks)


def test_fixed_chunker_validates_parameters() -> None:
    with pytest.raises(ValueError, match="chunk_size"):
        fixed_chunks_from_document({"text": "abc"}, chunk_size=0)
    with pytest.raises(ValueError, match="overlap"):
        fixed_chunks_from_document({"text": "abc"}, chunk_size=10, overlap=10)
    assert fixed_chunks_from_document({"text": ""}) == []


def test_rrf_fuse_uses_rank_sum_and_is_not_probability() -> None:
    fused = rrf_fuse({"bm25": ["a", "b"], "vector": ["b", "c", "b"]}, rrf_k=60)
    assert [row["doc_id"] for row in fused] == ["b", "a", "c"]
    assert fused[0]["rrf_score"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused[0]["sources"] == {"bm25": 2, "vector": 1}
    assert fused[0]["rank"] == 1
    # 分数不是置信度；这里只验证公式结果，不把分数当作百分比。
    assert 0 < fused[0]["rrf_score"] < 1
    assert rrf_fuse({"x": ["a"]}, top_k=1)[0]["doc_id"] == "a"
    assert rrf_fuse({"x": ["a"]}, rrf_k=0) == []
    assert rrf_fuse({"x": ["a"]}, rrf_k=1001) == []
    assert rrf_fuse({"x": ["a"]}, top_k=0) == []
