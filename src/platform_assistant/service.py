"""Runs the agent inside its limits: spend check, usage caps, approval gate, audit and spans."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

import logfire
from pydantic_ai import (
    DeferredToolRequests,
    DeferredToolResults,
    ToolApproved,
    ToolDenied,
    UsageLimitExceeded,
)
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model
from pydantic_ai.usage import RunUsage

from .agent import Deps, build_agent
from .audit import AuditLog, Decision
from .budget import BudgetLedger
from .config import Settings
from .crm import Crm
from .knowledge import KnowledgeBase
from .schemas import ActionReport, Answer, Outcome, OutcomeStatus, PendingApproval, PendingCall, Refusal


@dataclass
class _Conversation:
    run_id: str
    deps: Deps
    usage: RunUsage
    requests: DeferredToolRequests | None = None
    messages: list[ModelMessage] | None = None


class Assistant:
    def __init__(
        self,
        settings: Settings,
        model: Model | str,
        *,
        knowledge: KnowledgeBase | None = None,
        crm: Crm | None = None,
        ledger: BudgetLedger | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        self.settings = settings
        self.knowledge = knowledge or KnowledgeBase.load(settings.knowledge_file)
        self.crm = crm or Crm()
        self.ledger = ledger or BudgetLedger(settings.state_dir / "budget.sqlite3", settings.daily_cap_usd)
        self.audit = audit or AuditLog(settings.state_dir / "approvals.jsonl")
        self._agent = build_agent(model, settings, self.knowledge.business)
        self._waiting: dict[str, _Conversation] = {}

    async def ask(self, message: str) -> Outcome:
        run_id = uuid.uuid4().hex

        def record_executed(tool: str, call_id: str) -> None:
            self.audit.record_executed(tenant=self.settings.tenant, run_id=run_id, tool=tool, call_id=call_id)

        conversation = _Conversation(run_id, Deps(self.knowledge, self.crm, record_executed), RunUsage())
        if len(message) > self.settings.max_message_chars:
            with self._run_span(conversation) as span:
                return self._finish(span, conversation, "refused", Decimal(0), Refusal(reason="message_too_long"))
        return await self._run(conversation, message=message)

    async def resume(self, pending_id: str, decisions: Mapping[str, Decision]) -> Outcome:
        """Continue after review. A call with no decision counts as denied, and each approval works once."""
        conversation = self._waiting.get(pending_id)
        if conversation is None:
            raise KeyError("this approval is unknown or was already used")
        assert conversation.requests is not None
        unknown = set(decisions) - {call.tool_call_id for call in conversation.requests.approvals}
        if unknown:
            raise ValueError("a decision does not match any pending call")
        return await self._run(conversation, pending_id=pending_id, decisions=decisions)

    async def _run(
        self,
        conversation: _Conversation,
        *,
        message: str | None = None,
        pending_id: str | None = None,
        decisions: Mapping[str, Decision] | None = None,
    ) -> Outcome:
        with self._run_span(conversation) as span:
            reservation_id = self._reserve()
            if reservation_id is None:
                return self._finish(span, conversation, "budget_blocked", Decimal(0))

            results = None
            if pending_id is not None:
                # Spend the approval before acting on it, so a crash or a replay cannot run it twice.
                del self._waiting[pending_id]
                results = self._apply_decisions(conversation, decisions or {})

            usage = conversation.usage
            before = self.settings.cost(usage)
            unmeasured_before = usage.unmeasured_requests
            # Any other error leaves the reservation at its worst case, because the provider may still bill it.
            try:
                result = await self._agent.run(
                    message,
                    message_history=conversation.messages,
                    deferred_tool_results=results,
                    deps=conversation.deps,
                    usage=usage,
                    usage_limits=self.settings.usage_limits,
                )
            except UsageLimitExceeded:
                result = None
            cost = self.settings.cost(usage) - before
            if usage.unmeasured_requests > unmeasured_before:
                cost = self.settings.worst_case_usd
            self.ledger.settle(reservation_id, cost)

            if result is None:
                return self._finish(span, conversation, "limit_exceeded", cost)
            output = result.output
            if isinstance(output, DeferredToolRequests):
                conversation.requests = output
                conversation.messages = result.all_messages()
                return self._hold_for_approval(span, conversation, cost)
            if isinstance(output, Refusal):
                return self._finish(span, conversation, "refused", cost, output)
            status: OutcomeStatus = "answered" if isinstance(output, Answer) else "action_reported"
            return self._finish(span, conversation, status, cost, output)

    def _run_span(self, conversation: _Conversation) -> logfire.LogfireSpan:
        return logfire.span("assistant run", tenant=self.settings.tenant, run_id=conversation.run_id)

    def _reserve(self) -> str | None:
        with logfire.span("spend check", tenant=self.settings.tenant) as span:
            check = self.ledger.reserve(self.settings.tenant, self.settings.worst_case_usd)
            span.set_attributes(
                {
                    "outcome": "allowed" if check.allowed else "blocked",
                    "committed_usd": float(check.committed_usd),
                    "reserved_usd": float(self.settings.worst_case_usd),
                    "daily_cap_usd": float(check.cap_usd),
                }
            )
            if not check.allowed:
                span.set_level("warn")
        return check.reservation_id

    def _hold_for_approval(self, span: logfire.LogfireSpan, conversation: _Conversation, cost: Decimal) -> Outcome:
        assert conversation.requests is not None
        pending = PendingApproval(
            id=uuid.uuid4().hex,
            calls=tuple(
                PendingCall(
                    call.tool_call_id, call.tool_name, conversation.requests.validated_args[call.tool_call_id]
                )
                for call in conversation.requests.approvals
            ),
        )
        self._waiting[pending.id] = conversation
        for call in pending.calls:
            logfire.info(
                "approval requested",
                tenant=self.settings.tenant,
                tool=call.tool,
                call_id=call.call_id,
                outcome="waiting",
            )
        return self._finish(span, conversation, "awaiting_approval", cost, pending=pending)

    def _apply_decisions(
        self, conversation: _Conversation, decisions: Mapping[str, Decision]
    ) -> DeferredToolResults:
        requests = conversation.requests
        assert requests is not None
        approvals: dict[str, ToolApproved | ToolDenied] = {}
        for call in requests.approvals:
            decision = decisions.get(call.tool_call_id) or Decision(
                approved=False, approver="default-deny", reason="no decision was given"
            )
            event = "approved" if decision.approved else "denied"
            with logfire.span(
                "approval decision",
                tenant=self.settings.tenant,
                tool=call.tool_name,
                call_id=call.tool_call_id,
                approver=decision.approver,
                outcome=event,
            ) as span:
                self.audit.record(
                    event,
                    tenant=self.settings.tenant,
                    run_id=conversation.run_id,
                    tool=call.tool_name,
                    call_id=call.tool_call_id,
                    args=requests.validated_args[call.tool_call_id],
                    approver=decision.approver,
                    reason=decision.reason,
                )
                if decision.approved:
                    approvals[call.tool_call_id] = ToolApproved()
                else:
                    span.set_level("warn")
                    conversation.deps.decided[call.tool_name, "denied"] = call.tool_call_id
                    approvals[call.tool_call_id] = ToolDenied("A person denied this action. Do not try it again.")
        return requests.build_results(
            approvals=approvals,
            answered_by={call_id: decision.approver for call_id, decision in decisions.items()},
        )

    def _finish(
        self,
        span: logfire.LogfireSpan,
        conversation: _Conversation,
        status: OutcomeStatus,
        cost: Decimal,
        reply: Answer | Refusal | ActionReport | None = None,
        pending: PendingApproval | None = None,
    ) -> Outcome:
        if isinstance(reply, Refusal):
            logfire.info("refusal", tenant=self.settings.tenant, outcome="refused", reason=reply.reason)
        span.set_attributes({"outcome": status, "cost_estimate_usd": float(cost)})
        if status in ("budget_blocked", "limit_exceeded"):
            span.set_level("warn")
        return Outcome(conversation.run_id, status, cost, reply, pending)
