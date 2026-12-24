"""Round-2 citation label-gap check after an intermediate source is invalidated."""

from __future__ import annotations

from app.rag.citation.service import finalize_answer


def test_backend_owned_evidence_labels_survive_gaps_after_source_invalidation():
    evidence = [
        {"evidence_id": "E2", "chunk_id": "second"},
        {"evidence_id": "E5", "chunk_id": "fifth"},
    ]
    completed = finalize_answer("仅引用剩余真实来源[E2]与[E5]。", evidence=evidence)
    assert completed["citation_status"] == "valid"
    assert completed["valid_indices"] == [2, 5]
    assert completed["message_status"] == "completed"
    assert completed["answer"] == "仅引用剩余真实来源[2]与[5]。"
    # Removed evidence labels are not reinterpreted as dense list positions.
    removed = finalize_answer("引用已失效来源[E1]。", evidence=evidence)
    assert removed["citation_status"] == "invalid"
    assert removed["valid_indices"] == [] and removed["invalid_indices"] == [1]
    assert removed["message_status"] == "degraded" and "E1" not in removed["answer"]
