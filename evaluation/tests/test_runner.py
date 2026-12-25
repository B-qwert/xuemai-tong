"""评估执行器与结果导出测试（synthetic fixtures，不调用真实检索/LLM）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from xuemai_eval.runner import run_retrieval_evaluation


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
    query_id: str, doc_id: str, chunk_id: str | None, **extra: object
) -> dict[str, object]:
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


def _base_dataset(tmp_path: Path) -> Path:
    return _write_dataset(
        tmp_path / "dataset",
        queries=[
            {"id": "q1", "query": "x", "type": "single_hop", "split": "tune"},
            {"id": "q2", "query": "y", "type": "single_hop", "split": "test"},
        ],
        qrels=[
            _qrel("q1", "D1", "c1"),
            _qrel("q2", "D2", "c2"),
        ],
    )


def test_not_executed_run_exports_all_statuses(tmp_path: Path) -> None:
    dataset = _base_dataset(tmp_path)
    outputs = {
        "output_json": tmp_path / "run.json",
        "output_csv": tmp_path / "per-query.csv",
        "output_markdown": tmp_path / "summary.md",
    }
    info = run_retrieval_evaluation(
        dataset,
        k=5,
        output_json=outputs["output_json"],
        output_csv=outputs["output_csv"],
        output_markdown=outputs["output_markdown"],
    )
    assert info["run_status"] == "not_executed"
    assert info["provenance"] == "not_executed"
    assert info["results"]["overall"]["not_executed_count"] == 2
    assert info["results"]["overall"]["attempted_count"] == 0
    assert info["results"]["overall"]["successful_count"] == 0
    assert info["results"]["overall"]["success_rate"] == 0.0
    data = json.loads(outputs["output_json"].read_text(encoding="utf-8"))
    assert data["schema_version"] == "stage07-run-record-v2"
    assert data["dataset_version"] == "test-v1-draft"
    assert outputs["output_csv"].is_file()
    markdown = outputs["output_markdown"].read_text(encoding="utf-8")
    assert "未执行" in markdown
    assert "零填补排名" in markdown
    assert "不得写成真实检索实验结果" in markdown


def test_synthetic_fixture_run_is_explicit_and_marks_missing(tmp_path: Path) -> None:
    dataset = _base_dataset(tmp_path)
    results = [{"query_id": "q1", "status": "ok", "chunk_ids": ["c1"]}]
    info = run_retrieval_evaluation(
        dataset,
        k=5,
        results=results,
        provenance="synthetic_fixture",
    )
    assert info["run_status"] == "results_provided"
    assert info["provenance"] == "synthetic_fixture"
    assert info["results"]["overall"]["attempted_count"] == 1
    assert info["results"]["overall"]["successful_count"] == 1
    assert info["results"]["overall"]["success_rate"] == pytest.approx(0.5)
    assert info["results"]["overall"]["missing_count"] == 1
    assert info["results"]["overall"]["hit"]["chunk"] == pytest.approx(1.0)
    assert "外部提供" in info["note"]


def test_runner_rejects_unknown_query_id(tmp_path: Path) -> None:
    dataset = _base_dataset(tmp_path)
    with pytest.raises(ValueError, match="未知 query_id"):
        run_retrieval_evaluation(
            dataset,
            results=[{"query_id": "unknown", "status": "ok"}],
            provenance="synthetic_fixture",
        )


def test_runner_rejects_structurally_invalid_ok_result(tmp_path: Path) -> None:
    dataset = _base_dataset(tmp_path)
    with pytest.raises(ValueError, match="排名字段或答案字段"):
        run_retrieval_evaluation(
            dataset,
            results=[{"query_id": "q1", "status": "ok"}],
            provenance="synthetic_fixture",
        )


def test_runner_rejects_non_not_executed_provenance_without_results(
    tmp_path: Path,
) -> None:
    dataset = _base_dataset(tmp_path)
    with pytest.raises(ValueError, match="未提供 results"):
        run_retrieval_evaluation(dataset, provenance="real_retrieval")


def test_manifest_supplies_logical_doc_and_semester_mapping(tmp_path: Path) -> None:
    dataset = _write_dataset(
        tmp_path / "dataset",
        queries=[
            {
                "id": "q1",
                "query": "跨学期问题",
                "type": "cross_semester",
                "split": "test",
            }
        ],
        qrels=[
            _qrel("q1", "D1", None, necessary=True),
            _qrel("q1", "D2", None, para_index=2, necessary=True),
        ],
    )
    manifest = {
        "documents": [
            {
                "file_id": "D1",
                "file_name": "D1.pdf",
                "logical_doc_id": "L1",
                "semester": "2024-2025-1",
            },
            {
                "file_id": "D2",
                "file_name": "D2.pdf",
                "logical_doc_id": "L2",
                "semester": "2025-2026-1",
            },
        ]
    }
    manifest_path = tmp_path / "docs_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    info = run_retrieval_evaluation(
        dataset,
        k=5,
        results=[{"query_id": "q1", "status": "ok", "doc_ids": ["D1"]}],
        provenance="synthetic_fixture",
        docs_manifest_path=manifest_path,
    )
    row = info["results"]["per_query"][0]
    assert row["doc_metrics"]["hit"] == 1
    assert row["doc_metrics"]["recall"] == pytest.approx(0.5)
    assert row["cross_semester"]["coverage"] == pytest.approx(0.5)
    assert row["cross_semester"]["hit_semesters"] == ["2024-2025-1"]
