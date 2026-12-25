"""v6-frozen 正式数据集专项审计（阶段八成员B P0任务四）。

只做离线文件校验：不访问网络、不调用模型、不读取仓库外的临时运行时目录。
真实运行时的来源绑定由 ``xuemai_eval.source_binding`` 在执行前独立守卫。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

V6_FROZEN_META_SHA256 = (
    "11c0d2458b6ff4b6c86f7831c04612511762eb4938899c29542351f0245c6173"
)
V6_FROZEN_QUERIES_SHA256 = (
    "503fc2d619cbc54382c4114d7aedbd16d762e613b4aa1a05f28deccac50891fd"
)
V6_FROZEN_QRELS_SHA256 = (
    "96733eb1935086e4452151b4609ce2784d0380efc10a49d7462e1d25fae49e03"
)
V6_FROZEN_RECEIPT_SHA256 = (
    "3df1d527a75a2e2617654a06db0bda56aec993bfa15fe1019ed27cbc68822ac7"
)
V6_CORPUS_COMBINED_SHA256 = (
    "f8750363dab249256184ef722a327241f83de6a44c2e8bdb1b46bb7167aa6ae8"
)
V6_D07_FILE_SHA256 = "55cf941a406b4cbb7e7a1875fdd15ff1f024edb24db5810cb750f8e420d673fc"
V6_DOCS_MANIFEST_SHA256 = (
    "3135ea151dca554f8e3bb52ea95531a953d8dfda144aad04afa68bb9ecb42a00"
)
V6_PARSER_INVENTORY_SHA256 = (
    "34a4686a7c43bcea9b16c1aa22c7a772c64dbcb4ccce913d3c614dd0a7508001"
)
V6_INDEX_BUILD_ID = "stage07-delivery-6cb4287151de"
V6_RUNTIME_QRELS_SHA256 = (
    "1ff4a00289d2c7a9c763718a7865c079a54b08ba684f5d94a08e4733102b934d"
)
V6_RUNTIME_MAP_SHA256 = (
    "7f8b9cfd295cbf379daf9c4aa4449461509fba1156b53f820252373019b72310"
)
V6_RUNTIME_MANIFEST_STATE_SHA256 = (
    "8621736dbf20cf9e2df25d629adb0f7054b268d0f697b6b83e2266e0d9b2ef73"
)
V6_TEST_IDS = ("q005", "q010", "q015", "q020", "q025", "q030", "q035", "q040")
V6_HISTORY_ONLY_IDS = ("q014", "q028")
V6_D06_VERSION_ID = "93552cd1-e7de-4506-ac58-973d7aff1b5b"
V6_D07_VERSION_ID = "6a30d751-9ce8-440b-b318-053e35ad6990"
V6_REVIEWED_IDS = (
    "q001",
    "q003",
    "q005",
    "q007",
    "q009",
    "q010",
    "q011",
    "q012",
    "q013",
    "q014",
    "q015",
    "q016",
    "q020",
    "q025",
    "q028",
    "q029",
    "q030",
    "q032",
    "q035",
    "q040",
)
V6_UNREVIEWED_IDS = (
    "q002",
    "q004",
    "q006",
    "q008",
    "q017",
    "q018",
    "q019",
    "q021",
    "q022",
    "q023",
    "q024",
    "q026",
    "q027",
    "q031",
    "q033",
    "q034",
    "q036",
    "q037",
    "q038",
    "q039",
)
V6_TYPE_COUNTS = {
    "ambiguous": 1,
    "cross_semester": 12,
    "multi_hop": 6,
    "no_answer": 6,
    "single_hop": 15,
}
Bcnf_OLD_WRONG_TEXT = "决定因素都是候选键"
MULTI_HOP_LIMITATION_DISCLOSURE = (
    "q015/q018 按逻辑证据段分类为 multi_hop，但 v6 实际单 child 覆盖完整答案，"
    "一次 child 命中即可取得完整证据；不得夸大为复杂链式推理或必定多次检索。"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(json.loads(line))
    return items


class _Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, check_id: str, ok: bool, detail: str) -> None:
        self.items.append({"id": check_id, "ok": bool(ok), "detail": detail})

    def run(self, check_id: str, func: Any) -> None:
        try:
            detail = func()
        except Exception as exc:  # noqa: BLE001 - 每个检查项捕获异常并记为 failed
            self.add(check_id, False, f"{type(exc).__name__}: {exc}")
        else:
            self.add(check_id, True, str(detail))


def audit_v6_frozen(dataset_dir: Path, repo_root: Path) -> dict[str, Any]:
    """Return a JSON-serializable audit report for the frozen v6 dataset."""

    dataset_dir = Path(dataset_dir)
    repo_root = Path(repo_root)
    checks = _Checks()
    meta_path = dataset_dir / "META.json"
    queries_path = dataset_dir / "queries.jsonl"
    qrels_path = dataset_dir / "qrels.jsonl"
    receipt_path = dataset_dir / "FREEZE_RECEIPT.json"
    ledger_path = dataset_dir / "human_decisions_final_v6_2026_12_24.json"
    manifest_path = repo_root / "evaluation" / "docs_manifest.json"
    inventory_path = (
        repo_root / "evaluation" / "reports" / "stage07-parser-inventory.json"
    )

    def files_present() -> str:
        missing = [
            p.name
            for p in (
                meta_path,
                queries_path,
                qrels_path,
                receipt_path,
                manifest_path,
                inventory_path,
            )
            if not p.is_file()
        ]
        if missing:
            raise FileNotFoundError(f"missing files: {missing}")
        return (
            "META/queries/qrels/FREEZE_RECEIPT/docs_manifest/parser_inventory present"
        )

    checks.run("files_present", files_present)

    def pinned_hashes() -> str:
        expected = {
            meta_path: V6_FROZEN_META_SHA256,
            queries_path: V6_FROZEN_QUERIES_SHA256,
            qrels_path: V6_FROZEN_QRELS_SHA256,
            receipt_path: V6_FROZEN_RECEIPT_SHA256,
            manifest_path: V6_DOCS_MANIFEST_SHA256,
            inventory_path: V6_PARSER_INVENTORY_SHA256,
        }
        mismatches = []
        for path, want in expected.items():
            actual = sha256_file(path)
            if actual != want:
                mismatches.append(f"{path.name}: {actual} != {want}")
        if mismatches:
            raise AssertionError("; ".join(mismatches))
        return "8 pinned file SHA-256 values match"

    checks.run("pinned_file_sha256", pinned_hashes)

    meta: dict[str, Any] = {}
    queries: list[dict[str, Any]] = []
    qrels: list[dict[str, Any]] = []
    receipt: dict[str, Any] = {}

    def parse_files() -> str:
        nonlocal meta, queries, qrels, receipt
        meta = _load_json(meta_path)
        queries = _load_jsonl(queries_path)
        qrels = _load_jsonl(qrels_path)
        receipt = _load_json(receipt_path)
        return f"queries={len(queries)} qrels={len(qrels)}"

    checks.run("parse_files", parse_files)

    def freeze_fields() -> str:
        assert meta.get("dataset_version") == "v6-frozen"
        assert meta.get("frozen") is True
        assert meta.get("human_verified") is False
        assert meta.get("human_review_required") is True
        assert meta.get("status") == "FROZEN_STAGE_07_G1_AUTHORIZED"
        assert receipt.get("dataset_version") == "v6-frozen"
        assert receipt.get("frozen") is True
        assert receipt.get("frozen_from") == "v6-candidate"
        assert receipt.get("authorized_gate") == "G1"
        assert meta["freeze_authorization"]["authorized"] is True
        assert meta["freeze_authorization"]["gate"] == "G1"
        assert receipt["frozen_meta_sha256"] == V6_FROZEN_META_SHA256
        assert receipt["queries_sha256"] == V6_FROZEN_QUERIES_SHA256
        assert receipt["qrels_sha256"] == V6_FROZEN_QRELS_SHA256
        assert (
            receipt["corpus_fingerprint_combined_sha256"] == V6_CORPUS_COMBINED_SHA256
        )
        assert receipt["d07_sha256"] == V6_D07_FILE_SHA256
        assert receipt["index_build_id"] == V6_INDEX_BUILD_ID
        assert receipt["index_rebuilt_for_freeze"] is False
        assert receipt["runtime_qrels_sha256"] == V6_RUNTIME_QRELS_SHA256
        return "frozen=true, G1 authorized, receipt hashes match pinned values"

    checks.run("freeze_status_and_receipt", freeze_fields)

    def counts() -> str:
        assert meta["query_count"] == 40
        assert meta["qrel_count"] == 68
        assert meta["split_counts"] == {"tune": 32, "test": 8}
        assert meta["type_counts"] == V6_TYPE_COUNTS
        assert len(queries) == 40
        assert len({q["id"] for q in queries}) == 40
        assert len(qrels) == 68
        test_ids = tuple(q["id"] for q in queries if q["split"] == "test")
        assert test_ids == V6_TEST_IDS
        splits = {
            s: sum(1 for q in queries if q["split"] == s) for s in ("tune", "test")
        }
        assert splits == {"tune": 32, "test": 8}
        types = {t: sum(1 for q in queries if q["type"] == t) for t in V6_TYPE_COUNTS}
        assert types == V6_TYPE_COUNTS
        return "40 queries / 68 qrels / tune32:test8 / fixed test IDs / type counts"

    checks.run("dataset_counts_and_manifest", counts)

    def human_scope() -> str:
        assert all(q.get("human_verified") is False for q in queries)
        assert all(r.get("human_verified") is False for r in qrels)
        cov = meta["human_decision_coverage"]
        assert cov["round1_judgments"] == 15
        assert cov["round2_judgments"] == 10
        assert cov["round3_final_new_question_judgments"] == 3
        assert cov["total_judgments"] == 28
        assert cov["distinct_questions"] == 20
        assert cov["covered_test_questions"] == 8
        assert cov["covered_tune_questions"] == 12
        assert cov["unreviewed_questions"] == 20
        assert cov["central_decisions_first_six"] == 6
        assert cov["final_legacy_decisions"] == 3
        assert (
            cov[
                "central_and_legacy_are_policy_authorizations_not_per_question_judgments"
            ]
            is True
        )
        assert cov["q033_minimal_revision_not_added_to_coverage"] is True
        reviewed = tuple(sorted(cov["covered_test_ids"] + cov["covered_tune_ids"]))
        assert reviewed == tuple(sorted(V6_REVIEWED_IDS))
        assert tuple(cov["unreviewed_ids"]) == V6_UNREVIEWED_IDS
        assert set(cov["unreviewed_ids"]) | set(reviewed) == {q["id"] for q in queries}
        assert tuple(sorted(cov["covered_test_ids"])) == V6_TEST_IDS
        ledger = _load_json(ledger_path)
        assert ledger["coverage"]["total_judgments"] == 28
        assert ledger["coverage"]["distinct_questions"] == 20
        assert (
            ledger["coverage"][
                "central_and_legacy_are_policy_authorizations_not_per_question_judgments"
            ]
            is True
        )
        assert "不得伪造签名/Kappa/一致性/通过率" in ledger["note"]
        return "28 per-question judgments / 20 distinct / 12 tune + 8 test / human_verified false"

    checks.run("human_review_real_scope", human_scope)

    def history_scope() -> str:
        with_history = [q for q in queries if q.get("history_scope")]
        assert [q["id"] for q in with_history] == list(V6_HISTORY_ONLY_IDS)
        q014 = next(q for q in queries if q["id"] == "q014")
        q028 = next(q for q in queries if q["id"] == "q028")
        for q, file_ids in ((q014, ["D06", "D07"]), (q028, ["D06"])):
            scope = q["history_scope"]
            assert scope["include_history"] is True
            assert scope["file_ids"] == file_ids
            assert scope["runtime_index_build_id"] == V6_INDEX_BUILD_ID
        assert q014["history_scope"]["version_ids"] == [
            V6_D06_VERSION_ID,
            V6_D07_VERSION_ID,
        ]
        assert q028["history_scope"]["version_ids"] == [V6_D06_VERSION_ID]
        assert all(
            q.get("history_scope") is None
            for q in queries
            if q["id"] not in V6_HISTORY_ONLY_IDS
        )
        return "history_scope only q014 (D06+D07) and q028 (D06), bound to v6 build/version IDs"

    checks.run("history_scope_only_q014_q028", history_scope)

    def logical_qrels() -> str:
        assert all(r.get("chunk_id") is None for r in qrels)
        assert all(r.get("query_id") in {q["id"] for q in queries} for r in qrels)
        assert all(r.get("doc_id") for r in qrels)
        assert all("evidence_quote" in r for r in qrels)
        return "68 logical qrels, chunk_id=null (portable, not runtime IDs)"

    checks.run("logical_qrels_portable", logical_qrels)

    def q029() -> str:
        query = next(q for q in queries if q["id"] == "q029")
        rows = [r for r in qrels if r["query_id"] == "q029"]
        assert len(rows) == 1
        row = rows[0]
        assert row["doc_id"] == "D07" and row["para_index"] == 8
        assert row["necessary"] is True and row["grade"] == 2
        assert "超键" in row["evidence_quote"] and "Superkey" in row["evidence_quote"]
        assert Bcnf_OLD_WRONG_TEXT not in row["evidence_quote"]
        assert "必须是该关系模式的候选键" not in row["evidence_quote"]
        assert row["review_action"] == "final_decision_B_authorized_BCNF_correction"
        points = " ".join(query["expected_answer_points"])
        assert "超键" in points and "Superkey" in points
        assert Bcnf_OLD_WRONG_TEXT not in points
        assert query["type"] == "single_hop" and query["split"] == "tune"
        return "q029 uses D07 p8 corrected superkey text and correct answer points"

    checks.run("q029_bcnf_correction", q029)

    def q033() -> str:
        query = next(q for q in queries if q["id"] == "q033")
        rows = [r for r in qrels if r["query_id"] == "q033"]
        assert len(rows) == 1
        row = rows[0]
        assert row["doc_id"] == "D04" and row["para_index"] == 4
        assert row["review_action"] == "v6_final_minimal_revision"
        points = " ".join(query["expected_answer_points"])
        assert "数组" in points and "链表" in points and "时间复杂度" in points
        assert query["type"] == "single_hop" and query["split"] == "tune"
        return "q033 uses D04 p4 final minimal revision with array/linked-list complexity points"

    checks.run("q033_final_minimal_revision", q033)

    def multi_hop_limitation() -> str:
        q015 = next(q for q in queries if q["id"] == "q015")
        q018 = next(q for q in queries if q["id"] == "q018")
        assert q015["type"] == "multi_hop" and q018["type"] == "multi_hop"
        notes15 = q015["notes"].lower()
        notes18 = q018["notes"].lower()
        assert "child" in notes15 and (
            "局限" in q015["notes"] or "覆盖限制" in q015["notes"]
        )
        assert "child" in notes18 and (
            "披露" in q018["notes"] or "局限" in q018["notes"]
        )
        assert {e["doc_id"] for e in q015["expected_evidence"]} >= {"D07", "D08"}
        assert {
            e["para_index"] for e in q015["expected_evidence"] if e["doc_id"] == "D07"
        } == {
            10,
            11,
        }
        assert {
            e["para_index"] for e in q018["expected_evidence"] if e["doc_id"] == "D07"
        } == {
            14,
            15,
        }
        assert "q015/q018" in json.dumps(meta, ensure_ascii=False)
        return MULTI_HOP_LIMITATION_DISCLOSURE

    checks.run("q015_q018_multi_hop_limitation_disclosed", multi_hop_limitation)

    def corpus() -> str:
        fp = meta["corpus_fingerprint"]
        assert fp["schema_version"] == "stage07-final-corpus-fingerprint-v1"
        assert fp["combined_sha256"] == V6_CORPUS_COMBINED_SHA256
        assert fp["file_count"] == 10 and fp["unique_sha_count"] == 8
        assert fp["d07_file_sha256"] == V6_D07_FILE_SHA256
        assert fp["docs_manifest_sha256"] == V6_DOCS_MANIFEST_SHA256
        assert fp["parser_inventory_sha256"] == V6_PARSER_INVENTORY_SHA256
        manifest = _load_json(manifest_path)
        mdocs = {d["file_id"]: d for d in manifest["documents"]}
        files = {f["file_id"]: f for f in fp["files"]}
        assert len(files) == 10
        assert {fid for fid, f in files.items() if f.get("duplicate_of")} == {
            "D03",
            "D10",
        }
        assert (
            files["D03"]["duplicate_of"] == "D02"
            and files["D03"]["file_sha256"] == files["D02"]["file_sha256"]
        )
        assert (
            files["D10"]["duplicate_of"] == "D09"
            and files["D10"]["file_sha256"] == files["D09"]["file_sha256"]
        )
        for fid, entry in files.items():
            doc = mdocs[fid]
            actual = sha256_file(repo_root / doc["relative_path"])
            assert actual == entry["file_sha256"], f"{fid} corpus mismatch"
        assert (
            sha256_file(repo_root / mdocs["D07"]["relative_path"]) == V6_D07_FILE_SHA256
        )
        runtime = meta["runtime_binding"]
        assert runtime["index_build_id"] == V6_INDEX_BUILD_ID
        assert runtime["runtime_chunk_map_sha256"] == V6_RUNTIME_MAP_SHA256
        assert runtime["runtime_qrels_sha256"] == V6_RUNTIME_QRELS_SHA256
        assert (
            runtime["runtime_manifest_state_sha256"] == V6_RUNTIME_MANIFEST_STATE_SHA256
        )
        assert runtime["index_origin_dataset_version"] == "v6-candidate"
        assert runtime["index_build_reused_without_change_for_frozen"] is True
        assert runtime["index_rebuilt_for_freeze"] is False
        assert set(runtime["history_only"]["q014_version_ids"]) == {
            V6_D06_VERSION_ID,
            V6_D07_VERSION_ID,
        }
        assert runtime["history_only"]["q028_version_ids"] == [V6_D06_VERSION_ID]
        return "10 files / 8 unique SHA / 8 actual corpus files match META / runtime binding pinned"

    checks.run("corpus_fingerprint_and_runtime_binding", corpus)

    issues = [
        f"{item['id']}: {item['detail']}" for item in checks.items if not item["ok"]
    ]
    return {
        "schema_version": "stage08-v6-frozen-audit-v1",
        "dataset_version": meta.get("dataset_version"),
        "dataset_dir": dataset_dir.as_posix(),
        "ok": not issues,
        "issues": issues,
        "checks": checks.items,
        "summary": {
            "query_count": len(queries),
            "qrel_count": len(qrels),
            "test_ids": list(V6_TEST_IDS),
            "history_scope_ids": list(V6_HISTORY_ONLY_IDS),
            "human_verified": False,
            "human_judgments": 28,
            "human_distinct_questions": 20,
            "limitation_disclosure": MULTI_HOP_LIMITATION_DISCLOSURE,
        },
    }


def write_audit_report(report: dict[str, Any], output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return output_path
