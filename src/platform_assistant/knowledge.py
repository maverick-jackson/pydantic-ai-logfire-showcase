"""Approved knowledge: load it, and search it with plain keyword scoring."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

STOP_WORDS = frozenset(
    "a about an and any are at be been by can come cost could did do does for from get give happen "
    "happens has have how i if in is it its just like long me much my need of on or our please should so "
    "some take tell that the their them there they this to us want was we what when where which who will "
    "with would you your".split()
)


def terms(text: str) -> set[str]:
    """Lowercase words with stop words removed and common endings trimmed."""
    found: set[str] = set()
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in STOP_WORDS:
            continue
        for ending in ("ing", "ed", "es", "s"):
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                word = word[: -len(ending)]
                break
        found.add(word.rstrip("e") if len(word) > 3 else word)
    return found


class Entry(BaseModel):
    id: str
    title: str
    text: str
    status: Literal["approved", "draft"]
    reviewed_by: str | None

    @model_validator(mode="after")
    def approved_needs_reviewer(self) -> Entry:
        if self.status == "approved" and not self.reviewed_by:
            raise ValueError(f"entry {self.id!r} is approved but has no reviewer")
        return self


class KnowledgeBase:
    def __init__(self, business: str, entries: list[Entry]) -> None:
        self.business = business
        self.entries = {entry.id: entry for entry in entries if entry.status == "approved"}
        self._titles = {entry.id: terms(entry.title) for entry in self.entries.values()}
        self._terms = {entry.id: terms(f"{entry.title} {entry.text}") for entry in self.entries.values()}

    @classmethod
    def load(cls, path: Path) -> KnowledgeBase:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(raw["business"], [Entry.model_validate(item) for item in raw["entries"]])

    def _weight(self, term: str) -> float:
        containing = sum(term in entry_terms for entry_terms in self._terms.values())
        return math.log((len(self._terms) + 1) / (containing + 1)) + 0.1

    def search(self, query: str, *, limit: int = 3, min_coverage: float = 0.4) -> list[Entry]:
        """Return entries covering enough of the query. Words nobody approved count against a match."""
        weights = {term: self._weight(term) for term in terms(query)}
        total = sum(weights.values())
        if not total:
            return []
        scored = [
            (sum(weight for term, weight in weights.items() if term in entry_terms) / total, entry_id)
            for entry_id, entry_terms in self._terms.items()
        ]
        # On a tie, prefer the entry whose title is about the query.
        scored.sort(key=lambda pair: (-pair[0], -len(self._titles[pair[1]] & weights.keys()), pair[1]))
        return [self.entries[entry_id] for score, entry_id in scored[:limit] if score >= min_coverage]
