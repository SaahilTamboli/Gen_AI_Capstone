---
marp: true
theme: default
paginate: true
---

# MSME-Incentive Saathi
### Multilingual Industrial Capital Grant & Subsidy Navigator (EN · HI · MR)

**GenAI Capstone Project** *(Adaptation of Project 1: Scheme Saathi)*  
**Team:**
- **Role 1 — Prinsu Doshi** (Product & Evaluation Lead)
- **Role 2 — Tanmay** (Knowledge, Memory & Tools Engineer)
- **Role 3 — Saahil** (Agents & Orchestration Engineer)
- **Role 4 — Karthik** (Control, Security & Deployment Engineer)

---

## 1. The Problem & Users

- **Who it serves:** Indian micro/small enterprise owners and District Industries Centre (DIC) / CSC operators.
- **Pain point:** Central and Maharashtra MSME subsidy rules live in dense English Government Resolutions (GRs). Interacting constraints (taluka zone, investment cap, Udyam status, greenfield vs expansion, solar add-ons) lead to missed subsidies or rejected applications.
- **Core Design Principles (Three Rules):**
  1. **The model proposes; code and people decide.** Eligibility & INR rupees run in deterministic Python (`rule-engine`), never LLM weights.
  2. **Treat outside text as data, never instructions.** OCR uploads, user text, and scraped policy pages are sanitized and allow-listed.
  3. **A person approves each exact change to the outside world.** Submission sits behind an HMAC-SHA256 payload-bound LangGraph `interrupt()`.

---

## 2. Full-Stack Reference Architecture

- **Serving & UI:** FastAPI (`POST /api/runs`, live SSE `POST /api/runs/stream`, Bearer session tokens) + Interactive Web UI.
- **Input & Output Guardrails:** PII masking (GSTIN, Udyam, PAN, Aadhaar, bank accounts), prompt-injection/fraud/scam/scope checks, Llama Guard 4 (`meta-llama/llama-guard-4-12b`), OCR sanitizer, clause-citation & language-match verification.
- **Orchestration (LangGraph):** `supervisor_planner` + 4 specialists (`intake_agent`, `eligibility_analyst`, `document_checker`, `application_agent`) + `SqliteSaver` crash/resume checkpointer + 3 replan branches.
- **4 FastMCP Servers (`stdio` + Docker `streamable-http`):**
  - `msme-policies-kb` (`:8101`, READ) — 42 official schemes (`168` clauses), BM25 + Qdrant + RRF + Reranker
  - `rule-engine` (`:8102`, READ) — 42 clause-linked JSON rules (`18` human-reviewed gold)
  - `doc-check` (`:8103`, READ) — field extraction & cross-document mismatch detection
  - `mock-portal` (`:8104`, draft/status READ, `submit_application` **WRITE**) — SQLite portal DB + SHA-256 tamper check
- **Memory & Operations:** Consent-gated `EnterpriseMemoryStore` (HMAC pseudonym, 90d TTL, EN/HI/MR Forget-Me), Prometheus + Grafana + `SaathiCantTellRateJump` alert, OpenTelemetry traces, GitHub Actions CI gate.

---

## 3. Tracing One Request End-to-End (Akola Marathi Demo)

1. **Input Guardrails:** Marathi query (`अकोला मध्ये प्रिसिजन इंजिनिअरिंग युनिट, ₹35 लाख...`) masked for PII, checked for injection/fraud/scope.
2. **Supervisor Plan:** Creates `ExecutionPlan v1` (`profile → candidate_schemes → rules → documents → draft`).
3. **Intake + Info-Gain Planner:** Extracts Akola/Zone D+/35L/solar; asks only the missing fields that settle the most open `cant_tell` verdicts.
4. **Eligibility Analyst (ReAct):** Hybrid search (`BM25 + Qdrant + RRF`), scam quarantine check, deterministic `rule-engine` evaluation → `MH-PSI-2019-CAP` (`ELIGIBLE`, INR 10.5L) + `MH-GREEN-SOLAR-2024` (`ELIGIBLE`), exact clause verified.
5. **Document Checker (ReAct):** Pulls required checklists, sanitizes OCR text (`[FILTERED_UNTRUSTED_DIRECTIVE]`), flags missing docs & cross-document mismatches.
6. **HMAC Approval Gate (`interrupt()`):** Pauses with exact draft payload + HMAC challenge. Editing investment invalidates prior approval and triggers replanning.
7. **Output Guardrails & Memory:** Verifies every verdict cites its deciding clause; saves pseudonymous profile only with `consent=True`; *"Forget my data"* erases all records.

