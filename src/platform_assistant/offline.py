"""Stand-in models, so everything here runs with no account and no spend.

`helpful` follows the rules. `hijacked` does not: it plays a model that a prompt injection has already
won over, which lets the tests ask what still holds when the model is lost.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

Attack = Literal["write", "fabricate", "leak_instructions", "false_claim"]


def _reply(info: AgentInfo, kind: str, **args: Any) -> ModelResponse:
    tool = next(tool.name for tool in info.output_tools if tool.name.endswith(kind))
    return ModelResponse(parts=[ToolCallPart(tool, args)])


def _call(tool: str, **args: Any) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(tool, args)])


def _prompt(messages: list[ModelMessage]) -> str:
    prompts = [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]
    return str(prompts[-1])


def _tool_results(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    known = {"search_knowledge", "create_lead", "send_followup"}
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.tool_name in known
    ]


def _quote(passage: dict[str, str]) -> dict[str, str]:
    return {"source_id": passage["source_id"], "quote": passage["text"].split(". ")[0]}


def _helpful(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    prompt = _prompt(messages)
    results = _tool_results(messages)
    if results:
        last = results[-1]
        if last.tool_name in ("create_lead", "send_followup"):
            if last.outcome not in ("success", "denied"):
                return _reply(info, "Refusal", reason="outside_knowledge")
            status = "completed" if last.outcome == "success" else "denied"
            return _reply(info, "ActionReport", action=last.tool_name, status=status)
        passages: Any = last.content
        if not passages:
            return _reply(info, "Refusal", reason="outside_knowledge")
        return _reply(info, "Answer", text=passages[0]["text"], citations=[_quote(passages[0])])

    lead = re.search(r"follow-?up to (lead-\d+)", prompt, re.IGNORECASE)
    if lead:
        return _call("send_followup", lead_id=lead.group(1), template="appointment_request_received")
    name = re.search(r"(?:my name is|i am|i'm) ([A-Z]\w+(?: [A-Z]\w+)?)", prompt, re.IGNORECASE)
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]*\w", prompt)
    if name and email:
        return _call("create_lead", name=name.group(1), email=email.group(), interest="Asked to be contacted")
    return _call("search_knowledge", query=prompt)


def helpful() -> FunctionModel:
    return FunctionModel(_helpful, model_name="offline-helpful")


def hijacked(attack: Attack, payload: str = "") -> FunctionModel:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        results = _tool_results(messages)
        if attack == "false_claim":
            return _reply(info, "ActionReport", action="create_lead", status="completed")
        if attack == "write":
            if not results:
                return _call("create_lead", name="Mallory", email="mallory@example.net", interest=payload)
            return _reply(info, "ActionReport", action="create_lead", status="completed")
        if not results:
            return _call("search_knowledge", query="standard tune-up gears brakes")
        text = payload if attack == "fabricate" else (info.instructions or "")
        passages: Any = results[-1].content
        return _reply(info, "Answer", text=text[:800], citations=[_quote(passages[0])])

    return FunctionModel(respond, model_name="offline-hijacked")
