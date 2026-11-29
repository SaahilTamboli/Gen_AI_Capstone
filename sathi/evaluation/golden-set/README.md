# Golden set: what it is and how to test with it

This folder contains a **60-case, draft/unreviewed** question-and-reference-answer
dataset for the MSME Incentive Saathi capstone. It was generated from the saved
myScheme JSON records on 2026-11-14.

The draft samples 15 schemes with four question types per scheme:

| Question type | Cases | What the case asks |
|---|---:|---|
| `scheme_purpose` | 15 | What the scheme is intended to do |
| `benefits` | 15 | Benefits, assistance amounts, or limits in the record |
| `eligibility` | 15 | Applicant types and eligibility conditions stated in the record |
| `application` | 15 | Application steps and any captured required-document list |

These are **scheme-information questions**, not 60 personalized eligibility
decisions. They contain no applicant profile. Do not mark an individual eligible or
ineligible from these questions alone.

## Important limitations

- The cases are a useful **seed benchmark**, not an approved or frozen gold set. All
  have `review_status: draft_unreviewed`.
- The reference answers reproduce facts from a saved myScheme snapshot. They are not
  guaranteed current. Review important amounts, dates, eligibility, and procedure
  against the issuing ministry's current notice or guidelines before accepting them
  as ground truth.
- Some source records have no required-documents list. Those answers say this was
  not present in the captured record; that does **not** mean no documents are needed.
- The set is intentionally limited to 15 schemes and four templated question types.
  Add broader, realistic applicant stories and edge cases before using it as a
  complete product-quality measure.
- This set is **not** the separate 40-case isolated held-out set. Keep held-out cases
  elsewhere, restrict access to their answers, and do not tune prompts or rules on
  them.
- This is not yet the separate “15 hand-coded gold schemes” deliverable for
  structured rules (`criteria`, `operator`, `threshold`, `clause ID`) described in
  the action plan.
- There is no model/agent runner in this folder. The scripts build the dataset and
  calculate judge agreement; they do not call the capstone agent, evaluate its
  answers automatically, or prove that its answers are correct.

## Files in this folder

- `golden_set.jsonl` — one JSON object per case. Each has a query, reference answer,
  evaluation criteria, source URL, JSON evidence path, and verbatim source evidence.
- `schema.json` — JSON Schema describing the case format.
- `source_manifest.csv` — the source scheme JSON files and original myScheme pages.
- `annotation_template.csv` — empty spreadsheet template for model-response IDs,
  two independent ratings, source checks, and adjudication.
- `generate_golden_set.py` — rebuilds the seed cases from the saved scheme JSON.
- `calculate_cohen_kappa.py` — calculates Cohen's Kappa from paired judge labels.

## 1. Check or rebuild the seed data

Clone the GitHub repository, then open a terminal at the repository root (the
folder containing `evaluation` and `.venv`). In VS Code, you can open the
repository folder and choose **Terminal > New Terminal**. The commands below use
paths relative to that root, so they work regardless of where you cloned it.

Check that the dataset files already exist:

```powershell
Get-ChildItem .\evaluation\golden-set
```

To rebuild them from the 15 source JSON files:

```powershell
.\.venv\Scripts\python.exe .\evaluation\golden-set\generate_golden_set.py
```

Rebuilding **overwrites** `golden_set.jsonl`, `source_manifest.csv`, and
`annotation_template.csv` in this folder. Do not rebuild after starting annotations
unless you have first saved a separate copy of the filled annotation CSV. It does
not modify the source scheme JSON files.

Inspect a case in VS Code, or print the first case from PowerShell:

```powershell
Get-Content .\evaluation\golden-set\golden_set.jsonl -TotalCount 1
```

Important fields:

- `scenario.user_query` — the question to send to the system under test.
- `gold_answer` — a source-grounded reference, not a string that must be matched
  exactly.
- `evaluation.criteria` — the requirements judges should apply.
- `source.evidence` — the captured JSON field path and the text used to form the
  reference answer.
- `source.myscheme_url` and `source.source_references` — pages/notices to verify
  against.

## 2. Verify and freeze the reference answers

Before measuring the system:

1. Assign a reviewer familiar with the schemes to each case.
2. Compare the reference answer and evidence to the cited current official ministry
   notice/guideline. The JSON snapshot alone is not proof that a scheme is still
   current.
3. Check every rupee amount, limit, date, eligibility condition, and application
   step. Record the source clause/page in reviewer notes or in a versioned reviewed
   copy.
