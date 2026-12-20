"""孤儿文件清理专项测试（第三轮 · 任务四）。

★ 覆盖队长要求：
   - 孤儿文件应具备可识别、可清理机制。
   - 清理操作必须验证归属及引用关系。
   - 清理失败必须有明确记录。
   - 不得错误删除仍被有效记录引用的文件。
   - 不得删除受管目录之外的文件。

★ 所有测试都在 `tmp_path` 下构造，**绝不触碰**真实 `backend/storage/`。
"""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

#: 脚本路径
SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent.parent.parent / "scripts" / "cleanup_orphans.py"
)


def _load_module():
    """动态加载清理脚本（`scripts/` 不是包）。"""
    import sys

    spec = importlib.util.spec_from_file_location("cleanup_orphans", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # ★ 必须先注册到 `sys.modules`：`@dataclass` 装饰器会通过
    #   `sys.modules[cls.__module__]` 解析字符串注解，未注册会抛 AttributeError。
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cleanup():
    """清理模块。"""
    return _load_module()


@pytest.fixture
def fake_env(tmp_path: Path) -> tuple[Path, Path]:
    """构造一个假的数据库 + 存储目录。

    Returns:
        (数据库路径, 存储根目录)。
    """
    db_path = tmp_path / "test.db"
    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute(
            "CREATE TABLE document_versions (id TEXT PRIMARY KEY, file_path TEXT NOT NULL)"
        )
        connection.commit()
    finally:
        connection.close()

    storage_root = tmp_path / "storage"
    (storage_root / "documents" / "ab").mkdir(parents=True)
    return db_path, storage_root


def _add_version(db_path: Path, *, version_id: str, file_path: str) -> None:
    """插入一条版本记录。"""
    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute(
            "INSERT INTO document_versions (id, file_path) VALUES (?, ?)",
            (version_id, file_path),
        )
        connection.commit()
    finally:
        connection.close()


class TestOrphanDetection:
    """1. 孤儿文件识别。"""

    def test_detects_orphan_file(self, cleanup, fake_env) -> None:
        """★ 无记录引用的文件被识别为孤儿。"""
        db_path, storage_root = fake_env
        orphan = storage_root / "documents" / "ab" / "orphan.pdf"
        orphan.write_bytes(b"%PDF-1.4 test")

        report = cleanup.scan_orphans(db_path, storage_root)

        assert report.ok is True
        assert len(report.orphan_files) == 1
        assert report.orphan_files[0][0] == orphan
        assert report.orphan_bytes == len(b"%PDF-1.4 test")

    def test_referenced_file_not_orphan(self, cleanup, fake_env) -> None:
        """★ 有记录引用的文件**不是**孤儿。"""
        db_path, storage_root = fake_env
        referenced = storage_root / "documents" / "ab" / "good.pdf"
        referenced.write_bytes(b"%PDF-1.4 good")
        _add_version(db_path, version_id="v1", file_path="documents/ab/good.pdf")

        report = cleanup.scan_orphans(db_path, storage_root)

        assert report.orphan_files == []
        assert report.referenced_paths == {"documents/ab/good.pdf"}

    def test_mixed_files(self, cleanup, fake_env) -> None:
        """★ 混合场景：只挑出真正的孤儿。"""
        db_path, storage_root = fake_env
        good = storage_root / "documents" / "ab" / "good.pdf"
        orphan1 = storage_root / "documents" / "ab" / "o1.pdf"
        orphan2 = storage_root / "documents" / "ab" / "o2.txt"
        for path in (good, orphan1, orphan2):
            path.write_bytes(b"data")
        _add_version(db_path, version_id="v1", file_path="documents/ab/good.pdf")

        report = cleanup.scan_orphans(db_path, storage_root)

        assert len(report.orphan_files) == 2
        assert good not in [path for path, _ in report.orphan_files]

    def test_gitkeep_ignored(self, cleanup, fake_env) -> None:
        """★ `.gitkeep` 等占位文件不算孤儿。"""
        db_path, storage_root = fake_env
        (storage_root / "documents" / ".gitkeep").write_bytes(b"")

        report = cleanup.scan_orphans(db_path, storage_root)

        assert report.orphan_files == []
        assert report.total_files == 0

    def test_missing_files_detected(self, cleanup, fake_env) -> None:
        """★ 反向孤儿（记录存在但文件缺失）被识别，且**不自动修复**。"""
        db_path, storage_root = fake_env
        _add_version(db_path, version_id="v1", file_path="documents/ab/gone.pdf")

        report = cleanup.scan_orphans(db_path, storage_root)

        assert len(report.missing_files) == 1
        assert report.missing_files[0][0] == "documents/ab/gone.pdf"


class TestDryRunDefault:
    """2. 默认只报告，不删除。"""

    def test_dry_run_deletes_nothing(self, cleanup, fake_env) -> None:
        """★ 默认模式**不删除任何文件**。"""
        db_path, storage_root = fake_env
        orphan = storage_root / "documents" / "ab" / "orphan.pdf"
        orphan.write_bytes(b"data")

        report = cleanup.scan_orphans(db_path, storage_root, delete=False)

        assert orphan.exists(), "默认模式删除了文件"
        assert report.deleted == []

    def test_delete_mode_removes_orphan(self, cleanup, fake_env) -> None:
        """★ `delete=True` 才真正删除孤儿。"""
        db_path, storage_root = fake_env
        orphan = storage_root / "documents" / "ab" / "orphan.pdf"
        orphan.write_bytes(b"data")

        report = cleanup.scan_orphans(db_path, storage_root, delete=True)

        assert not orphan.exists()
        assert report.deleted == [orphan]

    def test_delete_mode_keeps_referenced(self, cleanup, fake_env) -> None:
        """★ 删除模式**绝不**删除有引用的文件。"""
        db_path, storage_root = fake_env
        good = storage_root / "documents" / "ab" / "good.pdf"
        good.write_bytes(b"data")
        _add_version(db_path, version_id="v1", file_path="documents/ab/good.pdf")

        cleanup.scan_orphans(db_path, storage_root, delete=True)

        assert good.exists(), "删除了仍被引用的文件"


class TestPathSafety:
    """3. 路径安全校验。"""

    def test_rejects_path_outside_root(self, cleanup, tmp_path: Path) -> None:
        """★ 拒绝删除受管根目录之外的文件。"""
        storage_root = tmp_path / "storage"
        storage_root.mkdir()
        outside = tmp_path / "outside.pdf"
        outside.write_bytes(b"data")

        assert cleanup._is_safe_path(outside, storage_root) is False
        assert outside.exists()

    def test_rejects_directory(self, cleanup, tmp_path: Path) -> None:
        """★ 拒绝删除目录。"""
        storage_root = tmp_path / "storage"
        (storage_root / "documents").mkdir(parents=True)
        assert cleanup._is_safe_path(storage_root / "documents", storage_root) is False

    def test_rejects_disallowed_extension(self, cleanup, tmp_path: Path) -> None:
        """★ 拒绝删除扩展名不在允许集合内的文件。"""
        storage_root = tmp_path / "storage"
        (storage_root / "documents").mkdir(parents=True)
        weird = storage_root / "documents" / "x.exe"
        weird.write_bytes(b"data")

        assert cleanup._is_safe_path(weird, storage_root) is False

    def test_accepts_valid_file(self, cleanup, tmp_path: Path) -> None:
        """合法文件通过校验。"""
        storage_root = tmp_path / "storage"
        (storage_root / "documents").mkdir(parents=True)
        valid = storage_root / "documents" / "ok.pdf"
        valid.write_bytes(b"data")

        assert cleanup._is_safe_path(valid, storage_root) is True

    def test_symlink_rejected(self, cleanup, tmp_path: Path) -> None:
        """★ 拒绝删除符号链接（防止借链接删到外部文件）。"""
        storage_root = tmp_path / "storage"
        (storage_root / "documents").mkdir(parents=True)
        target = tmp_path / "target.pdf"
        target.write_bytes(b"data")
        link = storage_root / "documents" / "link.pdf"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            pytest.skip("当前环境不支持创建符号链接")

        assert cleanup._is_safe_path(link, storage_root) is False
        assert target.exists()


class TestErrorHandling:
    """4. 失败必须有明确记录。"""

    def test_missing_db_reports_error(self, cleanup, tmp_path: Path) -> None:
        """数据库不存在 → 明确错误。"""
        report = cleanup.scan_orphans(tmp_path / "nope.db", tmp_path / "storage")
        assert report.ok is False
        assert any("数据库" in error for error in report.errors)

    def test_missing_storage_reports_error(self, cleanup, fake_env) -> None:
        """存储目录不存在 → 明确错误。"""
        db_path, _ = fake_env
        report = cleanup.scan_orphans(db_path, Path("no-such-dir-xyz"))
        assert report.ok is False
        assert any("存储根目录" in error for error in report.errors)

    def test_delete_failure_recorded(
        self, cleanup, fake_env, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 删除失败逐条记录，不中断流程。"""
        db_path, storage_root = fake_env
        orphan = storage_root / "documents" / "ab" / "locked.pdf"
        orphan.write_bytes(b"data")

        original_unlink = Path.unlink

        def _boom(self, *args, **kwargs):
            if self.name == "locked.pdf":
                raise PermissionError("模拟文件被占用")
            return original_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", _boom)

        report = cleanup.scan_orphans(db_path, storage_root, delete=True)

        assert len(report.delete_failures) == 1
        assert "占用" in report.delete_failures[0][1]
        assert report.deleted == []
        # ★ 扫描本身仍成功完成
        assert report.ok is True


class TestFileHashHelper:
    """删除前留痕能力。"""

    def test_hash_matches_hashlib(self, cleanup, tmp_path: Path) -> None:
        """文件哈希计算正确。"""
        import hashlib

        path = tmp_path / "x.pdf"
        payload = b"%PDF-1.4 hello"
        path.write_bytes(payload)

        assert cleanup._file_sha256(path) == hashlib.sha256(payload).hexdigest()


class TestCliEntry:
    """命令行入口。"""

    def test_cli_dry_run_returns_zero(self, cleanup, fake_env, capsys) -> None:
        """★ 只报告模式返回 0，且不删除。"""
        db_path, storage_root = fake_env
        orphan = storage_root / "documents" / "ab" / "orphan.pdf"
        orphan.write_bytes(b"data")

        code = cleanup.main(["--db", str(db_path), "--storage", str(storage_root)])

        assert code == 0
        assert orphan.exists()
        captured = capsys.readouterr()
        assert "只报告" in captured.out

    def test_cli_delete_flag(self, cleanup, fake_env) -> None:
        """★ `--delete` 才删除。"""
        db_path, storage_root = fake_env
        orphan = storage_root / "documents" / "ab" / "orphan.pdf"
        orphan.write_bytes(b"data")

        code = cleanup.main(["--db", str(db_path), "--storage", str(storage_root), "--delete"])

        assert code == 0
        assert not orphan.exists()

    def test_cli_missing_db_returns_one(self, cleanup, tmp_path: Path) -> None:
        """数据库缺失 → 退出码 1。"""
        code = cleanup.main(["--db", str(tmp_path / "nope.db"), "--storage", str(tmp_path)])
        assert code == 1


class TestRealStorageSafety:
    """★ 安全：测试绝不触碰真实 storage 目录。"""

    def test_all_scans_use_fake_env(self) -> None:
        """★ 本文件所有 `scan_orphans` 调用都基于 `fake_env`/`tmp_path`。"""
        import re

        source = Path(__file__).read_text(encoding="utf-8")
        offenders = []
        for match in re.finditer(r"cleanup\.scan_orphans\(\s*([A-Za-z_][A-Za-z0-9_]*)", source):
            argument = match.group(1)
            if argument in {"db_path", "tmp_path", "fake_env"}:
                continue
            offenders.append(argument)
        assert offenders == [], f"发现非 tmp_path 派生的扫描调用: {offenders}"

    def test_script_has_no_hardcoded_real_path(self) -> None:
        """★ 脚本不硬编码真实数据路径（由参数传入）。

        ★ 只检查**代码行**（`Path(...)` / 字符串常量赋值），
          文档字符串里的用法示例允许出现 `xuemai.db`。
        """
        source = SCRIPT_PATH.read_text(encoding="utf-8")
        in_docstring = False
        code_lines: list[str] = []
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.count('"""') == 1 or stripped.count('r"""') == 1:
                in_docstring = not in_docstring
                continue
            if in_docstring or stripped.startswith("#"):
                continue
            code_lines.append(line)
        code = "\n".join(code_lines)

        assert "backend/data" not in code
        assert "xuemai.db" not in code
