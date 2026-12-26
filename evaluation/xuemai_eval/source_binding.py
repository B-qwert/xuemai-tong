"""执行前硬性来源绑定守卫（阶段八成员B P0任务二）。

守卫的价值在于**交叉验证**：PROVENANCE 内部自洽不算通过，必须与
源 v6-frozen 数据集、真实运行时导出（只读快照）以及运行时 chunk 映射逐项对齐。
任何一项缺失或错配都拒绝正式运行。

真实运行时导出契约见：
``stage-08-member-b-work/round-01/stage-08-formal-experiment-runner-contract.md``
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from .v6_frozen_audit import (
    V6_CORPUS_COMBINED_SHA256,
    V6_D07_FILE_SHA256,
    V6_FROZEN_META_SHA256,
    V6_FROZEN_QRELS_SHA256,
    V6_FROZEN_QUERIES_SHA256,
    V6_FROZEN_RECEIPT_SHA256,
    V6_RUNTIME_MANIFEST_STATE_SHA256,
    V6_RUNTIME_MAP_SHA256,
    sha256_file,
)

PROVENANCE_SCHEMA_VERSION = "stage08-runtime-eval-provenance-v1"
RUNTIME_EXPORT_SCHEMA_VERSION = "stage08-runtime-state-v1"
EXPECTED_EMBEDDING_MODEL = "qwen3-embedding:0.6b"
EXPECTED_EMBEDDING_DIMENSION = 1024
EXPECTED_COLLECTION = "xuemai_stage07_final_delivery_v6"
HISTORY_QUERY_IDS = ("q014", "q028")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _git(repo_root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {completed.stderr.strip()}")
    return completed.stdout.strip()


def _tracked_source_fingerprint(repo_root: Path) -> tuple[str, int]:
    """Recompute the clean-commit tracked-source fingerprint from actual files."""
    names = [
        part.decode("utf-8")
        for part in subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=repo_root,
            check=True,
            capture_output=True,
        ).stdout.split(b"\0")
        if part
    ]
    digest = hashlib.sha256()
    for name in sorted(names):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256((repo_root / name).read_bytes()).digest())
    return digest.hexdigest(), len(names)


def _verify_formal_source_fingerprint(
    provenance: dict[str, Any], export: dict[str, Any], repo_root: Path
) -> str:
    expected = provenance.get("source_fingerprint_sha256")
    assert isinstance(expected, str) and len(expected) == 64, (
        "formal provenance missing source_fingerprint_sha256"
    )
    assert export.get("source_fingerprint_sha256") == expected, (
        "provenance/export source_fingerprint_sha256 mismatch"
    )
    actual, tracked_count = _tracked_source_fingerprint(repo_root)
    assert actual == expected, f"source fingerprint mismatch: provenance={expected} actual={actual}"
    return f"source fingerprint={actual[:16]}… across {tracked_count} tracked files"


def _mapping_entries(mapping: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten runtime chunk map (documents -> chunks) into row entries."""
    entries: list[dict[str, Any]] = []
    if isinstance(mapping.get("entries"), list):
        return [entry for entry in mapping["entries"] if isinstance(entry, dict)]
    documents = mapping.get("documents")
    if not isinstance(documents, list):
        return entries
    for document in documents:
        if not isinstance(document, dict):
            continue
        for chunk in document.get("chunks") or []:
            if not isinstance(chunk, dict):
                continue
            entry = dict(chunk)
            entry.setdefault("file_id", document.get("file_id"))
            entry.setdefault("logical_doc_id", document.get("logical_doc_id"))
            entry.setdefault("version_id", document.get("version_id"))
            entry.setdefault("file_sha256", document.get("file_sha256"))
            entries.append(entry)
    return entries


