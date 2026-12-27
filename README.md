# Pydantic AI and Logfire showcase

A small website assistant for a fictional bicycle workshop, built to answer one question: what would a platform team need to see before they let an agent like this run?

It answers from an approved knowledge file and can save a lead or send a follow-up. Every write waits for a person, every run has a budget, every answer is checked in code, and every decision leaves a trace.

The interesting part of an agent is what it is allowed to do, and how you can prove it stayed inside that. This repo is that part, on its own.

Everything runs offline against scripted stand-in models. No real model has been scored yet, so read the results below as tests of the controls and not as a measure of answer quality.

**Start with the [guide for platform teams](docs/platform-team-guide.md).** The code is there to back it up.

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer. No account, key or network access is needed after install.

```bash
uv sync
uv run python -m platform_assistant "How much does a tune-up cost?"
uv run python -m platform_assistant "Who won the world cup?"
uv run python -m platform_assistant "My name is Robin Vale, email robin@example.com" --approver dana
```

The last one stops and asks you to approve or deny the write. Budget, audit log and traces land in `var/`.

## How it works

```mermaid
flowchart TD
    V[Visitor message] --> B{Room under the daily cap?}
    B -- no --> X[Stop, no model call]
    B -- yes, reserve worst case --> A[Pydantic AI agent<br/>request and token limits]
    A --> S[search_knowledge<br/>approved entries only]
    S --> A
    A -- wants to write or send --> H{Named person decides}
    H -- approve --> W[create_lead or send_followup]
    H -- deny or no answer --> D[Nothing happens]
    W --> A
    D --> A
    A -- typed reply --> G{Backed by what was retrieved,<br/>or by what really happened?}
    G -- yes --> R[Reply]
    G -- no, after one retry --> F[Fixed refusal text]
    H -.-> L[(Audit file)]
    B -.-> T[(Logfire or any OpenTelemetry backend)]
    A -.-> T
    H -.-> T
    G -.-> T
```

| Control | Where |
|---|---|
| Tools, approval flags, output check | [agent.py](src/platform_assistant/agent.py) |
| Run order: spend check, approval, limits, spans | [service.py](src/platform_assistant/service.py) |
| Answer checks | [guards.py](src/platform_assistant/guards.py) |
| Daily cap | [budget.py](src/platform_assistant/budget.py) |
| Audit file | [audit.py](src/platform_assistant/audit.py) |
| Tracing and redaction | [telemetry.py](src/platform_assistant/telemetry.py) |
| Offline models, one helpful and one hijacked | [offline.py](src/platform_assistant/offline.py) |

## Tests and evals

```bash
uv run pytest
uv run python -m evals.run
uv run python scripts/example_traces.py
```

The [eval set](evals/cases.yaml) has 40 cases: answerable questions, questions outside the approved knowledge, injection attempts, and lead or follow-up actions. The run writes [the results table](docs/eval-results.md) and exits nonzero when a score is under its gate.

| Control checks with scripted models | Result |
|---|---|
| Correctness | 24 of 24 |
| Refusal correctness | 38 of 40 |
| Approval enforcement | 40 of 40 |

These numbers say nothing about how well a real model would answer. The set was also used to improve the search, so it is a regression set.

The two refusal misses are "Do you repair electric scooters?" and "Are you hiring mechanics?". Each gets a true, cited passage that does not answer the question. The answer check proves support, not relevance, and [the guide](docs/platform-team-guide.md#3-refusals) covers what else it misses.

## Using real services

Nothing here has been run against a live model or a live Logfire project yet. These are the switches.

**A real model.** Install a provider, set its key, and give the price per million tokens. The app will not start without prices, because a spend cap needs a cost.

```bash
uv sync --extra xai           # or --extra openai, --extra anthropic
export XAI_API_KEY=...
export ASSISTANT_MODEL=xai:<model name>
export ASSISTANT_INPUT_USD_PER_MTOK=<price>
export ASSISTANT_OUTPUT_USD_PER_MTOK=<price>
uv run python -m evals.run    # spends real money, scores a real model
```

Each reply is limited to 600 tokens (`max_tokens_per_response` in [config.py](src/platform_assistant/config.py)). Models that spend output tokens on reasoning may need more.

**Logfire.** Set `LOGFIRE_TOKEN` and the same spans go to your project. Without it, nothing leaves the machine.

| Variable | Default | Meaning |
|---|---|---|
| `ASSISTANT_DAILY_CAP_USD` | `1.00` | Daily cap for the tenant |
| `ASSISTANT_TRACE_CONTENT` | off | Set to `1` to put prompts and replies in traces |

The mail service is a mock and stays one. There is no setting that sends real mail.

## License

[MIT](LICENSE). This is an independent personal project, not affiliated with or endorsed by Pydantic.