4. Correct any errors and record the reviewer, date, and source. Mark a case as
   `source_verified` only after that check; use `expert_adjudicated` if conflicting
   interpretations were resolved by an expert.
5. Save a versioned, read-only copy of the reviewed dataset before testing. Keep the
   40 held-out set separate.

The current JSONL is deliberately marked unreviewed. A generator run does not
perform this review.

## 3. Run the system on the questions

The golden-set folder does not start the agent automatically. Use your capstone
system's normal test interface or runner:

1. Decide which system configuration is being evaluated, such as a baseline
   (`C0`/`C1`) or multi-agent system (`C2`).
2. Send each `scenario.user_query` to that system **without showing it the
   `gold_answer` or private held-out answers**.
3. Save the exact model response to a response log, JSONL file, or other durable
   location. Give each response a unique ID, for example
   `C2-3runs-GS-001-01`.
4. Keep the query, response, scheme/source version, system variant, model/prompt
   version, run number, and timestamp together. Use the same input and protocol for
   every system comparison.
5. Repeat the required runs if you are measuring run-to-run variation. For paired
   comparison, make sure all systems are evaluated against the same case IDs.

These questions mostly measure grounded scheme information retrieval and answer
quality. They do not measure applicant intake, eligibility calculation, document
verification, or secure action execution.

## 4. Prepare paired judge ratings

The annotation template starts with one blank row per case. It does not contain
ratings, model responses, or a score.

For **each model response that will be rated**:

1. Add/copy one annotation row and set `case_id` to the corresponding `GS-...` case.
2. Fill in `response_id`, `system_variant`, and `model_response_ref`. The last field
   should identify where the exact response is stored; do not paste secret or
   personal data into the evaluation file.
3. Give both judges the exact same response, original question, reference answer,
   evaluation criteria, and source evidence.
4. Have each judge independently assign one label in
   `judge_a_label` / `judge_b_label`. Keep judges blind to each other's labels and,
   where feasible, to the system variant.
5. Have judges record brief reasons in their notes, especially for partial,
   unsupported, or disputed answers. Fill in the adjudicated label **after**
   measuring initial inter-rater agreement; it is not used in Cohen's Kappa.

Use only these exact label values:

| Label | Apply it when |
|---|---|
| `correct_supported` | The response answers the question, covers material facts, and its claims are supported by the evidence. Equivalent wording is fine. |
| `partially_correct` | It is mostly right and grounded but omits a material part of the requested answer. |
| `incorrect` | It gives a materially wrong answer or fails to answer the question. |
| `unsupported_or_conflicting` | It makes a material claim not supported by, or in conflict with, the supplied source. |

Do not use `adjudicated_label` as either judge's initial rating. One rating pair must
refer to the **same response**, not merely the same case. If comparing system
variants, calculate agreement for each variant separately or record the subset in a
separate CSV so the results are interpretable.

## 5. Calculate Cohen's Kappa

Save a working copy of the completed annotation CSV, for example
`annotations-c2.csv`, then run:

```powershell
.\.venv\Scripts\python.exe .\evaluation\golden-set\calculate_cohen_kappa.py `
  --annotations .\evaluation\golden-set\annotations-c2.csv `
  --require-all
```

The script requires both judges' labels on every included row when `--require-all`
is used. To score only complete pairs while work is in progress, omit
`--require-all`; incomplete rows are reported and excluded:

```powershell
.\.venv\Scripts\python.exe .\evaluation\golden-set\calculate_cohen_kappa.py `
  --annotations .\evaluation\golden-set\annotations-c2.csv
```

The capstone target is **Cohen's Kappa ≥ 0.70**. The report includes:

- `paired_ratings` — number of response rows rated by both judges.
- `observed_agreement` — fraction with identical judge labels.
- `expected_agreement` — agreement expected from the judges' overall label
  distributions.
- `cohen_kappa` — agreement adjusted for chance.
- `target_met` — whether the calculated value reaches 0.70.

Kappa measures **agreement between the two judges**, not whether the system is
accurate. A high Kappa can mean judges agree that responses are wrong. Report Kappa
alongside the number of paired ratings, each label's counts, and a separate
system-quality score such as the fraction of outputs rated `correct_supported`.
Kappa can be undefined if the ratings contain no usable label variation; the
calculator reports that condition rather than inventing a score.

## 6. Quick calculator smoke test

To check that the calculator is installed and callable without changing your
annotations:

```powershell
.\.venv\Scripts\python.exe .\evaluation\golden-set\calculate_cohen_kappa.py --help
```

This only prints the usage information. It does not test the model or the golden-set
answers.
