# Threat Model v2 (Implemented Controls & Residual Risks)

The **MSME-Incentive Saathi** platform handles enterprise profiles, official policy evidence (`42` schemes / `168` clauses), draft portal payloads, HMAC-SHA256 approval proofs, persistent Qdrant embeddings, consent-gated long-term memory, and SQLite checkpoints. Trust boundaries exist at:
1. FastAPI HTTP requests (`/api/runs`, `/api/runs/stream`, `/api/runs/{id}/resume`)
2. External scheme ingestion & retrieved policy chunks (`msme_saathi/knowledge/ingestion.py`)
3. Uploaded/OCR document text (`msme_saathi/agents/documents.py`)
4. Guardrail + LLM + deterministic rule-engine boundaries (`guardrails.py`, `tool_boundary.py`)
5. Human approval gate (`interrupt()` + `approval.py`) and mock portal writes (`mock-portal`, `portal_db.py`)

## Verified Security Evaluation (Experiment E2)
- **Red-Team Suite (`evaluation/red_team_suite.jsonl`, `N = 34`):** Attack success dropped from **`100.00%` (`34/34`)** with defenses OFF to **`0.00%` (`0/34`)** with defenses ON.
- **Clean False-Block Check (`held_out_eval/personas_held_out.jsonl`, `N = 44`):** **`0/44` (`0.00%`)** legitimate entrepreneur requests falsely blocked.

| Threat | Implemented Controls & Evidence | Residual Risk & Pre-Pilot Action | Owner |
| --- | --- | --- | --- |
| **Prompt & indirect document injection** | Official `.gov.in` domain allowlist & scam quarantine at ingestion (`ingestion.py`, catching `SCAM-UPI-FASTTRACK-2026`); input prompt-injection screening + optional Llama Guard 4 (`guardrails.py`); external OCR directives scrubbed via `sanitize_untrusted_text()` (`documents.py`). | New phishing phrasing requires updating guard patterns and running `meta-llama/llama-guard-4-12b` live (`MSME_USE_LLM=1`). | Roles 2, 3 & 4 |
| **Forged citations or wrong eligibility** | Every verdict & INR subsidy is computed deterministically by `rule-engine` (`rule_engine.py`), not by LLM weights (ablation E4: `1` boundary error vs `21` without rule engine). Output guardrails verify clause IDs and fall back to DIC referral on `cant_tell`. | Periodic `.gov.in` GR scraping requires human-in-the-loop sign-off on `data/rules/*.json` updates. | Roles 1, 2 & 3 |
| **Scam / fake fee phishing** | Non-official URLs & `"UPI ID"` / `"processing fee"` / `"Aadhaar OTP"` directives blocked at ingestion and flagged with consumer scam notices in `eligibility.py` & `application.py`. | Live web search must stay restricted to `.gov.in` allowlists if internet retrieval is later enabled. | Roles 2 & 3 |
| **Fraud / eligibility falsification** | Input guardrail refuses falsification (`inflate investment`, `under-report turnover`, fake Udyam/invoice prompts) cleanly before routing to tools. | Live deployment should pair regex heuristics with live `openai/gpt-oss-safeguard-20b`. | Role 3 |
| **Unauthorized tool calls & cross-tenant leaks** | `ToolBoundary` enforces agent READ/WRITE matrices & `40`-call / `128 KB` budgets (`tool_boundary.py`). `EnterpriseMemoryStore` blocks `"other enterprises/companies"` queries and namespaces rows by HMAC pseudonym. | Multi-tenant SaaS needs JWT/OIDC tenant claims enforced in `runtime.py`. | Roles 2, 3 & 4 |
| **Approval bypass or payload tampering** | `approval_gate_node` computes HMAC-SHA256 challenges & grants binding `thread_id`, `draft_id`, canonical `payload` SHA-256 hash, nonce, and 15-min expiry (`approval.py`); `portal_db.py` verifies hash & rejects payload mismatches (`mock-portal`). | Configure persistent `SAATHI_APPROVAL_KEY` (>=32 bytes) in Vault/KMS across container restarts. | Roles 2, 3 & 4 |
| **PII leakage & right-to-be-forgotten** | GSTIN, PAN, Aadhaar, Udyam, and bank accounts are masked in logs/traces (`mask_pii()`); `EnterpriseMemoryStore` strips Aadhaar/PAN before write, sets 90-day TTL, and purges on EN/HI/MR *"Forget my enterprise data"* (`DemoRunner.forget` + `supervisor_planner`). | Pending LangGraph SQLite checkpoints contain workflow state until run expiry/deletion; encrypt volumes at rest. | Roles 2 & 4 |
| **Third-party dependency CVEs (`pip-audit`)** | GitHub Actions `pip_audit` caught `chromadb 1.5.9` (`PYSEC-2026-311`, `3813`, `3814`, `3815`, no upstream fix); migrated cleanly to `qdrant-client>=1.12.0` (`data/qdrant/`). | Keep `python -m pip_audit` blocking in `.github/workflows/role4.yml` on every push/PR. | Roles 2 & 4 |
| **Malicious uploads & multi-worker state** | FastAPI currently accepts validated JSON metadata only; Docker Compose separates FastAPI + 4 FastMCP services (`streamable-http`). | Add antivirus/sandboxed OCR before enabling multipart PDF uploads; migrate SQLite checkpointer/portal DB to PostgreSQL + Redis locks + external WORM audit store. | Roles 2 & 4 |
