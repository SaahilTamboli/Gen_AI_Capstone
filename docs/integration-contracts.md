# Role 4 integration contracts

The HTTP foundation accepts a JSON message of 1 to 4,000 characters after trimming, an optional request and session ID, and a locale of en, hi or mr. The request header X-Request-ID takes precedence over the body ID. IDs are opaque and must contain no personal data. Liveness and stub readiness are separate. Chat returns a stub response with empty citations and missing-information lists.

| Tool category | Proposed permission | Approval |
| --- | --- | --- |
| Policy search, clause lookup, checklist, eligibility and document comparison | Read access to the relevant session | No |
| Mock draft preview | Session access | No while it generates a preview without persisting a record |
| Mock status lookup | Access to the underlying draft | No |
| Mock submission | Authorized reviewer for the session | Exact draft approval required |
| Unknown tool | Denied | None |

The local dispatcher resolves registered tool IDs, checks the expected argument signature and tool budget, and records tool outcomes. The mock write enforces approval directly with the owned thread from trusted run context. The shared production contract still needs Roles 2 and 3 to agree on organization permissions, timeout and retry semantics, and propagated correlation fields.

The graph pauses with a draft and a review challenge. A trusted local caller passes the displayed challenge with an approve or edit decision. The resulting server-signed approval grant binds the tool ID, exact JSON payload and draft ID, checkpoint thread, random nonce and a 15-minute expiry. Edited profiles are validated and re-enter drafting with a new review. Rejection stops submission. Pending checkpoints created before this change must be restarted to obtain a review. A checkpoint thread identifies a local run. The production contract must bind authorization to the authenticated principal on every resume and at write time.

Role 1 supplies verified policy/version/clause identifiers and privacy rules. Role 2 supplies tool schemas and side-effect/idempotency contracts. Role 3 confirms dispatch and checkpoint integration. Before exposing graph results through HTTP, validate tool and runner outputs against their schemas, verify citations against trusted provenance, and redact sensitive fields for the recipient. Policy text and uploaded content supply evidence and cannot grant permissions.

## Run the integrated demo

From the repo root run `docker compose up --build` and open http://127.0.0.1:8000/. The browser starts a run, asks for missing eligibility fields, shows the exact mock draft, and offers approve, investment edit, reject, and run deletion. Use synthetic enterprise data. The legacy `POST /api/chat` contract remains a stub. Use `/api/runs` for the connected workflow.

| Route | Body | Result |
| --- | --- | --- |
| `POST /api/runs` | `{"message":"Akola tooling unit with 35 lakhs invested","locale":"en"}` | Run ID, owner token, and first view |
| `GET /api/runs/{run_id}` | None | Current view |
| `POST /api/runs/{run_id}/resume` | `{"interrupt_id":"…","fields":{"udyam_registered":true}}` or `{"interrupt_id":"…","decision":"approve"}` | Next view |
| `DELETE /api/runs/{run_id}` | None | Deletes owner record, checkpoint history, and persisted mock submission |

Send `Authorization: Bearer <token>` for the last three routes. The token is returned only at creation and stored as a hash in SQLite. The browser keeps it in session storage for refreshes in the same tab. Missing credentials give 401, a mismatched owner gives 404, stale or expired reviews give 409, and invalid input gives 422. Clients must use the current interrupt ID and send only named intake fields. For review edits, send `decision: "edit"` and validated profile fields. The UI supports investment edits. The API supports editable profile fields other than enterprise ID and uploaded documents.

The response shows one of `needs_input`, `needs_approval`, `completed`, or `interrupted`. Approval secrets, document mismatch values, raw tool output and arbitrary state fields stay on the server. Only use a single API worker for this local deployment. A per-process lock serializes checkpoint decisions. Set `SAATHI_APPROVAL_KEY` to a private value of at least 32 bytes if pending approvals must survive restarts. Browser tokens, checkpoints, and mock submissions persist in the Compose data volume. Deletion removes live SQLite rows. Backup and physical media retention are deployment responsibilities.

## Role 1 · Policy sources and independent evaluation

1. Keep policy IDs and clause IDs stable across corpus versions. Include source, effective dates, jurisdiction and corpus version in the evidence handed to Role 2.
2. Author cases independently of implementation tuning and keep held-out cases in your team-controlled storage. Start with the shape in `evaluation/demo-cases.json`. Each case has an `id`, `message`, and ordered `steps` with their expected pre-step `status`. Use `fields` for intake, `decision` for review, or `deny: "run_not_found"` to exercise a nonowner. Optionally set `verdicts` as a policy ID to expected verdict mapping, `expected_submission` and `expected_status`.
3. Run this against the chosen runner with the expected adapter set and a team-approved threshold:

