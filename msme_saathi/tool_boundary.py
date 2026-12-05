"""Allowlisted synchronous tool dispatch for graph nodes."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import inspect
import json
import logging
from threading import Lock

from time import perf_counter

from msme_saathi.mcp_servers.schemas import TOOL_PERMISSION_CATALOG
from msme_saathi.telemetry import observe, record

logger = logging.getLogger("uvicorn.error").getChild("tools")
_policies = {
    "search_policies": ("msme-policies-kb.search_policies", list),
    "get_policy_clause": ("msme-policies-kb.get_policy_clause", dict),
    "get_document_checklist": ("msme-policies-kb.get_document_checklist", dict),
    "evaluate_eligibility": ("rule-engine.evaluate_eligibility", dict),
    "get_policy_rules": ("rule-engine.get_policy_rules", dict),
    "extract_document_fields": ("doc-check.extract_document_fields", dict),
    "compare_document_fields": ("doc-check.compare_document_fields", dict),
    "create_application_draft": ("mock-portal.create_application_draft", dict),
    "submit_application": ("mock-portal.submit_application", dict),
    "get_application_status": ("mock-portal.get_application_status", dict),
}


@dataclass
class ToolScope:
    database: object
    thread_id: str
    adapters: dict = field(default_factory=dict)
    remaining: int = 40
    lock: Lock = field(default_factory=Lock)


scope = ContextVar("saathi_tool_scope", default=None)
active_agent: ContextVar[str | None] = ContextVar("saathi_active_agent", default=None)


@contextmanager
def tool_scope(database, thread_id, adapters=None):
    token = scope.set(ToolScope(database, thread_id, adapters or {}))
    try:
        yield
    finally:
        scope.reset(token)


@contextmanager
def agent_context(agent_name: str):
    """Bind the calling specialist identity so `@protect` enforces per-agent READ/WRITE permissions."""
    token = active_agent.set(agent_name)
    try:
        yield
    finally:
        active_agent.reset(token)


def protect(function):
    if function.__name__ not in _policies:
        raise ValueError("Unregistered tool")
    action, response_type = _policies[function.__name__]
    signature = inspect.signature(function)

    @wraps(function)
    def dispatch(*args, **kwargs):
        active = scope.get()
        caller = active_agent.get()
        outcome = "denied"
        started = perf_counter()
        try:
            with observe("tool", action):
                if caller is not None:
                    spec = TOOL_PERMISSION_CATALOG.get(function.__name__)
                    allowed_agents = spec.get("allowed_agents", ()) if isinstance(spec, dict) else ()
                    if spec is None or caller not in allowed_agents:
                        raise PermissionError(
                            f"Agent '{caller}' is not permitted to invoke tool '{function.__name__}'."
                        )
                if active is not None:
                    with active.lock:
                        if active.remaining < 1:
                            raise RuntimeError("Tool budget exceeded")
                        active.remaining -= 1
                signature.bind(*args, **kwargs)
                outcome = "error"
                implementation = active.adapters.get(action, function) if active else function
                result = implementation(*args, **kwargs)
                if not isinstance(result, response_type):
                    raise ValueError("Invalid tool response")
                encoded = json.dumps(result, allow_nan=False)
                if len(encoded) > 128_000:
                    raise ValueError("Tool response too large")
                outcome = "denied" if isinstance(result, dict) and result.get("ok") is False else "ok"
                return result
        finally:
            record("tool_decision", action, outcome, perf_counter() - started)
            logger.info(
                json.dumps(
                    {
                        "event": "tool_dispatch",
                        "agent": caller or "unscoped",
                        "tool": action,
                        "outcome": outcome,
                    }
                )
            )

    return dispatch


def read_adapters(adapters):
    """Only permit explicit read implementations. The protected write keeps its verifier."""
    registered = {action for action, _ in _policies.values()} - {"mock-portal.submit_application"}
    configured = dict(adapters or {})
    if not configured.keys() <= registered or not all(map(callable, configured.values())):
        raise ValueError("Invalid read tool adapters")
    return configured
