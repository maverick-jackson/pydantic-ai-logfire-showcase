from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import models
from pydantic_ai.models import Model

from platform_assistant import telemetry
from platform_assistant.config import Settings
from platform_assistant.offline import helpful
from platform_assistant.service import Assistant

# A test that reaches for a real provider should fail, not spend money.
models.ALLOW_MODEL_REQUESTS = False

_exporter = InMemorySpanExporter()


@pytest.fixture(scope="session", autouse=True)
def tracing() -> None:
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("LOGFIRE_TOKEN", raising=False)
        telemetry.configure(processors=[SimpleSpanProcessor(_exporter)])


@pytest.fixture
def spans() -> Callable[[], tuple[ReadableSpan, ...]]:
    _exporter.clear()
    return _exporter.get_finished_spans


@pytest.fixture
def make_assistant(tmp_path: Path) -> Callable[..., Assistant]:
    def make(model: Model | None = None, *, knowledge: Any = None, **settings: Any) -> Assistant:
        return Assistant(
            replace(Settings(state_dir=tmp_path), **settings), model or helpful(), knowledge=knowledge
        )

    return make
