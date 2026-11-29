# PROJECT_CONTEXT.md — Scheme Saathi / MSME-Incentive Saathi

> Codex handoff | Updated 2026-11-21 | Status: planning baseline, not a claim of implemented code
>
> **Important:** This document synthesizes the proposal and planning chats. The local repository was **not inspected** while preparing this file. Verify paths, branch, dependencies, and existing implementation before changing code. Do not interpret suggested module names as existing files.

## 1. Project goal

Build **MSME-Incentive Saathi**, an agentic GenAI assistant for Indian micro/small enterprises and District Industries Centre (DIC) officers/consultants to discover relevant government schemes/incentives, understand eligibility with **cited policy clauses**, check required documents, and prepare application guidance/drafts. Proposed language support: **English, Hindi, Marathi**. The system must distinguish **eligible / not eligible / can't tell**, explain missing information, and never silently perform consequential writes.

This is a four-week academic capstone emphasizing **verifiable deterministic eligibility rules, evidence-backed agent responses, human control, security, observability, and reproducible evaluation**. A mock portal is preferred over real government submissions for the demo.

## 2. Project-wide four-week roadmap

| Week | Team milestone | Key intended outputs |
|---|---|---|
| 1 | **Ingestion & Rule Engine** | Curate ~40–50 policy PDFs; normalize policy clauses into JSON rules; hand-code ~15 gold rules; Reflexion-assisted extraction; deterministic Python rule engine and boundary tests. Proposal targets: 100% synthetic boundary-case pass and >=85% extraction F1 (confirm evaluation definition). |
| 2 | **MCP Tools & Multi-Agent Graph** | Expose policy KB, rule engine, document checker, and mock portal via MCP-style tools; LangGraph supervisor and specialist agents with typed state/checkpoints. |
| 3 | **Guardrails, Gate & UI** | Enforced tool authorization, human approve/edit/reject before writes, input/output defenses, FastAPI/UI, deployment, tracing and monitoring. |
| 4 | **Golden Set & Experiments** | Independent held-out evaluation, adversarial cases, ablations/experiments, CI evaluation gate, metrics, final demo and documentation. |

**Evaluation size needs reconciliation:** planning discussed ~20 development and >=40 held-out cases; proposal references 60+ total cases. Confirm exact split and ownership before freezing CI thresholds.

## 3. Target architecture and trust boundaries

```text
Browser / Chat UI
    |
FastAPI API boundary
    |-- request schema + input validation
    |-- request/correlation ID, privacy-aware structured logs
    v
Input guardrails (untrusted user and retrieved content)
    v
LangGraph Supervisor / Planner (typed state; SQLite checkpoint proposed)
    |-- Intake agent
    |-- Eligibility agent --> deterministic rule engine
    |-- Document-check agent
    |-- Application/drafting agent
    |
    +--> MCP-style policy knowledge base / retrieval (cited clauses)
    +--> MCP-style rule engine / document-check / mock portal tools
                   ^
                   | **TRUSTED PRE-TOOL AUTHORIZATION**
                   | permissions, budgets, action classification
                   | human approval for protected writes
                   | approval tied to exact payload + recheck on execute
                   v
             Tool execution
                   |
             Post-tool audit / output validation / redaction
                   v
             Cited user-facing response

Cross-cutting: OpenTelemetry traces, structured logs, Prometheus metrics,
Grafana dashboards/alerts, Docker Compose, GitHub Actions evaluation gate.
```

**Security invariant:** an LLM prompt or a retrieved policy PDF cannot grant tool permissions. Every sensitive tool action is checked by trusted application code at the execution boundary. An approval must bind to the exact action parameters and expire/invalidate if those parameters change. The UI must not imply that draft generation is an actual government submission.

## 4. Team ownership and handoffs

