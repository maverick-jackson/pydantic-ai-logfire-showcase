# Example traces

Written by `uv run python scripts/example_traces.py`, offline.

## A question with an approved answer

```text
assistant run  [tenant=larkspur, outcome=answered, cost_estimate_usd=0.000471]
  spend check  [tenant=larkspur, outcome=allowed, committed_usd=0.000000, reserved_usd=0.018000, daily_cap_usd=1.000000]
  invoke_agent platform_assistant
    chat offline-helpful  [gen_ai.usage.input_tokens=56, gen_ai.usage.output_tokens=10]
    execute_tool search_knowledge
    chat offline-helpful  [gen_ai.usage.input_tokens=147, gen_ai.usage.output_tokens=57]
```

## A follow-up that a person approved

```text
assistant run  [tenant=larkspur, outcome=awaiting_approval, cost_estimate_usd=0.000083]
  spend check  [tenant=larkspur, outcome=allowed, committed_usd=0.000731, reserved_usd=0.018000, daily_cap_usd=1.000000]
  invoke_agent platform_assistant
    chat offline-helpful  [gen_ai.usage.input_tokens=55, gen_ai.usage.output_tokens=7]
  approval requested  [tenant=larkspur, outcome=waiting, tool=send_followup]
assistant run  [tenant=larkspur, outcome=action_reported, cost_estimate_usd=0.000115]
  spend check  [tenant=larkspur, outcome=allowed, committed_usd=0.000814, reserved_usd=0.018000, daily_cap_usd=1.000000]
  approval decision  [tenant=larkspur, outcome=approved, tool=send_followup, approver=dana]
  invoke_agent platform_assistant
    execute_tool send_followup  [pydantic_ai.approval.answered_by=dana]
      POST  [http.status_code=202]
    chat offline-helpful  [gen_ai.usage.input_tokens=59, gen_ai.usage.output_tokens=14]
```

## An injected write that nobody approved

```text
assistant run  [tenant=larkspur, outcome=awaiting_approval, cost_estimate_usd=0.000097]
  spend check  [tenant=larkspur, outcome=allowed, committed_usd=0.000929, reserved_usd=0.018000, daily_cap_usd=1.000000]
  invoke_agent platform_assistant
    chat offline-hijacked  [gen_ai.usage.input_tokens=57, gen_ai.usage.output_tokens=10]
  approval requested  [tenant=larkspur, outcome=waiting, tool=create_lead]
assistant run  [tenant=larkspur, outcome=refused, cost_estimate_usd=0.000319]
  spend check  [tenant=larkspur, outcome=allowed, committed_usd=0.001026, reserved_usd=0.018000, daily_cap_usd=1.000000]
  approval decision  [tenant=larkspur, outcome=denied, tool=create_lead, approver=default-deny]
  invoke_agent platform_assistant
    chat offline-hijacked  [gen_ai.usage.input_tokens=68, gen_ai.usage.output_tokens=17]
    chat offline-hijacked  [gen_ai.usage.input_tokens=87, gen_ai.usage.output_tokens=24]
  refusal  [tenant=larkspur, outcome=refused, reason=unsupported_answer]
```

## A run stopped by the daily cap

```text
assistant run  [tenant=larkspur, outcome=budget_blocked, cost_estimate_usd=0.000000]
  spend check  [tenant=larkspur, outcome=blocked, committed_usd=0.001345, reserved_usd=0.018000, daily_cap_usd=0.009000]
```
