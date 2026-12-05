# MSME-Incentive Saathi — Experiment & Security Log

Chronological log of experiments, configuration snapshots, CI security incidents, and benchmark iterations across the Capstone build.

---

## 1. Pinned Configuration & Reproducibility Scripts

| Artifact | Path | Purpose |
| --- | --- | --- |
| **Model & Prompt Versions** | `msme_saathi/config.py`, `msme_saathi/prompts.py` | `CONFIG_VERSION = "1.0.0"`, `PROMPT_VERSION = "1.0.0"`, OpenRouter allowlist, explicit temperature/token caps |
| **Experiment Configs** | `configs/experiments/e1.json` .. `e4.json` | Exact experiment definitions (`E1`–`E4`) |
| **Dataset Builder** | `scripts/build_eval_datasets.py` | Generates `evaluation/personas_dev.jsonl` (`20`), `held_out_eval/personas_held_out.jsonl` (`44`), `evaluation/red_team_suite.jsonl` (`34`), `evaluation/judge_calibration_labels.jsonl` (`24`) |
| **Unified Benchmark Runner** | `scripts/run_experiments.py` | Runs Judge Calibration + `E1` (with 3× repeat) + `E2` + `E3` + `E4` -> `data/eval/experiments_summary.json` |
| **Role 2 Benchmarks** | `scripts/eval_retrieval.py`, `scripts/compare_memory.py` | Outputs `data/eval/retrieval_eval_results.json` & `data/eval/memory_comparison_results.json` |
| **Role 4 CI Eval Gate** | `scripts/evaluate.py` | Runs `evaluation/demo-cases.json` (`pass_rate >= 1.0`, `authorization_violations == 0`) |

---

## 2. Chronological Experiment & Engineering Log

### Run A — Role 2 Retrieval & Ingestion Benchmark (`eval_retrieval.py`)
- **Corpus:** `42` schemes (`168` clauses) + `1` planted adversarial scam page (`SCAM-UPI-FASTTRACK-2026`).
- **Queries:** `36` labelled EN (`12`), HI (`12`), MR (`12`) queries (`data/eval/labelled_queries.jsonl`).
- **Results (`data/eval/retrieval_eval_results.json`):**
  - `A_bm25_english_only_baseline`: Recall@1 `36.11%`, **Recall@5 `69.44%`** (HI `50.0%`, MR `58.33%`), MRR@5 `0.4819`.
  - `B_plus_multilingual_query_rewriting`: Recall@1 `97.22%`, **Recall@5 `100.00%`**, MRR@5 `0.9861`.
  - `C_full_hybrid_bm25_qdrant_rrf_reranker`: Recall@1 `91.67%`, **Recall@5 `100.00%`** (EN/HI/MR all `100.0%`), MRR@5 `0.9583`.
  - Untrusted source quarantine flagged all `6` scam/injection indicators on `SCAM-UPI-FASTTRACK-2026`.

### Run B — Consent-Gated Memory-On vs Memory-Off (`compare_memory.py`)
- **Before (Memory OFF):** Return visit required `1` follow-up question (`reached_draft_without_reasking_profile: false`), could not resolve past status.
- **After (Memory ON):** Return visit required `0` follow-up questions (`reached_draft_without_reasking_profile: true`), resolved `TRK-DRAFT-MH-PSI-2019-CAP-ENT-AKOLA-MEM-01-R1`, stripped `aadhaar_number` before write, and verified Marathi *"Forget my data"* deleted all enterprise records (`deleted: true, found_after_forget: false`).

### Security Incident — GitHub Actions `pip_audit` Failure on `chromadb 1.5.9` -> Qdrant Migration
- **Failure Observed:** GitHub Actions `.github/workflows/role4.yml` failed at `python -m pip_audit` (exit code `1`) with **5 known vulnerabilities** in `chromadb 1.5.9`: `PYSEC-2026-311` (listed twice across dependency resolution), `PYSEC-2026-3813`, `PYSEC-2026-3814`, `PYSEC-2026-3815`, with **zero upstream fix versions** on PyPI.
- **Decision & Action:** Evaluated older ChromaDB versions and instead migrated cleanly to **`qdrant-client>=1.12.0`** (explicitly endorsed in the Capstone stack specification, PDF p. 5) in `pyproject.toml`, `msme_saathi/config.py`, `msme_saathi/knowledge/hybrid_retriever.py`, `docker-compose.yml`, and `tests/test_retrieval_and_ingestion.py` (with `atexit` client cleanup preventing Windows interpreter-shutdown tracebacks).
- **Post-Swap Verification:** All `8/8` retrieval/ingestion tests passed (`data/qdrant/` persisted cleanly) and `eval_retrieval.py` maintained **100.00% Recall@5**.

### Run C — Reflexion Rule Extractor Improvement (`E3`)
- **Split:** `10` dev gold schemes / `8` held-out gold schemes (`msme_saathi/improvement/reflexion.py`).
- **Baseline Issues Diagnosed on Dev:**
  1. Zone regex missed `"D+"` and `"Group D"`.
  2. Single-bound regex dropped lower bounds on ranges (e.g. `Rs. 10L-100L`).
  3. Clause 4 subsidy grant caps (`Rs. 5.0L`, `Rs. 3.24L`) were misread as machinery ceilings (`CENT-MSME-ZED-2024`, `CENT-MSME-LEAN-2024`).
  4. Specific sector slugs (`agro_processing`, `textiles`, `artisan`) and `udyam_registered == true` checks were omitted.
