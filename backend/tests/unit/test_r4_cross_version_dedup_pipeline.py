"""R4 D-03 integration: current authority, cross-version suppression and fallback."""

from __future__ import annotations

import hashlib

from app.core import constants as C
from app.models import Chunk, Document, DocumentVersion
from app.rag.indexing.service import index_version
from app.rag.indexing.store import ChromaVectorStore
from app.rag.retrieval.hybrid import clear_bm25_cache, retrieve
from app.utils.ids import make_chunk_id

from tests.unit.test_r2_retrieval_dedup_pipeline import _setup_single_version, _UniformEmbed


def _add_version(
    db_session, document: Document, texts: list[str], *, version_no: int
) -> DocumentVersion:
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=document.id,
        version_no=version_no,
        file_name=f"r4-cross-{version_no}.md",
        file_path=f"documents/00/r4-cross-{version_no}.md",
        file_ext="md",
        file_size=10,
        sha256=hashlib.sha256(f"r4-cross-{version_no}-{document.id}".encode()).hexdigest(),
        status=C.DocumentStatus.CHUNKING.value,
        chunk_count=len(texts),
        parent_chunk_count=1,
    )
    db_session.add(version)
    db_session.flush()
    parent_id = make_chunk_id(version.id, 0, "parent")
    parent_content = f"R4 跨版本父块 {version_no}"
    db_session.add(
        Chunk(
            id=parent_id,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            parent_id=None,
            chunk_index=0,
            chunk_type="parent",
            content=parent_content,
            char_count=len(parent_content),
            content_hash=hashlib.sha256(parent_content.encode()).hexdigest(),
        )
    )
    for index, text in enumerate(texts, start=1):
        db_session.add(
            Chunk(
                id=make_chunk_id(version.id, index, "child"),
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=index,
                chunk_type="child",
                content=text,
                char_count=len(text),
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
    db_session.flush()
    return version


def _two_versions(db_session, tmp_path, *, mode: str):
    first_version, texts = _setup_single_version(db_session)
    current_unique = "导数" + "C" * 100
    document = db_session.get(Document, first_version.document_id)
    assert document is not None
    if mode == "current_ready":
        current = _add_version(
            db_session, document, [texts[0], texts[1], current_unique], version_no=2
        )
        document.current_version_id = current.id
        document.version_count = 2
        db_session.commit()
        versions = (first_version, current)
    elif mode == "current_missing":
        current = _add_version(
            db_session, document, [texts[0], texts[1], current_unique], version_no=2
        )
        document.current_version_id = None
        document.version_count = 2
        db_session.commit()
        versions = (first_version, current)
    elif mode == "current_not_ready":
        not_ready = _add_version(
            db_session, document, [texts[0], texts[1], current_unique], version_no=2
        )
        not_ready.status = C.DocumentStatus.FAILED.value
        document.current_version_id = not_ready.id
        document.version_count = 2
        db_session.commit()
        versions = (first_version, not_ready)
    else:  # pragma: no cover - development guard
        raise ValueError(mode)
    store = ChromaVectorStore(persist_dir=tmp_path / mode, collection_name=f"r4_{mode}")
    provider = _UniformEmbed()
    # Only READY versions are indexed/searched. The failed current version in
    # current_not_ready deliberately has no index rows.
    for version in versions:
        if version.status != C.DocumentStatus.FAILED.value:
            index_version(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                provider=provider,
                store=store,
            )
    db_session.commit()
    clear_bm25_cache()
    return document, first_version, versions[1], texts, provider, store


def _target_like(text: str) -> bool:
    return text.startswith("导数A")


def test_cross_version_exact_and_near_keep_current_and_refill_topk(db_session, tmp_path):
    document, first_version, current, texts, provider, store = _two_versions(
        db_session, tmp_path, mode="current_ready"
    )
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=3,
        include_history=True,
        version_ids=[first_version.id, current.id],
        provider=provider,
        store=store,
    )
    assert len(hits) == 3
    # R7 D-03/B: explicit include_history + multiple version_ids preserves the
    # requested versions. Exact/near clusters are collapsed only inside each
    # version, so both versions yield one target-like representative and the
    # Top-K still refills from later RRF candidates.
    target_versions = {hit.version_id for hit in hits if _target_like(hit.content)}
    assert target_versions == {first_version.id, current.id}
    assert (
        len(
            [
                hit
                for hit in hits
                if hit.version_id == first_version.id and _target_like(hit.content)
            ]
        )
        == 1
    )
    assert (
        len([hit for hit in hits if hit.version_id == current.id and _target_like(hit.content)])
        == 1
    )
    # History-unique evidence is preserved, though it may rank below the three
    # requested Top-K entries because two version representatives already win.
    broader_hits, _broader_info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=6,
        include_history=True,
        version_ids=[first_version.id, current.id],
        provider=provider,
        store=store,
    )
    assert any(
        hit.version_id == first_version.id and texts[3] in hit.content for hit in broader_hits
    )
    assert info["near_duplicate_suppressed"] > 0
    assert info["near_duplicate_policy"]["explicit_multi_version_history"] is True
    assert (
        info["near_duplicate_policy"]["cross_version_exact"]
        == "preserved_in_explicit_history_multi_version"
    )
    assert info["near_duplicate_policy"]["active_cross_version_documents"] == 0
    assert info["cross_version_dedup_degraded"] == []
    assert not any(drop["scope"] == "cross_version" for drop in info["duplicate_drops"])
    assert document.current_version_id == current.id


