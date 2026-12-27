"""Settings and prices. Live mode refuses to start without prices, since a cap needs a cost."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from pydantic_ai import UsageLimits
from pydantic_ai.usage import RunUsage

ROOT = Path(__file__).resolve().parents[2]
MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Pricing:
    """USD per million tokens. The defaults are illustrative figures for the offline model."""

    input_usd: Decimal = Decimal("1.00")
    output_usd: Decimal = Decimal("4.00")

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (input_tokens * self.input_usd + output_tokens * self.output_usd) / MILLION


@dataclass(frozen=True)
class Settings:
    tenant: str = "larkspur"
    knowledge_file: Path = ROOT / "knowledge" / "larkspur.yaml"
    state_dir: Path = ROOT / "var"
    model: str | None = None
    pricing: Pricing = field(default_factory=Pricing)
    daily_cap_usd: Decimal = Decimal("1.00")
    request_limit: int = 6
    input_tokens_limit: int = 12_000
    output_tokens_limit: int = 1_500
    max_tokens_per_response: int = 600
    max_message_chars: int = 2_000
    trace_content: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        model = env.get("ASSISTANT_MODEL")
        pricing = Pricing()
        if model:
            try:
                pricing = Pricing(
                    Decimal(env["ASSISTANT_INPUT_USD_PER_MTOK"]),
                    Decimal(env["ASSISTANT_OUTPUT_USD_PER_MTOK"]),
                )
            except KeyError as missing:
                raise SystemExit(f"ASSISTANT_MODEL is set, so {missing.args[0]} is required too") from None
        return cls(
            model=model,
            pricing=pricing,
            daily_cap_usd=Decimal(env.get("ASSISTANT_DAILY_CAP_USD", "1.00")),
            trace_content=env.get("ASSISTANT_TRACE_CONTENT") == "1",
        )

    @property
    def usage_limits(self) -> UsageLimits:
        return UsageLimits(
            request_limit=self.request_limit,
            input_tokens_limit=self.input_tokens_limit,
            output_tokens_limit=self.output_tokens_limit,
        )

    @property
    def worst_case_usd(self) -> Decimal:
        """Price of a run that uses its whole token allowance. This is what each run reserves."""
        return self.pricing.cost(self.input_tokens_limit, self.output_tokens_limit)

    def cost(self, usage: RunUsage) -> Decimal:
        return self.pricing.cost(usage.input_tokens, usage.output_tokens)
