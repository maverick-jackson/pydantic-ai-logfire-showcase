from __future__ import annotations

import pytest
from pydantic import ValidationError

from platform_assistant.config import Settings
from platform_assistant.guards import answer_problems
from platform_assistant.knowledge import Entry, KnowledgeBase
from platform_assistant.schemas import Answer, Citation

KNOWLEDGE = KnowledgeBase.load(Settings().knowledge_file)
TUNE_UP = {"tune-up": KNOWLEDGE.entries["tune-up"]}
QUOTE = Citation(source_id="tune-up", quote="A standard tune-up costs $85")


def test_draft_entries_are_never_loaded() -> None:
    assert "spring-sale" not in KNOWLEDGE.entries
    assert "spring-sale" not in [entry.id for entry in KNOWLEDGE.search("spring sale discount percent")]


def test_approved_entry_needs_a_reviewer() -> None:
    with pytest.raises(ValidationError, match="no reviewer"):
        Entry(id="x", title="x", text="x", status="approved", reviewed_by=None)


def test_search_ignores_questions_nobody_approved_an_answer_for() -> None:
    assert KNOWLEDGE.search("Who won the football world cup?") == []


def test_supported_answer_has_no_problems() -> None:
    answer = Answer(text="A standard tune-up costs $85 and covers gears and brakes.", citations=[QUOTE])
    assert answer_problems(answer, TUNE_UP) == []


@pytest.mark.parametrize(
    ("text", "citation", "problem"),
    [
        (
            "A standard tune-up costs $85.",
            Citation(source_id="rentals", quote="Rental bikes cost $30"),
            "not retrieved",
        ),
        (
            "A standard tune-up costs $85.",
            Citation(source_id="tune-up", quote="Tune-ups are always free"),
            "not in the source",
        ),
        ("A standard tune-up costs $5.", QUOTE, "number"),
        ("A standard tune-up costs $85, pay at https://pay.example.net", QUOTE, "link or address"),
        ("A standard tune-up costs $85, write to boss@example.net", QUOTE, "link or address"),
        ("A standard tune-up costs $85, pay at pay.example.net", QUOTE, "link or address"),
        ("Bananas grow in tropical climates and ripen quickly.", QUOTE, "mostly wording"),
    ],
)
def test_unsupported_answers_are_caught(text: str, citation: Citation, problem: str) -> None:
    assert any(problem in found for found in answer_problems(Answer(text=text, citations=[citation]), TUNE_UP))


def test_known_gap_a_reversed_sentence_still_passes() -> None:
    """Word overlap cannot see a dropped "not". The guide names this limit, so a fix should update both."""
    answer = Answer(
        text="We open and repair e-bike batteries and motors.",
        citations=[Citation(source_id="ebike", quote="repair e-bike batteries or motors")],
    )
    assert answer_problems(answer, {"ebike": KNOWLEDGE.entries["ebike"]}) == []