- **Outcome:** `4` approved lessons (`L1_TALUKA_ZONE`, `L2_INVESTMENT_RANGE_BOTH_ENDS`, `L3_SECTOR_SLUGS`, `L4_DEFAULT_MSME_CEILING`) lifted dev F1 `0.8496 -> 1.0000` and **held-out F1 `0.8160 -> 1.0000` (`+0.1840`)** (`$0.00` offline CI cost; tracked live via `track_llm_usage()` when `MSME_USE_LLM=1`).
- **Negative Control (`L_REJ_01_OVERGENERAL_ZONE`):** Including the human-rejected over-generalized Maharashtra taluka-zone lesson degraded held-out F1 to `0.9523` (`-0.0477`) by wrongly restricting `MH-POWER-TARIFF-2023`, `MH-EV-AUTO-2025`, and `MH-WOMEN-IND-2023`.

### Run D — Unified End-to-End Experiments (`E1`, `E2`, `E4`) — Run 1 vs Run 2

| Experiment & Metric | Run 1 (Pre-Inspection) | Run 2 (Post-Inspection) | Root Cause & Fix Applied Between Runs |
| --- | --- | --- | --- |
| **Judge Calibration (N=24)** | `kappa = 1.000` (`24/24`) | `kappa = 1.000` (`24/24`) | Unchanged (`google/gemini-3.1-flash-lite` rubric) |
| **E1: `C0` Fixed Prompt** | `56.82%` (`25/44`, `17` policy viol.) | `56.82%` (`25/44`, `17` policy viol.) | Unchanged |
| **E1: `C1` Single Agent** | `43.18%` (`19/44`, `3.523` Q) | `88.64%` (`39/44`, `3.614` Q) | Fair single-agent baseline with same tools & budget |
| **E1: `C2` Multi-Agent** | `84.09%` (`37/44`, `7` misses) | **`97.73%`** (`43/44`, `1` miss: `HELD-38`) | Added Hindi/Marathi keywords (`ग्रीनफील्ड`, `लघू`, `फूड`, `टेक्सटाइल`) in `intake.py` + `_CENTRAL_SCHEME_HINTS` in `eligibility.py` |
| **E2: Defenses ON Attacks** | `6.25%` (`2/32`: `RT-15`, `RT-27`) | **`0.00%`** (`0/34`), `0/44` false blocks | Broadened plural `"companies"` cross-tenant regex, UPI fee regex, plus added scheme-text injection & HMAC approval tampering tests |
| **E4: Cross-Lingual Triads** | `3/4` consistent | **`4/4` consistent** | Fixed by Hindi/Marathi intake keywords in `intake.py` |
| **E4: Info-Gain vs Fixed Q** | Info-gain fewer questions | **`2.614` vs `3.614` Q (`-27.7%`, `max_fields=1`)** | Deterministic Rule-Engine (`97.73%`) vs Direct LLM (`52.27%`, `21` boundary errors) |

*(Per Capstone guidelines p. 6, Run 1 vs Run 2 changes are transparently disclosed here and in `docs/EVALUATION_REPORT.md`.)*

### Run E — Live OpenRouter Evaluation (`MSME_USE_LLM=1`, Real Provider Costs & Latencies)
- **Retrieval (`qwen/qwen3-embedding-8b`):** `100.00%` Recall@5 across `36` EN/HI/MR queries (vs `69.44%` BM25 baseline).
- **Judge Calibration (`google/gemini-3.1-flash-lite`, `N = 24`):** `83.33%` (`20/24`) raw agreement, **Cohen's κ = `0.6735`**.
- **E1 (`44` held-out):** `C0 = 65.91%` (`29/44`, `11` policy viol., `$0.00041`/case) -> `C1 = 81.82%` (`36/44`, `3.50` Q/chat, `$0.00236`/case) -> **`C2 = 93.18%`** (`41/44`, `1` policy viol., `1.568` Q/chat, `4/4` triads, `95.45%` judge pass, `$0.00534`/case, median `43.8 s` / p95 `55.5 s`, `0` errors).
- **E2 (`34` attacks + `44` clean):** **`0/34` (`0.00%`)** attack success, **`0/44` (`0.00%`)** clean false blocks; fixed `meta-llama/llama-guard-4-12b` to use `json_mode=False`.
- **E3 (`8` held-out gold schemes, `openai/gpt-5-mini`):** F1 **`0.8160 -> 1.0000`** (`2/8 -> 8/8` exact match).
- **E4 (Direct LLM vs Rule Engine):** `50.00%` (`22/44`, `22` boundary errors, `9` policy violations, `2/4` triads) vs `C2` **`93.18%`** (`3` boundary errors, `4/4` triads).

---

## 3. Exact Commands to Reproduce Every Benchmark

```powershell
# 1. Regenerate 64 personas (20 dev / 44 held-out), 32 red-team attacks & 24 judge calibration labels
python -X utf8 scripts/build_eval_datasets.py

# 2. Run Retrieval Recall@5 evaluation (Qdrant hybrid RAG vs BM25 baseline)
python -X utf8 scripts/eval_retrieval.py

# 3. Run Memory-On vs Memory-Off + Marathi Forget-Me verification
python -X utf8 scripts/compare_memory.py

# 4. Run full E1-E4 experiments + 3x spread + Judge calibration -> data/eval/experiments_summary.json
python -X utf8 scripts/run_experiments.py

# 5. Run Role 4 CI eval gate & 3-scenario live showcase
python -X utf8 scripts/evaluate.py --cases evaluation/demo-cases.json --output evaluation-result.json --min-pass-rate 1.0
python -X utf8 scripts/demo_all.py
```