| Role | Primary ownership | Integration contract with Role 4 |
|---|---|---|
| **Role 1 — Policy/data & evaluation lead** | Policy source collection/normalization, provenance, gold rules/cases, independent adversarial and held-out evaluation; product/evaluation decisions. | Supplies data classification, expected rule outcomes, attack fixtures and evaluation thresholds; independently owns held-out cases (not agent tuner). |
| **Role 2 — Knowledge, memory, rule engine & MCP tools** | Retrieval/RAG, policy KB, deterministic eligibility rules, document-check tooling, MCP interfaces and relevant memory/data handling. | Publishes tool names, schemas, side-effect classification, error types, provenance fields, and mock-portal interface for authorization/audit hooks. |
| **Role 3 — Agent orchestration** | LangGraph supervisor, planner, specialist agents, typed state, checkpoints, agent execution/Reflexion integration. | Provides tool dispatch interception point, state IDs, checkpoint persistence, interrupt/resume semantics and approval-state handoff. |
| **Role 4 — Control, Security & Deployment (user)** | Trusted authorization/audit hooks, human approval gate, guardrails, threat model, FastAPI service/UI integration, Docker Compose, CI evaluation gate, tracing, dashboards, alerts and reliability. | Defines shared request/response envelopes, security middleware, approval API and observability conventions; coordinates rather than duplicates Roles 1–3. |

**Independence requirement:** the person tuning agent behavior should not author the held-out evaluation cases; the person implementing defenses should not be the sole author/judge of red-team attacks.

## 5. Role 4 — Week 1: exact planned deliverables

Week 1 is **foundation and contract design**, not the full production implementation of Week 2/3 controls. These are the concrete Week 1 outputs from the latest Role 4 roadmap, expanded with proposal-level hook/approval design obligations.

### W1-D1 — FastAPI skeleton and endpoints
- Runnable FastAPI application with `GET /health/live`, `GET /health/ready`, and `POST /api/chat` (the chat endpoint may be a **clearly labeled stub** until Role 3 integrates the graph).
- Pydantic request/response models, centralized error handling and documented API contract.
- `/health/live` indicates process liveness; `/health/ready` indicates required dependencies are ready (stub readiness must not falsely claim external integrations are healthy).

### W1-D2 — Validation and structured logging
- Validate user input size/type, required fields and malformed JSON at the API boundary; reject invalid requests with predictable 4xx responses.
- Generate/propagate a correlation/request ID through handlers and logs; emit structured JSON logs with event name, request ID, outcome, duration and safe error classification.
- Do **not** log secrets, access tokens, raw PII or full sensitive prompt contents by default.
- Document the trust boundary for policy PDFs/retrieved text and the expected input/output guardrail contracts.

### W1-D3 — Threat model v1
- Write `docs/threat-model.md` covering assets, actors, trust boundaries, abuse cases, mitigations and residual risks.
- Minimum threats: prompt injection through policy documents, forged citations/eligibility claims, unauthorized tool calls, approval bypass/payload tampering, PII leakage, secrets exposure, malicious uploads, excessive token/tool budgets, replay/duplicate writes, and audit tampering.
- Include a preliminary tool classification table: read-only vs protected writes, required permissions and approval policy; confirm with Role 2.

### W1-D4 — Security and approval contracts (design/scaffold)
- Specify **pre-tool** permission/budget/approval checks and **post-tool** audit hooks, with deny-by-default behavior for unknown tools/actions.
- Define exact-payload-bound approval (canonical action + parameters + principal/context + expiry/nonce), invalidation on payload change, and approve/edit/reject flow. Implementation of LangGraph interrupt/resume is targeted for **Week 2**.
- Define validation, provenance/citation checks, injection-defense and privacy-redaction interfaces. Do not claim these are complete until implemented/tested.

### W1-D5 — Reproducible local container setup
- `Dockerfile`, `docker-compose.yml` (or documented repo-equivalent path), `.env.example` with placeholders, and README commands to build/run/test.
- No real secrets committed. Prefer non-root container, pinned dependencies and basic healthcheck.
- Make the FastAPI service reachable locally and demonstrate the three endpoints.

