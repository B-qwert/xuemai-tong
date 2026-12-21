"""文件精确重复识别与版本候选识别（独立模块，不依赖数据库）。

设计文档把版本链的协作位置放在 ``app/services/version_service.py``（由队长负责的
共享目录）；本模块不修改该目录，只提供可被其调用的纯函数，接口方案见交付报告。

区分三类关系：
- ``exact_duplicate``：SHA-256 完全相同（流式分块读取）。
- ``version_candidate``：同主题、文件名规范化后一致或文本高度相似，且存在版本线索，
  仅为**候选**，``requires_confirmation=True``，调用方不得自动合并或删除旧版本。
- ``similar_not_version``：文本相似但缺少版本线索（如同一课程的不同章节/习题），
  明确标记以避免误判为版本。

文件名不同内容相同视为精确重复；文件名相同内容不同不视为精确重复。
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

#: 流式哈希分块大小（设计文档 04 §2.2：8 KB）
DEFAULT_HASH_CHUNK_SIZE = 8 * 1024

#: 版本候选阈值（初始值，待队长校准；不参与自动合并决策）
DEFAULT_TEXT_VERSION_THRESHOLD = 0.75
DEFAULT_TEXT_SIMILAR_THRESHOLD = 0.55
DEFAULT_NAME_SIMILARITY_THRESHOLD = 0.80

RelationType = Literal["exact_duplicate", "version_candidate", "similar_not_version", "unrelated"]

_VERSION_MARKERS = [
    re.compile(r"(?i)(?:^|[_\-\s])v(?:er)?\s*\d+(?:\.\d+)*"),
    re.compile(r"(?:^|[_\-\s])第\s*[一二三四五六七八九十百\d]+\s*版"),
    re.compile(r"(?:^|[_\-\s])(?:修订|更新|增补|扩充|补充)版?"),
    re.compile(r"(?i)(?:^|[_\-\s])(?:rev|revision|edition|ed|update|final|new)\.?\s*\d*"),
    re.compile(r"[（(]\s*\d+\s*[)）]"),
    re.compile(r"(?:^|[_\-\s])\d{8}"),
    re.compile(r"(?:^|[_\-\s])\d{1,2}$"),
    re.compile(r"(?:^|[_\-\s])copy\b"),
    re.compile(r"[_\-]?(?:final|最终版|定稿)$", re.IGNORECASE),
]
_COPY_PATTERNS = [
    re.compile(r"(?i)\s*[-_]?\s*(?:-\s*)?copy(?:\s*\(\d+\))?$"),
    re.compile(r"\s*[（(]\d+[)）]$"),
]

_SEMESTER_PREFIX_RE = re.compile(
    r"^(?:\d{4}\s*[-—_]?\s*\d{4}\s*[-—_]?\s*[12]|\d{4}\s*[-—_]\s*[12]|[上下]学期?|第[一二]学期)[_\-—\s]*"
)
_PUNCT_RE = re.compile(r"[\s_\-—–·.,，。、;；:：!！?？()（）\[\]【】{}'\"“”‘’]+")


def sha256_stream(path: str | Path, *, chunk_size: int = DEFAULT_HASH_CHUNK_SIZE) -> str:
    """流式计算文件 SHA-256（默认每块 8 KB，避免大文件整读入内存）。"""
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    digest = hashlib.sha256()
    file_path = Path(path)
    with file_path.open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    """计算字节内容的 SHA-256。"""
    return hashlib.sha256(data).hexdigest()


def normalize_file_name(file_name: str) -> str:
    """规范化文件名用于版本/主题比较。

    去除扩展名、学期前缀、版本标记（v2、第2版、修订版、（1）等）、空白与标点，
    返回小写字符串。
    """
    name = unicodedata.normalize("NFKC", file_name).strip()
    stem = Path(name).stem
    # 循环剥离末尾的版本/副本标记（可能叠加，如 "课件_v2_修订版"）
    changed = True
    while changed:
        changed = False
        for pattern in _VERSION_MARKERS + _COPY_PATTERNS:
            new_stem = pattern.sub("", stem).strip()
            new_stem = new_stem.rstrip("_-— ")
            if new_stem != stem:
                stem = new_stem
                changed = True
                break
    stem = _SEMESTER_PREFIX_RE.sub("", stem)
    stem = _PUNCT_RE.sub("", stem)
    return stem.lower()


def extract_version_marker(file_name: str) -> str | None:
    """提取文件名中的版本线索（如 v2、第2版、修订版、(1)）；无则返回 None。"""
    stem = Path(unicodedata.normalize("NFKC", file_name)).stem
    found: list[str] = []
    for pattern in _VERSION_MARKERS:
        match = pattern.search(stem)
        if match:
            found.append(match.group(0).strip(" _-"))
    return found[0] if found else None


@dataclass
class FileRecord:
    """待比较的文件记录（由调用方提供，可来自文件系统或解析结果）。"""

    file_name: str
    sha256: str = ""
    text: str = ""
    document_key: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass
class CompareResult:
    """两个文件之间的比较结果。"""

    left_name: str
    right_name: str
    relation: RelationType = "unrelated"
    sha256_equal: bool = False
    name_similarity: float = 0.0
    normalized_name_equal: bool = False
    version_marker_left: str | None = None
    version_marker_right: str | None = None
    sequence_similarity: float = 0.0
    rapidfuzz_ratio: float = 0.0
    rapidfuzz_token_set_ratio: float = 0.0
    text_similarity: float = 0.0
    reasons: list[str] = field(default_factory=list)
    requires_confirmation: bool = False
    is_auto_merge: bool = False  # 永远为 False，仅作显式提醒

    def to_dict(self) -> dict[str, object]:
        """转为可序列化字典。"""
        return {
            "left_name": self.left_name,
            "right_name": self.right_name,
            "relation": self.relation,
            "sha256_equal": self.sha256_equal,
            "name_similarity": round(self.name_similarity, 4),
            "normalized_name_equal": self.normalized_name_equal,
            "version_marker_left": self.version_marker_left,
            "version_marker_right": self.version_marker_right,
            "sequence_similarity": round(self.sequence_similarity, 4),
            "rapidfuzz_ratio": round(self.rapidfuzz_ratio, 4),
            "rapidfuzz_token_set_ratio": round(self.rapidfuzz_token_set_ratio, 4),
            "text_similarity": round(self.text_similarity, 4),
            "reasons": list(self.reasons),
            "requires_confirmation": self.requires_confirmation,
            "is_auto_merge": False,
        }


def _normalize_text_for_similarity(text: str) -> str:
    """为文本相似度计算做轻量规范化（仅空白压缩，不改语义）。"""
    normalized = unicodedata.normalize("NFKC", text)
    return " ".join(normalized.split())


def compare_records(
    left: FileRecord,
    right: FileRecord,
    *,
    text_version_threshold: float = DEFAULT_TEXT_VERSION_THRESHOLD,
    text_similarity_threshold: float = DEFAULT_TEXT_SIMILAR_THRESHOLD,
    name_similarity_threshold: float = DEFAULT_NAME_SIMILARITY_THRESHOLD,
) -> CompareResult:
    """比较两条文件记录，返回关系分类及依据（纯函数，确定性）。

    分类顺序：
    1. sha256 相同 → ``exact_duplicate``（文件名不同也视为重复）。
    2. 否则计算名称/文本相似度：
       - 若文本相似度 ≥ ``text_version_threshold`` 且（版本标记不同 或 规范化名称相同）
         → ``version_candidate``；
       - 若名称不同但文本相似度 ≥ ``text_similarity_threshold`` 且名称相似度 ≥ 阈值
         且至少一方含版本标记 → ``version_candidate``；
       - 若文本相似度 ≥ ``text_similarity_threshold`` 但无版本线索 → ``similar_not_version``；
       - 其他 → ``unrelated``。
    """
    left_name = left.file_name
    right_name = right.file_name
    result = CompareResult(left_name=left_name, right_name=right_name)

    if not left.sha256 and not right.sha256 and not left.text and not right.text:
        result.reasons.append("缺少 sha256 与文本内容，无法判断关系")
        return result

    if left.sha256 and right.sha256 and left.sha256 == right.sha256:
        result.relation = "exact_duplicate"
        result.sha256_equal = True
        result.reasons.append("SHA-256 完全相同")
        return result

    left_norm = normalize_file_name(left_name)
    right_norm = normalize_file_name(right_name)
    result.normalized_name_equal = bool(left_norm) and left_norm == right_norm
    result.version_marker_left = extract_version_marker(left_name)
    result.version_marker_right = extract_version_marker(right_name)

    result.name_similarity = fuzz.ratio(left_name, right_name) / 100.0

    left_text = _normalize_text_for_similarity(left.text)
    right_text = _normalize_text_for_similarity(right.text)
    if left_text and right_text:
        result.sequence_similarity = difflib.SequenceMatcher(
            None, left_text, right_text, autojunk=False
        ).ratio()
        result.rapidfuzz_ratio = fuzz.ratio(left_text, right_text) / 100.0
        result.rapidfuzz_token_set_ratio = fuzz.token_set_ratio(left_text, right_text) / 100.0
        # 文本相似度取 difflib 与 RapidFuzz 的加权平均，避免单一指标偏差
        result.text_similarity = (
            0.5 * result.sequence_similarity
            + 0.3 * result.rapidfuzz_ratio
            + 0.2 * result.rapidfuzz_token_set_ratio
        )

    markers_differ = (
        result.version_marker_left is not None
        and result.version_marker_right is not None
        and result.version_marker_left != result.version_marker_right
    )
    has_version_hint = bool(
        result.version_marker_left or result.version_marker_right or markers_differ
    )
    name_is_close = (
        result.normalized_name_equal or result.name_similarity >= name_similarity_threshold
    )

    if result.text_similarity >= text_version_threshold and (
        markers_differ or result.normalized_name_equal
    ):
        result.relation = "version_candidate"
        result.requires_confirmation = True
        result.reasons.append(f"文本相似度 {result.text_similarity:.3f} ≥ {text_version_threshold}")
        if markers_differ:
            result.reasons.append(
                f"版本标记不同：{result.version_marker_left} vs {result.version_marker_right}"
            )
        if result.normalized_name_equal:
            result.reasons.append(f"规范化文件名一致：{left_norm}")
        return result

    if (
        result.text_similarity >= text_similarity_threshold
        and name_is_close
        and has_version_hint
        and not result.normalized_name_equal
    ):
        result.relation = "version_candidate"
        result.requires_confirmation = True
        result.reasons.append(
            f"文本相似度 {result.text_similarity:.3f} ≥ {text_similarity_threshold}"
        )
        result.reasons.append(
            f"名称相似度 {result.name_similarity:.3f} ≥ {name_similarity_threshold}"
        )
        result.reasons.append("文件名含版本线索，需要人工确认")
        return result

    if result.text_similarity >= text_similarity_threshold:
        result.relation = "similar_not_version"
        result.reasons.append(
            f"文本相似度 {result.text_similarity:.3f} ≥ {text_similarity_threshold}，但缺少版本线索或规范化名称不一致"
        )
        return result

    result.relation = "unrelated"
    result.reasons.append("未见足够相似度或版本线索")
    return result


@dataclass
class DetectionReport:
    """整批文件的重复/版本候选报告。"""

    exact_duplicates: list[list[str]] = field(default_factory=list)
    version_candidates: list[CompareResult] = field(default_factory=list)
    similar_not_version: list[CompareResult] = field(default_factory=list)
    counted_pairs: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "exact_duplicates": self.exact_duplicates,
            "version_candidates": [c.to_dict() for c in self.version_candidates],
            "similar_not_version": [s.to_dict() for s in self.similar_not_version],
            "counted_pairs": self.counted_pairs,
        }


def detect_version_relations(records: list[FileRecord]) -> DetectionReport:
    """对一批文件记录做两两比较，输出精确重复组、版本候选与相似非版本。

    顺序稳定：按输入顺序的两两组合遍历。不写数据库、不自动合并。
    """
    report = DetectionReport()

    # 精确重复分组（按 sha256）
    by_hash: dict[str, list[str]] = {}
    for record in records:
        if record.sha256:
            by_hash.setdefault(record.sha256, []).append(record.file_name)
    report.exact_duplicates = [names for names in by_hash.values() if len(names) > 1]

    seen_pairs: set[tuple[str, str]] = set()
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            left, right = records[i], records[j]
            result = compare_records(left, right)
            report.counted_pairs += 1
            if result.relation == "exact_duplicate":
                continue
            if result.relation == "version_candidate":
                pair_key = tuple(sorted((left.file_name, right.file_name)))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                report.version_candidates.append(result)
            elif result.relation == "similar_not_version":
                report.similar_not_version.append(result)
    return report
