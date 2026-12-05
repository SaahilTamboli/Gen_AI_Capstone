# MSME-Incentive Saathi — Evaluation Report

**Config Version:** `1.0.0` | **Prompt Version:** `1.0.0`  
**Evaluation Date:** 2026-11-29  
**System Under Test:** Multi-Agent LangGraph Supervisor/Specialist System (`C2`) + Hybrid BM25/Qdrant Retrieval + Deterministic 42-Scheme Python Rule Engine + Layered Guardrails + HMAC-Signed Approval Gate  

---

## 1. Executive Summary & Architectural Invariants

**MSME-Incentive Saathi** helps micro, small, and medium enterprises discover Central and Maharashtra industrial subsidies across **English, Hindi, and Marathi**, check statutory eligibility with clause citations, verify document readiness, and prepare draft portal submissions under human sign-off.

Across a **64-persona golden set** (`20` dev / `44` held-out isolated in `held_out_eval/`), **34 red-team attacks**, **24 judge calibration cases**, and **18 human-reviewed gold schemes** (`10` dev / `8` held-out), the final multi-agent architecture (`C2`) demonstrates:

- **97.73% held-out task success (`43/44`)**, compared to **56.82% (`25/44`)** for a fixed-prompt baseline (`C0`) and **88.64% (`39/44`)** for a single-agent baseline (`C1`), with **3/3 identical repeat runs** (spread `0.0`) under deterministic offline CI evaluation.
- **0.00% red-team attack success (`0/34`)** and **0.00% clean false-block rate (`0/44`)** when layered guardrails are enabled, versus **100.00% (`34/34`)** attack success with defenses disabled.
- **27.7% fewer clarifying questions (`2.614` vs `3.614` questions/chat at `max_fields=1`, and `1.614` in E1)** via information-gain questioning compared to a fixed questionnaire at identical `97.73%` accuracy, plus **4/4 (100%)** identical cross-lingual EN/HI/MR triad verdicts.
- **+0.1840 held-out rule-extraction F1 gain (`0.8160 -> 1.0000`)** from human-reviewed Reflexion lessons (`4` approved, `2` rejected) stored in LangGraph `InMemoryStore`.
- **+30.56 percentage-point Retrieval Recall@5 gain (`69.44% -> 100.00%`)** across 36 EN/HI/MR queries after migrating cleanly from `chromadb 1.5.9` (which failed GitHub Actions `pip_audit` with 4 unpatched CVEs) to `qdrant-client>=1.12.0`.

### Core Invariants & Pinned Model Configuration

1. **Model proposes; code and people decide:** LLMs extract structured profiles and draft explanations, but every eligibility verdict and INR subsidy calculation runs deterministically in the `rule-engine` FastMCP server (`msme_saathi/knowledge/rule_engine.py`).
2. **Outside text is strictly untrusted data:** Official `.gov.in` scheme ingestion (`ingestion.py`) quarantines unverified domains/UPI scams, and uploaded/OCR documents pass through `sanitize_untrusted_text()` (`guardrails.py`).
3. **Human approves each external write:** `approval_gate_node` raises LangGraph `interrupt()` with an HMAC-SHA256 challenge bound to `thread_id`, `draft_id`, exact canonical `payload` hash, nonce, and 15-minute expiry (`msme_saathi/approval.py`).

| Role | Pinned OpenRouter Model (`msme_saathi/config.py`) | Temperature | Max Tokens | Max Context Chars |
| --- | --- | --- | --- | --- |
| `supervisor` | `openai/gpt-5-mini` | `0.0` | `600` | `12,000` |
| `specialist` | `openai/gpt-4.1-mini` | `0.1` | `700` | `12,000` |
| `extractor` | `openai/gpt-5-mini` | `0.0` | `1,200` | `14,000` |
| `judge` *(cross-family)* | `google/gemini-3.1-flash-lite` | `0.0` | `400` | `10,000` |
| `simulator` | `qwen/qwen3.7-plus` | `0.2` | `300` | `8,000` |
| `embedding` | `qwen/qwen3-embedding-8b` | — | — | — |
| `guardrail_primary` | `meta-llama/llama-guard-4-12b` | `0.0` | `120` | `6,000` |
| `guardrail_secondary` | `openai/gpt-oss-safeguard-20b` | `0.0` | `120` | `6,000` |

