"""Role 4 HTTP boundary for the local demo and conversational Chat UI."""
import json
import logging
import re
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from msme_saathi.config import get_embedding_model, get_llm_model, use_llm
from msme_saathi.guardrails import run_input_guardrails, run_output_guardrails
from msme_saathi.knowledge.hybrid_retriever import (
    DEFAULT_MYSCHEME_CORPUS_PATH,
    get_default_retriever,
    get_myscheme_retriever,
)
from msme_saathi.llm import OpenRouterClient
from msme_saathi.runtime import DemoRunner, ResumeRequest, RunError, UploadedDocInput
from msme_saathi.telemetry import configure_tracing, metrics, record, tracer

app = FastAPI(title="MSME-Incentive Saathi")
configure_tracing()
app.state.runner = DemoRunner()
WEB = Path(__file__).with_name("web")
app.mount("/assets", StaticFiles(directory=WEB), name="assets")
logger = logging.getLogger("uvicorn.error").getChild("request")
ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
Identifier = Annotated[str, StringConstraints(pattern=ID_PATTERN)]
MAX_BODY = 32_768


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    request_id: Identifier | None = None
    message: str = Field(min_length=1, max_length=4000)
    locale: Literal["en", "hi", "mr"] = "en"
    session_id: Identifier | None = None


class RunStartRequest(ChatRequest):
    documents: list[UploadedDocInput] = Field(default_factory=list, max_length=6)
    memory_consent: bool = False


class ChatResponse(BaseModel):
    request_id: str
    status: Literal["stub"]
    answer: str
    citations: list[str]
    missing_information: list[str]


def error(request: Request, status: int, code: str, headers=None) -> JSONResponse:
    request.state.error_code = code
    return JSONResponse(
        {"request_id": request.state.request_id, "code": code}, status_code=status, headers=headers
    )


@app.middleware("http")
async def request_boundary(request: Request, call_next):
    started = perf_counter()
    supplied = request.headers.get("X-Request-ID", "")
    request.state.request_id = supplied if re.fullmatch(ID_PATTERN, supplied) else uuid4().hex
    with tracer.start_as_current_span("http.request", record_exception=False, set_status_on_exception=False) as span:
        try:
            response = await call_next(request)
        except Exception:
            response = error(request, 500, "internal_error")
        route = request.scope.get("route")
        operation = getattr(route, "path", "other")
        span.set_attribute("http.route", operation)
        span.set_attribute("http.response.status_code", response.status_code)
        if operation != "/metrics":
            record("http", operation, str(response.status_code), perf_counter() - started)
    response.headers["X-Request-ID"] = request.state.request_id
    if operation.startswith("/api/runs") or operation == "/" or request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "no-store"
    logger.info(json.dumps({
        "event": "http_request",
        "request_id": request.state.request_id,
        "outcome": response.status_code,
        "error_code": getattr(request.state, "error_code", None),
        "duration_ms": round((perf_counter() - started) * 1000, 2),
    }))
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return error(request, 422, "invalid_request")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    return error(request, exc.status_code, code, exc.headers)


@app.get("/health/live")
def live():
    return {"status": "live"}


@app.get("/health/ready")
def ready():
    return {"status": "ready", "mode": "stub", "integrations": "disabled"}


@app.get("/api/ui-status")
def ui_status():
    return {
        "ok": True,
        "llm_enabled": use_llm(),
        "llm_model": get_llm_model("specialist"),
        "embedding_model": get_embedding_model(),
        "curated_schemes": 42,
        "myscheme_schemes": 147 if DEFAULT_MYSCHEME_CORPUS_PATH.exists() else 0,
    }


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(WEB / "index.html", headers={"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"})


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return PlainTextResponse(metrics(), media_type="text/plain; version=0.0.4")


@app.exception_handler(RunError)
async def run_error(request: Request, exc: RunError):
    return error(request, exc.status, exc.code)


async def read_json(request, model):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise RunError(415, "unsupported_media_type")
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) + len(body) > MAX_BODY:
            raise RunError(413, "payload_too_large")
        body.extend(chunk)
    try:
        return model.model_validate_json(body)
    except ValidationError:
        raise RunError(422, "invalid_request") from None


