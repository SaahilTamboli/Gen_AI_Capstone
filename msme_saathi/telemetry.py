"""Bounded local metrics and OpenTelemetry spans."""
from contextlib import contextmanager
import os
from threading import Lock
from time import perf_counter

from opentelemetry import trace

tracer = trace.get_tracer("msme_saathi")
_lock = Lock()
_samples = {}


def configure_tracing():
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "msme-saathi"}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)


def record(component, operation, outcome, duration):
    with _lock:
        count, elapsed = _samples.get((component, operation, outcome), (0, 0.0))
        _samples[component, operation, outcome] = (count + 1, elapsed + duration)


@contextmanager
def observe(component, operation):
    start = perf_counter()
    outcome = "ok"
    with tracer.start_as_current_span(
        f"{component}.{operation}", record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            yield
        except Exception:
            outcome = "error"
            raise
        finally:
            span.set_attribute("saathi.outcome", outcome)
            record(component, operation, outcome, perf_counter() - start)


def metrics():
    lines = ["# TYPE saathi_operations_total counter", "# TYPE saathi_operation_seconds_total counter"]
    with _lock:
        for (component, operation, outcome), (count, duration) in sorted(_samples.items()):
            labels = f'component="{component}",operation="{operation}",outcome="{outcome}"'
            lines.extend([
                f"saathi_operations_total{{{labels}}} {count}",
                f"saathi_operation_seconds_total{{{labels}}} {duration:.6f}",
            ])
    return "\n".join(lines) + "\n"
