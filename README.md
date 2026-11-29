# MSME-Incentive Saathi — Industrial Capital Grant & Subsidy Navigator

Multi-agent welfare & MSME industrial incentive navigator in **English, Hindi, and Marathi**, built on the Capstone Reference Architecture (LangGraph orchestration, Hybrid BM25 + ChromaDB RRF retrieval, deterministic Python rule engine, 4 FastMCP servers, consent-gated long-term memory, HMAC-signed human-in-the-loop approval gate, FastAPI + Web UI, and Prometheus/Grafana observability).

---

## Codebase Structure

```text
msme_saathi/
├── config.py                 # [Role 2 — Tanmay] `.env` loader & OpenRouter defaults (`qwen/qwen3-embedding-8b`, `openai/gpt-4.1-mini`)
├── state.py                  # [Role 3] Typed EnterpriseProfile, ExecutionPlan, and MSMEState
├── checkpointer.py           # [Role 3] SQLite checkpointer (`SqliteSaver`) for crash/resume
├── graph.py                  # [Role 3] StateGraph wiring, conditional routing, and Mermaid export
├── approval.py               # [Role 4 — Karthik] HMAC-signed approval challenges/grants & audit logging
├── tool_boundary.py          # [Role 4 — Karthik] Allowlisted tool dispatch, budget checks & telemetry
├── runtime.py                # [Role 4 — Karthik] Session-owned SQLite runner, resume & delete lifecycle
├── api.py                    # [Role 4 — Karthik] FastAPI service (`/api/runs`, `/health/*`, `/metrics`)
├── telemetry.py              # [Role 4 — Karthik] Prometheus metrics & OpenTelemetry tracing
├── web/                      # [Role 4 — Karthik] Interactive browser UI (`index.html`, `app.js`, `style.css`)
├── knowledge/                # [Role 2 — Tanmay] Ingestion, Hybrid Retrieval, Rule Engine & Doc Check
│   ├── models.py             # Typed clause chunks, rule conditions, subsidy formulas
│   ├── ingestion.py          # 42-scheme provenance check, official-domain allowlist & scam flagging
│   ├── query_rewriter.py     # EN/HI/MR colloquial query rewriting + Devanagari digit normalizer
│   ├── hybrid_retriever.py   # BM25 + Persistent ChromaDB (`qwen/qwen3-embedding-8b` + disk cache) + RRF + Reranker
│   ├── rule_engine.py        # Deterministic Python evaluator over 42 clause-linked JSON rules
│   ├── rule_extractor.py     # Prose-to-JSON rule extractor + 18 gold-standard accuracy benchmark
│   └── doc_checker.py        # Structured field extraction + cross-document mismatch verifier
├── memory/                   # [Role 2 — Tanmay] Short-term trimming & Long-term Memory Store
│   ├── store.py              # Consent-gated, HMAC-pseudonymous LangGraph + SQLite memory with TTL & Forget-Me
│   └── context_trimmer.py    # Short-term window trimmer & PII-scrubbed turn summarizer
├── mcp_servers/              # [Role 2 — Tanmay] 4 FastMCP Servers (`stdio` + Docker `streamable-http`)
│   ├── schemas.py            # Typed tool schemas + READ/WRITE per-agent permission matrix
│   ├── policies_kb_server.py # Server 1: `msme-policies-kb` [READ]
│   ├── rule_engine_server.py # Server 2: `rule-engine`      [READ]
│   ├── doc_check_server.py   # Server 3: `doc-check`        [READ]
│   ├── portal_db.py          # SQLite DB with SHA-256 payload hashing & tamper invalidation
│   ├── portal_api.py         # Standalone FastAPI REST app for `mock-portal`
│   └── mock_portal_server.py # Server 4: `mock-portal`      [draft/status=READ, submit=WRITE]
├── tools/
│   ├── mcp_client.py         # `langchain-mcp-adapters` MultiServerMCPClient + agent permission gate
│   └── mcp_stubs.py          # Unified bindings wired to the 4 FastMCP engines + Role 4 approval verification
└── agents/                   # [Role 3] Supervisor + Specialist LangGraph nodes
    ├── supervisor.py         # Visible plan + conditional routing + replanning branches
    ├── intake.py             # EnterpriseProfile intake + targeted follow-up question
    ├── eligibility.py        # Policy search + deterministic rule-engine calls
    ├── documents.py          # Document checklist + mismatch check
    └── application.py        # Draft -> HMAC Approval Gate `interrupt()` -> Submit -> Final reply
deployment/                   # [Role 4 — Karthik] Prometheus config, alert rules & Grafana dashboard
data/
├── schemes/                  # 42 official schemes (168 clauses) + planted scam page for security audit
├── rules/                    # 42 clause-linked JSON rule sets (18 human-reviewed gold-standard)
└── eval/                     # 36 labelled EN/HI/MR queries + Recall@5 & Memory-On/Off results
docs/
├── MEMORY_POLICY.md          # One-page Memory Policy + field justifications + Memory-On/Off table
├── MCP_TOOLS_SCHEMA.md       # Complete 10-tool schema catalog & READ/WRITE agent access matrix
├── RETRIEVAL_EVALUATION.md   # Hybrid retrieval design & Recall@5 before/after report (69.4% -> 100%)
├── integration-contracts.md  # Role 4 HTTP/run/approval integration contracts
├── threat-model.md           # One-page security threat model
└── CONTRIBUTION_LOG.md       # Team role ownership & milestone log
```

---

## Team Integration Points

- **Team Member 2 — Tanmay (Knowledge, Memory & Tools):** 42-scheme ingestion (`168` clauses), hybrid BM25 + persistent ChromaDB (`qwen/qwen3-embedding-8b` + disk cache) + RRF + reranker + EN/HI/MR query rewriting, deterministic JSON `rule-engine`, `doc-check`, SQLite + FastAPI `mock-portal`, 4 FastMCP servers (`stdio` & `streamable-http`), `langchain-mcp-adapters` loader, and consent-gated `EnterpriseMemoryStore`.
- **Team Member 3 (Agents & Orchestration):** LangGraph supervisor/planner & specialist agents consuming live tools via `msme_saathi/tools/`, plus `rule_extractor.py` for Signature Challenge A's Reflexion loop.
- **Team Member 4 — Karthik (Control, Security & Deployment):** FastAPI runner + Web UI (`/api/runs`), HMAC-signed exact-payload approval gate (`approval.py`), allowlisted tool dispatch & budget boundary (`tool_boundary.py`), Prometheus/Grafana/OTel telemetry, Docker Compose stack, and GitHub Actions CI.
- **Team Member 1 (Product & Evaluation):** Golden synthetic personas, evaluation harness, and red-team suite against all 42 schemes and live API/graph endpoints.

---

## Quickstart: Run API, Docker, Tests & Benchmarks

### Local API & Web UI

```bash
cp .env.example .env          # Add OPENROUTER_API_KEY & optional SAATHI_APPROVAL_KEY (>=32 bytes)
python -m pip install -e ".[dev]"
python -m uvicorn msme_saathi.api:app --no-access-log
```

Or with Docker Compose (starts API, Prometheus & Grafana):

```bash
docker compose up --build
```

Open `http://127.0.0.1:8000/` for the interactive Web UI and `http://127.0.0.1:8000/docs` for OpenAPI docs.

### Test Suite, Benchmarks & CLI Demo

```bash
python -m pytest -v
python scripts/eval_retrieval.py
python scripts/compare_memory.py
python -X utf8 scripts/demo.py
```
