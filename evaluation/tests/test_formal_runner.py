"""阶段八正式批量执行器离线测试（全部使用合成夹具，不调用真实模型/付费 API）。"""

from __future__ import annotations

import copy
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest
from xuemai_eval.dataset import load_dataset
from xuemai_eval.formal_runner import (
    REAL_ADAPTER_ID,
    SYNTHETIC_MARKER,
    OfflineTestAdapter,
    _budget_snapshot,
    _context_for_adapter,
    _execution_plan_for_adapter,
    _normalize_result,
    _query_for_adapter,
    check_formal_plan,
    execute_formal_plan,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_DIR = REPO_ROOT / "evaluation" / "datasets" / "v6-frozen"


def make_runtime_input(tmp_path: Path) -> Path:
    """Create a clearly synthetic derived runtime input from v6-frozen metadata."""
    _queries, qrels, meta = load_dataset(DATASET_DIR)
    dest = tmp_path / "runtime-input"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "META.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (dest / "queries.jsonl").write_text(
        (DATASET_DIR / "queries.jsonl").read_text(encoding="utf-8"), encoding="utf-8"
    )
    enriched = []
    for index, row in enumerate(qrels):
        item = dict(row)
        item["chunk_id"] = f"synthetic-chunk-{index:03d}-{row.get('doc_id')}"
        item["version_id"] = f"synthetic-version-{row.get('doc_id')}"
        enriched.append(item)
    (dest / "qrels.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in enriched),
        encoding="utf-8",
    )
    return dest


def make_plan(tmp_path: Path, runtime_dir: Path, **overrides: object) -> dict:
    plan: dict = {
        "experiment_id": "exp1_vector_hybrid",
        "groups": ["vector", "bm25"],
        "dataset_version": "v6-frozen",
        "split": "test",
        "runtime_input_dir": str(runtime_dir),
        "mode": "offline_test",
        "allow_paid": False,
        "adapter": "offline_test_synthetic",
        "models": {"embedding": "qwen3-embedding:0.6b"},
        "retrieval_params": {"top_k": 5},
        "generation_params": {"temperature": 0.0},
        "prompt_template_id": "offline-test-template-v1",
        "seed": 42,
        "run_id": "offline-test-run-001",
        "output_dir": str(tmp_path / "run-out"),
    }
    plan.update(overrides)
    return plan


def make_real_budget(tmp_path: Path) -> dict:
    """Authorized-looking local budget descriptor; never contacts a paid service."""
    return {
        "authorization_id": "offline-test-authorization",
        "batch_id": "offline-test-batch",
        "state_file": str(tmp_path / "run-out" / "cost.sqlite3"),
        "max_calls": 100,
        "max_http_calls": 200,
        "max_input_tokens_per_call": 20000,
        "max_cost_cny": 10.0,
    }


