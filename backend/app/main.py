"""FastAPI 应用入口。

当前阶段（阶段六）：核心后端业务基础设施已实现。
- 应用初始化、CORS、日志、生命周期
- 数据库基础设施（18 张表、外键、WAL 探测、幂等初始化）
- 本地单用户与数据归属隔离
- 学期 / 课程管理 API
- 资料管理与安全上传（PDF/DOCX/MD/TXT）
- 处理任务状态机与重启恢复
- 健康检查、统计概览、配置状态（脱敏）

**尚未实现**（阶段六明确不做，契约已定义）：
RAG 检索 API、智能体问答（SSE）、会话管理、引用查询、知识图谱、
版本对比、认证。

★ 启动方式：
    推荐使用统一入口 `python -m app.launch`，它在调用 uvicorn 之前
    校验监听地址，非回环地址且未授权时**拒绝启动**。
    直接用 `uvicorn app.main:app --host 0.0.0.0` 会绕过该保护，
    因此文档中不推荐这种写法。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import get_logger, setup_logging
from app.core.middleware import RequestContextMiddleware
from app.core.startup import run_startup_checks

logger = get_logger(__name__)


def _log_startup_config() -> None:
    """启动自检：打印配置状态（不做监听地址校验）。

    监听地址的**强制校验**在 `app.launch.validate_binding` 中完成，
    因为应用内部无法得知 uvicorn 实际绑定的地址，在此检查是形式化的。
    """
    if not settings.has_deepseek_key:
        logger.info("未配置 DEEPSEEK_API_KEY：LLM 功能不可用，其余功能正常。")

    logger.info(
        "Embedding provider=%s model=%s（健康检查不执行推理）",
        settings.EMBEDDING_PROVIDER,
        settings.EMBEDDING_MODEL,
    )

    if settings.ALLOW_LAN_ACCESS:
        logger.warning(
            "ALLOW_LAN_ACCESS=true：已授权监听非回环地址。本系统无登录认证，请确认网络环境可信。"
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期：启动自检 + 关闭清理。

    ★ 数据库初始化失败会**抛异常阻止启动**——带着损坏的库运行
      只会产生更多脏数据，且问题会更晚暴露。
    """
    setup_logging(to_file=False)
    logger.info("=" * 60)
    logger.info("%s v%s 启动中", settings.APP_NAME, settings.APP_VERSION)
    logger.info("环境: %s | 配置监听: %s:%s", settings.APP_ENV, settings.HOST, settings.PORT)
    logger.info("=" * 60)

    _log_startup_config()

    report = run_startup_checks()
    app.state.startup_report = report
    logger.info(
        "启动自检完成：表 %d 张、缺表 %d、缺列 %d、中断任务 %d、临时文件清理 %d",
        len(report.schema.existing_tables),
        len(report.schema.missing_tables),
        len(report.schema.missing_columns),
        report.interrupted_tasks,
        report.cleaned_temp_files,
    )

    # ★ 阶段六：启动内置任务执行器（单进程，无外部依赖）
    #   必须在启动自检（含中断任务恢复）**之后**启动，
    #   否则会把上次遗留的 running 任务当成活跃任务。
    from app.services.task_worker import start_worker, stop_worker

    worker = start_worker()
    app.state.task_worker = worker

    yield

    # 关闭：先停 worker（不再领取新任务），再释放数据库连接池
    try:
        stop_worker()
    except Exception:
        logger.exception("停止任务执行器时出错")

    # 关闭：释放数据库连接池
    from app.core.database import reset_engine

    reset_engine()
    logger.info("%s 已关闭", settings.APP_NAME)


def create_app() -> FastAPI:
    """创建 FastAPI 应用实例（工厂函数，便于测试）。"""
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "学脉通——跨学期个人资料的RAG知识脉络引擎\n\n"
            "**当前阶段**：阶段六核心后端开发中。\n"
            "已实现：数据库基础设施、本地用户隔离、学期/课程管理、"
            "资料管理与安全上传、处理任务状态机。\n"
            "未实现：检索、问答（SSE）、会话、引用、知识图谱、版本对比、认证。"
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    # CORS：仅白名单，禁止通配符。
    # ★ CORS 只影响浏览器跨源读取策略，**不是身份认证**，
    #   也不能阻止非浏览器客户端直接访问接口。
    origins = settings.cors_origin_list
    if origins and "*" not in origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID", "X-Process-Time-Ms"],
        )
    elif "*" in origins:
        logger.warning("检测到 CORS 通配符，已拒绝启用 CORS 中间件（安全优先）")

    # ★ 顺序：RequestContextMiddleware 必须在外层，
    #   这样异常处理器里 get_request_id() 才能拿到正确值。
    application.add_middleware(RequestContextMiddleware)

    register_exception_handlers(application)

    # 业务路由
    application.include_router(api_router, prefix=settings.API_PREFIX)

    # R7 FR-KGP-05: production judge boundary uses the existing budgeted
    # DeepSeekClient. Its default ZeroBudget rejects before reading a key or
    # sending HTTP; tests/future authorised runs inject a judge explicitly.
    from app.knowledge_graph.dependency_semantics import DeepSeekDependencyJudge

    application.state.dependency_judge = DeepSeekDependencyJudge()

    @application.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        """根路径：返回项目标识与服务入口。"""
        return {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "docs": "/docs",
            "health": f"{settings.API_PREFIX}/health",
        }

    return application


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    # 统一走安全启动入口，避免直接 uvicorn.run 绕过监听地址校验
    from app.launch import main as launch_main

    raise SystemExit(launch_main())