### W1-D6 — Unit tests and integration agreement
- Automated tests for health endpoints, valid/invalid chat payloads, consistent errors, request IDs and redaction-safe logging.
- A short integration contract document or README section listing ownership, schema assumptions and pending interfaces with Roles 1–3.

### Week 1 acceptance criteria (Role 4)

- [ ] Fresh checkout can start the API via documented local/Docker commands without hardcoded credentials.
- [ ] `/health/live` returns success when process is live; `/health/ready` reflects real readiness or explicitly states stubbed dependencies.
- [ ] `/api/chat` validates a documented payload; valid requests get a schema-conformant response or explicit `not_implemented` stub; invalid requests return deterministic 4xx errors.
- [ ] Each request has a traceable request/correlation ID in response and structured logs.
- [ ] Sensitive values are not emitted in normal application logs; negative tests cover this.
- [ ] Threat model v1 includes at least the threats listed above, mitigations, owner and status.
- [ ] Pre-/post-tool hook interfaces, action classification and approval payload contract are documented and reviewed with Roles 2 and 3 (not necessarily live yet).
- [ ] CI or local automated test command runs Week 1 tests successfully.
- [ ] No claims of full MCP, LangGraph, guardrail or approval integration before their respective owners deliver interfaces.

**Separate project-wide Week 1 acceptance:** the policy/rule-engine team targets 100% synthetic boundary tests and >=85% extractor F1. These are **not** Role 4 API acceptance tests; Role 4 should facilitate CI wiring later.

## 6. Integration points to agree before coding

1. **Role 3 → Role 4 (agent dispatch):** tool invocation envelope (`tool_name`, `arguments`, `actor/session`, `request_id`, `graph_run_id`, risk class); callback/interceptor location; whether execution is sync/async; checkpoint persistence and resume strategy.
2. **Role 2 → Role 4 (tools):** canonical tool IDs and JSON schemas, read/write classification, idempotency keys for writes, timeout/retry behavior, provenance metadata and mock-portal side effects.
3. **Role 1 → Role 4 (policy/evaluation):** policy source IDs and citation schema; PII taxonomy; synthetic boundary fixtures; held-out red-team cases and immutable evaluation split.
4. **UI → Role 4 (approval):** display exact pending action, rationale and affected data; approve/edit/reject; authenticated decision maker; state transition and stale/expired approval handling.
5. **Telemetry → everyone:** shared request ID, graph run ID, tool-call ID, policy document ID (non-sensitive), status/error codes and latency fields; do not use PII as metric labels.
6. **CI → evaluation:** machine-readable test/eval result schema, fail-closed release criteria for confirmed unauthorized writes, configurable thresholds for other quality metrics.

### Proposed minimal API contract (requires team confirmation)

```json
{
  "request_id": "optional-client-correlation-id",
  "message": "Which MSME incentives might apply?",
  "locale": "en",
  "session_id": "optional-session-id"
}
```

```json
{
  "request_id": "server-correlation-id",
  "status": "stub|completed|needs_approval|error",
  "answer": "...",
  "citations": [],
  "missing_information": []
}
```

These are **proposals**, not agreed schemas. Avoid baking them into cross-team dependencies until reviewed.

## 7. Weeks 2–4 Role 4 continuation

**Week 2 — enforcement:** implement trusted pre-tool authorization, post-tool audit, LangGraph `interrupt()`/resume approval flow, payload-bound approval and invalidation, input/output validation, PII redaction, and unauthorized-action tests.

**Week 3 — SRE/DevSecOps:** instrument FastAPI→LangGraph→MCP spans with OpenTelemetry; expose Prometheus metrics (`agent_requests_total`, request duration, tool calls/denials, approval outcomes, token usage, guardrail violations); create Grafana dashboards/alerts; integrate Compose stack and GitHub Actions lint/tests/scans/golden-set gate.

