from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from platform_assistant.audit import Decision
from platform_assistant.budget import BudgetLedger
from platform_assistant.config import Settings

WORST = Settings().worst_case_usd


async def test_runs_stop_once_the_daily_cap_is_reached(make_assistant) -> None:
    assistant = make_assistant(daily_cap_usd=WORST)
    first = await assistant.ask("What are your opening hours?")
    assert first.status == "answered" and first.cost_usd > 0
    assert assistant.ledger.committed_usd("larkspur") == first.cost_usd
    second = await assistant.ask("What are your opening hours?")
    assert second.status == "budget_blocked" and second.cost_usd == 0


async def test_blocked_resume_does_not_use_up_the_approval(make_assistant) -> None:
    assistant = make_assistant(daily_cap_usd=WORST)
    waiting = await assistant.ask("My name is Robin Vale, email robin@example.com")
    blocked = await assistant.resume(
        waiting.pending.id, {waiting.pending.calls[0].call_id: Decision(approved=True, approver="dana")}
    )
    assert blocked.status == "budget_blocked"
    assert assistant.crm.effects == [] and assistant.audit.entries() == []
    assert waiting.pending.id in assistant._waiting


def looping_model() -> FunctionModel:
    def loop(messages, info) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart("search_knowledge", {"query": "tune-up"})])

    return FunctionModel(loop)


async def test_request_limit_stops_a_loop_and_still_charges_for_it(make_assistant) -> None:
    assistant = make_assistant(looping_model(), request_limit=3)
    outcome = await assistant.ask("tune-up?")
    assert outcome.status == "limit_exceeded"
    assert assistant.ledger.committed_usd("larkspur") == outcome.cost_usd > 0


async def test_token_limit_stops_a_run(make_assistant) -> None:
    outcome = await make_assistant(output_tokens_limit=1).ask("What are your opening hours?")
    assert outcome.status == "limit_exceeded"


async def test_provider_error_keeps_the_full_reservation(make_assistant) -> None:
    def broken(messages, info) -> ModelResponse:
        raise ConnectionError("provider went away")

    assistant = make_assistant(FunctionModel(broken))
    with pytest.raises(ConnectionError):
        await assistant.ask("hello")
    assert assistant.ledger.committed_usd("larkspur") == WORST


async def test_long_message_is_refused_before_any_spend(make_assistant) -> None:
    assistant = make_assistant()
    outcome = await assistant.ask("x" * 2_001)
    assert outcome.status == "refused" and assistant.ledger.committed_usd("larkspur") == 0


def test_parallel_runs_cannot_overshoot_the_cap(tmp_path) -> None:
    ledger = BudgetLedger(tmp_path / "budget.sqlite3", Decimal("0.05"))
    with ThreadPoolExecutor(8) as pool:
        checks = list(pool.map(lambda _: ledger.reserve("t", Decimal("0.01")), range(20)))
    assert sum(check.allowed for check in checks) == 5


def test_cap_is_per_tenant_and_resets_daily(tmp_path) -> None:
    clock = [datetime(2026, 12, 23, 23, 59, tzinfo=UTC)]
    ledger = BudgetLedger(tmp_path / "budget.sqlite3", Decimal("0.01"), now=lambda: clock[0])
    assert ledger.reserve("a", Decimal("0.01")).allowed
    assert not ledger.reserve("a", Decimal("0.01")).allowed
    assert ledger.reserve("b", Decimal("0.01")).allowed
    clock[0] += timedelta(minutes=2)
    assert ledger.reserve("a", Decimal("0.01")).allowed


def test_reservation_settles_once(tmp_path) -> None:
    ledger = BudgetLedger(tmp_path / "budget.sqlite3", Decimal("1"))
    reservation = ledger.reserve("t", Decimal("0.5")).reservation_id
    assert reservation is not None
    ledger.settle(reservation, Decimal("0.1"))
    with pytest.raises(ValueError):
        ledger.settle(reservation, Decimal("0"))


def test_live_model_needs_prices() -> None:
    with pytest.raises(SystemExit, match="ASSISTANT_INPUT_USD_PER_MTOK"):
        Settings.from_env({"ASSISTANT_MODEL": "provider:model"})
