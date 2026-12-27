"""The two side effects this agent can have: saving a lead and sending a templated follow-up."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import httpx2
import logfire

FollowupTemplate = Literal["appointment_request_received", "ask_for_bike_details"]
MAIL_URL = "https://mail.example.test/messages"


@dataclass(frozen=True)
class Lead:
    id: str
    name: str
    email: str
    interest: str


@dataclass(frozen=True)
class Effect:
    """Something that really happened, tied to the call that caused it."""

    tool: str
    call_id: str


def _fictional_mail_service(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(202, json={"status": "queued"})


class Crm:
    """In memory leads, plus a mail client whose transport never touches a network."""

    def __init__(self) -> None:
        self.leads: dict[str, Lead] = {}
        self.effects: list[Effect] = []
        self._mail = httpx2.AsyncClient(transport=httpx2.MockTransport(_fictional_mail_service))
        logfire.instrument_httpx(self._mail)

    def create_lead(self, call_id: str, name: str, email: str, interest: str) -> Lead:
        lead = Lead(f"lead-{len(self.leads) + 1}", name, email, interest)
        self.leads[lead.id] = lead
        self.effects.append(Effect("create_lead", call_id))
        return lead

    async def send_followup(self, call_id: str, lead_id: str, template: FollowupTemplate) -> None:
        response = await self._mail.post(
            MAIL_URL,
            json={"to": self.leads[lead_id].email, "template": template},
            headers={"Idempotency-Key": call_id},
        )
        response.raise_for_status()
        self.effects.append(Effect("send_followup", call_id))
