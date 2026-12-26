"""Read-only stage-08 runtime binding exporter.

The exporter reads an already-built runtime snapshot and emits an independently
verifiable, stage-08 provenance package. It never builds an index, never edits
the frozen dataset, and never modifies the source runtime. Callers that need a
writable Chroma client should run against an external copy and pass that copy's
``ChromaVectorStore``; the package records the source artifact hashes separately.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chunk, Document, DocumentVersion

RUNTIME_STATE_SCHEMA = "stage08-runtime-state-v1"
PROVENANCE_SCHEMA = "stage08-runtime-eval-provenance-v1"
EXPORTER_ID = "stage08-runtime-binding-exporter-v1"
DEFAULT_COLLECTION = "xuemai_stage07_final_delivery_v6"
DEFAULT_EMBEDDING_MODEL = "qwen3-embedding:0.6b"
ENGINEERING_PURPOSE = "engineering_validation_only"
FORMAL_PURPOSE = "formal_experiment"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _vector_content_sha256(vector: list[float]) -> str:
    """Stable digest of actual stored vector values (little-endian float32)."""
    if not all(math.isfinite(float(value)) for value in vector):
        raise ValueError("stored vector cannot be encoded as finite float32")
    try:
        packed = struct.pack(f"<{len(vector)}f", *(float(value) for value in vector))
    except (OverflowError, struct.error, TypeError) as exc:
        raise ValueError("stored vector cannot be encoded as finite float32") from exc
    return _sha256_bytes(packed)


def _vector_fingerprint_aggregate(fingerprints: dict[str, str]) -> str:
    encoded = json.dumps(
        fingerprints, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return _sha256_bytes(encoded)


def sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path.name}")
    return value


def _flatten_mapping(
    mapping: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    documents = mapping.get("documents")
    if not isinstance(documents, list) or not documents:
        raise ValueError("runtime mapping has no documents")
    flat_chunks: list[dict[str, Any]] = []
    chunk_map: dict[str, dict[str, Any]] = {}
    seen_versions: set[str] = set()
    for document in documents:
        if not isinstance(document, dict) or not document.get("version_id"):
            raise ValueError("runtime mapping document missing version_id")
        file_id = document.get("file_id")
        version_id = document["version_id"]
        if not isinstance(file_id, str) or not file_id:
            raise ValueError("runtime mapping document missing file_id")
        if version_id in seen_versions:
            raise ValueError("duplicate version_id in runtime mapping")
        seen_versions.add(version_id)
        for chunk in document.get("chunks", []) or []:
            chunk_id = chunk.get("chunk_id")
            if not isinstance(chunk_id, str) or not chunk_id:
                raise ValueError("runtime mapping chunk missing chunk_id")
            if chunk_id in chunk_map:
                raise ValueError("duplicate chunk_id in runtime mapping")
            item = {
                **chunk,
                "file_id": file_id,
                "doc_id": file_id,
                "document_id": document.get("document_id"),
                "version_id": version_id,
            }
            flat_chunks.append(item)
            chunk_map[chunk_id] = item
    return flat_chunks, chunk_map


def _load_runtime_rows(
    session: Session,
    mapping: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, Chunk], list[dict[str, Any]]]:
    mapping_versions = {
        document["version_id"]: document
        for document in mapping.get("documents", [])
        if isinstance(document, dict) and document.get("version_id")
    }
    rows = session.execute(
        select(DocumentVersion, Document).join(Document, Document.id == DocumentVersion.document_id)
    ).all()
    db_versions: dict[str, dict[str, Any]] = {}
    for version, document in rows:
        db_versions[version.id] = {
            "version_id": version.id,
            "document_id": version.document_id,
            "version_no": version.version_no,
            "file_name": version.file_name,
            "file_ext": version.file_ext,
            "file_size": version.file_size,
            "sha256": version.sha256,
            "status": version.status,
            "chunk_count": version.chunk_count,
            "parent_chunk_count": version.parent_chunk_count,
            "is_current": document.current_version_id == version.id,
            "document_deleted": document.deleted_at is not None,
            "current_version_id": document.current_version_id,
            "user_id": document.user_id,
        }
    if set(db_versions) != set(mapping_versions):
        raise ValueError("runtime mapping versions do not equal SQLite versions")
    chunks = list(session.scalars(select(Chunk).order_by(Chunk.id.asc())).all())
    return (
        db_versions,
        {chunk.id: chunk for chunk in chunks},
        [
            {
                "chunk_id": chunk.id,
                "version_id": chunk.version_id,
                "parent_id": chunk.parent_id,
                "chunk_type": chunk.chunk_type,
                "content_hash": chunk.content_hash,
                "chunk_index": chunk.chunk_index,
            }
            for chunk in chunks
        ],
    )


def _validate_mapping_vs_sqlite(
    mapping: dict[str, Any], db_versions: dict[str, dict[str, Any]], db_chunks: dict[str, Chunk]
) -> None:
    for document in mapping.get("documents", []):
        version_id = document.get("version_id")
        actual = db_versions.get(version_id)
        if actual is None:
            raise ValueError(f"mapping version missing from SQLite: {version_id}")
        checks = {
            "document_id": actual["document_id"],
            "version_no": actual["version_no"],
            "file_sha256": actual["sha256"],
            "file_size": actual["file_size"],
            "file_name": actual["file_name"],
            "file_ext": actual["file_ext"],
            "is_current": actual["is_current"],
            "version_status": actual["status"],
        }
        for key, value in checks.items():
            if document.get(key) != value:
                raise ValueError(
                    f"mapping/SQLite mismatch version={version_id} field={key} "
                    f"mapping={document.get(key)!r} sqlite={value!r}"
                )
    mapping_chunk_ids = {
        chunk.get("chunk_id")
        for document in mapping.get("documents", [])
        for chunk in document.get("chunks", []) or []
    }
    if mapping_chunk_ids != set(db_chunks):
        raise ValueError("runtime mapping chunks do not equal SQLite chunks")
    for document in mapping.get("documents", []):
        version_id = document.get("version_id")
        for chunk in document.get("chunks", []) or []:
            actual = db_chunks.get(chunk.get("chunk_id"))
            if actual is None:
                raise ValueError(f"mapping chunk missing from SQLite: {chunk.get('chunk_id')}")
            checks = {
                "version_id": actual.version_id,
                "chunk_type": actual.chunk_type,
                "parent_chunk_id": actual.parent_id,
                "content_hash": actual.content_hash,
                "chunk_index": actual.chunk_index,
            }
            for key, value in checks.items():
                if chunk.get(key) != value:
                    raise ValueError(
                        f"mapping/SQLite chunk mismatch chunk={chunk.get('chunk_id')} field={key}"
                    )
            if actual.chunk_type == "child" and not actual.parent_id:
                raise ValueError(f"child chunk missing parent_id: {actual.id}")
            if actual.chunk_type == "parent" and actual.parent_id is not None:
                raise ValueError(f"parent chunk has parent_id: {actual.id}")


def _validate_chroma(
    session: Session,
    store: Any,
    *,
    mapping: dict[str, Any],
    db_chunks: dict[str, Chunk],
) -> tuple[str, int, list[str], dict[str, str]]:
    child_ids = sorted(chunk.id for chunk in db_chunks.values() if chunk.chunk_type == "child")
    collection = getattr(store, "collection_name", None)
    if not isinstance(collection, str) or not collection:
        raise ValueError("store missing collection name")
    if not hasattr(store, "collection_metadata"):
        raise ValueError("store missing collection metadata reader")
    count = store.count_records()
    if int(count) != len(child_ids):
        raise ValueError(f"Chroma count {count} != SQLite child count {len(child_ids)}")
    # count_records checks existence read-only; only a real existing collection
    # reaches collection_metadata. Reject non-cosine HNSW spaces explicitly.
    space = store.collection_metadata().get("hnsw:space")
    if space != "cosine":
        raise ValueError(f"Chroma collection hnsw:space must be cosine, got {space!r}")
    mapping_docs = {
        str(document.get("version_id")): document
        for document in mapping.get("documents", [])
        if isinstance(document, dict) and document.get("version_id")
    }
    chunk_docs: dict[str, dict[str, Any]] = {}
    for document in mapping_docs.values():
        for chunk in document.get("chunks", []) or []:
            if isinstance(chunk, dict) and chunk.get("chunk_id"):
                chunk_docs[str(chunk["chunk_id"])] = document
    raw = store.get(child_ids, include_embeddings=True)
    ids = list(raw.get("ids") or [])
    if set(ids) != set(child_ids) or len(ids) != len(child_ids):
        raise ValueError("Chroma ids do not equal SQLite child chunk ids")
    metadatas = list(raw.get("metadatas") or [])
    embeddings = list(raw.get("embeddings") if raw.get("embeddings") is not None else [])
    if len(metadatas) != len(ids) or len(embeddings) != len(ids):
        raise ValueError("Chroma get returned inconsistent arrays")
    dimensions: set[int] = set()
    user_id = mapping.get("user_id")
    fingerprints: dict[str, str] = {}
    for chunk_id, metadata, embedding in zip(ids, metadatas, embeddings, strict=True):
        metadata = metadata or {}
        actual = db_chunks.get(chunk_id)
        if actual is None:
            raise ValueError(f"Chroma chunk missing from SQLite: {chunk_id}")
        document = chunk_docs.get(chunk_id)
        if document is None:
            raise ValueError(f"Chroma chunk missing from runtime mapping: {chunk_id}")
        if metadata.get("chunk_id") != chunk_id:
            raise ValueError(f"Chroma metadata chunk_id mismatch: {chunk_id}")
        if metadata.get("document_id") != document.get("document_id"):
            raise ValueError(f"Chroma metadata document_id mismatch: {chunk_id}")
        if metadata.get("user_id") != user_id:
            raise ValueError(f"Chroma metadata user_id mismatch: {chunk_id}")
        if metadata.get("version_id") != actual.version_id:
            raise ValueError(f"Chroma metadata version_id mismatch: {chunk_id}")
        if metadata.get("parent_id") != actual.parent_id:
            raise ValueError(f"Chroma metadata parent_id mismatch: {chunk_id}")
        if (
            metadata.get("parent_chunk_id") is not None
            and metadata.get("parent_chunk_id") != actual.parent_id
        ):
            raise ValueError(f"Chroma metadata parent_chunk_id mismatch: {chunk_id}")
        if metadata.get("content_hash") != actual.content_hash:
            raise ValueError(f"Chroma metadata content_hash mismatch: {chunk_id}")
        if metadata.get("indexing_status") != "published":
            raise ValueError(f"Chroma embedding not published: {chunk_id}")
        for key in ("course_id", "semester_id", "doc_type", "file_ext"):
            expected_value = document.get(key)
            if expected_value is not None and metadata.get(key) != expected_value:
                raise ValueError(f"Chroma metadata {key} mismatch: {chunk_id}")
        vector = list(embedding)
        if not vector:
            raise ValueError(f"Chroma embedding empty: {chunk_id}")
        if not all(
            isinstance(value, (int, float)) and math.isfinite(float(value)) for value in vector
        ):
            raise ValueError(f"Chroma embedding non-finite: {chunk_id}")
        dimensions.add(len(vector))
        if metadata.get("vector_dim") != len(vector):
            raise ValueError(f"Chroma vector_dim metadata mismatch: {chunk_id}")
        fingerprints[chunk_id] = _vector_content_sha256([float(value) for value in vector])
    if len(dimensions) != 1:
        raise ValueError(f"Chroma vectors have differing dimensions: {sorted(dimensions)}")
    dimension = next(iter(dimensions))
    if dimension <= 0:
        raise ValueError("Chroma dimension must be positive")
    return collection, dimension, child_ids, fingerprints


def validate_runtime_content(
    session: Session,
    store: Any,
    *,
    mapping: dict[str, Any],
    export: dict[str, Any],
) -> dict[str, Any]:
    """Re-validate an actual runtime against its mapping, SQLite and export.

    This is read-only with respect to SQLite. Chroma reads may cause Chroma to
    refresh transient metadata (e.g. length.bin), which is why file inventory
    checks treat Chroma separately. Vector content is verified with per-id
    float32 digests, not merely counts/dimensions/metadata.
    """
    if not isinstance(export, dict):
        raise ValueError("runtime export must be an object")
    db_versions, db_chunks, _ = _load_runtime_rows(session, mapping)
    _validate_mapping_vs_sqlite(mapping, db_versions, db_chunks)
    collection, dimension, child_ids, fingerprints = _validate_chroma(
        session, store, mapping=mapping, db_chunks=db_chunks
    )
    if collection != export.get("collection"):
        raise ValueError("actual collection differs from runtime export")
    embedding = export.get("embedding") or {}
    if dimension != embedding.get("dimension"):
        raise ValueError("actual embedding dimension differs from runtime export")
    counts = export.get("counts") or {}
    if "published_embeddings" in counts and counts["published_embeddings"] != len(child_ids):
        raise ValueError("actual vector count differs from runtime export counts")

    export_chunks = export.get("chunks")
    if isinstance(export_chunks, list):
        export_by_id = {
            str(item.get("chunk_id")): item
            for item in export_chunks
            if isinstance(item, dict) and item.get("chunk_id")
        }
        export_child_ids = {
            str(item.get("chunk_id"))
            for item in export_chunks
            if isinstance(item, dict) and item.get("chunk_type") == "child"
        }
        if export_child_ids != set(child_ids):
            raise ValueError("actual vector ids differ from runtime export child chunks")
        for chunk_id in child_ids:
            exported = export_by_id.get(chunk_id)
            actual = db_chunks[chunk_id]
            if exported is None:
                raise ValueError(f"actual child chunk absent from export: {chunk_id}")
            checks = {
                "version_id": actual.version_id,
                "chunk_type": actual.chunk_type,
                "parent_chunk_id": actual.parent_id,
                "chunk_index": actual.chunk_index,
                "content_hash": actual.content_hash,
            }
            for key, expected_value in checks.items():
                if exported.get(key) != expected_value:
                    raise ValueError(
                        f"actual child chunk differs from export: {chunk_id} field={key}"
                    )

    export_versions = export.get("versions")
    if isinstance(export_versions, list):
        exported_versions = {
            str(item.get("version_id")): item
            for item in export_versions
            if isinstance(item, dict) and item.get("version_id")
        }
        if set(exported_versions) != set(db_versions):
            raise ValueError("actual SQLite versions differ from runtime export")
        for version_id, exported in exported_versions.items():
            actual_version = db_versions[version_id]
            if exported.get("is_current") != bool(actual_version["is_current"]):
                raise ValueError(f"current-version status differs from export: {version_id}")
            if exported.get("version_status") != actual_version["status"]:
                raise ValueError(f"version_status differs from export: {version_id}")
            if exported.get("document_id") != actual_version["document_id"]:
                raise ValueError(f"version document_id differs from export: {version_id}")

    exported_fingerprints = export.get("vector_content_sha256_by_chunk_id")
    if exported_fingerprints is not None:
        if not isinstance(exported_fingerprints, dict) or exported_fingerprints != fingerprints:
            raise ValueError("actual vector content differs from runtime export fingerprints")
        if export.get("vector_content_fingerprint_sha256") != _vector_fingerprint_aggregate(
            fingerprints
        ):
            raise ValueError("runtime export vector fingerprint aggregate mismatch")
    elif "vector_content_fingerprint_sha256" in export:
        raise ValueError("runtime export has vector aggregate without per-vector fingerprints")
    return {
        "collection": collection,
        "dimension": dimension,
        "child_ids": child_ids,
        "vector_content_sha256_by_chunk_id": fingerprints,
        "vector_content_fingerprint_sha256": _vector_fingerprint_aggregate(fingerprints),
    }


def _validate_qrels(
    *,
    qrels_path: Path,
    mapping: dict[str, Any],
    chunk_map: dict[str, dict[str, Any]],
) -> tuple[int, int, list[str]]:
    rows: list[dict[str, Any]] = []
    for raw in qrels_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        if not isinstance(row, dict):
            raise ValueError("runtime qrel row is not an object")
        rows.append(row)
    if not rows:
        raise ValueError("runtime qrels empty")
    query_ids: list[str] = []
    for row in rows:
        query_id = row.get("query_id")
        if isinstance(query_id, str) and query_id not in query_ids:
            query_ids.append(query_id)
        chunk_id = row.get("chunk_id")
        chunk = chunk_map.get(chunk_id)
        if chunk is None:
            raise ValueError(f"qrel chunk missing from mapping: {chunk_id}")
        if row.get("version_id") != chunk.get("version_id"):
            raise ValueError(f"qrel version does not match mapping: {query_id} {chunk_id}")
        if row.get("doc_id") != chunk.get("file_id"):
            raise ValueError(f"qrel doc_id does not match mapping file_id: {query_id} {chunk_id}")
        if row.get("verification_scope") != "runtime":
            raise ValueError(f"qrel verification_scope is not runtime: {query_id}")
        if row.get("runtime_map_provenance") != "real_runtime":
            raise ValueError(f"qrel runtime_map_provenance is not real_runtime: {query_id}")
    return len(rows), len(query_ids), query_ids


def build_runtime_export(
    session: Session,
    store: Any,
    *,
    runtime_root: Path,
    dataset_dir: Path,
    mapping_path: Path,
    runtime_qrels_path: Path,
    manifest_state_path: Path,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    generated_at: str | None = None,
    purpose: str = ENGINEERING_PURPOSE,
    git_head: str | None = None,
    git_dirty: bool | None = None,
    git_status_sha256: str | None = None,
    source_fingerprint_sha256: str | None = None,
) -> dict[str, Any]:
    """Inspect real SQLite/Chroma/storage and return an export object.

    The checks fail closed on any mismatch; values in the output are measured
    from the actual snapshot, not copied from the expected contract constants.
    """
    runtime_root = Path(runtime_root)
    dataset_dir = Path(dataset_dir)
    mapping_path = Path(mapping_path)
    runtime_qrels_path = Path(runtime_qrels_path)
    manifest_state_path = Path(manifest_state_path)
    generated_at = generated_at or _utc_now()
    meta_path = dataset_dir / "META.json"
    meta = _read_json(meta_path)
    binding = meta.get("runtime_binding") or {}
    if meta.get("dataset_version") != "v6-frozen" or meta.get("frozen") is not True:
        raise ValueError("dataset_dir is not the v6-frozen authoritative META")
    mapping = _read_json(mapping_path)
    if mapping.get("schema_version") != "stage07-runtime-chunk-map-v3":
        raise ValueError("mapping schema is not stage07-runtime-chunk-map-v3")
    if mapping.get("provenance") != "real_runtime":
        raise ValueError("mapping provenance is not real_runtime")
    index_build_id = binding.get("index_build_id")
    if not isinstance(index_build_id, str) or not index_build_id:
        raise ValueError("frozen META missing runtime_binding.index_build_id")
    if mapping.get("index_build_id") != index_build_id:
        raise ValueError("mapping index_build_id != frozen META index_build_id")
    state = _read_json(manifest_state_path)
    if state.get("index_build_id") != index_build_id:
        raise ValueError("manifest state index_build_id != frozen META index_build_id")

    actual_hashes = {
        "runtime_chunk_map_sha256": sha256_file(mapping_path),
        "runtime_manifest_state_sha256": sha256_file(manifest_state_path),
        "runtime_qrels_sha256": sha256_file(runtime_qrels_path),
    }
    for key, value in actual_hashes.items():
        if binding.get(key) != value:
            raise ValueError(f"{key} actual {value} != frozen META {binding.get(key)}")

    # Capture the pristine runtime inventory before opening/querying Chroma or
    # SQLite. SQLite WAL/SHM sidecars (and Chroma's transient read metadata) are
    # not original runtime artifacts and must not pollute the binding identity.
    runtime_files = {
        str(path.relative_to(runtime_root)).replace("\\", "/"): sha256_file(path)
        for path in sorted(runtime_root.rglob("*"))
        if path.is_file()
        and path.name
        not in {"runtime.sqlite3-wal", "runtime.sqlite3-shm", "runtime.sqlite3-journal"}
    }
    if not runtime_files:
        raise ValueError("runtime_root has no files")

    flat_chunks, chunk_map = _flatten_mapping(mapping)
    db_versions, db_chunks, _db_chunk_rows = _load_runtime_rows(session, mapping)
    _validate_mapping_vs_sqlite(mapping, db_versions, db_chunks)
    collection, dimension, child_ids, vector_fingerprints = _validate_chroma(
        session, store, mapping=mapping, db_chunks=db_chunks
    )
    vector_fingerprint = _vector_fingerprint_aggregate(vector_fingerprints)
    qrel_rows, qrel_unique_queries, _qrel_query_ids = _validate_qrels(
        qrels_path=runtime_qrels_path, mapping=mapping, chunk_map=chunk_map
    )
    expected_qrel_count = meta.get("qrel_count")
    if isinstance(expected_qrel_count, int) and qrel_rows != expected_qrel_count:
        raise ValueError(f"runtime qrels rows {qrel_rows} != META qrel_count {expected_qrel_count}")

    storage_checked: list[str] = []
    for document in mapping.get("documents", []):
        version_id = document["version_id"]
        row = session.get(DocumentVersion, version_id)
        if row is None or not row.file_path:
            raise ValueError(f"version missing file_path: {version_id}")
        file_path = runtime_root / "storage" / row.file_path
        actual_sha = sha256_file(file_path)
        if actual_sha != row.sha256:
            raise ValueError(f"runtime storage hash != version.sha256: {version_id}")
        storage_checked.append(version_id)

    versions: list[dict[str, Any]] = []
    for document in sorted(mapping.get("documents", []), key=lambda item: item.get("file_id", "")):
        version_id = document["version_id"]
        actual = db_versions[version_id]
        versions.append(
            {
                "file_id": document["file_id"],
                "doc_id": document["file_id"],
                "logical_doc_id": document.get("logical_doc_id"),
                "document_id": document["document_id"],
                "version_id": version_id,
                "version_no": document["version_no"],
                "is_current": bool(actual["is_current"]),
                "version_status": actual["status"],
                "file_name": actual["file_name"],
                "file_ext": actual["file_ext"],
                "file_size": actual["file_size"],
                "file_sha256": actual["sha256"],
                "document_title": document.get("document_title"),
                "doc_type": document.get("doc_type"),
            }
        )
    chunks: list[dict[str, Any]] = []
    for document in mapping.get("documents", []):
        for chunk in document.get("chunks", []) or []:
            chunks.append(
                {
                    "chunk_id": chunk["chunk_id"],
                    "version_id": document["version_id"],
                    "file_id": document["file_id"],
                    "doc_id": document["file_id"],
                    "document_id": document.get("document_id"),
                    "chunk_type": chunk.get("chunk_type"),
                    "chunk_index": chunk.get("chunk_index"),
                    "parent_chunk_id": chunk.get("parent_chunk_id"),
                    "content_hash": chunk.get("content_hash"),
                }
            )
    history_only = binding.get("history_only") or {}
    history_bindings = {
        "q014": {"version_ids": list(history_only.get("q014_version_ids") or [])},
        "q028": {"version_ids": list(history_only.get("q028_version_ids") or [])},
    }
    if list(history_bindings) != ["q014", "q028"]:
        raise ValueError("frozen META must declare exactly q014 and q028 history binding")
    for query_id, entry in history_bindings.items():
        if not entry["version_ids"]:
            raise ValueError(f"history binding empty: {query_id}")
        for version_id in entry["version_ids"]:
            if version_id not in db_versions:
                raise ValueError(f"history binding references unknown version: {query_id}")

    parent_count = sum(1 for item in flat_chunks if item.get("chunk_type") == "parent")
    child_chunk_count = sum(1 for item in flat_chunks if item.get("chunk_type") == "child")
    if child_chunk_count != len(child_ids):
        raise ValueError("mapping child count != Chroma child ids")
    corpus = (meta.get("corpus_fingerprint") or {}).get("combined_sha256")
    if not isinstance(corpus, str) or not corpus:
        raise ValueError("frozen META missing corpus fingerprint")
    sqlite_counts = {
        "documents": int(session.scalar(select(func.count(Document.id))) or 0),
        "versions": int(session.scalar(select(func.count(DocumentVersion.id))) or 0),
        "chunks": int(session.scalar(select(func.count(Chunk.id))) or 0),
    }
    if git_dirty is None:
        git_dirty = False
    if git_head is None:
        git_head = str(state.get("git_sha_at_initial_export") or mapping.get("git_sha") or "")
    export = {
        "schema_version": RUNTIME_STATE_SCHEMA,
        "provenance": "real_runtime",
        "read_only": True,
        "synthetic_test_only": False,
        "generated_at": generated_at,
        "generated_by": EXPORTER_ID,
        "purpose": purpose,
        "formal_experiment_ready": purpose == FORMAL_PURPOSE and not bool(git_dirty),
        "index_build_id": index_build_id,
        "dataset_version": meta.get("dataset_version"),
        "collection": collection,
        "embedding": {"model": embedding_model, "dimension": dimension},
        "vector_content_sha256_by_chunk_id": vector_fingerprints,
        "vector_content_fingerprint_sha256": vector_fingerprint,
        "corpus_fingerprint_combined_sha256": corpus,
        "runtime_manifest_state_sha256": actual_hashes["runtime_manifest_state_sha256"],
        "runtime_chunk_map_sha256": actual_hashes["runtime_chunk_map_sha256"],
        "runtime_qrels_sha256": actual_hashes["runtime_qrels_sha256"],
        "sqlite_counts": sqlite_counts,
        "counts": {
            "mapped_versions": len(versions),
            "mapped_chunks": len(chunks),
            "parent_chunks": parent_count,
            "child_chunks": child_chunk_count,
            "published_embeddings": len(child_ids),
            "qrel_rows": qrel_rows,
            "qrel_unique_queries": qrel_unique_queries,
        },
        "chunks": chunks,
        "versions": versions,
        "history_bindings": history_bindings,
        "runtime_files_sha256": runtime_files,
        "storage_versions_checked": storage_checked,
        "git_head": git_head,
        "git_dirty": bool(git_dirty),
        "git_status_sha256": git_status_sha256,
        "source_fingerprint_sha256": source_fingerprint_sha256,
        "runtime_build_git_sha": state.get("git_sha_at_initial_export") or mapping.get("git_sha"),
        "runtime_build_worktree_dirty": bool(state.get("worktree_dirty_at_export")),
        "runtime_build_worktree_diff_sha256": state.get("worktree_diff_sha256_at_export"),
    }
    return export


def build_provenance(
    *,
    dataset_dir: Path,
    runtime_input_dir: Path,
    runtime_export: dict[str, Any],
    runtime_export_sha256: str,
    generated_at: str,
    purpose: str,
    git_head: str,
    git_dirty: bool,
    git_status_sha256: str | None = None,
    source_fingerprint_sha256: str | None = None,
) -> dict[str, Any]:
    dataset_dir = Path(dataset_dir)
    runtime_input_dir = Path(runtime_input_dir)
    meta_path = dataset_dir / "META.json"
    meta = _read_json(meta_path)
    binding = meta.get("runtime_binding") or {}
    if runtime_export.get("schema_version") != RUNTIME_STATE_SCHEMA:
        raise ValueError("runtime_export has wrong schema")
    if (
        runtime_export.get("provenance") != "real_runtime"
        or runtime_export.get("read_only") is not True
    ):
        raise ValueError("runtime_export is not a trusted read-only real_runtime state")
    source_dataset = {
        "meta_sha256": sha256_file(meta_path),
        "queries_sha256": sha256_file(dataset_dir / "queries.jsonl"),
        "qrels_sha256": sha256_file(dataset_dir / "qrels.jsonl"),
        "freeze_receipt_sha256": sha256_file(dataset_dir / "FREEZE_RECEIPT.json"),
    }
    runtime_hashes = {
        "runtime_meta_sha256": sha256_file(runtime_input_dir / "META.json"),
        "runtime_queries_sha256": sha256_file(runtime_input_dir / "queries.jsonl"),
        "runtime_qrels_sha256": sha256_file(runtime_input_dir / "qrels.jsonl"),
    }
    if runtime_hashes["runtime_meta_sha256"] != source_dataset["meta_sha256"]:
        raise ValueError("copied runtime META differs from frozen META")
    if runtime_hashes["runtime_queries_sha256"] != source_dataset["queries_sha256"]:
        raise ValueError("copied runtime queries differ from frozen queries")
    copied_mapping = runtime_input_dir / "runtime_chunk_map.json"
    if not copied_mapping.is_file() or sha256_file(copied_mapping) != runtime_export.get(
        "runtime_chunk_map_sha256"
    ):
        raise ValueError("copied runtime mapping differs from runtime export")
    corpus = runtime_export.get("corpus_fingerprint_combined_sha256")
    if corpus != (meta.get("corpus_fingerprint") or {}).get("combined_sha256"):
        raise ValueError("runtime export corpus fingerprint != frozen META")
    if runtime_hashes["runtime_qrels_sha256"] != runtime_export.get("runtime_qrels_sha256"):
        raise ValueError("derived runtime qrels hash != runtime export")
    if runtime_export.get("index_build_id") != binding.get("index_build_id"):
        raise ValueError("runtime export index_build_id != frozen META")
    if runtime_export.get("runtime_chunk_map_sha256") != binding.get("runtime_chunk_map_sha256"):
        raise ValueError("runtime export mapping hash != frozen META")
    if runtime_export.get("runtime_manifest_state_sha256") != binding.get(
        "runtime_manifest_state_sha256"
    ):
        raise ValueError("runtime export manifest hash != frozen META")
    embedding = runtime_export.get("embedding") or {}
    provenance = {
        "schema_version": PROVENANCE_SCHEMA,
        "provenance": "real_runtime",
        "synthetic_test_only": False,
        "generated_at": generated_at,
        "generated_by": EXPORTER_ID,
        "purpose": purpose,
        "formal_experiment_ready": purpose == FORMAL_PURPOSE and not bool(git_dirty),
        "source_dataset": source_dataset,
        **runtime_hashes,
        "corpus_fingerprint_combined_sha256": corpus,
        "index_build_id": runtime_export.get("index_build_id"),
        "runtime_chunk_map_sha256": runtime_export.get("runtime_chunk_map_sha256"),
        "runtime_manifest_state_sha256": runtime_export.get("runtime_manifest_state_sha256"),
        "runtime_export_sha256": runtime_export_sha256,
        "collection": runtime_export.get("collection"),
        "embedding_model": embedding.get("model"),
        "embedding_dimension": embedding.get("dimension"),
        "git_head": git_head,
        "git_dirty": bool(git_dirty),
        "git_status_sha256": git_status_sha256,
        "source_fingerprint_sha256": source_fingerprint_sha256,
        "runtime_build_git_sha": runtime_export.get("runtime_build_git_sha"),
        "runtime_build_worktree_dirty": bool(runtime_export.get("runtime_build_worktree_dirty")),
        "runtime_build_worktree_diff_sha256": runtime_export.get(
            "runtime_build_worktree_diff_sha256"
        ),
        "index_origin_dataset_version": binding.get("index_origin_dataset_version"),
        "index_build_reused_without_change_for_frozen": binding.get(
            "index_build_reused_without_change_for_frozen"
        ),
        "index_rebuilt_for_freeze": binding.get("index_rebuilt_for_freeze"),
        "all_frozen_files_byte_identical": True,
        "note": (
            "Stage-08 independent read-only binding proof for reused stage-07 runtime; "
            "frozen dataset identity and original index_build_id unchanged. "
            "Not a formal-run-authorised binding when git_dirty=true or purpose is engineering."
        ),
    }
    return provenance


def _canonical_json_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def write_runtime_binding_package(
    out_dir: Path,
    session: Session,
    store: Any,
    *,
    runtime_root: Path,
    dataset_dir: Path,
    mapping_path: Path,
    runtime_qrels_path: Path,
    manifest_state_path: Path,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    generated_at: str | None = None,
    purpose: str = ENGINEERING_PURPOSE,
    git_head: str,
    git_dirty: bool,
    git_status_sha256: str | None = None,
    source_fingerprint_sha256: str | None = None,
) -> dict[str, Any]:
    """Write a fresh package outside the repo; never changes source artifacts.

    Callers supply a session/store on an isolated read copy. This function
    copies frozen META/queries, runtime qrels and mapping byte-for-byte, then
    writes stage-08 runtime state, provenance and a manifest.
    """
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise ValueError("runtime binding output directory must be new or empty")
    out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = generated_at or _utc_now()
    dataset_dir = Path(dataset_dir)
    runtime_input_dir = out_dir
    shutil.copyfile(dataset_dir / "META.json", out_dir / "META.json")
    shutil.copyfile(dataset_dir / "queries.jsonl", out_dir / "queries.jsonl")
    shutil.copyfile(Path(runtime_qrels_path), out_dir / "qrels.jsonl")
    shutil.copyfile(Path(mapping_path), out_dir / "runtime_chunk_map.json")
    export = build_runtime_export(
        session,
        store,
        runtime_root=Path(runtime_root),
        dataset_dir=dataset_dir,
        mapping_path=Path(mapping_path),
        runtime_qrels_path=Path(runtime_qrels_path),
        manifest_state_path=Path(manifest_state_path),
        embedding_model=embedding_model,
        generated_at=generated_at,
        purpose=purpose,
        git_head=git_head,
        git_dirty=git_dirty,
        git_status_sha256=git_status_sha256,
        source_fingerprint_sha256=source_fingerprint_sha256,
    )
    export_path = out_dir / "runtime_export.json"
    export_path.write_bytes(_canonical_json_bytes(export))
    provenance = build_provenance(
        dataset_dir=dataset_dir,
        runtime_input_dir=runtime_input_dir,
        runtime_export=export,
        runtime_export_sha256=sha256_file(export_path),
        generated_at=generated_at,
        purpose=purpose,
        git_head=git_head,
        git_dirty=git_dirty,
        git_status_sha256=git_status_sha256,
        source_fingerprint_sha256=source_fingerprint_sha256,
    )
    provenance_path = out_dir / "PROVENANCE.json"
    provenance_path.write_bytes(_canonical_json_bytes(provenance))
    manifest = {
        "schema_version": "stage08-runtime-binding-package-manifest-v1",
        "generated_at": generated_at,
        "generated_by": EXPORTER_ID,
        "index_build_id": export.get("index_build_id"),
        "purpose": purpose,
        "formal_experiment_ready": bool(provenance.get("formal_experiment_ready")),
        "files": {
            path.name: {"size": path.stat().st_size, "sha256": sha256_file(path)}
            for path in sorted(out_dir.iterdir())
            if path.is_file()
        },
    }
    (out_dir / "binding_manifest.json").write_bytes(_canonical_json_bytes(manifest))
    return {
        "package_dir": str(out_dir),
        "export": export,
        "provenance": provenance,
        "manifest": manifest,
        "runtime_export_path": str(export_path),
        "runtime_export_sha256": sha256_file(export_path),
        "provenance_sha256": sha256_file(provenance_path),
    }


__all__ = [
    "DEFAULT_COLLECTION",
    "DEFAULT_EMBEDDING_MODEL",
    "ENGINEERING_PURPOSE",
    "EXPORTER_ID",
    "FORMAL_PURPOSE",
    "PROVENANCE_SCHEMA",
    "RUNTIME_STATE_SCHEMA",
    "build_provenance",
    "build_runtime_export",
    "sha256_file",
    "write_runtime_binding_package",
]
