"""阶段八正式实验批量执行器（成员B）。

本模块只负责：计划校验、统一适配器调用、逐题原始记录、断点恢复、汇总导出。
真实检索/LLM 后端由队长 A 提供，本模块**不猜测其接口**；A 交付前只启用
``OfflineTestAdapter``，其所有记录都带 ``SYNTHETIC_TEST_ONLY`` 标记。

真实执行默认关闭：必须显式 ``mode=real``、``allow_paid=true``、设置
``XUEMAI_ALLOW_PAID_VERIFICATION=1`` 与 ``XUEMAI_ALLOW_FORMAL_EXPERIMENT=1``，
并提供已通过来源绑定守卫的运行时导出与已注册的真实适配器。
"""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import os
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .dataset import load_dataset
from .experiments import EXPERIMENT_PROTOCOLS
from .leader_adapter import RealAdapterUnavailableError, build_leader_adapter
from .metrics import evaluate_retrieval
from .run_guard import (
    IntentJournalError,
    QueryIntentJournal,
    RunDirectoryLock,
    RunDirectoryLockError,
    journal_summary,
)
from .runner import git_info
from .source_binding import verify_source_binding

PLAN_SCHEMA_VERSION = "stage08-formal-run-plan-v1"
RESULT_SCHEMA_VERSION = "stage08-formal-result-v1"
SUMMARY_SCHEMA_VERSION = "stage08-formal-run-summary-v1"
MANIFEST_SCHEMA_VERSION = "stage08-formal-run-manifest-v1"
SYNTHETIC_MARKER = "SYNTHETIC_TEST_ONLY"
FORMAL_RESULTS_RELATIVE = Path("evaluation") / "results"

EXPERIMENT_ALIASES = {
    "exp1": "exp1_vector_hybrid",
    "exp2": "exp2_rag_vs_agent_rag",
    "exp3": "exp3_retrieval_vs_cross_semester_trace",
    "exp4": "exp4_fixed_vs_parent_child_chunking",
}
GROUP_ALIASES = {
    "fixed_chunk": "fixed_chunk_baseline",
    "parent_child": "parent_child_production",
}
ALLOWED_SPLITS = ("tune", "test", "all")
STATUSES = ("ok", "failed", "not_executed", "unknown")
PRODUCT_STATUSES = ("succeeded", "degraded", "failed", "not_applicable", "unknown")
REAL_ADAPTER_ID = "leader-stage08-real-v1"
SHARED_FINAL_PROMPT_ID = "stage08-shared-final-answer-v1"
AGENT_PLANNER_PROMPT_ID = "stage08-agent-planner-v1"

_RAW_FIELDS = (
    "schema_version",
    "run_id",
    "query_id",
    "experiment_id",
    "group_id",
    "variant",
    "split",
    "status",
    "execution_status",
    "product_status",
    "degraded_reason",
    "error_code",
    "error_type",
    "adapter_result_schema_version",
    "requested_scope",
    "requested_filters",
    "scope",
    "retrieved_version_ids",
    "retrieval_scope",
    "retrieval_runs",
    "retrieval_timing",
    "ranked_chunk_ids",
    "ranked_doc_ids",
    "answer",
    "citations",
    "tool_calls",
    "tool_call_count",
    "retry_count",
    "http_calls",
    "evidence_count",
    "evidence_context_chars",
    "refused",
    "refusal_reason",
    "error",
    "truncated",
    "latency_ms",
    "retrieval_latency_ms",
    "generation_latency_ms",
    "llm_calls",
    "token_usage",
    "cost",
    "actual_model",
    "params",
    "prompt_template_id",
    "planner_prompt_template_id",
    "runtime_binding",
    "trace",
    "timeline",
    "earliest_observable_semester",
    "trace_status",
    "extra_evidence",
    "extra_evidence_chunk_ids",
    "extra_evidence_version_ids",
    "generated_at",
    "synthetic_test_only",
    "provenance",
    "adapter_id",
)


class FormalPlanError(ValueError):
    """计划校验失败。"""


class Adapter(Protocol):
    """统一适配器协议。A 的真实后端适配器必须实现该协议。"""

    adapter_id: str
    synthetic_test_only: bool

    def execute(
        self,
        *,
        query: dict[str, Any],
        group_id: str,
        plan: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]: ...