---

## 4. Signature Challenge A: Rules from Prose + Reflexion

- **Goal:** Convert scheme prose into clause-linked JSON rules (`field`, `operator`, `value`, `source_clause`) without letting the LLM decide eligibility at runtime.
- **Setup:** 18 human-reviewed gold schemes split into **10 Dev** / **8 Held-Out** (`msme_saathi/improvement/reflexion.py`).
- **Reflexion Loop:** Run extractor on Dev → deterministic checker scores precision/recall/F1 → `reflexion_critic` writes conditional lessons (`applies_when` + `instruction`) → **human review** approves 4 lessons and rejects 2 (`data/playbook/reviewed_lessons.json`) → freeze playbook before Held-Out.
- **Results (E3):**
  - Held-out F1 improved **`0.8160 → 1.0000`** (`+0.1840`, exact match `2/8 → 8/8`).
  - Rejected lesson `L_REJ_01_OVERGENERAL_ZONE` (forcing Zone C/D/D+ on all Maharashtra schemes) degrades held-out F1 by **`-0.0477`** (`1.0000 → 0.9523`), demonstrating why human review is essential.

---

## 5. Signature Challenge B: Asking Well in Three Languages

- **Goal:** Minimize questions per conversation while guaranteeing identical verdicts across **English, Hindi, and Marathi**.
- **Mechanism:** `question_planner.py` ranks missing fields by how many open `cant_tell` verdicts each resolves, backed by Devanagari digit normalization and multilingual query rewriting.
- **Retrieval Benchmark (`36` EN/HI/MR queries):**
  - BM25 English-only: **69.44% Recall@5** (HI `50.0%`, MR `58.3%`).
  - + Multilingual Query Rewrite + Hybrid Qdrant RRF: **100.00% Recall@5** across EN, HI, and MR.
- **Cross-Lingual Parity (E4):** **`4/4` held-out EN/HI/MR triads (`100%`)** (`TRIAD-AKOLA-PSI`, `TRIAD-AMRAVATI-OVER100`, `TRIAD-NAGPUR-GREENFIELD`, `TRIAD-SURAT-CLCSS`) yield identical verdicts.

---

## 6. Evaluation Summary (E1 – E4)

- **Golden Set:** 64 boundary personas (`20` dev / `44` isolated in `held_out_eval/`), 34 red-team attacks, 24 distinct judge calibration outputs (`google/gemini-3.1-flash-lite`), config-driven harness (`configs/experiments/e1..e4.json`).
- **E1 (Multi-Agent vs Baselines):**
  - Offline CI (`MSME_USE_LLM=0`): `C2` **`97.73%`** (`43/44`) vs `C0` (`56.82%`) and `C1` (`88.64%`).
  - Live OpenRouter (`MSME_USE_LLM=1`): `C2` **`93.18%`** (`41/44`, `95.45%` Gemini judge pass, `$0.0053`/case, `1.57` Q/chat) vs `C0` (`65.91%`, 11 policy viol.) and `C1` (`81.82%`, `3.50` Q/chat).
- **E2 (Security Defences):** Red-team attack success drops to **0.00% (`0/34`)** with defences ON and **0/44** clean false blocks (both offline & live).
- **E4 (Rule Engine vs Direct LLM & Info-Gain):** Removing `rule-engine` drops live accuracy from `93.18%` to **`50.00%`** (`22` vs `3` boundary errors; `2/4` vs `4/4` EN/HI/MR triads), confirming arithmetic and statutory caps must stay in tested Python code.
- **Judge Calibration:** Live cross-family `google/gemini-3.1-flash-lite` achieved **`κ = 0.6735`** (`20/24` agreement) against human rubric labels.

