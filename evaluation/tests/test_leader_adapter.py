"""队长 A 真实适配器接线层的离线测试（不导入真实 DeepSeek、不发起调用）。"""

from __future__ import annotations

import hashlib
import json
import sys
import types
from pathlib import Path

import pytest
from xuemai_eval.leader_adapter import (
    RUNTIME_SOURCE_ENV,
    RealAdapterUnavailableError,
    build_leader_adapter,
    prepare_isolated_runtime,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _runtime_fixture(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "runtime-source"
    files = {
        "runtime.sqlite3": b"synthetic-sqlite-placeholder",
        "chroma/segment.bin": b"synthetic-chroma-placeholder",
        "storage/documents/a/example.txt": b"synthetic-document-placeholder",
    }
    inventory: dict[str, str] = {}
    for relative, data in files.items():
        target = source.joinpath(*relative.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        inventory[relative] = _sha256(data)
    export_path = tmp_path / "runtime-export.json"
    export = {
        "schema_version": "stage08-runtime-state-v1",
        "provenance": "real_runtime",
        "read_only": True,
        "synthetic_test_only": False,
        "collection": "xuemai_offline_fixture",
        "embedding": {"model": "qwen3-embedding:0.6b"},
        "runtime_files_sha256": inventory,
    }
    export_path.write_text(json.dumps(export, ensure_ascii=False), encoding="utf-8")
    return source, export_path


def _plan(export_path: Path, tmp_path: Path) -> dict:
    return {
        "mode": "real",
        "runtime_export": str(export_path),
        "budget": {
            "authorization_id": "offline-test-authorization",
            "batch_id": "offline-test-batch",
            "state_file": str(tmp_path / "output" / "budget.sqlite3"),
            "max_calls": 100,
            "max_http_calls": 200,
            "max_input_tokens_per_call": 20000,
            "max_cost_cny": 10.0,
        },
    }


def test_prepare_isolated_runtime_copies_and_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    plan = _plan(export_path, tmp_path)
    output = tmp_path / "output"

    isolated, export = prepare_isolated_runtime(plan, output_dir=output)
    assert isolated == output / "runtime-isolated"
    assert export["collection"] == "xuemai_offline_fixture"
    for relative in export["runtime_files_sha256"]:
        copied = isolated.joinpath(*relative.split("/"))
        assert copied.is_file()
        assert copied.read_bytes() == source.joinpath(*relative.split("/")).read_bytes()

    marker = isolated / "runtime.sqlite3"
    marker.write_bytes(b"tampered")
    with pytest.raises(RealAdapterUnavailableError, match="指纹不一致"):
        prepare_isolated_runtime(plan, output_dir=output)


def test_prepare_isolated_runtime_refuses_missing_source_inventory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    (source / "chroma" / "segment.bin").unlink()
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    with pytest.raises(RealAdapterUnavailableError, match="缺少文件"):
        prepare_isolated_runtime(
            _plan(export_path, tmp_path), output_dir=tmp_path / "out"
        )

    monkeypatch.delenv(RUNTIME_SOURCE_ENV)
    with pytest.raises(RealAdapterUnavailableError, match="未找到可复制的 runtime"):
        prepare_isolated_runtime(
            _plan(export_path, tmp_path), output_dir=tmp_path / "out2"
        )


def test_build_leader_adapter_is_fail_closed_when_leader_code_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    import builtins

    real_import = builtins.__import__

    def deny_leader_modules(name: str, *args: object, **kwargs: object) -> object:
        if name in {
            "app.experiments.stage08_adapter",
            "app.core.cost_guard",
        }:
            raise ModuleNotFoundError("offline test: leader module absent", name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", deny_leader_modules)
    with pytest.raises(RealAdapterUnavailableError, match="尚不可导入"):
        build_leader_adapter(
            _plan(export_path, tmp_path),
            repo_root=tmp_path,
            output_dir=tmp_path / "output",
        )
    assert not (tmp_path / "output" / "runtime-isolated").exists()


def test_build_leader_adapter_injects_independent_budget_and_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    captured: dict[str, object] = {}

    class FakeBudget:
        def __init__(self, **kwargs: object) -> None:
            captured["budget"] = kwargs

    class FakeZeroBudget:
        pass

    class FakeGuard:
        def __init__(self, **kwargs: object) -> None:
            captured["guard"] = kwargs

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured["client"] = kwargs
            captured["client_instance"] = self

    class FakeProvider:
        def __init__(self, **kwargs: object) -> None:
            captured["provider"] = kwargs

    class FakeStore:
        def __init__(self, **kwargs: object) -> None:
            captured["store"] = kwargs

    class FakeAdapter:
        adapter_id = "leader-stage08-real-v1"
        synthetic_test_only = False

        def __init__(self, **kwargs: object) -> None:
            captured["adapter"] = kwargs

    fake_modules = {
        "app.core.budget": types.SimpleNamespace(ZeroBudget=FakeZeroBudget),
        "app.core.budget_store": types.SimpleNamespace(SqliteBatchBudget=FakeBudget),
        "app.core.cost_guard": types.SimpleNamespace(Stage08CostGuard=FakeGuard),
        "app.experiments.stage08_adapter": types.SimpleNamespace(
            LeaderStage08Adapter=FakeAdapter
        ),
        "app.llm.deepseek_client": types.SimpleNamespace(DeepSeekClient=FakeClient),
        "app.rag.embedding.ollama_provider": types.SimpleNamespace(
            OllamaEmbeddingProvider=FakeProvider
        ),
        "app.rag.indexing.store": types.SimpleNamespace(ChromaVectorStore=FakeStore),
    }
    for name, module in fake_modules.items():
        monkeypatch.setitem(sys.modules, name, module)  # type: ignore[arg-type]

    output = tmp_path / "output"
    plan = _plan(export_path, tmp_path)
    adapter = build_leader_adapter(plan, repo_root=tmp_path, output_dir=output)
    assert isinstance(adapter, FakeAdapter)

    budget = captured["budget"]
    guard = captured["guard"]
    client = captured["client"]
    adapter_args = captured["adapter"]
    assert isinstance(budget, dict) and isinstance(guard, dict)
    assert isinstance(client, dict) and isinstance(adapter_args, dict)
    assert budget["batch_id"] == "offline-test-batch"
    assert budget["state_file"] == Path(plan["budget"]["state_file"])
    assert guard["state_file"] == output / "cost_guard.sqlite3"
    assert guard["max_cost_cny"] == 10.0
    assert guard["max_input_tokens_per_call"] == 20000
    assert client["batch_budget"] is not None
    assert client["cost_guard"] is not None
    adapter_deps = adapter_args
    assert adapter_deps["client"] is captured["client_instance"]
    assert Path(str(adapter_deps["runtime_export_path"])) == export_path
    assert str(adapter_deps["session_factory"]).startswith("<function")
    assert captured["store"]["persist_dir"] == output / "runtime-isolated" / "chroma"
    assert captured["provider"]["model"] == "qwen3-embedding:0.6b"


@pytest.mark.parametrize(
    "experiment_id", ["exp1_vector_hybrid", "exp3_retrieval_vs_cross_semester_trace"]
)
def test_zero_llm_experiments_get_zero_budget_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    experiment_id: str,
) -> None:
    """D6: zero-LLM experiments must never construct paid budgets/guards."""
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    captured: dict[str, object] = {}

    class FakeBudget:
        def __init__(self, **kwargs: object) -> None:
            captured["budget"] = kwargs

    class FakeGuard:
        def __init__(self, **kwargs: object) -> None:
            captured["guard"] = kwargs

    class FakeZeroBudget:
        pass

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured["client"] = kwargs
            captured["client_instance"] = self

    class FakeProvider:
        def __init__(self, **kwargs: object) -> None:
            captured["provider"] = kwargs

    class FakeStore:
        def __init__(self, **kwargs: object) -> None:
            captured["store"] = kwargs

    class FakeAdapter:
        adapter_id = "leader-stage08-real-v1"
        synthetic_test_only = False

        def __init__(self, **kwargs: object) -> None:
            captured["adapter"] = kwargs

    fake_modules = {
        "app.core.budget": types.SimpleNamespace(ZeroBudget=FakeZeroBudget),
        "app.core.budget_store": types.SimpleNamespace(SqliteBatchBudget=FakeBudget),
        "app.core.cost_guard": types.SimpleNamespace(Stage08CostGuard=FakeGuard),
        "app.experiments.stage08_adapter": types.SimpleNamespace(
            LeaderStage08Adapter=FakeAdapter
        ),
        "app.llm.deepseek_client": types.SimpleNamespace(DeepSeekClient=FakeClient),
        "app.rag.embedding.ollama_provider": types.SimpleNamespace(
            OllamaEmbeddingProvider=FakeProvider
        ),
        "app.rag.indexing.store": types.SimpleNamespace(ChromaVectorStore=FakeStore),
    }
    for name, module in fake_modules.items():
        monkeypatch.setitem(sys.modules, name, module)  # type: ignore[arg-type]

    plan = _plan(export_path, tmp_path)
    plan["experiment_id"] = experiment_id
    plan["budget"].update({"max_calls": 1, "max_http_calls": 0, "max_cost_cny": 0.05})
    adapter = build_leader_adapter(
        plan, repo_root=tmp_path, output_dir=tmp_path / "output"
    )
    assert isinstance(adapter, FakeAdapter)
    assert "budget" not in captured
    assert "guard" not in captured
    client_kwargs = captured["client"]
    assert isinstance(client_kwargs, dict)
    assert isinstance(client_kwargs.get("budget"), FakeZeroBudget)
    assert client_kwargs.get("batch_budget") is None
    assert client_kwargs.get("cost_guard") is None
    assert captured["adapter"]["client"] is captured["client_instance"]


def test_zero_llm_experiment_rejects_nonzero_http_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    plan = _plan(export_path, tmp_path)
    plan["experiment_id"] = "exp1_vector_hybrid"
    plan["budget"].update({"max_calls": 1, "max_http_calls": 1, "max_cost_cny": 0.05})
    with pytest.raises(RealAdapterUnavailableError, match="max_http_calls=0"):
        build_leader_adapter(plan, repo_root=tmp_path, output_dir=tmp_path / "output")


def test_prepare_isolated_runtime_allows_reuse_after_expected_runtime_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    plan = _plan(export_path, tmp_path)
    output = tmp_path / "output"

    isolated, _ = prepare_isolated_runtime(plan, output_dir=output)
    # Chroma mutates its on-disk segment/length metadata during normal use.
    chroma_file = isolated / "chroma" / "segment.bin"
    chroma_file.write_bytes(chroma_file.read_bytes() + b"runtime-write")

    # Resume builds a fresh adapter in the same output dir; it must reuse the
    # marker-bound isolated runtime rather than reject the now-mutated hashes.
    again, again_export = prepare_isolated_runtime(plan, output_dir=output)
    assert again == isolated
    assert again_export["collection"] == "xuemai_offline_fixture"
    assert chroma_file.read_bytes().endswith(b"runtime-write")
    identity = json.loads(
        (output / ".runtime-isolated-identity.json").read_text(encoding="utf-8")
    )
    assert identity["schema_version"] == "stage08-runtime-isolation-identity-v2"

    # Without the marker, a used/mutated directory must fail closed.
    identity_file = output / ".runtime-isolated-identity.json"
    identity_file.unlink()
    with pytest.raises(RealAdapterUnavailableError, match="指纹不一致"):
        prepare_isolated_runtime(plan, output_dir=output)


def test_prepare_isolated_runtime_reuse_still_rejects_missing_member_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, export_path = _runtime_fixture(tmp_path)
    monkeypatch.setenv(RUNTIME_SOURCE_ENV, str(source))
    plan = _plan(export_path, tmp_path)
    output = tmp_path / "output"
    isolated, _ = prepare_isolated_runtime(plan, output_dir=output)
    (isolated / "chroma" / "segment.bin").unlink()
    with pytest.raises(RealAdapterUnavailableError, match="缺少文件"):
        prepare_isolated_runtime(plan, output_dir=output)