```powershell
python -m scripts.evaluate --cases evaluation/demo-cases.json --output evaluation-result.json
```

The JSON report includes case IDs, pass/fail, elapsed time, and authorization violations. Any detected unauthorized write fails the gate even if the pass-rate threshold is satisfied. The checked-in cases are synthetic smoke cases. Policy accuracy, injection success, false-block, and model cost reporting require independently authored fixtures, confirmed thresholds, and the live tool/model adapter.

For a live adapter evaluation, pass `--runner your_module:make_runner`. That trusted Python factory receives a temporary database path and returns a configured `DemoRunner`.

## Role 2 · Tools and MCP adapter

The graph already imports protected Python callables from `msme_saathi.tools`. Wrap the MCP client in synchronous adapters with the same call signatures and JSON-compatible results as `msme_saathi/tools/mcp_stubs.py`. Configure adapters when constructing the API runner. Unspecified tools still use their fixtures.

```python
from msme_saathi.api import app
from msme_saathi.runtime import DemoRunner

app.state.runner = DemoRunner(adapters={
    "msme-policies-kb.search_policies": search_policies,
    "rule-engine.evaluate_eligibility": evaluate_eligibility,
    "msme-policies-kb.get_document_checklist": get_document_checklist,
    "doc-check.compare_document_fields": compare_document_fields,
})
```

| Tool | Minimum return contract |
| --- | --- |
| `msme-policies-kb.search_policies` | List of policy objects with at least `policy_id`; keep `clause_id` and corpus metadata for citation verification |
| `rule-engine.evaluate_eligibility` | `policy_id`, `verdict`, `deciding_clause`, `missing_fields`, and a nullable `estimated_subsidy_inr` |
| `msme-policies-kb.get_document_checklist` | Object with `required_documents` |
| `doc-check.compare_document_fields` | Object with `missing_documents` and `mismatches` |
| `mock-portal.create_application_draft` | `draft_id`, `policy_id`, `revision`, and JSON `payload`; preview only |
| `mock-portal.submit_application` | Protected local write. Keep authorization at the actual write boundary and preserve the thread/draft idempotency key if migrating storage. |

The dispatcher enforces a known tool name, the adapter call signature, a per-invocation tool budget, and bounded JSON response types. Treat policy and document text as data. Do not insert raw retrieved text into a tool instruction or give an agent arbitrary access to adapter names. Adapters own their timeout and retry semantics and must avoid logging request or response payloads. Live results should only be exposed after schema validation and citation verification against the trusted corpus.

## Role 3 · Graph and checkpoint integration

Supply `DemoRunner(graph_factory=build_graph)` with a factory accepting `checkpointer=` and returning a compiled graph supporting `invoke` and `get_state`. The runner creates thread IDs and only resumes the active interrupt on an owned thread.

- Intake interrupts use `{"type":"intake_question","question":"…","fields":[…]}`. The reply is a validated field dictionary.
- Approval interrupts use `{"type":"approval_gate","draft":{…},"challenge":"…"}`. Preserve the existing approval node and tool boundary. The server attaches the challenge, verifies it against the pending draft, then sends the decision and optional edits. The browser cannot supply a grant or a destination.
- Expose typed verdict fields in graph state and keep routing/tool names in trusted code. Use the registered tool wrappers, not raw MCP exports. Do not invoke the write tool from an LLM callback.
- A new audit, role, or data contract should have an integration test covering valid use, stale state, and a denied action. Smoke-test local behavior before registering live integrations.

## Observability and incident triage

Start the optional services with `docker compose --profile observability up --build`. Prometheus is on port 9090, Grafana on 3000, and Jaeger on 16686. To export traces set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://jaeger:4318/v1/traces` in the Compose environment before starting the profile. Metrics are collected even without an exporter.

- For an error report, ask for its `X-Request-ID` and check `docker compose logs api`. Review HTTP status, graph spans, and tool outcomes before examining any private checkpoint data.
- For a service alert, check `/health/live`, then the Prometheus target and container logs. Alert rules surface in Prometheus. An Alertmanager notification destination is a deployment decision.
- For an expired or rotated review, reject or delete it and start a fresh draft. Never bypass the grant verification.
- To stop the stack without deleting saved runs, use `docker compose down`. Delete individual runs through the UI or API.

CI lints for syntax errors and undefined names, compiles the source, runs tests and the synthetic evaluation gate, archives evaluation JSON, audits Python dependencies, and validates Compose. The live MCP review and independently held-out evaluation remain team handoff points.
