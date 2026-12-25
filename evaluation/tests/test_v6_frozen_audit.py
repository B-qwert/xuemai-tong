"""v6-frozen 专项审计测试（离线；不读取运行时目录、不需要 API Key 或模型）。"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from xuemai_eval.v6_frozen_audit import audit_v6_frozen

REPO_ROOT = Path(__file__).resolve().parents[2]
V6_DIR = REPO_ROOT / "evaluation" / "datasets" / "v6-frozen"

EXPECTED_CHECK_IDS = {
    "files_present",
    "pinned_file_sha256",
    "parse_files",
    "freeze_status_and_receipt",
    "dataset_counts_and_manifest",
    "human_review_real_scope",
    "history_scope_only_q014_q028",
    "logical_qrels_portable",
    "q029_bcnf_correction",
    "q033_final_minimal_revision",
    "q015_q018_multi_hop_limitation_disclosed",
    "corpus_fingerprint_and_runtime_binding",
}


def _report() -> dict:
    return audit_v6_frozen(V6_DIR, REPO_ROOT)


def test_audit_has_all_frozen_scope_checks_and_only_known_corpus_blocker() -> None:
    report = _report()
    checks = {item["id"]: item for item in report["checks"]}
    assert set(checks) == EXPECTED_CHECK_IDS
    assert report["summary"]["query_count"] == 40
    assert report["summary"]["qrel_count"] == 68
    assert report["summary"]["test_ids"] == [
        "q005",
        "q010",
        "q015",
        "q020",
        "q025",
        "q030",
        "q035",
        "q040",
    ]
    assert report["summary"]["history_scope_ids"] == ["q014", "q028"]
    assert report["summary"]["human_verified"] is False
    assert report["summary"]["human_judgments"] == 28
    assert report["summary"]["human_distinct_questions"] == 20
    disclosure = report["summary"]["limitation_disclosure"]
    assert "multi_hop" in disclosure and "单 child" in disclosure
    # D06 以及经协调人明确授权的 D08/D09/D10 已恢复为 Git 权威 LF 原始字节。
    # 全量专项审计（包括真实语料原始字节重算）必须全部通过。
    for check_id in EXPECTED_CHECK_IDS:
        assert checks[check_id]["ok"] is True, checks[check_id]


def test_d06_matches_authoritative_lf_bytes_after_restore() -> None:
    """D06 的权威原始字节：2062 bytes、36 LF、0 CRLF、无 BOM。"""

    manifest = json.loads(
        (REPO_ROOT / "evaluation" / "docs_manifest.json").read_text(encoding="utf-8")
    )
    docs = {item["file_id"]: item for item in manifest["documents"]}
    payload = (REPO_ROOT / docs["D06"]["relative_path"]).read_bytes()
    assert len(payload) == 2062
    assert payload.count(b"\n") == 36
    assert payload.count(b"\r\n") == 0
    assert not payload.startswith(b"\xef\xbb\xbf")
    assert (
        hashlib.sha256(payload).hexdigest()
        == "d8da5e40ce9d8df16139e7c53db5929c217987b9a577dcf4eea31f9e6235d4d6"
    )


def test_v6_frozen_corpus_matches_disk_fingerprint() -> None:
    meta = json.loads((V6_DIR / "META.json").read_text(encoding="utf-8"))
    manifest = json.loads(
        (REPO_ROOT / "evaluation" / "docs_manifest.json").read_text(encoding="utf-8")
    )
    files = {item["file_id"]: item for item in meta["corpus_fingerprint"]["files"]}
    docs = {item["file_id"]: item for item in manifest["documents"]}
    for file_id, entry in files.items():
        actual = hashlib.sha256(
            (REPO_ROOT / docs[file_id]["relative_path"]).read_bytes()
        ).hexdigest()
        assert actual == entry["file_sha256"], file_id


def test_audit_rejects_tampered_frozen_dataset_copy(tmp_path: Path) -> None:
    tampered = tmp_path / "v6-frozen"
    shutil.copytree(V6_DIR, tampered)
    qrels_path = tampered / "qrels.jsonl"
    rows = [
        json.loads(line)
        for line in qrels_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    # 删除一条逻辑证据；即使其他冻结文件原样复制，也必须在审计中被拒绝。
    rows = [row for row in rows if row["query_id"] != "q029"]
    qrels_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    report = audit_v6_frozen(tampered, REPO_ROOT)
    assert report["ok"] is False
    failed = {item["id"] for item in report["checks"] if not item["ok"]}
    assert "pinned_file_sha256" in failed
    assert "dataset_counts_and_manifest" in failed
    assert "q029_bcnf_correction" in failed
    # qrels 被盗改不影响原始语料指纹；语料检查和 qrels/冻结文件检查应各自独立报告。
    assert "corpus_fingerprint_and_runtime_binding" not in failed
