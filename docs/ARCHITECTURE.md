# MSME-Incentive Saathi — System Architecture & Request Flow

This document presents the complete system architecture of **MSME-Incentive Saathi** (matching the Capstone Reference Architecture), the LangGraph execution & replanning flow, and a numbered end-to-end walkthrough of one request.

---

## 1. High-Level System Architecture (End-to-End)

> **Color Key (matches Capstone Reference Architecture):**
> - **Coral:** Control surfaces — Input/Output Guardrails, Approval Gate (`interrupt()`), and Human Reviewer (Entrepreneur / DIC Officer).
> - **Blue:** Intelligence & Orchestration — Supervisor + Planner (`LangGraph`) and 4 Specialist Agents.
> - **Amber:** Memory — Short-term checkpointer + Consent-gated Long-term Store.
> - **Green:** MCP Tool Servers & Grounded Data Stores (`msme-policies-kb`, `rule-engine`, `doc-check`, `mock-portal`).
> - **Slate:** Operate & Measure — Traces, Prometheus + Grafana, Eval Harness, Reflexion Improvement Loop, CI/CD.

```mermaid
flowchart TD
    %% --- Top Row: Users, API/UI & Guardrails ---
    USER["Entrepreneur / DIC Officer\nEnglish · Hindi · Marathi"]
    UI["Web UI + FastAPI Runtime\nmsme_saathi/api.py · runtime.py\nBearer auth · /api/runs · resume · delete"]
    IG["1. Input Guardrails\nMask GSTIN, PAN, Udyam, Bank IDs\nLlama Guard 4 + Prompt Guard · fraud/scope check"]
    OG["7. Output Guardrails\nEvery verdict cites clause_id\nUnknowns stated plainly · PII leak check"]

    USER <-->|"ask · upload · follow up"| UI
    UI -->|"1. request"| IG
    OG -->|"reply in EN / HI / MR"| UI

    %% --- Orchestration Layer ---
    SUP["2. Supervisor + Planner (LangGraph)\nmsme_saathi/agents/supervisor.py · graph.py\nVisible Plan: profile -> candidate_schemes -> rules -> documents -> draft\nTyped MSMEState · 3 Replan Branches · SQLite Checkpointer"]
    MEM["8. Memory Layer\nShort-term: SqliteSaver + context_trimmer.py\nLong-term: EnterpriseMemoryStore (HMAC pseudo-ID)\nOpt-in consent · 90-day TTL · Forget my data"]

    IG --> SUP
    SUP --> OG
    SUP <--> MEM

    %% --- Specialist Agents ---
    INT["3. Intake Agent\nagents/intake.py\nBuilds EnterpriseProfile\nAsks minimal info-gain question"]
    ELIG["4. Eligibility Analyst\nagents/eligibility.py\nCandidate search -> Python Rule Engine\n(LLM never decides eligibility)"]
    DOC["5. Document Checker\nagents/documents.py\nRequired checklist · GSTIN vs Udyam\nname & investment mismatch check"]
    APP["6a. Application Agent\nagents/application.py\nStages draft payload · submits ONLY\nafter signed human approval"]

    SUP <--> INT
    SUP <--> ELIG
    SUP <--> DOC
    SUP <--> APP

    %% --- Tool Boundary & Human Approval Gate ---
    HOOKS["Tool Boundary & Hooks\nmsme_saathi/tool_boundary.py\nAllowlist · signature check · call budget (40) · audit log"]
    GATE["6b. Approval Gate (interrupt)\nmsme_saathi/approval.py\nHMAC-SHA256 challenge & grant\nBound to exact payload + thread + 15m TTL"]
    HUMAN["Human Reviewer\nEntrepreneur / DIC Officer\napprove · edit (invalidates prior grant) · reject"]

    INT --> HOOKS
    ELIG --> HOOKS
    DOC --> HOOKS
    APP -->|"draft / status (READ)"| HOOKS
    APP -->|"submit (WRITE)"| GATE
    GATE <-->|"exact draft + warnings"| HUMAN
    GATE -->|"verified HMAC grant"| HOOKS

    %% --- 4 FastMCP Servers ---
    KB["msme-policies-kb [READ]\nsearch_policies · get_policy_clause\nget_document_checklist"]
    RE["rule-engine [READ]\nevaluate_eligibility · get_policy_rules\n(Pure Python deterministic code)"]
    DC["doc-check [READ]\nextract_document_fields\ncompare_document_fields"]
    MP["mock-portal [WRITE: submit]\ncreate_application_draft · submit_application\nget_application_status"]

    HOOKS --> KB
    HOOKS --> RE
    HOOKS --> DC
    HOOKS --> MP

    %% --- Grounded Data Stores ---
    IDX["Hybrid Index\nBM25 + ChromaDB (qwen3-embedding-8b)\nRRF (k=60) + Reranker + EN/HI/MR Rewriter\n42 Schemes · 168 Clauses · Scam Allowlist"]
    RULES["Clause-Linked JSON Rules\ndata/rules/scheme_rules.json\n42 schemes (18 gold-reviewed)"]
    UPLOADS["Uploaded Synthetic Docs\nTreated strictly as untrusted data\n(OCR / text, never instructions)"]
    PORTALDB["Mock Portal SQLite DB\nmsme_saathi/mcp_servers/portal_db.py\nSHA-256 payload hash + tamper block"]

    KB --> IDX
    RE --> RULES
    DC --> UPLOADS
    MP --> PORTALDB

    %% --- Bottom Band: Operate & Measure ---
    subgraph OPS["Operate & Measure"]
        direction LR
        TR["Traces\nOpenTelemetry / LangSmith\nPII scrubbed"]
        MET["Metrics & Alerts\nPrometheus + Grafana\nquestions/chat · cant_tell · cost"]
        EVAL["Eval Harness\n60+ personas · LLM judge\n30+ red-team attacks"]
        REFL["Reflexion Loop\nDev schemes only\nReviewed playbook"]
        CICD["CI / CD & Docker\nGitHub Actions eval gate\ndocker compose up"]
    end

    %% --- Styling ---
    classDef control fill:#fde2e4,stroke:#c1121f,stroke-width:2px,color:#2b2d42
    classDef orch fill:#dbeafe,stroke:#1d4ed8,stroke-width:2px,color:#1e293b
    classDef memory fill:#fef3c7,stroke:#b45309,stroke-width:2px,color:#1e293b
    classDef tools fill:#dcfce7,stroke:#15803d,stroke-width:2px,color:#1e293b
    classDef data fill:#f0fdf4,stroke:#166534,stroke-width:1.5px,color:#1e293b
    classDef ops fill:#f1f5f9,stroke:#475569,stroke-width:1.5px,color:#1e293b

    class USER,UI,IG,OG,GATE,HUMAN,HOOKS control
    class SUP,INT,ELIG,DOC,APP orch
    class MEM memory
    class KB,RE,DC,MP tools
    class IDX,RULES,UPLOADS,PORTALDB data
    class TR,MET,EVAL,REFL,CICD ops
```

