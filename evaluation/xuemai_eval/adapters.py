"""外部检索结果适配层。

队长真实检索接口字段尚未确认，因此这里**不猜测**任何 HTTP/API 字段。
本模块只定义阶段七评估器接受的导出契约，并把外部文件读入为统一记录；
真正接入本地 API 时，应在队长确认字段后新增一个薄适配器，把响应转换为
``stage07-retrieval-result-v1`` 记录，再交给 ``runner.run_retrieval_evaluation``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RESULT_SCHEMA_VERSION = "stage07-retrieval-result-v1"

ACCEPTED_RANKING_FIELDS: tuple[str, ...] = (
    "ranked_chunk_ids",
    "chunk_ids",
    "retrieved_chunk_ids",
    "ranked_doc_ids",
    "doc_ids",
    "retrieved_doc_ids",
)

ACCEPTED_STATUSES: tuple[str, ...] = ("ok", "failed", "not_executed")

ACCEPTED_ANSWER_FIELDS: tuple[str, ...] = ("answer", "citations", "refused")


def validate_result_record(record: dict[str, Any]) -> None:
    """校验单条检索/回答结果记录的最小结构。"""
    if not isinstance(record, dict):
        raise ValueError("result 记录必须是对象")  # noqa: TRY004
    if not record.get("query_id"):
        raise ValueError("result 记录缺少 query_id")
    status = record.get("status", "ok")
    if status not in ACCEPTED_STATUSES:
        raise ValueError(f"result 记录的 status 非法: {status!r}")
    has_ranking = any(field in record for field in ACCEPTED_RANKING_FIELDS)
    has_answer = any(field in record for field in ACCEPTED_ANSWER_FIELDS)
    if status == "ok" and not (has_ranking or has_answer):
        raise ValueError(
            "ok 结果必须包含至少一个排名字段或答案字段: "
            + ", ".join(ACCEPTED_RANKING_FIELDS + ACCEPTED_ANSWER_FIELDS)
        )
    ranking = None
    for field in ACCEPTED_RANKING_FIELDS:
        if field in record:
            ranking = record[field]
            break
    if ranking is not None and not isinstance(ranking, list):
        raise ValueError("排名字段必须是数组")
    if ranking is not None and any(
        not isinstance(item, (str, type(None))) for item in ranking
    ):
        raise ValueError("排名数组只能包含字符串或 null")


def load_result_records(path: str | Path) -> list[dict[str, Any]]:
    """读取 JSON 数组或 JSONL 并按导出契约校验。"""
    source = Path(path)
    text = source.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if not stripped:
        records: list[dict[str, Any]] = []
    elif stripped.startswith("["):
        value = json.loads(text)
        if not isinstance(value, list):
            raise ValueError("结果 JSON 顶层必须是数组")
        records = value
    else:
        records = []
        for line_number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{source}:{line_number} 不是合法 JSON: {exc}"
                ) from exc
            if not isinstance(value, dict):
                raise ValueError(f"{source}:{line_number} JSON 顶层必须是对象")  # noqa: TRY004
            records.append(value)
    for record in records:
        validate_result_record(record)
    return records


def to_result_record(
    *,
    query_id: str,
    ranked_chunk_ids: list[str] | None = None,
    ranked_doc_ids: list[str] | None = None,
    status: str = "ok",
    **extra: Any,
) -> dict[str, Any]:
    """把已确认字段的调用方结果转为统一记录；不推断未确认字段。"""
    record: dict[str, Any] = {"query_id": query_id, "status": status, **extra}
    if ranked_chunk_ids is not None:
        record["ranked_chunk_ids"] = ranked_chunk_ids
    if ranked_doc_ids is not None:
        record["ranked_doc_ids"] = ranked_doc_ids
    validate_result_record(record)
    return record
