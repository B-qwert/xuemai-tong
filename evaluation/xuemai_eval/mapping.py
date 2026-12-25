"""逻辑证据到实际分块 ID 的确定性映射。

支持两种输入：
1. 阶段六正式解析/分块结果生成的本地参考 chunk（``verification_scope='stage6_reference'``）；
2. 队长导出的运行时 chunk 映射（``schema_version='stage07-runtime-chunk-map-v3'``，
   ``verification_scope='runtime'`` 仅在 provenance 显式为 ``real_runtime`` 时成立）。
   v3 要求完整 ``version_id`` 与来源声明；v1/v2 导出会被拒绝，不能截断或猜测 ID。

规则：先按文件 ID / 逻辑资料 ID / SHA256 解析资料，再要求 quote 在真实解析
文本中精确出现（只做空白归一化），最后按包含关系和段落范围定位子块。找不到
就返回未匹配；多个子块同时包含 quote 或 quote 跨块时返回歧义并进入人工审核。
不做模糊文本相似度猜测，也不自动把阶段六参考 ID 当成运行时真实 ID。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .dataset import load_json

RUNTIME_MAP_SCHEMA = "stage07-runtime-chunk-map-v3"
RUNTIME_MAP_PROVENANCE_VALUES: tuple[str, ...] = (
    "real_runtime",
    "synthetic_fixture",
    "external_unverified",
)
_RUNTIME_SCOPE_BY_PROVENANCE: dict[str, str] = {
    "real_runtime": "runtime",
    "synthetic_fixture": "runtime_synthetic",
    "external_unverified": "runtime_external_unverified",
}
_WS_RE = re.compile(r"\s+")


def normalize_ws(text: str) -> str:
    """只归一化空白，不改变标点与字符内容。"""
    return _WS_RE.sub(" ", text).strip()


@dataclass
class ChunkRecord:
    """统一后的分块记录。"""

    chunk_id: str
    chunk_type: str
    content: str
    file_id: str
    logical_doc_id: str
    version_id: str | None = None
    section: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    para_start: int | None = None
    para_end: int | None = None
    char_offset_start: int | None = None
    char_offset_end: int | None = None


@dataclass
class DocumentCorpus:
    """统一后的文档语料（段落来自正式解析结果，块来自参考或运行时）。"""

    file_id: str
    logical_doc_id: str
    file_sha256: str | None
    paragraphs: list[dict[str, Any]]
    chunks: list[ChunkRecord] = field(default_factory=list)
    chunk_scope: str = "stage6_reference"
    version_id: str | None = None


def runtime_chunks_from_export(
    runtime_map: dict[str, Any],
    inventory_docs: list[dict[str, Any]],
) -> dict[str, DocumentCorpus]:
    """按已文档化的 v3 导出契约读取运行时 chunk 映射。

    导出契约（见 evaluation/RUNTIME_MAPPING_CONTRACT.md）：
    ``{"schema_version": "stage07-runtime-chunk-map-v3",
       "provenance": "real_runtime|synthetic_fixture|external_unverified",
       "documents": [
      {"file_id": ..., "file_sha256": ..., "logical_doc_id": ..., "version_id": ...,
       "chunks": [
        {"chunk_id": ..., "chunk_type": ..., "content": ..., "section": ...,
         "page_start": ..., "page_end": ..., "para_start": ..., "para_end": ...}
      ]}
    ]}``

    ``provenance`` 必须由导出方显式提供并原样保留；只有 ``real_runtime`` 才会
    被标为真实运行时映射，``synthetic_fixture`` / ``external_unverified`` 不会被
    自动提升为真实运行时就绪。``version_id`` 和 ``chunk_id`` 都必须原样保留，
    不截断、不做包含或相似度匹配。导出中同一 file_id 可以出现多个 version_id，
    映射时按完整 version_id 区分。
    """
    if runtime_map.get("schema_version") != RUNTIME_MAP_SCHEMA:
        raise ValueError(
            f"runtime_map.schema_version 必须是 {RUNTIME_MAP_SCHEMA!r}，"
            f"收到 {runtime_map.get('schema_version')!r}"
        )
    provenance = str(runtime_map.get("provenance") or "")
    if provenance not in RUNTIME_MAP_PROVENANCE_VALUES:
        raise ValueError(
            "runtime_map.provenance 必须显式提供且属于 "
            f"{RUNTIME_MAP_PROVENANCE_VALUES!r}，收到 {provenance!r}"
        )
    raw_documents = runtime_map.get("documents")
    if not isinstance(raw_documents, list):
        raise ValueError("runtime_map.documents 必须是数组")  # noqa: TRY004
    by_file = {str(doc["file_id"]): doc for doc in inventory_docs}
    corpora: dict[str, DocumentCorpus] = {}
    seen_chunk_ids: set[str] = set()
    for raw_document in raw_documents:
        file_id = str(raw_document.get("file_id") or "")
        logical_doc_id = str(raw_document.get("logical_doc_id") or "")
        version_id = str(raw_document.get("version_id") or "")
        if not file_id or not logical_doc_id or not version_id:
            raise ValueError(
                "runtime_map 每个 document 必须有 file_id、logical_doc_id 和完整 version_id"
            )
        inventory_doc = by_file.get(file_id)
        if inventory_doc is None:
            raise ValueError(f"runtime_map 的 file_id 不在清单中: {file_id!r}")
        if logical_doc_id != str(inventory_doc["logical_doc_id"]):
            raise ValueError(
                f"runtime_map logical_doc_id 与 file_id 不匹配: {logical_doc_id!r} vs {file_id!r}"
            )
        exported_sha = raw_document.get("file_sha256")
        inventory_sha = inventory_doc.get("file_sha256")
        if exported_sha is not None and str(exported_sha) != str(inventory_sha):
            raise ValueError(f"runtime_map file_sha256 与清单不一致: {file_id!r}")
        key = f"{file_id}::{version_id}"
        if key in corpora:
            raise ValueError(f"runtime_map 重复的 file_id/version_id: {key!r}")
        chunks: list[ChunkRecord] = []
        for raw_chunk in raw_document.get("chunks", []):
            chunk_id = str(raw_chunk.get("chunk_id") or "")
            chunk_type = str(raw_chunk.get("chunk_type") or "")
            content = raw_chunk.get("content")
            if (
                not chunk_id
                or chunk_type not in ("parent", "child")
                or not isinstance(content, str)
            ):
                raise ValueError(
                    f"runtime_map chunk 非法（需要完整 chunk_id/chunk_type/content）: {raw_chunk!r}"
                )
            if chunk_id in seen_chunk_ids:
                raise ValueError(f"runtime_map 出现重复完整 chunk_id: {chunk_id!r}")
            seen_chunk_ids.add(chunk_id)
            chunk_version = raw_chunk.get("version_id")
            if chunk_version is not None and str(chunk_version) != version_id:
                raise ValueError(
                    f"runtime_map chunk version_id 与 document 不一致: {chunk_id!r}"
                )
            section = raw_chunk.get("section") or raw_chunk.get("section_path")
            if isinstance(section, (list, tuple)):
                section = " > ".join(str(item) for item in section)
            chunks.append(
                ChunkRecord(
                    chunk_id=chunk_id,
                    chunk_type=chunk_type,
                    content=content,
                    file_id=file_id,
                    logical_doc_id=logical_doc_id,
                    version_id=version_id,
                    section=str(section) if section else None,
                    page_start=raw_chunk.get("page_start"),
                    page_end=raw_chunk.get("page_end"),
                    para_start=raw_chunk.get("para_start"),
                    para_end=raw_chunk.get("para_end"),
                    char_offset_start=raw_chunk.get("char_offset_start"),
                    char_offset_end=raw_chunk.get("char_offset_end"),
                )
            )
        corpora[key] = DocumentCorpus(
            file_id=file_id,
            logical_doc_id=logical_doc_id,
            file_sha256=inventory_sha,
            paragraphs=inventory_doc.get("paragraphs", []),
            chunks=chunks,
            chunk_scope="runtime",
            version_id=version_id,
        )
    return corpora


def reference_corpora(
    inventory_docs: list[dict[str, Any]],
) -> dict[str, DocumentCorpus]:
    """把阶段六参考分块转成统一语料；key 为 file_id。

    同一逻辑资料可能有多个物理文件（例如 D02/D03 完全重复），必须按 file_id
    分开保存 chunk，不能因为 logical_doc_id 相同就把另一个文件的 chunk 拿来用。
    """
    corpora: dict[str, DocumentCorpus] = {}
    for doc in inventory_docs:
        file_id = str(doc["file_id"])
        if file_id in corpora:
            raise ValueError(f"清单中存在重复 file_id: {file_id!r}")
        chunks: list[ChunkRecord] = []
        for raw_chunk in (doc.get("chunks") or {}).get("children", []):
            section = raw_chunk.get("section") or raw_chunk.get("section_path")
            if isinstance(section, (list, tuple)):
                section = " > ".join(str(item) for item in section)
            chunks.append(
                ChunkRecord(
                    chunk_id=str(raw_chunk["chunk_id"]),
                    chunk_type=str(raw_chunk["chunk_type"]),
                    content=str(raw_chunk["content"]),
                    file_id=file_id,
                    logical_doc_id=str(doc["logical_doc_id"]),
                    section=str(section) if section else None,
                    page_start=raw_chunk.get("page_start"),
                    page_end=raw_chunk.get("page_end"),
                    para_start=raw_chunk.get("para_start"),
                    para_end=raw_chunk.get("para_end"),
                    char_offset_start=raw_chunk.get("char_offset_start"),
                    char_offset_end=raw_chunk.get("char_offset_end"),
                )
            )
        corpora[file_id] = DocumentCorpus(
            file_id=file_id,
            logical_doc_id=str(doc["logical_doc_id"]),
            file_sha256=doc.get("file_sha256"),
            paragraphs=doc.get("paragraphs", []),
            chunks=chunks,
            chunk_scope="stage6_reference",
        )
    return corpora


def _resolve_target_docs(
    evidence: dict[str, Any],
    inventory_docs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """解析证据指向的资料集合，返回 (文档列表, 解析说明)。"""
    source_doc_id = str(evidence.get("doc_id") or evidence.get("file_id") or "")
    logical_doc_id = str(evidence.get("logical_doc_id") or "")
    sha256 = evidence.get("file_sha256") or evidence.get("sha256")
    candidates = list(inventory_docs)
    notes: list[str] = []
    exact = [doc for doc in candidates if str(doc.get("file_id")) == source_doc_id]
    if exact:
        if logical_doc_id and logical_doc_id != str(exact[0].get("logical_doc_id")):
            notes.append("logical_doc_id 与 file_id 解析结果不一致")
        return exact, notes
    if logical_doc_id:
        matching = [
            doc
            for doc in candidates
            if str(doc.get("logical_doc_id")) == logical_doc_id
        ]
        if matching:
            notes.append("按 logical_doc_id 解析（file_id 未直接命中）")
            return matching, notes
    if sha256:
        matching = [doc for doc in candidates if doc.get("file_sha256") == sha256]
        if matching:
            notes.append("按 SHA256 解析（file_id 未直接命中）")
            return matching, notes
    return [], notes


def _find_quote_paragraphs(
    evidence: dict[str, Any],
    docs: list[dict[str, Any]],
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[str]]:
    """在真实解析段落中查找精确引文，返回 (doc, paragraph) 列表。"""
    quote = evidence.get("evidence_quote") or evidence.get("quote") or ""
    normalized_quote = normalize_ws(str(quote))
    notes: list[str] = []
    if not normalized_quote:
        return [], notes
    expected_para = evidence.get("para_index")
    found: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for doc in docs:
        for paragraph in doc.get("paragraphs", []):
            if (
                expected_para is not None
                and paragraph.get("para_index") != expected_para
            ):
                continue
            if normalized_quote in normalize_ws(str(paragraph.get("text", ""))):
                found.append((doc, paragraph))
    if found:
        return found, notes
    # 引文也许在别的段落，精确查找全部段落，交给调用方标记段落位置警告。
    for doc in docs:
        for paragraph in doc.get("paragraphs", []):
            if normalized_quote in normalize_ws(str(paragraph.get("text", ""))):
                found.append((doc, paragraph))
    if found:
        notes.append("引文在给定 para_index 之外找到，需要人工确认段落定位")
    return found, notes


def _chunk_contains_quote(chunk: ChunkRecord, normalized_quote: str) -> bool:
    return normalized_quote in normalize_ws(chunk.content)


def _quote_spanning_chunks(
    evidence: dict[str, Any],
    paragraphs: list[tuple[dict[str, Any], dict[str, Any]]],
    chunks: list[ChunkRecord],
) -> list[str]:
    """quote 不完整落在任一子块但被若干子块覆盖时，返回候选块 ID。"""
    quote = normalize_ws(
        str(evidence.get("evidence_quote") or evidence.get("quote") or "")
    )
    if not quote:
        return []
    paragraph_ids = {
        int(paragraph["para_index"])
        for _, paragraph in paragraphs
        if paragraph.get("para_index") is not None
    }
    covering: list[ChunkRecord] = []
    for chunk in chunks:
        if chunk.para_start is None or chunk.para_end is None:
            continue
        if not any(
            chunk.para_start <= para <= chunk.para_end for para in paragraph_ids
        ):
            continue
        covering.append(chunk)
    if not covering:
        return []
    covering.sort(
        key=lambda chunk: (
            chunk.char_offset_start if chunk.char_offset_start is not None else 10**18,
            chunk.chunk_id,
        )
    )
    combined = normalize_ws("\n\n".join(chunk.content for chunk in covering))
    if quote in combined:
        return [chunk.chunk_id for chunk in covering]
    return []


def map_evidence(
    inventory: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
    *,
    runtime_map: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """映射单批逻辑证据；返回逐条映射结果（不静默丢弃任何条目）。"""
    inventory_docs = list(inventory.get("documents", []))
    runtime_map_provenance: str | None = None
    if runtime_map is not None:
        corpora = runtime_chunks_from_export(runtime_map, inventory_docs)
        runtime_map_provenance = str(runtime_map.get("provenance") or "")
        global_chunk_scope = _RUNTIME_SCOPE_BY_PROVENANCE[runtime_map_provenance]
    else:
        corpora = reference_corpora(inventory_docs)
        global_chunk_scope = "stage6_reference"

    output: list[dict[str, Any]] = []
    for index, evidence in enumerate(evidence_rows):
        query_id = str(evidence.get("query_id") or "")
        source_doc_id = str(evidence.get("doc_id") or evidence.get("file_id") or "")
        quote = str(evidence.get("evidence_quote") or evidence.get("quote") or "")
        normalized_quote = normalize_ws(quote)
        grade = evidence.get("grade")
        raw_necessary = evidence.get("necessary")
        necessary = raw_necessary if isinstance(raw_necessary, bool) else None
        answer_points = evidence.get(
            "answer_points", evidence.get("supports_answer_points", [])
        )
        row: dict[str, Any] = {
            "evidence_key": f"{query_id}:{source_doc_id}:{evidence.get('para_index')}:{index}",
            "query_id": query_id,
            "source_doc_id": source_doc_id,
            "file_id": None,
            "logical_doc_id": evidence.get("logical_doc_id"),
            "file_sha256": evidence.get("file_sha256"),
            "version_id": evidence.get("version_id"),
            "requested_chunk_id": evidence.get("chunk_id"),
            "semester": evidence.get("semester"),
            "course": evidence.get("course"),
            "page": evidence.get("page"),
            "section": evidence.get("section"),
            "para_index": evidence.get("para_index"),
            "quote": quote,
            "grade": grade,
            "necessary": necessary,
            "answer_points": answer_points,
            "match_status": "unmatched",
            "matched_chunk_id": None,
            "matched_chunk_ids": [],
            "candidate_chunk_ids": [],
            "chunk_type": None,
            "runtime_verified": False,
            "runtime_map_provenance": runtime_map_provenance,
            "verification_scope": global_chunk_scope,
            "unmatched_reason": None,
            "manual_review_required": True,
            "issues": [],
        }
        if not normalized_quote:
            row["match_status"] = "unmatched_empty_quote"
            row["unmatched_reason"] = "evidence_quote 为空，无法做确定性文本定位"
            output.append(row)
            continue
        docs, resolution_notes = _resolve_target_docs(evidence, inventory_docs)
        row["issues"].extend(resolution_notes)
        if not docs:
            row["match_status"] = "unmatched_doc"
            row["unmatched_reason"] = "未按 file_id / logical_doc_id / SHA256 找到资料"
            output.append(row)
            continue
        if len(docs) > 1:
            row["issues"].append(
                "证据可解析到多个文件（疑似重复资料或缺失稳定 file_id）: "
                + ", ".join(str(doc["file_id"]) for doc in docs)
            )
            requested_version = str(evidence.get("version_id") or "")
            if runtime_map is not None and requested_version:
                versioned_docs = [
                    doc
                    for doc in docs
                    if f"{doc['file_id']}::{requested_version}" in corpora
                ]
                if len(versioned_docs) == 1:
                    docs = versioned_docs
                    row["issues"].append(
                        f"通过完整 version_id={requested_version!r} 唯一解析资料"
                    )
                else:
                    row["match_status"] = "ambiguous_document"
                    row["unmatched_reason"] = (
                        "按 file_id/logical_doc_id/SHA256 解析到多个文件，且完整 "
                        "version_id 无法唯一确定；不得自动取第一个"
                    )
                    output.append(row)
                    continue
            else:
                row["match_status"] = "ambiguous_document"
                row["unmatched_reason"] = (
                    "按 file_id/logical_doc_id/SHA256 解析到多个文件（如重复文件或"
                    "缺少稳定的 file_id/version_id），不得自动取第一个"
                )
                output.append(row)
                continue
        # 此时 docs 只有一个物理文件；逻辑别名若仍指向同文件也保留解析说明。
        primary = next(
            (doc for doc in docs if str(doc["file_id"]) == source_doc_id),
            docs[0],
        )
        row["file_id"] = primary.get("file_id")
        row["logical_doc_id"] = primary.get("logical_doc_id")
        row["file_sha256"] = primary.get("file_sha256")
        row["semester"] = primary.get("semester", row["semester"])
        row["course"] = primary.get("course", row["course"])
        if primary.get("file_id") != source_doc_id:
            row["issues"].append(
                f"证据 source_doc_id={source_doc_id!r} 通过逻辑别名映射到 {primary.get('file_id')!r}"
            )
        if runtime_map_provenance is not None:
            requested_version = str(evidence.get("version_id") or "")
            version_corpora = [
                corpus
                for corpus in corpora.values()
                if corpus.file_id == str(primary.get("file_id"))
            ]
            if requested_version:
                corpus = next(
                    (c for c in version_corpora if c.version_id == requested_version),
                    None,
                )
                if corpus is None:
                    row["match_status"] = "runtime_version_mismatch"
                    row["unmatched_reason"] = (
                        f"runtime_map 未提供完整 version_id={requested_version!r}；"
                        "不得截断或改用其他版本的 chunk"
                    )
                    output.append(row)
                    continue
            elif len(version_corpora) == 1:
                corpus = version_corpora[0]
            elif len(version_corpora) > 1:
                row["match_status"] = "runtime_version_ambiguous"
                row["unmatched_reason"] = (
                    "runtime_map 同一 file_id 有多个完整 version_id，但证据未指定；不得自动选择版本"
                )
                output.append(row)
                continue
            else:
                corpus = None
            row["version_id"] = (
                corpus.version_id if corpus else requested_version or None
            )
        else:
            corpus = corpora.get(str(primary.get("file_id")))
        if corpus is None:
            row["match_status"] = "runtime_missing_document"
            row["unmatched_reason"] = (
                "runtime_map 未提供该资料的运行时 chunk；不得静默回退到参考 chunk"
                if runtime_map_provenance is not None
                else "未找到资料对应的参考 chunk"
            )
            output.append(row)
            continue

        paragraph_matches, para_notes = _find_quote_paragraphs(evidence, docs)
        row["issues"].extend(para_notes)
        if not paragraph_matches:
            row["match_status"] = "unmatched_quote"
            row["unmatched_reason"] = (
                "evidence_quote 未在正式解析段落中精确出现（只做空白归一化）"
            )
            output.append(row)
            continue
        # 以主文档的段落作为定位依据；若 quote 仅出现在重复别名文件中，仍需人工复核。
        primary_paragraphs = [
            (doc, paragraph)
            for doc, paragraph in paragraph_matches
            if str(doc.get("file_id")) == str(primary.get("file_id"))
        ]
        if not primary_paragraphs:
            primary_paragraphs = paragraph_matches
            row["issues"].append("引文只在逻辑别名文件中找到，主文件未包含")
        target_paragraphs = primary_paragraphs
        found_para_indices = sorted(
            int(paragraph["para_index"])
            for _, paragraph in target_paragraphs
            if paragraph.get("para_index") is not None
        )
        row["found_para_indices"] = found_para_indices
        if (
            evidence.get("para_index") is not None
            and found_para_indices
            and ([int(evidence["para_index"])] != found_para_indices)
        ):
            row["issues"].append(
                f"para_index 不一致: annotated={evidence['para_index']} found={found_para_indices}"
            )
            row["manual_review_required"] = True
        if len(found_para_indices) > 1:
            row["issues"].append(f"quote 在多个段落精确出现: {found_para_indices}")
            row["manual_review_required"] = True

        expected_page = evidence.get("page")
        actual_pages = sorted(
            {
                int(paragraph["page"])
                for _, paragraph in target_paragraphs
                if paragraph.get("page") is not None
            }
        )
        row["found_pages"] = actual_pages
        if (
            expected_page is not None
            and actual_pages
            and int(expected_page) not in actual_pages
        ):
            row["issues"].append(
                f"page 不一致: annotated={expected_page} found={actual_pages}"
            )
            row["manual_review_required"] = True
        if expected_page is not None and not actual_pages:
            row["issues"].append(
                "证据标注了 page，但当前格式无可验证页码（DOCX/MD/TXT）"
            )
            row["manual_review_required"] = True

        expected_section = evidence.get("section")
        actual_sections = sorted(
            {
                str(paragraph["section"])
                for _, paragraph in target_paragraphs
                if paragraph.get("section")
            }
        )
        row["found_sections"] = actual_sections
        if (
            expected_section
            and actual_sections
            and str(expected_section) not in actual_sections
        ):
            row["issues"].append(
                f"section 不一致: annotated={expected_section!r} found={actual_sections}"
            )
            row["manual_review_required"] = True
        if expected_section and not actual_sections:
            row["issues"].append("证据标注了 section，但当前解析结果无可验证章节")
            row["manual_review_required"] = True

        children = [chunk for chunk in corpus.chunks if chunk.chunk_type == "child"]
        target_para_ids = {
            int(paragraph["para_index"])
            for _, paragraph in target_paragraphs
            if paragraph.get("para_index") is not None
        }
        # 段落索引是比“文本碰巧出现在另一段”更强的定位信息。
        # 有段落元数据时只在该证据所在段落的子块中找，避免标题词在多段重复造成假歧义。
        if target_para_ids and any(
            chunk.para_start is not None and chunk.para_end is not None
            for chunk in children
        ):
            children = [
                chunk
                for chunk in children
                if chunk.para_start is not None
                and chunk.para_end is not None
                and any(
                    chunk.para_start <= para <= chunk.para_end
                    for para in target_para_ids
                )
            ]
        normalized_quotes = normalized_quote
        candidates = [
            chunk
            for chunk in children
            if _chunk_contains_quote(chunk, normalized_quotes)
        ]
        requested_chunk_id = str(evidence.get("chunk_id") or "")
        # 如果引文没有完整落在单个块中，尝试给出跨块候选。
        status = "unmatched"
        reason: str | None = None
        if requested_chunk_id:
            requested = next(
                (
                    chunk
                    for chunk in corpus.chunks
                    if chunk.chunk_id == requested_chunk_id
                ),
                None,
            )
            if requested is None:
                status = "chunk_id_not_in_version"
                reason = (
                    f"证据指定的完整 chunk_id={requested_chunk_id!r} 不在当前版本的 chunk 中；"
                    "不得截断 UUID 或按前缀猜测"
                )
            elif any(chunk.chunk_id == requested_chunk_id for chunk in candidates):
                candidates = [requested]
                status = "matched"
            else:
                status = "chunk_id_mismatch"
                reason = f"证据指定的 chunk_id={requested_chunk_id!r} 存在，但不包含精确 quote"
        elif len(candidates) == 1:
            status = "matched"
        elif len(candidates) > 1:
            status = "ambiguous_chunk"
            reason = f"多个子块同时精确包含 quote: {len(candidates)} 个"
        else:
            spanning = _quote_spanning_chunks(evidence, target_paragraphs, children)
            if spanning:
                status = "spans_multiple_chunks"
                reason = "quote 跨越多个子块，不能自动指定单一 chunk_id"
                candidates = [
                    chunk for chunk in children if chunk.chunk_id in set(spanning)
                ]
            else:
                status = "paragraph_matched_no_chunk"
                reason = "quote 在段落中存在，但未在任何子块内容中精确出现"
        row["candidate_chunk_ids"] = [chunk.chunk_id for chunk in candidates]
        row["candidate_chunk_scope"] = global_chunk_scope
        row["match_status"] = status
        row["unmatched_reason"] = reason
        if status in {"matched", "ambiguous_chunk", "spans_multiple_chunks"}:
            row["matched_chunk_ids"] = [chunk.chunk_id for chunk in candidates]
        if status == "matched":
            chosen = candidates[0]
            row["matched_chunk_id"] = chosen.chunk_id
            row["chunk_type"] = chosen.chunk_type
            row["matched_chunk_content"] = chosen.content
            row["matched_chunk_section"] = chosen.section
            row["runtime_verified"] = global_chunk_scope == "runtime"
            row["manual_review_required"] = bool(row["issues"]) or (
                global_chunk_scope
                in {"runtime_synthetic", "runtime_external_unverified"}
            )
        else:
            row["manual_review_required"] = True
        output.append(row)
    return output


def mapping_summary(mapped_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """计算映射状态汇总，供报告使用。"""
    status_counts = Counter(str(row["match_status"]) for row in mapped_rows)
    by_scope = Counter(str(row["verification_scope"]) for row in mapped_rows)
    return {
        "evidence_count": len(mapped_rows),
        "status_counts": dict(status_counts),
        "matched_count": status_counts.get("matched", 0),
        "ambiguous_count": status_counts.get("ambiguous_chunk", 0),
        "unmatched_count": sum(
            count for status, count in status_counts.items() if status != "matched"
        ),
        "manual_review_required_count": sum(
            1 for row in mapped_rows if row["manual_review_required"]
        ),
        "runtime_verified_count": sum(
            1 for row in mapped_rows if row["runtime_verified"]
        ),
        "verification_scope_counts": dict(by_scope),
    }


def write_mapping_rows(rows: list[dict[str, Any]], path: str | Path) -> None:
    """保存逐条映射 JSONL。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows]
    target.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def load_runtime_map(path: str | Path) -> dict[str, Any]:
    """读取运行时 chunk 映射文件。"""
    return load_json(path)
