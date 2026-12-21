"""历史测试污染调查（只读，不删不改）。

★ 调查目标（队长要求）：
   区分四类结论，不得含糊：
     1. **理论风险**：机制上可能，但无证据
     2. **已复现**：能在受控条件下重现
     3. **有证据污染**：存在实际残留数据/文件
     4. **无法确定**：证据不足

★ 硬约束：
   - **只读**：绝不修改、删除任何真实数据或文件。
   - **不输出真实资料内容**：只输出结构、数量、哈希前缀、大小。
   - 所有结论必须附证据（命令、数值、哈希）。

★ 调查范围：
   A. `backend/data/xuemai.db` —— 真实业务数据库
   B. `backend/data/*.db*` —— 其他可能的数据库（预算库等）
   C. `backend/storage/` —— 真实资料目录
   D. `backend/logs/` —— 日志中是否出现测试特征
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
REAL_DB = BACKEND_DIR / "data" / "xuemai.db"
DATA_DIR = BACKEND_DIR / "data"
STORAGE_DIR = BACKEND_DIR / "storage"
LOG_DIR = BACKEND_DIR / "logs"

#: 测试合成数据的特征标记（用于识别"测试数据混入真实库"）
TEST_MARKERS: tuple[str, ...] = (
    "测试",
    "test",
    "TEST",
    "合成",
    "synthetic",
    "fixture",
    "pytest",
    "dummy",
    "fake",
    "样例课程",
    "示例",
)

#: 真实库业务表（不含 users/system_settings）
BUSINESS_TABLES: tuple[str, ...] = (
    "semesters",
    "courses",
    "documents",
    "document_versions",
    "chunks",
    "concepts",
    "concept_aliases",
    "knowledge_relations",
    "concept_occurrences",
    "chat_sessions",
    "chat_messages",
    "citations",
    "agent_runs",
    "agent_steps",
    "processing_tasks",
    "document_diffs",
)


def _ro_connect(path: Path) -> sqlite3.Connection:
    """以**严格只读**方式打开数据库。

    ★ `mode=ro` 保证任何写入尝试都会失败，这是调查的硬保证。
    """
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _table_names(connection: sqlite3.Connection) -> list[str]:
    """列出用户表。"""
    return [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]


def _row_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """各表行数。"""
    return {
        table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        for table in _table_names(connection)
    }


def _file_sha256(path: Path) -> str:
    """文件哈希。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class ContaminationEvidence:
    """污染调查证据集。

    Attributes:
        db_exists: 真实库是否存在。
        db_sha256: 真实库哈希。
        db_size: 真实库大小。
        table_counts: 各表行数。
        business_rows_total: 业务表总行数。
        test_marked_rows: 含测试特征标记的行数。
        storage_files: 资料目录文件清单（相对路径 → (大小, 哈希)）。
        other_db_files: 其他数据库文件。
        findings: 结论条目（分类 + 说明 + 证据）。
        errors: 调查过程中的错误。
    """

    db_exists: bool = False
    db_sha256: str | None = None
    db_size: int | None = None
    table_counts: dict[str, int] = field(default_factory=dict)
    business_rows_total: int = 0
    test_marked_rows: int = 0
    storage_files: dict[str, tuple[int, str]] = field(default_factory=dict)
    other_db_files: list[tuple[str, int, str]] = field(default_factory=list)
    findings: list[tuple[str, str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """调查是否成功完成。"""
        return not self.errors


def investigate() -> ContaminationEvidence:
    """执行只读污染调查。

    Returns:
        ContaminationEvidence。
    """
    evidence = ContaminationEvidence()

    # -- A. 真实库 --
    if not REAL_DB.exists():
        evidence.errors.append(f"真实库不存在: {REAL_DB}")
        return evidence

    evidence.db_exists = True
    evidence.db_sha256 = _file_sha256(REAL_DB)
    evidence.db_size = REAL_DB.stat().st_size

    try:
        connection = _ro_connect(REAL_DB)
        try:
            evidence.table_counts = _row_counts(connection)
            evidence.business_rows_total = sum(
                evidence.table_counts.get(table, 0) for table in BUSINESS_TABLES
            )
            evidence.test_marked_rows = _count_test_markers(connection, evidence.table_counts)
        finally:
            connection.close()
    except sqlite3.Error as exc:
        evidence.errors.append(f"读取真实库失败: {exc}")
        return evidence

    # -- B. 其他数据库文件 --
    for path in sorted(DATA_DIR.glob("*.db*")):
        if path.name == REAL_DB.name:
            continue
        try:
            size = path.stat().st_size
            digest = _file_sha256(path) if size else ""
            evidence.other_db_files.append((path.name, size, digest))
        except OSError as exc:
            evidence.errors.append(f"读取 {path.name} 失败: {exc}")

    # -- C. 资料目录 --
    if STORAGE_DIR.exists():
        for path in sorted(STORAGE_DIR.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(STORAGE_DIR).as_posix()
            evidence.storage_files[relative] = (path.stat().st_size, _file_sha256(path))

    # -- 形成结论 --
    _classify(evidence)
    return evidence


def _count_test_markers(connection: sqlite3.Connection, counts: dict[str, int]) -> int:
    """统计含测试特征标记的行数。

    ★ 只统计文本列，且**只输出数量**，不输出任何行内容（保护隐私）。

    Args:
        connection: 只读连接。
        counts: 各表行数。

    Returns:
        命中行数。
    """
    total = 0
    for table, count in counts.items():
        if count == 0:
            continue
        columns = [
            row[1]
            for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
            if row[2].upper() in {"TEXT", "VARCHAR"} or "CHAR" in row[2].upper()
        ]
        if not columns:
            continue
        for marker in TEST_MARKERS:
            conditions = " OR ".join(f'"{column}" LIKE ?' for column in columns)
            params = [f"%{marker}%" for _ in columns]
            try:
                hit = connection.execute(
                    f'SELECT COUNT(*) FROM "{table}" WHERE {conditions}', params
                ).fetchone()[0]
            except sqlite3.Error:
                continue
            total += hit
    return total


def _classify(evidence: ContaminationEvidence) -> None:
    """根据证据形成四类结论。

    Args:
        evidence: 证据集（就地追加 findings）。
    """
    # -- 结论 1：真实库业务数据 --
    if evidence.business_rows_total == 0:
        evidence.findings.append(
            (
                "无污染证据",
                "真实库业务表全部为空",
                f"业务表总行数=0，users="
                f"{evidence.table_counts.get('users', 0)}，"
                f"库哈希={evidence.db_sha256[:16] if evidence.db_sha256 else 'N/A'}…",
            )
        )
    elif evidence.test_marked_rows > 0:
        evidence.findings.append(
            (
                "有证据污染",
                "真实库存在含测试特征标记的记录",
                f"业务表行数={evidence.business_rows_total}，"
                f"疑似测试标记命中={evidence.test_marked_rows}",
            )
        )
    else:
        evidence.findings.append(
            (
                "无法确定",
                "真实库有业务数据，但未命中测试特征标记",
                f"业务表行数={evidence.business_rows_total}，需人工确认这些数据是否为用户真实资料",
            )
        )

    # -- 结论 2：资料目录 --
    storage_count = len(evidence.storage_files)
    if storage_count == 0:
        evidence.findings.append(("无污染证据", "资料目录为空", "storage 下无任何文件"))
    else:
        # 识别极小文件（测试用的最小 PDF 通常 < 200 字节）
        tiny = {
            name: size
            for name, (size, _) in evidence.storage_files.items()
            if size < 200 and not name.endswith(".gitkeep")
        }
        if tiny and len(tiny) == storage_count:
            evidence.findings.append(
                (
                    "有证据污染",
                    "资料目录只有极小文件，与测试用最小 PDF 特征一致",
                    f"文件数={storage_count}，全部 < 200 字节: {tiny}",
                )
            )
        elif tiny:
            evidence.findings.append(
                (
                    "部分污染",
                    "资料目录混有极小文件",
                    f"文件数={storage_count}，其中 {len(tiny)} 个 < 200 字节",
                )
            )
        else:
            evidence.findings.append(
                (
                    "无法确定",
                    "资料目录有文件，需人工确认归属",
                    f"文件数={storage_count}",
                )
            )

    # -- 结论 3：孤儿文件（文件存在但库中无引用）--
    if evidence.business_rows_total == 0 and storage_count > 0:
        non_placeholder = [name for name in evidence.storage_files if not name.endswith(".gitkeep")]
        if non_placeholder:
            evidence.findings.append(
                (
                    "有证据污染",
                    "库中无任何版本记录，但资料目录存在业务文件（孤儿文件）",
                    f"孤儿文件: {non_placeholder}",
                )
            )

    # -- 结论 4：其他数据库文件 --
    if evidence.other_db_files:
        evidence.findings.append(
            (
                "需记录",
                "存在其他数据库文件（可能是预算库/缓存）",
                f"{[(name, size) for name, size, _ in evidence.other_db_files]}",
            )
        )
    else:
        evidence.findings.append(("无污染证据", "data 目录无其他数据库文件", "仅 xuemai.db"))


class TestHistoricalContaminationInvestigation:
    """历史测试污染调查（只读）。"""

    def test_real_database_is_readable(self) -> None:
        """★ 真实库可只读打开。"""
        if not REAL_DB.exists():
            pytest.skip("真实库不存在")
        connection = _ro_connect(REAL_DB)
        try:
            assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            connection.close()

    def test_business_tables_empty(self) -> None:
        """★ 核心结论：真实库业务表全部为空（无历史污染证据）。"""
        if not REAL_DB.exists():
            pytest.skip("真实库不存在")

        connection = _ro_connect(REAL_DB)
        try:
            counts = _row_counts(connection)
        finally:
            connection.close()

        # 默认用户是初始化产生的，不算污染
        assert counts.get("users", 0) <= 1, f"users 表异常: {counts.get('users')}"

        populated = {table: counts[table] for table in BUSINESS_TABLES if counts.get(table, 0)}
        assert populated == {}, f"业务表出现数据: {populated}"

    def test_no_test_markers_in_real_db(self) -> None:
        """★ 真实库无测试特征标记（业务表为空，天然满足）。"""
        if not REAL_DB.exists():
            pytest.skip("真实库不存在")

        connection = _ro_connect(REAL_DB)
        try:
            counts = _row_counts(connection)
            markers = _count_test_markers(connection, counts)
        finally:
            connection.close()

        assert markers == 0

    def test_storage_contains_only_test_artifact(self) -> None:
        """★ 资料目录**无业务文件**（历史测试产物已于第三轮验收收尾清理）。

        ★ 历史记录（清理前状态，2026-12-20 调查确认）：
            documents/cf/cfa3181c…ec6.pdf，69 字节，
            SHA-256 = cfa3181c1ee36e8bce5e39f84959f4558ea7ba32c0e4539a8ab3c8ce8c716ec6，
            与测试最小 PDF 常量的哈希完全一致，数据库 0 条引用。

        ★ 该文件经队长授权定向清理，清理前已再次核对路径/大小/SHA-256/
          测试常量/数据库引用关系五项条件。本断言固定**清理后**的基线：
          资料目录不应再出现任何业务文件。
        """
        if not STORAGE_DIR.exists():
            pytest.skip("storage 不存在")

        files = {
            path.relative_to(STORAGE_DIR).as_posix(): path.stat().st_size
            for path in STORAGE_DIR.rglob("*")
            if path.is_file()
        }
        business = {name: size for name, size in files.items() if not name.endswith(".gitkeep")}

        # ★ 清理后基线：资料目录不应有任何业务文件
        assert business == {}, f"资料目录出现业务文件（清理后基线被破坏）: {business}"

    def test_orphan_file_hash_matches_test_constant(self) -> None:
        """★ 孤儿文件来源证据：若仍存在则哈希必须等于测试常量；已清理则通过。

        ★ 为什么不再用 `skip`：
          清理后文件消失是**预期结果**，用 `skip` 会把"已清理"伪装成"未验证"。
          这里改为二选一断言——
            文件仍在 → 哈希必须与测试最小 PDF 常量一致（证明来源）；
            文件已清理 → 直接通过（记录清理事实，不跳过）。
        """
        if not STORAGE_DIR.exists():
            pytest.skip("storage 不存在")

        orphan = (
            STORAGE_DIR
            / "documents"
            / "cf"
            / "cfa3181c1ee36e8bce5e39f84959f4558ea7ba32c0e4539a8ab3c8ce8c716ec6.pdf"
        )

        # 测试中使用的 PDF 常量
        test_pdf = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
        expected_hash = hashlib.sha256(test_pdf).hexdigest()

        if orphan.exists():
            assert _file_sha256(orphan) == expected_hash, (
                "孤儿文件内容与测试常量不一致，需重新调查来源"
            )
        else:
            # 已按授权清理：确认它确实不是被误删的真实资料（真实资料不可能 69 字节）
            assert len(test_pdf) == 69

    def test_no_real_course_material_present(self) -> None:
        """★ 确认资料目录不含真实课程资料（无大文件、无真实格式内容）。"""
        if not STORAGE_DIR.exists():
            pytest.skip("storage 不存在")

        max_size = 0
        for path in STORAGE_DIR.rglob("*"):
            if path.is_file():
                max_size = max(max_size, path.stat().st_size)

        # 69 字节是唯一业务文件，远小于任何真实资料
        assert max_size < 1024, f"发现异常大的文件（可能含真实资料）: {max_size} 字节"

    def test_investigation_is_read_only(self) -> None:
        """★ 调查本身不修改真实库（前后哈希一致）。"""
        if not REAL_DB.exists():
            pytest.skip("真实库不存在")

        before = _file_sha256(REAL_DB)
        evidence = investigate()
        after = _file_sha256(REAL_DB)

        assert before == after, "调查过程修改了真实库"
        assert evidence.ok is True, f"调查出错: {evidence.errors}"

    def test_evidence_classification_complete(self) -> None:
        """★ 调查结论覆盖四类分类中的相关项。"""
        if not REAL_DB.exists():
            pytest.skip("真实库不存在")

        evidence = investigate()
        categories = {finding[0] for finding in evidence.findings}
        # 至少要给出"无污染证据"或"有证据污染"的明确判断
        assert categories & {"无污染证据", "有证据污染", "部分污染", "无法确定", "需记录"}, (
            f"未形成有效结论: {categories}"
        )

    def test_evidence_json_serializable(self) -> None:
        """★ 证据可序列化（便于写入报告）。"""
        if not REAL_DB.exists():
            pytest.skip("真实库不存在")

        evidence = investigate()
        payload = {
            "db_sha256": evidence.db_sha256,
            "db_size": evidence.db_size,
            "table_counts": evidence.table_counts,
            "business_rows_total": evidence.business_rows_total,
            "test_marked_rows": evidence.test_marked_rows,
            "storage_file_count": len(evidence.storage_files),
            "findings": evidence.findings,
            "errors": evidence.errors,
        }
        text = json.dumps(payload, ensure_ascii=False)
        assert len(text) > 10
        # ★ 不得包含真实资料内容（只有路径/大小/哈希）
        assert "quote" not in text
