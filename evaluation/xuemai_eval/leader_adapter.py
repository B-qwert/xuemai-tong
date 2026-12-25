"""成员 B 到队长 A ``LeaderStage08Adapter`` 的接线层（默认失败关闭）。

真实实验的请求仍只走 A 的统一预算/费用守卫/DeepSeekClient；本模块只做
三件事：复制一份可写的隔离 runtime、构造读 Session/向量库/Embedding
依赖、把独立批次预算与 ``Stage08CostGuard`` 注入 A 的适配器。

当前代码库未包含 A 的 ``app.experiments.stage08_adapter`` 与
``app.core.cost_guard`` 时，构造会明确失败，绝不退化为离线/合成实现。
本模块不读取任何 API Key，也不自行发起 HTTP 请求。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

RUNTIME_SOURCE_ENV = "XUEMAI_STAGE08_RUNTIME_DIR"


class RealAdapterUnavailableError(RuntimeError):
    """A 的真实适配器/成本守卫/隔离 runtime 尚未就绪。"""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_target(root: Path, relative: str) -> Path:
    posix = PurePosixPath(relative)
    if posix.is_absolute() or ".." in posix.parts or not posix.parts:
        raise RealAdapterUnavailableError(
            f"runtime_export 含非法相对路径: {relative!r}"
        )
    if any(":" in part for part in posix.parts):
        raise RealAdapterUnavailableError(
            f"runtime_export 含非法相对路径: {relative!r}"
        )
    return root.joinpath(*posix.parts)


def _verify_inventory(root: Path, expected: dict[str, Any]) -> None:
    for relative, wanted in expected.items():
        if not isinstance(relative, str) or not isinstance(wanted, str):
            raise RealAdapterUnavailableError(
                "runtime_files_sha256 必须是 path->sha256 字符串映射"
            )
        candidate = _relative_target(root, relative)
        if not candidate.is_file():
            raise RealAdapterUnavailableError(f"隔离 runtime 缺少文件: {relative}")
        actual = _sha256_file(candidate)
        if actual != wanted:
            raise RealAdapterUnavailableError(
                f"隔离 runtime 文件指纹不一致: {relative} expected={wanted} actual={actual}"
            )


def _runtime_source(plan: dict[str, Any]) -> Path:
    raw = os.environ.get(RUNTIME_SOURCE_ENV)
    if raw:
        source = Path(raw).expanduser()
        if source.is_file():
            source = source.parent
        if (source / "runtime.sqlite3").is_file():
            return source.resolve()
        raise RealAdapterUnavailableError(
            f"{RUNTIME_SOURCE_ENV} 未指向含 runtime.sqlite3 的 runtime 根目录"
        )
    export_path = Path(str(plan.get("runtime_export") or ""))
    if export_path.is_file() and (export_path.parent / "runtime.sqlite3").is_file():
        return export_path.parent.resolve()
    raise RealAdapterUnavailableError(
        "未找到可复制的 runtime：请把环境变量 "
        f"{RUNTIME_SOURCE_ENV} 指向只读原 runtime 根（含 runtime.sqlite3/chroma/storage），"
        "或提供与 runtime_export 同目录的 runtime 文件"
    )


def prepare_isolated_runtime(
    plan: dict[str, Any], *, output_dir: Path
) -> tuple[Path, dict[str, Any]]:
    """把 runtime_files_sha256 列出的文件复制到输出目录并逐文件校验。"""
    export_path = Path(str(plan.get("runtime_export") or ""))
    try:
        export = json.loads(export_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RealAdapterUnavailableError(f"无法读取 runtime_export: {exc}") from exc
    if (
        export.get("schema_version") != "stage08-runtime-state-v1"
        or export.get("read_only") is not True
        or export.get("provenance") != "real_runtime"
        or export.get("synthetic_test_only") is not False
    ):
        raise RealAdapterUnavailableError(
            "runtime_export 身份字段不符合 stage08-runtime-state-v1"
        )
    expected = export.get("runtime_files_sha256")
    if not isinstance(expected, dict) or not expected:
        raise RealAdapterUnavailableError("runtime_export 缺 runtime_files_sha256 清单")
    source = _runtime_source(plan)
    target = output_dir / "runtime-isolated"
    if target.exists():
        _verify_inventory(target, expected)
        return target, export
    _verify_inventory(source, expected)
    staging = output_dir / f".runtime-isolated.tmp-{uuid.uuid4().hex}"
    try:
        staging.mkdir(parents=True, exist_ok=False)
        for relative in expected:
            destination = _relative_target(staging, relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_relative_target(source, relative), destination)
        _verify_inventory(staging, expected)
        os.replace(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target, export


def build_leader_adapter(
    plan: dict[str, Any], *, repo_root: Path, output_dir: Path
) -> Any:
    """构造 A 的真实适配器并注入独立预算；任何缺件都失败关闭。"""
    if plan.get("mode") != "real":
        raise RealAdapterUnavailableError("只能为 real 模式构造队长 A 的真实适配器")
    backend = str((repo_root / "backend").resolve())
    if backend not in sys.path:
        sys.path.insert(0, backend)
    try:
        from app.core.budget_store import SqliteBatchBudget
        from app.core.cost_guard import Stage08CostGuard
        from app.experiments.stage08_adapter import LeaderStage08Adapter
        from app.llm.deepseek_client import DeepSeekClient
        from app.rag.embedding.ollama_provider import OllamaEmbeddingProvider
        from app.rag.indexing.store import ChromaVectorStore
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
    except Exception as exc:
        raise RealAdapterUnavailableError(
            f"队长 A 的真实适配器/成本守卫尚不可导入: {type(exc).__name__}: {exc}"
        ) from exc

    runtime_dir, export = prepare_isolated_runtime(plan, output_dir=output_dir)
    budget_plan = plan.get("budget")
    if not isinstance(budget_plan, dict):
        raise RealAdapterUnavailableError("real 模式缺独立 budget 对象")
    try:
        database_uri = (
            "sqlite:///" + (runtime_dir / "runtime.sqlite3").resolve().as_posix()
        )
        engine = create_engine(
            database_uri,
            connect_args={"check_same_thread": False},
            future=True,
        )
        session_local = sessionmaker(bind=engine, expire_on_commit=False, future=True)

        def session_factory() -> Any:
            return session_local()

        embedding = export.get("embedding") or {}
        provider = OllamaEmbeddingProvider(model=str(embedding.get("model")))
        store = ChromaVectorStore(
            persist_dir=runtime_dir / "chroma",
            collection_name=str(export.get("collection")),
        )
        # 独立批次原子预算：只供本轮 adapter 的 DeepSeekClient 使用；
        # 不复用阶段七的任何 state_file。
        batch = SqliteBatchBudget(
            batch_id=str(budget_plan["batch_id"]),
            max_calls=int(budget_plan["max_calls"]),
            state_file=Path(str(budget_plan["state_file"])),
        )
        guard = Stage08CostGuard(
            state_file=output_dir / "cost_guard.sqlite3",
            batch_id=str(budget_plan["batch_id"]),
            max_cost_cny=float(budget_plan["max_cost_cny"]),
            max_input_tokens_per_call=int(budget_plan["max_input_tokens_per_call"]),
        )
        client = DeepSeekClient(batch_budget=batch, cost_guard=guard)
        mapping = plan.get("mapping_path")
        adapter = LeaderStage08Adapter(
            session_factory=session_factory,
            provider=provider,
            store=store,
            client=client,
            runtime_export_path=Path(str(plan["runtime_export"])),
            mapping_path=Path(str(mapping)) if mapping else None,
        )
    except RealAdapterUnavailableError:
        raise
    except Exception as exc:
        raise RealAdapterUnavailableError(
            f"构造队长 A 真实适配器/独立预算失败: {type(exc).__name__}: {exc}"
        ) from exc
    if (
        getattr(adapter, "adapter_id", None) != "leader-stage08-real-v1"
        or getattr(adapter, "synthetic_test_only", True) is not False
    ):
        raise RealAdapterUnavailableError("A 适配器身份/合成标志不符合共享契约")
    return adapter
