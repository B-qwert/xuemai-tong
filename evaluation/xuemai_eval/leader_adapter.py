"""成员 B 到队长 A ``LeaderStage08Adapter`` 的接线层（默认失败关闭）。

真实实验的请求仍只走 A 的统一预算/费用守卫/DeepSeekClient；本模块只做
三件事：复制一份可写的隔离 runtime、构造读 Session/向量库/Embedding
依赖、把独立批次预算与 ``Stage08CostGuard`` 注入 A 的适配器。exp1/exp3
为零 LLM 实验，只注入 ``ZeroBudget`` 客户端，禁止任何模型/HTTP 调用。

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
ZERO_LLM_EXPERIMENTS = frozenset(
    {"exp1_vector_hybrid", "exp3_retrieval_vs_cross_semester_trace"}
)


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


def _validate_runtime_content(
    runtime_dir: Path, plan: dict[str, Any], export: dict[str, Any]
) -> dict[str, Any] | None:
    """Validate real SQLite/Chroma content and vector digests for an actual runtime.

    Placeholder unit fixtures without a runtime mapping/index build id only use
    file inventory checks. Real runtime exports always validate content.
    """
    mapping_value = plan.get("mapping_path")
    if not export.get("index_build_id") or not mapping_value:
        return None
    mapping_path = Path(str(mapping_value))
    if not mapping_path.is_file():
        raise RealAdapterUnavailableError("隔离 runtime 完整性校验缺少 mapping_path")
    expected_mapping_sha = export.get("runtime_chunk_map_sha256")
    if isinstance(expected_mapping_sha, str):
        actual_mapping_sha = _sha256_file(mapping_path)
        if actual_mapping_sha != expected_mapping_sha:
            raise RealAdapterUnavailableError(
                "runtime chunk mapping SHA 与 runtime_export 不一致"
            )
    try:
        mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RealAdapterUnavailableError(f"无法读取 runtime mapping: {exc}") from exc
    backend = str((Path(__file__).resolve().parents[2] / "backend").resolve())
    if backend not in sys.path:
        sys.path.insert(0, backend)
    try:
        from app.rag.indexing.store import ChromaVectorStore
        from app.services.runtime_binding import validate_runtime_content
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        engine = create_engine(
            "sqlite:///" + (runtime_dir / "runtime.sqlite3").resolve().as_posix(),
            connect_args={"check_same_thread": False},
            future=True,
        )
        store = ChromaVectorStore(
            persist_dir=runtime_dir / "chroma",
            collection_name=str(export.get("collection")),
        )
        try:
            with Session(engine) as session:
                report = validate_runtime_content(
                    session, store, mapping=mapping, export=export
                )
        finally:
            store.close()
            engine.dispose()
        return report
    except RealAdapterUnavailableError:
        raise
    except Exception as exc:
        raise RealAdapterUnavailableError(
            f"隔离 runtime 内容完整性校验失败: {type(exc).__name__}: {exc}"
        ) from exc


def prepare_isolated_runtime(
    plan: dict[str, Any], *, output_dir: Path
) -> tuple[Path, dict[str, Any]]:
    """Copy an isolated runtime and verify file, DB, collection, metadata and vector integrity."""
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
    identity_path = output_dir / ".runtime-isolated-identity.json"
    export_sha = _sha256_file(export_path)
    content_required = bool(export.get("index_build_id") and plan.get("mapping_path"))

    def _identity_for(content: dict[str, Any] | None) -> dict[str, Any]:
        result: dict[str, Any] = {
            "schema_version": "stage08-runtime-isolation-identity-v2",
            "runtime_export_sha256": export_sha,
            "runtime_files_sha256": expected,
        }
        if content is not None:
            result["vector_content_sha256_by_chunk_id"] = content[
                "vector_content_sha256_by_chunk_id"
            ]
            result["vector_content_fingerprint_sha256"] = content[
                "vector_content_fingerprint_sha256"
            ]
        return result

    def _verify_reused_content(marker: dict[str, Any]) -> None:
        if not content_required:
            return
        content = _validate_runtime_content(target, plan, export)
        if content is None:
            raise RealAdapterUnavailableError("隔离 runtime 缺少内容完整性结果")
        marker_fp = marker.get("vector_content_fingerprint_sha256")
        marker_map = marker.get("vector_content_sha256_by_chunk_id")
        if (
            marker_fp != content["vector_content_fingerprint_sha256"]
            or marker_map != content["vector_content_sha256_by_chunk_id"]
        ):
            raise RealAdapterUnavailableError(
                "隔离 runtime 向量内容指纹与首次隔离身份不一致"
            )

    if target.exists():
        # A resumed run reuses the SAME isolated runtime directory. Chroma is
        # expected to rewrite its on-disk metadata after a query (e.g.
        # length.bin), so only its subtree is exempt from the original hash
        # equality check. Reuse is allowed only when the isolated directory was
        # created by this function for this exact export identity, every
        # original file still exists, the marker is intact, and all non-Chroma
        # files (including runtime.sqlite3 and originals) still match. A
        # pre-existing/tampered directory without a matching marker follows the
        # strict original-inventory equality check below.
        reusable = False
        if identity_path.is_file():
            try:
                marker = json.loads(identity_path.read_text(encoding="utf-8"))
                reusable = (
                    marker.get("schema_version")
                    == "stage08-runtime-isolation-identity-v2"
                    and marker.get("runtime_export_sha256") == export_sha
                    and marker.get("runtime_files_sha256") == expected
                )
            except (OSError, ValueError):
                reusable = False
        if reusable:
            for relative in expected:
                candidate = _relative_target(target, relative)
                if not candidate.is_file():
                    raise RealAdapterUnavailableError(
                        f"隔离 runtime 缺少文件: {relative}"
                    )
                # Chroma legitimately rewrites its own files during queries
                # (e.g. length.bin). All non-Chroma files, including
                # runtime.sqlite3 and stored originals, must still match the
                # original snapshot; tampering remains fail-closed.
                if not relative.startswith("chroma/"):
                    actual = _sha256_file(candidate)
                    if actual != expected[relative]:
                        raise RealAdapterUnavailableError(
                            f"隔离 runtime 文件指纹不一致: {relative} "
                            f"expected={expected[relative]} actual={actual}"
                        )
            _verify_reused_content(marker)
            return target, export
        _verify_inventory(target, expected)
        content = (
            _validate_runtime_content(target, plan, export)
            if content_required
            else None
        )
        identity_path.write_text(
            json.dumps(_identity_for(content), ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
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
        staging.replace(target)
        try:
            staged_content = (
                _validate_runtime_content(target, plan, export)
                if content_required
                else None
            )
        except Exception:
            # Validation opened the isolated Chroma/SQLite copy; never leave an
            # unvalidated target behind. The source and original are untouched.
            shutil.rmtree(target, ignore_errors=True)
            raise
        identity_path.write_text(
            json.dumps(
                _identity_for(staged_content), ensure_ascii=False, sort_keys=True
            ),
            encoding="utf-8",
        )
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
        from app.llm.deepseek_client import DeepSeekClient, ZeroCallClient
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
        if str(plan.get("experiment_id") or "") in ZERO_LLM_EXPERIMENTS:
            # exp1/exp3 have no model call sites. Do not construct a paid
            # SqliteBatchBudget/Stage08CostGuard with a positive "sentinel"
            # quota: hand the adapter an immutable deny-all ZeroCallClient.
            # It is deliberately not a DeepSeekClient subclass, so the agent's
            # _ForwardTaskBudget replacement branch cannot overwrite its
            # budget. Every chat/stream entry then raises CallNotAuthorizedError
            # before API-key access or HTTP, even if a future code path
            # accidentally calls a planner/answer model.
            if budget_plan.get("max_http_calls") != 0:
                raise RealAdapterUnavailableError(
                    "零LLM实验必须锁定 budget.max_http_calls=0，拒绝构造真实付费客户端"
                )
            client = ZeroCallClient()
        else:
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
