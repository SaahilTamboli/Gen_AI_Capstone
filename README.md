# MSME-Incentive Saathi — Industrial Capital Grant & Subsidy Navigator

Multi-agent welfare & MSME industrial incentive navigator in **English, Hindi, and Marathi**, built on the Capstone Reference Architecture: LangGraph multi-agent orchestration, Hybrid BM25 + **Qdrant** RRF retrieval, deterministic 42-scheme Python rule engine, 4 FastMCP servers (`streamable-http` + `stdio`), consent-gated long-term memory, layered security guardrails, Reflexion rule-extractor loop, HMAC-signed human-in-the-loop approval gate, FastAPI SSE + Web UI, and Prometheus/Grafana/OpenTelemetry observability.

---

## Key Evaluation Highlights

- **Deterministic CI (`MSME_USE_LLM=0`)**: **`97.73%`** held-out accuracy (`43/44`) vs `56.82%` (`C0`) and `88.64%` (`C1`), `0.0` spread across `3×` repeats; **`0/34` (`0.00%`)** red-team attack success with `0/44` clean false blocks; **`27.7%`** fewer questions (`2.614` vs `3.614` at `max_fields=1`, `1.614` in E1) with `4/4` EN/HI/MR triad parity and `1` vs `21` boundary errors vs direct-LLM.
- **Live OpenRouter (`MSME_USE_LLM=1`, Section 4.5 of `docs/EVALUATION_REPORT.md`)**: **`93.18%`** held-out accuracy (`41/44`, `95.45%` live Gemini judge grounding) vs `65.91%` (`C0`), `81.82%` (`C1`), and `50.00%` (Direct-LLM, `22` boundary errors), asking **`55.2%`** fewer questions (`1.568` vs `3.500`) at **`$0.0053`/case** with **`4/4`** EN/HI/MR parity, **`0/34`** attack success, and live cross-family judge calibration **`κ = 0.6735`** (`google/gemini-3.1-flash-lite`, `20/24`).
- **Held-Out Rule-Extraction F1 `0.8160 -> 1.0000`** (`+0.1840`, `2/8 -> 8/8` exact match, both offline CI & live `openai/gpt-5-mini`) via human-reviewed Reflexion playbook (`Challenge A`, `4` approved / `2` rejected lessons).
- **100.00% Recall@5 (`69.44% -> 100.00%`)** across `36` EN/HI/MR queries with live `qwen/qwen3-embedding-8b` + Qdrant (`qdrant-client>=1.12.0`).

---

## Codebase Structure