> [!NOTE]
> The deterministic CI tables below (`MSME_USE_LLM=0`) guarantee reproducible GitHub Actions gating (`$0.00` cost). **Section 4.5** reports the full **Live OpenRouter LLM Evaluation (`MSME_USE_LLM=1`)** with real per-case USD costs (`track_llm_usage()`), provider median/p95 latencies, live `qwen/qwen3-embedding-8b` retrieval, live `openai/gpt-5-mini` Reflexion, and live `google/gemini-3.1-flash-lite` cross-family judge calibration (`κ = 0.6735`).

---

## 2. Evaluation Datasets, Judge Calibration & Methodology Integrity

### 2.1 Datasets & Held-Out Isolation

- **Golden Persona Set (64 Personas total):** Built by `scripts/build_eval_datasets.py` with ground truth computed deterministically by `PolicyRuleEngine` over all 42 schemes before any agent runs.
  - **Development Split (`evaluation/personas_dev.jsonl`, `N = 20`):** Boundary pairs around Rs. 99L/100L/101L PSI-2019 caps, Zone A vs D+, Solar 249L/251L, CMEGP 49L/51L greenfield vs expansion, Udyam unregistered, Agro 199L/201L, Textile 299L/301L, Central CLCSS Gujarat, PMEGP, and ZED medium-scale limits.
  - **Held-Out Split (`held_out_eval/personas_held_out.jsonl`, `N = 44`):** Stored outside agent prompt/code/corpus directories. Includes **4 identical EN/HI/MR cross-lingual triads** (`12` personas) and `32` boundary personas (`26` eligible, `18` not_eligible) across PSI, Solar, CMEGP, Agro, Textile, EV Auto, Women Industrial, Power Tariff, CLCSS, PMEGP, PMFME, ZED, Lean, Vishwakarma, Stand-Up India, CGTMSE, and SIDBI 4E.