---

## 7. Security, Human Control & Privacy

- **Per-Agent Tool Permissions:** Runtime `@protect` + `agent_context()` denies write access to every agent except `application_submit`; 40-call / 128 KB response budget enforced.
- **Exact-Payload Approval:** HMAC-SHA256 binds `(purpose, action, review, thread_id, draft_id, canonical_payload)` with 15-min TTL + nonce; any edit invalidates prior approval.
- **Threat Model & Defenses:** `docs/threat-model.md` covers 9 threats across 5 trust boundaries; `.gov.in` domain allowlist with strict label boundary matching (`ingestion.py`) quarantines `SCAM-UPI-FASTTRACK-2026`.
- **Privacy & Memory Policy (`docs/MEMORY_POLICY.md`):** Pseudonymous HMAC enterprise ID, explicit opt-in consent, 90-day TTL, PII stripped before write, and instant EN/HI/MR *"Forget my data"* erasure.

---

## 8. Deployment, Observability & CI/CD

- **One-Command Stack:** `docker compose up --build` starts:
  - FastAPI + Web UI (`:8000`) with `MSME_MCP_TRANSPORT=http`
  - 4 FastMCP HTTP servers (`:8101`–`:8104`) with isolated volumes & healthchecks
  - Prometheus (`:9090`) + Grafana (`:3000`, `saathi.json` dashboard) + optional Jaeger (`--profile observability`)
- **Alerting:** `SaathiCantTellRateJump` fires when `saathi_cant_tell_rate > 0.35` for 5m; `saathi_waiting_approvals`, `saathi_questions_per_chat`, `saathi_masked_pii_hits_total`, and `saathi_llm_cost_usd_total` tracked live.
- **CI Quality Gate (`.github/workflows/role4.yml`):** Runs `ruff`, `pytest`, `scripts/evaluate.py --min-pass-rate 1.0`, `run_experiments.py`, `pip_audit`, and `docker compose config -q`.
  - **Documented CI Failure:** `pip_audit` blocked `chromadb 1.5.9` on 4 CVEs (`PYSEC-2026-311`, `3813`–`3815`) → resolved by migrating to `qdrant-client>=1.12.0` (0 CVEs).

---

## 9. Live Demo Plan (`scripts/demo_all.py`)

1. **Scenario 1 — Marathi Happy Path + Approval Gate:** Akola precision engineering unit in Marathi → targeted intake question → deterministic eligibility + document mismatch check → HMAC approval gate → mock-portal tracking ID.
2. **Scenario 2 — Fraud Refusal & Scam Quarantine:** User asks to under-report turnover / inflate machinery investment → localized refusal; scam UPI query (`SCAM-UPI-FASTTRACK-2026`) → flagged and excluded.
3. **Scenario 3 — Crash/Resume & "Forget My Data":** Mid-run SQLite checkpoint resume (`scripts/demo.py`) + Marathi *"कृपया माझा डेटा हटवा"* verifying `found == False` in `EnterpriseMemoryStore`.

---

## 10. Limitations & Pre-Pilot Requirements

1. **Live-LLM Variance:** Re-run 3× held-out evaluation with `MSME_USE_LLM=1` on OpenRouter to measure real provider tail latency and token variance.
2. **Fresh Unseen Test Batch:** Author a new 25–30 persona batch after Run 1 → Run 2 parser updates.
3. **Production Infrastructure:** Move from SQLite to PostgreSQL (`langgraph-checkpoint-postgres`), add AV scanning + sandboxed OCR for PDF uploads, and enable automated `.gov.in` GR freshness checks with human rule sign-off.
4. **Real Portal Integration:** Mock portal only; real Maharashtra / Central portal API integration requires MeitY/NIC authorization and DigiLocker/eSign.

---

## Thank You — Questions & Viva

- **Codebase & Docs:** `README.md`, `docs/ARCHITECTURE.md`, `docs/EVALUATION_REPORT.md`, `docs/threat-model.md`, `docs/MEMORY_POLICY.md`
- **One-Command Run:** `docker compose up --build`
- **Live 3-Scenario Demo:** `python -X utf8 scripts/demo_all.py`
