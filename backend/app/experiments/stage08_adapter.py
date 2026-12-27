"""Real stage-08 experiment adapter for the leader-owned product backend.

The adapter is the only formal-experiment entry point owned by member A. It
supplies the three approved P0 families (retrieval-only, fixed/agent RAG and
plain/trace) without reading expected answers or qrels. B remains responsible
for plan scheduling, metrics, source-binding admission and persistent budget.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agent.answer_prompt import (
    AGENT_PLANNER_PROMPT_TEMPLATE_ID,
    FINAL_ANSWER_MAX_TOKENS,
    FINAL_ANSWER_PROMPT_TEMPLATE_ID,
    render_evidence_snapshot,
)
from app.agent.production import AgentServices, ProductionAgent
from app.core import constants as C
from app.core.budget import TaskBudget, estimate_cost_cny
from app.core.config import settings
from app.core.exceptions import AppError
from app.experiments.fixed_rag import (
    FixedRagRequest,
    _citation_from_evidence,
    run_fixed_rag,
)
from app.knowledge_graph.service import trace_concepts
from app.llm.deepseek_client import DeepSeekClient
from app.rag.citation.service import live_evidence
from app.rag.embedding import get_embedding_provider
from app.rag.indexing.store import ChromaVectorStore
from app.rag.retrieval.history_scope import HistoryScope, normalize_history_scope
from app.rag.retrieval.hybrid import RetrievalError, retrieve
from app.services.chat_service import final_state_outcome
from app.services.knowledge_ports import list_document_status

ADAPTER_ID = "leader-stage08-real-v1"
ADAPTER_SCHEMA_VERSION = "stage08-adapter-result-v1"

EXP1_GROUPS = {"vector", "bm25", "vector_bm25_rrf"}
EXP2_GROUPS = {"fixed_rag", "agent_rag"}
EXP3_GROUPS = {"plain_retrieval", "cross_semester_trace"}
SUPPORTED_GROUPS = EXP1_GROUPS | EXP2_GROUPS | EXP3_GROUPS

EXP1 = "exp1_vector_hybrid"
EXP2 = "exp2_rag_vs_agent_rag"
EXP3 = "exp3_retrieval_vs_cross_semester_trace"

DEFAULT_TOP_K = 10
DEFAULT_RRF_K = 60
DEFAULT_CANDIDATE_K = 20
DEFAULT_EVIDENCE_CHAR_LIMIT = 8000
DEFAULT_TEMPERATURE = 0.0
DEFAULT_FINAL_MAX_TOKENS = FINAL_ANSWER_MAX_TOKENS
DEFAULT_AGENT_MAX_LLM_CALLS = 3
DEFAULT_AGENT_MAX_TOOL_CALLS = 6
DEFAULT_AGENT_MAX_RETRIES = 1
DEFAULT_AGENT_MAX_SECONDS = 90.0


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_experiment(group_id: str) -> str:
    if group_id in EXP1_GROUPS:
        return EXP1
    if group_id in EXP2_GROUPS:
        return EXP2
    if group_id in EXP3_GROUPS:
        return EXP3
    raise ValueError(f"unsupported stage-08 experiment variant: {group_id}")


def _cost_from_tokens(
    *, llm_calls: int, prompt_tokens: int | None, completion_tokens: int | None
) -> dict[str, Any]:
    if llm_calls == 0 and prompt_tokens in (None, 0) and completion_tokens in (None, 0):
        return {
            "amount": 0.0,
            "currency": "CNY",
            "source": "not_applicable_no_paid_model",
        }
    if prompt_tokens is None or completion_tokens is None:
        return {"amount": None, "currency": "CNY", "source": "unavailable"}
    amount = round(estimate_cost_cny(prompt_tokens, completion_tokens), 8)
    return {
        "amount": amount,
        "currency": "CNY",
        "source": "estimated_from_tokens_at_configured_rates",
    }


def _token_usage(
    *, llm_calls: int, prompt_tokens: int | None, completion_tokens: int | None
) -> dict[str, Any]:
    if llm_calls == 0:
        return {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "source": "not_applicable_no_model_call",
        }
    if prompt_tokens is None and completion_tokens is None:
        return {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "source": "unavailable",
        }
    total = (
        (prompt_tokens or 0) + (completion_tokens or 0)
        if prompt_tokens is not None and completion_tokens is not None
        else None
    )
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total,
        "source": "provider_usage" if total is not None else "unavailable",
    }


def _trim_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Public-safe citation source fields only; never hidden prompt/CoT."""
    result: list[dict[str, Any]] = []
    for source in evidence:
        if not isinstance(source, dict):
            continue
        result.append(
            {
                key: source.get(key)
                for key in (
                    "evidence_id",
                    "chunk_id",
                    "document_id",
                    "version_id",
                    "version_no",
                    "document_title",
                    "doc_type",
                    "semester_id",
                    "semester_name",
                    "course_id",
                    "course_name",
                    "page_no",
                    "section_path",
                    "is_valid",
                    "file_available",
                    "semantic_support",
                    "allow_historical",
                )
                if key in source
            }
        )
    return result


def _collect_chunk_ids(value: Any, output: list[str]) -> None:
    if isinstance(value, dict):
        chunk_id = value.get("chunk_id")
        if isinstance(chunk_id, str) and chunk_id and chunk_id not in output:
            output.append(chunk_id)
        for child in value.values():
            _collect_chunk_ids(child, output)
    elif isinstance(value, list):
        for child in value:
            _collect_chunk_ids(child, output)


