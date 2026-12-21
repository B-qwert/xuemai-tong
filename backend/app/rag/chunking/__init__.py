"""chunking 包：父子文本块切分入口。"""

from __future__ import annotations

from app.rag.chunking.chunker import (
    CHUNKER_VERSION,
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_MAX_CHUNK_SIZE,
    DEFAULT_MIN_CHUNK_SIZE,
    DEFAULT_PARENT_CHUNK_OVERLAP,
    DEFAULT_PARENT_CHUNK_SIZE,
    SENTENCE_BOUNDARIES,
    Chunk,
    ChunkConfig,
    ChunkResult,
    ChunkType,
    chunk_document,
    content_hash,
    make_chunk_id,
    make_vector_id,
)

__all__ = [
    "CHUNKER_VERSION",
    "DEFAULT_CHUNK_OVERLAP",
    "DEFAULT_CHUNK_SIZE",
    "DEFAULT_MAX_CHUNK_SIZE",
    "DEFAULT_MIN_CHUNK_SIZE",
    "DEFAULT_PARENT_CHUNK_OVERLAP",
    "DEFAULT_PARENT_CHUNK_SIZE",
    "SENTENCE_BOUNDARIES",
    "Chunk",
    "ChunkConfig",
    "ChunkResult",
    "ChunkType",
    "chunk_document",
    "content_hash",
    "make_chunk_id",
    "make_vector_id",
]
