"""阶段八运行时来源绑定守卫离线测试（合成夹具，不依赖真实运行时/付费模型）。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from xuemai_eval.dataset import load_dataset
from xuemai_eval.formal_runner import REAL_ADAPTER_ID, execute_formal_plan
from xuemai_eval.source_binding import (
    PROVENANCE_SCHEMA_VERSION,
    RUNTIME_EXPORT_SCHEMA_VERSION,
    _tracked_source_fingerprint,
    _verify_formal_source_fingerprint,
    verify_source_binding,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
V6_DIR = REPO_ROOT / "evaluation" / "datasets" / "v6-frozen"
BUILD_ID = "fixture-build-0001"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _git_head() -> str:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def build_fixture(base: Path) -> dict:
    """Build internally consistent synthetic source/runtime/export/mapping files."""
    source = base / "source"
    runtime = base / "runtime"
    source.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    _source_queries, source_qrels, _source_meta = load_dataset(V6_DIR)
    # Source dataset files: real frozen logical files copied byte-for-byte.
    shutil.copyfile(V6_DIR / "queries.jsonl", source / "queries.jsonl")
    shutil.copyfile(V6_DIR / "qrels.jsonl", source / "qrels.jsonl")
    shutil.copyfile(V6_DIR / "queries.jsonl", runtime / "queries.jsonl")
    runtime_qrels = []
    for index, source_row in enumerate(source_qrels):
        qid = str(source_row["query_id"])
        doc = str(source_row["doc_id"])
        runtime_qrels.append(
            {
                "query_id": qid,
                "doc_id": doc,
                "chunk_id": f"fixture-chunk-{index:03d}-{qid}",
                "version_id": f"fixture-version-{doc}",
                "verification_scope": "runtime",
                "runtime_map_provenance": "synthetic_fixture",
                "grade": 2,
            }
        )
    _write_jsonl(runtime / "qrels.jsonl", runtime_qrels)

    grouped: dict[str, list[dict]] = {}
    for row in runtime_qrels:
        grouped.setdefault(str(row["doc_id"]), []).append(
            {
                "chunk_id": row["chunk_id"],
                "chunk_type": "child",
                "text": f"fixture text {row['query_id']} {row['chunk_id']}",
            }
        )
    mapping_documents = [
        {
            "file_id": doc_id,
            "logical_doc_id": f"logical-{doc_id}",
            "version_id": f"fixture-version-{doc_id}",
            "file_sha256": hashlib.sha256(doc_id.encode()).hexdigest(),
            "chunks": chunks,
        }
        for doc_id, chunks in sorted(grouped.items())
    ]
    mapping = {
        "schema_version": "stage07-runtime-chunk-map-v3",
        "provenance": "synthetic_fixture",
        "index_build_id": BUILD_ID,
        "documents": mapping_documents,
    }
    mapping_path = runtime / "runtime_chunk_map.json"
    _write_json(mapping_path, mapping)
    map_sha = _sha(mapping_path)
    qrels_sha = _sha(runtime / "qrels.jsonl")

    corpus_combined = "fixture-corpus-combined-sha"
    runtime_binding = {
        "index_build_id": BUILD_ID,
        "runtime_chunk_map_sha256": map_sha,
        "runtime_qrels_sha256": qrels_sha,
        "runtime_manifest_state_sha256": "fixture-manifest-state-sha",
        "index_origin_dataset_version": "v6-frozen",
        "history_only": {
            "q014_version_ids": ["fixture-version-D06", "fixture-version-D07"],
            "q028_version_ids": ["fixture-version-D06"],
        },
    }
    meta = {
        "dataset_version": "v6-frozen",
        "frozen": True,
        "human_verified": False,
        "corpus_fingerprint": {"combined_sha256": corpus_combined},
        "runtime_binding": runtime_binding,
    }
    _write_json(source / "META.json", meta)
    _write_json(runtime / "META.json", meta)
    receipt = {
        "frozen": True,
        "dataset_version": "v6-frozen",
        "frozen_meta_sha256": _sha(source / "META.json"),
        "queries_sha256": _sha(source / "queries.jsonl"),
        "qrels_sha256": _sha(source / "qrels.jsonl"),
        "corpus_fingerprint_combined_sha256": corpus_combined,
    }
    _write_json(source / "FREEZE_RECEIPT.json", receipt)

    export_chunks = [
        {"chunk_id": chunk["chunk_id"], "version_id": f"fixture-version-{doc_id}"}
        for doc_id, chunks in sorted(grouped.items())
        for chunk in chunks
    ]
    export = {
        "schema_version": RUNTIME_EXPORT_SCHEMA_VERSION,
        "provenance": "synthetic_fixture",
        "synthetic_test_only": True,
        "read_only": True,
        "index_build_id": BUILD_ID,
        "runtime_chunk_map_sha256": map_sha,
        "runtime_qrels_sha256": qrels_sha,
        "runtime_manifest_state_sha256": "fixture-manifest-state-sha",
        "corpus_fingerprint_combined_sha256": corpus_combined,
        "collection": "fixture-collection",
        "embedding": {"model": "qwen3-embedding:0.6b", "dimension": 1024},
        "chunks": export_chunks,
        "history_bindings": {
            "q014": {"version_ids": ["fixture-version-D06", "fixture-version-D07"]},
            "q028": {"version_ids": ["fixture-version-D06"]},
        },
    }
    export_path = base / "runtime_export.json"
    _write_json(export_path, export)

    provenance = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "provenance": "synthetic_fixture",
        "synthetic_test_only": True,
        "index_build_id": BUILD_ID,
        "source_dataset": {
            "meta_sha256": _sha(source / "META.json"),
            "queries_sha256": _sha(source / "queries.jsonl"),
            "qrels_sha256": _sha(source / "qrels.jsonl"),
            "freeze_receipt_sha256": _sha(source / "FREEZE_RECEIPT.json"),
        },
        "runtime_meta_sha256": _sha(runtime / "META.json"),
        "runtime_queries_sha256": _sha(runtime / "queries.jsonl"),
        "runtime_qrels_sha256": qrels_sha,
        "runtime_chunk_map_sha256": map_sha,
        "corpus_fingerprint_combined_sha256": corpus_combined,
        "collection": "fixture-collection",
        "embedding_model": "qwen3-embedding:0.6b",
        "embedding_dimension": 1024,
        "git_head": _git_head(),
        "git_dirty": False,
    }
    _write_json(runtime / "PROVENANCE.json", provenance)
    return {
        "source": source,
        "runtime": runtime,
        "export": export_path,
        "mapping": mapping_path,
        "provenance": provenance,
        "export_data": export,
        "mapping_data": mapping,
    }


def _verify(fixture: dict, *, allow_fixture: bool = True, check_git: bool = True) -> dict:
    return verify_source_binding(
        dataset_dir=fixture["source"],
        runtime_input_dir=fixture["runtime"],
        runtime_export_path=fixture["export"],
        repo_root=REPO_ROOT,
        mapping_path=fixture["mapping"],
        allow_fixture=allow_fixture,
        check_git=check_git,
        require_clean_git=not allow_fixture,
    )


def _failed_ids(report: dict) -> set[str]:
    return {str(item["id"]) for item in report["checks"] if not item["ok"]}


def test_fixture_binding_ok(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    report = _verify(fixture)
    assert report["ok"] is True, report["blockers"]
    assert len(report["checks"]) == 13  # load_inputs + 12 validation checks
    assert all(item["ok"] for item in report["checks"])


def test_formal_source_fingerprint_is_recomputed_and_mismatch_rejected():
    actual, tracked_count = _tracked_source_fingerprint(REPO_ROOT)
    assert len(actual) == 64 and tracked_count > 100
    provenance = {"source_fingerprint_sha256": actual}
    export = {"source_fingerprint_sha256": actual}
    detail = _verify_formal_source_fingerprint(provenance, export, REPO_ROOT)
    assert actual[:16] in detail and str(tracked_count) in detail

    export["source_fingerprint_sha256"] = "0" * 64
    with pytest.raises(AssertionError, match="provenance/export"):
        _verify_formal_source_fingerprint(provenance, export, REPO_ROOT)
    export["source_fingerprint_sha256"] = actual
    provenance["source_fingerprint_sha256"] = "0" * 64
    export["source_fingerprint_sha256"] = "0" * 64
    with pytest.raises(AssertionError, match="source fingerprint mismatch"):
        _verify_formal_source_fingerprint(provenance, export, REPO_ROOT)
    with pytest.raises(AssertionError, match="missing source_fingerprint"):
        _verify_formal_source_fingerprint({}, export, REPO_ROOT)


def test_real_mode_rejects_fixture_markers(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    report = _verify(fixture, allow_fixture=False, check_git=False)
    assert report["ok"] is False
    failed = _failed_ids(report)
    assert "source_dataset_identity" in failed
    assert "provenance_mode_and_export_trust" in failed
    assert "runtime_mapping_sha_binding" in failed


def test_stale_index_build_id_rejected(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    export = json.loads(fixture["export"].read_text(encoding="utf-8"))
    export["index_build_id"] = "stale-old-build"
    _write_json(fixture["export"], export)
    report = _verify(fixture)
    assert report["ok"] is False
    assert "index_build_id_binding" in _failed_ids(report)


def test_provenance_self_consistent_but_mapping_tampered_rejected(
    tmp_path: Path,
) -> None:
    fixture = build_fixture(tmp_path)
    mapping = json.loads(fixture["mapping"].read_text(encoding="utf-8"))
    mapping["documents"][0]["chunks"][0]["chunk_id"] = "forged-chunk-id"
    _write_json(fixture["mapping"], mapping)
    report = _verify(fixture)
    assert report["ok"] is False
    failed = _failed_ids(report)
    assert "runtime_mapping_sha_binding" in failed
    assert "mapping_export_qrels_chunk_identity" in failed


def test_runtime_qrels_chunk_tamper_rejected(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    qrels_path = fixture["runtime"] / "qrels.jsonl"
    rows = [json.loads(line) for line in qrels_path.read_text(encoding="utf-8").splitlines()]
    rows[0]["chunk_id"] = "forged-runtime-chunk"
    _write_jsonl(qrels_path, rows)
    report = _verify(fixture)
    assert report["ok"] is False
    failed = _failed_ids(report)
    assert "derived_input_identity" in failed
    assert "mapping_export_qrels_chunk_identity" in failed


def test_embedding_or_collection_mismatch_rejected(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    export = json.loads(fixture["export"].read_text(encoding="utf-8"))
    export["embedding"]["dimension"] = 768
    _write_json(fixture["export"], export)
    report = _verify(fixture)
    assert report["ok"] is False
    assert "runtime_identity_and_embedding" in _failed_ids(report)

    fixture2 = build_fixture(tmp_path / "second")
    export2 = json.loads(fixture2["export"].read_text(encoding="utf-8"))
    export2["collection"] = "another-collection"
    _write_json(fixture2["export"], export2)
    report2 = _verify(fixture2)
    assert report2["ok"] is False
    assert "runtime_identity_and_embedding" in _failed_ids(report2)


def test_history_scope_binding_rejects_wrong_versions_and_extra_queries(
    tmp_path: Path,
) -> None:
    fixture = build_fixture(tmp_path)
    export = json.loads(fixture["export"].read_text(encoding="utf-8"))
    export["history_bindings"]["q028"]["version_ids"] = ["fixture-version-D07"]
    _write_json(fixture["export"], export)
    report = _verify(fixture)
    assert report["ok"] is False
    assert "history_scope_binding" in _failed_ids(report)

    fixture2 = build_fixture(tmp_path / "second")
    export2 = json.loads(fixture2["export"].read_text(encoding="utf-8"))
    export2["history_bindings"]["q001"] = {"version_ids": ["fixture-version-D01"]}
    _write_json(fixture2["export"], export2)
    report2 = _verify(fixture2)
    assert report2["ok"] is False
    assert "history_scope_binding" in _failed_ids(report2)


class _FakeRealAdapter:
    """Never executes; proves real-mode guards reject before adapter calls."""

    adapter_id = REAL_ADAPTER_ID
    synthetic_test_only = False

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, **kwargs: object) -> dict:
        self.calls += 1
        raise AssertionError("真实适配器不得在来源绑定失败时被调用")


def _real_plan(tmp_path: Path, fixture: dict, **overrides: object) -> dict:
    plan: dict = {
        "experiment_id": "exp1_vector_hybrid",
        "groups": ["vector"],
        "dataset_version": "v6-frozen",
        "split": "test",
        "runtime_input_dir": str(fixture["runtime"]),
        "runtime_export": str(fixture["export"]),
        "mapping_path": str(fixture["mapping"]),
        "mode": "real",
        "allow_paid": True,
        "adapter": REAL_ADAPTER_ID,
        "models": {"embedding": "qwen3-embedding:0.6b"},
        "retrieval_params": {"top_k": 10},
        "budget": {
            "authorization_id": "offline-guard-test",
            "batch_id": "offline-guard-batch",
            "state_file": str(tmp_path / "real-out" / "cost.sqlite3"),
            "max_calls": 10,
            "max_http_calls": 20,
            "max_cost_cny": 1.0,
        },
        "seed": 42,
        "run_id": "real-guard-test",
        "output_dir": str(tmp_path / "real-out"),
    }
    plan.update(overrides)
    return plan


def test_real_execute_rejects_fixture_binding_before_adapter_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = build_fixture(tmp_path)
    monkeypatch.setenv("XUEMAI_ALLOW_PAID_VERIFICATION", "1")
    monkeypatch.setenv("XUEMAI_ALLOW_FORMAL_EXPERIMENT", "1")
    adapter = _FakeRealAdapter()
    result = execute_formal_plan(
        _real_plan(tmp_path, fixture), repo_root=REPO_ROOT, adapter=adapter
    )
    assert result["ok"] is False
    assert adapter.calls == 0
    assert any("来源绑定守卫拒绝" in blocker for blocker in result["blockers"])
    assert not (tmp_path / "real-out").exists()


def test_real_adapter_id_must_match_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = build_fixture(tmp_path)
    monkeypatch.setenv("XUEMAI_ALLOW_PAID_VERIFICATION", "1")
    monkeypatch.setenv("XUEMAI_ALLOW_FORMAL_EXPERIMENT", "1")
    adapter = _FakeRealAdapter()
    # Plan is contract-valid; the registered adapter object has the wrong identity.
    adapter.adapter_id = "another-real-adapter"
    result = execute_formal_plan(
        _real_plan(tmp_path, fixture),
        repo_root=REPO_ROOT,
        adapter=adapter,
    )
    assert result["ok"] is False
    assert adapter.calls == 0
    assert any("adapter_id 与计划不一致" in blocker for blocker in result["blockers"])
