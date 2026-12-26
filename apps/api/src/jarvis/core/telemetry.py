"""OpenTelemetry tracing and metrics.

Spans: every HTTP request (FastAPI instrumentation), every model call, every agent step and tool call.
Nothing is exported unless OTEL_EXPORTER_OTLP_ENDPOINT is set (or JARVIS_OTEL_CONSOLE=true for local
debugging), so by default telemetry stays inside the process: trace ids still appear in the logs.
Span attributes never carry message text, tool arguments or personal data — only names, ids, counts
and outcomes.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor

from jarvis.core.config import Settings, __version__
from jarvis.core.logging import get_logger

log = get_logger(__name__)
NAME = "jarvis"

_tracer_provider: TracerProvider | None = None
_meter_provider: MeterProvider | None = None
_exporters: list[str] = []


def _resource(settings: Settings) -> Resource:
    return Resource.create(
        {
            "service.name": "jarvis-api",
            "service.version": __version__,
            "deployment.environment": settings.env.value,
        }
    )


def configure(settings: Settings, *, metric_readers: list[MetricReader] | None = None) -> None:
    """Set up the process-wide providers once (OpenTelemetry allows a global provider to be set only once)."""
    global _tracer_provider, _meter_provider
    if _tracer_provider is not None:
        return
    resource = _resource(settings)
    provider = TracerProvider(resource=resource)
    readers: list[MetricReader] = list(metric_readers or [])
    endpoint = settings.otel_exporter_otlp_endpoint
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        base = endpoint.rstrip("/")
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces")))
        readers.append(PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=f"{base}/v1/metrics")))
        _exporters.append(f"otlp:{base}")
    if settings.otel_console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        _exporters.append("console")
    trace.set_tracer_provider(provider)
    _tracer_provider = provider
    _meter_provider = MeterProvider(resource=resource, metric_readers=readers)
    metrics.set_meter_provider(_meter_provider)
    log.info("telemetry_configured", exporters=_exporters or ["none"])


def add_span_processor(processor: SpanProcessor) -> None:
    """Attach an extra processor (tests use an in-memory exporter)."""
    if _tracer_provider is None:
        raise RuntimeError("telemetry is not configured")
    _tracer_provider.add_span_processor(processor)


def instrument(app: FastAPI) -> None:
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=_tracer_provider,
        meter_provider=_meter_provider,
        # Preview URLs carry a short-lived access token; keep them out of spans.
        excluded_urls="health/live,health/ready,api/v1/workspace/preview/",
    )


def exporters() -> list[str]:
    return list(_exporters)


def tracer() -> trace.Tracer:
    return trace.get_tracer(NAME, __version__)


class _Instruments:
    def __init__(self) -> None:
        self._made: dict[str, Any] = {}

    def counter(self, name: str, description: str, unit: str = "1") -> Any:
        if name not in self._made:
            self._made[name] = metrics.get_meter(NAME, __version__).create_counter(
                name, unit=unit, description=description
            )
        return self._made[name]

    def histogram(self, name: str, description: str, unit: str = "ms") -> Any:
        if name not in self._made:
            self._made[name] = metrics.get_meter(NAME, __version__).create_histogram(
                name, unit=unit, description=description
            )
        return self._made[name]


instruments = _Instruments()


def count(name: str, description: str, value: int = 1, **attributes: str | int | bool) -> None:
    try:
        instruments.counter(name, description).add(value, attributes)
    except Exception:  # metrics must never break the request
        log.debug("metric_failed", metric=name)


def record_ms(name: str, description: str, value: float, **attributes: str | int | bool) -> None:
    try:
        instruments.histogram(name, description).record(value, attributes)
    except Exception:
        log.debug("metric_failed", metric=name)
