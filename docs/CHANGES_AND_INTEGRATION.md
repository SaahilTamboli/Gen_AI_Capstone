# MSME-Incentive Saathi — Changelog & Integration Summary

**Branch:** `main` (`cea64ae`)  
**Last Updated:** 2026-11-29  
**Test Status:** 35/35 `pytest` passed · CI eval gate `pass_rate: 1.0`, `authorization_violations: 0`

---

## 1. Commit Timeline

| Commit | Date | Author / Role | Summary | Scope |
| --- | --- | --- | --- | --- |
| `9de0f17` | 2026-11-21 | **Saahil (Role 3 — Agents & Orchestration)** | Add LangGraph skeleton, SQLite checkpointer, approval gate stub, and MCP stubs | 17 files (+1,279) |
| `4b22e78` | 2026-11-24 | **Tanmay (Role 2 — Knowledge, Memory & Tools)** | 42-scheme hybrid RAG, 4 FastMCP servers, deterministic rule engine, consent-gated memory store | 42 files (+11,569 / -255) |
| `bf9895b` | 2026-11-28 | **Tanmay (Role 2 — Knowledge, Memory & Tools)** | OpenRouter `qwen/qwen3-embedding-8b` with persistent ChromaDB disk cache | 12 files (+537 / -69) |
| `92b2b09` | 2026-11-28 | **Karthik (Role 4 — Control, Security & Deployment)** | HMAC approval gate, tool boundary, FastAPI + Web UI, OTel/Prometheus/Grafana, Docker & CI | 35 files (+1,762 / -37) |
| `f9b4760` | 2026-11-29 | **Saahil (Integration Merge)** | Merge `feature-role-2-tanmay` into `main` (zero conflicts) | 44 files |
| `cea64ae` | 2026-11-29 | **Saahil (Integration Merge)** | Merge `feature-role-4-karthik` into `main` & reconcile 6 overlapping files | 35 files |

---

## 2. Detailed Changes by Role

### Role 3 — Agents & Orchestration (Saahil · `9de0f17`)
- **Typed State & Persistence:** Built `EnterpriseProfile`, visible `ExecutionPlan` (`profile → candidate_schemes → rules → documents → draft`), `ReplanRecord`, and `MSMEState` in `msme_saathi/state.py`, backed by a persistent `SqliteSaver` checkpointer (`msme_saathi/checkpointer.py`) with explicit `JsonPlusSerializer` allowlist.
- **Modular LangGraph State Machine (`msme_saathi/graph.py` & `msme_saathi/agents/`):**
  - `supervisor.py`: Visible execution plan, conditional routing, and 3 replanning branches (`cant_tell_missing_fields`, `zero_eligible_broaden_search`, `approval_gate_edit`).
  - `intake.py`: Enterprise profile parsing and minimal follow-up question via `interrupt()`.
  - `eligibility.py`: Candidate search + deterministic rule-engine calls.
  - `documents.py`: Required document checklists + mismatch checks.
  - `application.py`: Draft creation, `approval_gate` (`interrupt()` before portal submission), isolated write submit node, and clause-cited response synthesizer.
- **Stubs, Demo & Tests:** Initial 4-server MCP stubs (`msme_saathi/tools/mcp_stubs.py`), Akola Marathi CLI crash/resume demo (`scripts/demo.py`), and 5 graph tests (`tests/test_graph.py`).

