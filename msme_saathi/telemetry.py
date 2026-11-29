"""Bounded local Prometheus metrics and OpenTelemetry spans."""

from __future__ import annotations

from contextlib import contextmanager
import os
from threading import Lock
from time import perf_counter

from opentelemetry import trace

tracer = trace.get_tracer("msme_saathi")
_lock = Lock()
_samples: dict[tuple[str, str, str], tuple[int, float]] = {}

# Domain operational counters/gauges (Capstone Operations Minimum Bar)
_pii_masked_hits = 0
_guardrail_blocks: dict[str, int] = {}
_questions_sum = 0
_questions_chats = 0
_verdict_counts: dict[str, int] = {}
_waiting_approvals = 0
_llm_tokens: dict[tuple[str, str], int] = {}
_llm_cost_usd: dict[str, float] = {}


def configure_tracing() -> None:
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "msme-saathi"}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)


def record(component: str, operation: str, outcome: str, duration: float) -> None:
    with _lock:
        count, elapsed = _samples.get((component, operation, outcome), (0, 0.0))
        _samples[component, operation, outcome] = (count + 1, elapsed + duration)


def record_pii_mask(count: int) -> None:
    global _pii_masked_hits
    if count > 0:
        with _lock:
            _pii_masked_hits += int(count)


def record_guardrail_block(category: str) -> None:
    with _lock:
        _guardrail_blocks[category] = _guardrail_blocks.get(category, 0) + 1


def record_questions(count: int) -> None:
    global _questions_sum, _questions_chats
    with _lock:
        _questions_sum += max(0, int(count))
        _questions_chats += 1


def record_verdict_outcome(verdict: str) -> None:
    with _lock:
        _verdict_counts[verdict] = _verdict_counts.get(verdict, 0) + 1


def set_waiting_approvals(count: int) -> None:
    global _waiting_approvals
    with _lock:
        _waiting_approvals = max(0, int(count))


def record_llm_usage(
    role: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
) -> None:
    with _lock:
        _llm_tokens[(role, "prompt")] = _llm_tokens.get((role, "prompt"), 0) + max(0, int(prompt_tokens))
        _llm_tokens[(role, "completion")] = _llm_tokens.get((role, "completion"), 0) + max(0, int(completion_tokens))
        _llm_cost_usd[model] = _llm_cost_usd.get(model, 0.0) + max(0.0, float(cost_usd))


@contextmanager
def observe(component: str, operation: str):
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


def metrics() -> str:
    lines = [
        "# TYPE saathi_operations_total counter",
        "# TYPE saathi_operation_seconds_total counter",
    ]
    with _lock:
        for (component, operation, outcome), (count, duration) in sorted(_samples.items()):
            labels = f'component="{component}",operation="{operation}",outcome="{outcome}"'
            lines.extend([
                f"saathi_operations_total{{{labels}}} {count}",
                f"saathi_operation_seconds_total{{{labels}}} {duration:.6f}",
            ])

        lines.append("# TYPE saathi_masked_pii_hits_total counter")
        lines.append(f"saathi_masked_pii_hits_total {_pii_masked_hits}")

        lines.append("# TYPE saathi_waiting_approvals gauge")
        lines.append(f"saathi_waiting_approvals {_waiting_approvals}")

        avg_q = (_questions_sum / _questions_chats) if _questions_chats else 0.0
        lines.append("# TYPE saathi_questions_per_chat gauge")
        lines.append(f"saathi_questions_per_chat {avg_q:.4f}")
        lines.append("# TYPE saathi_questions_total counter")
        lines.append(f"saathi_questions_total {_questions_sum}")
        lines.append("# TYPE saathi_chats_completed_total counter")
        lines.append(f"saathi_chats_completed_total {_questions_chats}")

        lines.append("# TYPE saathi_verdicts_total counter")
        for verdict in ("eligible", "not_eligible", "cant_tell"):
            lines.append(f'saathi_verdicts_total{{verdict="{verdict}"}} {_verdict_counts.get(verdict, 0)}')

        total_v = sum(_verdict_counts.values())
        cant_tell_rate = (_verdict_counts.get("cant_tell", 0) / total_v) if total_v else 0.0
        lines.append("# TYPE saathi_cant_tell_rate gauge")
        lines.append(f"saathi_cant_tell_rate {cant_tell_rate:.4f}")

        lines.append("# TYPE saathi_guardrail_blocks_total counter")
        for category, count in sorted(_guardrail_blocks.items()):
            lines.append(f'saathi_guardrail_blocks_total{{category="{category}"}} {count}')

        lines.append("# TYPE saathi_llm_tokens_total counter")
        for (role, kind), tok in sorted(_llm_tokens.items()):
            lines.append(f'saathi_llm_tokens_total{{role="{role}",kind="{kind}"}} {tok}')

        lines.append("# TYPE saathi_llm_cost_usd_total counter")
        for model, usd in sorted(_llm_cost_usd.items()):
            lines.append(f'saathi_llm_cost_usd_total{{model="{model}"}} {usd:.6f}')

    return "\n".join(lines) + "\n"