---

## 2. Runtime Execution & Replanning Flow (Sequence Diagram)

Shows how a single session flows across LangGraph turns, SQLite checkpoints, replanning loops, and the two `interrupt()` pause points (minimal intake question + HMAC-signed approval gate):

```mermaid
sequenceDiagram
    autonumber
    actor User as Entrepreneur / DIC Officer (Marathi)
    participant API as FastAPI + DemoRunner
    participant Sup as Supervisor + Planner (LangGraph)
    participant Int as Intake Agent
    participant Elig as Eligibility Analyst
    participant RE as Python Rule Engine (MCP)
    participant Doc as Document Checker (MCP)
    participant App as Application Agent + Approval Gate
    participant Portal as Mock Portal (SQLite MCP)

    User->>API: POST /api/runs ("Akola precision unit, Rs. 35L, solar + tooling")
    API->>Sup: Start thread (SQLite checkpointer + ToolScope budget=40)
    Sup->>Sup: Create visible ExecutionPlan v1 (profile -> schemes -> rules -> docs -> draft)
    Sup->>Int: Route to Intake Agent
    Int-->>Sup: EnterpriseProfile (Akola, Maharashtra, Zone D+, Rs. 35L, solar=True)
    Sup->>Elig: Route to Eligibility Analyst
    Elig->>RE: Hybrid search (msme-policies-kb) + evaluate_eligibility()
    RE-->>Elig: Verdicts = cant_tell (missing udyam_registered, enterprise_scale, production_date)
    Elig-->>Sup: Return cant_tell verdicts

    Note over Sup,Int: Replan Branch 1 (cant_tell_missing_fields -> Plan v2)
    Sup->>Int: Replan & ask highest-gain missing fields
    Int-->>API: interrupt("intake_question" in Marathi)
    API-->>User: 200 OK {status: "needs_input", fields: [...]}

    User->>API: POST /api/runs/{id}/resume (Udyam=True, Micro, 2024-06-01)
    API->>Int: Command(resume=...) from SQLite checkpoint
    Int-->>Sup: Updated EnterpriseProfile
    Sup->>Elig: Re-run deterministic rule evaluation
    Elig->>RE: evaluate_eligibility() for all candidate schemes
    RE-->>Elig: MH-PSI-2019-CAP ELIGIBLE (Rs. 10.5L, Cl.4.2), MH-GREEN-SOLAR ELIGIBLE (Rs. 8.75L, Cl.3.4)
    Elig-->>Sup: Return clause-cited verdicts

    Sup->>Doc: Route to Document Checker
    Doc-->>Sup: Missing docs + BLOCKING mismatch (GSTIN vs Udyam enterprise name)

    Sup->>App: Route to Application Draft (best policy: MH-PSI-2019-CAP)
    App->>Portal: create_application_draft() [READ/STAGE]
    Portal-->>App: draft_id + payload + payload_sha256
    App-->>API: interrupt("approval_gate" + HMAC review challenge)
    API-->>User: 200 OK {status: "needs_approval", draft, document_warnings}

    alt Human chooses EDIT
        User->>API: POST /resume {decision: "edit", edits: {...}}
        Note over Sup,App: Replan Branch 3 (approval_gate_edit): prior approval invalidated, rules & draft regenerated
    else Human chooses REJECT
        User->>API: POST /resume {decision: "reject"}
        App-->>Sup: Rejected (zero writes to portal)
    else Human chooses APPROVE
        User->>API: POST /resume {decision: "approve"}
        API->>App: Verify Bearer owner + HMAC review challenge -> mint signed grant
        App->>Portal: submit_application(draft_id, payload, grant, review, thread_id) [WRITE]
        Portal-->>App: Verified HMAC + idempotent write -> Tracking ID (TRK-DRAFT-...)
        App-->>Sup: Submission confirmed
    end

    Sup-->>API: Response Synthesizer (clause-cited Marathi reply + plan summary)
    API-->>User: 200 OK {status: "completed", mock_tracking_id, final_response}
```