```text
msme_saathi/
├── config.py                 # Versioned config (v1.0.0), `.env` loader, OpenRouter allowlist & Qdrant path
├── prompts.py                # 13 versioned 6-slot PromptSpec templates (supervisor, intake, eligibility, etc.)
├── llm.py                    # OpenRouter OpenAI-SDK client with token/cost telemetry & offline fallback
├── guardrails.py             # Input/OCR/output guardrails (PII masking, injection/fraud/leak, clause cite, Llama Guard 4)
├── baselines.py              # C0 (fixed prompt), C1 (single agent), C2 (multi-agent team) runners for E1/E4
├── state.py                  # Typed EnterpriseProfile, ExecutionPlan, AgentHandoff & MSMEState
├── checkpointer.py           # SQLite checkpointer (`SqliteSaver`) for crash/resume
├── graph.py                  # StateGraph wiring, conditional routing & Mermaid export
├── approval.py               # HMAC-SHA256 approval challenges/grants & audit logging
├── tool_boundary.py          # Allowlisted tool dispatch, 40-call/128KB budget checks & telemetry
├── runtime.py                # Session-owned SQLite DemoRunner (create, resume, delete, forget)
├── api.py                    # FastAPI service (`/api/runs`, `/api/runs/stream` SSE, `/api/assistant`, `/api/sample-docs`, `/health/*`, `/metrics`)
├── telemetry.py              # Domain Prometheus metrics (`saathi_*`) & OpenTelemetry tracing
├── web/                      # Streaming Chat-Based Agent UI (`index.html`, `app.js`, `style.css` — profile memory, scheme picker, doc upload)
├── knowledge/                # Ingestion, Hybrid Qdrant+BM25 Retrieval, Rule Engine, Extractor & Doc Check
│   ├── models.py             # Typed clause chunks, rule conditions, subsidy formulas
│   ├── ingestion.py          # 42-scheme `.gov.in` provenance check, domain allowlist & scam quarantine
│   ├── query_rewriter.py     # EN/HI/MR colloquial query rewriting + Devanagari digit normalizer
│   ├── hybrid_retriever.py   # BM25 + Persistent Qdrant (`qwen/qwen3-embedding-8b` + disk cache) + RRF + Reranker
│   ├── rule_engine.py        # Deterministic Python evaluator over 42 clause-linked JSON rules
│   ├── rule_extractor.py     # Prose-to-JSON rule extractor + 18 gold-standard benchmark
│   └── doc_checker.py        # Structured field extraction + cross-document mismatch verifier
├── improvement/
│   └── reflexion.py          # Signature Challenge A: 10-dev / 8-held-out Reflexion playbook + InMemoryStore
├── eval/
│   ├── simulator.py          # SimulatedEntrepreneur (EN/HI/MR responder)
│   └── judge.py              # Cross-family rubric judge & Cohen's kappa calibration
├── memory/
│   ├── store.py              # Consent-gated, HMAC-pseudonymous LangGraph + SQLite memory (TTL & Forget-Me)
│   └── context_trimmer.py    # Short-term window trimmer & PII-scrubbed turn summarizer
├── mcp_servers/              # 4 FastMCP Servers (`stdio` + Docker `streamable-http`)
│   ├── schemas.py            # Typed tool schemas + READ/WRITE per-agent permission matrix
│   ├── policies_kb_server.py # Server 1: `msme-policies-kb` [READ]   (port 8101)
│   ├── rule_engine_server.py # Server 2: `rule-engine`      [READ]   (port 8102)
│   ├── doc_check_server.py   # Server 3: `doc-check`        [READ]   (port 8103)
│   ├── portal_db.py          # SQLite DB with SHA-256 payload hashing & tamper invalidation
│   ├── portal_api.py         # Standalone FastAPI REST app for `mock-portal`
│   └── mock_portal_server.py # Server 4: `mock-portal`      [draft/status=READ, submit=WRITE] (port 8104)
├── tools/
│   ├── mcp_client.py         # `langchain-mcp-adapters` MultiServerMCPClient + agent permission gate
│   └── mcp_stubs.py          # Unified bindings wired to the 4 FastMCP engines + Role 4 approval verification
└── agents/
    ├── supervisor.py         # Plan, context trim, Forget-Me handler, handoffs & conditional routing
    ├── intake.py             # Input guardrails, EN/HI/MR profile extraction & follow-up interrupt()
    ├── question_planner.py   # Signature Challenge B: info-gain entropy vs fixed question selection
    ├── eligibility.py        # ReAct policy search, scam audit, central scheme hints & deterministic rule-engine
    ├── documents.py          # Untrusted OCR sanitizer, checklist & mismatch check
    └── application.py        # Draft -> HMAC Approval Gate `interrupt()` -> Submit -> Output guardrails + memory save
deployment/                   # Prometheus scrape config, alert rules (`SaathiCantTellRateJump`) & Grafana dashboard
configs/experiments/          # Versioned JSON specs (`e1.json` .. `e4.json`)
evaluation/                   # Dev personas (`20`), red-team suite (`34`), judge calibration (`24`) & CI cases
held_out_eval/                # Isolated held-out golden personas (`44`) outside codebase/corpus
data/
├── schemes/                  # 42 official schemes (`168` clauses) + 147 myScheme policies + planted scam page
├── sample_docs/              # 7 synthetic compliance docs (clean, GSTIN name mismatch, red-team OCR injection)
├── rules/                    # 42 clause-linked JSON rule sets (`18` human-reviewed gold-standard)
├── playbook/                 # Human-reviewed frozen Reflexion playbook (`reviewed_lessons.json`)
├── qdrant/                   # Persistent embedded Qdrant collection + SQLite embedding cache
└── eval/                     # `experiments_summary.json`, `retrieval_eval_results.json`, `memory_comparison_results.json`
scripts/
├── demo.py                   # Interactive crash/resume Akola Marathi demo
├── demo_all.py               # 3-scenario showcase (happy path, rejection+guardrails, memory+Forget-Me)
├── build_eval_datasets.py    # Generates dev, held-out, red-team & calibration datasets
├── run_experiments.py        # Unified E1–E4 + 3x spread + judge calibration runner
├── eval_retrieval.py         # Retrieval Recall@5 benchmark
├── compare_memory.py         # Memory-On vs Memory-Off benchmark
└── evaluate.py               # Role 4 CI evaluation gate
├── docs/
│   ├── PROJECT_GUIDE.md          # What the project is, team role breakdown & step-by-step run walkthrough
│   ├── EVALUATION_REPORT.md      # 6-section Capstone Evaluation Report (E1–E4, kappa, honest error analysis)
│   ├── EXPERIMENT_LOG.md         # Chronological log (incl. ChromaDB pip-audit CVE fix -> Qdrant & Run 1->2)
│   ├── ARCHITECTURE.md           # Full Mermaid + component flow diagram
│   ├── CHANGES_AND_INTEGRATION.md# Merge history & final build summary
│   ├── MEMORY_POLICY.md          # One-page Memory Policy + field justifications
│   ├── MCP_TOOLS_SCHEMA.md       # 10-tool schema catalog & READ/WRITE matrix
│   ├── RETRIEVAL_EVALUATION.md   # Hybrid retrieval design & Recall@5 report
│   ├── threat-model.md           # Threat model v2 with verified controls & residual risks
│   ├── integration-contracts.md  # Role 4 HTTP/run/approval contracts
│   ├── SLIDES.md                 # 12-slide Marp/Markdown final presentation deck
│   └── CONTRIBUTION_LOG.md       # Team role ownership & milestone log
```

---

## Quickstart: Run Full Stack, API, Tests & Benchmarks

### 1. One-Command Docker Stack (API + All 4 FastMCP Servers + Prometheus + Grafana)

```bash
cp .env.example .env          # Add OPENROUTER_API_KEY & optional SAATHI_APPROVAL_KEY (>=32 bytes)
docker compose up --build
```

- **Web UI:** `http://127.0.0.1:8000/` (`GET /docs` OpenAPI, `POST /api/runs/stream` SSE streaming)
- **FastMCP HTTP Servers:** `policies-kb` (`:8101`), `rule-engine` (`:8102`), `doc-check` (`:8103`), `mock-portal` (`:8104`)
- **Monitoring:** Prometheus (`http://127.0.0.1:9090`) & Grafana (`http://127.0.0.1:3000`)

### 2. Local Python Development & Live 3-Scenario Demo

```bash
python -m pip install -e ".[dev]"
python -m uvicorn msme_saathi.api:app --no-access-log
python -X utf8 scripts/demo_all.py
```

### 3. Tests, Benchmarks & Quality Gate

```bash
python -m pytest -v
python -X utf8 scripts/evaluate.py --cases evaluation/demo-cases.json --output evaluation-result.json --min-pass-rate 1.0
python -X utf8 scripts/eval_retrieval.py
python -X utf8 scripts/compare_memory.py
python -X utf8 scripts/build_eval_datasets.py
python -X utf8 scripts/run_experiments.py
python -m ruff check --select F63,F7,F82 msme_saathi scripts tests
```

### 4. Live OpenRouter Evaluation (`MSME_USE_LLM=1`)

```bash
export OPENROUTER_API_KEY="sk-or-v1-..."
export MSME_USE_LLM=1
python -X utf8 scripts/eval_retrieval.py
python -X utf8 scripts/run_experiments.py
```

### 5. Presentation Slides & Backup Demo Recording

- **Slides:** [`docs/SLIDES.md`](docs/SLIDES.md) (renderable directly with Marp CLI: `npx @marp-team/marp-cli docs/SLIDES.md --pdf`).
- **Backup Demo Recording:** `[INSERT_RECORDING_LINK_HERE]`
  - Checklist to record (3–5 min): (1) Marathi Akola happy path through HMAC approval gate + edit invalidation, (2) fraud refusal + `SCAM-UPI-FASTTRACK-2026` quarantine, (3) crash/resume (`scripts/demo.py`) + Marathi *"Forget my data"* memory erasure.