def test_missing_current_degrades_and_preserves_each_versions_evidence(db_session, tmp_path):
    _document, first_version, second_version, texts, provider, store = _two_versions(
        db_session, tmp_path, mode="current_missing"
    )
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=6,
        include_history=True,
        version_ids=[first_version.id, second_version.id],
        provider=provider,
        store=store,
    )
    target_versions = {hit.version_id for hit in hits if _target_like(hit.content)}
    assert target_versions == {first_version.id, second_version.id}
    # Explicit multi-version history is preserved independently of a usable
    # current pointer; it therefore does not enter the degraded cross-version
    # path (that path is covered by non-explicit pure-dedup tests).
    assert info["near_duplicate_policy"]["active_cross_version_documents"] == 0
    assert info["near_duplicate_policy"]["explicit_multi_version_history"] is True
    assert info["cross_version_dedup_degraded"] == []
    # Per-version dedup still works inside each version (near/exact variants
    # collapse), while no cross-version evidence is deleted.
    for version_id in (first_version.id, second_version.id):
        version_targets = [
            hit for hit in hits if hit.version_id == version_id and _target_like(hit.content)
        ]
        assert len(version_targets) == 1
        assert version_targets[0].content in {texts[0], texts[1]}


def test_not_ready_current_is_audited_and_explicit_history_still_reads_old_version(
    db_session, tmp_path
):
    _document, first_version, not_ready, texts, provider, store = _two_versions(
        db_session, tmp_path, mode="current_not_ready"
    )
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=4,
        include_history=True,
        version_ids=[first_version.id],
        provider=provider,
        store=store,
    )
    assert hits
    assert all(hit.version_id == first_version.id for hit in hits)
    assert any(_target_like(hit.content) for hit in hits)
    assert any(hit.content == texts[3] for hit in hits)
    assert any(
        item["document_id"] == first_version.document_id
        and item["reason"] == "current_version_not_ready"
        and item["current_version_id"] == not_ready.id
        for item in info["near_duplicate_policy"]["current_authority_diagnostics"]
    )


def test_ready_current_but_explicit_history_only_keeps_historical_version(db_session, tmp_path):
    _document, first_version, current, texts, provider, store = _two_versions(
        db_session, tmp_path, mode="current_ready"
    )
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=4,
        include_history=True,
        version_ids=[first_version.id],
        provider=provider,
        store=store,
    )
    assert hits
    assert all(hit.version_id == first_version.id for hit in hits)
    assert any(_target_like(hit.content) for hit in hits)
    assert any(hit.content == texts[3] for hit in hits)
    assert info["near_duplicate_policy"]["active_cross_version_documents"] == 0
    assert current.id != first_version.id
