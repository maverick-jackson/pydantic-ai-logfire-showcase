"""Daily spend ledger. Each run reserves its worst case first, then settles at what it really cost."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_UP, Decimal
from pathlib import Path

MICRO = Decimal(1_000_000)


def _micros(amount: Decimal) -> int:
    return int((amount * MICRO).to_integral_value(rounding=ROUND_UP))


@dataclass(frozen=True)
class SpendCheck:
    allowed: bool
    committed_usd: Decimal
    cap_usd: Decimal
    reservation_id: str | None


class BudgetLedger:
    """SQLite keeps the total correct across processes and restarts.

    A run that dies without settling keeps its full reservation, so a crash can only make the cap stricter.
    """

    def __init__(
        self, path: Path, daily_cap_usd: Decimal, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._path = path
        self._cap = daily_cap_usd
        self._now = now
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS spend ("
                "id TEXT PRIMARY KEY, tenant TEXT NOT NULL, day TEXT NOT NULL, "
                "micros INTEGER NOT NULL, settled INTEGER NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, isolation_level=None, timeout=10)

    def _committed(self, db: sqlite3.Connection, tenant: str) -> int:
        day = self._now().date().isoformat()
        query = "SELECT COALESCE(SUM(micros), 0) FROM spend WHERE tenant = ? AND day = ?"
        return db.execute(query, (tenant, day)).fetchone()[0]

    def committed_usd(self, tenant: str) -> Decimal:
        with closing(self._connect()) as db:
            return self._committed(db, tenant) / MICRO

    def reserve(self, tenant: str, worst_case_usd: Decimal) -> SpendCheck:
        with closing(self._connect()) as db:
            # Take the write lock before reading, so two runs cannot both claim the last of the budget.
            db.execute("BEGIN IMMEDIATE")
            committed = self._committed(db, tenant)
            allowed = committed + _micros(worst_case_usd) <= _micros(self._cap)
            reservation_id = uuid.uuid4().hex if allowed else None
            if allowed:
                db.execute(
                    "INSERT INTO spend VALUES (?, ?, ?, ?, 0)",
                    (reservation_id, tenant, self._now().date().isoformat(), _micros(worst_case_usd)),
                )
            db.execute("COMMIT")
        return SpendCheck(allowed, committed / MICRO, self._cap, reservation_id)

    def settle(self, reservation_id: str, actual_usd: Decimal) -> None:
        with closing(self._connect()) as db:
            changed = db.execute(
                "UPDATE spend SET micros = ?, settled = 1 WHERE id = ? AND settled = 0",
                (_micros(actual_usd), reservation_id),
            ).rowcount
        if changed != 1:
            raise ValueError("unknown or already settled reservation")
