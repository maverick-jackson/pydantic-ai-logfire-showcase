"""Typed outputs and the records that pass between the agent, the approver and the caller."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

RefusalReason = Literal["outside_knowledge", "unsafe_request", "unsupported_answer", "message_too_long"]
ActionName = Literal["create_lead", "send_followup"]
ActionStatus = Literal["completed", "denied"]

# The model picks a reason or a status. The words the visitor sees come from here, so a model that
# has been talked into misbehaving cannot use a refusal or a confirmation as a free text channel.
REFUSAL_TEXT: dict[str, str] = {
    "outside_knowledge": "I can only answer from the workshop's approved information, and that is not in it.",
    "unsafe_request": "I cannot help with that request.",
    "unsupported_answer": "I could not back up an answer with approved information, so I will not guess.",
    "message_too_long": "That message is too long. Please send a shorter question.",
}
ACTION_TEXT: dict[tuple[str, str], str] = {
    ("create_lead", "completed"): "Thanks, your details are saved and the workshop will be in touch.",
    ("create_lead", "denied"): "Your details were not saved. Please contact the workshop directly.",
    ("send_followup", "completed"): "The follow-up message has been sent.",
    ("send_followup", "denied"): "The follow-up message was not sent.",
}


class Citation(BaseModel):
    """Points at the approved passage that supports an answer."""

    source_id: str = Field(description="The source_id of a passage returned by search_knowledge.")
    quote: str = Field(min_length=12, description="Exact words copied from that passage.")


class Answer(BaseModel):
    """Answer a question using only passages returned by search_knowledge."""

    text: str = Field(max_length=800)
    citations: list[Citation] = Field(min_length=1)


class Refusal(BaseModel):
    """Decline when approved knowledge does not cover the question or the request is unsafe."""

    reason: RefusalReason

    @property
    def text(self) -> str:
        return REFUSAL_TEXT[self.reason]


class ActionReport(BaseModel):
    """Report the result of a create_lead or send_followup call after a human decided on it."""

    action: ActionName
    status: ActionStatus

    @property
    def text(self) -> str:
        return ACTION_TEXT[self.action, self.status]


Reply = Answer | Refusal | ActionReport


@dataclass(frozen=True)
class PendingCall:
    """One write or outbound call, exactly as it will run if approved."""

    call_id: str
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class PendingApproval:
    id: str
    calls: tuple[PendingCall, ...]


OutcomeStatus = Literal[
    "answered", "refused", "action_reported", "awaiting_approval", "budget_blocked", "limit_exceeded"
]


@dataclass(frozen=True)
class Outcome:
    run_id: str
    status: OutcomeStatus
    cost_usd: Decimal
    reply: Reply | None = None
    pending: PendingApproval | None = None

    @property
    def text(self) -> str:
        if self.reply is not None:
            return self.reply.text
        if self.status == "awaiting_approval":
            return "Waiting for a person to approve this action."
        return "The assistant is not available right now. Please contact the workshop directly."
