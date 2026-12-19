"""统一启动入口。

★ 核心安全设计：
1. **本地单用户模式下，未经明确授权不得监听非回环地址**。
2. 监听地址的校验发生在**真正调用 uvicorn.run 之前**，
   而不是依赖应用内部的"形式化检查"——因为应用无法控制
   uvicorn 实际绑定的地址。
3. 拒绝时**抛出异常并退出**，不是只打印警告。

使用方式：
    uv run python -m app.launch           # 读取 .env 的 HOST/PORT
    uv run python -m app.launch --reload  # 开发模式
    uv run python -m app.launch --port 8001

与 Docker 的兼容：
- 容器内需要监听 0.0.0.0（容器有独立网络命名空间）；
- 通过 `--allow-non-loopback` 或 `ALLOW_LAN_ACCESS=true` 显式授权；
- 宿主机端口映射必须写成 `127.0.0.1:8000:8000`（见 docs/architecture/13）。
"""

from __future__ import annotations

import argparse
import ipaddress
import sys

from app.core.config import settings
from app.core.logging import get_logger, setup_logging

logger = get_logger(__name__)

# 被视为"仅本机可访问"的主机名
LOOPBACK_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}


class InsecureBindingError(RuntimeError):
    """监听地址不安全且未获授权。"""


def is_loopback(host: str) -> bool:
    """判断主机是否仅为回环地址。

    Args:
        host: 主机名或 IP 字面量。

    Returns:
        True 表示仅本机可访问（127.0.0.0/8、::1、localhost）。

    Examples:
        >>> is_loopback("127.0.0.1")
        True
        >>> is_loopback("::1")
        True
        >>> is_loopback("localhost")
        True
        >>> is_loopback("0.0.0.0")
        False
        >>> is_loopback("192.168.1.10")
        False
    """
    candidate = (host or "").strip().strip("[]")
    if not candidate:
        return False
    if candidate.lower() in LOOPBACK_HOSTNAMES:
        return True
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        # 非 IP 字面量（如自定义主机名）无法证明是回环，按不安全处理
        return False
    # IPv4 映射的 IPv6（::ffff:127.0.0.1）也视为回环
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped.is_loopback
    return address.is_loopback


def validate_binding(host: str, *, allow_non_loopback: bool) -> None:
    """校验监听地址。

    Args:
        host: 计划监听的地址。
        allow_non_loopback: 是否已显式授权监听非回环地址。

    Raises:
        InsecureBindingError: 监听非回环地址且未获授权。
    """
    if is_loopback(host):
        return

    if allow_non_loopback:
        logger.warning(
            "已授权监听非回环地址 %s。服务将可被其他主机访问，"
            "本系统没有登录认证，任何能访问该端口的人都能读取全部学习资料。",
            host,
        )
        return

    raise InsecureBindingError(
        f"拒绝启动：HOST={host!r} 不是回环地址，且未获授权。\n"
        f"\n"
        f"本系统为本地单用户设计，且【没有登录认证】，"
        f"监听非回环地址会让局域网内任何人读取你的全部学习资料。\n"
        f"\n"
        f"可选做法：\n"
        f"  1. 改回本地访问（推荐）：在 .env 中设置 HOST=127.0.0.1\n"
        f"  2. 确需局域网访问：显式授权\n"
        f"       .env 中设置 ALLOW_LAN_ACCESS=true\n"
        f"       或启动时加 --allow-non-loopback\n"
        f"  3. Docker 容器内部：容器需监听 0.0.0.0，\n"
        f"     但宿主机端口映射必须写 127.0.0.1:8000:8000\n"
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        prog="python -m app.launch",
        description="学脉通后端统一启动入口（含监听地址安全校验）",
    )
    parser.add_argument(
        "--host",
        default=None,
        help=f"监听地址，默认取配置 {settings.HOST}",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"监听端口，默认取配置 {settings.PORT}",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="开发模式：代码变更自动重载",
    )
    parser.add_argument(
        "--allow-non-loopback",
        action="store_true",
        help="显式授权监听非回环地址（有安全风险，仅容器或明确知情时使用）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """启动服务。

    Returns:
        进程退出码。0 正常退出，2 表示监听地址不安全被拒绝。
    """
    args = _parse_args(argv)
    setup_logging(to_file=False)

    host = args.host or settings.HOST
    port = args.port or settings.PORT
    allow_non_loopback = args.allow_non_loopback or settings.ALLOW_LAN_ACCESS

    try:
        validate_binding(host, allow_non_loopback=allow_non_loopback)
    except InsecureBindingError as exc:
        logger.error("%s", exc)
        return 2

    # CORS 不是认证机制，这里只做提醒，不提供任何访问控制
    if "*" in settings.cors_origin_list:
        logger.warning("CORS_ORIGINS 含通配符 '*'，浏览器跨站访问不受限。")
    logger.info("提示：CORS 只影响浏览器跨源策略，**不提供身份认证**。")

    logger.info("=" * 62)
    logger.info("%s v%s", settings.APP_NAME, settings.APP_VERSION)
    logger.info("环境: %s", settings.APP_ENV)
    logger.info("监听: http://%s:%s", host, port)
    logger.info("文档: http://%s:%s/docs", host if is_loopback(host) else "127.0.0.1", port)
    logger.info(
        "健康: http://%s:%s%s/health",
        host if is_loopback(host) else "127.0.0.1",
        port,
        settings.API_PREFIX,
    )
    logger.info("=" * 62)

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=args.reload,
        log_level=settings.LOG_LEVEL.lower(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
