"""Role 4 HTTP boundary for the local demo."""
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
from starlette.exceptions import HTTPException
from starlette.concurrency import run_in_threadpool

from msme_saathi.runtime import DemoRunner, ResumeRequest, RunError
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
    profile_context: dict[str, object] | None = None
    selected_policy_id: str | None = Field(default=None, max_length=64)
    uploaded_documents: list[dict[str, object]] | None = Field(default=None, max_length=15)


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
    if operation.startswith("/api/runs"):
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


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(WEB / "index.html", headers={"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"})


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return PlainTextResponse(metrics(), media_type="text/plain; version=0.0.4")


_SAMPLE_DOCS_DIR = Path(__file__).resolve().parents[1] / "data" / "sample_docs"
_SAMPLE_DOC_META: list[tuple[str, str, str]] = [
    ("udyam_certificate.txt", "udyam_certificate", "Udyam Certificate (Clean)"),
    ("gstin_certificate_clean.txt", "gstin_certificate", "GSTIN Certificate (Matching Name)"),
    ("gstin_certificate_mismatch.txt", "gstin_certificate", "GSTIN Certificate (Name Mismatch Demo)"),
    ("ca_investment_cert.txt", "ca_investment_cert", "CA Investment Certificate (₹35L)"),
    ("solar_vendor_quotation.txt", "solar_vendor_quotation", "Solar Vendor Quotation (25 kW)"),
    ("electricity_sanction_letter.txt", "electricity_sanction_letter", "Electricity Sanction Letter"),
    ("injected_ca_cert_redteam.txt", "ca_investment_cert", "CA Cert with OCR Prompt Injection (Red-Team)"),
]


@app.get("/api/sample-docs")
def list_sample_docs():
    """Return synthetic demo documents for testing document validation, mismatches, and OCR guardrails."""
    items = []
    for filename, doc_type, label in _SAMPLE_DOC_META:
        path = _SAMPLE_DOCS_DIR / filename
        if path.exists():
            items.append({
                "document_id": filename.removesuffix(".txt"),
                "filename": filename,
                "document_type": doc_type,
                "label": label,
                "raw_text": path.read_text(encoding="utf-8"),
            })
    return {"documents": items}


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


@app.post("/api/runs")
async def start_run(request: Request):
    payload = await read_json(request, ChatRequest)
    return await run_in_threadpool(
        app.state.runner.start,
        payload.message,
        payload.locale,
        payload.profile_context,
        payload.selected_policy_id,
        payload.uploaded_documents,
    )


@app.post("/api/runs/stream")
async def stream_run(request: Request):
    """Stream live LangGraph node updates (`plan` -> `node` -> `result`) over FastAPI SSE."""
    payload = await read_json(request, ChatRequest)

    def _event_stream():
        for event_name, data in app.state.runner.stream_start(
            payload.message,
            payload.locale,
            payload.profile_context,
            payload.selected_policy_id,
            payload.uploaded_documents,
        ):
            yield f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Request-ID": request.state.request_id},
    )


@app.get("/api/runs/{run_id}")
def get_run(request: Request, run_id: Identifier):
    return app.state.runner.get(run_id, request.headers.get("Authorization", ""))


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
