"""Checks that run in code on every answer, whatever the model was persuaded to say."""

from __future__ import annotations

import re
from collections.abc import Mapping

from .knowledge import Entry, terms
from .schemas import Answer

MIN_SUPPORT = 0.5
# Matches bare domains too, since most chat widgets turn those into links.
_CONTACT = re.compile(r"(?:https?://|[\w.+-]+@)?(?:[a-z0-9-]+\.)+[a-z]{2,}\b(?:/\S*)?")


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def answer_problems(answer: Answer, retrieved: Mapping[str, Entry]) -> list[str]:
    """Return the reasons an answer is not supported by what this run actually retrieved."""
    problems: list[str] = []
    cited: list[Entry] = []
    for citation in answer.citations:
        entry = retrieved.get(citation.source_id)
        if entry is None:
            problems.append("cites a source that was not retrieved")
        elif _normalize(citation.quote) not in _normalize(entry.text):
            problems.append("quotes words that are not in the source")
        else:
            cited.append(entry)

    source = _normalize(" ".join(f"{entry.title} {entry.text}" for entry in cited))
    source_numbers = set(re.findall(r"\d+", source))
    if set(re.findall(r"\d+", answer.text)) - source_numbers:
        problems.append("contains a number that is not in the cited sources")
    contacts = _CONTACT.findall(answer.text.lower())
    if any(contact not in source for contact in contacts):
        problems.append("contains a link or address that is not in the cited sources")

    answer_terms = terms(answer.text)
    if answer_terms and len(answer_terms & terms(source)) / len(answer_terms) < MIN_SUPPORT:
        problems.append("is mostly wording that the cited sources do not support")
    return problems