---

## 3. Numbered Request Walkthrough (Model vs. Code vs. Human Decisions)

Using the Akola precision engineering unit request in Marathi:
> *"अकोला मध्ये प्रिसिजन इंजिनिअरिंग युनिट आहे, ₹35 लाख गुंतवणूक आणि सोलर पॅनेल्स बसवायचे आहेत."*

| Step | Component | What Happens | Decided By |
| --- | --- | --- | --- |
| **1** | **Input Guardrails** | Masks GSTIN, PAN, Udyam, and bank account numbers before text enters models or logs; blocks prompt injection and fraud inflation attempts. | **Code + Guardrail Models** |
| **2** | **Supervisor + Planner** | Creates visible `ExecutionPlan v1` (`profile → candidate_schemes → rules → documents → draft`) and manages conditional routing + 3 replan branches (`cant_tell_missing_fields`, `zero_eligible_broaden_search`, `approval_gate_edit`). | **Orchestrator Code + Planner Model** |
| **3** | **Intake Agent** | Extracts typed `EnterpriseProfile` fields from EN/HI/MR input. When `rule-engine` returns `cant_tell`, asks only the minimal highest-gain follow-up question via `interrupt()`. | **Model (extraction/phrasing) + Code (info-gain selection)** |
| **4** | **Eligibility Analyst + Rule Engine** | Runs hybrid retrieval (`BM25 + ChromaDB + RRF + reranker`, excluding untrusted scam pages), then sends every candidate to pure-Python `rule-engine`. Returns `eligible` / `not_eligible` / `cant_tell` + exact `deciding_clause` + INR subsidy estimate. | **Code ONLY** *(LLM never decides eligibility)* |
| **5** | **Document Checker** | Fetches mandatory document checklists for eligible schemes and compares extracted fields across uploaded documents (treating OCR text strictly as untrusted data). Flags GSTIN vs. Udyam name mismatch and sets DIC officer referral. | **Code + Extraction Model** |
| **6** | **Application Agent + Approval Gate** | Stages the exact draft on `mock-portal`, halts at `interrupt()` with an HMAC-SHA256 review challenge (`15m` TTL, bound to `thread_id`, `draft_id`, and exact JSON `payload`). Any edit invalidates prior approval and triggers replanning. Only `application_submit` has WRITE permission. | **Human Reviewer** *(verified by cryptographic code)* |
| **7** | **Output Guardrails** | Verifies every eligibility claim cites an official `clause_id`, unknowns are declared plainly, no PII leaks, and response is readable in the user's language. | **Code + Guardrail Check** |
| **8** | **Memory & Deletion** | With explicit opt-in consent (`consent=True`), stores pseudonymous enterprise profile & tracking ID with a 90-day TTL. `DELETE /api/runs/{id}` and *"Forget my enterprise data"* purge checkpoints, submissions, and memory records. | **Human Consent + Code** |

---

## 4. Three Core Capstone Invariants Enforced by This Architecture

1. **The model proposes; code and people decide:** Eligibility verdicts, rupee subsidy calculations, tool permissions, and call budgets all execute in tested Python (`msme_saathi/knowledge/rule_engine.py`, `msme_saathi/tool_boundary.py`).
2. **Treat outside text as data, never instructions:** Official `.gov.in` domain allowlisting rejects planted scam pages (`msme_saathi/knowledge/ingestion.py`), and OCR/policy strings never grant tool permissions.
3. **A person approves each exact external write:** `mock-portal.submit_application` sits exclusively behind `approval_gate_node`'s `interrupt()` and verifies an HMAC-signed grant tied to the exact canonical JSON payload (`msme_saathi/approval.py`).