def _json_load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve(repo_root: Path, value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (repo_root / path)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def canonical_experiment_id(value: str) -> str:
    return EXPERIMENT_ALIASES.get(value, value)


def allowed_groups(experiment_id: str) -> tuple[str, ...]:
    protocol = EXPERIMENT_PROTOCOLS.get(experiment_id)
    if protocol is None:
        return ()
    return tuple(str(system) for system in protocol["systems"])


def _canonical_group(group: str) -> str:
    return GROUP_ALIASES.get(group, group)


def _query_rows(rows: list[dict[str, Any]], split: str, experiment_id: str) -> list[dict[str, Any]]:
    if split == "all":
        selected = list(rows)
    else:
        selected = [row for row in rows if str(row.get("split")) == split]
    if experiment_id == "exp3_retrieval_vs_cross_semester_trace":
        # 实验协议：跨学期追溯只在该类型子集上提问，不能把普通/无答案题混入。
        selected = [row for row in selected if str(row.get("type")) == "cross_semester"]
    return selected


def _add(blockers: list[str], condition: bool, message: str) -> None:
    if condition:
        blockers.append(message)


def _protected_output(
    repo_root: Path,
    resolved: Path,
    dataset_dir: Path | None,
    *,
    synthetic: bool,
) -> str | None:
    forbidden = [repo_root / "evaluation" / "datasets"]
    if synthetic:
        # 合成夹具结果绝不可写入正式结果目录；真实运行可写入该目录。
        forbidden.append(repo_root / FORMAL_RESULTS_RELATIVE)
    if dataset_dir is not None:
        forbidden.append(dataset_dir)
    for target in forbidden:
        try:
            if resolved.resolve().is_relative_to(target.resolve()):
                return f"输出目录不得位于受保护目录: {target}"
        except OSError:
            continue
    return None


def _runtime_counts(meta: dict[str, Any]) -> str:
    return str(meta.get("version") or meta.get("dataset_version") or "")


def _load_fixture_records(path: str | Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    source = Path(path)
    text = source.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if not stripped:
        return {}
    if stripped.startswith("{"):
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError("离线夹具记录必须是对象映射")
        return {str(k): dict(v) for k, v in value.items() if isinstance(v, dict)}
    value = json.loads(text) if stripped.startswith("[") else None
    rows = (
        value
        if isinstance(value, list)
        else [json.loads(line) for line in text.splitlines() if line.strip()]
    )
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("离线夹具记录行必须是对象")
        key = f"{row.get('group_id')}:{row.get('query_id')}"
        result[key] = row
    return result


class OfflineTestAdapter:
    """离线测试适配器：不访问网络、不调用任何模型或付费 API。

    输出是确定性的合成夹具结果，每条记录都带 SYNTHETIC_TEST_ONLY 标记。
    绝不能用于正式实验结果或论文中的性能结论。
    """

    adapter_id = "offline_test_synthetic"
    synthetic_test_only = True

    def __init__(
        self,
        *,
        fixture_records: dict[str, dict[str, Any]] | None = None,
        latency_ms: float = 12.5,
        seed: int = 42,
    ) -> None:
        self.fixture_records = fixture_records or {}
        self.latency_ms = latency_ms
        self.seed = seed

    def execute(
        self,
        *,
        query: dict[str, Any],
        group_id: str,
        plan: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        key = f"{group_id}:{query['id']}"
        if key in self.fixture_records:
            result = dict(self.fixture_records[key])
            result.setdefault("synthetic_test_only", True)
            result["provenance"] = SYNTHETIC_MARKER
            return result
        qrels = context["qrels_by_query"].get(str(query["id"]), [])
        chunk_ids = [str(row["chunk_id"]) for row in qrels if row.get("chunk_id")]
        doc_ids = [str(row["doc_id"]) for row in qrels if row.get("doc_id")]
        unique_chunks = list(dict.fromkeys(chunk_ids))
        unique_docs = list(dict.fromkeys(doc_ids))
        is_no_answer = str(query.get("type")) == "no_answer"
        is_exp1 = plan["experiment_id"] == "exp1_vector_hybrid"
        answer = None
        if plan["experiment_id"] in {
            "exp2_rag_vs_agent_rag",
            "exp3_retrieval_vs_cross_semester_trace",
        }:
            answer = (
                f"[{SYNTHETIC_MARKER}] 合成夹具回答，不代表任何真实模型输出。"
                if not is_no_answer
                else f"[{SYNTHETIC_MARKER}] 合成夹具拒答（无答案预期）。"
            )
        return {
            "status": "ok",
            "retrieval_scope": {
                "mode": "offline_synthetic",
                "history_scope": query.get("history_scope"),
                "split": query.get("split"),
                "synthetic_test_only": True,
            },
            "ranked_chunk_ids": [] if is_no_answer else unique_chunks,
            "ranked_doc_ids": [] if is_no_answer else unique_docs,
            "answer": answer,
            "citations": [] if is_no_answer else unique_chunks[:1],
            "tool_calls": [],
            "refused": bool(is_no_answer),
            "refusal_reason": "synthetic_no_answer" if is_no_answer else None,
            "error": None,
            "truncated": False,
            "latency_ms": self.latency_ms,
            "llm_calls": 0 if is_exp1 else 1,
            "token_usage": {
                "prompt_tokens": None,
                "completion_tokens": None,
                "total_tokens": None,
                "source": "unavailable",
            },
            "cost": {"amount": None, "currency": None, "source": "unavailable"},
            "actual_model": None if is_exp1 else plan["models"].get("llm"),
            "params": dict(plan["retrieval_params"]),
            "prompt_template_id": None if is_exp1 else plan.get("prompt_template_id"),
        }


def _normalize_plan(
    plan: dict[str, Any],
    repo_root: Path,
) -> tuple[dict[str, Any], list[str], list[str], list[dict[str, Any]]]:
    blockers: list[str] = []
    warnings: list[str] = []
    normalized: dict[str, Any] = {}
    if not isinstance(plan, dict):
        return normalized, ["计划必须是 JSON 对象"], warnings, []
    exp_raw = str(plan.get("experiment_id") or "")
    experiment_id = canonical_experiment_id(exp_raw)
    normalized["experiment_id"] = experiment_id
    _add(blockers, bool(exp_raw) is False, "缺少 experiment_id")
    if exp_raw and experiment_id not in EXPERIMENT_PROTOCOLS:
        blockers.append(f"未知 experiment_id: {exp_raw!r}")
    protocol = EXPERIMENT_PROTOCOLS.get(experiment_id) or {}
    if protocol.get("priority") == "P1":
        blockers.append("实验四为 P1，本轮只准备适配方案，不执行其批量运行")
    groups_raw = plan.get("groups")
    groups: list[str] = []
    if isinstance(groups_raw, list) and groups_raw:
        for value in groups_raw:
            groups.append(_canonical_group(str(value)))
        if len(set(groups)) != len(groups):
            blockers.append("groups 含重复组")
        allowed = set(allowed_groups(experiment_id))
        unknown = [g for g in groups if g not in allowed]
        if unknown:
            blockers.append(f"groups 不在该实验协议对照组中: {unknown}; allowed={sorted(allowed)}")
    else:
        blockers.append("缺少非空 groups 列表")
    normalized["groups"] = groups

    dataset_version = str(plan.get("dataset_version") or "")
    normalized["dataset_version"] = dataset_version
    _add(blockers, dataset_version != "v6-frozen", "dataset_version 必须为 v6-frozen")
    split = str(plan.get("split") or "")
    normalized["split"] = split
    if split not in ALLOWED_SPLITS:
        blockers.append(f"split 必须是 {ALLOWED_SPLITS} 之一，当前 {split!r}")

    requested_selected_query_ids = plan.get("selected_query_ids")
    if requested_selected_query_ids is not None:
        if not isinstance(requested_selected_query_ids, list) or not requested_selected_query_ids:
            blockers.append("selected_query_ids 必须是非空字符串数组或 null")
        elif any(
            not isinstance(item, str) or not item or item != item.strip()
            for item in requested_selected_query_ids
        ):
            blockers.append("selected_query_ids 的每一项必须是非空白字符串")
        elif len(set(requested_selected_query_ids)) != len(requested_selected_query_ids):
            blockers.append("selected_query_ids 不允许重复题号")

    dataset_dir = _resolve(
        repo_root, str(plan.get("dataset_dir") or "evaluation/datasets/v6-frozen")
    )
    normalized["dataset_dir"] = str(dataset_dir)
    runtime_input_dir = _resolve(repo_root, str(plan.get("runtime_input_dir") or ""))
    normalized["runtime_input_dir"] = str(runtime_input_dir)
    if not plan.get("runtime_input_dir"):
        blockers.append("缺少 runtime_input_dir（真实 runtime 派生评价输入）")
    runtime_export = plan.get("runtime_export")
    normalized["runtime_export"] = (
        str(_resolve(repo_root, str(runtime_export))) if runtime_export else None
    )
    mapping_path = plan.get("mapping_path")
    normalized["mapping_path"] = (
        str(_resolve(repo_root, str(mapping_path))) if mapping_path else None
    )

    mode = str(plan.get("mode") or "offline_test")
    normalized["mode"] = mode
    if mode not in {"real", "offline_test"}:
        blockers.append(f"mode 必须是 real 或 offline_test，当前 {mode!r}")
    allow_paid = plan.get("allow_paid", False)
    if not isinstance(allow_paid, bool):
        blockers.append("allow_paid 必须是布尔值")
        allow_paid = False
    normalized["allow_paid"] = allow_paid
    if mode == "offline_test" and allow_paid:
        blockers.append("offline_test 模式不得允许付费调用")
    if mode == "real" and not allow_paid:
        blockers.append("real 模式必须显式 allow_paid=true（默认禁止真实付费调用）")
    adapter_id = str(
        plan.get("adapter") or ("offline_test_synthetic" if mode == "offline_test" else "")
    )
    normalized["adapter"] = adapter_id
    if mode == "offline_test" and adapter_id != "offline_test_synthetic":
        blockers.append("offline_test 模式只允许 adapter=offline_test_synthetic")
    if mode == "real" and not adapter_id:
        blockers.append("real 模式必须指定经队长 A 交付的真实适配器")
    if mode == "real" and adapter_id and adapter_id != REAL_ADAPTER_ID:
        blockers.append(
            f"real 模式只允许 A 契约适配器 adapter={REAL_ADAPTER_ID!r}，当前 {adapter_id!r}"
        )

    models = plan.get("models")
    if not isinstance(models, dict) or not models:
        blockers.append("缺少非空 models 对象")
        models = {}
    normalized["models"] = models
    if experiment_id == "exp1_vector_hybrid" and not models.get("embedding"):
        blockers.append("实验一 plan.models 必须指定 embedding 模型")
    if experiment_id in {
        "exp2_rag_vs_agent_rag",
        "exp3_retrieval_vs_cross_semester_trace",
    } and not models.get("llm"):
        blockers.append("实验二/三 plan.models 必须指定 llm 模型")
    if (
        mode == "real"
        and experiment_id in {"exp2_rag_vs_agent_rag", "exp3_retrieval_vs_cross_semester_trace"}
        and models.get("llm") != "deepseek-flash"
    ):
        blockers.append("真实实验二/三 plan.models.llm 必须锁定为 deepseek-flash")
    retrieval_params = plan.get("retrieval_params")
    if not isinstance(retrieval_params, dict) or not retrieval_params:
        blockers.append("缺少非空 retrieval_params 对象")
        retrieval_params = {}
    else:
        retrieval_params = dict(retrieval_params)
    top_k = retrieval_params.get("top_k")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0:
        blockers.append("retrieval_params.top_k 必须是正整数")
    if mode == "real":
        if top_k != 10:
            blockers.append("真实实验协议锁定 retrieval_params.top_k=10，不可调参")
        if "rrf_k" not in retrieval_params:
            retrieval_params["rrf_k"] = 60
        if "candidate_k" not in retrieval_params:
            retrieval_params["candidate_k"] = 20
        if retrieval_params.get("rrf_k") != 60:
            blockers.append("真实实验协议锁定 retrieval_params.rrf_k=60")
        if retrieval_params.get("candidate_k") != 20:
            blockers.append("真实实验协议锁定 retrieval_params.candidate_k=20")
    normalized["retrieval_params"] = retrieval_params
    generation_params = plan.get("generation_params") or {}
    if not isinstance(generation_params, dict):
        blockers.append("generation_params 必须是对象")
        generation_params = {}
    else:
        generation_params = dict(generation_params)
    if mode == "real" and experiment_id in {
        "exp2_rag_vs_agent_rag",
        "exp3_retrieval_vs_cross_semester_trace",
    }:
        if generation_params.get("temperature") != 0.0:
            blockers.append("真实实验二/三锁定 generation_params.temperature=0.0")
        max_token_values = [
            generation_params.get(key)
            for key in ("max_tokens", "final_max_tokens")
            if key in generation_params
        ]
        if not max_token_values or any(value != 1500 for value in max_token_values):
            blockers.append("真实实验二/三锁定最终生成 max_tokens/final_max_tokens=1500")
        thinking = generation_params.get("thinking")
        thinking_enabled = generation_params.get("thinking_enabled")
        if thinking not in (None, False) or thinking_enabled not in (None, False):
            blockers.append("真实实验二/三锁定 thinking=false / thinking_enabled=false")
        if thinking is None and thinking_enabled is None:
            blockers.append("真实实验二/三必须显式声明 thinking/thinking_enabled=false")
        if "evidence_context_chars" in generation_params and (
            generation_params.get("evidence_context_chars") != 8000
        ):
            blockers.append("真实实验二/三锁定 evidence_context_chars=8000")
        else:
            generation_params["evidence_context_chars"] = 8000
    normalized["generation_params"] = generation_params
    seed = plan.get("seed")
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
        blockers.append("seed 必须是整数或 null")
    normalized["seed"] = seed
    run_id = str(plan.get("run_id") or "")
    normalized["run_id"] = run_id
    _add(blockers, not run_id, "缺少 run_id")
    output_raw = plan.get("output_dir")
    if not output_raw:
        blockers.append("缺少 output_dir")
        normalized["output_dir"] = ""
    else:
        output_dir = _resolve(repo_root, str(output_raw))
        normalized["output_dir"] = str(output_dir)
        protected = _protected_output(
            repo_root, output_dir, dataset_dir, synthetic=mode == "offline_test"
        )
        if protected:
            blockers.append(protected)
    prompt_template_id = plan.get("prompt_template_id")
    normalized["prompt_template_id"] = prompt_template_id
    if mode == "real" and experiment_id in {
        "exp2_rag_vs_agent_rag",
        "exp3_retrieval_vs_cross_semester_trace",
    }:
        if prompt_template_id != SHARED_FINAL_PROMPT_ID:
            blockers.append(f"真实实验二/三必须锁定 prompt_template_id={SHARED_FINAL_PROMPT_ID!r}")
        planner_template_id = plan.get("planner_prompt_template_id")
        if experiment_id == "exp2_rag_vs_agent_rag":
            if planner_template_id not in (None, AGENT_PLANNER_PROMPT_ID):
                blockers.append(
                    f"agent_rag planner_prompt_template_id 必须为 {AGENT_PLANNER_PROMPT_ID!r}"
                )
            planner_template_id = planner_template_id or AGENT_PLANNER_PROMPT_ID
        normalized["planner_prompt_template_id"] = planner_template_id
    normalized["budget"] = None
    if mode == "real":
        budget = plan.get("budget")
        budget_blockers: list[str] = []
        if not isinstance(budget, dict):
            budget_blockers.append("real 模式必须提供独立 budget 授权对象")
            budget = {}
        normalized_budget: dict[str, Any] = {}
        for key in ("authorization_id", "batch_id", "state_file"):
            value = budget.get(key)
            if not isinstance(value, str) or not value.strip():
                budget_blockers.append(f"budget.{key} 必须是非空字符串")
            else:
                normalized_budget[key] = value.strip()
        if "state_file" in normalized_budget:
            state_file = _resolve(repo_root, normalized_budget["state_file"])
            normalized_budget["state_file"] = str(state_file)
            try:
                if state_file.resolve().is_relative_to(dataset_dir.resolve()):
                    budget_blockers.append("budget.state_file 不得位于冻结数据集目录")
            except OSError:
                pass
        for key, minimum in (
            ("max_calls", 0),
            ("max_http_calls", 0),
            ("max_input_tokens_per_call", 1),
        ):
            value = budget.get(key, 20000 if key == "max_input_tokens_per_call" else None)
            if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
                budget_blockers.append(f"budget.{key} 必须是 >= {minimum} 的整数")
            else:
                normalized_budget[key] = value
        max_cost = budget.get("max_cost_cny")
        if not isinstance(max_cost, (int, float)) or isinstance(max_cost, bool) or max_cost < 0:
            budget_blockers.append("budget.max_cost_cny 必须是 >= 0 的数字（批准上限）")
        else:
            normalized_budget["max_cost_cny"] = float(max_cost)
        normalized_budget["state_file"] = normalized_budget.get("state_file")
        normalized["budget"] = normalized_budget
        blockers.extend(budget_blockers)
    normalized["resume"] = bool(plan.get("resume", True))
    normalized["notes"] = plan.get("notes")
    normalized["created_at"] = datetime.now(UTC).isoformat()

    fixture_path = plan.get("offline_fixture_path")
    normalized["offline_fixture_path"] = (
        str(_resolve(repo_root, str(fixture_path))) if fixture_path else None
    )
    if (
        mode == "offline_test"
        and fixture_path
        and not Path(normalized["offline_fixture_path"]).is_file()
    ):
        blockers.append(f"离线夹具文件不存在: {normalized['offline_fixture_path']}")

    if blockers:
        return normalized, blockers, warnings, []

    # ---- dataset and derived runtime input checks ----
    try:
        source_queries, _source_qrels, source_meta = load_dataset(dataset_dir)
        runtime_queries, runtime_qrels, runtime_meta = load_dataset(runtime_input_dir)
    except Exception as exc:
        blockers.append(f"读取数据集/派生输入失败: {type(exc).__name__}: {exc}")
        return normalized, blockers, warnings, []
    if _runtime_counts(source_meta) != dataset_version or source_meta.get("frozen") is not True:
        blockers.append("source dataset 版本或 frozen 状态不符合计划")
    if _runtime_counts(runtime_meta) != dataset_version or runtime_meta.get("frozen") is not True:
        blockers.append("runtime 派生评价输入版本或 frozen 状态不符合计划")
    if {str(q.get("id")) for q in source_queries} != {str(q.get("id")) for q in runtime_queries}:
        blockers.append("派生 runtime 问题 ID 集与 v6-frozen 不一致")
    if [str(q.get("query")) for q in runtime_queries] != [
        str(q.get("query")) for q in source_queries
    ]:
        blockers.append("派生 runtime 题干与 v6-frozen 不一致")
    split_selected = _query_rows(runtime_queries, split, experiment_id)
    if requested_selected_query_ids is None:
        selected = split_selected
    else:
        requested_selected_set = set(requested_selected_query_ids)
        split_scope_rows = [
            q for q in runtime_queries if split == "all" or str(q.get("split")) == split
        ]
        split_scope_ids = {str(q.get("id")) for q in split_scope_rows}
        all_ids = {str(q.get("id")) for q in runtime_queries}
        unknown_selected = sorted(requested_selected_set - all_ids)
        out_of_split_selected = sorted(requested_selected_set - split_scope_ids)
        if unknown_selected:
            blockers.append(f"selected_query_ids 含未知题号: {unknown_selected}")
        if out_of_split_selected:
            blockers.append(
                f"selected_query_ids 含不在当前 split/实验适用范围的题号: {out_of_split_selected}"
            )
        # Dataset order is canonical. Input order has no execution semantics and is
        # normalized away so reordering the same subset can't produce a new identity.
        selected = (
            [q for q in split_selected if str(q.get("id")) in requested_selected_set]
            if not unknown_selected and not out_of_split_selected
            else []
        )
        normalized["selected_query_ids"] = [str(q.get("id")) for q in selected]
    if not selected:
        blockers.append(f"split={split!r} 没有可选问题")
    if (
        requested_selected_query_ids is None
        and split in {"tune", "test", "all"}
        and runtime_queries
    ):
        counts = Counter(str(q.get("split")) for q in runtime_queries)
        if dataset_dir.resolve() == (repo_root / "evaluation" / "datasets" / "v6-frozen").resolve():
            if experiment_id == "exp3_retrieval_vs_cross_semester_trace":
                expected_exp3 = {"tune": 10, "test": 2, "all": 12}[split]
                if len(selected) != expected_exp3:
                    blockers.append(
                        "v6-frozen 实验三 cross_semester 子集 "
                        f"split={split} 应有 {expected_exp3} 题，实际 {len(selected)}"
                    )
            else:
                expected = {"tune": 32, "test": 8, "all": 40}[split]
                if len(selected) != expected:
                    blockers.append(
                        f"v6-frozen split={split} 应有 {expected} 题，实际 {len(selected)}"
                    )
            if split == "all" and counts != Counter({"tune": 32, "test": 8}):
                blockers.append(f"v6-frozen split 分布异常: {dict(counts)}")
    history_ids = [
        str(q.get("id"))
        for q in runtime_queries
        if (q.get("history_scope") or {}).get("include_history") is True
    ]
    if sorted(history_ids) != ["q014", "q028"]:
        blockers.append(f"runtime 派生问题历史范围仅允许 q014/q028，实际 {history_ids}")
    selected_ids = {str(q.get("id")) for q in selected}
    selected_qrels = [row for row in runtime_qrels if str(row.get("query_id")) in selected_ids]
    bad_qrels = [
        str(row.get("query_id"))
        for row in selected_qrels
        if not row.get("chunk_id") or not row.get("version_id")
    ]
    if bad_qrels:
        blockers.append(f"runtime 派生 qrels 缺 chunk_id/version_id: {sorted(set(bad_qrels))[:5]}")
    normalized["selected_query_count"] = len(selected)
    normalized["selected_qrel_count"] = len(selected_qrels)
    normalized["plan_fingerprint"] = _sha256_json(
        {k: v for k, v in normalized.items() if k != "created_at"}
    )
    return normalized, blockers, warnings, selected


def check_formal_plan(
    plan: dict[str, Any], *, repo_root: str | Path | None = None
) -> dict[str, Any]:
    """只读检查计划，不调用任何适配器或模型。"""
    root = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parents[2]
    normalized, blockers, warnings, selected = _normalize_plan(plan, root)
    return {
        "schema_version": "stage08-formal-plan-check-v1",
        "ok": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "plan": normalized,
        "selected_query_ids": [str(q["id"]) for q in selected],
        "selected_query_count": len(selected),
        "expected_record_count": len(normalized.get("groups") or []) * len(selected),
        "note": "dry-run/plan check：未调用适配器、模型或付费 API。",
    }


def _parse_jsonl_records(path: Path) -> tuple[list[dict[str, Any]], int]:
    """Read records, tolerate only a truncated final line (interrupted append)."""
    if not path.exists():
        return [], 0
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    records: list[dict[str, Any]] = []
    truncated = 0
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            if index == len(lines) - 1 and not text.endswith("\n"):
                truncated = 1
                # Truncate only the incomplete final line before future appends.
                path.write_text("".join(lines[:index]), encoding="utf-8")
                continue
            raise ValueError(f"raw_results JSONL 第 {index + 1} 行损坏: {path}") from None
        if not isinstance(value, dict):
            raise TypeError(f"raw_results JSONL 第 {index + 1} 行必须是对象: {path}")
        records.append(value)
    # Deduplicate by (group_id, query_id) for safe resume; keep first occurrence.
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        key = (str(record.get("group_id")), str(record.get("query_id")))
        unique.setdefault(key, record)
    return list(unique.values()), truncated


def _normalize_result(
    raw: dict[str, Any],
    *,
    plan: dict[str, Any],
    query: dict[str, Any],
    group_id: str,
    synthetic: bool,
    adapter_id: str,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise TypeError("适配器返回结果必须是对象")
    if not synthetic:
        # 真实运行不接受适配器返回的合成标记/未知来源，禁止在规范化时被洗白。
        marker = raw.get("synthetic_test_only")
        if marker is not None and marker is not False:
            raise ValueError(f"real 模式拒绝适配器返回 synthetic_test_only={marker!r} 的结果")
        provenance = raw.get("provenance")
        if provenance == SYNTHETIC_MARKER:
            raise ValueError("real 模式拒绝适配器返回 SYNTHETIC_TEST_ONLY provenance")
        if provenance not in (None, "real_runtime"):
            raise ValueError(f"real 模式适配器 provenance 非法: {provenance!r}")
    record: dict[str, Any] = dict.fromkeys(_RAW_FIELDS)
    record.update(
        {
            "schema_version": RESULT_SCHEMA_VERSION,
            "run_id": plan["run_id"],
            "query_id": str(query["id"]),
            "experiment_id": plan["experiment_id"],
            "group_id": group_id,
            "variant": group_id,
            "split": str(query.get("split")),
            "params": dict(plan["retrieval_params"]),
            "actual_model": None,
        }
    )
    raw_schema = raw.get("schema_version")
    if isinstance(raw_schema, str) and raw_schema != RESULT_SCHEMA_VERSION:
        record["adapter_result_schema_version"] = raw_schema
    for key in _RAW_FIELDS:
        if key in {"schema_version", "status", "execution_status"}:
            continue
        if key in raw and raw[key] is not None:
            record[key] = raw[key]
    status = raw.get("execution_status")
    if status is None:
        status = raw.get("status")
    if status not in STATUSES:
        raise ValueError(f"结果 execution_status/status 必须是 {STATUSES} 之一，当前 {status!r}")
    record["status"] = status
    record["execution_status"] = status
    product_status = raw.get("product_status")
    if product_status is None:
        if status == "ok":
            # A 的真实结果若漏报 product_status，不能默认视为产品成功。
            product_status = "succeeded" if synthetic else "unknown"
        else:
            product_status = {
                "failed": "failed",
                "not_executed": None,
                "unknown": "unknown",
            }[status]
    if product_status is not None and product_status not in PRODUCT_STATUSES:
        raise ValueError(
            f"产品回答执行状态 product_status 非法: {product_status!r}; "
            f"允许 {PRODUCT_STATUSES} 或 null"
        )
    record["product_status"] = product_status
    for list_field in (
        "ranked_chunk_ids",
        "ranked_doc_ids",
        "citations",
        "tool_calls",
        "retrieval_runs",
        "retrieved_version_ids",
    ):
        if record.get(list_field) is not None and not isinstance(record[list_field], list):
            raise TypeError(f"{list_field} 必须是数组或 null")
    for numeric_field in (
        "latency_ms",
        "retrieval_latency_ms",
        "generation_latency_ms",
        "evidence_count",
        "evidence_context_chars",
    ):
        value = record.get(numeric_field)
        if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool)):
            raise TypeError(f"{numeric_field} 必须是数字或 null")
    for int_field in ("llm_calls", "http_calls", "tool_call_count", "retry_count"):
        value = record.get(int_field)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError(f"{int_field} 必须是整数或 null")
    token_usage = record.get("token_usage")
    if token_usage is None:
        record["token_usage"] = {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "source": "unavailable",
        }
    elif not isinstance(token_usage, dict):
        raise TypeError("token_usage 必须是对象或 null")
    else:
        token_usage = {
            "prompt_tokens": token_usage.get("prompt_tokens"),
            "completion_tokens": token_usage.get("completion_tokens"),
            "total_tokens": token_usage.get("total_tokens"),
            "source": token_usage.get("source") or "unavailable",
        }
        record["token_usage"] = token_usage
    cost = record.get("cost")
    if cost is None:
        record["cost"] = {"amount": None, "currency": None, "source": "unavailable"}
    elif not isinstance(cost, dict):
        raise TypeError("cost 必须是对象或 null")
    else:
        record["cost"] = {
            "amount": cost.get("amount"),
            "currency": cost.get("currency"),
            "source": cost.get("source") or "unavailable",
        }
    if (
        record.get("actual_model") is None
        and not synthetic
        and plan["experiment_id"] != "exp1_vector_hybrid"
    ):
        record["actual_model"] = None  # 必须由真实适配器提供，缺失即 unavailable
    if status == "failed" and not record.get("error"):
        record["error"] = f"adapter {adapter_id} reported failed without error detail"
    if status == "unknown" and not record.get("error"):
        record["error"] = "付费/调用结果未知，已隔离，不得自动重试"
    record["synthetic_test_only"] = bool(synthetic)
    record["provenance"] = SYNTHETIC_MARKER if synthetic else "real_runtime"
    record["adapter_id"] = adapter_id
    return record


def _append_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    separator = b""
    if path.exists() and path.stat().st_size > 0:
        with path.open("rb") as existing:
            existing.seek(-1, os.SEEK_END)
            if existing.read(1) != b"\n":
                # 合法但缺尾换行的末条记录，必须先补换行再追加，避免两对象连行。
                separator = b"\n"
    payload = (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    with path.open("ab") as handle:
        if separator:
            handle.write(separator)
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def _query_for_adapter(query: dict[str, Any], *, synthetic: bool) -> dict[str, Any]:
    """白名单防泄漏：真实 Adapter 永远收不到 qrels/答案点/拒答标签等评估字段。"""
    if synthetic:
        return query
    allowed = ("id", "query", "requires_explicit_history", "history_scope")
    return {key: query[key] for key in allowed if key in query}


def _context_for_adapter(
    qrels_by_query: dict[str, list[dict[str, Any]]], *, synthetic: bool
) -> dict[str, Any]:
    if synthetic:
        return {"qrels_by_query": qrels_by_query}
    # A 契约明确 Adapter 丢弃/不读取 context；B 对真实 Adapter 传空对象。
    return {}


def _execution_plan_for_adapter(plan: dict[str, Any]) -> dict[str, Any]:
    """传给产品的锁定配置白名单；不带数据集/输出/预算等 runner 私有信息。"""
    allowed = (
        "experiment_id",
        "groups",
        "models",
        "retrieval_params",
        "generation_params",
        "prompt_template_id",
        "planner_prompt_template_id",
        "seed",
        "split",
        "run_id",
        "runtime_export",
        "mapping_path",
    )
    return copy.deepcopy({key: plan[key] for key in allowed if key in plan})


def _max_llm_calls_for_group(experiment_id: str, group_id: str) -> int:
    """单题最多 LLM 调用（保守）：fixed_rag=1, agent_rag=3, 其余=0。"""
    if experiment_id != "exp2_rag_vs_agent_rag":
        return 0
    return {"fixed_rag": 1, "agent_rag": 3}.get(group_id, 0)


def _budget_snapshot(records: list[dict[str, Any]], plan: dict[str, Any]) -> dict[str, Any]:
    """独立于 A 预算对象的保守用量对账；未知/缺 usage 按最坏上限计。"""
    budget = plan.get("budget") or {}
    experiment_id = str(plan.get("experiment_id"))
    used_llm = 0
    used_http = 0
    unknown_usage_records = 0
    for record in records:
        status = str(record.get("status"))
        group_id = str(record.get("group_id"))
        worst_llm = _max_llm_calls_for_group(experiment_id, group_id)
        worst_http = worst_llm * 2
        llm_calls = record.get("llm_calls")
        http_calls = record.get("http_calls")
        usage_unknown = False
        if isinstance(llm_calls, int) and not isinstance(llm_calls, bool):
            used_llm += llm_calls
        elif status != "not_executed":
            used_llm += worst_llm
            usage_unknown = True
        if isinstance(http_calls, int) and not isinstance(http_calls, bool):
            used_http += http_calls
        elif status != "not_executed":
            used_http += worst_http
            usage_unknown = True
        if usage_unknown:
            unknown_usage_records += 1
    max_calls = budget.get("max_calls")
    max_http = budget.get("max_http_calls")
    return {
        "authorization_id": budget.get("authorization_id"),
        "batch_id": budget.get("batch_id"),
        "state_file": budget.get("state_file"),
        "max_calls": max_calls,
        "max_http_calls": max_http,
        "max_cost_cny": budget.get("max_cost_cny"),
        "max_input_tokens_per_call": budget.get("max_input_tokens_per_call"),
        "used_llm_calls_conservative": used_llm,
        "used_http_calls_conservative": used_http,
        "remaining_llm_calls_conservative": (int(max_calls) - used_llm)
        if isinstance(max_calls, int)
        else None,
        "remaining_http_calls_conservative": (int(max_http) - used_http)
        if isinstance(max_http, int)
        else None,
        "unknown_usage_records": unknown_usage_records,
        "note": (
            "B 侧独立预检：已知调用次数 + 未知/缺失 usage 的最坏单题上限；"
            "真正 HTTP 前原子扣除与费用预留由 A 的统一预算/成本守卫执行，估算不是账单。"
        ),
    }


def _budget_denial_message(
    records: list[dict[str, Any]], plan: dict[str, Any], group_id: str
) -> str | None:
    """返回拒绝原因；足够则返回 None。仅在 real 模式调用。"""
    snapshot = _budget_snapshot(records, plan)
    need_llm = _max_llm_calls_for_group(str(plan["experiment_id"]), group_id)
    need_http = need_llm * 2
    max_calls = snapshot["max_calls"]
    max_http = snapshot["max_http_calls"]
    if isinstance(max_calls, int) and (
        snapshot["used_llm_calls_conservative"] + need_llm > max_calls
    ):
        return (
            "LLM_CALL_BUDGET_PREFLIGHT_REFUSED: "
            f"used_conservative={snapshot['used_llm_calls_conservative']} + need={need_llm} > "
            f"authorized max_calls={max_calls}"
        )
    if isinstance(max_http, int) and (
        snapshot["used_http_calls_conservative"] + need_http > max_http
    ):
        return (
            "HTTP_CALL_BUDGET_PREFLIGHT_REFUSED: "
            f"used_conservative={snapshot['used_http_calls_conservative']} + need={need_http} > "
            f"authorized max_http_calls={max_http}"
        )
    return None


def _unknown_result_payload(message: str, *, code: str) -> dict[str, Any]:
    return {
        "status": "unknown",
        "execution_status": "unknown",
        "error_code": code,
        "error": message,
        "retrieval_scope": None,
        "ranked_chunk_ids": None,
        "ranked_doc_ids": None,
        "answer": None,
        "citations": None,
        "latency_ms": None,
        "llm_calls": None,
        "http_calls": None,
        "tool_calls": None,
        "token_usage": None,
        "cost": {"amount": None, "currency": None, "source": "unavailable"},
    }


def _usage_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    latency = [float(r["latency_ms"]) for r in records if r.get("latency_ms") is not None]
    known_llm = [int(r["llm_calls"]) for r in records if r.get("llm_calls") is not None]
    token_values = []
    token_source_counts: Counter[str] = Counter()
    for r in records:
        usage = r.get("token_usage") or {}
        total = usage.get("total_tokens")
        if total is not None:
            token_values.append(int(total))
        token_source_counts[str(usage.get("source") or "unavailable")] += 1
    cost_by_currency: dict[str, float] = {}
    cost_source_counts: Counter[str] = Counter()
    for r in records:
        cost = r.get("cost") or {}
        amount = cost.get("amount")
        currency = str(cost.get("currency") or "unknown")
        if amount is not None:
            cost_by_currency[currency] = cost_by_currency.get(currency, 0.0) + float(amount)
        cost_source_counts[str(cost.get("source") or "unavailable")] += 1
    ordered_latency = sorted(latency)
    p95 = None
    if ordered_latency:
        index = max(0, -(-95 * len(ordered_latency) // 100) - 1)
        p95 = ordered_latency[index]
    tool_total = None
    tool_known = [len(r["tool_calls"]) for r in records if isinstance(r.get("tool_calls"), list)]
    if tool_known:
        tool_total = sum(tool_known)
    http_known = [int(r["http_calls"]) for r in records if r.get("http_calls") is not None]
    retry_known = [int(r["retry_count"]) for r in records if r.get("retry_count") is not None]
    return {
        "status_counts": dict(Counter(str(r.get("status")) for r in records)),
        "execution_status_counts": dict(Counter(str(r.get("status")) for r in records)),
        "product_status_counts": dict(
            Counter(
                str(r.get("product_status"))
                if r.get("product_status") is not None
                else "unspecified"
                for r in records
            )
        ),
        "count": len(records),
        "latency_ms": {
            "known_count": len(latency),
            "unknown_count": len(records) - len(latency),
            "mean": (sum(latency) / len(latency)) if latency else None,
            "p95": p95,
        },
        "llm_calls": {
            "known_count": len(known_llm),
            "unknown_count": len(records) - len(known_llm),
            "sum": sum(known_llm) if known_llm else None,
        },
        "tool_calls": {
            "known_count": len(tool_known),
            "unknown_count": len(records) - len(tool_known),
            "sum": tool_total,
        },
        "http_calls": {
            "known_count": len(http_known),
            "unknown_count": len(records) - len(http_known),
            "sum": sum(http_known) if http_known else None,
        },
        "retry_count": {
            "known_count": len(retry_known),
            "unknown_count": len(records) - len(retry_known),
            "sum": sum(retry_known) if retry_known else None,
        },
        "tokens": {
            "known_count": len(token_values),
            "unknown_count": len(records) - len(token_values),
            "sum": sum(token_values) if token_values else None,
            "source_counts": dict(token_source_counts),
        },
        "cost": {
            "known_count": sum(
                1 for r in records if (r.get("cost") or {}).get("amount") is not None
            ),
            "unknown_count": sum(1 for r in records if (r.get("cost") or {}).get("amount") is None),
            "sum_by_currency": cost_by_currency or None,
            "source_counts": dict(cost_source_counts),
        },
    }


def _eval_record(record: dict[str, Any]) -> dict[str, Any]:
    """Map formal raw record to legacy evaluate_retrieval result shape."""
    status = record["status"]
    # evaluate_retrieval 只认识 ok/failed/not_executed；unknown 单独由
    # status_counts/quarantined 报告，零填补口径按未执行（非成功）处理。
    metric_status = "not_executed" if status == "unknown" else status
    usage = record.get("token_usage") or {}
    cost = record.get("cost") or {}
    tool_calls = record.get("tool_calls")
    eval_record: dict[str, Any] = {
        "query_id": record["query_id"],
        "status": metric_status,
        "error": record.get("error"),
        "answer": record.get("answer"),
        "citations": record.get("citations"),
        "refused": record.get("refused"),
        "latency_ms": record.get("latency_ms"),
        "llm_calls": record.get("llm_calls"),
        "tool_calls": len(tool_calls) if isinstance(tool_calls, list) else None,
        "tokens": usage.get("total_tokens"),
        "cost": cost.get("amount"),
    }
    if status == "ok":
        if record.get("ranked_chunk_ids") is not None:
            eval_record["ranked_chunk_ids"] = record["ranked_chunk_ids"]
        if record.get("ranked_doc_ids") is not None:
            eval_record["ranked_doc_ids"] = record["ranked_doc_ids"]
    return eval_record


def _docs_mapping(repo_root: Path) -> tuple[dict[str, str], dict[str, str]]:
    path = repo_root / "evaluation" / "docs_manifest.json"
    if not path.is_file():
        return {}, {}
    manifest = _json_load(path)
    doc_to_logical: dict[str, str] = {}
    logical_semester: dict[str, str] = {}
    for doc in manifest.get("documents", []):
        file_id = str(doc.get("file_id"))
        logical_id = str(doc.get("logical_doc_id"))
        doc_to_logical[file_id] = logical_id
        doc_to_logical[logical_id] = logical_id
        semester = doc.get("semester")
        if semester:
            logical_semester[file_id] = str(semester)
            logical_semester[logical_id] = str(semester)
    return doc_to_logical, logical_semester


def _group_summary(
    group_id: str,
    records: list[dict[str, Any]],
    *,
    eval_queries: list[dict[str, Any]],
    eval_qrels: list[dict[str, Any]],
    k: int,
    valid_chunk_ids: set[str] | None,
    doc_to_logical: dict[str, str],
    logical_semester: dict[str, str],
) -> dict[str, Any]:
    summary = evaluate_retrieval(
        eval_queries,
        eval_qrels,
        [_eval_record(record) for record in records],
        k=k,
        valid_chunk_ids=valid_chunk_ids,
        doc_to_logical=doc_to_logical or None,
        logical_semester=logical_semester or None,
    ).to_dict()
    # Add a zero-filled planned denominator first-class view (retained from legacy
    # evaluate_retrieval) and our own usage summary that never turns unknown into 0.
    return {
        "group_id": group_id,
        "status_counts": dict(Counter(str(r["status"]) for r in records)),
        "execution_status_counts": dict(Counter(str(r["status"]) for r in records)),
        "product_status_counts": dict(
            Counter(
                str(r.get("product_status"))
                if r.get("product_status") is not None
                else "unspecified"
                for r in records
            )
        ),
        "planned_count": len(eval_queries),
        "usage": _usage_summary(records),
        "evaluation": summary,
    }


def _summary_markdown(summary: dict[str, Any], *, synthetic: bool) -> str:
    lines: list[str] = ["# 正式实验批量运行报告（自动生成）", ""]
    if synthetic:
        lines.append("> **SYNTHETIC_TEST_ONLY**：本报告来自离线合成夹具，不得作为真实实验成绩、")
        lines.append("> 不得写入正式成绩目录，也不得用于宣称任何方案更优或性能提升。")
        lines.append("")
    lines.extend(
        [
            f"- 运行 ID：`{summary['run_id']}`",
            f"- 实验：`{summary['experiment_id']}`",
            f"- 数据集版本：`{summary['dataset_version']}`；split：`{summary['split']}`",
            f"- 覆盖题目：`{', '.join(summary.get('selected_query_ids') or [])}`；"
            f"选择模式：`{summary.get('selection_mode', 'full_split')}`；"
            f"计划记录数：{summary.get('expected_record_count')}",
            f"- TopK：{summary['k']}",
            f"- 状态：{summary['run_status']}",
            "- 说明：失败与未执行保留在原始结果和全计划分母中；排名主指标不把失败当 0，另列零填补计划口径。",
            "",
        ]
    )
    for group_id, block in summary["groups_summary"].items():
        lines.append(f"## 对照组 `{group_id}`")
        lines.append("")
        evaluation = block["evaluation"]
        overall = evaluation["overall"]
        lines.append(
            "| 计划 | 成功 | 失败 | 未执行 | 缺失 | 成功率(成功/计划) | 主排名 doc n | 主排名 chunk n |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        lines.append(
            f"| {overall['planned_count']} | {overall['successful_count']} | {overall['failed_count']} | "
            f"{overall['not_executed_count']} | {overall['missing_count']} | "
            f"{overall.get('success_rate')} | "
            f"{overall['ranking_metric_counts']['hit']['doc']} | "
            f"{overall['ranking_metric_counts']['hit']['chunk']} |"
        )
        lines.append("")
        for level in ("doc", "chunk"):
            hit = (overall.get("hit") or {}).get(level)
            recall = (overall.get("recall") or {}).get(level)
            mrr = (overall.get("mrr") or {}).get(level)
            ndcg = (overall.get("ndcg") or {}).get(level)
            precision = (overall.get("precision") or {}).get(level)
            lines.append(
                f"- {level}: Hit@{summary['k']}={hit}, Recall@{summary['k']}={recall}, "
                f"MRR@{summary['k']}={mrr}, Precision@{summary['k']}={precision}, nDCG@{summary['k']}={ndcg}"
            )
        zero = overall.get("zero_filled_ranking") or {}
        lines.append(f"- 零填补计划分母（doc/chunk）：{zero.get('denominator')}")
        usage = block["usage"]
        lines.append(
            f"- 用量（未知保持 null，不记 0）：latency mean={usage['latency_ms']['mean']} ms，"
            f"tokens sum={usage['tokens']['sum']}（known={usage['tokens']['known_count']}, "
            f"unknown={usage['tokens']['unknown_count']}），cost sum={usage['cost']['sum_by_currency']}，"
            f"cost source={usage['cost']['source_counts']}"
        )
        lines.append("")
    lines.extend(
        [
            "## 专项口径",
            "",
            "- 普通排名指标、无答案题、歧义题分开统计；失败/未执行单列。",
            "- 引用合法率只表示引用 ID 合法，不等同于语义支持或事实正确率。",
            "- 人工答案要点覆盖、时间线正确性、歧义处理路径在未审核时保持 null（见人工审核模板），不得伪造。",
            "- q015/q018 属于逻辑多证据段分类，但当前单 child 可覆盖完整答案，不夸大为复杂多跳推理能力。",
            "",
        ]
    )
    return "\n".join(lines)


def _manual_template_rows(
    *,
    queries: list[dict[str, Any]],
    records: list[dict[str, Any]],
    groups: list[str],
) -> list[dict[str, Any]]:
    """生成后续真实人工审核模板；全部评审字段为空，不伪造审核人/结论。"""
    by_group_query = {(str(r["group_id"]), str(r["query_id"])): r for r in records}
    anonymous = {group_id: f"G{index}" for index, group_id in enumerate(groups, start=1)}
    rows: list[dict[str, Any]] = []
    for group_id in groups:
        for query in queries:
            qid = str(query["id"])
            record = by_group_query.get((group_id, qid)) or {}
            points = [
                str(point)
                for point in (query.get("expected_answer_points") or [])
                if str(point).strip()
            ]
            if not points:
                points = [
                    "正确拒答（无答案题，无预期答案要点）"
                    if query.get("type") == "no_answer"
                    else "歧义处理路径与澄清/合理回答"
                ]
            citations = record.get("citations")
            for point_index, point in enumerate(points, start=1):
                rows.append(
                    {
                        "schema_version": "stage08-manual-review-template-v1",
                        "template_only": True,
                        "review_status": "pending",
                        "query_id": qid,
                        "anonymous_group_id": anonymous[group_id],
                        "answer_point_id": f"P{point_index}",
                        "expected_answer_point": point,
                        "actual_answer": record.get("answer"),
                        "evidence_citations": citations if isinstance(citations, list) else None,
                        "verdict_options": ["covered", "partial", "missing", "wrong"],
                        "verdict": None,
                        "timeline_correct": None,
                        "ambiguity_path": None,
                        "correct_refusal": None,
                        "reviewer": None,
                        "review_time": None,
                        "notes": None,
                    }
                )
    return rows


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _export_outputs(
    *,
    output_dir: Path,
    plan: dict[str, Any],
    records: list[dict[str, Any]],
    queries: list[dict[str, Any]],
    qrels: list[dict[str, Any]],
    repo_root: Path,
    source_binding_report: dict[str, Any] | None,
) -> dict[str, Any]:
    k = int(plan["retrieval_params"]["top_k"])
    groups = list(plan["groups"])
    synthetic = plan["mode"] == "offline_test"
    eval_queries = queries
    eval_qrels = qrels
    doc_to_logical, logical_semester = _docs_mapping(repo_root)
    valid_chunk_ids: set[str] | None = None
    if plan["mode"] == "real" and plan.get("mapping_path"):
        mapping_path = Path(plan["mapping_path"])
        if mapping_path.is_file():
            mapping = _json_load(mapping_path)
            valid_chunk_ids = set()
            for document in mapping.get("documents", []):
                for chunk in document.get("chunks", []):
                    if chunk.get("chunk_id"):
                        valid_chunk_ids.add(str(chunk["chunk_id"]))
    if valid_chunk_ids is None:
        # Offline fixtures: qrels chunk IDs are the known synthetic ID universe.
        qrel_chunk_ids = {str(r["chunk_id"]) for r in eval_qrels if r.get("chunk_id")}
        valid_chunk_ids = qrel_chunk_ids or None

    group_blocks: dict[str, Any] = {}
    csv_rows: list[dict[str, Any]] = []
    for group_id in groups:
        group_records = [r for r in records if str(r.get("group_id")) == group_id]
        block = _group_summary(
            group_id,
            group_records,
            eval_queries=eval_queries,
            eval_qrels=eval_qrels,
            k=k,
            valid_chunk_ids=valid_chunk_ids,
            doc_to_logical=doc_to_logical,
            logical_semester=logical_semester,
        )
        group_blocks[group_id] = block
        for row in block["evaluation"]["per_query"]:
            doc_m = row.get("doc_metrics") or {}
            chunk_m = row.get("chunk_metrics") or {}
            cross = row.get("cross_semester") or {}
            csv_rows.append(
                {
                    "group_id": group_id,
                    "query_id": row["query_id"],
                    "type": row["type"],
                    "split": row["split"],
                    "answerable": row["answerable"],
                    "status": row["status"],
                    "hit_doc": doc_m.get("hit"),
                    "hit_chunk": chunk_m.get("hit"),
                    "recall_doc": doc_m.get("recall"),
                    "recall_chunk": chunk_m.get("recall"),
                    "precision_doc": doc_m.get("precision"),
                    "precision_chunk": chunk_m.get("precision"),
                    "mrr_doc": doc_m.get("mrr"),
                    "mrr_chunk": chunk_m.get("mrr"),
                    "ndcg_doc": doc_m.get("ndcg"),
                    "ndcg_chunk": chunk_m.get("ndcg"),
                    "necessary_recall": row.get("necessary_recall"),
                    "cross_semester_coverage": cross.get("coverage"),
                    "cross_semester_all_required": cross.get("all_required"),
                    "citation_legal_rate": row.get("citation_legal_rate"),
                    "no_answer_correct_refusal": row.get("no_answer_correct_refusal"),
                }
            )

    overall_status_counts = Counter(str(r.get("status")) for r in records)
    overall_product_counts = Counter(
        str(r.get("product_status")) if r.get("product_status") is not None else "unspecified"
        for r in records
    )
    if synthetic:
        run_status = "synthetic_test_only"
    elif overall_status_counts.get("unknown", 0) > 0:
        run_status = "executed_with_quarantined_unknown_outcome"
    elif overall_status_counts.get("not_executed", 0) > 0:
        run_status = "incomplete_not_executed"
    else:
        run_status = "executed"
    summary: dict[str, Any] = {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "run_id": plan["run_id"],
        "experiment_id": plan["experiment_id"],
        "groups": groups,
        "dataset_version": plan["dataset_version"],
        "split": plan["split"],
        "k": k,
        "run_status": run_status,
        "status_counts": dict(overall_status_counts),
        "execution_status_counts": dict(overall_status_counts),
        "product_status_counts": dict(overall_product_counts),
        "synthetic_test_only": synthetic,
        "provenance": SYNTHETIC_MARKER if synthetic else "real_runtime",
        "dataset_dir": plan["dataset_dir"],
        "runtime_input_dir": plan["runtime_input_dir"],
        "models": plan["models"],
        "retrieval_params": plan["retrieval_params"],
        "generation_params": plan["generation_params"],
        "seed": plan["seed"],
        "prompt_template_id": plan.get("prompt_template_id"),
        "query_count": len(queries),
        "selected_query_ids": [str(q["id"]) for q in queries],
        "selected_query_count": len(queries),
        "expected_record_count": len(groups) * len(queries),
        "selection_mode": (
            "explicit_subset" if plan.get("selected_query_ids") is not None else "full_split"
        ),
        "qrel_count": len(qrels),
        "record_count": len(records),
        "groups_summary": group_blocks,
        "source_binding": source_binding_report,
        "limitations": [
            "引用合法率不等于语义支持或事实正确率。",
            "无答案正确拒答率仅来自真实人工审核，未审核时保持 null。",
            "人工答案要点覆盖、时间线正确性、歧义处理路径在未审核时保持 null。",
            "q015/q018 为逻辑多证据段分类，当前单 child 可覆盖完整答案，不夸大为复杂多跳推理。",
            "运行统计中的未知 token/费用保持 null，不以 0 冒充。",
            "产品回答执行成功/降级与实验执行成功分开统计；安全拒答可为成功执行。",
        ],
        "git": git_info(repo_root),
    }
    summary.update(
        {
            "usage": {group_id: block["usage"] for group_id, block in group_blocks.items()},
            "manual_review": {
                "status": "not_provided",
                "note": "未提供真实人工审核；模板见 manual_review_template.jsonl，全部评审字段为空。",
            },
        }
    )

    chart_data: dict[str, Any] = {
        "schema_version": "stage08-chart-data-v1",
        "synthetic_test_only": synthetic,
        "run_id": plan["run_id"],
        "experiment_id": plan["experiment_id"],
        "groups": {
            group_id: {
                "status_counts": block["status_counts"],
                "execution_status_counts": block["execution_status_counts"],
                "product_status_counts": block["product_status_counts"],
                "planned_count": block["planned_count"],
                "overall": {
                    key: block["evaluation"]["overall"].get(key)
                    for key in (
                        "planned_count",
                        "successful_count",
                        "failed_count",
                        "not_executed_count",
                        "missing_count",
                        "success_rate",
                        "hit",
                        "recall",
                        "precision",
                        "mrr",
                        "ndcg",
                        "necessary_recall",
                        "cross_semester_all_required_rate",
                        "citation_legal_rate",
                        "zero_filled_ranking",
                        "ranking_metric_counts",
                    )
                },
                "by_type": block["evaluation"].get("by_type", {}),
                "by_split": block["evaluation"].get("by_split", {}),
            }
            for group_id, block in group_blocks.items()
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    (output_dir / "chart_data.json").write_text(
        json.dumps(chart_data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    (output_dir / "report.md").write_text(
        _summary_markdown(summary, synthetic=synthetic), encoding="utf-8"
    )
    _write_csv(
        output_dir / "comparison.csv",
        csv_rows,
        list(csv_rows[0].keys()) if csv_rows else ["group_id", "query_id"],
    )
    template_rows = _manual_template_rows(queries=queries, records=records, groups=groups)
    (output_dir / "manual_review_template.jsonl").write_text(
        "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in template_rows
        ),
        encoding="utf-8",
    )
    (output_dir / "manual_review_key.json").write_text(
        json.dumps(
            {
                "schema_version": "stage08-manual-review-key-v1",
                "note": "供审核组织者保存；匿名模板默认使用 G1..Gn，不向审核者泄露真实组名。",
                "anonymous_group_ids": {
                    f"G{index}": group_id for index, group_id in enumerate(groups, start=1)
                },
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    (output_dir / "run_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": MANIFEST_SCHEMA_VERSION,
                "run_id": plan["run_id"],
                "experiment_id": plan["experiment_id"],
                "groups": groups,
                "plan_fingerprint": plan["plan_fingerprint"],
                "plan": plan,
                "synthetic_test_only": synthetic,
                "provenance": SYNTHETIC_MARKER if synthetic else "real_runtime",
                "source_binding_ok": source_binding_report.get("ok")
                if source_binding_report
                else None,
                "git": git_info(repo_root),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return summary


def execute_formal_plan(
    plan: dict[str, Any],
    *,
    repo_root: str | Path | None = None,
    dry_run: bool = False,
    resume: bool | None = None,
    adapter: Adapter | None = None,
    fixture_records: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate and (unless dry-run) execute a formal experiment plan.

    Returns a JSON-serializable report. Formal runs fail closed on missing
    authorization, missing real adapter/targets or source-binding blockers.
    """
    root = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parents[2]
    normalized, blockers, warnings, selected = _normalize_plan(plan, root)
    if dry_run:
        return {
            "schema_version": "stage08-formal-dry-run-v1",
            "ok": not blockers,
            "dry_run": True,
            "blockers": blockers,
            "warnings": warnings,
            "plan": normalized,
            "selected_query_ids": [str(q["id"]) for q in selected],
            "selected_query_count": len(selected),
            "expected_record_count": len(normalized.get("groups") or []) * len(selected),
            "note": "dry-run 未调用适配器、模型或付费 API。",
        }
    if blockers:
        return {
            "schema_version": "stage08-formal-run-report-v1",
            "ok": False,
            "blockers": blockers,
            "warnings": warnings,
            "plan": normalized,
            "selected_query_ids": [str(q["id"]) for q in selected],
            "selected_query_count": len(selected),
            "expected_record_count": len(normalized.get("groups") or []) * len(selected),
        }

    mode = normalized["mode"]
    source_binding_report: dict[str, Any] | None = None
    if mode == "real":
        missing_env = [
            var
            for var in (
                "XUEMAI_ALLOW_PAID_VERIFICATION",
                "XUEMAI_ALLOW_FORMAL_EXPERIMENT",
            )
            if os.environ.get(var) != "1"
        ]
        if missing_env:
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": [f"真实执行需要显式环境变量门禁: {missing_env}"],
                "plan": normalized,
            }
        if adapter is None or getattr(adapter, "synthetic_test_only", True):
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": [
                    "真实适配器尚未由队长 A 交付/注册；offline_test_synthetic 不得用于真实运行。"
                    + "接口需求见 stage-08-formal-experiment-runner-contract.md"
                ],
                "plan": normalized,
            }
        if str(getattr(adapter, "adapter_id", "")) != normalized["adapter"]:
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": [
                    (
                        "真实适配器 adapter_id 与计划不一致: "
                        f"plan={normalized['adapter']!r}, "
                        f"adapter={getattr(adapter, 'adapter_id', None)!r}"
                    )
                ],
                "plan": normalized,
            }
        if not normalized.get("runtime_export"):
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": ["real 模式必须提供 runtime_export（可信只读运行时快照）"],
                "plan": normalized,
            }
        source_binding_report = verify_source_binding(
            dataset_dir=Path(normalized["dataset_dir"]),
            runtime_input_dir=Path(normalized["runtime_input_dir"]),
            runtime_export_path=Path(normalized["runtime_export"]),
            repo_root=root,
            mapping_path=Path(normalized["mapping_path"])
            if normalized.get("mapping_path")
            else None,
            allow_fixture=False,
            check_git=True,
            require_clean_git=True,
        )
        if not source_binding_report["ok"]:
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": [f"来源绑定守卫拒绝: {b}" for b in source_binding_report["blockers"]],
                "source_binding": source_binding_report,
                "plan": normalized,
            }

    runtime_queries, runtime_qrels, _runtime_meta = load_dataset(
        Path(normalized["runtime_input_dir"])
    )
    selected_ids = {str(q["id"]) for q in selected}
    eval_queries = [q for q in runtime_queries if str(q.get("id")) in selected_ids]
    eval_qrels = [row for row in runtime_qrels if str(row.get("query_id")) in selected_ids]
    output_dir = Path(normalized["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    run_lock = RunDirectoryLock(output_dir / "run_lock.sqlite3")
    try:
        run_lock.acquire()
    except RunDirectoryLockError as exc:
        return {
            "schema_version": "stage08-formal-run-report-v1",
            "ok": False,
            "blockers": [f"RUN_DIRECTORY_LOCKED: {exc}；未调用适配器"],
            "plan": normalized,
        }
    if mode == "real" and adapter is None:
        try:
            adapter = build_leader_adapter(normalized, repo_root=root, output_dir=output_dir)
        except RealAdapterUnavailableError as exc:
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": [f"真实适配器接线受阻，未发起任何调用: {exc}"],
                "plan": normalized,
            }
    manifest_path = output_dir / "run_manifest.json"
    raw_path = output_dir / "raw_results.jsonl"
    resume_flag = normalized["resume"] if resume is None else resume
    if manifest_path.exists():
        manifest = _json_load(manifest_path)
        if manifest.get("plan_fingerprint") != normalized["plan_fingerprint"]:
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": [
                    "输出目录已有不同计划指纹的运行，拒绝混合写入；请更换 output_dir/run_id"
                ],
                "plan": normalized,
            }
    else:
        if raw_path.exists() and raw_path.stat().st_size > 0:
            return {
                "schema_version": "stage08-formal-run-report-v1",
                "ok": False,
                "blockers": ["存在 raw_results.jsonl 但缺少 run_manifest.json，拒绝恢复写入"],
                "plan": normalized,
            }
        manifest_path.write_text(
            json.dumps(
                {
                    "schema_version": MANIFEST_SCHEMA_VERSION,
                    "run_id": normalized["run_id"],
                    "experiment_id": normalized["experiment_id"],
                    "groups": normalized["groups"],
                    "plan_fingerprint": normalized["plan_fingerprint"],
                    "plan": normalized,
                    "synthetic_test_only": mode == "offline_test",
                    "provenance": SYNTHETIC_MARKER if mode == "offline_test" else "real_runtime",
                    "source_binding_ok": source_binding_report.get("ok")
                    if source_binding_report
                    else None,
                    "git": git_info(root),
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
    existing, truncated = _parse_jsonl_records(raw_path)
    if not resume_flag and existing:
        return {
            "schema_version": "stage08-formal-run-report-v1",
            "ok": False,
            "blockers": [f"resume=false 但输出目录已有 {len(existing)} 条已完成结果，拒绝重复运行"],
            "plan": normalized,
        }
    existing_keys = {(str(r.get("group_id")), str(r.get("query_id"))) for r in existing}

    if adapter is None:
        fixture = fixture_records
        if fixture is None:
            fixture = _load_fixture_records(normalized.get("offline_fixture_path"))
        adapter = OfflineTestAdapter(
            fixture_records=fixture,
            seed=int(normalized.get("seed") or 42),
        )
    if bool(getattr(adapter, "synthetic_test_only", False)) and mode == "real":
        return {
            "schema_version": "stage08-formal-run-report-v1",
            "ok": False,
            "blockers": ["拒绝把 synthetic 适配器用于 real 模式"],
            "plan": normalized,
        }
    synthetic = mode == "offline_test" or bool(getattr(adapter, "synthetic_test_only", False))
    qrels_by_query: dict[str, list[dict[str, Any]]] = {}
    for row in eval_qrels:
        qrels_by_query.setdefault(str(row.get("query_id")), []).append(row)
    context = _context_for_adapter(qrels_by_query, synthetic=synthetic)
    journal_path = output_dir / "query_intent_journal.sqlite3"
    try:
        journal = QueryIntentJournal(
            journal_path,
            run_id=str(normalized["run_id"]),
            plan_fingerprint=str(normalized["plan_fingerprint"]),
        )
        journal.reconcile_with_records(
            {(str(r.get("group_id")), str(r.get("query_id"))): r for r in existing},
            allow_retry_missing_completed=synthetic,
        )
    except IntentJournalError as exc:
        return {
            "schema_version": "stage08-formal-run-report-v1",
            "ok": False,
            "blockers": [f"intent journal 初始化/对账失败，拒绝调用适配器: {exc}"],
            "plan": normalized,
        }
    records_for_budget: list[dict[str, Any]] = list(existing)
    adapter_id = str(getattr(adapter, "adapter_id", "unknown"))
    executed_this_run = 0
    for entry in journal.quarantined():
        key = (entry.group_id, entry.query_id)
        if key in existing_keys:
            continue
        # 有 in-flight/uncertain 意图但无 raw 回执：可能已经扣费，绝不自动重放；
        # 写入一条派生的 unknown 记录作为一次运行的终态证据，后续 resume 直接跳过。
        record = _normalize_result(
            _unknown_result_payload(
                f"{entry.detail or 'previous in-flight query has no durable raw receipt'}; "
                "隔离为 paid_status_unknown，禁止自动重试",
                code="QUARANTINED_PAID_STATUS_UNKNOWN",
            ),
            plan=normalized,
            query=next(q for q in eval_queries if str(q["id"]) == entry.query_id)
            if any(str(q["id"]) == entry.query_id for q in eval_queries)
            else {"id": entry.query_id, "split": normalized["split"]},
            group_id=entry.group_id,
            synthetic=synthetic,
            adapter_id=adapter_id,
        )
        record["journal_quarantine_state"] = entry.state
        _append_record(raw_path, record)
        existing_keys.add(key)
        records_for_budget.append(record)
    for group_id in normalized["groups"]:
        for query in eval_queries:
            key = (group_id, str(query["id"]))
            if key in existing_keys:
                continue
            if mode == "real":
                denial = _budget_denial_message(records_for_budget, normalized, group_id)
                if denial is not None:
                    record = _normalize_result(
                        {
                            "status": "not_executed",
                            "execution_status": "not_executed",
                            "error_code": "BUDGET_PREFLIGHT_REFUSED",
                            "error": denial,
                            "retrieval_scope": None,
                            "ranked_chunk_ids": None,
                            "ranked_doc_ids": None,
                            "answer": None,
                            "citations": None,
                            "latency_ms": None,
                            "llm_calls": 0,
                            "http_calls": 0,
                            "tool_calls": None,
                            "token_usage": None,
                            "cost": {
                                "amount": None,
                                "currency": None,
                                "source": "unavailable",
                            },
                        },
                        plan=normalized,
                        query=query,
                        group_id=group_id,
                        synthetic=synthetic,
                        adapter_id=adapter_id,
                    )
                    _append_record(raw_path, record)
                    existing_keys.add(key)
                    records_for_budget.append(record)
                    continue
            try:
                journal.claim(group_id, str(query["id"]))
            except IntentJournalError as exc:
                record = _normalize_result(
                    _unknown_result_payload(
                        f"intent journal claim 失败，未调用适配器: {exc}",
                        code="INTENT_CLAIM_FAILED",
                    ),
                    plan=normalized,
                    query=query,
                    group_id=group_id,
                    synthetic=synthetic,
                    adapter_id=adapter_id,
                )
                _append_record(raw_path, record)
                existing_keys.add(key)
                records_for_budget.append(record)
                continue
            try:
                executed_this_run += 1
                raw = adapter.execute(
                    query=_query_for_adapter(query, synthetic=synthetic),
                    group_id=group_id,
                    plan=_execution_plan_for_adapter(normalized),
                    context=context,
                )
                record = _normalize_result(
                    raw,
                    plan=normalized,
                    query=query,
                    group_id=group_id,
                    synthetic=synthetic,
                    adapter_id=adapter_id,
                )
            except Exception as exc:
                if synthetic:
                    error_payload: dict[str, Any] = {
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                        "retrieval_scope": None,
                        "ranked_chunk_ids": None,
                        "latency_ms": None,
                        "llm_calls": 0,
                        "cost": {
                            "amount": None,
                            "currency": None,
                            "source": "unavailable",
                        },
                    }
                else:
                    error_payload = _unknown_result_payload(
                        f"adapter.execute 抛出异常，可能已扣费: "
                        f"{type(exc).__name__}: {exc}; 隔离为 paid_status_unknown",
                        code="ADAPTER_EXCEPTION_PAID_STATUS_UNKNOWN",
                    )
                record = _normalize_result(
                    error_payload,
                    plan=normalized,
                    query=query,
                    group_id=group_id,
                    synthetic=synthetic,
                    adapter_id=adapter_id,
                )
            _append_record(raw_path, record)
            if record["status"] == "unknown":
                journal_state, journal_record_status = "uncertain", "unknown"
            elif record["status"] == "failed":
                journal_state, journal_record_status = "failed_known", "failed"
            else:
                journal_state, journal_record_status = "completed", record["status"]
            try:
                journal.finish(
                    group_id,
                    str(query["id"]),
                    state=journal_state,
                    record_status=journal_record_status,
                    detail=None
                    if journal_state == "completed"
                    else str(record.get("error") or "") or None,
                )
            except IntentJournalError as exc:
                # raw 已经 fsync 落盘；下次 resume 的 reconcile 会依据 raw 修复终态。
                warnings.append(f"intent journal 终态写入失败（raw 已落盘）: {exc}")
            existing_keys.add(key)
            records_for_budget.append(record)
    records, _ = _parse_jsonl_records(raw_path)
    # Ensure only planned (group, query) combinations are summarized; existing
    # records are validated against plan keys to catch stale mixing.
    planned_keys = {
        (group_id, str(query["id"])) for group_id in normalized["groups"] for query in eval_queries
    }
    extra_keys = {(str(r.get("group_id")), str(r.get("query_id"))) for r in records} - planned_keys
    if extra_keys:
        return {
            "schema_version": "stage08-formal-run-report-v1",
            "ok": False,
            "blockers": [f"raw_results 含计划外记录，拒绝汇总: {sorted(extra_keys)[:5]}"],
            "plan": normalized,
        }
    # If a synthetic run has contamination, mark every synthetic raw record.
    if synthetic:
        for record in records:
            if record.get("synthetic_test_only") is not True:
                return {
                    "schema_version": "stage08-formal-run-report-v1",
                    "ok": False,
                    "blockers": ["synthetic 运行中发现未标记 SYNTHETIC_TEST_ONLY 的记录，拒绝汇总"],
                    "plan": normalized,
                }
    summary = _export_outputs(
        output_dir=output_dir,
        plan=normalized,
        records=records,
        queries=eval_queries,
        qrels=eval_qrels,
        repo_root=root,
        source_binding_report=source_binding_report,
    )
    intent_summary = journal_summary(journal)
    (output_dir / "intent_journal_summary.json").write_text(
        json.dumps(intent_summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    summary["intent_journal"] = intent_summary
    budget_usage = _budget_snapshot(records, normalized) if mode == "real" else None
    if budget_usage is not None:
        summary["budget"] = budget_usage
    # summary.json 的初版由 _export_outputs 写入；补入 journal/budget 后原子重写。
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    run_ok = summary["run_status"] in {"executed", "synthetic_test_only"}
    report_blockers: list[str] = []
    if not run_ok:
        report_blockers.append(
            f"运行未完全收束: run_status={summary['run_status']}; "
            f"status_counts={summary.get('status_counts')}"
        )
    return {
        "schema_version": "stage08-formal-run-report-v1",
        "ok": run_ok,
        "run_status": summary["run_status"],
        "synthetic_test_only": synthetic,
        "records_executed": executed_this_run,
        "records_added": len(records) - len(existing),
        "records_total": len(records),
        "resumed_records": len(existing),
        "records_quarantined_unknown": int(summary.get("status_counts", {}).get("unknown", 0)),
        "records_not_executed": int(summary.get("status_counts", {}).get("not_executed", 0)),
        "records_failed": int(summary.get("status_counts", {}).get("failed", 0)),
        "records_succeeded": int(summary.get("status_counts", {}).get("ok", 0)),
        "selected_query_ids": [str(q["id"]) for q in eval_queries],
        "selected_query_count": len(eval_queries),
        "expected_record_count": len(normalized["groups"]) * len(eval_queries),
        "truncated_partial_line_recovered": bool(truncated),
        "output_dir": str(output_dir),
        "summary": summary,
        "budget_usage": budget_usage,
        "intent_journal": intent_summary,
        "warnings": warnings,
        "blockers": report_blockers,
    }


def run_plan_file(
    plan_path: str | Path,
    *,
    repo_root: str | Path | None = None,
    dry_run: bool = False,
    resume: bool | None = None,
) -> dict[str, Any]:
    source = Path(plan_path)
    plan = _json_load(source)
    return execute_formal_plan(plan, repo_root=repo_root, dry_run=dry_run, resume=resume)
