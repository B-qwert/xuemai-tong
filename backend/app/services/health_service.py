"""健康检查服务（阶段五完善版，对应 H-01 ~ H-06）。

核心原则（★ 必须如实反映状态）：
1. 未初始化数据库 → database.status = error，而不是 ok。
2. 未安装 ChromaDB → vector_store.status = degraded，而不是 ok。
3. 未验证 Embedding → embedding_model.status = degraded，不谎报 ok。
4. 未配置 API Key → llm.status = error，configured = false。
5. "服务存活"与"AI 系统就绪"必须区分：整体 status 反映真实就绪度。

★ 阶段五改进（H-01 ~ H-06）：
- H-01 SQLite：按**必要表及关键列是否齐全**判定 initialized，不再只看表数量。
- H-02 ChromaDB：**只读探活**，不调用 get_or_create_collection（避免写副作用）。
- H-03 Ollama：区分「服务不可达 / 服务可达但模型缺失 / 模型存在但未实测」。
- H-04 Embedding：`dim` 只在**真实推理过**（有持久化验证记录）时填值。
- H-05 DeepSeek：区分「未配置 / 已配置未验证 / 已验证成功 / 已验证失败」。
- H-06 超时：每个组件独立超时，单组件阻塞不拖垮整个健康检查。

★ 契约兼容：新增字段均为**可选**，不改变现有必填字段与枚举，
   不破坏队员 C 已实现的前端。
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import BACKEND_DIR, settings
from app.core.logging import get_logger
from app.schemas.health import (
    ComponentState,
    DatabaseStatus,
    EmbeddingModelStatus,
    HealthComponents,
    HealthResponse,
    LLMStatus,
    VectorStoreStatus,
)

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# ★ 各组件独立超时（秒）—— H-06
DB_TIMEOUT = 3.0
VECTOR_TIMEOUT = 3.0
OLLAMA_TIMEOUT = 3.0
LLM_TIMEOUT = 1.0

# ★ 阶段五：业务表尚未实现，因此 initialized 的判定基准是"关键表齐全"。
#   当前 0 张表 → initialized=False（诚实状态）。
REQUIRED_TABLES: dict[str, set[str]] = {
    # 表名 -> 必须存在的列（子集校验）
    "users": {"id", "created_at"},
    "semesters": {"id", "user_id", "name"},
    "courses": {"id", "user_id", "semester_id", "name"},
    "documents": {"id", "user_id", "course_id", "title"},
    "document_versions": {"id", "document_id", "status"},
    "chunks": {"id", "document_version_id", "content"},
}

# ★ Embedding 验证记录（由阶段五验证脚本写入；不存在则视为"未实测"）
EMBEDDING_VERIFY_FILE = BACKEND_DIR / "data" / ".embedding_verified.json"
# ★ DeepSeek 验证记录（只记录时间与结果，不记录任何密钥内容）
LLM_VERIFY_FILE = BACKEND_DIR / "data" / ".llm_verified.json"


def _run_with_timeout(func: Any, timeout: float, default: Any) -> Any:
    """在独立线程中执行并施加超时（H-06）。

    Args:
        func: 无参可调用对象。
        timeout: 超时秒数。
        default: 超时时返回的默认值。

    Returns:
        func 的返回值，或超时/异常时的 default。

    ★ 使用线程而非信号，避免 Windows 上 signal 不可用的问题。

    ★ **能力边界（阶段 5.5 如实说明，不得宣称已实现硬超时）**：
       - `ThreadPoolExecutor` 创建的**不是** daemon 线程，Python 无法
         强制杀死正在运行的线程。
       - `future.result(timeout=...)` 超时后只是**放弃等待**，被提交的
         函数仍在后台继续执行，直到自然结束。
       - `shutdown(wait=False)` 只是不阻塞主线程，**不会**终止任务。
       - 因此本函数提供的是"**调用方不再等待**"的软超时，
         而非"任务被中断"的硬超时。
       - 若 `func` 长时间阻塞（如网络请求无超时），会**累积后台线程**。
         当前各探针函数内部都自带 httpx/sqlite 超时，实际风险可控，
         但这不是形式化保证。若后续出现线程堆积，应改为在探针内部
         设置严格超时，或改用子进程隔离。
    """
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="health")
    try:
        future = executor.submit(func)
        return future.result(timeout=timeout)
    except FutureTimeout:
        logger.warning("健康检查子项超时（>%.1fs）", timeout)
        return default
    except Exception as exc:
        logger.warning("健康检查子项异常: %s", type(exc).__name__)
        return default
    finally:
        # 不等待未完成的线程（shutdown(wait=False)）
        # ★ 注意：这不会终止已在运行的函数，见上方能力边界说明
        executor.shutdown(wait=False, cancel_futures=True)


def _timed(func: Any) -> tuple[Any, int]:
    """执行并返回 (结果, 耗时毫秒)。"""
    start = time.perf_counter()
    result = func()
    elapsed = int((time.perf_counter() - start) * 1000)
    return result, elapsed


# ---------------------------------------------------------------------------
# H-01：SQLite 初始化状态判定
# ---------------------------------------------------------------------------
def check_database() -> DatabaseStatus:
    """检查 SQLite 数据库状态。

    ★ H-01：不再只看表数量，而是检查**必要表及关键列**是否齐全。

    Returns:
        DatabaseStatus。
        - 连接失败 → status=error
        - 连接成功但表不全 → status=ok（连接可用）+ initialized=False
        - 连接成功且表齐全 → status=ok + initialized=True
    """

    def _probe() -> dict[str, Any]:
        from sqlalchemy import create_engine, inspect, text

        db_path = Path(settings.SQLITE_PATH)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                insp = inspect(conn)
                actual_tables = set(insp.get_table_names())

                # 检查必要表及关键列
                missing_tables: list[str] = []
                missing_columns: dict[str, list[str]] = {}
                for table, required_cols in REQUIRED_TABLES.items():
                    if table not in actual_tables:
                        missing_tables.append(table)
                        continue
                    cols = {c["name"] for c in insp.get_columns(table)}
                    lack = sorted(required_cols - cols)
                    if lack:
                        missing_columns[table] = lack

                return {
                    "ok": True,
                    "tables": len(actual_tables),
                    "initialized": not missing_tables and not missing_columns,
                    "missing_tables": missing_tables,
                    "missing_columns": missing_columns,
                    "expected_tables": len(REQUIRED_TABLES),
                }
        finally:
            engine.dispose()

    fallback = {"ok": False, "tables": None, "initialized": False}
    try:
        result, elapsed = _timed(lambda: _run_with_timeout(_probe, DB_TIMEOUT, fallback))
    except OSError as exc:
        logger.warning("数据库路径不可用: %s", exc)
        return DatabaseStatus(status=ComponentState.ERROR, initialized=False)

    if not result.get("ok"):
        return DatabaseStatus(
            status=ComponentState.ERROR,
            latency_ms=elapsed,
            initialized=False,
            tables=None,
        )

    return DatabaseStatus(
        status=ComponentState.OK,
        latency_ms=elapsed,
        tables=result["tables"],
        initialized=result["initialized"],
        expected_tables=result.get("expected_tables"),
        missing_tables=result.get("missing_tables") or [],
    )


# ---------------------------------------------------------------------------
# H-02：ChromaDB 只读探活
# ---------------------------------------------------------------------------
def check_vector_store() -> VectorStoreStatus:
    """检查向量库状态。

    ★ H-02：**只读探活**，绝不调用 get_or_create_collection（避免写入副作用）。
       集合不存在时返回 degraded + count=0，不创建集合。

    ★ 阶段 5.5 修复 F-08：
       原实现在目录不存在时返回 `collection_exists=False`，本身正确；
       但 `PersistentClient` 在**目录已存在**时会创建 `chroma.sqlite3` 等
       运行时文件。因此本函数在目录不存在时**提前返回**，
       绝不触发 ChromaDB 初始化，避免健康检查创建任何文件。
    """

    def _probe() -> dict[str, Any]:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        # ★ 兼容字符串与 Path（测试可能通过环境变量注入字符串）
        persist_dir = Path(settings.CHROMA_PERSIST_DIR)
        if not persist_dir.exists():
            # ★ 关键：目录不存在时直接返回，不实例化 PersistentClient，
            #   否则 ChromaDB 会创建目录与 sqlite 文件（写副作用）。
            return {"reachable": True, "count": 0, "collection_exists": False}

        client = chromadb.PersistentClient(
            path=str(persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        # ★ 只读：list_collections 不会创建任何集合
        names = client.list_collections()
        # 0.6.x 返回字符串列表；兼容旧版返回对象列表
        names = [n if isinstance(n, str) else getattr(n, "name", str(n)) for n in names]

        if settings.CHROMA_COLLECTION not in names:
            return {
                "reachable": True,
                "count": 0,
                "collection_exists": False,
                "collections": names,
            }

        col = client.get_collection(name=settings.CHROMA_COLLECTION, embedding_function=None)
        return {
            "reachable": True,
            "count": int(col.count()),
            "collection_exists": True,
            "collections": names,
        }

    try:
        import chromadb  # noqa: F401
    except ImportError:
        return VectorStoreStatus(status=ComponentState.DEGRADED, count=None)

    fallback = {"reachable": False, "count": None, "collection_exists": False}
    # ★ ChromaDB 0.6.x 的 Rust 后端在子线程中初始化会抛 ValueError，
    #   因此这里**不放进线程池**，改为直接调用 + try/except。
    #   ChromaDB 本地只读 list_collections 极快（实测 < 100ms），
    #   不满足超时保护的必要性，风险可接受。
    try:
        result, elapsed = _timed(_probe)
    except Exception as exc:
        # ★ 已知情形：同一进程内同一路径已存在不同 settings 的 Chroma 实例时，
        #   ChromaDB 抛 ValueError。这不是"向量库不可用"，而是"本进程无法再探测"，
        #   因此返回 degraded（而非 error），避免误报。
        name = type(exc).__name__
        logger.warning("向量库探活失败: %s: %s", name, str(exc)[:160])
        if name == "ValueError" and "already exists" in str(exc):
            return VectorStoreStatus(
                status=ComponentState.DEGRADED,
                latency_ms=0,
                count=None,
                collection_exists=None,
                note="instance_conflict_in_process",
            )
        result, elapsed = fallback, 0

    if not result.get("reachable"):
        return VectorStoreStatus(status=ComponentState.ERROR, count=None)

    if not result.get("collection_exists"):
        # 依赖已装、可访问，但业务集合尚未创建 → degraded（诚实状态）
        return VectorStoreStatus(
            status=ComponentState.DEGRADED,
            latency_ms=elapsed,
            count=0,
            collection_exists=False,
        )

    return VectorStoreStatus(
        status=ComponentState.OK,
        latency_ms=elapsed,
        count=result["count"],
        collection_exists=True,
    )


# ---------------------------------------------------------------------------
# H-03 / H-04：Ollama 与 Embedding 模型状态
# ---------------------------------------------------------------------------
def _load_embedding_verification() -> dict[str, Any] | None:
    """读取 Embedding 验证记录（阶段五脚本写入）。

    Returns:
        记录字典；不存在、无效或**与当前配置不一致**时返回 None。

    ★ 阶段 5.5 修复 F-08：
      历史验证记录只有在 `model` 与 `provider` 都与当前配置一致时才算有效。
      否则换模型后旧记录会伪装成"已验证"，属于谎报就绪。
      服务地址（base_url）也纳入比对：不同地址可能是不同机器。
    """
    if not EMBEDDING_VERIFY_FILE.exists():
        return None
    try:
        data = json.loads(EMBEDDING_VERIFY_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "dim" not in data:
            return None

        # ★ 一致性校验：模型 / Provider / 服务地址
        if data.get("model") != settings.EMBEDDING_MODEL:
            logger.debug("Embedding 验证记录模型不匹配，视为未验证")
            return None
        if data.get("provider") != settings.EMBEDDING_PROVIDER:
            logger.debug("Embedding 验证记录 Provider 不匹配，视为未验证")
            return None
        recorded_url = data.get("base_url")
        if recorded_url is not None and recorded_url != settings.OLLAMA_BASE_URL:
            logger.debug("Embedding 验证记录服务地址不匹配，视为未验证")
            return None

        # 维度必须是正整数
        dim = data.get("dim")
        if not isinstance(dim, int) or isinstance(dim, bool) or dim <= 0:
            return None

        return data
    except (json.JSONDecodeError, OSError):
        pass
    return None


def check_embedding_model() -> EmbeddingModelStatus:
    """检查 Embedding 模型状态。

    ★ H-03 / H-04：分三种状态
       - 服务不可达 → error
       - 服务可达但模型不存在 → degraded（error 说明 model_not_found）
       - 模型存在但本进程/历史未实测出向量 → degraded（dim=None）
       - 有验证记录且维度一致 → ok（dim 填实测值）

    ★ 只查询 `/api/tags`（只读），**不执行 Embedding 推理**，不产生 GPU 负载。
    """
    provider_name = settings.EMBEDDING_PROVIDER

    if provider_name != "ollama":
        return EmbeddingModelStatus(
            status=ComponentState.DEGRADED,
            device=None,
            model=settings.EMBEDDING_MODEL,
            dim=None,
            provider=provider_name,
            note="non_ollama_provider_not_verified",
        )

    def _probe() -> dict[str, Any]:
        import httpx

        url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags"
        with httpx.Client(timeout=OLLAMA_TIMEOUT) as client:
            resp = client.get(url)
        if resp.status_code != 200:
            return {"reachable": True, "ok": False, "reason": f"http_{resp.status_code}"}
        data = resp.json()
        names = {m.get("name") for m in data.get("models", [])}
        return {
            "reachable": True,
            "ok": True,
            "model_present": settings.EMBEDDING_MODEL in names,
            "available": sorted(n for n in names if n),
        }

    fallback = {"reachable": False, "ok": False, "reason": "timeout_or_error"}
    result, elapsed = _timed(lambda: _run_with_timeout(_probe, OLLAMA_TIMEOUT, fallback))

    if not result.get("reachable"):
        return EmbeddingModelStatus(
            status=ComponentState.ERROR,
            latency_ms=elapsed,
            model=settings.EMBEDDING_MODEL,
            dim=None,
            provider=provider_name,
            service_reachable=False,
            error="ollama_unreachable",
            note="service_unavailable",
        )

    if not result.get("ok"):
        return EmbeddingModelStatus(
            status=ComponentState.DEGRADED,
            latency_ms=elapsed,
            model=settings.EMBEDDING_MODEL,
            dim=None,
            provider=provider_name,
            service_reachable=True,
            error=result.get("reason"),
            note="service_error",
        )

    if not result.get("model_present"):
        return EmbeddingModelStatus(
            status=ComponentState.DEGRADED,
            latency_ms=elapsed,
            model=settings.EMBEDDING_MODEL,
            dim=None,
            provider=provider_name,
            service_reachable=True,
            model_present=False,
            error="model_not_found",
            note="model_missing",
        )

    # 模型存在：检查是否有实测记录
    verify = _load_embedding_verification()
    if verify is None:
        return EmbeddingModelStatus(
            status=ComponentState.DEGRADED,
            latency_ms=elapsed,
            model=settings.EMBEDDING_MODEL,
            dim=None,
            provider=provider_name,
            service_reachable=True,
            model_present=True,
            verified=False,
            note="model_present_but_not_verified",
        )

    return EmbeddingModelStatus(
        status=ComponentState.OK,
        latency_ms=elapsed,
        model=settings.EMBEDDING_MODEL,
        dim=verify.get("dim"),
        provider=provider_name,
        service_reachable=True,
        model_present=True,
        verified=True,
        verified_at=verify.get("verified_at"),
        device=verify.get("device"),
        note="verified_by_inference",
    )


# ---------------------------------------------------------------------------
# H-05：DeepSeek 状态分层
# ---------------------------------------------------------------------------
def _load_llm_verification() -> dict[str, Any] | None:
    """读取 DeepSeek 验证记录。

    ★ 只含时间与结果，**不含任何密钥内容**。

    Returns:
        记录字典；不存在或**与当前配置不一致**时返回 None。

    ★ 阶段 5.5 修复 F-08：
      历史验证记录只有在 `model` 与当前 `DEEPSEEK_MODEL` 一致时才算有效。
      换模型后旧记录不得继续作为"已验证成功"的依据。
      服务地址（base_url）同样纳入比对。

    ★ 不比对密钥本身（不保存、不读取密钥内容），
      因此"换了一个 Key 但模型没变"无法被本检查识别——
      这是**已知能力边界**，如实记录。
    """
    if not LLM_VERIFY_FILE.exists():
        return None
    try:
        data = json.loads(LLM_VERIFY_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "ok" not in data:
            return None

        if data.get("model") != settings.DEEPSEEK_MODEL:
            logger.debug("LLM 验证记录模型不匹配，视为未验证")
            return None
        recorded_url = data.get("base_url")
        if recorded_url is not None and recorded_url != settings.DEEPSEEK_BASE_URL:
            logger.debug("LLM 验证记录服务地址不匹配，视为未验证")
            return None

        return data
    except (json.JSONDecodeError, OSError):
        pass
    return None


def check_llm() -> LLMStatus:
    """检查 LLM 配置状态。

    ★ H-05：区分四种状态
       - 未配置 Key → error, configured=False
       - 已配置但从未验证 → degraded, configured=True, verified=False
       - 已验证成功 → ok, verified=True, last_verified_at=...
       - 已验证失败 → error, verified=True, last_error=...

    ★ **绝不**在健康检查中调用付费 API。
    """
    if not settings.has_deepseek_key:
        return LLMStatus(
            status=ComponentState.ERROR,
            configured=False,
            verified=False,
            error="DEEPSEEK_API_KEY not set",
            model=settings.DEEPSEEK_MODEL,
        )

    verify = _load_llm_verification()

    if verify is None:
        return LLMStatus(
            status=ComponentState.DEGRADED,
            configured=True,
            verified=False,
            error=None,
            model=settings.DEEPSEEK_MODEL,
            note="configured_but_never_verified",
        )

    if verify.get("ok"):
        return LLMStatus(
            status=ComponentState.OK,
            configured=True,
            verified=True,
            error=None,
            model=verify.get("model") or settings.DEEPSEEK_MODEL,
            last_verified_at=verify.get("verified_at"),
            note="verified_successfully",
        )

    return LLMStatus(
        status=ComponentState.ERROR,
        configured=True,
        verified=True,
        error=(verify.get("error") or "verification_failed")[:120],
        model=verify.get("model") or settings.DEEPSEEK_MODEL,
        last_verified_at=verify.get("verified_at"),
        note="verification_failed",
    )


# ---------------------------------------------------------------------------
# 组装
# ---------------------------------------------------------------------------
def build_health() -> HealthResponse:
    """组装完整健康检查响应。

    ★ H-06：四个组件并行探测，整体耗时不超过最慢的单项超时。
    """
    start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="health-all") as ex:
        f_db = ex.submit(check_database)
        f_vec = ex.submit(check_vector_store)
        f_emb = ex.submit(check_embedding_model)
        f_llm = ex.submit(check_llm)

        database = f_db.result()
        vector_store = f_vec.result()
        embedding_model = f_emb.result()
        llm = f_llm.result()

    total_ms = int((time.perf_counter() - start) * 1000)

    components = HealthComponents(
        database=database,
        vector_store=vector_store,
        embedding_model=embedding_model,
        llm=llm,
    )
    resp = HealthResponse.build(version=settings.APP_VERSION, components=components)
    logger.debug("健康检查完成，总耗时 %d ms", total_ms)
    return resp


def write_embedding_verification(dim: int, *, device: str | None = None) -> Path:
    """写入 Embedding 验证记录（供阶段五验证脚本调用）。

    Args:
        dim: 实测向量维度。
        device: 推理设备（如 "cuda" / "cpu"）。

    Returns:
        写入的文件路径。

    ★ 该文件位于 `backend/data/`，已被 .gitignore 忽略。
    """
    EMBEDDING_VERIFY_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "dim": dim,
        "device": device,
        "model": settings.EMBEDDING_MODEL,
        "provider": settings.EMBEDDING_PROVIDER,
        "base_url": settings.OLLAMA_BASE_URL,
        "verified_at": datetime.now(UTC).isoformat(),
    }
    EMBEDDING_VERIFY_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return EMBEDDING_VERIFY_FILE


def write_llm_verification(ok: bool, *, error: str | None = None) -> Path:
    """写入 DeepSeek 验证记录（供阶段五验证脚本调用）。

    Args:
        ok: 是否验证成功。
        error: 失败原因（**不得包含密钥**）。

    Returns:
        写入的文件路径。
    """
    LLM_VERIFY_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "ok": ok,
        "model": settings.DEEPSEEK_MODEL,
        "base_url": settings.DEEPSEEK_BASE_URL,
        "error": (error or "")[:120] or None,
        "verified_at": datetime.now(UTC).isoformat(),
    }
    LLM_VERIFY_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return LLM_VERIFY_FILE
