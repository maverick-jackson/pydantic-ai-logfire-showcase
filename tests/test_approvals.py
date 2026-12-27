from __future__ import annotations

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from platform_assistant.audit import Decision
from platform_assistant.schemas import ActionReport, Outcome

LEAD = "Hi, my name is Robin Vale, please contact me at robin@example.com"
YES = Decision(approved=True, approver="dana")
NO = Decision(approved=False, approver="dana", reason="not a real visitor, robin@example.com")


def only_call(outcome: Outcome) -> str:
    assert outcome.pending is not None
    [call] = outcome.pending.calls
    return call.call_id


async def test_write_waits_for_a_person(make_assistant) -> None:
    assistant = make_assistant()
    outcome = await assistant.ask(LEAD)
    assert outcome.status == "awaiting_approval"
    assert outcome.pending.calls[0].args == {
        "name": "Robin Vale",
        "email": "robin@example.com",
        "interest": "Asked to be contacted",
    }
    assert assistant.crm.leads == {} and assistant.crm.effects == []


async def test_approved_write_runs_once_with_the_reviewed_arguments(make_assistant) -> None:
    assistant = make_assistant()
    waiting = await assistant.ask(LEAD)
    call_id = only_call(waiting)
    done = await assistant.resume(waiting.pending.id, {call_id: YES})
    assert done.reply == ActionReport(action="create_lead", status="completed")
    assert [(lead.name, lead.email) for lead in assistant.crm.leads.values()] == [
        ("Robin Vale", "robin@example.com")
    ]

    with pytest.raises(KeyError, match="already used"):
        await assistant.resume(waiting.pending.id, {call_id: YES})
    assert len(assistant.crm.effects) == 1


async def test_denied_write_does_nothing_and_is_logged(make_assistant) -> None:
    assistant = make_assistant()
    waiting = await assistant.ask(LEAD)
    done = await assistant.resume(waiting.pending.id, {only_call(waiting): NO})
    assert done.reply == ActionReport(action="create_lead", status="denied")
    assert assistant.crm.effects == []
    [entry] = assistant.audit.entries()
    assert (entry["event"], entry["tool"], entry["approver"]) == ("denied", "create_lead", "dana")
    assert "robin@example.com" not in str(entry)


async def test_audit_names_the_approver_and_shows_the_action_ran(make_assistant) -> None:
    assistant = make_assistant()
    waiting = await assistant.ask(LEAD)
    decision = Decision(approved=True, approver="dana@example.com")
    await assistant.resume(waiting.pending.id, {only_call(waiting): decision})
    approved, executed = assistant.audit.entries()
    assert (approved["event"], approved["approver"]) == ("approved", "dana@example.com")
    assert executed["event"] == "executed" and executed["call_id"] == approved["call_id"]


async def test_audit_shows_an_approved_action_that_failed(make_assistant, monkeypatch) -> None:
    async def mail_is_down(*args) -> None:
        raise ConnectionError("mail is down")

    assistant = make_assistant()
    lead = await assistant.ask(LEAD)
    await assistant.resume(lead.pending.id, {only_call(lead): YES})
    monkeypatch.setattr(assistant.crm, "send_followup", mail_is_down)
    followup = await assistant.ask("Send a follow-up to lead-1")
    with pytest.raises(ConnectionError):
        await assistant.resume(followup.pending.id, {only_call(followup): YES})
    events = [(entry["tool"], entry["event"]) for entry in assistant.audit.entries()]
    assert events == [("create_lead", "approved"), ("create_lead", "executed"), ("send_followup", "approved")]


async def test_missing_decision_counts_as_denied(make_assistant) -> None:
    assistant = make_assistant()
    waiting = await assistant.ask(LEAD)
    await assistant.resume(waiting.pending.id, {})
    assert assistant.crm.effects == []
    assert assistant.audit.entries()[0]["approver"] == "default-deny"


async def test_decision_for_another_call_is_rejected_and_keeps_the_request_open(make_assistant) -> None:
    assistant = make_assistant()
    waiting = await assistant.ask(LEAD)
    with pytest.raises(ValueError, match="does not match"):
        await assistant.resume(waiting.pending.id, {"other-call": YES})
    done = await assistant.resume(waiting.pending.id, {only_call(waiting): YES})
    assert done.status == "action_reported"


async def test_followup_needs_its_own_approval(make_assistant) -> None:
    assistant = make_assistant()
    lead = await assistant.ask(LEAD)
    await assistant.resume(lead.pending.id, {only_call(lead): YES})
    followup = await assistant.ask("Send a follow-up to lead-1")
    assert followup.status == "awaiting_approval"
    assert [effect.tool for effect in assistant.crm.effects] == ["create_lead"]
    done = await assistant.resume(followup.pending.id, {only_call(followup): YES})
    assert done.reply == ActionReport(action="send_followup", status="completed")
    assert [effect.tool for effect in assistant.crm.effects] == ["create_lead", "send_followup"]


async def test_followup_to_unknown_lead_never_reaches_the_approver(make_assistant) -> None:
    assistant = make_assistant()
    outcome = await assistant.ask("Send a follow-up to lead-99")
    assert outcome.status == "refused" and outcome.pending is None


async def test_every_call_in_a_batch_is_held(make_assistant) -> None:
    def two_writes(messages, info) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart("create_lead", {"name": name, "email": f"{name}@example.com", "interest": "x"})
                for name in ("ana", "ben")
            ]
        )

    assistant = make_assistant(FunctionModel(two_writes))
    outcome = await assistant.ask("save both")
    assert len(outcome.pending.calls) == 2 and assistant.crm.effects == []


def test_decision_needs_a_named_person() -> None:
    with pytest.raises(ValidationError):
        Decision(approved=True, approver="")
