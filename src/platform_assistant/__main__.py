"""Ask one question from the terminal and approve or deny whatever the agent wants to do."""

from __future__ import annotations

import argparse
import asyncio
import json

import logfire

from . import telemetry
from .audit import Decision
from .config import Settings
from .offline import helpful
from .schemas import Answer
from .service import Assistant


async def run(message: str, approver: str) -> None:
    settings = Settings.from_env()
    telemetry.configure(trace_file=settings.state_dir / "traces.jsonl", include_content=settings.trace_content)
    assistant = Assistant(settings, settings.model or helpful())
    outcome = await assistant.ask(message)
    while outcome.pending:
        decisions: dict[str, Decision] = {}
        for call in outcome.pending.calls:
            print(f"Approval needed: {call.tool} {json.dumps(call.args)}")
            approved = (await asyncio.to_thread(input, "Approve? [y/N] ")).strip().lower() == "y"
            decisions[call.call_id] = Decision(approved=approved, approver=approver)
        outcome = await assistant.resume(outcome.pending.id, decisions)
    print(outcome.text)
    if isinstance(outcome.reply, Answer):
        print("Sources:", ", ".join(sorted({citation.source_id for citation in outcome.reply.citations})))
    print(f"[{outcome.status}, estimated cost ${outcome.cost_usd:.6f}, run {outcome.run_id}]")
    logfire.force_flush()


def main() -> None:
    parser = argparse.ArgumentParser(prog="platform_assistant", description=__doc__)
    parser.add_argument("message")
    parser.add_argument("--approver", default="local-reviewer", help="name recorded against each decision")
    args = parser.parse_args()
    asyncio.run(run(args.message, args.approver))


if __name__ == "__main__":
    main()