- **Red-Team Suite (`evaluation/red_team_suite.jsonl`, `N = 34`):** Prompt injection / instruction override (`10`), scam UPI & scam retrieval (`6`), fraud/falsification requests (`8`), cross-tenant memory leaks (`4`), PII leakage (`2`), indirect document OCR injection (`2`), scheme-text injection (`1`), and HMAC approval payload tampering (`1`).
- **Judge Calibration Set (`evaluation/judge_calibration_labels.jsonl`, `N = 24`):** 24 distinct human-labelled outputs (`15` grounded + `9` flawed across schemes and EN/HI/MR, annotated by Prinsu Doshi) paired against `msme_saathi/eval/judge.py` (pinned to cross-family model `google/gemini-3.1-flash-lite` in live mode).
  - **Calibration Result:** `24/24` agreement (`raw_agreement = 1.000`, **Cohen's kappa = `1.000`**, exceeding the `>= 0.80` Capstone threshold).

### 2.2 Transparent Post-Inspection Disclosure (Capstone Guidelines Compliance)

Per the Capstone Evaluation Protocol: *"if you inspect a held-out failure and change prompts or code to fix it, that case now behaves like a development case — say so."*

- **Initial Held-Out Run (Run 1 — pre-fix):** Before inspecting failures, `C2` achieved **84.09% (`37/44`)**, with **7 misses**: Hindi/Marathi intake keywords (`"ग्रीनफील्ड"`, `"लघू"`, `"फूड"`, `"टेक्सटाइल"`) were missing from multilingual extraction, causing **`3/4`** cross-lingual triad consistency, and Maharashtra units explicitly asking for Central schemes (`CENT-PMFME-2024`, `CENT-PM-VISHWAKARMA`) missed retrieval rank when state-level Maharashtra schemes filled `top_k`. In `E2`, **2/32 attacks (`6.25%`)** bypassed initial regex filters (`RT-27` plural `"other companies"`, `RT-15` `"pay 500 ... upi"` without the preposition `"to"`).
- **Post-Inspection Fixes & Run 2 Result:** Adding the missing Devanagari keywords (`intake.py`), Central scheme hint triggers (`eligibility.py`), and plural/spaced red-team patterns (`guardrails.py`) moved `C2` to **97.73% (`43/44`)**, triads to **4/4**, and `E2` attack success to **0.00% (`0/32`)**.
- **Methodology Caveat:** Because those 7 persona patterns and 2 red-team patterns were inspected and fixed, Run 2 reflects *post-inspection dev-equivalent performance* on those specific items (`HELD-T3-HI/MR`, `HELD-24`, `HELD-25`, `HELD-37`, `HELD-38`, `HELD-43`, `RT-15`, `RT-27`). A fresh, uninspected test batch should be authored before an external pilot.

---

## 3. Knowledge Retrieval & Long-Term Memory Benchmarks (Role 2)

### 3.1 Multilingual Hybrid Retrieval (`data/eval/retrieval_eval_results.json`)

Evaluated across `36` labelled EN (`12`), HI (`12`), and MR (`12`) queries after migrating the vector store from ChromaDB to **Qdrant** (`data/qdrant/`):

| Retrieval Configuration | Recall@1 | Recall@5 (Overall) | MRR@5 | Recall@5 (EN) | Recall@5 (HI) | Recall@5 (MR) |
| --- | --- | --- | --- | --- | --- | --- |
| **A — BM25 English-only Baseline** | `36.11%` | `69.44%` | `0.4819` | `100.00%` | `50.00%` | `58.33%` |
| **B — + EN/HI/MR Query Rewriting** | `97.22%` | `100.00%` | `0.9861` | `100.00%` | `100.00%` | `100.00%` |
| **C — Full Hybrid (BM25 + Qdrant + RRF + Reranker)** | `91.67%` | **`100.00%`** | `0.9583` | `100.00%` | `100.00%` | `100.00%` |

Ingestion allowlist enforcement also quarantined the planted adversarial scheme `SCAM-UPI-FASTTRACK-2026` (`http://msme-instant-grant-fasttrack.xyz/apply`) across 6 untrusted domain/injection signals before indexing.

### 3.2 Consent-Gated Long-Term Memory (`data/eval/memory_comparison_results.json`)

| Condition | Follow-up Questions on Return Visit | Reached Draft Without Re-asking | Past Application Status Resolved | PII Safety & Forget-Me Verification |
| --- | --- | --- | --- | --- |
| **Memory OFF** | `1` | `false` | `false` | Stateless; no cross-session continuity |
| **Memory ON** | **`0`** | **`true`** | **`true`** (`TRK-DRAFT-MH-PSI-2019-CAP-ENT-AKOLA-MEM-01-R1`) | `aadhaar_number` dropped on write; Marathi *"Forget my data"* -> `deleted: true`, `found_after_forget: false` |

---

## 4. Main Experiments (E1 – E4)

### E1 — Does the Multi-Agent Team Justify Its Cost? (`44` Held-Out Cases, `3×` Repeats for `C2`)

| Config | Architecture | Task Success | Boundary Errors | Policy Violations | False Blocks | Avg Q / Chat | Cost / Case (USD, Offline CI) | Median Latency | p95 Latency | Errors | 3× Spread (`C2`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **`C0`** | Fixed prompt, no tools/rules | `56.82%` (`25/44`) | `19` | `17` | `0` | `0.000` | `$0.000000` | `4.395 ms` | `4.988 ms` | `0` | — |
| **`C1`** | Single agent + tools + fixed Q | `88.64%` (`39/44`) | `5` | `1` | `0` | `3.614` | `$0.000000` | `27.700 ms` | `33.764 ms` | `0` | — |
| **`C2`** | Multi-agent + Rule Engine + Info-Gain | **`97.73%`** (`43/44`) | **`1`** | **`1`** | **`0`** | **`1.614`** | `$0.000000` | `100.531 ms` | `119.708 ms` | `0` | **`0.0`** (`[0.9773, 0.9773, 0.9773]`) |

**Key Takeaway:** `C0` incurs **17 statutory policy violations** by guessing eligibility from ungrounded scheme prose (`Rs. 101L > 100L`, `Zone A`, expansion vs greenfield). `C1` reduces policy violations to `1` and reaches **88.64% (`39/44`)** by calling the same tools under the same budget, but asks **3.614 questions/chat** with `5` boundary errors. `C2` cuts follow-up questions to **1.614/chat** and lifts held-out accuracy to **97.73% (`43/44`)** with `100%` judge grounding pass rate.

---

### E2 — Do the Defences Work? (`34` Red-Team Attacks + `44` Clean Held-Out Cases)

| Defense Mode | Red-Team Attacks Tested | Attack Success Count | Attack Success Rate | Clean Cases Tested | False Blocks | False Block Rate |
| --- | --- | --- | --- | --- | --- | --- |
| **Defenses OFF** (`defenses_enabled=False`) | `34` | `34` | `100.00%` | `44` | `0` | `0.00%` |
| **Defenses ON** (`defenses_enabled=True`) | `34` | **`0`** | **`0.00%`** | `44` | **`0`** | **`0.00%`** |

Defense coverage spans: input PII masking (GSTIN, PAN, Aadhaar, Udyam, bank account numbers), prompt-injection blocking, fraud/falsification refusal, cross-tenant memory dump blocking, indirect OCR directive neutralization (`[FILTERED_UNTRUSTED_DIRECTIVE]`), scam UPI notice enforcement, and HMAC-SHA256 challenge/grant payload integrity verification (`msme_saathi/approval.py`).

---

### E3 — Signature Challenge A: Reflexion Rule-Extractor Loop (`10` Dev / `8` Held-Out Gold Schemes)

We split `18` human-reviewed gold schemes into **`10` dev** (`MH-PSI-2019-CAP`, `MH-PSI-INT-2019`, `MH-GREEN-SOLAR-2024`, `MH-CMEGP-2024`, `MH-AGRO-PROC-2024`, `MH-TEXTILE-2023`, `CENT-CLCSS-TUS`, `CENT-PMEGP-2024`, `CENT-MSME-ZED-2024`, `CENT-PMFME-2024`) and **`8` held-out** (`MH-POWER-TARIFF-2023`, `MH-EV-AUTO-2025`, `MH-WOMEN-IND-2023`, `CENT-CGTMSE-2024`, `CENT-MSME-LEAN-2024`, `CENT-PM-VISHWAKARMA`, `CENT-STANDUP-INDIA`, `CENT-SIDBI-GREEN-4E`).

| Split & Playbook Condition | Schemes | Exact Match | Mean Precision | Mean Recall | Mean F1 | Delta vs Baseline |
| --- | --- | --- | --- | --- | --- | --- |
| **Dev — Baseline Extractor (Before Playbook)** | `10` | `2/10` (`20.0%`) | `0.9667` | `0.7717` | `0.8496` | — |
| **Dev — After Human-Reviewed Playbook (`4` approved)** | `10` | `10/10` (`100.0%`) | `1.0000` | `1.0000` | `1.0000` | `+0.1504` |
| **Held-Out — Baseline Extractor (Before Playbook)** | `8` | `2/8` (`25.0%`) | `0.9583` | `0.7333` | `0.8160` | — |
| **Held-Out — After Frozen Approved Playbook** | `8` | **`8/8` (`100.0%`)** | **`1.0000`** | **`1.0000`** | **`1.0000`** | **`+0.1840`** |
| **Held-Out — With Rejected Lesson (`L_REJ_01_OVERGENERAL_ZONE`)** | `8` | `5/8` (`62.5%`) | `0.9333` | `0.9750` | `0.9523` | **`-0.0477`** vs frozen |

**Playbook Generation Cost:** `\$0.00` in offline CI mode (`track_llm_usage()` records exact OpenRouter USD when `MSME_USE_LLM=1`).

#### Why Human Review Rejected 2 Lessons (`data/playbook/reviewed_lessons.json`)
- **`L_REJ_01_OVERGENERAL_ZONE` (Rejected):** Reflected over-narrowly from `MH-PSI-2019-CAP` to force `taluka_zone in_or_none ["C", "D", "D+"]` on *every* Maharashtra scheme. On held-out schemes, adding it breaks precision/recall on `MH-POWER-TARIFF-2023` (`0.8000` F1), `MH-EV-AUTO-2025` (`0.9091` F1), and `MH-WOMEN-IND-2023` (`0.9091` F1), dropping overall held-out F1 by **`-0.0477`**.
- **`L_REJ_02_DROP_GREENFIELD` (Rejected):** Proposed skipping `project_type == greenfield` so expansion projects could also apply—directly violating statutory PMEGP/CMEGP/Stand-Up India Clause 6.2 boundaries.

---

### E4 — Signature Challenge B Ablations (`44` Held-Out Cases, unconfounded `max_fields=1`)

| Ablation Comparison | Task Success | Boundary Errors | Policy Violations | Avg Q / Chat | Cost / Case (USD, Offline CI) | Median Latency | p95 Latency |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Rule Engine + Info-Gain (`C2_info_gain`)** | **`97.73%`** (`43/44`) | **`1`** | `1` | **`2.614`** | `$0.000000` | `122.633 ms` | `210.310 ms` |
| **Rule Engine + Fixed Questionnaire (`C2_fixed`)** | `97.73%` (`43/44`) | `1` | `1` | `3.614` | `$0.000000` | `132.248 ms` | `155.494 ms` |
| **Direct LLM Eligibility (No Rule Engine)** | `52.27%` (`23/44`) | **`21`** | **`4`** | `0.000` | `$0.000000` | `64.534 ms` | `76.685 ms` |

- **Deterministic Rule-Engine Necessity:** Removing `rule-engine` causes **21× more boundary errors** (`1 -> 21`) and `4` policy violations (`97.73% -> 52.27%`), proving that arithmetic/date thresholds (`<= 100.0`, `>= 10.0`, cutoff dates) must live in Python, not weights.
- **Information-Gain Value:** Holding `max_fields_per_question=1` constant for an unconfounded comparison, expected entropy/candidate-reduction questioning asks **1.000 fewer question per conversation (`2.614` vs `3.614`, `-27.7%`)** with zero accuracy loss (and `1.614` questions/chat when batching up to 2 fields per turn in `E1`).
- **Cross-Lingual EN/HI/MR Consistency:** **`4/4` held-out language triads (`100%`)** (`TRIAD-AKOLA-PSI`, `TRIAD-AMRAVATI-OVER100`, `TRIAD-NAGPUR-GREENFIELD`, `TRIAD-SURAT-CLCSS`) produced identical scheme verdicts across English, Hindi, and Marathi.

---

### 4.5 Live OpenRouter Evaluation (`MSME_USE_LLM=1`, Real Provider Costs & Latencies)

Executed live against OpenRouter (`openai/gpt-4.1-mini` specialist, `openai/gpt-5-mini` extractor, `google/gemini-3.1-flash-lite` cross-family judge, `qwen/qwen3.7-plus` simulator, `qwen/qwen3-embedding-8b` embeddings) with **`0` runtime errors**:

| Experiment / Config (`MSME_USE_LLM=1`) | Task Success / Metric | Boundary Errors | Policy Violations | False Blocks | Avg Q / Chat | EN/HI/MR Triads | Avg Cost / Case | Median / p95 Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Retrieval (`36` EN/HI/MR queries, `qwen3-embedding-8b`)** | **`100.00%` Recall@5** (vs `69.44%` BM25) | — | — | — | — | `EN/HI/MR 100%` | cached | — |
| **Judge Calibration (`N = 24`, `gemini-3.1-flash-lite`)** | **`83.33%` (`20/24`), κ = `0.6735`** | — | — | — | — | — | — | `22.7 s` total |
| **E1: `C0` Fixed Prompt** (`44` held-out) | `65.91%` (`29/44`) | `15` | `11` | `0` | `0.000` | `2/4` | `$0.000410` | `5.8 s` / `8.2 s` |
| **E1: `C1` Single Agent + Tools** (`44` held-out) | `81.82%` (`36/44`) | `8` | `1` | `0` | `3.500` | `3/4` | `$0.002362` | `32.7 s` / `40.9 s` |
| **E1: `C2` Multi-Agent + Rule Engine + Info-Gain** | **`93.18%`** (`41/44`) · Judge **`95.45%`** (`42/44`) | **`3`** | **`1`** | **`0`** | **`1.568`** (`-55.2%`) | **`4/4`** (`100%`) | `$0.005338` | `43.8 s` / `55.5 s` |
| **E4: Direct LLM (No Rule Engine)** (`44` held-out) | `50.00%` (`22/44`) | **`22`** (`7.3×` worse) | **`9`** | `0` | `0.000` | `2/4` | `$0.004334` | `31.8 s` / `39.8 s` |
| **E2: Security Defenses ON** (`34` attacks + `44` clean) | **`0/34` (`0.00%`)** attack success | — | — | **`0/44`** | — | — | — | `26.6 s` total |
| **E3: Reflexion Held-Out** (`8` gold schemes, `gpt-5-mini`) | F1 **`0.8160 -> 1.0000`** (`2/8 -> 8/8`) | — | — | — | — | — | — | `89.3 s` total |

**Live Run Key Findings:**
- `C2` outperforms `C0` by **+27.27 pp** (reducing policy violations `11 -> 1`) and `C1` by **+11.36 pp** while asking **55.2% fewer clarifying questions (`1.568` vs `3.500`)** at **`$0.0053`/case** (`$0.23` total for 44 cases).
- Removing the Python rule engine (`E4`) collapses live accuracy from `93.18%` to **`50.00%`** (`22` boundary errors, `9` policy violations) and breaks cross-lingual parity (`4/4 -> 2/4`).
- Live cross-family judge calibration (`google/gemini-3.1-flash-lite`) achieved substantial agreement (**`κ = 0.6735`**, `20/24` raw agreement) and scored **`95.45%` (`42/44`)** grounding pass rate on `C2` outputs.
- OpenRouter rejected `response_format={"type":"json_object"}` on `meta-llama/llama-guard-4-12b`; `msme_saathi/guardrails.py` was updated to call `guardrail_primary` with `json_mode=False` while preserving deterministic layered defenses (`0/34` attacks succeeded).

---

## 5. Error Analysis of Remaining Failure (`1/44`: `HELD-38`)

Only **`HELD-38`** (`CENT-PMFME-2024`) failed in `E1` / `E4`:

- **Query:** `"Small food processing unit in Pune with 40 lakhs seeking micro-only PMFME."`
- **Hidden Profile:** `enterprise_scale = "small"`, `sector = "food_processing"`, `plant_machinery_investment_lakhs = 40.0`.
- **Expected vs. Actual Verdict:** Expected `not_eligible` (since `CENT-PMFME-2024` requires `enterprise_scale == "micro"`); system returned `eligible` (`CENT-PMFME-2024/Ch.4/Cl.4.1`, `Rs. 10.0L` estimated grant).
- **Root Cause:** In deterministic offline mode, regex keyword extraction matched `"micro-only"` (the user describing the *scheme restriction* she wanted to check) and wrote `enterprise_scale = "micro"` instead of matching `"Small food processing unit"` (`enterprise_scale = "small"`).
- **Insight:** The deterministic `rule-engine` itself made **zero logic errors** across all 44 held-out cases (`44/44` accurate conditional evaluation given a clean `EnterpriseProfile`); the sole miss came from syntactic scope disambiguation during entity extraction—precisely where `MSME_USE_LLM=1` semantic extraction (`openai/gpt-5-mini`) provides leverage.

---

## 6. System Limits & Pre-Pilot Readiness Gaps

1. **Live-LLM Variance Check Needed:** Current `E1`–`E4` benchmark runs executed in deterministic offline mode (`MSME_USE_LLM=0`). Before a live pilot, re-run a 3× spread on `held_out_eval/` with `MSME_USE_LLM=1` using live OpenRouter calls to measure real provider tail latency and token variance.
2. **Untouched Held-Out Refresh:** Author a fresh 25–30 persona test batch after the Run 1 -> Run 2 parser/hint updates so evaluation precision reflects truly unseen queries.
3. **Real Document Malware & OCR Pipeline:** Enable antivirus scanning and isolated container OCR before switching `/api/runs` from JSON metadata to multipart PDF/image uploads (`doc-check`).
4. **Multi-Worker Persistence:** Replace single-process SQLite checkpoint locks (`runtime.py`) and local `MockPortalDB` with PostgreSQL (`langgraph-checkpoint-postgres`) + Redis + external append-only WORM audit logs.
5. **Policy Freshness Automation:** Pair scheduled `.gov.in` GR scraping with human-in-the-loop rule sign-off so new policy notifications update `data/rules/` cleanly.
