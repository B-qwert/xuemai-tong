"""Cross-platform deterministic bytes for the sample generator's text files."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
GENERATOR = REPO_ROOT / "sample-data" / "generate_samples.py"
SAMPLE_ROOT = REPO_ROOT / "sample-data" / "public"

EXPECTED = {
    "markdown/2025-2026-1_数据库原理_笔记_01.md": (
        "d8da5e40ce9d8df16139e7c53db5929c217987b9a577dcf4eea31f9e6235d4d6",
        2062,
        36,
    ),
    "markdown/2025-2026-1_数据库原理_笔记_02.md": (
        "55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc",
        3335,
        41,
    ),
    "markdown/2025-2026-1_数据库原理_易混概念辨析_01.md": (
        "8be595329e0644d38d3a5a8dcd849e9d93c62481fdc313625a477585e4667157",
        1556,
        16,
    ),
    "txt/2024-2025-1_程序设计基础_笔记_01.txt": (
        "06121c594f5b4d3a808c198202ba4a3cc539f3d32ba49717786c79dc6ccb3ed8",
        1298,
        18,
    ),
    "txt/2024-2025-1_程序设计基础_笔记_02.txt": (
        "06121c594f5b4d3a808c198202ba4a3cc539f3d32ba49717786c79dc6ccb3ed8",
        1298,
        18,
    ),
}


def _load_generator():
    spec = importlib.util.spec_from_file_location("stage08_sample_generator_test", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_generator_text_bytes_are_lf_on_temp_root_and_repository_is_untouched(tmp_path):
    before = {path: _sha256(SAMPLE_ROOT / path) for path in sorted(EXPECTED)}
    module = _load_generator()
    target = tmp_path / "public"
    module.main(target)

    for relative, (expected_sha, expected_size, expected_lf) in EXPECTED.items():
        value = (target / relative).read_bytes()
        assert len(value) == expected_size
        assert hashlib.sha256(value).hexdigest() == expected_sha
        assert value.count(b"\n") == expected_lf
        assert b"\r\n" not in value
        assert not value.startswith(b"\xef\xbb\xbf")
        assert value.endswith(b"\n")

    # Exact duplicate relationships survive the deterministic text write.
    assert (target / "pdf/2024-2025-2_数据结构_课件_01.pdf").read_bytes() == (
        target / "pdf/2024-2025-2_数据结构_课件_02.pdf"
    ).read_bytes()
    assert (target / "txt/2024-2025-1_程序设计基础_笔记_01.txt").read_bytes() == (
        target / "txt/2024-2025-1_程序设计基础_笔记_02.txt"
    ).read_bytes()
    assert before == {path: _sha256(SAMPLE_ROOT / path) for path in sorted(before)}


def test_generator_has_no_platform_newline_text_writes():
    source = GENERATOR.read_text(encoding="utf-8")
    assert ".write_text(" not in source
    assert 'path.write_bytes(text.encode("utf-8"))' in source
    assert "def main(root: Path | None = None)" in source
