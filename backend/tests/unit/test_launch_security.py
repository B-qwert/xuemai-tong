"""启动安全测试。

覆盖：
1. 回环地址判定（is_loopback）的边界情况
2. 非回环地址在未授权时被拒绝
3. 显式授权后允许非回环地址
4. 统一启动入口的退出码
5. CORS 不被当作身份认证
6. 默认配置为回环地址
"""

from __future__ import annotations

import pytest
from app.launch import InsecureBindingError, is_loopback, validate_binding

pytestmark = pytest.mark.unit


class TestIsLoopback:
    """回环地址判定。"""

    @pytest.mark.parametrize(
        "host",
        [
            "127.0.0.1",
            "127.0.0.2",
            "127.255.255.254",
            "::1",
            "[::1]",
            "localhost",
            "LOCALHOST",
            "::ffff:127.0.0.1",
        ],
    )
    def test_loopback_hosts(self, host: str) -> None:
        """这些地址必须被判定为仅本机可访问。"""
        assert is_loopback(host) is True, f"{host} 应判定为回环地址"

    @pytest.mark.parametrize(
        "host",
        [
            "0.0.0.0",
            "::",
            "192.168.1.10",
            "10.0.0.5",
            "172.16.0.1",
            "8.8.8.8",
            "",
            "   ",
            "example.com",
            "my-laptop",
        ],
    )
    def test_non_loopback_hosts(self, host: str) -> None:
        """这些地址不得被判定为回环。"""
        assert is_loopback(host) is False, f"{host} 不应判定为回环地址"

    def test_whitespace_stripped(self) -> None:
        """前后空白应被忽略。"""
        assert is_loopback("  127.0.0.1  ") is True

    def test_bracketed_ipv6(self) -> None:
        """带方括号的 IPv6 应被正确处理。"""
        assert is_loopback("[::1]") is True


class TestValidateBinding:
    """监听地址校验。"""

    def test_loopback_allowed_without_authorization(self) -> None:
        """回环地址无需授权即可监听。"""
        validate_binding("127.0.0.1", allow_non_loopback=False)

    def test_wildcard_rejected_without_authorization(self) -> None:
        """★ 0.0.0.0 未授权时必须拒绝。"""
        with pytest.raises(InsecureBindingError) as exc_info:
            validate_binding("0.0.0.0", allow_non_loopback=False)
        message = str(exc_info.value)
        assert "拒绝启动" in message
        assert "ALLOW_LAN_ACCESS" in message
        assert "--allow-non-loopback" in message

    def test_lan_ip_rejected_without_authorization(self) -> None:
        """★ 局域网 IP 未授权时必须拒绝。"""
        with pytest.raises(InsecureBindingError):
            validate_binding("192.168.1.100", allow_non_loopback=False)

    def test_wildcard_allowed_with_authorization(self) -> None:
        """显式授权后允许 0.0.0.0（Docker 容器场景）。"""
        validate_binding("0.0.0.0", allow_non_loopback=True)

    def test_lan_ip_allowed_with_authorization(self) -> None:
        """显式授权后允许局域网 IP。"""
        validate_binding("192.168.1.100", allow_non_loopback=True)

    def test_error_message_mentions_no_auth(self) -> None:
        """错误信息必须说明系统没有登录认证。"""
        with pytest.raises(InsecureBindingError) as exc_info:
            validate_binding("0.0.0.0", allow_non_loopback=False)
        assert "没有登录认证" in str(exc_info.value)

    def test_error_message_mentions_docker(self) -> None:
        """错误信息必须给出 Docker 场景的正确做法。"""
        with pytest.raises(InsecureBindingError) as exc_info:
            validate_binding("0.0.0.0", allow_non_loopback=False)
        message = str(exc_info.value)
        assert "Docker" in message
        assert "127.0.0.1:8000:8000" in message


class TestLaunchEntry:
    """统一启动入口。"""

    def test_rejects_wildcard_returns_code_2(self) -> None:
        """★ 以 0.0.0.0 启动应返回退出码 2，且不真正启动服务。"""
        from app.launch import main

        exit_code = main(["--host", "0.0.0.0"])
        assert exit_code == 2

    def test_rejects_lan_ip_returns_code_2(self) -> None:
        """以局域网 IP 启动应返回退出码 2。"""
        from app.launch import main

        exit_code = main(["--host", "192.168.1.50"])
        assert exit_code == 2

    def test_allow_flag_parsed(self) -> None:
        """--allow-non-loopback 应能被解析（不实际启动服务）。"""
        from app.launch import _parse_args

        args = _parse_args(["--host", "0.0.0.0", "--allow-non-loopback"])
        assert args.allow_non_loopback is True
        assert args.host == "0.0.0.0"

    def test_port_flag_parsed(self) -> None:
        """--port 应能被解析。"""
        from app.launch import _parse_args

        args = _parse_args(["--port", "9000"])
        assert args.port == 9000

    def test_reload_flag_parsed(self) -> None:
        """--reload 应能被解析。"""
        from app.launch import _parse_args

        args = _parse_args(["--reload"])
        assert args.reload is True


class TestDefaultConfigSecurity:
    """默认配置的安全性。"""

    def test_default_host_is_loopback(self) -> None:
        """★ 默认 HOST 必须是回环地址。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert is_loopback(settings.HOST), (
            f"默认 HOST={settings.HOST!r} 必须是回环地址，禁止默认监听所有网卡"
        )

    def test_default_allow_lan_is_false(self) -> None:
        """★ 默认不得授权局域网访问。"""
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.ALLOW_LAN_ACCESS is False

    def test_cors_not_authentication(self) -> None:
        """★ CORS 配置不是身份认证机制。

        本测试是"文档性断言"：确认应用中没有任何认证中间件，
        提醒开发者 CORS 不能替代认证。
        """
        from app.main import create_app

        app = create_app()
        middleware_names = [m.cls.__name__ for m in app.user_middleware]
        # 当前只有 CORS，没有认证中间件
        assert "CORSMiddleware" in middleware_names or not middleware_names
        assert not any("Auth" in name for name in middleware_names), (
            "阶段四不应存在认证中间件；CORS 也不能被当作认证"
        )
