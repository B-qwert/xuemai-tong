"""标识符生成工具。

设计依据 docs/architecture/03-database-design.md §6.1 / §6.4：

| 实体 | 格式 |
| --- | --- |
| 学期 / 课程 / 文档 / 版本 | UUID v4 字符串（36 字符） |
| Chunk | `{完整version_id}_{chunk_index:05d}_{chunk_type}`（阶段六起不再截断） |
| 概念 | `cpt_` + UUID 前 16 位 |
| 引用 | `cit_` + ULID |
| 执行 | `run_` + ULID |
| 任务 | `task_` + ULID |

★ `make_chunk_id` 必须是**纯函数**（不读时钟、不读随机源、不含模型信息），
   保证重复入库得到相同 ID（INV 幂等要求）。
"""

from __future__ import annotations

import os
import time
import uuid

# ULID 使用 Crockford Base32 字母表（去掉 I / L / O / U，避免肉眼混淆）
_CROCKFORD32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LENGTH = 26


def new_uuid() -> str:
    """生成 UUID v4 字符串（36 字符，小写带连字符）。"""
    return str(uuid.uuid4())


def new_ulid(*, timestamp_ms: int | None = None) -> str:
    """生成 26 字符 ULID（48 位毫秒时间戳 + 80 位随机数）。

    不引入第三方依赖，仅用标准库实现。ULID 按字典序即按时间序排列，
    便于 `ORDER BY id` 得到创建顺序。

    Args:
        timestamp_ms: 毫秒时间戳；None 时取当前时间（测试可注入固定值）。

    Returns:
        26 字符 Crockford Base32 字符串。
    """
    moment = int(time.time() * 1000) if timestamp_ms is None else int(timestamp_ms)
    if moment < 0 or moment >= 1 << 48:
        msg = f"ULID 时间戳超出 48 位范围: {moment}"
        raise ValueError(msg)
    randomness = int.from_bytes(os.urandom(10), "big")
    value = (moment << 80) | randomness
    return "".join(
        _CROCKFORD32[(value >> (5 * (_ULID_LENGTH - 1 - index))) & 0x1F]
        for index in range(_ULID_LENGTH)
    )


def make_prefixed_id(prefix: str) -> str:
    """生成 `<prefix>_<ulid>` 形式的 ID。

    Args:
        prefix: 前缀，如 `cit` / `run` / `task`。

    Returns:
        带前缀的 ID。
    """
    if not prefix or "_" in prefix:
        msg = f"ID 前缀必须是非空且不含下划线的字符串，收到 {prefix!r}"
        raise ValueError(msg)
    return f"{prefix}_{new_ulid()}"


def make_concept_id() -> str:
    """生成概念 ID：`cpt_` + UUID 前 16 位。"""
    return f"cpt_{uuid.uuid4().hex[:16]}"


def make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str:
    """确定性生成 chunk_id。

    ★ 纯函数约束（见 03 §6.4）：
      - 不含时间戳
      - 不含随机数
      - 不含模型名/模型版本
      - 不含 chunk 文本内容

    ★ 阶段六变更（2026-12-20）：**不再截断 version_id**。

      原实现返回 `{version_id[:8]}_...`，把 36 字符 UUID 截成 8 字符。
      由于 `chunks.id` 是**全局主键**，两个不同版本若 UUID 前 8 位相同，
      生成的 chunk_id 会碰撞，导致后一个版本的块**无法入库**
      （主键冲突，任务必然失败）。

      按生日问题估算（8 位十六进制 = 42.9 亿空间）：
        1,000 版本 → 碰撞概率 0.012%
       10,000 版本 → 碰撞概率 1.16%
       50,000 版本 → 碰撞概率 25.3%

      个人使用概率低但非零，且一旦发生**无自动恢复**。
      现改为使用完整 version_id，长度 `36+1+5+1+6 = 49` 字符，
      远小于列上限 `LEN_MEDIUM = 200`，且**彻底消除**跨版本碰撞。

    Args:
        version_id: 所属版本 ID（完整 UUID，至少 8 字符）。
        chunk_index: 版本内顺序号（0 起）。
        chunk_type: `parent` 或 `child`。

    Returns:
        `{version_id}_{chunk_index:05d}_{chunk_type}`。

    Raises:
        ValueError: 参数非法（空 version_id、负索引、非法类型）。
    """
    if not version_id or len(version_id) < 8:
        msg = f"version_id 至少需要 8 个字符，收到 {version_id!r}"
        raise ValueError(msg)
    if chunk_index < 0:
        msg = f"chunk_index 必须非负，收到 {chunk_index}"
        raise ValueError(msg)
    if chunk_type not in {"parent", "child"}:
        msg = f"chunk_type 必须是 parent 或 child，收到 {chunk_type!r}"
        raise ValueError(msg)
    return f"{version_id}_{chunk_index:05d}_{chunk_type}"


def make_vector_id(chunk_id: str) -> str:
    """Chroma 向量 ID 与 chunk_id 完全一致（无需额外映射表）。"""
    return chunk_id


__all__ = [
    "make_chunk_id",
    "make_concept_id",
    "make_prefixed_id",
    "make_vector_id",
    "new_ulid",
    "new_uuid",
]
