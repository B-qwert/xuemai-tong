"""pytest 全局配置与共享 fixture。"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session", autouse=True)
def _isolate_env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """隔离测试环境，避免读写真实数据目录。

    - 清空可能影响配置的环境变量
    - 把数据/日志目录指向临时目录
    """
    tmp = tmp_path_factory.mktemp("xuemai-test")
    overrides = {
        "SQLITE_PATH": str(tmp / "test.db"),
        "CHROMA_PERSIST_DIR": str(tmp / "chroma"),
        "DOCUMENT_STORAGE_DIR": str(tmp / "documents"),
        "MODEL_CACHE_DIR": str(tmp / "models"),
        "LOG_DIR": str(tmp / "logs"),
        "DEEPSEEK_API_KEY": "",
        "APP_ENV": "test",
    }
    original = {k: os.environ.get(k) for k in overrides}
    os.environ.update(overrides)

    # 清理已缓存的配置单例，让新环境变量生效
    from app.core.config import get_settings

    get_settings.cache_clear()

    yield

    for key, value in original.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    """FastAPI 测试客户端。"""
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def repo_root() -> Path:
    """项目根目录（backend 的上一级）。"""
    return Path(__file__).resolve().parent.parent.parent
