"""应用配置。

设计要点：
1. 使用 Pydantic Settings 从环境变量与 .env 加载。
2. 配置文件定位基于**本文件路径**，不依赖当前工作目录。
3. API Key 使用 SecretStr，避免意外打印。
4. 所有路径为 pathlib.Path，不硬编码 Windows 绝对路径。
5. 未配置 DEEPSEEK_API_KEY 时服务仍可启动（只是 LLM 功能降级）。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> backend/app/core -> backend/app -> backend
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
# 项目根目录（backend 的上一级）
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """应用全局配置。

    环境变量优先级：进程环境变量 > .env 文件 > 本类默认值。
    """

    model_config = SettingsConfigDict(
        # 依次尝试项目根目录与 backend 目录下的 .env
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------------- 应用基础 ----------------
    APP_NAME: str = "学脉通——跨学期个人资料的RAG知识脉络引擎"
    APP_ENV: str = "development"
    DEBUG: bool = False
    API_PREFIX: str = "/api/v1"
    APP_VERSION: str = "0.1.0"

    # ---------------- 网络 ----------------
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    CORS_ORIGINS: str = "http://127.0.0.1:5173,http://localhost:5173"
    ALLOW_LAN_ACCESS: bool = False

    # ---------------- 日志 ----------------
    LOG_LEVEL: str = "INFO"
    LOG_DIR: Path = BACKEND_DIR / "logs"

    # ---------------- DeepSeek（可选） ----------------
    DEEPSEEK_API_KEY: SecretStr | None = None
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    # ★ 2026-12-19 阶段五实测：GET /models 只返回 deepseek-flash 与 deepseek-v4-pro。
    #   原默认值 "deepseek-chat" 已不在可用列表中，改用低成本模型 deepseek-flash。
    DEEPSEEK_MODEL: str = "deepseek-flash"
    DEEPSEEK_TIMEOUT: int = 60
    DEEPSEEK_MAX_RETRIES: int = 2
    DEEPSEEK_DAILY_CALL_LIMIT: int = 200
    # ★ 2026-12-19 阶段五实测：deepseek-flash 默认开启 thinking 模式（effort=high），
    #   会消耗大量 reasoning token 并挤占工具调用的输出预算。
    #   本项目为 RAG 问答场景，不需要深度推理，默认关闭以控成本与稳定工具调用。
    #   设为 True 时通过 extra_body 传 {"thinking": {"type": "enabled"}}。
    DEEPSEEK_THINKING_ENABLED: bool = False
    # 思考强度（仅当 DEEPSEEK_THINKING_ENABLED=True 时生效）：low / high / max
    DEEPSEEK_REASONING_EFFORT: str = "low"

    # ---------------- Embedding（Ollama 优先） ----------------
    EMBEDDING_PROVIDER: str = "ollama"
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    EMBEDDING_MODEL: str = "qwen3-embedding:0.6b"
    EMBEDDING_TIMEOUT: int = 120
    EMBEDDING_DIM: int | None = None
    EMBEDDING_BATCH_SIZE: int = 16
    EMBEDDING_NORMALIZE: bool = True

    # ---------------- 存储 ----------------
    SQLITE_PATH: Path = BACKEND_DIR / "data" / "xuemai.db"
    CHROMA_PERSIST_DIR: Path = BACKEND_DIR / "data" / "chroma"
    CHROMA_COLLECTION: str = "xuemai_chunks_v1"
    DOCUMENT_STORAGE_DIR: Path = BACKEND_DIR / "storage" / "documents"
    MODEL_CACHE_DIR: Path = BACKEND_DIR / "storage" / "models"

    # ---------------- 智能体与检索（初始实验参数） ----------------
    AGENT_MAX_LLM_CALLS: int = 3
    AGENT_MAX_TOOL_CALLS: int = 6
    AGENT_MAX_RETRIES: int = 1
    AGENT_TOTAL_TIMEOUT: int = 90

    CHUNK_SIZE: int = 400
    CHUNK_OVERLAP: int = 80
    PARENT_CHUNK_SIZE: int = 1600

    TOP_K_VECTOR: int = 20
    TOP_K_BM25: int = 20
    TOP_N: int = 8
    RRF_K: int = 60
    MAX_CONTEXT_CHARS: int = 8000

    # ---------------- 启动自检 ----------------
    STARTUP_RECOVERY_ENABLED: bool = True
    AUTO_RETRY_ON_STARTUP: bool = False

    # ---------------- 资料学习网页（2027-01）----------------
    #: 流水线/提示词/模板版本：同时进入缓存键与学习包 manifest；变化时整页重生成。
    STUDY_SITE_PIPELINE_VERSION: str = "study-site-v1"
    #: 每批送入模型的原文字符上限（按章节/知识块分批）。
    STUDY_SITE_MAX_INPUT_CHARS: int = 6000
    #: 单次模型输出 token 上限。
    STUDY_SITE_MAX_OUTPUT_TOKENS: int = 4096
    #: 单次整页生成允许的最大模型调用数（每批 1 次 + 有限的一次瞬时重试）。
    STUDY_SITE_MAX_LLM_CALLS: int = 8
    #: 单次整页生成的协作式时间上限（秒）。
    STUDY_SITE_MAX_SECONDS: float = 300.0
    #: 学习包 ZIP 大小上限（MB）。
    STUDY_SITE_MAX_ZIP_MB: int = 50
    #: 单张图片资源上限与全部资源上限（字节）。
    STUDY_SITE_MAX_ASSET_BYTES: int = 4 * 1024 * 1024
    STUDY_SITE_MAX_TOTAL_ASSET_BYTES: int = 16 * 1024 * 1024

    # ---------------- 后台任务执行（★ 阶段六新增）----------------
    #: 是否启用内置后台任务执行器。
    #:  - True（默认）：上传/重建提交后由进程内单线程 worker 消费任务
    #:  - False：任务只入队不执行（用于纯 API 测试、或外部执行器接管）
    #: ★ 这是**单进程**方案，不引入 Celery/Redis（见 AGENTS.md §2.1）。
    TASK_WORKER_ENABLED: bool = True

    #: worker 轮询间隔（秒）。取 0.5~2 之间的小值即可：
    #: 提交后会主动唤醒，轮询只用于兜底遗漏任务。
    TASK_WORKER_POLL_SECONDS: float = 1.0

    #: 单次执行的最长秒数（协作式，无法强制中断同步解析）。
    TASK_WORKER_TIMEOUT_SECONDS: float = 300.0

    # ---------------- 派生属性 ----------------
    @property
    def cors_origin_list(self) -> list[str]:
        """把逗号分隔的 CORS 配置解析为列表。"""
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]

    @property
    def database_url(self) -> str:
        """SQLAlchemy 连接串（SQLite 用 4 斜杠表示绝对路径）。"""
        path = self.SQLITE_PATH.resolve()
        return f"sqlite:///{path}"

    @property
    def has_deepseek_key(self) -> bool:
        """是否已配置 DeepSeek API Key（不泄露值）。"""
        key = self.DEEPSEEK_API_KEY
        return key is not None and bool(key.get_secret_value().strip())

    @property
    def deepseek_key_masked(self) -> str:
        """脱敏显示 Key 末 4 位，未配置时返回空串。"""
        if not self.has_deepseek_key:
            return ""
        value = self.DEEPSEEK_API_KEY.get_secret_value() if self.DEEPSEEK_API_KEY else ""
        return f"****{value[-4:]}" if len(value) >= 4 else "****"

    # ---------------- 校验 ----------------
    @field_validator("LOG_LEVEL")
    @classmethod
    def _validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in allowed:
            raise ValueError(f"LOG_LEVEL 必须是 {sorted(allowed)} 之一，收到: {v}")
        return upper

    @field_validator("EMBEDDING_PROVIDER")
    @classmethod
    def _validate_provider(cls, v: str) -> str:
        allowed = {"ollama", "sentence_transformers"}
        lower = v.lower()
        if lower not in allowed:
            raise ValueError(f"EMBEDDING_PROVIDER 必须是 {sorted(allowed)} 之一，收到: {v}")
        return lower

    @field_validator("HOST")
    @classmethod
    def _warn_lan_binding(cls, v: str) -> str:
        """仅做格式校验；是否允许 0.0.0.0 由 ALLOW_LAN_ACCESS 在启动时判断。"""
        if not v.strip():
            raise ValueError("HOST 不能为空")
        return v.strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局配置单例。

    使用 lru_cache 保证同一进程内只解析一次；
    测试中可用 get_settings.cache_clear() 重置。
    """
    return Settings()


# 便捷引用
settings = get_settings()