### Role 2 — Knowledge, Memory & Tools (Tanmay · `4b22e78`, `bf9895b`)
- **Corpus & Ingestion (`msme_saathi/knowledge/`, `data/schemes/`):** Curated 42 Central & Maharashtra MSME schemes (`168` clauses) with `.gov.in` provenance, `collection_date`, `validity_date`, official-domain allowlist, and planted UPI scam/injection blocking.
- **Hybrid Retrieval & Reranking:** BM25 (`rank-bm25`) + persistent ChromaDB dense vectors (`qwen/qwen3-embedding-8b` with SQLite embedding disk cache + offline fallback) + Reciprocal Rank Fusion (`k=60`) + reranker + EN/HI/MR colloquial query rewriting (`Recall@5` improved from `69.44%` to `100.00%` on 36 labelled queries).
- **Deterministic Rule Engine & Extractor (`rule_engine.py`, `rule_extractor.py`, `data/rules/`):** 42 clause-linked JSON rule sets (18 human-reviewed gold-standard schemes), pure-Python INR subsidy calculator, and prose-to-JSON rule extractor.
- **Consent-Gated Memory (`msme_saathi/memory/`, `docs/MEMORY_POLICY.md`):** `EnterpriseMemoryStore` (LangGraph + SQLite) with HMAC pseudonymization, opt-in consent, 90-day TTL expiry, cross-tenant isolation, PII scrubbing, multilingual *"Forget my data"*, and short-term `context_trimmer.py`.
- **4 FastMCP Servers & Client Loader (`msme_saathi/mcp_servers/`, `msme_saathi/tools/mcp_client.py`):** Implemented `msme-policies-kb`, `rule-engine`, `doc-check`, and `mock-portal` (SQLite `portal_db.py` with SHA-256 payload tamper protection + FastAPI `portal_api.py`), supporting both `stdio` and `streamable-http` via `langchain-mcp-adapters`.
- **Tests & Docs:** Added `tests/test_mcp_tools.py`, `tests/test_memory_store.py`, `tests/test_retrieval_and_ingestion.py`, `docs/MCP_TOOLS_SCHEMA.md`, `docs/RETRIEVAL_EVALUATION.md`, and `docs/CONTRIBUTION_LOG.md`.

### Role 4 — Control, Security & Deployment (Karthik · `92b2b09`)
- **Signed Approval Gate (`msme_saathi/approval.py`, `msme_saathi/agents/application.py`):** HMAC-SHA256 review challenges and approval grants binding `draft_id`, exact JSON `payload`, checkpoint `thread_id`, random nonce, and 15-minute expiry (`SAATHI_APPROVAL_KEY`), plus strict Pydantic edit validation and audit logging.
- **Tool Boundary (`msme_saathi/tool_boundary.py`):** Allowlisted synchronous tool dispatch wrapper (`protect`), argument signature checking, per-run tool-call budget (`remaining=40`), response size cap (`128 KB`), read-only adapter injection, and telemetry recording.
- **Session Runtime, FastAPI & Web UI (`msme_saathi/runtime.py`, `msme_saathi/api.py`, `msme_saathi/web/`):**
  - Routes: `POST /api/runs`, `GET /api/runs/{run_id}`, `POST /api/runs/{run_id}/resume`, `DELETE /api/runs/{run_id}`, `/health/live`, `/health/ready`, `/metrics`.
  - Hashed Bearer owner tokens in SQLite (`401`/`404`/`409`/`422`), per-process checkpoint lock, full run/checkpoint/submission deletion, and interactive browser UI (`index.html`, `app.js`, `style.css`).
- **Observability, Docker & CI:** Prometheus + OpenTelemetry tracing (`msme_saathi/telemetry.py`), `Dockerfile`, `docker-compose.yml`, `deployment/` (Prometheus scrape/alert rules + Grafana dashboard JSON), GitHub Actions workflow (`.github/workflows/role4.yml`), CI evaluation script (`scripts/evaluate.py`, `evaluation/demo-cases.json`), `docs/threat-model.md`, and `docs/integration-contracts.md`.
- **Tests:** Added `tests/test_api.py`, `tests/test_approval.py`, `tests/test_runtime.py`, and updated `tests/test_graph.py` & `scripts/demo.py` for review challenge approval.

---

## 3. Merge Integration & Conflict Resolutions (`f9b4760` + `cea64ae`)

When merging Role 4 on top of Role 2 + Role 3, **6 overlapping files** were reconciled without dropping any capability from either branch:

1. **`msme_saathi/tools/mcp_stubs.py`** — Preserved Tanmay's live Hybrid RAG, 42-scheme Rule Engine, Doc Checker, and `MockPortalDB` / FastMCP transport bindings while integrating Karthik's HMAC-signed approval grant verification, audit logging, idempotency, and thread-scoped SQLite `demo_submissions` table for `DemoRunner`/FastAPI runs.
2. **`msme_saathi/tools/__init__.py` & `msme_saathi/tool_boundary.py`** — Added `get_policy_rules` to `tool_boundary._policies`, wrapped only the 10 registered MCP tool functions with `protect(...)`, and kept Tanmay's `mcp_client` helper functions exported cleanly.
3. **`.env.example`** — Combined OpenRouter/Chroma settings (Role 2) with `API_PORT`, `SAATHI_APPROVAL_KEY`, and `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` (Role 4).
4. **`pyproject.toml`** — Deduplicated overlapping packages (`fastapi`, `uvicorn`, `httpx`) and unified all dependencies across Roles 2, 3, and 4 (`version = "0.3.0"`).
5. **`README.md`** — Unified codebase tree, team integration summary, Docker/FastAPI launch instructions, and test/benchmark commands.

