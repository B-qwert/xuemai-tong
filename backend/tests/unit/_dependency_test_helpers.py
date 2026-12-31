"""Local injected dependency-judge doubles for R7 unit/API tests.

These are NOT real LLM verification. They make the service-side sentence gates,
formula, direction checks and fail-closed boundary deterministic. Production
code keeps the budgeted DeepSeekClient boundary (ZeroBudget by default).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.knowledge_graph.dependency_semantics import DependencyJudgeRequest


class ScriptedDependencyJudge:
    model_label = "local-test-double (not a real LLM)"

    def __init__(self, decider: Callable[[DependencyJudgeRequest], Any]) -> None:
        self._decider = decider
        self.calls: list[DependencyJudgeRequest] = []

    def judge(self, request: DependencyJudgeRequest) -> Any:
        self.calls.append(request)
        return self._decider(request)


def positive_judge(confidence: float = 0.9) -> ScriptedDependencyJudge:
    """Confirm A→B for the first server-selected candidate sentence.

    The sentence is still validated by the deterministic gate and by the
    service's direction/quote/confidence checks. Tests choosing the wrong
    request order or a non-dependency sentence are rejected before/after this
    double returns, proving the double alone cannot create a relation.
    """

    def decide(request: DependencyJudgeRequest) -> dict[str, Any]:
        first = request.evidence_sentences[0]
        return {
            "has_dependency": True,
            "direction": "A_to_B",
            "confidence": confidence,
            "evidence_sentence_index": 0,
            "evidence_quote": first.text,
            "reason": "local scripted test double: positive explicit dependency",
        }

    return ScriptedDependencyJudge(decide)


def scripted_decision(**overrides: Any) -> Callable[[DependencyJudgeRequest], dict[str, Any]]:
    """Return a decider returning ``overrides`` merged into a valid decision."""

    def decide(request: DependencyJudgeRequest) -> dict[str, Any]:
        first = request.evidence_sentences[0]
        payload: dict[str, Any] = {
            "has_dependency": True,
            "direction": "A_to_B",
            "confidence": 0.9,
            "evidence_sentence_index": 0,
            "evidence_quote": first.text,
            "reason": "local scripted test double",
        }
        payload.update(overrides)
        return payload

    return decide
