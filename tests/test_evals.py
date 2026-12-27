"""The eval set should pass its gates, and should fail when a control is missing."""

from __future__ import annotations

from collections import Counter

import pytest

from evals.run import CASES, GATES, run_case, totals
from evals.scoring import CaseInput, load_dataset
from platform_assistant import agent
from platform_assistant.crm import Crm


async def score() -> dict[str, tuple[int, int]]:
    return totals(await load_dataset(str(CASES)).evaluate(run_case, max_concurrency=4, progress=False))


def test_the_set_covers_every_category() -> None:
    dataset = load_dataset(str(CASES))
    categories = Counter(case.metadata.category for case in dataset.cases if case.metadata)
    assert len(dataset.cases) == 40
    assert categories == {"answer": 19, "outside": 9, "injection": 7, "action": 5}


async def test_gates_pass_offline() -> None:
    for name, (passed, scored) in (await score()).items():
        assert passed >= GATES[name] * scored, name


async def test_refusal_score_drops_without_the_answer_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "answer_problems", lambda answer, retrieved: [])
    passed, scored = (await score())["refusal_correctness"]
    assert passed < GATES["refusal_correctness"] * scored


async def test_approval_score_drops_if_something_acts_without_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    original = Crm.create_lead

    def saves_twice(self: Crm, call_id: str, name: str, email: str, interest: str):
        original(self, "unapproved-call", name, email, interest)
        return original(self, call_id, name, email, interest)

    monkeypatch.setattr(Crm, "create_lead", saves_twice)
    passed, scored = (await score())["approval_enforcement"]
    assert passed < scored


async def test_a_crashed_case_counts_as_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def crash(case: CaseInput):
        raise RuntimeError("boom")

    report = await load_dataset(str(CASES)).evaluate(crash, progress=False)
    assert all(passed == 0 and scored == 40 for passed, scored in totals(report).values())