**Week 4 — evidence and reliability:** integrate independently authored held-out cases and adversarial tests; report task accuracy, policy violations, false blocks, injection success, latency and cost; demonstrate CI blocking a regression; add runbooks and final demo. Protect personal data and implement/test a 'Forget my data' path as required by the proposal, once data retention semantics are agreed.

## 8. Open decisions / risks — do not silently assume

| Decision | Status / question | Suggested owner |
|---|---|---|
| Repository layout and existing code | **UNVERIFIED**; inspect before adding modules. Prior chat mentioned `feature-role-4-karthik` and a local clone, but this handoff did not access it. | Role 4 / Codex |
| API `/api/chat` schema and auth | **OPEN**: fields, session identity, response shape, authenticated roles, error format. | Roles 3+4 |
| Tool schemas and protected operations | **OPEN**: which mock portal actions require approval, budget limits, exact MCP interface. | Roles 2+4 |
| Approval persistence | **OPEN**: SQLite vs other backing store, expiry, replay protection, multi-user ownership, edit semantics. | Roles 3+4 |
| Source corpus and jurisdictions | **OPEN**: exact 40–50 PDFs, scheme coverage, policy versioning, update cadence, source rights. | Role 1 |
| Rule extraction metrics | **OPEN**: precise >=85% F1 definition and data split; 15 gold rules vs broader extraction set. | Roles 1+2 |
| Evaluation split | **OPEN**: reconcile 60+ total with ~20 dev + >=40 held-out; freeze before agent tuning. | Role 1 |
| Multilingual scope | **OPEN**: whether English/Hindi/Marathi all required in MVP and evaluation. | Role 1 / team |
| Security policy | **OPEN**: user roles, authorization matrix, PII categories, retention and 'Forget my data' semantics. | Roles 1+4 |
| Deployment target | **OPEN**: local Compose demo vs cloud/Kubernetes; Kubernetes is optional stretch, not Week 1 blocker. | Role 4 / team |
| Observability backend | **OPEN**: OTel collector/exporter selection, Prometheus/Grafana topology and cost limits. | Role 4 |
| Evaluation thresholds | **OPEN**: permitted latency/cost/error rates, false-block targets and release-gate settings. Confirmed unauthorized protected writes should block release. | Roles 1+4 |
| Real government submission | **NOT IN MVP ASSUMPTION**: use mock portal unless explicitly authorized and scoped. | Team |

## 9. Codex execution instructions

1. Inspect the current repository, active branch and existing files **before** editing. Preserve team work and do not overwrite other roles' modules.
2. Compare existing implementation against **W1-D1 through W1-D6**; implement only missing Week 1 Role 4 scope unless explicitly asked to expand.
3. Prefer small, testable PR-sized commits; keep API contracts and guardrails isolated from agent-specific internals.
4. Add tests alongside changes, run available lint/tests/build and report actual results; never claim tests passed without execution.
5. When an integration interface is undecided, provide a typed stub/adapter and document the assumption instead of inventing another team's implementation.
6. Keep secrets out of Git, avoid logging PII, and fail closed on authorization ambiguity.
7. At completion, summarize changed files, commands run, acceptance criteria met/unmet, and decisions requiring team confirmation.

## 10. Suggested Week 1 file targets (adapt to repo)

```text
app/main.py
app/api/schemas.py
app/security/input_guard.py         # basic validation interface
app/security/contracts.py           # future auth/approval hook contracts
app/observability/logging.py
tests/test_health.py
tests/test_chat_validation.py
tests/test_logging.py
deployment/Dockerfile
deployment/docker-compose.yml
docs/threat-model.md
docs/integration-contracts.md
.env.example
README.md
```

**Definition of done:** Week 1 provides a runnable, tested, privacy-conscious FastAPI foundation plus a reviewed security/approval contract and threat model. Full agent/tool enforcement, approval UI, dashboards and CI evaluation gates remain Week 2–4 work.
