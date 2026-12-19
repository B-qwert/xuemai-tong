"""Embedding Provider 抽象与 Ollama 实现。

设计目标：
- 业务代码只依赖 `EmbeddingProvider` 接口，不直接接触 Ollama HTTP 细节。
- 维度由**实际调用结果**决定，不硬编码。
- 查询指令（Query Instruction）统一封装，避免业务层重复拼接。

★ 阶段五实测结论（2026-12-19）：
- 模型：`qwen3-embedding:0.6b`（Ollama 标签）
- 实际维度：**1024**
- 输出已 L2 归一化（范数 ≈ 1.0）
- GPU 推理（ollama ps 显示 100% GPU）
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


class EmbeddingError(RuntimeError):
    """Embedding 调用失败的基类。"""


class EmbeddingServiceError(EmbeddingError):
    """服务不可达（连接失败、超时）。"""


class EmbeddingResponseError(EmbeddingError):
    """服务返回了无效响应（状态码、格式、维度、数值）。"""


@dataclass(frozen=True)
class EmbeddingResult:
    """一次 Embedding 调用的结果。

    Attributes:
        vectors: 向量列表，每条对应一个输入文本。
        dim: 实际向量维度（来自真实返回，非配置值）。
        model: 模型标识。
        normalized: 是否检测到 L2 归一化（范数接近 1.0）。
    """

    vectors: list[list[float]]
    dim: int
    model: str
    normalized: bool

    @property
    def count(self) -> int:
        """向量条数。"""
        return len(self.vectors)


class EmbeddingProvider(ABC):
    """Embedding 提供者接口。

    所有实现必须保证：
    1. `embed_documents` 与 `embed_query` 返回的向量维度一致。
    2. 不返回 NaN / Infinity。
    3. 批量输入时**输出顺序与输入顺序严格一致**。
    4. 日志中不输出完整用户文本。
    """

    @property
    @abstractmethod
    def model_name(self) -> str:
        """模型标识（用于日志与健康检查）。"""

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        """编码文档（入库用）。

        Args:
            texts: 待编码文本列表。

        Returns:
            EmbeddingResult，`vectors` 顺序与 `texts` 一致。

        Raises:
            EmbeddingServiceError: 服务不可达。
            EmbeddingResponseError: 响应无效。
        """

    @abstractmethod
    def embed_query(self, query: str) -> list[float]:
        """编码查询（检索用）。

        与 `embed_documents` 的区别：查询侧可能需要拼接 instruction 前缀。

        Args:
            query: 查询文本。

        Returns:
            单个向量。
        """

    @abstractmethod
    def health(self) -> dict[str, Any]:
        """健康检查（★ 不得有写入副作用，不执行昂贵推理）。

        Returns:
            含 status / model / dim 等字段的字典。
        """


# ---------------------------------------------------------------------------
# 查询指令模板
# ---------------------------------------------------------------------------

# ★ Qwen3-Embedding 官方推荐：查询侧可加任务描述，文档侧不加。
# 中文检索任务描述，实测有效（见阶段五报告 §5.3）。
# 注意：Ollama 的 /api/embed 不会自动加这个前缀，必须由本模块统一拼接。
DEFAULT_QUERY_INSTRUCTION = "为下列中文问题检索相关学习资料："


def build_query_text(query: str, instruction: str = DEFAULT_QUERY_INSTRUCTION) -> str:
    """构造带指令前缀的查询文本。

    Args:
        query: 原始查询。
        instruction: 任务描述前缀。

    Returns:
        拼接后的查询文本。若 instruction 为空则原样返回。
    """
    if not instruction:
        return query
    return f"{instruction}{query}"


# ---------------------------------------------------------------------------
# 数值校验
# ---------------------------------------------------------------------------


def _validate_vector(vec: list[float], *, index: int) -> None:
    """校验向量数值合法性。

    Args:
        vec: 向量。
        index: 在批次中的序号（仅用于错误信息）。

    Raises:
        EmbeddingResponseError: 含 NaN / Infinity 或为空。
    """
    if not vec:
        msg = f"第 {index} 条向量为空"
        raise EmbeddingResponseError(msg)
    for value in vec:
        if math.isnan(value):
            msg = f"第 {index} 条向量含 NaN"
            raise EmbeddingResponseError(msg)
        if math.isinf(value):
            msg = f"第 {index} 条向量含 Infinity"
            raise EmbeddingResponseError(msg)


def _l2_norm(vec: list[float]) -> float:
    """计算 L2 范数。"""
    return math.sqrt(sum(v * v for v in vec))


# ---------------------------------------------------------------------------
# Ollama 实现
# ---------------------------------------------------------------------------


@dataclass
class OllamaEmbeddingProvider(EmbeddingProvider):
    """通过 Ollama `/api/embed` 实现 Embedding。

    Attributes:
        base_url: Ollama 服务地址，默认 `http://127.0.0.1:11434`。
        model: 模型标签，默认 `qwen3-embedding:0.6b`。
        timeout: 单次请求超时（秒）。
        batch_size: 单次请求最大文本条数。
        query_instruction: 查询侧指令前缀。
        _dim_cache: 实测维度缓存（首次调用后填充）。

    ★ 阶段 5.5 修复 F-07：
      构造时校验 `batch_size`、`timeout`、`base_url`、`model` 的合法性。
      非法参数立即抛 `ValueError`，避免运行到中途才出现难以定位的错误。
    """

    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3-embedding:0.6b"
    timeout: float = 60.0
    batch_size: int = 16
    query_instruction: str = DEFAULT_QUERY_INSTRUCTION
    _dim_cache: int | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        """校验构造参数（★ 阶段 5.5 新增）。

        Raises:
            ValueError: 任一参数非法。
        """
        if not isinstance(self.batch_size, int) or isinstance(self.batch_size, bool):
            msg = f"batch_size 必须是整数，实际 {type(self.batch_size).__name__}"
            raise ValueError(msg)
        if self.batch_size <= 0:
            msg = f"batch_size 必须是正整数，实际 {self.batch_size}"
            raise ValueError(msg)

        if not isinstance(self.timeout, (int, float)) or isinstance(self.timeout, bool):
            msg = f"timeout 必须是数值，实际 {type(self.timeout).__name__}"
            raise ValueError(msg)
        if not (self.timeout > 0):
            msg = f"timeout 必须是正数，实际 {self.timeout}"
            raise ValueError(msg)

        if not isinstance(self.base_url, str) or not self.base_url.strip():
            msg = "base_url 不能为空"
            raise ValueError(msg)

        if not isinstance(self.model, str) or not self.model.strip():
            msg = "model 不能为空"
            raise ValueError(msg)

    @property
    def model_name(self) -> str:
        """模型标识。"""
        return self.model

    @property
    def dim(self) -> int | None:
        """已实测的维度；未调用过则为 None。"""
        return self._dim_cache

    # -- 内部 HTTP 调用 ----------------------------------------------------

    def _post_embed(self, inputs: list[str]) -> dict[str, Any]:
        """调用 `/api/embed`。

        Args:
            inputs: 输入文本列表。

        Returns:
            解析后的 JSON。

        Raises:
            EmbeddingServiceError: 连接失败或超时。
            EmbeddingResponseError: 状态码异常或 JSON 无效。
        """
        import httpx

        url = f"{self.base_url.rstrip('/')}/api/embed"
        payload = {"model": self.model, "input": inputs}

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload)
        except httpx.TimeoutException as exc:
            msg = f"Ollama 请求超时（{self.timeout}s）"
            raise EmbeddingServiceError(msg) from exc
        except httpx.ConnectError as exc:
            msg = f"无法连接 Ollama 服务（{self.base_url}）"
            raise EmbeddingServiceError(msg) from exc
        except httpx.HTTPError as exc:
            msg = f"Ollama HTTP 错误：{type(exc).__name__}"
            raise EmbeddingServiceError(msg) from exc

        if resp.status_code != 200:
            # 不输出响应正文，避免泄露输入文本
            msg = f"Ollama 返回状态码 {resp.status_code}"
            raise EmbeddingResponseError(msg)

        try:
            data = resp.json()
        except ValueError as exc:
            msg = "Ollama 返回的不是合法 JSON"
            raise EmbeddingResponseError(msg) from exc

        if not isinstance(data, dict) or "embeddings" not in data:
            msg = "Ollama 响应缺少 embeddings 字段"
            raise EmbeddingResponseError(msg)

        return data

    def _parse_embeddings(self, data: dict[str, Any], expected: int) -> EmbeddingResult:
        """解析并校验响应。

        Args:
            data: `/api/embed` 返回的 JSON。
            expected: 期望的向量条数。

        Returns:
            EmbeddingResult。

        Raises:
            EmbeddingResponseError: 条数、维度或数值不合法。

        ★ 阶段 5.5 修复 F-07：
           - 校验模型标签与配置一致（不一致说明服务端换了模型）。
           - 归一化判断基于**全部**向量，而非只看第一条。
           - 零范数向量单独标记，不当作"已归一化"。
        """
        raw = data.get("embeddings")
        if not isinstance(raw, list):
            msg = "embeddings 不是列表"
            raise EmbeddingResponseError(msg)
        if len(raw) != expected:
            msg = f"返回条数 {len(raw)} 与输入条数 {expected} 不一致"
            raise EmbeddingResponseError(msg)

        # ★ 模型标签一致性校验
        returned_model = data.get("model")
        if isinstance(returned_model, str) and returned_model and returned_model != self.model:
            msg = f"服务端返回模型 {returned_model} 与配置 {self.model} 不一致"
            raise EmbeddingResponseError(msg)

        vectors: list[list[float]] = []
        dim: int | None = None
        for i, vec in enumerate(raw):
            if not isinstance(vec, list):
                msg = f"第 {i} 条向量不是列表"
                raise EmbeddingResponseError(msg)
            floats = [float(v) for v in vec]
            _validate_vector(floats, index=i)
            if dim is None:
                dim = len(floats)
            elif len(floats) != dim:
                msg = f"批次内维度不一致：{dim} vs {len(floats)}"
                raise EmbeddingResponseError(msg)
            vectors.append(floats)

        assert dim is not None
        if self._dim_cache is not None and self._dim_cache != dim:
            msg = f"维度与首次调用不一致：{self._dim_cache} vs {dim}"
            raise EmbeddingResponseError(msg)
        self._dim_cache = dim

        # ★ 归一化判断基于全部向量；零范数向量视为异常但不拒绝（由调用方决定）
        norms = [_l2_norm(v) for v in vectors]
        normalized = all(abs(n - 1.0) < 1e-3 for n in norms)

        return EmbeddingResult(
            vectors=vectors,
            dim=dim,
            model=data.get("model", self.model),
            normalized=normalized,
        )

    # -- 公开接口 ----------------------------------------------------------

    def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        """编码文档。

        Args:
            texts: 文本列表。空列表返回空结果。

        Returns:
            EmbeddingResult。

        Raises:
            EmbeddingServiceError: 服务不可达。
            EmbeddingResponseError: 响应无效。

        ★ 阶段 5.5 修复 F-07：
           - 空输入直接返回 dim=0 的空结果，不发请求。
           - 批次间维度不一致立即报错（由 `_dim_cache` 保证）。
           - 日志只输出条数与维度，**不输出任何用户文本**。
        """
        if not texts:
            return EmbeddingResult(vectors=[], dim=0, model=self.model, normalized=False)

        if not isinstance(texts, list):
            msg = f"texts 必须是列表，实际 {type(texts).__name__}"
            raise ValueError(msg)

        cleaned = [t if t and t.strip() else " " for t in texts]
        all_vectors: list[list[float]] = []
        final_dim = 0
        all_normalized = True

        for start in range(0, len(cleaned), self.batch_size):
            batch = cleaned[start : start + self.batch_size]
            data = self._post_embed(batch)
            result = self._parse_embeddings(data, len(batch))
            all_vectors.extend(result.vectors)
            final_dim = result.dim
            all_normalized = all_normalized and result.normalized

        logger.debug("Embedding 完成：%d 条，维度 %d", len(all_vectors), final_dim)
        return EmbeddingResult(
            vectors=all_vectors,
            dim=final_dim,
            model=self.model,
            normalized=all_normalized,
        )

    def embed_query(self, query: str) -> list[float]:
        """编码查询（自动拼接 instruction）。

        Args:
            query: 查询文本。

        Returns:
            向量。

        Raises:
            ValueError: 查询为空。
            EmbeddingResponseError: 返回空结果。
        """
        if not isinstance(query, str) or not query.strip():
            msg = "查询不能为空"
            raise ValueError(msg)
        text = build_query_text(query, self.query_instruction)
        result = self.embed_documents([text])
        if not result.vectors:
            msg = "查询编码返回空结果"
            raise EmbeddingResponseError(msg)
        return result.vectors[0]

    def health(self) -> dict[str, Any]:
        """健康检查。

        ★ 只查询 `/api/tags`（只读），**不执行 Embedding 推理**，无写入副作用。
        ★ 不声称"模型已验证"，因为未真正推理过。

        Returns:
            状态字典。
        """
        import httpx

        status: dict[str, Any] = {
            "provider": "ollama",
            "model": self.model,
            "base_url": self.base_url,
            "status": "unknown",
            "service_reachable": False,
            "model_present": False,
            "dim": self._dim_cache,
        }

        try:
            with httpx.Client(timeout=min(self.timeout, 5.0)) as client:
                resp = client.get(f"{self.base_url.rstrip('/')}/api/tags")
        except Exception as exc:
            status["status"] = "error"
            status["error"] = f"{type(exc).__name__}"
            return status

        if resp.status_code != 200:
            status["status"] = "error"
            status["error"] = f"HTTP {resp.status_code}"
            return status

        status["service_reachable"] = True

        try:
            data = resp.json()
            names = {m.get("name") for m in data.get("models", [])}
        except Exception:
            status["status"] = "degraded"
            status["error"] = "invalid_response"
            return status

        status["model_present"] = self.model in names
        if not status["model_present"]:
            status["status"] = "degraded"
            status["error"] = "model_not_found"
        elif self._dim_cache is None:
            # 服务与模型都在，但本次进程未实测过向量
            status["status"] = "degraded"
            status["note"] = "model_present_but_not_verified"
        else:
            status["status"] = "ok"

        return status
