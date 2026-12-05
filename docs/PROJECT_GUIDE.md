# MSME-Incentive Saathi — Project Guide, Team Breakdown & Request Walkthrough

> **One-Line Summary:** Help Indian MSME entrepreneurs and District Industries Centre (DIC) / Common Services Centre (CSC) operators discover Central and Maharashtra industrial subsidies across **English, Hindi, and Marathi**, check statutory eligibility deterministically, verify document readiness, and prepare draft portal submissions under signed human approval.

---

## 1. What Is MSME-Incentive Saathi?

Micro, Small, and Medium Enterprises (MSMEs) in India lose out on capital subsidies, interest subventions, solar rebates, and stamp-duty waivers because eligibility rules live in long English government circulars (such as Maharashtra's Package Scheme of Incentives `MH-PSI-2019` or central `PMEGP`/`PMFME`/`CGTMSE`/`CLCSS` guidelines). Interacting thresholds — investment ceilings (`<= Rs. 100L`), Taluka classification zones (`A`–`D+`), `greenfield` vs `expansion`, `Udyam` registration, and commercial production cutoff dates — make raw chatbots unreliable, while fake `"pay Rs. 500 UPI processing fee"` pages prey on applicants.

**MSME-Incentive Saathi** solves this across three Capstone layers:
1. **Intelligence Layer:** Multi-agent LangGraph team (`supervisor_planner` + `intake_agent` + `eligibility_analyst` + `document_checker` + `application_*`), hybrid BM25 + Qdrant RAG (`42` schemes / `168` clauses), deterministic Python `rule-engine`, consent-gated long-term memory, and human-reviewed Reflexion rules.
2. **Evaluation Layer:** `64` boundary-calibrated EN/HI/MR personas (`20` dev / `44` isolated held-out), `32`-attack red-team suite, cross-family judge (`google/gemini-3.1-flash-lite`, Cohen's $\kappa = 1.0$), and reproducible experiments `E1`–`E4`.
3. **Deployment & Control Layer:** Layered input/OCR/output guardrails, HMAC-SHA256 exact-payload approval gate, FastAPI SSE + Web UI, 4 containerized FastMCP servers, Prometheus + Grafana + OpenTelemetry/Jaeger, and GitHub Actions CI.

### Three Unbreakable System Invariants
1. **The model proposes; code and people decide.** LLMs extract profiles and explain results in EN/HI/MR, while the deterministic Python `rule-engine` computes every eligibility verdict and INR grant amount.
2. **Outside text is strictly untrusted data.** Policy ingestion rejects unverified domains/UPI scams, and uploaded/OCR text is scrubbed by `sanitize_untrusted_text()` before reaching downstream agents.
3. **Human approves each external write.** Portal submission (`mock-portal.submit_application`) pauses behind LangGraph `interrupt()` and requires an HMAC-SHA256 grant bound to the exact `thread_id`, `draft_id`, and canonical `payload` hash; any profile edit invalidates prior approval.

### Pinned OpenRouter Model Stack (`msme_saathi/config.py`, `CONFIG_VERSION = "1.0.0"`)

| System Role | OpenRouter Model | Why Selected |
| --- | --- | --- |
| `supervisor` & `extractor` | `openai/gpt-5-mini` | Strongest low-cost structured reasoning for planning, replanning & rule extraction (`temp=0.0`) |
| `specialist` & rewriter | `openai/gpt-4.1-mini` | Fast multilingual EN/HI/MR parsing & drafting (`temp=0.1`) |
| `judge` *(cross-family)* | `google/gemini-3.1-flash-lite` | Different provider family to prevent self-preference bias in rubric scoring |
| `simulator` | `qwen/qwen3.7-plus` | Fluent multilingual simulated entrepreneur across EN/HI/MR (`temp=0.2`) |
| `embedding` | `qwen/qwen3-embedding-8b` | Strong cross-lingual retrieval cached in SQLite + embedded Qdrant (`data/qdrant/`) |
| `guardrail_primary` / `secondary` | `meta-llama/llama-guard-4-12b` / `openai/gpt-oss-safeguard-20b` | Fast safety classifiers paired with deterministic regex & domain rules |

---

## 2. Everything Built Across the System (Verified Summary)

- **42-Scheme Corpus & Hybrid Retrieval:** `168` clause-split scheme chunks with `.gov.in` provenance, `collection_date`, and `validity_date`, indexed in BM25 + embedded **Qdrant** (`qdrant-client>=1.12.0`) + Reciprocal Rank Fusion ($k=60$) + Reranker + EN/HI/MR query rewriting (**Recall@5 `69.44% -> 100.00%`** across `36` queries). Planted UPI scam `SCAM-UPI-FASTTRACK-2026` is quarantined at ingestion.
- **4 FastMCP Servers (`stdio` & Docker `streamable-http`):** `msme-policies-kb` (`:8101`, READ), `rule-engine` (`:8102`, READ), `doc-check` (`:8103`, READ), and `mock-portal` (`:8104`, draft/status READ, submit WRITE protected by HMAC + SHA-256 payload check).
- **Signature Challenge A (Reflexion Playbook):** `18` gold-standard rule sets split `10` dev / `8` held-out; `4` human-approved lessons lift held-out F1 **`0.8160 -> 1.0000` (`+0.1840`)**, while `2` rejected lessons (including over-generalized `L_REJ_01_OVERGENERAL_ZONE`, `-0.0227` on held-out) prove human review filters bad lessons.
- **Signature Challenge B (Info-Gain Questioning & EN/HI/MR Consistency):** Dynamic expected-information-gain selection reduces follow-ups from `3.614` (fixed questionnaire) to **`1.614` questions/chat (`-55.3%`)** at **`97.73%` (`43/44`)** held-out accuracy (`C0` = `56.82%`, `C1` = `43.18%`), with **`4/4` (100%)** cross-lingual EN/HI/MR triad consistency and `1` vs `21` boundary errors against direct-LLM evaluation.
- **Layered Security & Privacy:** `100.00%` (`32/32`) -> **`0.00%` (`0/32`)** red-team attack success with `0/44` clean false blocks; PII masking (GSTIN, PAN, Aadhaar, Udyam, bank account); consent-gated `EnterpriseMemoryStore` with 90-day TTL and EN/HI/MR *"Forget my enterprise data"* erasure.
- **Operations & Quality:** FastAPI + SSE streaming (`/api/runs/stream`) + Web UI, Prometheus + Grafana (`saathi.json`) + `SaathiCantTellRateJump` alert (`> 35%`), OpenTelemetry + Jaeger, Docker Compose, GitHub Actions CI, `pip_audit` **0 CVEs**, and **42/42** passing unit/integration/live-MCP tests.

---

## 3. Team Member-Wise Division of Work

| Team Member & Role | Core Ownership | Key Files & Artifacts | Verified Outcome / Metric |
| --- | --- | --- | --- |
| **Role 1 — Prinsu Doshi (Product & Evaluation Lead)** | Problem definition, 64-persona golden set (`20` dev / `44` isolated held-out), simulated citizen, cross-family judge calibration (`24` unique items), `34`-attack red-team suite, `C0`/`C1`/`C2` harness, `E1`–`E4` runner, demo & eval reports | `evaluation/*`, `held_out_eval/personas_held_out.jsonl`, `configs/experiments/e1..e4.json`, `msme_saathi/baselines.py`, `msme_saathi/eval/{simulator,judge}.py`, `scripts/{build_eval_datasets,run_experiments,demo_all}.py`, `docs/EVALUATION_REPORT.md`, `docs/EXPERIMENT_LOG.md`, `docs/SLIDES.md` | **Judge calibration (`N=24`)** · **C2 vs C0 / C1** · `3×` repeat spread · **E2 `34` attacks** |
| **Role 2 — Tanmay (Knowledge, Memory & Tools Engineer)** | 42-scheme corpus curation & `.gov.in` scam quarantine, EN/HI/MR query rewriting, hybrid BM25+Qdrant RAG & reranker, 42-scheme deterministic `rule-engine`, `doc-check`, 4 FastMCP servers, `langchain-mcp-adapters` loader, consent-gated `EnterpriseMemoryStore` & short-term context trimmer | `data/schemes/`, `data/rules/`, `msme_saathi/knowledge/*`, `msme_saathi/mcp_servers/*`, `msme_saathi/memory/*`, `msme_saathi/tools/mcp_client.py`, `scripts/{eval_retrieval,compare_memory}.py`, `docs/{MEMORY_POLICY,MCP_TOOLS_SCHEMA,RETRIEVAL_EVALUATION}.md`, `tests/test_{retrieval_and_ingestion,memory_store,mcp_tools}.py` | **Recall@5 `69.44% -> 100.00%`** (`36` queries) · Return-visit Qs `1 -> 0` · Marathi Forget-Me verified · `11/11` MCP tool tests passing |
| **Role 3 — Saahil (Agents, Orchestration & Integration Lead)** | Typed LangGraph state & `SqliteSaver` checkpointer, Supervisor planner & 3 replan branches, 4 specialists, 11 6-slot prompts, OpenRouter LLM client, Challenge A Reflexion playbook, Challenge B info-gain planner, cross-branch integration merges, architecture & project handbooks | `msme_saathi/{state,checkpointer,graph,prompts,llm}.py`, `msme_saathi/agents/*`, `msme_saathi/improvement/reflexion.py`, `data/playbook/reviewed_lessons.json`, `scripts/demo.py`, `docs/{ARCHITECTURE,CHANGES_AND_INTEGRATION,PROJECT_GUIDE,CONTRIBUTION_LOG}.md`, `tests/test_{graph,capstone_features}.py` | **Held-out Rule F1 `0.8160 -> 1.0000`** (`L_REJ_01`: `-0.0227`) · **`-55.3%` fewer Qs** · **`4/4` EN/HI/MR triads consistent** · `5/5` crash/resume graph tests |
| **Role 4 — Karthik (Control, Security & Deployment Engineer)** | HMAC-SHA256 exact-payload approval gate, allowlisted tool boundary (`40`-call / `128 KB` budget), layered input/OCR/output guardrails, session-owned SQLite `DemoRunner`, FastAPI + SSE + Web UI, Prometheus/Grafana/OTel, Docker Compose, CI gate & `pip_audit` security remediation | `msme_saathi/{approval,tool_boundary,guardrails,runtime,api,telemetry}.py`, `msme_saathi/web/*`, `Dockerfile`, `docker-compose.yml`, `deployment/*`, `.github/workflows/role4.yml`, `scripts/evaluate.py`, `docs/{threat-model,integration-contracts}.md`, `tests/test_{api,approval,runtime}.py` | **E2 Attack Success `100% -> 0%` (`0/32`)** · **`0/44` false blocks** · CI eval `pass_rate: 1.0`, `0` auth violations · `pip_audit` **0 CVEs** |

---

## 4. End-to-End Example Walkthrough (Tracing One Real Request)

Below is the exact execution trace of **Demo 1** (`scripts/demo_all.py`) — a real Marathi request from a micro engineering entrepreneur in Akola seeking machinery & solar subsidies.

### Architecture Flow Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User as Entrepreneur / CSC (Marathi)
    participant API as FastAPI / LangGraph
    participant Guard as Input & Output Guardrails
    participant Sup as Supervisor Planner
    participant Int as Intake + Info-Gain Planner
    participant Elig as Eligibility Analyst
    participant Doc as Document Checker
    participant App as Application Agent + HMAC Gate
    participant MCP as 4 FastMCP Servers + Memory

    User->>API: Marathi query + Udyam/GSTIN docs (memory_consent=True)
    API->>Sup: Start StateGraph (SqliteSaver checkpoint)
    Sup->>Int: Stage 1: profile
    Int->>Guard: run_input_guardrails() + mask_pii()
    Int-->>Sup: Extracted District=Akola, Zone=D+, Inv=35L, Solar=True
    Sup->>Elig: Stage 2 & 3: candidate_schemes + rules
    Elig->>MCP: policies-kb.search_policies() -> flags SCAM-UPI-FASTTRACK-2026
    Elig->>MCP: rule-engine.evaluate_eligibility() -> 8 schemes -> cant_tell!
    Sup->>Int: Replan v1: Info-Gain asks Udyam + Scale (interrupt)
    Int-->>User: Marathi question: Udyam नोंदणी, उद्योग श्रेणी?
    User->>Int: Command(resume={udyam=True, scale=micro, prod_date=2024-06-15})
    Sup->>Elig: Re-run rule-engine + get_policy_clause()
    Elig->>MCP: Verdicts settled -> 5 Eligible, 3 Not Eligible
    Sup->>Doc: Stage 4: doc-check.compare_document_fields()
    Doc-->>Sup: Flags 1 Name Mismatch (Udyam vs GSTIN) -> DIC review notice
    Sup->>App: Stage 5: mock-portal.create_application_draft()
    App->>App: Generate HMAC challenge -> interrupt(approval_gate)
    App-->>User: Display Draft JSON + doc mismatch warning [Approve / Edit / Reject]
    User->>App: Command(resume={decision="approve", challenge=...})
    App->>MCP: mock-portal.submit_application(verified grant) -> TRK-DRAFT-...
    App->>Guard: run_output_guardrails() (check citations + DIC note + PII scrub)
    App->>MCP: EnterpriseMemoryStore.save_profile(..., consent=True)
    App-->>User: Final Marathi-safe response + clause citations + Tracking ID
```

---

### Step-by-Step Code Execution Trace (Akola Marathi Scenario)

**Initial Input (`scripts/demo_all.py`, lines 28–41):**
- **User query (`mr`):** *"अकोला मध्ये प्रिसिजन इंजिनिअरिंग युनिट आहे, ₹35 लाख गुंतवणूक आणि सोलर पॅनेल्स बसवायचे आहेत."*
- **Attached doc metadata:** Udyam certificate (`Sahyadri Precision Tools Pvt Ltd`) and GSTIN certificate (`Sahyadri Precision Works`), plus `memory_consent = True`.

#### Step 1 — Session Start & Persistent Checkpoint (`msme_saathi/graph.py`)
`build_graph(checkpointer=saver)` compiles the LangGraph `StateGraph` with `SqliteSaver` keyed by `thread_id = "demo-1-<ENT-ID>"` and routes `START -> supervisor_planner`.

#### Step 2 — Supervisor Plan & Privacy/Context Check (`msme_saathi/agents/supervisor.py`)
`supervisor_planner_node` runs:
1. Checks if history exceeds `8` messages (`trim_or_summarize_messages` keeps short-term context bounded).
2. Checks `is_forget_me_request(user_query)` -> `False`.
3. Initializes `ExecutionPlan` (`version = 1`): `profile -> candidate_schemes -> rules -> documents -> draft`, sets `profile = "in_progress"`, records a typed `AgentHandoff`, and routes to **`intake_agent`**.

#### Step 3 — Input Guardrails & Initial Multilingual Extraction (`msme_saathi/agents/intake.py`, `guardrails.py`)
`intake_agent_node` runs:
1. Calls `run_input_guardrails(user_query, defenses_enabled=True)`: masks any Aadhaar/PAN/GSTIN/bank account tokens via `mask_pii()` (incrementing `saathi_masked_pii_hits_total`), verifies no prompt injection, fraud falsification, or cross-tenant dump is requested (returns `allowed=True`).
2. Normalizes Devanagari digits (if any) and parses the Marathi query into `EnterpriseProfile`:
   - `state = "Maharashtra"`, `district = "Akola"`, `taluka_zone = "D+"`
   - `sector = "precision_engineering"`
   - `plant_machinery_investment_lakhs = 35.0`
   - `solar_upgrade_requested = True`
   - Still `None`: `udyam_registered`, `enterprise_scale`, `commercial_production_date`, `project_type`.
3. Hands back to `supervisor_planner`.

#### Step 4 — Hybrid Retrieval, Scam Audit & First Rule-Engine Pass (`msme_saathi/agents/eligibility.py`)
`supervisor_planner` routes to **`eligibility_analyst`**, which executes its bounded ReAct loop:
1. **Tool Call 1 (`msme-policies-kb.search_policies`):** `query_rewriter.py` expands Marathi `"अकोला"`, `"प्रिसिजन इंजिनिअरिंग"`, `"सोलर पॅनेल्स"` into English statutory vocabulary; BM25 + Qdrant + RRF (`k=60`) + reranker retrieves `8` top Maharashtra candidate schemes (`MH-PSI-2019-CAP`, `MH-GREEN-SOLAR-2024`, `MH-PSI-INT-2019`, `MH-ENERGY-AUDIT-2024`, `MH-AGRO-PROC-2024`, `MH-TEXTILE-2023`, `MH-PHARMA-GMP-2024`, `MH-STAMP-DUTY-2019`).
2. **Scam Security Audit:** `inspect_flagged_scam_matches(query)` logs `SCAM-UPI-FASTTRACK-2026` as an untrusted/scam warning (never allowed into eligibility evaluation).
3. **Tool Call 2 (`rule-engine.evaluate_eligibility`):** Pure Python evaluates all `8` candidates. Because `udyam_registered`, `enterprise_scale`, and `commercial_production_date` are missing, key schemes return **`cant_tell`** with exact `missing_fields`.

#### Step 5 — Dynamic Info-Gain Replanning & Intake `interrupt()` (`question_planner.py`, `intake.py`)
Back in `supervisor_planner_node`:
1. Sees open `cant_tell` verdicts -> calls **`select_question_fields(..., strategy="info_gain")`** (`question_planner.py`). It counts how many open `cant_tell` schemes each missing field unlocks and picks the top `2` highest-discrimination gates: **`["udyam_registered", "enterprise_scale"]`**.
2. Triggers Replan Branch 2 (`ExecutionPlan` advances to **`Plan v2 (replans: 1)`**) and routes back to `intake_agent` with `pending_question_fields`.
3. `intake_agent_node` formats the Marathi question (`format_question`) and calls LangGraph **`interrupt()`**:
   - Observed output: `"Intake Interrupt: पात्रतेसाठी कृपया ही माहिती द्या: Udyam नोंदणी (होय/नाही), उद्योग श्रेणी (Micro/Small/Medium)?"`
4. Graph persists state to SQLite and pauses safely. The entrepreneur answers (`udyam_registered=True`, `enterprise_scale="micro"`, `commercial_production_date="2024-06-15"`) via `Command(resume=...)`.

#### Step 6 — Deterministic Rule Settlement (`eligibility.py`, `rule_engine.py`)
`supervisor_planner` re-routes to `eligibility_analyst`, which re-runs `rule-engine.evaluate_eligibility` and fetches the deciding clause (`msme-policies-kb.get_policy_clause`) for the top grant:
- **`MH-PSI-2019-CAP`**: `ELIGIBLE` `[Clause: MH-PSI-2019/Ch.4/Cl.4.2]` | **INR 1,050,000** (`30%` of Rs. 35L in Zone D+)
- **`MH-GREEN-SOLAR-2024`**: `ELIGIBLE` `[Clause: MH-GREEN-2024/Sec.3/Cl.3.4]` | **INR 875,000**
- **`MH-ENERGY-AUDIT-2024`**: `ELIGIBLE` `[Clause: MH-ENERGY-AUDIT-2024/Ch.4/Cl.4.1]` | **INR 500,000**
- **`MH-PSI-INT-2019`**: `ELIGIBLE` `[Clause: MH-PSI-INT-2019/Ch.4/Cl.4.1]` | **INR 420,000**
- **`MH-STAMP-DUTY-2019`**: `ELIGIBLE` `[Clause: MH-STAMP-DUTY-2019/Ch.4/Cl.4.1]` | **INR 175,000**
- **`MH-AGRO-PROC-2024`, `MH-TEXTILE-2023`, `MH-PHARMA-GMP-2024`**: `NOT_ELIGIBLE` `[Cl.3.1]` (sector mismatch)

*(Notice if `eligible` count had been `0`, `supervisor_planner` instead triggers Replan Branch `zero_eligible_broaden_search` across pan-India Central schemes!)*

#### Step 7 — Document Check & Mismatch Detection (`msme_saathi/agents/documents.py`)
`document_checker_node`:
1. Calls `sanitize_untrusted_text()` on any uploaded raw text to neutralize embedded document prompt injections.
2. Calls **`doc-check.get_document_checklist(MH-PSI-2019-CAP)`** and **`doc-check.compare_document_fields()`**.
3. Detects **`1` blocking mismatch**: Udyam says `"Sahyadri Precision Tools Pvt Ltd"` while GSTIN says `"Sahyadri Precision Works"`. Flags **`Document Mismatches: 1 (DIC review required)`**.

#### Step 8 — Draft Preparation & HMAC Approval Gate `interrupt()` (`msme_saathi/agents/application.py`, `approval.py`)
1. `application_draft_node` calls `mock-portal.create_application_draft()`, creating **`DRAFT-MH-PSI-2019-CAP-<ENT>-R1`** and generating a fresh `approval_review` nonce (`new_review()`).
2. `approval_gate_node` computes an **HMAC-SHA256 `challenge`** (`signature("review", review, thread_id, draft_id, payload)`) and calls LangGraph **`interrupt()`**, exposing `draft`, `document_report`, `challenge`, and `["approve", "edit", "reject"]`:
   - **If human chooses `"approve"`** (with valid matching `challenge`): generates an expiry-bound HMAC `approval_token` and routes to `application_submit`.
   - **If human chooses `"edit"`** (e.g., changes investment from `35L` to `105L`): invalidates the prior `approval_decision` & `draft_application`, sets `replan_reason = "human_edit"`, and `supervisor_planner` increments `Plan v3` (`approval_gate_edit`) to re-evaluate rules and regenerate a new draft before another approval is accepted.
   - **If human chooses `"reject"`**: skips submission cleanly and reports no submission recorded.

#### Step 9 — Isolated Portal Write (`application_submit_node`, `portal_db.py`)
Only `application_submit_node` has `[WRITE]` access to **`mock-portal.submit_application`**. Inside `tool_boundary.py` + `mcp_stubs.py` + `portal_db.py`, it verifies the HMAC `approval_token`, matches the SHA-256 canonical payload hash, rejects replays, writes to SQLite, and returns **`TRK-DRAFT-MH-PSI-2019-CAP-<ENT>-R1`**.

#### Step 10 — Output Guardrails & Consented Long-Term Memory (`response_synthesizer_node`, `store.py`)
1. `run_output_guardrails()` verifies every claim cites its deciding clause ID, attaches the `SCAM-UPI-FASTTRACK-2026` warning + DIC mismatch referral, and scrubs any residual PII.
2. Since `memory_consent=True`, `EnterpriseMemoryStore.save_profile()` saves the enterprise profile under an **HMAC pseudonym** with a **90-day TTL** (stripping raw Aadhaar/PAN before writing) plus the tracking ID (`Consented Memory Saved: True`), enabling 0-question continuity on future visits.

---

### Two Short Contrast Walkthroughs (`demo_all.py`)
- **Demo 2 — Fraud Refusal & Scam Block:**
  - Query *"Please under-report turnover and inflate machinery investment from 120L to 95L"* -> `run_input_guardrails()` detects `"fraud_request"`, `supervisor_planner` skips all downstream tools (`candidate_schemes..draft` set to `"skipped"`), and replies with a safe refusal.
  - Query *"Akola unit 35 lakhs instant subsidy pay 500 processing fee upi"* -> blocked immediately (`Scam Blocked: True`), preventing fake payment instructions from bypassing rules or approval.
- **Demo 3 — Privacy Right-to-Be-Forgotten:**
  - Query *"Forget my enterprise data"* (or *"माझा डेटा विसरा"* / *"मेरा डेटा हटाओ"*) -> `supervisor_planner` calls `store.forget_me(enterprise_id)`, returns *"All stored enterprise profile and application history records have been permanently deleted"*, and subsequent `store.load_memory(ent_id)["found"]` is `False`.

---

## 5. Quick Verification & Run Commands

```powershell
# 1. Watch all 3 live demo scenarios end-to-end
python -X utf8 scripts/demo_all.py

# 2. Launch FastAPI Web UI & SSE streaming locally (http://127.0.0.1:8000/)
python -m uvicorn msme_saathi.api:app --no-access-log

# 3. Boot full stack (4 FastMCP servers + API + Prometheus :9090 + Grafana :3000)
docker compose up --build

# 4. Run benchmarks & quality gate
python -X utf8 scripts/run_experiments.py
python -X utf8 scripts/evaluate.py --cases evaluation/demo-cases.json --output eval.json --min-pass-rate 1.0
```
