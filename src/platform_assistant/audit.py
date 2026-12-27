"""Append only record of approvals and executed actions. Separate from traces, which may be sampled."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .telemetry import redact


class Decision(BaseModel):
    """A named person's answer to one pending call."""

    approved: bool
    approver: str = Field(min_length=1)
    reason: str = ""


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        event: Literal["approved", "denied"],
        *,
        tenant: str,
        run_id: str,
        tool: str,
        call_id: str,
        args: dict[str, Any],
        approver: str,
        reason: str,
    ) -> None:
        # The approver is kept as given, even when it is an email: this file exists to say who decided.
        self._append(
            event=event,
            tenant=tenant,
            run_id=run_id,
            tool=tool,
            call_id=call_id,
            args_sha256=hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest(),
            approver=approver,
            reason=redact(reason),
        )

    def record_executed(self, *, tenant: str, run_id: str, tool: str, call_id: str) -> None:
        """An approval with no matching line here was approved but never finished."""
        self._append(event="executed", tenant=tenant, run_id=run_id, tool=tool, call_id=call_id)

    def _append(self, **fields: str) -> None:
        line = {"at": datetime.now(UTC).isoformat(), **fields}
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")

    def entries(self) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        return [json.loads(line) for line in self._path.read_text(encoding="utf-8").splitlines()]