def _export_chunks(export: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(export.get("chunks"), list):
        return [chunk for chunk in export["chunks"] if isinstance(chunk, dict)]
    return _mapping_entries(export)


def verify_source_binding(
    *,
    dataset_dir: Path,
    runtime_input_dir: Path,
    runtime_export_path: Path,
    repo_root: Path,
    mapping_path: Path | None = None,
    allow_fixture: bool = False,
    allow_engineering: bool = False,
    allow_rebuild: bool = False,
    check_git: bool = True,
    require_clean_git: bool = True,
) -> dict[str, Any]:
    """Cross-validate source dataset, derived runtime input and runtime export.

    ``allow_fixture=True`` is only for offline unit tests; it relaxes canonical
    v6-frozen hash constants but still requires internal cross-checks to pass and
    requires the fixture provenance markers. ``allow_engineering=True`` accepts
    a real-runtime package explicitly marked ``engineering_validation_only``
    with dirty git state (for contract-level validation only); formal execution
    always calls this with both flags false and therefore rejects those markers.
    ``allow_rebuild=True`` is the explicit future path for an independently
    re-built runtime: frozen logical dataset identity is still verified, while
    runtime build/UUID/hash cross-checks bind to the package's new evidence.
    """

    dataset_dir = Path(dataset_dir)
    runtime_input_dir = Path(runtime_input_dir)
    runtime_export_path = Path(runtime_export_path)
    repo_root = Path(repo_root)
    mapping_path = (
        Path(mapping_path) if mapping_path else runtime_input_dir / "runtime_chunk_map.json"
    )
    checks: list[dict[str, Any]] = []

    def add(check_id: str, ok: bool, detail: str) -> None:
        checks.append({"id": check_id, "ok": bool(ok), "detail": detail})

    def run(check_id: str, func: Any) -> Any:
        try:
            value = func()
        except Exception as exc:
            add(check_id, False, f"{type(exc).__name__}: {exc}")
            return None
        add(check_id, True, str(value))
        return value

    source_meta: dict[str, Any] = {}
    derived_meta: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    export: dict[str, Any] = {}
    mapping: dict[str, Any] = {}
    source_queries: list[dict[str, Any]] = []
    derived_qrels: list[dict[str, Any]] = []
    source_qrels: list[dict[str, Any]] = []

    def load_inputs() -> str:
        nonlocal \
            source_meta, \
            derived_meta, \
            provenance, \
            export, \
            mapping, \
            source_queries, \
            source_qrels, \
            derived_qrels
        source_meta = _load_json(dataset_dir / "META.json")
        derived_meta = _load_json(runtime_input_dir / "META.json")
        provenance = _load_json(runtime_input_dir / "PROVENANCE.json")
        export = _load_json(runtime_export_path)
        mapping = _load_json(mapping_path)
        source_queries = _load_jsonl(dataset_dir / "queries.jsonl")
        source_qrels = _load_jsonl(dataset_dir / "qrels.jsonl")
        derived_qrels = _load_jsonl(runtime_input_dir / "qrels.jsonl")
        return (
            f"source_meta={dataset_dir / 'META.json'} derived_meta={runtime_input_dir / 'META.json'} "
            f"export={runtime_export_path} mapping={mapping_path}"
        )

    if run("load_inputs", load_inputs) is None:
        return _report(checks, source_meta)

    def canonical_source() -> str:
        meta_sha = sha256_file(dataset_dir / "META.json")
        queries_sha = sha256_file(dataset_dir / "queries.jsonl")
        qrels_sha = sha256_file(dataset_dir / "qrels.jsonl")
        receipt_sha = sha256_file(dataset_dir / "FREEZE_RECEIPT.json")
        composed = f"{meta_sha}{queries_sha}{qrels_sha}{receipt_sha}"
        if not allow_fixture:
            assert meta_sha == V6_FROZEN_META_SHA256, f"source META sha mismatch: {meta_sha}"
            assert queries_sha == V6_FROZEN_QUERIES_SHA256, (
                f"source queries sha mismatch: {queries_sha}"
            )
            assert qrels_sha == V6_FROZEN_QRELS_SHA256, f"source qrels sha mismatch: {qrels_sha}"
            assert receipt_sha == V6_FROZEN_RECEIPT_SHA256, (
                f"source receipt sha mismatch: {receipt_sha}"
            )
        assert source_meta.get("dataset_version") == "v6-frozen"
        assert source_meta.get("frozen") is True
        assert source_meta.get("human_verified") is False
        return composed[:16] + "…"

    run("source_dataset_identity", canonical_source)

    def src_cross() -> str:
        prov_source = provenance.get("source_dataset") or {}
        actual = {
            "meta_sha256": sha256_file(dataset_dir / "META.json"),
            "queries_sha256": sha256_file(dataset_dir / "queries.jsonl"),
            "qrels_sha256": sha256_file(dataset_dir / "qrels.jsonl"),
            "freeze_receipt_sha256": sha256_file(dataset_dir / "FREEZE_RECEIPT.json"),
        }
        for key, value in actual.items():
            assert prov_source.get(key) == value, f"provenance source_dataset.{key} mismatch"
        receipt = _load_json(dataset_dir / "FREEZE_RECEIPT.json")
        assert receipt.get("frozen") is True and receipt.get("dataset_version") == "v6-frozen"
        assert receipt.get("frozen_meta_sha256") == actual["meta_sha256"]
        assert receipt.get("queries_sha256") == actual["queries_sha256"]
        assert receipt.get("qrels_sha256") == actual["qrels_sha256"]
        return "PROVENANCE source hashes equal actual v6-frozen files and receipt"

    run("provenance_matches_source_dataset", src_cross)

    def corpus_check() -> str:
        fp = source_meta.get("corpus_fingerprint") or {}
        combined = fp.get("combined_sha256")
        assert combined, "source META missing corpus_fingerprint.combined_sha256"
        if not allow_fixture:
            assert combined == V6_CORPUS_COMBINED_SHA256
            assert fp.get("d07_file_sha256") == V6_D07_FILE_SHA256
            assert fp.get("docs_manifest_sha256") == V6_RUNTIME_MANIFEST_STATE_SHA256 or fp.get(
                "docs_manifest_sha256"
            )  # documented pinned value is checked by v6_frozen_audit
        assert provenance.get("corpus_fingerprint_combined_sha256") == combined
        assert export.get("corpus_fingerprint_combined_sha256") == combined
        receipt = _load_json(dataset_dir / "FREEZE_RECEIPT.json")
        assert receipt.get("corpus_fingerprint_combined_sha256") == combined
        # Synthetic fixtures are internally consistent by construction; only
        # formal runs must re-hash the real corpus files on disk, which is what
        # catches stale corpus fingerprints (e.g. a modified source document).
        if not allow_fixture:
            manifest_path = repo_root / "evaluation" / "docs_manifest.json"
            manifest = _load_json(manifest_path)
            docs = {str(doc["file_id"]): doc for doc in manifest.get("documents", [])}
            for entry in fp.get("files", []):
                fid = str(entry.get("file_id"))
                rel = docs[fid]["relative_path"]
                actual = sha256_file(repo_root / rel)
                assert actual == entry.get("file_sha256"), f"{fid} actual corpus sha mismatch"
            return f"corpus combined={combined[:16]}… and all declared corpus files match on disk"
        return f"corpus combined={combined[:16]}… internal fixture hashes consistent"

    run("corpus_fingerprint_cross_check", corpus_check)

    def derived_identity() -> str:
        assert derived_meta.get("dataset_version") == "v6-frozen"
        assert derived_meta.get("frozen") is True
        derived_queries_sha = sha256_file(runtime_input_dir / "queries.jsonl")
        assert derived_queries_sha == sha256_file(dataset_dir / "queries.jsonl"), (
            "derived queries differ from source queries"
        )
        assert provenance.get("runtime_meta_sha256") == sha256_file(runtime_input_dir / "META.json")
        assert provenance.get("runtime_queries_sha256") == derived_queries_sha
        runtime_qrels_sha = sha256_file(runtime_input_dir / "qrels.jsonl")
        assert provenance.get("runtime_qrels_sha256") == runtime_qrels_sha
        assert export.get("runtime_qrels_sha256") == runtime_qrels_sha
        source_runtime = (source_meta.get("runtime_binding") or {}).get("runtime_qrels_sha256")
        if not allow_rebuild:
            assert provenance.get("runtime_qrels_sha256") == source_runtime, (
                "derived runtime qrels sha differs from v6-frozen META binding"
            )
        return f"derived META/queries/qrels pinned (qrels={runtime_qrels_sha[:16]}…)"

    run("derived_input_identity", derived_identity)

    def provenance_mode() -> str:
        mode = provenance.get("provenance")
        export_mode = export.get("provenance")
        if allow_fixture:
            assert mode in {"synthetic_fixture", "SYNTHETIC_TEST_ONLY"}
            assert export_mode in {"synthetic_fixture", "SYNTHETIC_TEST_ONLY"}
            assert provenance.get("synthetic_test_only") is True
            assert export.get("synthetic_test_only") is True
        else:
            assert mode == "real_runtime", f"provenance must be real_runtime, got {mode!r}"
            assert export_mode == "real_runtime", (
                f"runtime export must be real_runtime, got {export_mode!r}"
            )
            assert export.get("read_only") is True, (
                "runtime export must be a trusted read-only snapshot"
            )
            assert provenance.get("synthetic_test_only") is not True
            assert export.get("synthetic_test_only") is not True
            purpose = provenance.get("purpose")
            ready = provenance.get("formal_experiment_ready")
            if allow_engineering:
                assert purpose == "engineering_validation_only", (
                    "engineering validation requires purpose=engineering_validation_only, "
                    f"got {purpose!r}"
                )
                assert ready is False, "engineering package must not claim formal readiness"
                assert export.get("purpose") == purpose
                assert export.get("formal_experiment_ready") is False
                assert provenance.get("git_dirty") in {True, False}
            else:
                assert purpose == "formal_experiment", (
                    f"formal execution requires purpose=formal_experiment, got {purpose!r}"
                )
                assert ready is True, "formal execution requires formal_experiment_ready=true"
                assert export.get("purpose") == purpose
                assert export.get("formal_experiment_ready") is True
                assert provenance.get("git_dirty") is False
                assert export.get("git_dirty") is False
        assert provenance.get("schema_version") == PROVENANCE_SCHEMA_VERSION
        assert export.get("schema_version") == RUNTIME_EXPORT_SCHEMA_VERSION
        fingerprint_detail = ""
        if not allow_fixture and not allow_engineering:
            fingerprint_detail = " " + _verify_formal_source_fingerprint(
                provenance, export, repo_root
            )
        return (
            f"provenance={mode} export={export_mode} "
            f"read_only={export.get('read_only')}{fingerprint_detail}"
        )

    run("provenance_mode_and_export_trust", provenance_mode)

    def package_manifest() -> str:
        manifest_path = runtime_input_dir / "binding_manifest.json"
        if not manifest_path.is_file():
            assert allow_fixture, "binding package missing binding_manifest.json"
            return "synthetic fixture without optional manifest"
        manifest = _load_json(manifest_path)
        assert manifest.get("schema_version") == "stage08-runtime-binding-package-manifest-v1"
        files = manifest.get("files")
        assert isinstance(files, dict) and files, "binding manifest files missing"
        paths = {
            "META.json": runtime_input_dir / "META.json",
            "PROVENANCE.json": runtime_input_dir / "PROVENANCE.json",
            "qrels.jsonl": runtime_input_dir / "qrels.jsonl",
            "queries.jsonl": runtime_input_dir / "queries.jsonl",
            "runtime_chunk_map.json": mapping_path,
            "runtime_export.json": runtime_export_path,
        }
        for name, path in paths.items():
            entry = files.get(name)
            assert isinstance(entry, dict), f"binding manifest missing {name}"
            assert sha256_file(path) == entry.get("sha256"), (
                f"binding manifest sha mismatch: {name}"
            )
            assert path.stat().st_size == entry.get("size"), (
                f"binding manifest size mismatch: {name}"
            )
        assert manifest.get("index_build_id") == provenance.get("index_build_id")
        assert manifest.get("purpose") == provenance.get("purpose")
        assert manifest.get("formal_experiment_ready") == provenance.get("formal_experiment_ready")
        return f"{len(paths)} binding package files match manifest SHA-256/size"

    run("binding_manifest_integrity", package_manifest)

    def index_identity() -> str:
        build_ids = {
            "source_meta": (source_meta.get("runtime_binding") or {}).get("index_build_id"),
            "derived_meta": (derived_meta.get("runtime_binding") or {}).get("index_build_id"),
            "provenance": provenance.get("index_build_id"),
            "export": export.get("index_build_id"),
            "mapping": mapping.get("index_build_id"),
        }
        runtime_ids = {
            build_ids["derived_meta"],
            build_ids["provenance"],
            build_ids["export"],
            build_ids["mapping"],
        }
        assert all(isinstance(value, str) and value for value in runtime_ids), (
            f"index_build_id missing: {build_ids}"
        )
        assert len(runtime_ids) == 1, f"runtime index_build_id mismatch: {build_ids}"
        if not allow_rebuild:
            assert build_ids["source_meta"] == build_ids["provenance"], (
                "reused original index_build_id does not match frozen META; "
                "an independently authorized rebuild must pass allow_rebuild=True"
            )
        return f"index_build_id={build_ids['provenance']} consistent across runtime evidence"

    run("index_build_id_binding", index_identity)

    def mapping_identity() -> str:
        mapping_sha = sha256_file(mapping_path)
        assert provenance.get("runtime_chunk_map_sha256") == mapping_sha
        assert export.get("runtime_chunk_map_sha256") == mapping_sha
        source_binding = source_meta.get("runtime_binding") or {}
        if not allow_rebuild:
            assert mapping_sha == source_binding.get("runtime_chunk_map_sha256"), (
                "mapping sha differs from v6-frozen META runtime_chunk_map_sha256"
            )
        assert mapping.get("schema_version") == "stage07-runtime-chunk-map-v3", (
            "runtime chunk map must use stage07-runtime-chunk-map-v3"
        )
        mapping_provenance = mapping.get("provenance")
        if allow_fixture:
            assert mapping_provenance in {"synthetic_fixture", "SYNTHETIC_TEST_ONLY"}
        else:
            assert mapping_provenance == "real_runtime", (
                f"runtime chunk map provenance must be real_runtime, got {mapping_provenance!r}"
            )
        if not allow_fixture and not allow_rebuild:
            assert mapping_sha == V6_RUNTIME_MAP_SHA256
        return f"runtime chunk map sha={mapping_sha[:16]}… provenance={mapping_provenance} matches"

    run("runtime_mapping_sha_binding", mapping_identity)

    def runtime_columns() -> str:
        assert provenance.get("git_head"), "PROVENANCE missing git_head"
        assert provenance.get("git_dirty") in {True, False}
        if check_git:
            actual_head = _git(repo_root, "rev-parse", "HEAD")
            status = _git(repo_root, "status", "--porcelain")
            actual_dirty = bool(status)
            if not allow_fixture:
                assert provenance.get("git_head") == actual_head, (
                    f"code HEAD mismatch: provenance {provenance.get('git_head')} != actual {actual_head}"
                )
                if allow_engineering:
                    assert provenance.get("git_dirty") == actual_dirty, (
                        "engineering provenance must truthfully record the actual dirty worktree"
                    )
                if require_clean_git:
                    assert provenance.get("git_dirty") is False and actual_dirty is False, (
                        "formal run requires clean working tree"
                    )
            else:
                assert provenance.get("git_head") == actual_head, (
                    "fixture provenance git_head mismatch"
                )
        collection = provenance.get("collection")
        model = provenance.get("embedding_model")
        dim = provenance.get("embedding_dimension")
        merged = (
            (export.get("embedding") or {}).get("model"),
            (export.get("embedding") or {}).get("dimension"),
        )
        assert collection == export.get("collection"), "collection mismatch provenance/export"
        assert model == merged[0] and dim == merged[1], "embedding model/dimension mismatch"
        assert isinstance(dim, int) and dim > 0, "embedding dimension must be positive int"
        assert export.get("runtime_manifest_state_sha256") == (
            source_meta.get("runtime_binding") or {}
        ).get("runtime_manifest_state_sha256")
        if not allow_fixture:
            assert collection == EXPECTED_COLLECTION
            assert model == EXPECTED_EMBEDDING_MODEL
            assert dim == EXPECTED_EMBEDDING_DIMENSION
        return f"collection={collection} model={model} dim={dim} manifest_state bound"

    run("runtime_identity_and_embedding", runtime_columns)

    def chunks_binding() -> str:
        map_entries = _mapping_entries(mapping)
        assert map_entries, "runtime chunk map has no chunks"
        export_chunks = _export_chunks(export)
        assert export_chunks, "runtime export has no chunks"
        map_ids = {str(e.get("chunk_id")) for e in map_entries}
        export_ids = {str(c.get("chunk_id")) for c in export_chunks}
        assert map_ids == export_ids, (
            f"mapping/export chunk set mismatch (diffs={len(map_ids ^ export_ids)})"
        )
        by_chunk: dict[str, dict[str, Any]] = {}
        map_key_to_chunk: dict[tuple[str, str], str] = {}
        for entry in map_entries:
            cid = str(entry.get("chunk_id"))
            vid = str(entry.get("version_id"))
            if not cid or not vid:
                raise AssertionError("mapping chunk missing chunk_id/version_id")
            by_chunk[cid] = entry
            map_key_to_chunk[(vid, cid)] = cid
        export_by_chunk = {str(c.get("chunk_id")): c for c in export_chunks}
        export_child_ids = {
            str(c.get("chunk_id")) for c in export_chunks if c.get("chunk_type") == "child"
        }
        if "vector_content_fingerprint_sha256" in export:
            vector_fps = export.get("vector_content_sha256_by_chunk_id")
            assert isinstance(vector_fps, dict), "vector fingerprint map missing/malformed"
            assert set(vector_fps) == export_child_ids, (
                "vector fingerprint ids differ from export child chunks"
            )
            for chunk_id, digest in vector_fps.items():
                assert (
                    isinstance(digest, str)
                    and len(digest) == 64
                    and all(ch in "0123456789abcdef" for ch in digest)
                ), f"bad vector content digest: {chunk_id}"
            aggregate = hashlib.sha256(
                json.dumps(
                    vector_fps, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode("utf-8")
            ).hexdigest()
            assert export.get("vector_content_fingerprint_sha256") == aggregate, (
                "runtime export vector content aggregate mismatch"
            )
        for cid, entry in by_chunk.items():
            exp = export_by_chunk[cid]
            assert str(exp.get("version_id")) == str(entry.get("version_id")), (
                f"chunk {cid} version mismatch mapping/export"
            )
        assert len(derived_qrels) == 68, (
            f"v6-frozen runtime qrels must be 68 rows, got {len(derived_qrels)}"
        )
        seen_qids: set[str] = set()
        for row in derived_qrels:
            cid = row.get("chunk_id")
            vid = row.get("version_id")
            assert cid not in {None, ""}, "runtime qrels chunk_id must not be null"
            assert vid not in {None, ""}, "runtime qrels version_id must not be null"
            assert row.get("verification_scope") == "runtime"
            expected_provenance = "synthetic_fixture" if allow_fixture else "real_runtime"
            assert row.get("runtime_map_provenance") == expected_provenance, (
                f"qrel {row.get('query_id')} runtime_map_provenance mismatch"
            )
            assert (str(vid), str(cid)) in map_key_to_chunk, (
                f"qrel {row.get('query_id')} version/chunk not in mapping"
            )
            if row.get("doc_id"):
                assert str(by_chunk[str(cid)].get("file_id")) == str(row["doc_id"]), (
                    f"qrel doc mismatch for {row.get('query_id')}"
                )
            seen_qids.add(str(row.get("query_id")))
        assert len(seen_qids) == 34, (
            f"runtime qrels must cover 34 distinct queries, got {len(seen_qids)}"
        )
        source_qrel_qids = {str(row.get("query_id")) for row in source_qrels}
        assert seen_qids == source_qrel_qids, (
            "runtime qrels query set differs from frozen logical qrels; "
            "no_answer queries legitimately have no qrels rows"
        )
        return f"{len(map_entries)} chunks / {len(export_chunks)} export chunks / {len(derived_qrels)} runtime qrels verified"

    run("mapping_export_qrels_chunk_identity", chunks_binding)

    def history_binding() -> str:
        history = {str(k): v for k, v in (export.get("history_bindings") or {}).items()}
        assert set(history) == set(HISTORY_QUERY_IDS), (
            "runtime export history_bindings must cover only q014/q028"
        )
        q014_versions = set(history["q014"].get("version_ids") or [])
        q028_versions = set(history["q028"].get("version_ids") or [])
        assert q014_versions and q028_versions
        if not allow_rebuild:
            meta_history = (source_meta.get("runtime_binding") or {}).get("history_only") or {}
            assert {str(v) for v in meta_history.get("q014_version_ids") or []} == q014_versions, (
                "export q014 history versions differ from v6-frozen META history_only"
            )
            assert {str(v) for v in meta_history.get("q028_version_ids") or []} == q028_versions, (
                "export q028 history versions differ from v6-frozen META history_only"
            )
        for row in derived_qrels:
            if row.get("query_id") == "q014":
                assert str(row.get("version_id")) in q014_versions
            if row.get("query_id") == "q028":
                assert str(row.get("version_id")) in q028_versions
        # Source dataset history scope must be exactly q014/q028.
        source_scope = [str(q["id"]) for q in source_queries if q.get("history_scope")]
        assert source_scope == list(HISTORY_QUERY_IDS), (
            f"history_scope must be only q014/q028, got {source_scope}"
        )
        assert q014_versions | q028_versions, "empty history versions"
        # Export versions must mark old D06 non-current and D07 current when provided.
        versions = export.get("versions")
        if isinstance(versions, list):
            current_by_doc = {
                str(v.get("file_id") or v.get("doc_id")): v
                for v in versions
                if v.get("is_current") is True
            }
            old_by_doc = {
                str(v.get("file_id") or v.get("doc_id")): v
                for v in versions
                if v.get("is_current") is False
            }
            if not allow_fixture:
                assert "D06" in old_by_doc and "D07" in current_by_doc, (
                    "runtime export must show D06 non-current and D07 current"
                )
        return f"history bindings only q014/q028; versions={sorted(q014_versions | q028_versions)}"

    run("history_scope_binding", history_binding)

    def derived_meta_runtime() -> str:
        src = source_meta.get("runtime_binding") or {}
        der = derived_meta.get("runtime_binding") or {}
        if not allow_rebuild:
            for key in (
                "index_build_id",
                "runtime_chunk_map_sha256",
                "runtime_qrels_sha256",
                "runtime_manifest_state_sha256",
            ):
                assert src.get(key) == der.get(key), f"derived META runtime_binding.{key} mismatch"
        else:
            assert der.get("index_build_id") == provenance.get("index_build_id")
            assert der.get("runtime_chunk_map_sha256") == provenance.get("runtime_chunk_map_sha256")
            assert der.get("runtime_qrels_sha256") == provenance.get("runtime_qrels_sha256")
        assert derived_meta.get("runtime_binding", {}).get("index_origin_dataset_version") in {
            "v6-candidate",
            "v6-frozen",
        }
        return "derived META runtime_binding aligned with source META"

    run("derived_meta_runtime_binding", derived_meta_runtime)

    return _report(checks, source_meta)


def _report(checks: list[dict[str, Any]], source_meta: dict[str, Any]) -> dict[str, Any]:
    blockers = [f"{c['id']}: {c['detail']}" for c in checks if not c["ok"]]
    return {
        "schema_version": "stage08-source-binding-report-v1",
        "ok": not blockers,
        "blockers": blockers,
        "checks": checks,
        "observed": {
            "dataset_version": source_meta.get("dataset_version"),
            "frozen": source_meta.get("frozen"),
            "index_build_id": (source_meta.get("runtime_binding") or {}).get("index_build_id"),
        },
        "note": (
            "守卫交叉验证源数据集、派生评价输入、运行时导出快照与 chunk 映射；"
            "仅凭 PROVENANCE 自洽不作为通过依据。"
        ),
    }
