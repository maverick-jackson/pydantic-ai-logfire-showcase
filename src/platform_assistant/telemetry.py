"""Logfire setup. Offline unless LOGFIRE_TOKEN is set, and content free unless someone opts in."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

import logfire
from logfire.types import StringValue
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w-])\+?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])")


def redact(text: str) -> str:
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


def _redact_value(value: StringValue) -> str:
    return redact(value.value)


class JsonLinesExporter(SpanExporter):
    """Writes finished spans to a local file so a trace can be read with no account."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with self._path.open("a", encoding="utf-8") as file:
            for span in spans:
                file.write(json.dumps(json.loads(span.to_json(indent=None))) + "\n")
        return SpanExportResult.SUCCESS


def configure(
    *, trace_file: Path | None = None, processors: Sequence[SpanProcessor] = (), include_content: bool = False
) -> None:
    extra = list(processors)
    if trace_file is not None:
        extra.append(SimpleSpanProcessor(JsonLinesExporter(trace_file)))
    logfire.configure(
        service_name="platform-assistant",
        send_to_logfire="if-token-present",
        console=False,
        additional_span_processors=extra,
        scrubbing=logfire.ScrubbingOptions(transform_string=_redact_value),
    )
    logfire.instrument_pydantic_ai(include_content=include_content, include_binary_content=False)
    # Covers model provider calls. The mail client is instrumented where it is built.
    logfire.instrument_httpx()
