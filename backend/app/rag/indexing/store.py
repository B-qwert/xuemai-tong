"""ChromaDB business adapter.

The SQLite chunk row is the source of truth.  Chroma contains only embeddings and
small lookup metadata; its records never authorize a hit by themselves.  The
collection uses cosine space and stable vector IDs (``make_vector_id(chunk_id)``).
All business calls supply a server-derived user_id.  No implicit embedding model
is loaded by Chroma.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)
_MIN_NORM = 1e-12


class VectorStoreFailure(RuntimeError):
    """Stored vectors could not be written, read or validated."""


class VectorCollection(Protocol):
    def count(self) -> int: ...

    def upsert(self, **kwargs: Any) -> Any: ...

    def delete(self, **kwargs: Any) -> Any: ...

    def get(self, **kwargs: Any) -> dict[str, Any]: ...

    def query(self, **kwargs: Any) -> dict[str, Any]: ...


class ChromaVectorStore:
    """Persistent cosine collection with lazy singleton client binding.

    The client is constructed only on actual use, so importing the application
    does not create the production collection.  Reopening the same path is the
    persistence test; closing only drops this wrapper's cached references.
    """

    def __init__(
        self,
        *,
        persist_dir: Path | None = None,
        collection_name: str | None = None,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.persist_dir = Path(persist_dir or settings.CHROMA_PERSIST_DIR)
        self.collection_name = collection_name or settings.CHROMA_COLLECTION
        self._client_factory = client_factory
        self._client: Any = None
        self._collection: VectorCollection | None = None
        self._lock = threading.RLock()
        self._checked_dim: int | None = None

    def _new_collection(self) -> VectorCollection:
        if self._client_factory is None:
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            client = chromadb.PersistentClient(
                path=str(self.persist_dir),
                settings=ChromaSettings(anonymized_telemetry=False),
            )
        else:
            client = self._client_factory()
        collection = client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
            embedding_function=None,
        )
        space = (collection.metadata or {}).get("hnsw:space")
        if space != "cosine":
            raise VectorStoreFailure("vector collection is not cosine")
        self._client = client
        self._collection = collection
        return collection

    def _get_collection(self) -> VectorCollection:
        if self._collection is None:
            return self._new_collection()
        return self._collection

    def close(self) -> None:
        """Release cached handles (persistent data is not reset or deleted)."""
        with self._lock:
            self._collection = None
            self._client = None
            self._checked_dim = None

    def health(self) -> bool:
        """Read-only probe: list collections without creating one."""
        try:
            if self._client_factory is not None:
                collection = self._get_collection()
                return collection is not None
            if self._client is not None:
                return self._get_collection() is not None
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            client = chromadb.PersistentClient(
                path=str(self.persist_dir),
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            return any(c.name == self.collection_name for c in client.list_collections())
        except Exception:
            logger.warning("vector store probe failed (%s)", "unavailable")
            return False

    def collection_metadata(self) -> dict[str, str | int | float | bool]:
        """Return metadata of the bound collection after read-only existence checks.

        Callers validating integrity must first call ``count_records`` (which
        checks collection existence without creating state). This method never
        fabricates a collection on its own; a missing collection raises.
        """
        try:
            with self._lock:
                collection = self._get_collection()
                return _metadata(collection.metadata)
        except VectorStoreFailure:
            raise
        except Exception as exc:
            raise VectorStoreFailure("vector collection metadata failed") from exc

    @staticmethod
    def validate_vectors(
        vectors: Sequence[Sequence[float]], *, expected_dim: int | None = None
    ) -> int:
        """Reject empty/non-finite/zero-norm/inconsistent vectors; return their dim."""
        dim = len(vectors[0]) if vectors else 0
        if dim == 0 or (expected_dim is not None and dim != expected_dim):
            raise VectorStoreFailure("vector dimension mismatch")
        for vector in vectors:
            if len(vector) != dim:
                raise VectorStoreFailure("vector dimension mismatch")
            if any(not isinstance(x, (int, float)) or isinstance(x, bool) for x in vector):
                raise VectorStoreFailure("vector contains a non-numeric value")
            if any(not math.isfinite(float(x)) for x in vector):
                raise VectorStoreFailure("vector contains a non-finite value")
            if math.sqrt(sum(float(x) * float(x) for x in vector)) <= _MIN_NORM:
                raise VectorStoreFailure("vector has zero norm")
        return dim

    def upsert(
        self,
        *,
        ids: Sequence[str],
        embeddings: Sequence[Sequence[float]],
        metadatas: Sequence[dict[str, str | int | float | bool]],
    ) -> None:
        """Upsert explicit vectors in a single batch (never generates vectors)."""
        if not ids or len(ids) != len(embeddings) or len(ids) != len(metadatas):
            raise VectorStoreFailure("invalid vector upsert batch")
        if len(set(ids)) != len(ids):
            raise VectorStoreFailure("duplicate vector ids")
        try:
            dim = self.validate_vectors(embeddings, expected_dim=self._checked_dim)
            with self._lock:
                self._get_collection().upsert(
                    ids=list(ids),
                    embeddings=[list(v) for v in embeddings],
                    metadatas=list(metadatas),
                )
                self._checked_dim = dim
        except VectorStoreFailure:
            raise
        except Exception as exc:
            # Provider messages can include local paths; expose no raw exception.
            raise VectorStoreFailure("vector upsert failed") from exc

    def get(self, ids: Sequence[str], *, include_embeddings: bool = True) -> dict[str, Any]:
        if not ids:
            return {"ids": [], "embeddings": [], "metadatas": []}
        try:
            with self._lock:
                result = self._get_collection().get(
                    ids=list(ids),
                    include=["embeddings", "metadatas"] if include_embeddings else ["metadatas"],
                )
            # Chroma 0.6 may return numpy arrays here.  Its public query result is
            # converted explicitly; this is an outer value boundary, not an ANN rewrite.
            embeddings = result.get("embeddings")
            if include_embeddings and embeddings is not None:
                # Outer conversion only: accept both list-of-lists and numpy
                # arrays returned by the pinned Chroma 0.6 adapter. Never test
                # truthiness of a multi-element numpy array.
                try:
                    stored_vectors = (
                        embeddings.tolist() if hasattr(embeddings, "tolist") else embeddings
                    )
                    normalized_vectors = [list(vector) for vector in stored_vectors]
                except (TypeError, ValueError) as exc:
                    raise VectorStoreFailure("invalid stored embeddings") from exc
                return {
                    "ids": list(result.get("ids", [])),
                    "metadatas": [_metadata(m) for m in result.get("metadatas", [])],
                    "embeddings": normalized_vectors,
                }
            return {
                "ids": list(result.get("ids", [])),
                "metadatas": [_metadata(m) for m in result.get("metadatas", [])],
            }
        except Exception as exc:
            raise VectorStoreFailure("vector read failed") from exc

    def delete(
        self, *, ids: Iterable[str] | None = None, where: dict[str, Any] | None = None
    ) -> None:
        """Delete by explicit IDs or a scalar metadata filter (never everything)."""
        id_list = list(ids) if ids is not None else None
        if id_list is not None and not id_list:
            return
        if not id_list and not where:
            raise VectorStoreFailure("broad vector delete refused")
        try:
            with self._lock:
                collection = self._get_collection()
                if id_list is not None:
                    collection.delete(ids=id_list)
                else:
                    collection.delete(where=where)
        except Exception as exc:
            raise VectorStoreFailure("vector delete failed") from exc

    def query(
        self,
        *,
        embedding: Sequence[float],
        n_results: int,
        where: dict[str, Any] | None = None,
        include_distances: bool = True,
    ) -> dict[str, Any]:
        """Query the real cosine collection; distances and ids are returned as-is."""
        if n_results <= 0:
            return {"ids": [], "distances": [], "metadatas": []}
        try:
            dim = self.validate_vectors([embedding])
            with self._lock:
                collection = self._get_collection()
                count = collection.count()
                if count == 0:
                    return {"ids": [], "distances": [], "metadatas": []}
                args: dict[str, Any] = {
                    "query_embeddings": [list(embedding)],
                    "n_results": min(n_results, count),
                    "include": ["distances", "metadatas"] if include_distances else ["metadatas"],
                }
                if where:
                    args["where"] = where
                raw = collection.query(**args)
                self._checked_dim = dim
            ids = raw.get("ids") or [[]]
            metas = raw.get("metadatas") or [[]]
            distances = raw.get("distances") or [[]]
            out = {"ids": list(ids[0]), "metadatas": [_metadata(m) for m in metas[0]]}
            if include_distances:
                out["distances"] = [float(d) for d in distances[0]]
            return out
        except VectorStoreFailure:
            raise
        except Exception as exc:
            raise VectorStoreFailure("vector query failed") from exc

    def count_records(self, *, where: dict[str, Any] | None = None) -> int:
        """Count physical records, optionally by metadata, without creating state."""
        try:
            with self._lock:
                if self._collection is None and self._client_factory is None:
                    # Avoid Chroma's get_or_create side effect for an empty
                    # uninitialized store: count is a read-only stats operation.
                    if not (self.persist_dir / "chroma.sqlite3").is_file():
                        return 0
                    import chromadb
                    from chromadb.config import Settings as ChromaSettings

                    client = chromadb.PersistentClient(
                        path=str(self.persist_dir),
                        settings=ChromaSettings(anonymized_telemetry=False),
                    )
                    # Chroma 0.6 returns collection names (newer versions may
                    # return Collection objects); accept both read-only forms.
                    existing_names = {
                        c if isinstance(c, str) else getattr(c, "name", "")
                        for c in client.list_collections()
                    }
                    if self.collection_name not in existing_names:
                        return 0
                    collection = client.get_collection(
                        name=self.collection_name, embedding_function=None
                    )
                    self._client = client
                    self._collection = collection
                elif self._collection is None:
                    collection = self._get_collection()
                else:
                    collection = self._collection
                if where is not None:
                    result = collection.get(where=where, include=[])
                    return len(result.get("ids", []))
                return int(collection.count())
        except Exception as exc:
            raise VectorStoreFailure("vector count failed") from exc


def _metadata(raw: Any) -> dict[str, str | int | float | bool]:
    if not raw:
        return {}
    return {str(k): v for k, v in dict(raw).items() if isinstance(v, (str, int, float, bool))}


def vector_count(store: ChromaVectorStore) -> int:
    """Count current collection records for verification only."""
    try:
        with store._lock:
            return int(store._get_collection().count())
    except Exception as exc:
        raise VectorStoreFailure("vector count failed") from exc


_shared_store_lock = threading.Lock()
_shared_store: ChromaVectorStore | None = None


def get_vector_store() -> ChromaVectorStore:
    """Shared lazy store pinned to the configured temporary/production path."""
    global _shared_store
    with _shared_store_lock:
        if _shared_store is None:
            _shared_store = ChromaVectorStore()
        return _shared_store


def reset_vector_store() -> None:
    """Close the shared handle after tests or config changes; never erase data."""
    global _shared_store
    with _shared_store_lock:
        if _shared_store is not None:
            _shared_store.close()
        _shared_store = None


__all__ = [
    "ChromaVectorStore",
    "VectorCollection",
    "VectorStoreFailure",
    "get_vector_store",
    "reset_vector_store",
    "vector_count",
]