---

## 4. Verification Snapshot

| Check | Command | Result |
| --- | --- | --- |
| **Graph, Approval, Memory & Retrieval Tests** | `python -m pytest -v tests/test_graph.py tests/test_approval.py tests/test_memory_store.py tests/test_retrieval_and_ingestion.py` | **19/19 passed** |
| **API, Runtime & FastMCP Tests** | `python -m pytest -v tests/test_api.py tests/test_runtime.py tests/test_mcp_tools.py` | **16/16 passed** (incl. live `stdio` FastMCP roundtrip) |
| **Role 4 CI Evaluation Gate** | `python -X utf8 scripts/evaluate.py --cases evaluation/demo-cases.json --output <tmp>` | `{"pass_rate": 1.0, "authorization_violations": 0}` |
| **End-to-End Akola Marathi CLI Demo** | `python -X utf8 scripts/demo.py` | Passed across 3 simulated SQLite restarts |

---

## 5. End-to-End Capstone Completion (`2026-11-29`)

All remaining Roles 1–4 deliverables from the Capstone Guide have been implemented and verified on `main`:

- **ChromaDB -> Qdrant Security Swap (`pyproject.toml`, `hybrid_retriever.py`, `config.py`):** Replaced `chromadb 1.5.9` (blocked in CI by `pip_audit` on `PYSEC-2026-311`, `3813`–`3815`) with embedded `qdrant-client>=1.12.0` (`data/qdrant/`) with `atexit` client cleanup and `100.00%` Recall@5 parity.
- **Versioned Config, 6-Slot Prompts & OpenRouter Client (`config.py`, `prompts.py`, `llm.py`):** Pinned `CONFIG_VERSION = "1.0.0"`, `PROMPT_VERSION = "1.0.0"`, allowlisted OpenRouter model roles, explicit sampling budgets, and `11` 6-slot `PromptSpec` definitions with token/cost telemetry.
- **Layered Guardrails (`guardrails.py`) & Memory Wiring (`supervisor.py`, `application.py`):** Added PII regex masking, prompt injection blocking, fraud refusal, cross-tenant memory protection, OCR untrusted-text sanitization, automatic clause-citation checks, optional Llama Guard 4 screening, opt-in consent saving, and EN/HI/MR *"Forget my enterprise data"* deletion.
- **Signature Challenges A & B:**
  - **Challenge A (`improvement/reflexion.py`, `data/playbook/reviewed_lessons.json`):** 10-dev / 8-held-out Reflexion rule-extractor improvement loop with `4` approved lessons and `2` explicitly rejected lessons (`0.8160 -> 1.0000` held-out F1; rejected lesson drops F1 `-0.0227`).
  - **Challenge B (`agents/question_planner.py`, `eligibility.py`):** Expected information-gain question selection (`-55.3%` fewer questions vs fixed questionnaire, `4/4` EN/HI/MR triads identical) paired with deterministic `rule-engine` enforcement (`1` vs `21` boundary errors).
- **Evaluation Harness & Experiments E1–E4 (`baselines.py`, `eval/`, `configs/experiments/`, `scripts/run_experiments.py`):** Built `64` golden personas (`20` dev / `44` held-out), `32` red-team attacks, `24` judge calibration labels (`Cohen's kappa = 1.0`), and `C0`/`C1`/`C2` runners; results captured in `data/eval/experiments_summary.json`, `docs/EVALUATION_REPORT.md`, and `docs/EXPERIMENT_LOG.md`.
- **Production Serving, 4-Server Compose & Observability:** Added `POST /api/runs/stream` SSE endpoint (`api.py`), `DemoRunner.forget` (`runtime.py`), domain Prometheus metrics & alerts (`telemetry.py`, `deployment/alerts.yml`, `deployment/grafana/saathi.json`), 4-FastMCP-server `docker-compose.yml`, and `scripts/demo_all.py`.
