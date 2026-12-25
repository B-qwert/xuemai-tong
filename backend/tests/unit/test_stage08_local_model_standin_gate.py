"""Safety tests for the separate loopback model-stand-in engineering gate."""

from __future__ import annotations

from app.core.config import settings
from app.llm.deepseek_client import DeepSeekClient
from app.services.chat_service import local_standin_client_if_authorized_else_none
from pydantic import SecretStr


def _set_loopback(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-local-standin-not-real"))
    monkeypatch.setattr(settings, "DEEPSEEK_BASE_URL", "http://127.0.0.1:18080/v1")
    monkeypatch.setenv("XUEMAI_LOCAL_STANDIN_BUDGET_DB", str(tmp_path / "standin-budget.sqlite3"))
    monkeypatch.setenv("XUEMAI_LOCAL_STANDIN_MAX_CALLS", "3")
    monkeypatch.delenv("XUEMAI_ALLOW_PAID_VERIFICATION", raising=False)
    monkeypatch.delenv("XUEMAI_ALLOW_FORMAL_EXPERIMENT", raising=False)


def test_loopback_standin_gate_requires_flag_and_never_uses_paid_flags(
    monkeypatch, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    _set_loopback(monkeypatch, tmp_path)
    monkeypatch.delenv("XUEMAI_ALLOW_LOCAL_STANDIN", raising=False)
    assert local_standin_client_if_authorized_else_none() is None

    monkeypatch.setenv("XUEMAI_ALLOW_LOCAL_STANDIN", "1")
    client = local_standin_client_if_authorized_else_none()
    assert isinstance(client, DeepSeekClient)
    assert client.budget is None
    assert client.batch_budget is not None
    assert client.batch_budget.max_calls == 3
    assert client.batch_budget.state_file == tmp_path / "standin-budget.sqlite3"

    # Separate from paid authorization: setting either paid flag disables this route.
    monkeypatch.setenv("XUEMAI_ALLOW_PAID_VERIFICATION", "1")
    assert local_standin_client_if_authorized_else_none() is None
    monkeypatch.delenv("XUEMAI_ALLOW_PAID_VERIFICATION")
    monkeypatch.setenv("XUEMAI_ALLOW_FORMAL_EXPERIMENT", "1")
    assert local_standin_client_if_authorized_else_none() is None


def test_loopback_standin_gate_refuses_remote_url_missing_key_and_bad_limits(
    monkeypatch, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    _set_loopback(monkeypatch, tmp_path)
    monkeypatch.setenv("XUEMAI_ALLOW_LOCAL_STANDIN", "1")
    monkeypatch.setattr(settings, "DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    assert local_standin_client_if_authorized_else_none() is None

    monkeypatch.setattr(settings, "DEEPSEEK_BASE_URL", "http://127.0.0.1:18080/v1")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", None)
    assert local_standin_client_if_authorized_else_none() is None

    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-local-standin-not-real"))
    monkeypatch.setenv("XUEMAI_LOCAL_STANDIN_MAX_CALLS", "201")
    assert local_standin_client_if_authorized_else_none() is None
    monkeypatch.setenv("XUEMAI_LOCAL_STANDIN_MAX_CALLS", "0")
    assert local_standin_client_if_authorized_else_none() is None
    monkeypatch.setenv("XUEMAI_LOCAL_STANDIN_MAX_CALLS", "not-an-int")
    assert local_standin_client_if_authorized_else_none() is None
