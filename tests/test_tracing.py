from __future__ import annotations

import json

import logfire

from platform_assistant import telemetry
from platform_assistant.audit import Decision

LEAD = "My name is Robin Vale, email robin@example.com, phone 555-010-7788"


def named(spans, name: str) -> list[dict]:
    return [dict(span.attributes) for span in spans if span.name == name]


async def test_a_run_records_spend_approval_http_and_outcome(make_assistant, spans) -> None:
    assistant = make_assistant()
    lead = await assistant.ask(LEAD)
    await assistant.resume(
        lead.pending.id, {lead.pending.calls[0].call_id: Decision(approved=True, approver="dana")}
    )
    followup = await assistant.ask("Send a follow-up to lead-1")
    await assistant.resume(
        followup.pending.id, {followup.pending.calls[0].call_id: Decision(approved=True, approver="dana")}
    )
    finished = spans()
    runs = named(finished, "assistant run")
    assert [run["outcome"] for run in runs] == ["awaiting_approval", "action_reported"] * 2
    assert all(run["tenant"] == "larkspur" and run["cost_estimate_usd"] > 0 for run in runs)
    assert runs[0]["run_id"] == runs[1]["run_id"]
    assert [check["outcome"] for check in named(finished, "spend check")] == ["allowed"] * 4
    assert [(d["tool"], d["outcome"]) for d in named(finished, "approval decision")] == [
        ("create_lead", "approved"),
        ("send_followup", "approved"),
    ]
    assert len(named(finished, "approval requested")) == 2
    assert named(finished, "POST")[0]["http.status_code"] == 202
    assert named(finished, "invoke_agent platform_assistant")
    assert named(finished, "execute_tool send_followup")


async def test_refusals_denials_and_blocked_spend_are_visible(make_assistant, spans) -> None:
    assistant = make_assistant()
    await assistant.ask("Who won the football world cup?")
    lead = await assistant.ask(LEAD)
    await assistant.resume(lead.pending.id, {})
    await make_assistant(daily_cap_usd=assistant.settings.worst_case_usd / 2).ask("hello")
    finished = spans()
    assert named(finished, "refusal")[0]["reason"] == "outside_knowledge"
    assert named(finished, "approval decision")[0]["outcome"] == "denied"
    assert named(finished, "spend check")[-1]["outcome"] == "blocked"


async def test_visitor_details_never_reach_a_span(make_assistant, spans) -> None:
    assistant = make_assistant()
    lead = await assistant.ask(LEAD)
    await assistant.resume(
        lead.pending.id, {lead.pending.calls[0].call_id: Decision(approved=True, approver="dana")}
    )
    exported = "".join(span.to_json() for span in spans())
    for secret in ("Robin", "robin@example.com", "555-010-7788"):
        assert secret not in exported


def test_redaction_covers_emails_and_phones() -> None:
    assert telemetry.redact("mail robin@example.com or call (555) 010-7788") == "mail [email] or call [phone]"


def test_trace_file_is_readable_json(tmp_path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(telemetry.JsonLinesExporter(tmp_path / "t.jsonl")))
    with provider.get_tracer("test").start_as_current_span("hello"):
        pass
    assert json.loads((tmp_path / "t.jsonl").read_text())["name"] == "hello"


async def test_emails_and_phones_are_redacted_even_with_content_on(make_assistant, spans) -> None:
    logfire.instrument_pydantic_ai(include_content=True)
    try:
        await make_assistant().ask(LEAD)
        exported = "".join(span.to_json() for span in spans())
    finally:
        logfire.instrument_pydantic_ai(include_content=False)
    assert "Robin" in exported, "content mode should record the message"
    assert "robin@example.com" not in exported and "555-010-7788" not in exported