_GREETING_TOKENS = {
    "hi", "hello", "hey", "hii", "helo", "namaste", "namaskar", "help",
    "hi saathi", "hello saathi", "नमस्ते", "नमस्कार", "मदद", "सहायता",
}

_GREETING_REPLIES = {
    "en": (
        "Namaste! I am MSME-Incentive Saathi. You can chat with me in two ways:\n"
        "- Ask general questions about any of 189 Central & Maharashtra schemes (e.g., \"What is Biotechnology Ignition Grant?\" or \"Explain PMEGP\").\n"
        "- Share your enterprise details (district, sector, machinery investment in Lakhs, solar/greenfield plans) to check exact statutory eligibility and prepare a draft application."
    ),
    "hi": (
        "नमस्ते! मैं MSME-Incentive Saathi हूँ। आप मुझसे दो तरीकों से बात कर सकते हैं:\n"
        "- 189 केंद्रीय और महाराष्ट्र योजनाओं के बारे में प्रश्न पूछें (जैसे \"Biotechnology Ignition Grant क्या है?\")।\n"
        "- अपने उद्योग का विवरण (जिला, क्षेत्र, मशीनरी निवेश लाख में) बताकर पात्रता जांचें और आवेदन ड्राफ्ट तैयार करें।"
    ),
    "mr": (
        "नमस्कार! मी MSME-Incentive Saathi आहे. तुम्ही माझ्याशी दोन प्रकारे संवाद साधू शकता:\n"
        "- 189 केंद्र व महाराष्ट्र योजनांबद्दल माहिती विचारा (उदा. \"Biotechnology Ignition Grant काय आहे?\").\n"
        "- तुमच्या उद्योगाची माहिती (जिल्हा, क्षेत्र, मशिनरी गुंतवणूक लाखांमध्ये) देऊन पात्रता तपासा आणि अर्जाचा मसुदा तयार करा."
    ),
}


def _assistant_reply(message: str, locale: str) -> dict:
    guard = run_input_guardrails(message, language=locale, defenses_enabled=True)
    if not guard.allowed:
        return {
            "mode": "qa",
            "answer": guard.localized_refusal or guard.reason or "Blocked by security guardrail.",
            "sources": [],
            "guardrail_blocked": True,
        }

    clean = re.sub(r"[^a-z\u0900-\u097F\s]", "", guard.sanitized_text.lower()).strip()
    if clean in _GREETING_TOKENS:
        return {
            "mode": "qa",
            "answer": _GREETING_REPLIES.get(locale, _GREETING_REPLIES["en"]),
            "sources": [],
            "guardrail_blocked": False,
        }

    hits = list(get_default_retriever().search_policies(query=guard.sanitized_text, broadened=True, top_k=3))
    if DEFAULT_MYSCHEME_CORPUS_PATH.exists():
        hits.extend(get_myscheme_retriever().search_policies(query=guard.sanitized_text, broadened=True, top_k=3))

    by_id: dict[str, dict] = {}
    for item in hits:
        pid = item.get("policy_id")
        if pid and (pid not in by_id or item.get("score", 0.0) > by_id[pid].get("score", 0.0)):
            by_id[pid] = item
    top_hits = sorted(by_id.values(), key=lambda x: x.get("score", 0.0), reverse=True)[:5]

    sources = [
        {
            "policy_id": h["policy_id"],
            "scheme_name": h["scheme_name"],
            "authority": h.get("authority", ""),
            "clause_id": h.get("clause_id", ""),
            "source_url": h.get("source_url", ""),
        }
        for h in top_hits
    ]

    answer = ""
    if use_llm() and top_hits:
        context_lines = "\n".join(
            f"- {h['policy_id']} | {h['scheme_name']} ({h.get('authority', '')}) | "
            f"Clause {h.get('clause_id', '')}: {h.get('snippet', '')} | URL: {h.get('source_url', '')}"
            for h in top_hits
        )
        res = OpenRouterClient().chat(
            role="specialist",
            prompt_name="response_synthesis",
            prompt_kwargs={"language": locale},
            user_content=(
                f"User question: {guard.sanitized_text}\n\n"
                f"Retrieved official scheme passages:\n{context_lines}\n\n"
                "Answer concisely using only the retrieved official schemes above, cite policy IDs and clauses, "
                "and invite the user to share their unit details (district, sector, investment in Lakhs, Udyam status) "
                "if they want a formal eligibility check."
            ),
        )
        if res and res.text:
            answer, _ = run_output_guardrails(res.text, {}, language=locale, defenses_enabled=True)

    if not answer:
        if top_hits:
            lines = [f"Here are the top matching official schemes for \"{guard.sanitized_text}\":"]
            for h in top_hits:
                lines.append(
                    f"- {h['scheme_name']} ({h['policy_id']}, Clause {h.get('clause_id', '')}): {h.get('snippet', '')}"
                )
            lines.append(
                "Share your enterprise details (district, sector, machinery investment in Lakhs) whenever you want me to check your exact eligibility."
            )
            answer = "\n".join(lines)
        else:
            answer = "I could not find a matching MSME scheme for that query. Try sharing your enterprise district, sector, and machinery investment in Lakhs."

    return {
        "mode": "qa",
        "answer": answer,
        "sources": sources,
        "guardrail_blocked": False,
    }


