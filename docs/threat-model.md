# Threat model v1

The demo handles enterprise profiles, policy evidence, draft payloads, approval proofs and SQLite checkpoints. Actors include the entrepreneur, a DIC reviewer, operators and anyone who can influence retrieved text or local inputs. Trust boundaries are the HTTP request, retrieved policy/document text, the graph resume caller, the mock write boundary and checkpoint/log storage.

| Threat | Control and residual risk | Owner |
| --- | --- | --- |
| Prompt injection in policies | Treat retrieved text as data. The project currently uses fixtures. Retrieval provenance and injection review remain pending. | Roles 2 and 4 |
| Forged citations or eligibility | Return structured source IDs and verify against the versioned corpus when connected. Current fixture verdicts are demo data. | Roles 1 and 2 |
| Unauthorized tool calls | The graph dispatches registered tools, and the browser must own the run. The protected writer verifies a signed grant. Organization identity and role permissions remain integration work. | Roles 2 and 4 |
| Approval bypass or payload tampering | Sign the action, thread, draft ID, payload, nonce and expiry. Verify again at submission. The HTTP runner checks the owner and current interrupt before every decision. Direct graph resume is for trusted local code. | Roles 3 and 4 |
| PII leakage | HTTP and write logs use selected metadata. Pending drafts and checkpoints may contain PII and need access control and retention rules. | Role 4 |
| Secrets exposure | Keep environment files and keys out of version control. Configure a persistent key via the process environment if approvals must survive restart. | Role 4 |
| Malicious uploads | The HTTP stub accepts JSON only and has no upload endpoint. Scan and isolate files before enabling uploads. | Roles 2 and 4 |
| Excessive token or tool budgets | HTTP body and message limits, a per-invocation tool cap, and a graph recursion limit apply. Adapter timeouts, cross-run rate limits and model-token budgets depend on live providers. | Roles 3 and 4 |
| Replay and duplicate writes | The HTTP runner rejects stale interrupts and SQLite records each mock write once per thread and draft. The CLI demo uses an in-memory portal. Shared deployment needs cross-worker graph coordination. | Roles 2 and 4 |
| Audit tampering | App logs omit payloads and approval proofs. Durable, access-controlled audit collection remains pending. | Role 4 |
