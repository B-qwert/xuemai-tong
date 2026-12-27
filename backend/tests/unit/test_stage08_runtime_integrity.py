"""Targeted vector content integrity checks for stage-08 runtime bindings."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.services import runtime_binding as rb


class _Store:
    collection_name = "test_collection"

    def __init__(self, *, ids, embeddings, metadatas, space="cosine") -> None:
        self.ids = list(ids)
        self.embeddings = [list(v) for v in embeddings]
        self.metadatas = [dict(m) for m in metadatas]
        self.space = space
        self.get_ids: list[str] = []

    def count_records(self) -> int:
        return len(self.ids)

    def collection_metadata(self) -> dict[str, str]:
        return {"hnsw:space": self.space}

    def get(self, ids, *, include_embeddings=True):
        self.get_ids = list(ids)
        wanted = set(ids)
        rows = [
            (i, e, m)
            for i, e, m in zip(self.ids, self.embeddings, self.metadatas, strict=True)
            if i in wanted
        ]
        return {
            "ids": [i for i, _, _ in rows],
            "embeddings": [e for _, e, _ in rows],
            "metadatas": [m for _, _, m in rows],
        }


def _fixture():
    uid = "00000000-0000-4000-8000-000000000001"
    parent = "vid_00000_parent"
    child = "vid_00001_child"
    mapping = {
        "user_id": uid,
        "documents": [
            {
                "file_id": "D01",
                "version_id": "vid",
                "document_id": "doc-1",
                "course_id": "course-1",
                "semester_id": "semester-1",
                "doc_type": "note",
                "file_ext": "md",
                "chunks": [
                    {
                        "chunk_id": parent,
                        "version_id": "vid",
                        "chunk_type": "parent",
                        "chunk_index": 0,
                        "parent_chunk_id": None,
                        "content_hash": "h-parent",
                    },
                    {
                        "chunk_id": child,
                        "version_id": "vid",
                        "chunk_type": "child",
                        "chunk_index": 1,
                        "parent_chunk_id": parent,
                        "content_hash": "h-child",
                    },
                ],
            }
        ],
    }
    actual = SimpleNamespace(
        id=child,
        version_id="vid",
        parent_id=parent,
        chunk_type="child",
        chunk_index=1,
        content_hash="h-child",
    )
    metadata = {
        "chunk_id": child,
        "document_id": "doc-1",
        "user_id": uid,
        "version_id": "vid",
        "parent_id": parent,
        "content_hash": "h-child",
        "indexing_status": "published",
        "vector_dim": 4,
        "course_id": "course-1",
        "semester_id": "semester-1",
        "doc_type": "note",
        "file_ext": "md",
    }
    store = _Store(ids=[child], embeddings=[[0.1, 0.2, 0.3, 0.4]], metadatas=[metadata])
    return mapping, {child: actual}, store, metadata


def test_validate_chroma_returns_actual_vector_content_fingerprint():
    mapping, db_chunks, store, _ = _fixture()
    collection, dim, ids, fingerprints = rb._validate_chroma(
        None, store, mapping=mapping, db_chunks=db_chunks
    )
    assert collection == "test_collection" and dim == 4 and ids == ["vid_00001_child"]
    assert set(fingerprints) == {"vid_00001_child"}
    assert len(fingerprints["vid_00001_child"]) == 64
    assert store.get_ids == ["vid_00001_child"]


@pytest.mark.parametrize("space", ["l2", "ip", None])
def test_validate_chroma_rejects_non_cosine_collection(space):
    mapping, db_chunks, store, _ = _fixture()
    store.space = space
    with pytest.raises(ValueError, match="hnsw:space must be cosine"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)


def test_validate_chroma_rejects_missing_and_extra_vector_ids():
    mapping, db_chunks, store, metadata = _fixture()
    store.ids = []
    store.embeddings = []
    store.metadatas = []
    with pytest.raises(ValueError, match="count"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)

    mapping, db_chunks, store, metadata = _fixture()
    store.ids.append("unknown-child")
    store.embeddings.append([0.1, 0.2, 0.3, 0.4])
    store.metadatas.append(metadata)
    with pytest.raises(ValueError, match="count"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)

    # Consistent count but get() returns only requested existing ID: set mismatch.
    mapping, db_chunks, store, metadata = _fixture()
    store.ids = ["vid_00001_child"]
    store.embeddings = [[0.1, 0.2, 0.3, 0.4]]
    store.metadatas = [metadata]

    def _ignore_filter_extra(*args, **kwargs):
        return {
            "ids": ["vid_00001_child", "unknown-child"],
            "embeddings": [[0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.3, 0.4]],
            "metadatas": [metadata, metadata],
        }

    store.get = _ignore_filter_extra  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="ids do not equal"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)


def test_validate_chroma_rejects_dimension_and_metadata_mismatch():
    mapping, db_chunks, store, _metadata = _fixture()
    store.metadatas[0]["vector_dim"] = 3
    with pytest.raises(ValueError, match="vector_dim"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)

    mapping, db_chunks, store, _metadata = _fixture()
    store.metadatas[0]["document_id"] = "wrong-doc"
    with pytest.raises(ValueError, match="document_id"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)

    mapping, db_chunks, store, _metadata = _fixture()
    store.metadatas[0]["parent_id"] = "wrong-parent"
    with pytest.raises(ValueError, match="parent_id"):
        rb._validate_chroma(None, store, mapping=mapping, db_chunks=db_chunks)


def test_validate_runtime_content_detects_replaced_vector_with_same_id_and_metadata(
    monkeypatch: pytest.MonkeyPatch,
):
    mapping, db_chunks, store, _metadata = _fixture()
    collection, dim, ids, original = rb._validate_chroma(
        None, store, mapping=mapping, db_chunks=db_chunks
    )
    assert set(original) == set(ids)
    aggregate = rb._vector_fingerprint_aggregate(original)
    export = {
        "collection": collection,
        "embedding": {"dimension": dim},
        "counts": {"published_embeddings": len(ids)},
        "vector_content_sha256_by_chunk_id": original,
        "vector_content_fingerprint_sha256": aggregate,
    }
    monkeypatch.setattr(rb, "_load_runtime_rows", lambda session, mapping: ({}, db_chunks, []))
    monkeypatch.setattr(rb, "_validate_mapping_vs_sqlite", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        rb, "_validate_chroma", lambda *args, **kwargs: (collection, dim, ids, original)
    )
    matched = rb.validate_runtime_content(object(), store, mapping=mapping, export=export)
    assert matched["vector_content_fingerprint_sha256"] == aggregate

    # Same id, metadata, dimension and counts; only vector content is replaced.
    replaced = dict(original)
    replaced[ids[0]] = rb._vector_content_sha256([0.1, 0.2, 0.3, 0.400001])
    assert replaced[ids[0]] != original[ids[0]]
    monkeypatch.setattr(
        rb, "_validate_chroma", lambda *args, **kwargs: (collection, dim, ids, replaced)
    )
    with pytest.raises(ValueError, match="vector content differs"):
        rb.validate_runtime_content(object(), store, mapping=mapping, export=export)


def test_vector_fingerprint_is_stable_float32_and_changes_with_values():
    a = rb._vector_content_sha256([0.1, -0.25, 0.0])
    b = rb._vector_content_sha256([0.1, -0.25, 0.0])
    c = rb._vector_content_sha256([0.1, -0.25, 0.00001])
    assert a == b and a != c and len(a) == 64
    with pytest.raises(ValueError, match="float32"):
        rb._vector_content_sha256([float("inf")])