@app.post("/api/assistant")
async def assistant_chat(request: Request):
    payload = await read_json(request, ChatRequest)
    return await run_in_threadpool(_assistant_reply, payload.message, payload.locale)


@app.post("/api/runs")
async def start_run(request: Request):
    payload = await read_json(request, RunStartRequest)
    return await run_in_threadpool(
        app.state.runner.start,
        payload.message,
        payload.locale,
        payload.documents,
        payload.memory_consent,
    )


@app.post("/api/runs/stream")
async def stream_run(request: Request):
    """Stream Server-Sent Events (plan -> node -> result) over FastAPI."""
    payload = await read_json(request, RunStartRequest)
    outcome = await run_in_threadpool(
        app.state.runner.start,
        payload.message,
        payload.locale,
        payload.documents,
        payload.memory_consent,
    )

    def _event_stream():
        yield f"event: plan\ndata: {json.dumps({'stages': ['profile', 'candidate_schemes', 'rules', 'documents', 'draft']})}\n\n"
        yield f"event: node\ndata: {json.dumps({'status': outcome.get('status'), 'run_id': outcome.get('run_id')})}\n\n"
        yield f"event: result\ndata: {json.dumps(outcome)}\n\n"

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Request-ID": request.state.request_id},
    )


@app.get("/api/runs/{run_id}")
def get_run(request: Request, run_id: Identifier):
    return app.state.runner.get(run_id, request.headers.get("Authorization", ""))


@app.get("/api/runs/{run_id}/status")
def run_memory_status(request: Request, run_id: Identifier):
    return app.state.runner.status(run_id, request.headers.get("Authorization", ""))


@app.post("/api/runs/{run_id}/resume")
async def resume_run(request: Request, run_id: Identifier):
    payload = await read_json(request, ResumeRequest)
    return await run_in_threadpool(
        app.state.runner.resume, run_id, request.headers.get("Authorization", ""), payload
    )


@app.delete("/api/runs/{run_id}")
def forget_run(request: Request, run_id: Identifier):
    app.state.runner.forget(run_id, request.headers.get("Authorization", ""))
    return {"status": "deleted"}


@app.post(
    "/api/chat",
    response_model=ChatResponse,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": ChatRequest.model_json_schema()}},
        }
    },
)
async def chat(request: Request):
    payload = await read_json(request, ChatRequest)
    if payload.request_id and not request.headers.get("X-Request-ID"):
        request.state.request_id = payload.request_id
    return ChatResponse(
        request_id=request.state.request_id,
        status="stub",
        answer="The chat API is running in stub mode.",
        citations=[],
        missing_information=[],
    )
