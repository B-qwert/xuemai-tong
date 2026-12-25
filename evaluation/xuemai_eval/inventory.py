"""合成资料清单与阶段六实际解析/分块结果的只读盘点。

该脚本/模块只调用正式解析器与正式分块器，不修改生产代码，不访问数据库。
生成的 chunk_id 使用 ``stage6-<file_id>`` 作为 *本地参考版本前缀*，
只用于验证证据映射算法，**不是**队长运行时数据库中的真实 chunk_id。
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .dataset import load_json, write_jsonl


def sha256_file(path: Path) -> str:
    """流式计算文件 SHA256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_manifest(path: str | Path) -> dict[str, Any]:
    """读取资料清单并验证 file_id 唯一。"""
    manifest = load_json(path)
    documents = manifest.get("documents")
    if not isinstance(documents, list) or not documents:
        raise ValueError("docs_manifest.json 缺少非空 documents")
    file_ids = [str(document.get("file_id")) for document in documents]
    duplicates = [file_id for file_id, count in Counter(file_ids).items() if count > 1]
    if duplicates:
        raise ValueError(f"资料清单 file_id 不唯一: {duplicates}")
    for document in documents:
        for field in ("file_id", "relative_path", "file_type", "semester", "course"):
            if not document.get(field):
                raise ValueError(f"资料清单 {document.get('file_id')!r} 缺少 {field}")
    return manifest


def _ensure_backend_importable(repo_root: Path) -> None:
    backend = str((repo_root / "backend").resolve())
    if backend not in sys.path:
        sys.path.insert(0, backend)


@dataclass
class InventorySummary:
    """盘点摘要。"""

    file_count: int
    unique_sha_count: int
    duplicate_pairs: list[tuple[str, str]]
    paragraph_count: int
    child_chunk_count: int
    parent_chunk_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_count": self.file_count,
            "unique_sha_count": self.unique_sha_count,
            "duplicate_pairs": [list(pair) for pair in self.duplicate_pairs],
            "paragraph_count": self.paragraph_count,
            "child_chunk_count": self.child_chunk_count,
            "parent_chunk_count": self.parent_chunk_count,
        }


def build_inventory(
    repo_root: str | Path,
    manifest_path: str | Path,
    *,
    include_chunks: bool = True,
    reference_prefix: str = "stage6",
) -> dict[str, Any]:
    """使用正式解析器/分块器生成只读盘点；不写数据库、不联网。"""
    root = Path(repo_root).resolve()
    manifest = load_manifest(manifest_path)
    _ensure_backend_importable(root)
    from app.parsers.registry import parse_file
    from app.rag.chunking.chunker import chunk_document

    documents_out: list[dict[str, Any]] = []
    duplicates_by_sha: dict[str, list[str]] = {}
    warnings_count = 0
    for document in manifest["documents"]:
        file_id = str(document["file_id"])
        source = root / str(document["relative_path"])
        sha256 = sha256_file(source)
        duplicates_by_sha.setdefault(sha256, []).append(file_id)
        parsed = parse_file(source)
        paragraphs = [
            {
                "para_index": paragraph.para_index,
                "text": paragraph.text,
                "page": paragraph.page,
                "section": paragraph.section,
                "kind": paragraph.kind,
                "level": paragraph.level,
                "line_start": paragraph.line_start,
                "line_end": paragraph.line_end,
                "char_offset_start": paragraph.char_offset_start,
                "char_offset_end": paragraph.char_offset_end,
                "table_index": paragraph.table_index,
                "row_index": paragraph.row_index,
                "cell_index": paragraph.cell_index,
                "extra": paragraph.extra,
            }
            for paragraph in parsed.paragraphs
        ]
        warnings = [
            {"code": warning.code, "message": warning.message, "page": warning.page}
            for warning in parsed.warnings
        ]
        warnings_count += len(warnings)
        chunk_out: dict[str, Any] | None = None
        if include_chunks:
            result = chunk_document(parsed, version_id=f"{reference_prefix}-{file_id}")
            chunk_out = {
                "reference_version_id": f"{reference_prefix}-{file_id}",
                "note": "阶段六本地参考 chunk_id，不是队长运行时真实 chunk_id",
                "parents": [chunk.to_dict() for chunk in result.parents],
                "children": [chunk.to_dict() for chunk in result.children],
            }
        documents_out.append(
            {
                **document,
                "file_sha256": sha256,
                "exists": source.is_file(),
                "parse_status": parsed.status,
                "parse_warnings": warnings,
                "parse_metadata": parsed.metadata,
                "page_count": parsed.page_count,
                "parser_version": parsed.parser_version,
                "paragraph_count": len(paragraphs),
                "paragraphs": paragraphs,
                "text": parsed.text,
                "chunks": chunk_out,
            }
        )

    duplicate_pairs: list[tuple[str, str]] = []
    for file_ids in duplicates_by_sha.values():
        if len(file_ids) > 1:
            canonical = min(file_ids)
            duplicate_pairs.extend(
                (file_id, canonical) for file_id in file_ids if file_id != canonical
            )
    inventory = {
        "schema_version": "stage07-parser-inventory-v1",
        "reference_prefix": reference_prefix,
        "note": "chunks/child 中的 ID 仅为阶段六本地参考 ID；运行时映射必须使用队长导出的真实分块映射",
        "documents": documents_out,
    }
    summary = InventorySummary(
        file_count=len(documents_out),
        unique_sha_count=len(duplicates_by_sha),
        duplicate_pairs=duplicate_pairs,
        paragraph_count=sum(int(item["paragraph_count"]) for item in documents_out),
        child_chunk_count=sum(
            len((item.get("chunks") or {}).get("children", []))
            for item in documents_out
        ),
        parent_chunk_count=sum(
            len((item.get("chunks") or {}).get("parents", [])) for item in documents_out
        ),
    )
    inventory["summary"] = {
        **summary.to_dict(),
        "parse_warning_count": warnings_count,
    }
    return inventory


def save_inventory(inventory: dict[str, Any], path: str | Path) -> None:
    """保存盘点 JSON。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def load_inventory(path: str | Path) -> dict[str, Any]:
    """读取盘点 JSON。"""
    return load_json(path)


def document_index(inventory: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """返回 file_id -> 文档 的索引。"""
    return {str(item["file_id"]): item for item in inventory["documents"]}


def write_paragraph_quotes(inventory: dict[str, Any], path: str | Path) -> None:
    """把段落和参考 chunk 的对应关系写成 JSONL，便于人工抽查。"""
    rows: list[dict[str, Any]] = []
    for document in inventory["documents"]:
        for paragraph in document["paragraphs"]:
            rows.append(
                {
                    "file_id": document["file_id"],
                    "file_sha256": document["file_sha256"],
                    "logical_doc_id": document["logical_doc_id"],
                    "para_index": paragraph["para_index"],
                    "page": paragraph["page"],
                    "section": paragraph["section"],
                    "text": paragraph["text"],
                }
            )
    write_jsonl(path, rows)
