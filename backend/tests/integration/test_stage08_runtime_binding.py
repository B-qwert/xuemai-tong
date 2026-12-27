"""Actual stage-07 frozen runtime -> independent stage-08 dirty binding proof.

This integration-style test reads the real retained runtime through a copy and
never opens the source for writes. It is skipped only when the external stage-07
delivery is not present in this local workspace.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from app.rag.indexing.store import ChromaVectorStore
from app.services.runtime_binding import (
    DEFAULT_COLLECTION,
    DEFAULT_EMBEDDING_MODEL,
    ENGINEERING_PURPOSE,
    RUNTIME_STATE_SCHEMA,
    sha256_file,
    write_runtime_binding_package,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO = Path(__file__).resolve().parents[3]
PROJECT_ROOT = REPO.parent
STAGE7 = PROJECT_ROOT / "stage-07-integration-work"
ORIGINAL = STAGE7 / "final-delivery" / "runtime-v6-data"
DATASET = REPO / "evaluation" / "datasets" / "v6-frozen"
MAPPING = STAGE7 / "final-delivery" / "runtime-mapping" / "stage07-v6-runtime-chunk-map.json"
RUNTIME_QRELS = STAGE7 / "final-delivery" / "runtime-qrels-v6" / "qrels.jsonl"
STATE = STAGE7 / "final-delivery" / "runtime-ingestion-state-v6.json"

pytestmark = pytest.mark.skipif(
    not ORIGINAL.is_dir() or not MAPPING.is_file(),
    reason="external stage-07 retained runtime is not present in this workspace",
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_real_runtime_binding_is_cross_checked_and_original_is_unchanged(tmp_path):
    before = {
        str(path.relative_to(ORIGINAL)).replace("\\", "/"): _sha(path)
        for path in sorted(ORIGINAL.rglob("*"))
        if path.is_file()
    }
    assert len(before) == 14

    copy = tmp_path / "runtime-read-copy"
    copy.mkdir()
    shutil.copyfile(ORIGINAL / "runtime.sqlite3", copy / "runtime.sqlite3")
    shutil.copytree(ORIGINAL / "chroma", copy / "chroma")
    shutil.copytree(ORIGINAL / "storage", copy / "storage")

    engine = create_engine(f"sqlite:///{copy / 'runtime.sqlite3'}")
    store = ChromaVectorStore(persist_dir=copy / "chroma", collection_name=DEFAULT_COLLECTION)
    git_head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain=v1"],
        cwd=REPO,
        check=True,
        capture_output=True,
    ).stdout
    out_dir = tmp_path / "stage08-binding"
    with Session(engine) as session:
        result = write_runtime_binding_package(
            out_dir,
            session,
            store,
            runtime_root=copy,
            dataset_dir=DATASET,
            mapping_path=MAPPING,
            runtime_qrels_path=RUNTIME_QRELS,
            manifest_state_path=STATE,
            embedding_model=DEFAULT_EMBEDDING_MODEL,
            generated_at="2026-12-25T10:55:00+08:00",
            purpose=ENGINEERING_PURPOSE,
            git_head=git_head,
            git_dirty=bool(status.strip()),
            git_status_sha256=hashlib.sha256(status).hexdigest(),
        )
    engine.dispose()

    export = result["export"]
    provenance = result["provenance"]
    assert export["schema_version"] == RUNTIME_STATE_SCHEMA
    assert export["provenance"] == "real_runtime" and export["read_only"] is True
    assert export["synthetic_test_only"] is False
    assert export["purpose"] == ENGINEERING_PURPOSE
    assert export["formal_experiment_ready"] is False
    assert export["index_build_id"] == "stage07-delivery-6cb4287151de"
    assert export["collection"] == "xuemai_stage07_final_delivery_v6"
    assert export["embedding"] == {"model": "qwen3-embedding:0.6b", "dimension": 1024}
    vector_fps = export["vector_content_sha256_by_chunk_id"]
    assert isinstance(vector_fps, dict) and len(vector_fps) == 38
    assert all(len(value) == 64 for value in vector_fps.values())
    assert len(export["vector_content_fingerprint_sha256"]) == 64
    child_ids = {chunk["chunk_id"] for chunk in export["chunks"] if chunk["chunk_type"] == "child"}
    assert set(vector_fps) == child_ids
    assert export["counts"] == {
        "mapped_versions": 8,
        "mapped_chunks": 75,
        "parent_chunks": 37,
        "child_chunks": 38,
        "published_embeddings": 38,
        "qrel_rows": 68,
        "qrel_unique_queries": 34,
    }
    assert export["sqlite_counts"] == {"documents": 7, "versions": 8, "chunks": 75}
    assert export["history_bindings"] == {
        "q014": {
            "version_ids": [
                "93552cd1-e7de-4506-ac58-973d7aff1b5b",
                "6a30d751-9ce8-440b-b318-053e35ad6990",
            ]
        },
        "q028": {"version_ids": ["93552cd1-e7de-4506-ac58-973d7aff1b5b"]},
    }
    by_file = {
        item["file_id"]: item for item in export["versions"] if item["file_id"] in {"D06", "D07"}
    }
    assert len(by_file) == 2
    assert by_file["D06"]["is_current"] is False
    assert by_file["D07"]["is_current"] is True
    assert by_file["D06"]["document_id"] == by_file["D07"]["document_id"]
    assert export["runtime_files_sha256"] == before

    assert provenance["schema_version"] == "stage08-runtime-eval-provenance-v1"
    assert provenance["provenance"] == "real_runtime"
    assert provenance["synthetic_test_only"] is False
    assert provenance["purpose"] == ENGINEERING_PURPOSE
    assert provenance["formal_experiment_ready"] is False
    assert provenance["git_head"] == git_head
    actual_dirty = bool(status.strip())
    assert provenance["git_dirty"] is actual_dirty
    assert export["git_dirty"] is actual_dirty
    assert provenance["runtime_build_git_sha"] == "6f9a5a32a67d5b43035ef6f7989ea3bd9102dbf2"
    assert provenance["runtime_build_worktree_dirty"] is True
    assert provenance["corpus_fingerprint_combined_sha256"] == (
        "f8750363dab249256184ef722a327241f83de6a44c2e8bdb1b46bb7167aa6ae8"
    )
    assert provenance["index_build_id"] == "stage07-delivery-6cb4287151de"
    assert provenance["runtime_chunk_map_sha256"] == sha256_file(MAPPING)
    assert provenance["runtime_manifest_state_sha256"] == sha256_file(STATE)
    assert provenance["runtime_qrels_sha256"] == sha256_file(RUNTIME_QRELS)
    assert provenance["runtime_export_sha256"] == sha256_file(out_dir / "runtime_export.json")

    assert (out_dir / "META.json").read_bytes() == (DATASET / "META.json").read_bytes()
    assert (out_dir / "queries.jsonl").read_bytes() == (DATASET / "queries.jsonl").read_bytes()
    assert (out_dir / "qrels.jsonl").read_bytes() == RUNTIME_QRELS.read_bytes()
    assert (out_dir / "runtime_chunk_map.json").read_bytes() == MAPPING.read_bytes()
    assert (
        len(json.loads((out_dir / "runtime_export.json").read_text(encoding="utf-8"))["chunks"])
        == 75
    )
    assert (out_dir / "binding_manifest.json").is_file()
    assert (out_dir / "PROVENANCE.json").is_file()

    after = {
        str(path.relative_to(ORIGINAL)).replace("\\", "/"): _sha(path)
        for path in sorted(ORIGINAL.rglob("*"))
        if path.is_file()
    }
    assert after == before
