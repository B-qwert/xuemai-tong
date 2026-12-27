"""Isolated synthetic runtime helpers for stage-08 engineering tests.

Every call creates fresh UUIDs (versions/chunks) in the test SQLite database
and a temporary Chroma collection. The real D06/D07 synthetic file bytes are
indexed for q014/q028 coverage, then a fresh v3 runtime mapping is exported.
No production database, storage or embedding/model service is touched by the
default deterministic test double.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core import constants as C
from app.core.config import settings
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.rag.embedding import EmbeddingResult
from app.rag.indexing.service import index_version
from app.rag.indexing.store import ChromaVectorStore
from app.services.runtime_chunk_export import build_runtime_chunk_map_v3
from app.utils.ids import make_chunk_id, new_uuid
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
QUERIES_PATH = REPO_ROOT / "evaluation" / "datasets" / "v6-frozen" / "queries.jsonl"
D06_PATH = REPO_ROOT / "sample-data" / "public" / "markdown" / "2025-2026-1_数据库原理_笔记_01.md"
D07_PATH = REPO_ROOT / "sample-data" / "public" / "markdown" / "2025-2026-1_数据库原理_笔记_02.md"


class ConstantEmbedding:
    """Clearly labelled deterministic test double (never a real model result)."""

    model_name = "stage08-test-double-constant-embedding"

    def __init__(self, *, dim: int = 8) -> None:
        self.dim = dim
        self.value = 1.0 / math.sqrt(dim)

    def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        vectors = [[self.value] * self.dim for _ in texts]
        return EmbeddingResult(
            vectors=vectors,
            dim=self.dim,
            model=self.model_name,
            normalized=True,
        )

    def embed_query(self, query: str) -> list[float]:
        return [self.value] * self.dim

    def health(self) -> dict[str, object]:
        return {"status": "test-double", "model": self.model_name}


@dataclass
class Stage08Runtime:
    semester_id: str
    course_id: str
    document_id: str
    v1_id: str
    v2_id: str
    v1_child_id: str
    v2_child_id: str
    v1_content: str
    v2_content: str
    provider: Any
    store: ChromaVectorStore


@dataclass(frozen=True)
class Stage08Mapping:
    q014_version_ids: tuple[str, str]
    q028_version_ids: tuple[str, ...]
    q014_question: str
    q028_question: str
    old_stage07_ids: tuple[str, ...]
    mapping: dict[str, Any]


def load_query(query_id: str) -> dict[str, Any]:
    for line in QUERIES_PATH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("id") == query_id:
                return row
    raise AssertionError(f"missing frozen query {query_id}")


def seed_d06_d07_runtime(
    session: Session,
    tmp_path: Path,
    *,
    user_id: str = C.DEFAULT_USER_ID,
    collection_name: str = "stage08_history_runtime",
    provider: Any | None = None,
) -> Stage08Runtime:
    """Create one fresh logical document with READY v1/v2 and real Chroma rows."""
    v1_bytes = D06_PATH.read_bytes()
    v2_bytes = D07_PATH.read_bytes()
    v1_content = v1_bytes.decode("utf-8")
    v2_content = v2_bytes.decode("utf-8")
    v1_sha = hashlib.sha256(v1_bytes).hexdigest()
    v2_sha = hashlib.sha256(v2_bytes).hexdigest()

    suffix = new_uuid()[:8]
    semester = Semester(
        user_id=user_id,
        name=f"2025-2026-1-stage08-{suffix}",
        academic_year="2025-2026",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(
        user_id=user_id,
        semester_id=semester.id,
        name=f"数据库原理-stage08-{suffix}",
    )
    session.add(course)
    session.flush()
    document = Document(
        user_id=user_id,
        course_id=course.id,
        title="数据库原理笔记（隔离合成阶段八测试）",
        doc_type="note",
        version_count=2,
    )
    session.add(document)
    session.flush()

    # document_service._storage_root() is the parent of DOCUMENT_STORAGE_DIR.
    storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
    versions: list[tuple[DocumentVersion, str, str]] = []
    for version_no, file_name, content, sha in (
        (1, D06_PATH.name, v1_content, v1_sha),
        (2, D07_PATH.name, v2_content, v2_sha),
    ):
        version_id = new_uuid()
        file_path = f"documents/{sha[:2]}/{sha}.md"
        target = storage_root / file_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
        version = DocumentVersion(
            id=version_id,
            user_id=user_id,
            document_id=document.id,
            version_no=version_no,
            file_name=file_name,
            file_path=file_path,
            file_ext="md",
            file_size=len(content.encode("utf-8")),
            sha256=sha,
            status=C.DocumentStatus.CHUNKING.value,
            chunk_count=1,
            parent_chunk_count=1,
        )
        session.add(version)
        session.flush()
        parent_id = make_chunk_id(version.id, 0, "parent")
        child_id = make_chunk_id(version.id, 1, "child")
        session.add(
            Chunk(
                id=parent_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=None,
                chunk_index=0,
                chunk_type="parent",
                content=content,
                char_count=len(content),
                content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                section_path=file_name,
            )
        )
        session.add(
            Chunk(
                id=child_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=1,
                chunk_type="child",
                content=content,
                char_count=len(content),
                content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                section_path=file_name,
            )
        )
        versions.append((version, child_id, content))
    document.current_version_id = versions[1][0].id
    session.commit()

    store = ChromaVectorStore(
        persist_dir=tmp_path / "chroma" / f"stage08-{suffix}",
        collection_name=collection_name,
    )
    embedding = provider or ConstantEmbedding()
    for version, _child_id, _content in versions:
        index_version(
            session,
            user_id=user_id,
            version_id=version.id,
            provider=embedding,
            store=store,
        )
        session.commit()
    return Stage08Runtime(
        semester_id=semester.id,
        course_id=course.id,
        document_id=document.id,
        v1_id=versions[0][0].id,
        v2_id=versions[1][0].id,
        v1_child_id=versions[0][1],
        v2_child_id=versions[1][1],
        v1_content=versions[0][2],
        v2_content=versions[1][2],
        provider=embedding,
        store=store,
    )


def export_fresh_mapping(
    session: Session,
    runtime: Stage08Runtime,
    *,
    user_id: str = C.DEFAULT_USER_ID,
) -> Stage08Mapping:
    """Export v3 IDs from this test's newly created runtime; never reuse old UUIDs."""
    q014 = load_query("q014")
    q028 = load_query("q028")
    inventory = [
        {
            "file_id": "D06",
            "logical_doc_id": "L-DB-2025-2026-1-NOTES-01-V1",
            "file_sha256": hashlib.sha256(runtime.v1_content.encode("utf-8")).hexdigest(),
            "file_name": D06_PATH.name,
        },
        {
            "file_id": "D07",
            "logical_doc_id": "L-DB-2025-2026-1-NOTES-01-V2",
            "file_sha256": hashlib.sha256(runtime.v2_content.encode("utf-8")).hexdigest(),
            "file_name": D07_PATH.name,
        },
    ]
    mapping = build_runtime_chunk_map_v3(
        session,
        user_id=user_id,
        inventory_documents=inventory,
        version_files={runtime.v1_id: "D06", runtime.v2_id: "D07"},
        dataset_version="stage08-isolated-engineering-test",
        git_sha="stage08-test-uncommitted",
        index_build_id=f"stage08-test-{new_uuid()}",
    )
    by_file = {row["file_id"]: row["version_id"] for row in mapping["documents"]}
    assert by_file["D06"] == runtime.v1_id and by_file["D07"] == runtime.v2_id
    old_ids = tuple(
        dict.fromkeys(
            [
                *q014["history_scope"]["version_ids"],
                *q028["history_scope"]["version_ids"],
            ]
        )
    )
    return Stage08Mapping(
        q014_version_ids=(by_file["D06"], by_file["D07"]),
        q028_version_ids=(by_file["D06"],),
        q014_question=str(q014["query"]),
        q028_question=str(q028["query"]),
        old_stage07_ids=tuple(dict.fromkeys(old_ids)),
        mapping=mapping,
    )


__all__ = [
    "D06_PATH",
    "D07_PATH",
    "QUERIES_PATH",
    "ConstantEmbedding",
    "Stage08Mapping",
    "Stage08Runtime",
    "export_fresh_mapping",
    "load_query",
    "seed_d06_d07_runtime",
]