def test_plan_validation_rejects_bad_split_group_and_p1(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    valid = make_plan(tmp_path, runtime)
    checked = check_formal_plan(valid, repo_root=REPO_ROOT)
    assert checked["ok"] is True, checked["blockers"]
    assert checked["selected_query_count"] == 8
    assert checked["plan"]["selected_qrel_count"] > 0

    bad_split = copy.deepcopy(valid)
    bad_split["split"] = "validation"
    result = execute_formal_plan(bad_split, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("split" in blocker for blocker in result["blockers"])

    bad_group = copy.deepcopy(valid)
    bad_group["groups"] = ["agent_rag"]
    result = execute_formal_plan(bad_group, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("groups" in blocker for blocker in result["blockers"])

    p1 = copy.deepcopy(valid)
    p1["experiment_id"] = "exp4"
    p1["groups"] = ["fixed_chunk", "parent_child"]
    result = execute_formal_plan(p1, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("P1" in blocker for blocker in result["blockers"])


def test_adapter_input_whitelist_prevents_answer_leakage(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    normalized = check_formal_plan(plan, repo_root=REPO_ROOT)["plan"]
    evaluation_query = {
        "id": "q005",
        "query": "示例问题",
        "requires_explicit_history": False,
        "history_scope": None,
        "expected_answer_points": ["泄漏点"],
        "expected_refusal": False,
        "qrels": [{"chunk_id": "synthetic-chunk"}],
        "human_scores": {"correctness": 5},
        "timeline_answer": {"earliest": "2024-2025-2"},
    }
    execution_query = _query_for_adapter(evaluation_query, synthetic=False)
    assert set(execution_query) == {
        "id",
        "query",
        "requires_explicit_history",
        "history_scope",
    }
    assert _context_for_adapter({"q005": [{"chunk_id": "synthetic-chunk"}]}, synthetic=False) == {}
    execution_plan = _execution_plan_for_adapter(normalized)
    assert execution_plan["retrieval_params"]["top_k"] == 5
    assert execution_plan["prompt_template_id"] == normalized["prompt_template_id"]
    normalized["planner_prompt_template_id"] = "stage08-agent-planner-v1"
    execution_plan = _execution_plan_for_adapter(normalized)
    assert execution_plan["planner_prompt_template_id"] == normalized["planner_prompt_template_id"]
    for forbidden in (
        "dataset_dir",
        "runtime_input_dir",
        "output_dir",
        "budget",
        "plan_fingerprint",
        "offline_fixture_path",
        "mode",
        "allow_paid",
    ):
        assert forbidden not in execution_plan


def test_paid_default_refusal_and_protected_output(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime, mode="real", allow_paid=False, adapter="real-adapter")
    result = execute_formal_plan(plan, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("allow_paid" in blocker for blocker in result["blockers"])

    offline_paid = make_plan(tmp_path, runtime, allow_paid=True)
    result = execute_formal_plan(offline_paid, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("不得允许付费" in blocker for blocker in result["blockers"])

    protected = make_plan(
        tmp_path,
        runtime,
        output_dir=str(REPO_ROOT / "evaluation" / "results" / "illegal-synthetic-output"),
    )
    result = execute_formal_plan(protected, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("受保护目录" in blocker for blocker in result["blockers"])

    # 真实实验输出允许写入正式结果目录；dry-run 只做计划校验，不会实际创建文件。
    real_formal = make_plan(
        tmp_path,
        runtime,
        mode="real",
        allow_paid=True,
        adapter=REAL_ADAPTER_ID,
        retrieval_params={"top_k": 10},
        budget=make_real_budget(tmp_path),
        output_dir=str(REPO_ROOT / "evaluation" / "results" / "stage08-dry-run-placeholder"),
    )
    result = execute_formal_plan(real_formal, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is True, result["blockers"]
    assert result["dry_run"] is True
    assert not (REPO_ROOT / "evaluation" / "results" / "stage08-dry-run-placeholder").exists()

    real_no_env = make_plan(
        tmp_path,
        runtime,
        mode="real",
        allow_paid=True,
        adapter=REAL_ADAPTER_ID,
        retrieval_params={"top_k": 10},
        budget=make_real_budget(tmp_path),
        runtime_export=str(tmp_path / "no-export.json"),
    )
    result = execute_formal_plan(real_no_env, repo_root=REPO_ROOT)
    assert result["ok"] is False
    assert any("环境变量" in blocker for blocker in result["blockers"])


def test_offline_outputs_statuses_and_unknown_cost(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(
        tmp_path,
        runtime,
        experiment_id="exp2_rag_vs_agent_rag",
        groups=["fixed_rag", "agent_rag"],
        models={"llm": "deepseek-flash"},
    )
    failed_key = "fixed_rag:q005"
    not_executed_key = "agent_rag:q010"
    fixtures = {
        failed_key: {
            "status": "failed",
            "error": "synthetic timeout",
            "ranked_chunk_ids": None,
            "answer": None,
            "latency_ms": None,
            "llm_calls": None,
        },
        not_executed_key: {
            "status": "not_executed",
            "error": None,
            "ranked_chunk_ids": None,
            "answer": None,
            "latency_ms": None,
            "llm_calls": 0,
        },
        "fixed_rag:q010": {
            "status": "ok",
            "ranked_chunk_ids": ["synthetic-chunk-000-D01"],
            "ranked_doc_ids": ["D01"],
            "answer": f"[{SYNTHETIC_MARKER}] fixture with known usage",
            "citations": [],
            "tool_calls": [],
            "refused": False,
            "token_usage": {
                "prompt_tokens": 100,
                "completion_tokens": 23,
                "total_tokens": 123,
                "source": "provider_usage",
            },
            "cost": {"amount": 1.5, "currency": "USD", "source": "provider_billing"},
        },
    }
    result = execute_formal_plan(plan, repo_root=REPO_ROOT, fixture_records=fixtures)
    assert result["ok"] is True, result.get("blockers")
    assert result["synthetic_test_only"] is True
    assert result["records_total"] == 16

    out = Path(plan["output_dir"])
    for name in (
        "raw_results.jsonl",
        "summary.json",
        "comparison.csv",
        "report.md",
        "chart_data.json",
        "manual_review_template.jsonl",
        "manual_review_key.json",
        "run_manifest.json",
    ):
        assert (out / name).is_file(), name

    raw = [
        json.loads(line)
        for line in (out / "raw_results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(raw) == 16
    assert all(row["synthetic_test_only"] is True for row in raw)
    assert all(row["provenance"] == SYNTHETIC_MARKER for row in raw)
    by_key = {(r["group_id"], r["query_id"]): r for r in raw}
    assert by_key[("fixed_rag", "q005")]["status"] == "failed"
    assert by_key[("fixed_rag", "q005")]["error"] == "synthetic timeout"
    assert by_key[("agent_rag", "q010")]["status"] == "not_executed"
    assert by_key[("fixed_rag", "q010")]["status"] == "ok"

    unknown = by_key[("fixed_rag", "q005")]
    assert unknown["latency_ms"] is None
    assert unknown["token_usage"]["total_tokens"] is None
    assert unknown["token_usage"]["source"] == "unavailable"
    assert unknown["cost"]["amount"] is None
    assert unknown["cost"]["source"] == "unavailable"
    # Synthetic fixture with known token/cost from adapter remains known
    known = by_key[("fixed_rag", "q010")]
    assert known["token_usage"]["total_tokens"] == 123

    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["run_status"] == "synthetic_test_only"
    assert summary["synthetic_test_only"] is True
    assert summary["record_count"] == 16
    fixed = summary["groups_summary"]["fixed_rag"]
    overall = fixed["evaluation"]["overall"]
    assert overall["planned_count"] == 8
    assert overall["successful_count"] == 7
    assert overall["failed_count"] == 1
    assert overall["not_executed_count"] == 0
    assert fixed["status_counts"] == {"ok": 7, "failed": 1}
    # test split has 6 answerable questions (q005..q030) plus q035 no_answer and
    # q040 ambiguous; q005 failed, so the primary ranking denominator is 5.
    assert overall["ranking_metric_counts"]["hit"]["chunk"] == 5
    assert overall["ranking_metric_counts"]["hit"]["doc"] == 5
    assert fixed["usage"]["cost"]["unknown_count"] == 7
    assert fixed["usage"]["cost"]["known_count"] == 1
    assert fixed["usage"]["cost"]["sum_by_currency"] == {"USD": 1.5}
    assert fixed["usage"]["tokens"]["sum"] == 123
    assert fixed["usage"]["tokens"]["known_count"] == 1
    agent = summary["groups_summary"]["agent_rag"]
    assert agent["evaluation"]["overall"]["not_executed_count"] == 1
    assert agent["evaluation"]["overall"]["successful_count"] == 7

    report = (out / "report.md").read_text(encoding="utf-8")
    assert SYNTHETIC_MARKER in report
    assert "失败与未执行" in report
    template = [
        json.loads(line)
        for line in (out / "manual_review_template.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert template
    assert all(
        row["template_only"] is True and row["review_status"] == "pending" for row in template
    )
    assert all(
        row["verdict"] is None and row["reviewer"] is None and row["review_time"] is None
        for row in template
    )
    assert all(row["anonymous_group_id"] in {"G1", "G2"} for row in template)
    key = json.loads((out / "manual_review_key.json").read_text(encoding="utf-8"))
    assert key["anonymous_group_ids"] == {"G1": "fixed_rag", "G2": "agent_rag"}
    csv_lines = (out / "comparison.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(csv_lines) == 17
    chart = json.loads((out / "chart_data.json").read_text(encoding="utf-8"))
    assert chart["synthetic_test_only"] is True
    assert set(chart["groups"]) == {"fixed_rag", "agent_rag"}


def test_resume_skips_completed_and_dedupes_after_truncation(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    calls: list[tuple[str, str]] = []

    class CountingAdapter(OfflineTestAdapter):
        adapter_id = "counting_offline_synthetic"

        def execute(self, *, query, group_id, plan, context):  # type: ignore[no-untyped-def]
            calls.append((group_id, str(query["id"])))
            return super().execute(query=query, group_id=group_id, plan=plan, context=context)

    adapter = CountingAdapter()
    first = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert first["ok"] is True, first.get("blockers")
    assert first["records_total"] == 16
    assert len(calls) == 16
    raw_path = Path(plan["output_dir"]) / "raw_results.jsonl"

    calls.clear()
    second = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert second["ok"] is True
    assert second["records_executed"] == 0
    assert second["records_total"] == 16
    assert calls == []

    # Simulate an interrupted run: last 3 records missing, plus a torn final line.
    lines = raw_path.read_text(encoding="utf-8").splitlines()
    raw_path.write_text("\n".join(lines[:13]) + '\n{"truncated": ', encoding="utf-8")
    calls.clear()
    third = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert third["ok"] is True, third.get("blockers")
    assert third["truncated_partial_line_recovered"] is True
    assert third["resumed_records"] == 13
    assert third["records_executed"] == 3
    assert third["records_total"] == 16
    assert len(calls) == 3
    final_lines = raw_path.read_text(encoding="utf-8").splitlines()
    assert len(final_lines) == 16
    keys = [(json.loads(line)["group_id"], json.loads(line)["query_id"]) for line in final_lines]
    assert len(keys) == len(set(keys))

    # resume=false must refuse to re-run an already populated directory.
    calls.clear()
    refused = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter, resume=False)
    assert refused["ok"] is False
    assert calls == []


def test_resume_handles_valid_last_record_without_trailing_newline(
    tmp_path: Path,
) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    calls: list[tuple[str, str]] = []

    class CountingAdapter(OfflineTestAdapter):
        adapter_id = "counting_offline_synthetic"

        def execute(self, *, query, group_id, plan, context):  # type: ignore[no-untyped-def]
            calls.append((group_id, str(query["id"])))
            return super().execute(query=query, group_id=group_id, plan=plan, context=context)

    adapter = CountingAdapter()
    first = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert first["ok"] is True, first.get("blockers")
    raw_path = Path(plan["output_dir"]) / "raw_results.jsonl"
    lines = raw_path.read_text(encoding="utf-8").splitlines()
    # 第 15 条是合法完整 JSON，只是缺少结尾换行；恢复时不能把下一条粘到它后面。
    raw_path.write_text("\n".join(lines[:15]), encoding="utf-8")
    calls.clear()
    resumed = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert resumed["ok"] is True, resumed.get("blockers")
    assert resumed["records_executed"] == 1
    assert len(calls) == 1
    restored = [
        json.loads(line)
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(restored) == 16
    assert raw_path.read_bytes().endswith(b"\n")


def test_real_result_requires_explicit_product_status_and_rejects_synthetic_marker(
    tmp_path: Path,
) -> None:
    plan = make_plan(
        tmp_path,
        tmp_path / "unused-runtime-input",
        mode="real",
        allow_paid=True,
        adapter=REAL_ADAPTER_ID,
        budget=make_real_budget(tmp_path),
    )
    query = {"id": "q001", "split": "test"}
    record = _normalize_result(
        {"status": "ok", "llm_calls": 1, "http_calls": 2},
        plan=plan,
        query=query,
        group_id="vector",
        synthetic=False,
        adapter_id=REAL_ADAPTER_ID,
    )
    assert record["product_status"] == "unknown"
    assert record["synthetic_test_only"] is False
    assert record["provenance"] == "real_runtime"

    with pytest.raises(ValueError, match="synthetic"):
        _normalize_result(
            {"status": "ok", "synthetic_test_only": True},
            plan=plan,
            query=query,
            group_id="vector",
            synthetic=False,
            adapter_id=REAL_ADAPTER_ID,
        )
    with pytest.raises(ValueError, match="SYNTHETIC_TEST_ONLY"):
        _normalize_result(
            {"status": "ok", "provenance": SYNTHETIC_MARKER},
            plan=plan,
            query=query,
            group_id="vector",
            synthetic=False,
            adapter_id=REAL_ADAPTER_ID,
        )


def test_concurrent_or_repeated_launch_on_same_output_dir_is_refused(
    tmp_path: Path,
) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    nested_reports: list[dict] = []
    calls: list[tuple[str, str]] = []

    class NestedLaunchAdapter(OfflineTestAdapter):
        adapter_id = "nested_lock_probe_synthetic"

        def execute(self, *, query, group_id, plan, context):  # type: ignore[no-untyped-def]
            calls.append((group_id, str(query["id"])))
            nested_reports.append(
                execute_formal_plan(plan_outer, repo_root=REPO_ROOT, adapter=self)
            )
            return super().execute(query=query, group_id=group_id, plan=plan, context=context)

    plan_outer = plan
    result = execute_formal_plan(plan_outer, repo_root=REPO_ROOT, adapter=NestedLaunchAdapter())
    assert result["ok"] is True, result.get("blockers")
    assert len(nested_reports) == 16
    assert all(report["ok"] is False for report in nested_reports)
    assert all(
        any("RUN_DIRECTORY_LOCKED" in blocker for blocker in report["blockers"])
        for report in nested_reports
    )
    # 只有外层运行调用适配器；内层并发启动在调用适配器之前就被拒绝。
    assert len(calls) == 16
    raw_path = Path(plan["output_dir"]) / "raw_results.jsonl"
    lines = [
        json.loads(line)
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 16
    assert len({(row["group_id"], row["query_id"]) for row in lines}) == 16


def test_manual_template_no_answer_and_ambiguous(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(
        tmp_path,
        runtime,
        experiment_id="exp2_rag_vs_agent_rag",
        groups=["fixed_rag", "agent_rag"],
        models={"llm": "deepseek-flash"},
        split="all",
        output_dir=str(tmp_path / "exp2-out"),
    )
    result = execute_formal_plan(plan, repo_root=REPO_ROOT)
    assert result["ok"] is True, result.get("blockers")
    assert result["records_total"] == 80
    out = Path(plan["output_dir"])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    overall = summary["groups_summary"]["fixed_rag"]["evaluation"]["overall"]
    assert overall["planned_count"] == 40
    assert overall["no_answer_query_count"] == 6
    assert overall["ambiguous_query_count"] == 1
    assert overall["ranking_query_count"] == 33  # excludes no_answer and ambiguous
    assert summary["manual_review"]["status"] == "not_provided"
    template = [
        json.loads(line)
        for line in (out / "manual_review_template.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    no_answer_rows = [row for row in template if row["query_id"] == "q034"]
    assert no_answer_rows and all(row["expected_answer_point"] for row in no_answer_rows)
    ambiguous_rows = [row for row in template if row["query_id"] == "q040"]
    assert ambiguous_rows and all(row["expected_answer_point"] for row in ambiguous_rows)
    assert all(row["verdict"] is None for row in template)
    assert all(row["timeline_correct"] is None for row in template)
    assert all(row["ambiguity_path"] is None for row in template)


def test_exp3_runs_only_cross_semester_subset(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    params = {
        "experiment_id": "exp3_retrieval_vs_cross_semester_trace",
        "groups": ["plain_retrieval", "cross_semester_trace"],
        "models": {"llm": "deepseek-flash"},
        "retrieval_params": {"top_k": 5},
    }
    for split, expected in (("test", 2), ("tune", 10), ("all", 12)):
        plan = make_plan(
            tmp_path,
            runtime,
            output_dir=str(tmp_path / f"exp3-{split}-out"),
            split=split,
            **params,
        )
        checked = check_formal_plan(plan, repo_root=REPO_ROOT)
        assert checked["ok"] is True, [split, checked["blockers"]]
        assert checked["selected_query_count"] == expected

    all_plan = make_plan(
        tmp_path,
        runtime,
        output_dir=str(tmp_path / "exp3-exec-out"),
        split="all",
        **params,
    )
    result = execute_formal_plan(all_plan, repo_root=REPO_ROOT)
    assert result["ok"] is True, result.get("blockers")
    assert result["records_total"] == 24  # 12 个 cross_semester 题 × 2 个系统
    raw_path = Path(all_plan["output_dir"]) / "raw_results.jsonl"
    rows = [
        json.loads(line)
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert {row["query_id"] for row in rows} == {
        "q001",
        "q002",
        "q003",
        "q004",
        "q005",
        "q006",
        "q007",
        "q008",
        "q009",
        "q010",
        "q011",
        "q013",
    }


def test_public_result_fields_and_no_fabricated_paid_calls(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    result = execute_formal_plan(plan, repo_root=REPO_ROOT)
    assert result["ok"] is True
    raw = json.loads(
        (Path(plan["output_dir"]) / "raw_results.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    for field in (
        "query_id",
        "experiment_id",
        "group_id",
        "split",
        "status",
        "retrieval_scope",
        "ranked_chunk_ids",
        "answer",
        "citations",
        "tool_calls",
        "refused",
        "error",
        "truncated",
        "latency_ms",
        "llm_calls",
        "token_usage",
        "cost",
        "actual_model",
        "params",
        "prompt_template_id",
        "synthetic_test_only",
        "provenance",
    ):
        assert field in raw, field
    # Experiment 1 is retrieval-only: synthetic adapter reports 0 LLM calls truthfully.
    assert all(
        row["llm_calls"] == 0
        for row in map(
            json.loads,
            (Path(plan["output_dir"]) / "raw_results.jsonl")
            .read_text(encoding="utf-8")
            .splitlines(),
        )
    )


def test_plan_requires_runtime_input_and_rejects_history_scope_tamper(
    tmp_path: Path,
) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    missing = copy.deepcopy(plan)
    missing.pop("runtime_input_dir")
    result = execute_formal_plan(missing, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("runtime_input_dir" in blocker for blocker in result["blockers"])

    queries_path = runtime / "queries.jsonl"
    rows = [json.loads(line) for line in queries_path.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        if row["id"] == "q001":
            row["history_scope"] = {
                "include_history": True,
                "reason": "tamper",
                "version_ids": ["fake"],
            }
    queries_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    result = execute_formal_plan(plan, repo_root=REPO_ROOT, dry_run=True)
    assert result["ok"] is False
    assert any("历史范围" in blocker for blocker in result["blockers"])


def test_cli_plan_file_dry_run_offline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(tmp_path, runtime)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_formal_experiments.py"
    spec = importlib.util.spec_from_file_location("stage08_formal_cli_under_test", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    code = module.main(["--plan", str(plan_path), "--dry-run"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["dry_run"] is True
    assert payload["selected_query_count"] == 8
    assert not (tmp_path / "run-out").exists()


_SUBSET_4 = ["q001", "q014", "q023", "q034"]
_SUBSET_4_CANONICAL = ["q001", "q014", "q023", "q034"]


def test_selected_query_ids_valid_subset_is_canonical_and_changes_fingerprint(
    tmp_path: Path,
) -> None:
    runtime = make_runtime_input(tmp_path)
    full = make_plan(tmp_path, runtime, split="tune", groups=["vector", "bm25"])
    selected = make_plan(
        tmp_path,
        runtime,
        split="tune",
        groups=["vector", "bm25"],
        selected_query_ids=list(reversed(_SUBSET_4)),
        output_dir=str(tmp_path / "selected-out"),
    )
    full_checked = check_formal_plan(full, repo_root=REPO_ROOT)
    checked = check_formal_plan(selected, repo_root=REPO_ROOT)
    assert full_checked["ok"] is True
    assert checked["ok"] is True, checked["blockers"]
    assert checked["selected_query_ids"] == _SUBSET_4_CANONICAL
    assert checked["selected_query_count"] == 4
    assert checked["expected_record_count"] == 8
    assert checked["plan"]["selected_query_ids"] == _SUBSET_4_CANONICAL
    assert checked["plan"]["plan_fingerprint"] != full_checked["plan"]["plan_fingerprint"]

    # Input order is not execution semantics: the same subset in a different order
    # canonicalizes to the same plan and therefore the same fingerprint.
    reordered = copy.deepcopy(selected)
    reordered["selected_query_ids"] = ["q034", "q001", "q023", "q014"]
    assert (
        check_formal_plan(reordered, repo_root=REPO_ROOT)["plan"]["plan_fingerprint"]
        == checked["plan"]["plan_fingerprint"]
    )
    # Explicit null and an omitted field keep the old full-split fingerprint.
    null_field = copy.deepcopy(full)
    null_field["selected_query_ids"] = None
    null_checked = check_formal_plan(null_field, repo_root=REPO_ROOT)
    assert null_checked["plan"]["plan_fingerprint"] == full_checked["plan"]["plan_fingerprint"]
    assert null_checked["selected_query_ids"] != _SUBSET_4_CANONICAL

    dry = execute_formal_plan(selected, repo_root=REPO_ROOT, dry_run=True)
    assert dry["ok"] is True and dry["dry_run"] is True
    assert dry["selected_query_ids"] == _SUBSET_4_CANONICAL
    assert dry["expected_record_count"] == 8
    assert not Path(selected["output_dir"]).exists()


@pytest.mark.parametrize(
    "bad_value",
    [
        [],
        ["q999"],
        ["q001", "q001"],
        ["q001", " q014"],
        ["q001", 1],
        "q001",
        ["q001", "q005"],
    ],
)
def test_selected_query_ids_rejects_invalid_values_without_split_fallback(
    tmp_path: Path, bad_value: object
) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(
        tmp_path,
        runtime,
        split="tune",
        selected_query_ids=bad_value,
    )
    result = check_formal_plan(plan, repo_root=REPO_ROOT)
    assert result["ok"] is False
    assert any("selected_query_ids" in blocker for blocker in result["blockers"])
    assert result["selected_query_count"] == 0


def test_selected_query_ids_exp3_only_uses_cross_semester_intersection(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    plan = make_plan(
        tmp_path,
        runtime,
        experiment_id="exp3_retrieval_vs_cross_semester_trace",
        groups=["plain_retrieval", "cross_semester_trace"],
        models={"llm": "deepseek-flash"},
        split="tune",
        selected_query_ids=_SUBSET_4,
    )
    checked = check_formal_plan(plan, repo_root=REPO_ROOT)
    assert checked["ok"] is True, checked["blockers"]
    assert checked["selected_query_ids"] == ["q001"]
    assert checked["selected_query_count"] == 1
    assert checked["expected_record_count"] == 2
    assert checked["plan"].get("plan_fingerprint")


def test_selected_query_ids_subset_runs_only_requested_rows_and_reports_coverage(
    tmp_path: Path,
) -> None:
    runtime = make_runtime_input(tmp_path)
    out = tmp_path / "subset-out"
    plan = make_plan(
        tmp_path,
        runtime,
        split="tune",
        groups=["vector", "bm25"],
        selected_query_ids=_SUBSET_4,
        output_dir=str(out),
    )
    checked = check_formal_plan(plan, repo_root=REPO_ROOT)
    assert checked["ok"] is True, checked["blockers"]
    result = execute_formal_plan(plan, repo_root=REPO_ROOT)
    assert result["ok"] is True, result.get("blockers")
    assert result["records_total"] == 8
    assert result["selected_query_ids"] == _SUBSET_4_CANONICAL
    assert result["selected_query_count"] == 4
    assert result["expected_record_count"] == 8
    raw_rows = [
        json.loads(line)
        for line in (out / "raw_results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert {row["query_id"] for row in raw_rows} == set(_SUBSET_4_CANONICAL)
    assert len(raw_rows) == 8
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["selected_query_ids"] == _SUBSET_4_CANONICAL
    assert summary["selected_query_count"] == 4
    assert summary["expected_record_count"] == 8
    assert summary["selection_mode"] == "explicit_subset"
    assert summary["query_count"] == 4
    assert "q001" in (out / "report.md").read_text(encoding="utf-8")
    assert "explicit_subset" in (out / "report.md").read_text(encoding="utf-8")
    manifest = json.loads((out / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["plan"]["selected_query_ids"] == _SUBSET_4_CANONICAL
    assert manifest["plan"]["plan_fingerprint"] == checked["plan"]["plan_fingerprint"]


def test_selected_query_ids_different_subset_cannot_resume_existing_run(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    out = tmp_path / "subset-resume-out"
    first = make_plan(
        tmp_path,
        runtime,
        split="tune",
        groups=["vector"],
        selected_query_ids=["q001", "q014"],
        output_dir=str(out),
        run_id="subset-resume-identity",
    )
    first_result = execute_formal_plan(first, repo_root=REPO_ROOT)
    assert first_result["ok"] is True, first_result.get("blockers")
    second = copy.deepcopy(first)
    second["selected_query_ids"] = ["q001", "q023"]
    second_result = execute_formal_plan(second, repo_root=REPO_ROOT)
    assert second_result["ok"] is False
    assert any("计划指纹" in blocker for blocker in second_result["blockers"])


def test_selected_query_ids_four_tune_budget_snapshot_has_16_llm_and_32_preflight_http(
    tmp_path: Path,
) -> None:
    runtime = make_runtime_input(tmp_path)
    base = make_plan(
        tmp_path,
        runtime,
        experiment_id="exp2_rag_vs_agent_rag",
        groups=["fixed_rag", "agent_rag"],
        models={"embedding": "qwen3-embedding:0.6b", "llm": "deepseek-flash"},
        retrieval_params={"top_k": 10, "rrf_k": 60, "candidate_k": 20},
        generation_params={
            "temperature": 0.0,
            "max_tokens": 1500,
            "thinking": False,
            "evidence_context_chars": 8000,
        },
        split="tune",
        selected_query_ids=_SUBSET_4,
        mode="real",
        allow_paid=True,
        adapter=REAL_ADAPTER_ID,
        prompt_template_id="stage08-shared-final-answer-v1",
        planner_prompt_template_id="stage08-agent-planner-v1",
        budget={
            "authorization_id": "offline-plan-budget-snapshot",
            "batch_id": "offline-plan-budget-snapshot",
            "state_file": str(tmp_path / "budget.sqlite3"),
            "max_calls": 16,
            "max_http_calls": 32,
            "max_input_tokens_per_call": 20000,
            "max_cost_cny": 1.0,
        },
        output_dir=str(tmp_path / "budget-subset-out"),
    )
    checked = check_formal_plan(base, repo_root=REPO_ROOT)
    assert checked["ok"] is True, checked["blockers"]
    assert checked["selected_query_count"] == 4
    assert checked["expected_record_count"] == 8
    snapshot = _budget_snapshot([], checked["plan"])
    assert snapshot["max_calls"] == 16
    assert snapshot["max_http_calls"] == 32
    assert snapshot["used_llm_calls_conservative"] == 0
    assert snapshot["remaining_llm_calls_conservative"] == 16
    assert snapshot["remaining_http_calls_conservative"] == 32


def test_quarantined_derived_unknown_record_is_not_counted_as_executed(tmp_path: Path) -> None:
    runtime = make_runtime_input(tmp_path)
    out = tmp_path / "quarantine-stats-out"
    plan = make_plan(tmp_path, runtime, output_dir=str(out), run_id="quarantine-stats")
    adapter = OfflineTestAdapter()
    first = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert first["ok"] is True
    raw_path = out / "raw_results.jsonl"
    rows = [
        json.loads(line)
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    removed = rows.pop(0)
    raw_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    # Simulate an earlier process that claimed/attempted this query but died
    # before a durable raw receipt. Its outcome is uncertain, not executed now.
    journal_path = out / "query_intent_journal.sqlite3"
    con = sqlite3.connect(journal_path)
    try:
        con.execute(
            "update intents set state='in_flight', record_status=null, detail=null "
            "where group_id=? and query_id=?",
            (removed["group_id"], removed["query_id"]),
        )
        con.commit()
    finally:
        con.close()
    calls = 0
    original_execute = adapter.execute

    def counting_execute(**kwargs: object) -> dict:
        nonlocal calls
        calls += 1
        return original_execute(**kwargs)  # type: ignore[arg-type]

    adapter.execute = counting_execute  # type: ignore[method-assign]
    resumed = execute_formal_plan(plan, repo_root=REPO_ROOT, adapter=adapter)
    assert resumed["ok"] is True, resumed.get("blockers")
    assert calls == 0
    assert resumed["records_executed"] == 0
    assert resumed["records_added"] == 1
    assert resumed["records_total"] == first["records_total"]
    assert resumed["records_quarantined_unknown"] == 1
