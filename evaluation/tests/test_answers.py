"""回答/Agent 结果统计与答案专用适配器测试（synthetic fixtures）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from xuemai_eval.adapters import load_result_records, validate_result_record
from xuemai_eval.answers import run_answer_evaluation


def _write_dataset(root: Path, *, queries: list[dict], qrels: list[dict]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "queries.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in queries) + "\n",
        encoding="utf-8",
    )
    (root / "qrels.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in qrels) + "\n",
        encoding="utf-8",
    )
    (root / "META.json").write_text(
        json.dumps({"version": "test-v1-draft", "status": "draft"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return root


def _qrel(
    query_id: str, doc_id: str, *, chunk_id: str | None = None, **extra: object
) -> dict:
    row: dict[str, object] = {
        "query_id": query_id,
        "doc_id": doc_id,
        "file_name": f"{doc_id}.pdf",
        "para_index": 1,
        "grade": 2,
        "evidence_quote": "alpha",
        "chunk_id": chunk_id,
        "status": "pending",
    }
    row.update(extra)
    return row


def test_adapter_accepts_answer_only_and_rejects_empty_ok() -> None:
    validate_result_record({"query_id": "q1", "status": "ok", "answer": "答案"})
    validate_result_record({"query_id": "q1", "status": "ok", "refused": True})
    with pytest.raises(ValueError, match="排名字段或答案字段"):
        validate_result_record({"query_id": "q1", "status": "ok"})


def test_adapter_loads_answer_only_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "answers.jsonl"
    path.write_text(
        json.dumps(
            {
                "query_id": "q1",
                "status": "ok",
                "answer": "答案",
                "citations": [{"chunk_id": "c1"}],
                "latency_ms": 12,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    records = load_result_records(path)
    assert records[0]["answer"] == "答案"


def test_answer_evaluation_counts_answers_citations_refusal_and_judgments(
    tmp_path: Path,
) -> None:
    dataset = _write_dataset(
        tmp_path / "dataset",
        queries=[
            {"id": "q1", "query": "无答案", "type": "no_answer", "split": "tune"},
            {"id": "q2", "query": "有答案", "type": "single_hop", "split": "test"},
        ],
        qrels=[_qrel("q2", "D1", chunk_id="c1")],
    )
    results = [
        {
            "query_id": "q1",
            "status": "ok",
            "answer": "资料库中没有足够证据",
            "citations": [],
            "refused": True,
            "latency_ms": 10,
            "llm_calls": 1,
            "tool_calls": 2,
            "tokens": 20,
            "cost": 0.001,
        },
        {
            "query_id": "q2",
            "status": "ok",
            "answer": "答案",
            "ranked_chunk_ids": ["c1"],
            "citations": [{"chunk_id": "c1"}],
            "latency_ms": 30,
            "llm_calls": 2,
            "tool_calls": 1,
            "tokens": 40,
            "cost": 0.002,
        },
    ]
    judgments = [
        {"query_id": "q2", "point_id": "p1", "status": "covered", "reviewer": "human"},
        {"query_id": "q2", "point_id": "p2", "status": "partial", "reviewer": "human"},
    ]
    output_json = tmp_path / "answer-run.json"
    output_csv = tmp_path / "answer-per-query.csv"
    info = run_answer_evaluation(
        dataset,
        results=results,
        provenance="synthetic_fixture",
        output_json=output_json,
        output_csv=output_csv,
        judgments=judgments,
    )
    metrics = info["answer_metrics"]
    assert info["answer_points"]["status"] == "provided"
    assert info["answer_points"]["judgment_count"] == 2
    assert info["answer_points"]["covered_rate"] == pytest.approx(0.75)
    assert metrics["no_answer_refusal_signal_rate"] == pytest.approx(1.0)
    assert metrics["no_answer_correct_refusal_rate"] is None
    assert metrics["success_rate_denominator"] == 2
    assert metrics["citation_legal_rate"] == pytest.approx(0.5)
    assert metrics["citation_count"] == 1
    assert metrics["llm_calls"] == 3
    assert metrics["tool_calls"] == 3
    assert metrics["tokens"] == 60
    assert metrics["cost"] == pytest.approx(0.003)
    assert metrics["latency_ms"]["mean"] == pytest.approx(20.0)
    assert metrics["latency_ms"]["p95"] == pytest.approx(30.0)
    assert info["per_query"][1]["answer_points_covered_rate"] == pytest.approx(0.75)
    data = json.loads(output_json.read_text(encoding="utf-8"))
    assert data["schema_version"] == "stage07-answer-run-v2"
    assert output_csv.is_file()
    assert "answer_points_status_counts" in output_csv.read_text(encoding="utf-8-sig")


def test_answer_evaluation_without_results_is_explicitly_not_executed(
    tmp_path: Path,
) -> None:
    dataset = _write_dataset(
        tmp_path / "dataset",
        queries=[{"id": "q1", "query": "x", "type": "single_hop", "split": "tune"}],
        qrels=[_qrel("q1", "D1")],
    )
    info = run_answer_evaluation(dataset, provenance="not_executed")
    assert info["run_status"] == "not_executed"
    assert info["answer_points"]["status"] == "not_provided"
    assert info["per_query"][0]["status"] == "not_executed"
    assert info["answer_metrics"]["llm_calls"] == 0


def test_answer_evaluation_reports_formal_no_answer_judgment_separately(
    tmp_path: Path,
) -> None:
    dataset = _write_dataset(
        tmp_path / "dataset",
        queries=[{"id": "q1", "query": "x", "type": "no_answer", "split": "test"}],
        qrels=[],
    )
    info = run_answer_evaluation(
        dataset,
        results=[{"query_id": "q1", "status": "ok", "refused": True}],
        provenance="synthetic_fixture",
        no_answer_judgments=[
            {
                "query_id": "q1",
                "correct_refusal": True,
                "reviewer": "human-auditor",
                "note": "资料库确实无答案",
            }
        ],
    )
    assert info["answer_metrics"]["no_answer_refusal_signal_rate"] == pytest.approx(1.0)
    assert info["answer_metrics"]["no_answer_correct_refusal_rate"] == pytest.approx(
        1.0
    )
    assert info["per_query"][0]["no_answer_reviewer"] == "human-auditor"
    assert info["retrieval_metrics"]["schema_version"] == "stage07-eval-metrics-v2"


def test_answer_only_cross_semester_does_not_fabricate_coverage(tmp_path: Path) -> None:
    dataset = _write_dataset(
        tmp_path / "dataset",
        queries=[
            {"id": "q1", "query": "跨学期", "type": "cross_semester", "split": "test"}
        ],
        qrels=[
            _qrel("q1", "D1", semester="2024-2025-1"),
            _qrel("q1", "D2", semester="2025-2026-1"),
        ],
    )
    info = run_answer_evaluation(
        dataset,
        results=[{"query_id": "q1", "status": "ok", "answer": "答案", "citations": []}],
        provenance="synthetic_fixture",
    )
    row = info["per_query"][0]
    assert row["cross_semester"] is None
    assert info["answer_metrics"]["cross_semester_mean_semester_coverage"] is None
