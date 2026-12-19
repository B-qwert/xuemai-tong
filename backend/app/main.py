"""FastAPI 应用入口。

当前目标：最小可运行骨架（阶段五已完成 AI 技术验证）。
- 应用初始化、CORS、日志、生命周期
- 健康检查接口（与 OpenAPI 契约一致）
- 启动自检（配置层面提示）

**未实现**：数据库表、文档入库、RAG 业务路由、智能体业务路由、知识图谱、认证。
（阶段五已在 `app/rag/` 与 `app/agent/` 完成技术验证原型，尚未接入 API。）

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
from app.core.logging import get_logger, setup_logging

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
    """应用生命周期。

    启动：初始化日志、打印配置、（阶段五）启动恢复。
    关闭：释放资源（阶段五补充）。
    """
    setup_logging(to_file=False)
    logger.info("=" * 60)
    logger.info("%s v%s 启动中", settings.APP_NAME, settings.APP_VERSION)
    logger.info("环境: %s | 配置监听: %s:%s", settings.APP_ENV, settings.HOST, settings.PORT)
    logger.info("=" * 60)

    _log_startup_config()

    if settings.STARTUP_RECOVERY_ENABLED:
        # 数据库表尚未创建，跳过恢复逻辑
        logger.info("启动恢复已启用（无数据库表，跳过实际清理）")

    yield

    logger.info("%s 已关闭", settings.APP_NAME)


def create_app() -> FastAPI:
    """创建 FastAPI 应用实例（工厂函数，便于测试）。"""
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "学脉通——跨学期个人资料的RAG知识脉络引擎\n\n"
            "**当前阶段**：阶段五 AI 技术验证已完成，业务功能待开发。\n"
            "业务功能（入库、检索、智能体、图谱）尚未实现。"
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
        )
    elif "*" in origins:
        logger.warning("检测到 CORS 通配符，已拒绝启用 CORS 中间件（安全优先）")

    # 业务路由
    application.include_router(api_router, prefix=settings.API_PREFIX)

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