class LeaderStage08Adapter:
    """A-owned real adapter implementing B's ``Adapter`` Protocol.

    Construction is dependency-injected so B can point ``session_factory`` and
    ``store`` at an isolated runtime copy and pass an independently budgeted
    ``DeepSeekClient``. The adapter itself never creates a network client.
    """

    adapter_id = ADAPTER_ID
    synthetic_test_only = False

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        user_id: str = C.DEFAULT_USER_ID,
        provider: Any | None = None,
        store: ChromaVectorStore | None = None,
        client: DeepSeekClient | None = None,
        runtime_export_path: str | Path | None = None,
        mapping_path: str | Path | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.user_id = user_id
        self.provider = provider
        self.store = store
        self.client = client
        self.runtime_export_path = Path(runtime_export_path) if runtime_export_path else None
        self.mapping_path = Path(mapping_path) if mapping_path else None
        self._mapping_cache: dict[tuple[str, str], dict[str, Any]] = {}

    # -------------------------- input/config --------------------------
    def _requested_top_k(self, plan: dict[str, Any], group_id: str) -> tuple[int, int, int, str]:
        params = plan.get("retrieval_params") or {}
        top_k = int(params.get("top_k", DEFAULT_TOP_K))
        if top_k != DEFAULT_TOP_K:
            raise ValueError("stage-08 P0 adapter requires frozen top_k=10")
        rrf_k = int(params.get("rrf_k", DEFAULT_RRF_K))
        if rrf_k != DEFAULT_RRF_K:
            raise ValueError("stage-08 P0 adapter requires frozen rrf_k=60")
        candidate_k = int(params.get("candidate_k", DEFAULT_CANDIDATE_K))
        if candidate_k != DEFAULT_CANDIDATE_K:
            raise ValueError("stage-08 P0 adapter requires frozen candidate_k=20")
        if group_id in EXP1_GROUPS:
            mode = {"vector": "vector", "bm25": "bm25", "vector_bm25_rrf": "hybrid"}[group_id]
        else:
            mode = "hybrid"
        return top_k, rrf_k, candidate_k, mode

    def _validate_plan(self, plan: dict[str, Any], group_id: str) -> dict[str, Any]:
        if group_id not in SUPPORTED_GROUPS:
            raise ValueError(f"unsupported stage-08 experiment variant: {group_id}")
        declared = plan.get("adapter_id") or plan.get("adapter")
        if declared is not None and declared != self.adapter_id:
            raise ValueError("plan adapter_id does not match leader-stage08-real-v1")
        expected_prompt = FINAL_ANSWER_PROMPT_TEMPLATE_ID if group_id in EXP2_GROUPS else None
        if group_id in EXP2_GROUPS and plan.get("prompt_template_id") not in (
            None,
            expected_prompt,
        ):
            raise ValueError(
                "plan prompt_template_id conflicts with stage08-shared-final-answer-v1"
            )
        gen = plan.get("generation_params") or {}
        if group_id in EXP2_GROUPS:
            temperature = gen.get("temperature", DEFAULT_TEMPERATURE)
            max_tokens = gen.get(
                "max_tokens", gen.get("final_max_tokens", DEFAULT_FINAL_MAX_TOKENS)
            )
            thinking = gen.get("thinking", gen.get("thinking_enabled", False))
            if float(temperature) != DEFAULT_TEMPERATURE:
                raise ValueError("stage-08 exp2 final temperature must be 0.0")
            if int(max_tokens) != DEFAULT_FINAL_MAX_TOKENS:
                raise ValueError("stage-08 exp2 final max_tokens must be 1500")
            if bool(thinking) is not False:
                raise ValueError("stage-08 exp2 thinking must be disabled")
        top_k, rrf_k, candidate_k, mode = self._requested_top_k(plan, group_id)
        return {
            "top_k": top_k,
            "rrf_k": rrf_k,
            "candidate_k": candidate_k,
            "mode": mode,
            "experiment_id": _canonical_experiment(group_id),
        }

    def _load_runtime(
        self, plan: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        export_raw = plan.get("runtime_export") or self.runtime_export_path
        if not export_raw:
            raise ValueError("plan missing runtime_export path")
        export_path = Path(str(export_raw))
        if not export_path.is_file():
            raise ValueError("runtime_export file not found")
        export = json.loads(export_path.read_text(encoding="utf-8"))
        if not isinstance(export, dict):
            raise ValueError("runtime_export is not an object")
        if export.get("schema_version") != "stage08-runtime-state-v1":
            raise ValueError("runtime_export schema_version must be stage08-runtime-state-v1")
        if export.get("provenance") != "real_runtime" or export.get("read_only") is not True:
            raise ValueError("runtime_export is not trusted read_only real_runtime")
        if export.get("synthetic_test_only") is not False:
            raise ValueError("runtime_export must not be synthetic")
        if not export.get("index_build_id") or not export.get("collection"):
            raise ValueError("runtime_export missing index_build_id/collection")
        runtime_input_dir = plan.get("runtime_input_dir")
        raw_mapping = plan.get("mapping_path") or self.mapping_path
        if raw_mapping is None and runtime_input_dir:
            raw_mapping = Path(str(runtime_input_dir)) / "runtime_chunk_map.json"
        if raw_mapping is None:
            raise ValueError("plan missing mapping_path")
        mapping_path = Path(str(raw_mapping))
        if not mapping_path.is_file():
            raise ValueError("runtime mapping file not found")
        mapping_sha = _sha256_file(mapping_path)
        if mapping_sha != export.get("runtime_chunk_map_sha256"):
            raise ValueError("mapping SHA does not match runtime_export")
        cache_key = (str(mapping_path.resolve()), mapping_sha)
        if cache_key not in self._mapping_cache:
            mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
            if not isinstance(mapping, dict) or mapping.get("schema_version") != (
                "stage07-runtime-chunk-map-v3"
            ):
                raise ValueError("mapping schema must be stage07-runtime-chunk-map-v3")
            if mapping.get("provenance") != "real_runtime":
                raise ValueError("mapping provenance must be real_runtime")
            if mapping.get("index_build_id") != export.get("index_build_id"):
                raise ValueError("mapping index_build_id differs from runtime_export")
            version_to_file: dict[str, str] = {}
            chunk_to_version: dict[str, str] = {}
            chunk_to_file: dict[str, str] = {}
            for document in mapping.get("documents", []):
                version_id = document.get("version_id")
                file_id = document.get("file_id")
                if not isinstance(version_id, str) or not isinstance(file_id, str):
                    raise ValueError("mapping document lacks version_id/file_id")
                version_to_file[version_id] = file_id
                for chunk in document.get("chunks", []) or []:
                    chunk_id = chunk.get("chunk_id")
                    if not isinstance(chunk_id, str):
                        raise ValueError("mapping chunk lacks chunk_id")
                    chunk_to_version[chunk_id] = version_id
                    chunk_to_file[chunk_id] = file_id
            export_chunks = export.get("chunks")
            if not isinstance(export_chunks, list) or not export_chunks:
                raise ValueError("runtime_export has no chunks")
            export_chunk_ids = {
                item.get("chunk_id") for item in export_chunks if isinstance(item, dict)
            }
            if export_chunk_ids != set(chunk_to_version):
                raise ValueError("runtime_export chunks differ from mapping chunks")
            self._mapping_cache[cache_key] = {
                "path": str(mapping_path),
                "sha256": mapping_sha,
                "version_to_file": version_to_file,
                "chunk_to_version": chunk_to_version,
                "chunk_to_file": chunk_to_file,
                "documents": mapping.get("documents", []),
                "history_bindings": export.get("history_bindings") or {},
                "current_version_ids": frozenset(
                    str(version["version_id"])
                    for version in (
                        export.get("versions")
                        or [
                            document
                            for document in mapping.get("documents", [])
                            if isinstance(document, dict)
                            and document.get("is_current") is True
                            and document.get("version_status") == "ready"
                        ]
                    )
                    if isinstance(version, dict)
                    and version.get("is_current") is True
                    and version.get("version_status") == "ready"
                    and isinstance(version.get("version_id"), str)
                ),
            }
        mapping_index = self._mapping_cache[cache_key]
        identity = {
            "index_build_id": export.get("index_build_id"),
            "collection": export.get("collection"),
            "embedding": export.get("embedding"),
            "runtime_export_path": str(export_path),
            "runtime_export_sha256": _sha256_file(export_path),
            "mapping_path": str(mapping_path),
            "mapping_sha256": mapping_sha,
            "git_head": export.get("git_head"),
            "git_dirty": export.get("git_dirty"),
            "purpose": export.get("purpose"),
            "formal_experiment_ready": export.get("formal_experiment_ready"),
        }
        return export, identity, mapping_index

    def _query_scope(
        self,
        query: dict[str, Any],
        export: dict[str, Any],
        mapping_index: dict[str, Any],
    ) -> HistoryScope:
        requires = bool(query.get("requires_explicit_history"))
        raw_history = query.get("history_scope")
        if requires:
            if not isinstance(raw_history, dict):
                raise ValueError("explicit-history query missing history_scope")
            if raw_history.get("include_history") is not True:
                raise ValueError("explicit-history query has include_history != true")
            version_ids = raw_history.get("version_ids")
            if not isinstance(version_ids, list) or not version_ids:
                raise ValueError("explicit-history query has empty version_ids")
            scope = normalize_history_scope(True, version_ids)
            declared_build = raw_history.get("runtime_index_build_id")
            if declared_build is not None and declared_build != export.get("index_build_id"):
                raise ValueError("query history binding was resolved for another runtime build")
            query_id = str(query.get("id") or "")
            expected = (mapping_index.get("history_bindings") or {}).get(query_id)
            if not isinstance(expected, dict) or set(expected.get("version_ids") or []) != set(
                scope.version_ids
            ):
                raise ValueError("query history scope differs from runtime_export history_bindings")
            return scope
        if isinstance(raw_history, dict) and raw_history.get("include_history") is True:
            raise ValueError("current-only query unexpectedly requests history")
        return normalize_history_scope(False, None)

    # ---------------------------- output ----------------------------
    def _base_result(
        self,
        *,
        query_id: str | None,
        plan: dict[str, Any],
        group_id: str,
        experiment_id: str | None,
        started: float,
    ) -> dict[str, Any]:
        return {
            "schema_version": ADAPTER_SCHEMA_VERSION,
            "adapter_id": self.adapter_id,
            "query_id": query_id,
            "experiment_id": experiment_id,
            "plan_experiment_id": plan.get("experiment_id"),
            "variant": group_id,
            "group_id": group_id,
            "status": "failed",
            "execution_status": "failed",
            "product_status": "failed",
            "requested_scope": None,
            "requested_filters": {
                "semester_ids": [],
                "course_ids": [],
                "doc_types": [],
            },
            "scope": None,
            "retrieval_scope": None,
            "retrieved_version_ids": [],
            "ranked_chunk_ids": None,
            "ranked_doc_ids": None,
            "retrieval_runs": [],
            "retrieval_timing": None,
            "answer": None,
            "citations": None,
            "tool_calls": [],
            "tool_call_count": 0,
            "retry_count": 0,
            "refused": None,
            "refusal_reason": None,
            "degraded_reason": None,
            "error": None,
            "error_type": None,
            "error_code": None,
            "truncated": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "retrieval_latency_ms": None,
            "generation_latency_ms": None,
            "llm_calls": 0,
            "http_calls": 0,
            "token_usage": _token_usage(llm_calls=0, prompt_tokens=None, completion_tokens=None),
            "cost": _cost_from_tokens(llm_calls=0, prompt_tokens=None, completion_tokens=None),
            "actual_model": None,
            "prompt_template_id": None,
            "planner_prompt_template_id": None,
            "params": None,
            "runtime_binding": None,
            "evidence_count": 0,
            "evidence_context_chars": 0,
            "trace": None,
            "timeline": None,
            "earliest_observable_semester": None,
            "trace_status": None,
            "extra_evidence_chunk_ids": [],
            "extra_evidence_version_ids": [],
            "generated_at": _utc_now(),
        }

    def _failure(
        self,
        base: dict[str, Any],
        started: float,
        *,
        message: str,
        error_code: str,
        error_type: str | None = None,
        product_status: str = "failed",
        status: str = "failed",
    ) -> dict[str, Any]:
        base.update(
            {
                "status": status,
                "execution_status": status,
                "product_status": product_status,
                "error": message,
                "error_code": error_code,
                "error_type": error_type or "AdapterError",
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        )
        return base

    def _retrieval_scope(
        self,
        *,
        scope: HistoryScope,
        cfg: dict[str, Any],
        retrieved_versions: list[str],
    ) -> dict[str, Any]:
        return {
            "include_history": scope.include_history,
            "version_ids": list(scope.version_ids) if scope.include_history else [],
            "semester_ids": [],
            "course_ids": [],
            "doc_types": [],
            "mode": cfg["mode"],
            "top_k": cfg["top_k"],
            "rrf_k": cfg["rrf_k"],
            "candidate_k": cfg["candidate_k"],
            "retrieved_version_ids": list(dict.fromkeys(retrieved_versions)),
        }

    def _doc_ids_for_chunks(self, chunk_ids: list[str], mapping_index: dict[str, Any]) -> list[str]:
        return list(
            dict.fromkeys(
                mapping_index["chunk_to_file"][chunk_id]
                for chunk_id in chunk_ids
                if chunk_id in mapping_index["chunk_to_file"]
            )
        )

    def _with_common_identity(
        self,
        base: dict[str, Any],
        *,
        scope: HistoryScope,
        identity: dict[str, Any],
        cfg: dict[str, Any],
        extra_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        requested = (
            scope.echo()
            if hasattr(scope, "echo")
            else {
                "include_history": scope.include_history,
                "version_ids": list(scope.version_ids),
            }
        )
        base.update(
            {
                "requested_scope": dict(requested),
                "scope": dict(requested),
                "requested_filters": {
                    "semester_ids": [],
                    "course_ids": [],
                    "doc_types": [],
                },
                "runtime_binding": identity,
            }
        )
        params = {
            "model_requested": settings.DEEPSEEK_MODEL,
            "mode": cfg["mode"],
            "top_k": cfg["top_k"],
            "rrf_k": cfg["rrf_k"],
            "candidate_k": cfg["candidate_k"],
            "temperature": None,
            "max_tokens": None,
            "thinking": None,
            "evidence_char_limit": None,
        }
        if extra_params:
            params.update(extra_params)
        base["params"] = params
        return base

    def _check_client_audit(self) -> tuple[list[Any], int]:
        audit = getattr(self.client, "audit", None)
        return (list(audit) if isinstance(audit, list) else []), int(
            getattr(self.client, "http_request_count", 0) or 0
        )

    def _audit_token_sums(self, entries: list[Any]) -> tuple[int | None, int | None]:
        if not entries:
            return None, None
        inputs = [
            int(getattr(entry, "input_tokens", 0) or 0)
            for entry in entries
            if isinstance(getattr(entry, "input_tokens", 0), int)
        ]
        outputs = [
            int(getattr(entry, "output_tokens", 0) or 0)
            for entry in entries
            if isinstance(getattr(entry, "output_tokens", 0), int)
        ]
        if not inputs or not outputs or (sum(inputs) == 0 and sum(outputs) == 0):
            return None, None
        return sum(inputs), sum(outputs)

    # --------------------------- exp1 ---------------------------
    def _execute_exp1(
        self,
        session: Session,
        *,
        question: str,
        scope: HistoryScope,
        cfg: dict[str, Any],
        base: dict[str, Any],
        identity: dict[str, Any],
        mapping_index: dict[str, Any],
    ) -> dict[str, Any]:
        started = time.perf_counter()
        hits, info = retrieve(
            session,
            user_id=self.user_id,
            query=question,
            mode=cfg["mode"],
            top_n=cfg["top_k"],
            rrf_k=cfg["rrf_k"],
            vector_top_k=cfg["candidate_k"],
            bm25_top_k=cfg["candidate_k"],
            include_history=scope.include_history,
            version_ids=list(scope.version_ids) if scope.include_history else None,
            provider=self.provider,
            store=self.store,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        chunks = [hit.chunk_id for hit in hits]
        versions = list(dict.fromkeys(hit.version_id for hit in hits))
        docs = self._doc_ids_for_chunks(chunks, mapping_index)
        self._with_common_identity(
            base,
            scope=scope,
            identity=identity,
            cfg=cfg,
            extra_params={
                "model_requested": None,
                "temperature": None,
                "max_tokens": None,
                "thinking": None,
            },
        )
        base.update(
            {
                "status": "ok",
                "execution_status": "ok",
                "product_status": "succeeded",
                "retrieval_scope": self._retrieval_scope(
                    scope=scope, cfg=cfg, retrieved_versions=versions
                ),
                "retrieved_version_ids": versions,
                "ranked_chunk_ids": chunks,
                "ranked_doc_ids": docs,
                "retrieval_runs": [
                    {
                        "tool": "retrieve",
                        "mode": cfg["mode"],
                        "requested_top_n": cfg["top_k"],
                        "effective_top_n": cfg["top_k"],
                        "ranked_chunk_ids": chunks,
                        "retrieved_version_ids": versions,
                        "total": len(hits),
                        "scope": scope.echo() if hasattr(scope, "echo") else None,
                        "latency_ms": latency_ms,
                        "timing": info.get("timing", {}),
                    }
                ],
                "retrieval_timing": info.get("timing", {}),
                "retrieval_latency_ms": latency_ms,
                "generation_latency_ms": 0,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "llm_calls": 0,
                "http_calls": 0,
                "refused": None,
                "refusal_reason": None,
                "truncated": False,
                "token_usage": _token_usage(
                    llm_calls=0, prompt_tokens=None, completion_tokens=None
                ),
                "cost": _cost_from_tokens(llm_calls=0, prompt_tokens=None, completion_tokens=None),
            }
        )
        return base

    # --------------------------- exp3 ---------------------------
    def _trace_extra(
        self,
        trace: dict[str, Any],
        base_chunk_ids: list[str],
        mapping_index: dict[str, Any],
        allowed_version_ids: set[str],
    ) -> tuple[list[str], list[str]]:
        collected: list[str] = []
        _collect_chunk_ids(trace.get("axes"), collected)
        _collect_chunk_ids(trace.get("relations"), collected)
        chunk_to_version = mapping_index["chunk_to_version"]
        unauthorized = [
            chunk_id
            for chunk_id in collected
            if chunk_id not in chunk_to_version
            or chunk_to_version[chunk_id] not in allowed_version_ids
        ]
        if unauthorized:
            raise ValueError(
                "TRACE_SCOPE_VIOLATION: trace returned chunk outside trusted scope "
                f"({len(unauthorized)} chunks)"
            )
        base_set = set(base_chunk_ids)
        extras = [chunk_id for chunk_id in collected if chunk_id not in base_set]
        versions = list(
            dict.fromkeys(
                mapping_index["chunk_to_version"][chunk_id]
                for chunk_id in extras
                if chunk_id in mapping_index["chunk_to_version"]
            )
        )
        return extras, versions

    @staticmethod
    def _validate_trace_scope(
        trace: dict[str, Any],
        *,
        allowed_version_ids: set[str],
        mapping_index: dict[str, Any],
    ) -> None:
        """Fail closed if any returned trace evidence is outside the trusted scope."""
        chunk_to_version = mapping_index["chunk_to_version"]

        def walk(value: Any) -> None:
            if isinstance(value, dict):
                version_id = value.get("version_id")
                if isinstance(version_id, str) and version_id not in allowed_version_ids:
                    raise ValueError(
                        f"TRACE_SCOPE_VIOLATION: version outside trusted scope: {version_id}"
                    )
                for key in ("chunk_id", "parent_id"):
                    chunk_id = value.get(key)
                    if isinstance(chunk_id, str):
                        mapped = chunk_to_version.get(chunk_id)
                        if mapped is None or mapped not in allowed_version_ids:
                            raise ValueError(
                                "TRACE_SCOPE_VIOLATION: chunk outside trusted scope: "
                                f"{key}={chunk_id}"
                            )
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(trace)

    def _execute_exp3(
        self,
        session: Session,
        *,
        question: str,
        scope: HistoryScope,
        cfg: dict[str, Any],
        base: dict[str, Any],
        identity: dict[str, Any],
        mapping_index: dict[str, Any],
        trace_variant: bool,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        retrieval_started = time.perf_counter()
        hits, info = retrieve(
            session,
            user_id=self.user_id,
            query=question,
            mode="hybrid",
            top_n=cfg["top_k"],
            rrf_k=cfg["rrf_k"],
            vector_top_k=cfg["candidate_k"],
            bm25_top_k=cfg["candidate_k"],
            include_history=scope.include_history,
            version_ids=list(scope.version_ids) if scope.include_history else None,
            provider=self.provider,
            store=self.store,
        )
        retrieval_ms = int((time.perf_counter() - retrieval_started) * 1000)
        chunks = [hit.chunk_id for hit in hits]
        versions = list(dict.fromkeys(hit.version_id for hit in hits))
        docs = self._doc_ids_for_chunks(chunks, mapping_index)
        self._with_common_identity(
            base,
            scope=scope,
            identity=identity,
            cfg=cfg,
            extra_params={
                "model_requested": None,
                "temperature": None,
                "max_tokens": None,
                "thinking": None,
            },
        )
        base.update(
            {
                "status": "ok",
                "execution_status": "ok",
                "product_status": "succeeded",
                "retrieval_scope": self._retrieval_scope(
                    scope=scope, cfg=cfg, retrieved_versions=versions
                ),
                "retrieved_version_ids": versions,
                "ranked_chunk_ids": chunks,
                "ranked_doc_ids": docs,
                "retrieval_runs": [
                    {
                        "tool": "retrieve_base",
                        "mode": "hybrid",
                        "requested_top_n": cfg["top_k"],
                        "effective_top_n": cfg["top_k"],
                        "ranked_chunk_ids": chunks,
                        "retrieved_version_ids": versions,
                        "total": len(hits),
                        "scope": scope.echo(),
                        "latency_ms": retrieval_ms,
                        "timing": info.get("timing", {}),
                    }
                ],
                "retrieval_timing": info.get("timing", {}),
                "retrieval_latency_ms": retrieval_ms,
                "generation_latency_ms": 0,
                "llm_calls": 0,
                "http_calls": 0,
                "refused": None,
                "refusal_reason": None,
                "truncated": False,
                "token_usage": _token_usage(
                    llm_calls=0, prompt_tokens=None, completion_tokens=None
                ),
                "cost": _cost_from_tokens(llm_calls=0, prompt_tokens=None, completion_tokens=None),
            }
        )
        if not trace_variant:
            base.update(
                {
                    "trace_status": "not_applicable",
                    "trace": None,
                    "timeline": None,
                    "earliest_observable_semester": None,
                    "extra_evidence_chunk_ids": [],
                    "extra_evidence_version_ids": [],
                }
            )
            base["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return base
        trace_started = time.perf_counter()
        hit_dicts = [
            hit.citation_evidence
            | {
                "rrf_score": hit.rrf_score,
                "vector_rank": hit.vector_rank,
                "bm25_rank": hit.bm25_rank,
                "hit_sources": list(hit.hit_sources),
                "cosine_similarity": hit.cosine_similarity,
                "cosine_distance": hit.cosine_distance,
                "bm25_score": hit.bm25_score,
                "context": hit.context,
                "parent_id": hit.parent_id,
            }
            for hit in hits
        ]
        allowed_version_ids = (
            set(scope.version_ids)
            if scope.include_history
            else set(mapping_index.get("current_version_ids") or ())
        )
        if not allowed_version_ids:
            raise ValueError("TRACE_SCOPE_VIOLATION: no trusted versions available")
        trace = trace_concepts(
            session,
            user_id=self.user_id,
            query=question,
            top_n=cfg["top_k"],
            use_retrieval=True,
            retrieval_hits=hit_dicts,
            provider=self.provider,
            store=self.store,
            scope=scope,
        )
        self._validate_trace_scope(
            trace,
            allowed_version_ids=allowed_version_ids,
            mapping_index=mapping_index,
        )
        trace_ms = int((time.perf_counter() - trace_started) * 1000)
        retrieval_info = trace.get("retrieval") or {}
        semesters = retrieval_info.get("semesters") if isinstance(retrieval_info, dict) else None
        if not isinstance(semesters, list):
            semesters = []
        extras, extra_versions = self._trace_extra(
            trace, chunks, mapping_index, allowed_version_ids
        )
        base.update(
            {
                "trace_status": "available",
                "trace": trace,
                "timeline": (
                    retrieval_info.get("timeline", []) if isinstance(retrieval_info, dict) else []
                ),
                "earliest_observable_semester": semesters[0] if semesters else None,
                "extra_evidence_chunk_ids": extras,
                "extra_evidence_version_ids": extra_versions,
                "trace_latency_ms": trace_ms,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        )
        return base

    # --------------------------- exp2 ---------------------------
    def _client_tokens_for_fixed(self, result: Any) -> tuple[int | None, int | None]:
        return result.prompt_tokens, result.completion_tokens

    def _execute_fixed(
        self,
        session: Session,
        *,
        question: str,
        scope: HistoryScope,
        cfg: dict[str, Any],
        base: dict[str, Any],
        identity: dict[str, Any],
        mapping_index: dict[str, Any],
    ) -> dict[str, Any]:
        request = FixedRagRequest(
            question=question,
            include_history=scope.include_history,
            version_ids=list(scope.version_ids) if scope.include_history else None,
            top_n=cfg["top_k"],
            mode="hybrid",
            rrf_k=cfg["rrf_k"],
        )
        result = run_fixed_rag(
            session,
            user_id=self.user_id,
            request=request,
            client=self.client,
            provider=self.provider,
            store=self.store,
        )
        chunks = [item.chunk_id for item in result.search_results]
        docs = self._doc_ids_for_chunks(chunks, mapping_index)
        self._with_common_identity(
            base,
            scope=scope,
            identity=identity,
            cfg=cfg,
            extra_params={
                "temperature": DEFAULT_TEMPERATURE,
                "max_tokens": DEFAULT_FINAL_MAX_TOKENS,
                "thinking": False,
                "evidence_char_limit": DEFAULT_EVIDENCE_CHAR_LIMIT,
                "fixed_max_llm_calls": 1,
            },
        )
        ok = result.status in {"succeeded", "degraded"}
        status = "ok" if ok else "failed"
        prompt_tokens, completion_tokens = self._client_tokens_for_fixed(result)
        usage = _token_usage(
            llm_calls=result.llm_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        base.update(
            {
                "status": status,
                "execution_status": status,
                "product_status": result.status,
                "retrieval_scope": self._retrieval_scope(
                    scope=scope, cfg=cfg, retrieved_versions=result.retrieved_version_ids
                ),
                "retrieved_version_ids": list(result.retrieved_version_ids),
                "ranked_chunk_ids": chunks,
                "ranked_doc_ids": docs,
                "retrieval_runs": [
                    {
                        "tool": "fixed_hybrid_retrieve",
                        "mode": "hybrid",
                        "requested_top_n": cfg["top_k"],
                        "effective_top_n": cfg["top_k"],
                        "ranked_chunk_ids": chunks,
                        "retrieved_version_ids": list(result.retrieved_version_ids),
                        "total": len(result.search_results),
                        "scope": scope.echo(),
                        "latency_ms": result.retrieval_latency_ms,
                    }
                ],
                "retrieval_timing": result.retrieval.timing_ms,
                "retrieval_latency_ms": result.retrieval_latency_ms,
                "generation_latency_ms": result.llm_latency_ms,
                "latency_ms": result.latency_ms,
                "answer": result.answer,
                "citations": [citation.model_dump(mode="json") for citation in result.citations],
                "tool_calls": [],
                "tool_call_count": 0,
                "retry_count": result.retry_count,
                "llm_calls": result.llm_calls,
                "http_calls": result.http_request_count,
                "refused": result.refused,
                "refusal_reason": result.degraded_reason if result.refused else None,
                "degraded_reason": result.degraded_reason,
                "error_code": result.error_code,
                "error_type": result.error_kind,
                "error": result.error_message if result.status == "failed" else None,
                "truncated": bool(
                    result.finish_reason == "length"
                    or result.error_kind == "model_output_truncated"
                ),
                "actual_model": result.actual_model,
                "prompt_template_id": result.prompt_template_id,
                "planner_prompt_template_id": None,
                "evidence_context_chars": result.evidence_context_chars,
                "final_prompt_chars": result.final_prompt_chars,
                "token_usage": usage,
                "cost": _cost_from_tokens(
                    llm_calls=result.llm_calls,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                ),
            }
        )
        return base

    def _live_citation_sources(self, session: Session, services: AgentServices) -> bool:
        """Match product post-run source revalidation without persistence."""
        try:
            live = live_evidence(session, user_id=self.user_id, evidence=list(services.sources))
        except Exception:
            return False
        services.sources[:] = [source for source in live if source.get("is_valid") is not False]
        return True

    def _agent_citations(
        self, session: Session, state: dict[str, Any], services: AgentServices
    ) -> list[dict[str, Any]]:
        sources_by_label = {s["evidence_id"]: s for s in services.sources}
        citations: list[dict[str, Any]] = []
        for index in list(state.get("citations") or []):
            evidence = sources_by_label.get(f"E{index}")
            if evidence is None:
                continue
            citation = _citation_from_evidence(
                session, user_id=self.user_id, evidence=evidence, citation_index=int(index)
            )
            if citation is not None:
                citations.append(citation.model_dump(mode="json"))
        return citations

    def _execute_agent(
        self,
        session: Session,
        *,
        question: str,
        scope: HistoryScope,
        cfg: dict[str, Any],
        base: dict[str, Any],
        identity: dict[str, Any],
        mapping_index: dict[str, Any],
    ) -> dict[str, Any]:
        from app.services.chat_service import C_settings_agent

        started = time.perf_counter()
        audit_before, http_before = self._check_client_audit()
        services = AgentServices(
            db=session,
            user_id=self.user_id,
            semester_ids=[],
            course_ids=[],
            doc_types=[],
            include_history=scope.include_history,
            version_ids=list(scope.version_ids),
            documents=[
                {
                    "title": d.title,
                    "searchable": d.searchable,
                    "version_status": d.version_status,
                }
                for d in list_document_status(session, user_id=self.user_id)
            ],
            history=[{"role": "user", "content": question}],
            retrieve=partial(retrieve, provider=self.provider, store=self.store),
            trace=partial(trace_concepts, provider=self.provider, store=self.store),
            retrieval_top_n_limit=cfg["top_k"],
        )
        budget = TaskBudget(
            max_llm_calls=C_settings_agent("AGENT_MAX_LLM_CALLS", 3),
            max_tool_calls=C_settings_agent("AGENT_MAX_TOOL_CALLS", 6),
            max_retries=C_settings_agent("AGENT_MAX_RETRIES", 1),
            max_seconds=float(C_settings_agent("AGENT_TOTAL_TIMEOUT", 90)),
        )
        # Formal experiments preserve unknown-outcome requests: never retry a
        # timeout/disconnect/invalid-response attempt, or an ambiguous 502/504
        # gateway response, that may already be billed. Explicit HTTP 429 and
        # non-gateway 5xx (plus legacy 408) remain the only automatic retry
        # candidates under the existing TaskBudget retry limit.
        agent = ProductionAgent(
            services,
            budget,
            client=self.client,
            batch_budget=None,
            retry_on_unknown_http_outcome=False,
        )
        state = agent.run()
        session.rollback()
        source_live = self._live_citation_sources(session, services)
        source_by_label = {s["evidence_id"]: s for s in services.sources}
        cited_labels = [f"E{index}" for index in state.get("citations", [])]
        cited_stale = any(label not in source_by_label for label in cited_labels)
        if not source_live or cited_stale:
            stale_indices = list(state.get("citations", []))
            state["status"] = "degraded"
            state["final_answer"] = (
                "当前资料在回答生成后发生变化，未能保存可核验的引用。请重新提问。"
            )
            state["citations"] = []
            state["invalid_citations"] = stale_indices
            state["citation_status"] = "invalid"
            state["evidence_supported"] = False
            state["degraded_reason"] = "citation_source_invalidated"
            state["error_code"] = None
            state["error_message"] = None
        outcome = final_state_outcome(state)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        success_status = outcome["message_status"] not in {"failed"}
        status = "ok" if success_status else "failed"
        audit_after, http_after = self._check_client_audit()
        new_audit = audit_after[len(audit_before) :]
        prompt_tokens, completion_tokens = self._audit_token_sums(new_audit)
        llm_calls = int(state.get("llm_call_count", budget.llm.used) or 0)
        http_calls = max(0, http_after - http_before)
        usage = _token_usage(
            llm_calls=llm_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        if (
            usage.get("source") == "unavailable"
            and isinstance(state.get("total_tokens"), int)
            and state["total_tokens"] > 0
        ):
            usage["total_tokens"] = state["total_tokens"]
            usage["source"] = "provider_total_only"
        tool_history = list(state.get("tool_history") or [])
        tool_failures = list(state.get("tool_failures") or [])
        tool_calls = tool_history + [
            {
                "ok": False,
                "tool": failure.get("tool"),
                "step": failure.get("step"),
                "error_type": failure.get("error_category"),
                "error_code": failure.get("reason_code"),
            }
            for failure in tool_failures
            if isinstance(failure, dict)
        ]
        refused = outcome["message_status"] == "degraded" and state.get("status") == "no_evidence"
        refusal_reason = None
        if refused:
            refusal_reason = (
                "citation_source_invalidated"
                if state.get("evidence_invalidated")
                else outcome.get("degraded_reason")
            )
        self._with_common_identity(
            base,
            scope=scope,
            identity=identity,
            cfg=cfg,
            extra_params={
                "temperature": DEFAULT_TEMPERATURE,
                "max_tokens": DEFAULT_FINAL_MAX_TOKENS,
                "thinking": False,
                "evidence_char_limit": DEFAULT_EVIDENCE_CHAR_LIMIT,
                "agent_max_llm_calls": budget.max_llm_calls,
                "agent_max_tool_calls": budget.max_tool_calls,
                "agent_max_retries": budget.max_retries,
                "agent_max_seconds": budget.max_seconds,
                "agent_top_n_limit": cfg["top_k"],
            },
        )
        trace_from_state = state.get("trace") or None
        retrieval_runs = []
        for run in list(state.get("retrieval_runs") or []):
            item = dict(run)
            ranked = item.get("ranked_chunk_ids")
            if isinstance(ranked, list):
                item["ranked_doc_ids"] = self._doc_ids_for_chunks(ranked, mapping_index)
            retrieval_runs.append(item)
        retrieval_latency_ms = (
            sum(int(run.get("latency_ms") or 0) for run in retrieval_runs) if retrieval_runs else 0
        )
        generation_latency_ms = (
            round(sum(float(getattr(entry, "latency_ms", 0) or 0) for entry in new_audit))
            if new_audit
            else (0 if llm_calls == 0 else None)
        )
        base.update(
            {
                "status": status,
                "execution_status": status,
                "product_status": (
                    "succeeded"
                    if outcome["message_status"] == "completed"
                    else ("degraded" if outcome["message_status"] == "degraded" else "failed")
                ),
                "retrieval_scope": self._retrieval_scope(
                    scope=scope,
                    cfg=cfg,
                    retrieved_versions=list(state.get("retrieved_version_ids") or []),
                ),
                "retrieved_version_ids": list(state.get("retrieved_version_ids") or []),
                "retrieval_runs": retrieval_runs,
                "ranked_chunk_ids": None,
                "ranked_doc_ids": None,
                "answer": outcome["answer"],
                "citations": self._agent_citations(session, state, services),
                "tool_calls": tool_calls,
                "tool_call_count": int(state.get("tool_call_count", budget.tool.used) or 0),
                "retry_count": int(state.get("retry_count", budget.retry.used) or 0),
                "llm_calls": llm_calls,
                "http_calls": http_calls,
                "refused": refused,
                "refusal_reason": refusal_reason,
                "degraded_reason": outcome.get("degraded_reason"),
                "error": outcome.get("error_message") if status == "failed" else None,
                "error_code": outcome.get("error_code"),
                "error_type": None if status == "ok" else "AgentExecutionError",
                "truncated": bool(
                    state.get("planner_output_truncated")
                    or state.get("planner_truncated_tool_calls")
                    or outcome.get("error_code") == "MODEL_OUTPUT_TRUNCATED"
                    or any(
                        entry.get("finish_reason") == "length"
                        for entry in new_audit
                        if isinstance(entry, dict)
                    )
                    or any(getattr(entry, "finish_reason", "") == "length" for entry in new_audit)
                ),
                "actual_model": state.get("actual_model"),
                "prompt_template_id": FINAL_ANSWER_PROMPT_TEMPLATE_ID,
                "planner_prompt_template_id": AGENT_PLANNER_PROMPT_TEMPLATE_ID,
                "latency_ms": elapsed_ms,
                "retrieval_latency_ms": retrieval_latency_ms,
                "generation_latency_ms": generation_latency_ms,
                "evidence_count": len(services.sources),
                "evidence_context_chars": len(render_evidence_snapshot(services.sources)),
                "token_usage": usage,
                "cost": _cost_from_tokens(
                    llm_calls=llm_calls,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                ),
                "trace": trace_from_state,
            }
        )
        return base

    # ---------------------------- execute ----------------------------
    def execute(self, *, query: dict, group_id: str, plan: dict, context: dict) -> dict:
        """Execute one query. ``context`` is deliberately never inspected."""
        del context
        started = time.perf_counter()
        query = query if isinstance(query, dict) else {}
        plan = plan if isinstance(plan, dict) else {}
        query_id = query.get("id") if isinstance(query.get("id"), str) else None
        experiment_id: str | None = None
        with contextlib.suppress(ValueError):
            experiment_id = _canonical_experiment(group_id)
        base = self._base_result(
            query_id=query_id,
            plan=plan,
            group_id=group_id,
            experiment_id=experiment_id,
            started=started,
        )
        if self.session_factory is None:
            return self._failure(
                base,
                started,
                message="未配置隔离 runtime Session 工厂",
                error_code="ADAPTER_NOT_CONFIGURED",
            )
        if group_id not in SUPPORTED_GROUPS:
            return self._failure(
                base, started, message="该 P0 组不在本轮真实适配范围", error_code="not_supported"
            )
        if not isinstance(query_id, str) or not query_id:
            return self._failure(
                base, started, message="实验 query 缺少 id", error_code="INVALID_EXECUTION_INPUT"
            )
        question = query.get("query")
        if not isinstance(question, str) or not question.strip():
            return self._failure(
                base,
                started,
                message="实验 query 缺少可执行问题",
                error_code="INVALID_EXECUTION_INPUT",
            )
        try:
            cfg = self._validate_plan(plan, group_id)
            export, identity, mapping_index = self._load_runtime(plan)
            scope = self._query_scope(query, export, mapping_index)
            base["requested_scope"] = scope.echo()
            base["scope"] = scope.echo()
            if self.store is None:
                return self._failure(
                    base,
                    started,
                    message="未配置隔离 runtime 的 ChromaVectorStore",
                    error_code="ADAPTER_NOT_CONFIGURED",
                )
            if self.provider is None:
                self.provider = get_embedding_provider()
            with self.session_factory() as session:
                if group_id in EXP1_GROUPS:
                    return self._execute_exp1(
                        session,
                        question=question.strip(),
                        scope=scope,
                        cfg=cfg,
                        base=base,
                        identity=identity,
                        mapping_index=mapping_index,
                    )
                if group_id in EXP2_GROUPS:
                    if group_id == "fixed_rag":
                        return self._execute_fixed(
                            session,
                            question=question.strip(),
                            scope=scope,
                            cfg=cfg,
                            base=base,
                            identity=identity,
                            mapping_index=mapping_index,
                        )
                    return self._execute_agent(
                        session,
                        question=question.strip(),
                        scope=scope,
                        cfg=cfg,
                        base=base,
                        identity=identity,
                        mapping_index=mapping_index,
                    )
                return self._execute_exp3(
                    session,
                    question=question.strip(),
                    scope=scope,
                    cfg=cfg,
                    base=base,
                    identity=identity,
                    mapping_index=mapping_index,
                    trace_variant=group_id == "cross_semester_trace",
                )
        except RetrievalError as exc:
            return self._failure(
                base,
                started,
                message=exc.message,
                error_code=exc.code,
                error_type=type(exc).__name__,
            )
        except AppError as exc:
            return self._failure(
                base,
                started,
                message=exc.message,
                error_code=exc.code,
                error_type=type(exc).__name__,
            )
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return self._failure(
                base,
                started,
                message=str(exc)[:500],
                error_code="ADAPTER_INPUT_ERROR",
                error_type=type(exc).__name__,
            )
        except Exception as exc:  # fail closed; never return a raw traceback
            return self._failure(
                base,
                started,
                message="实验适配器执行失败，未生成可信结果。",
                error_code="ADAPTER_EXECUTION_ERROR",
                error_type=type(exc).__name__,
            )


__all__ = [
    "ADAPTER_ID",
    "ADAPTER_SCHEMA_VERSION",
    "EXP1",
    "EXP1_GROUPS",
    "EXP2",
    "EXP2_GROUPS",
    "EXP3",
    "EXP3_GROUPS",
    "SUPPORTED_GROUPS",
    "LeaderStage08Adapter",
]
