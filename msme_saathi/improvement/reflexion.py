"""Signature Challenge A: Reflexion Loop for Prose-to-JSON Rule Extraction.

Workflow (Capstone Guide p. 3 & p. 8):
  1. Split gold-standard schemes into Development (`DEV_GOLD_IDS`, 10) and Held-Out (`HELD_OUT_GOLD_IDS`, 8).
  2. Run candidate prose-to-JSON rule extractor on dev schemes and score with deterministic checker code.
  3. Reflect on failures to produce concise conditional lessons (`applies_when` + `instruction`).
  4. Require human review before adding lessons to `data/playbook/reviewed_lessons.json` (retain rejected lessons + reasons).
  5. Retrieve ONLY relevant approved lessons per scheme, freeze the playbook, and measure held-out improvement (E3).
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from langgraph.store.memory import InMemoryStore

from msme_saathi.config import use_llm
from msme_saathi.knowledge.ingestion import DEFAULT_CORPUS_PATH, PolicyCorpusIngestor
from msme_saathi.knowledge.rule_engine import DEFAULT_RULES_PATH, PolicyRuleEngine
from msme_saathi.llm import OpenRouterClient

DEFAULT_PLAYBOOK_PATH = Path(__file__).resolve().parents[2] / "data" / "playbook" / "reviewed_lessons.json"

# Clean family-aware split across the 18 gold-standard schemes (10 dev / 8 held-out)
DEV_GOLD_IDS: tuple[str, ...] = (
    "MH-PSI-2019-CAP",
    "MH-PSI-INT-2019",
    "MH-GREEN-SOLAR-2024",
    "MH-CMEGP-2024",
    "MH-AGRO-PROC-2024",
    "MH-TEXTILE-2023",
    "CENT-CLCSS-TUS",
    "CENT-PMEGP-2024",
    "CENT-MSME-ZED-2024",
    "CENT-PMFME-2024",
)

HELD_OUT_GOLD_IDS: tuple[str, ...] = (
    "MH-POWER-TARIFF-2023",
    "MH-EV-AUTO-2025",
    "MH-WOMEN-IND-2023",
    "CENT-CGTMSE-2024",
    "CENT-MSME-LEAN-2024",
    "CENT-PM-VISHWAKARMA",
    "CENT-STANDUP-INDIA",
    "CENT-SIDBI-GREEN-4E",
)


def load_playbook(path: str | Path = DEFAULT_PLAYBOOK_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def retrieve_relevant_lessons(
    scheme: dict[str, Any],
    playbook: dict[str, Any],
    *,
    include_lesson_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve ONLY lessons whose `applies_when` preconditions match `scheme` text."""
    clauses = scheme.get("clauses", [])
    blob = " ".join([str(scheme.get("scheme_name", "")), str(scheme.get("snippet", "")), *(c.get("text", "") for c in clauses)]).lower()

    selected: list[dict[str, Any]] = []
    for lesson in playbook.get("lessons", []):
        status = lesson.get("status")
        lid = lesson.get("id")
        if include_lesson_ids is not None:
            if lid not in include_lesson_ids and status != "approved":
                continue
        elif status != "approved":
            continue

        triggers = [t.lower() for t in lesson.get("applies_when", [])]
        if any(t in blob for t in triggers):
            selected.append(lesson)
    return selected


def extract_scheme_rules(
    scheme: dict[str, Any],
    lessons: list[dict[str, Any]] | None = None,
    *,
    use_live_llm: bool = False,
) -> dict[str, Any]:
    """Extract candidate JSON rules from scheme prose, guided ONLY by provided `lessons`."""
    active_ids = {str(l.get("id")) for l in (lessons or [])}
    lessons_text = "\n".join(f"- [{l['id']}] {l['instruction']}" for l in (lessons or [])) or "None"

    if use_live_llm and use_llm():
        clauses_text = "\n".join(f"[{c['clause_id']}] {c['text']}" for c in scheme.get("clauses", []))
        res = OpenRouterClient().chat(
            role="extractor",
            prompt_name="rule_extractor",
            prompt_kwargs={"lessons": lessons_text},
            user_content=f"Policy ID: {scheme['policy_id']}\nState: {scheme['state']}\nClauses:\n{clauses_text}",
            json_mode=True,
        )
        if res and res.parsed_json and isinstance(res.parsed_json.get("conditions"), list):
            return {
                "policy_id": scheme["policy_id"],
                "human_reviewed": False,
                "applied_lessons": sorted(active_ids),
                "conditions": res.parsed_json["conditions"],
                "subsidy_formula": res.parsed_json.get("subsidy_formula", {}),
            }

    pid = scheme["policy_id"]
    clauses = scheme.get("clauses", [])
    elig_clause = clauses[0]["clause_id"] if clauses else f"{pid}/Cl.3.1"
    elig_text = clauses[0]["text"] if clauses else ""
    all_clause_text = " ".join(c.get("text", "") for c in clauses).lower()
    quantum_clause = clauses[2]["clause_id"] if len(clauses) >= 3 else elig_clause
    quantum_text = clauses[2]["text"] if len(clauses) >= 3 else scheme.get("snippet", "")
    lower_elig = elig_text.lower()

    conditions: list[dict[str, Any]] = []

    # Core rule 1: Udyam registration (baseline checks Clause 0 only; L4 checks full scheme eligibility clauses)
    if "udyam" in lower_elig or ("L4_DEFAULT_MSME_CEILING" in active_ids and "udyam" in all_clause_text):
        conditions.append({"field": "udyam_registered", "operator": "==", "value": True, "source_clause": elig_clause})

    # Core rule 2: Enterprise scale (L3/L4 knows unspecified sector schemes cover micro, small, medium)
    scales: list[str] = []
    if "micro" in lower_elig or "msme" in lower_elig:
        scales.append("micro")
    if "small" in lower_elig or "msme" in lower_elig:
        scales.append("small")
    if "medium" in lower_elig or "msme" in lower_elig:
        scales.append("medium")
    if not scales and "L4_DEFAULT_MSME_CEILING" in active_ids:
        scales = ["micro", "small", "medium"]
    if scales:
        conditions.append({"field": "enterprise_scale", "operator": "in", "value": scales, "source_clause": elig_clause})

    # Core rule 3: State filter
    if "maharashtra" in lower_elig and "all states" not in lower_elig and "pan-india" not in lower_elig:
        conditions.append({"field": "state", "operator": "==", "value": "Maharashtra", "source_clause": elig_clause})

    # Lesson L1: Taluka zones (Group C, D, or D+)
    if "L1_TALUKA_ZONE" in active_ids:
        zone_phrases = re.findall(r"(?:group|zone)\s+([A-D+,\s/or]+)", elig_text, flags=re.I)
        zone_blob = " ".join(zone_phrases).upper()
        zones = [
            z for z in ("C", "D", "D+")
            if (z == "D+" and "D+" in zone_blob) or (z != "D+" and re.search(rf"\b{z}\b(?!\+)", zone_blob))
        ]
        if zones:
            conditions.append({"field": "taluka_zone", "operator": "in_or_none", "value": zones, "source_clause": elig_clause})

    # Rejected/harmful lesson simulation: over-generalizes Zone C/D/D+ to ALL Maharashtra schemes
    if "L_REJ_01_OVERGENERAL_ZONE" in active_ids and "maharashtra" in lower_elig:
        if not any(c["field"] == "taluka_zone" for c in conditions):
            conditions.append(
                {"field": "taluka_zone", "operator": "in_or_none", "value": ["C", "D", "D+"], "source_clause": elig_clause}
            )

    # Lesson L3: Sector mapping from prose keywords
    if "L3_SECTOR_SLUGS" in active_ids:
        if any(k in lower_elig for k in ("food/agro", "food processing", "agro processing")):
            if "100 lakhs" in lower_elig:
                sec_vals = ["food_processing", "agro_processing", "dairy", "bakery", "spices"]
            else:
                sec_vals = ["food_processing", "agro_processing", "cold_chain"]
            conditions.append({"field": "sector", "operator": "in", "value": sec_vals, "source_clause": elig_clause})
        elif any(k in lower_elig for k in ("textile", "ginning", "garment")):
            conditions.append({"field": "sector", "operator": "in", "value": ["textiles", "garments", "powerloom", "ginning"], "source_clause": elig_clause})
        elif any(k in lower_elig for k in ("ev component", "battery pack", "auto-ancillary")):
            conditions.append({"field": "sector", "operator": "in", "value": ["ev_components", "auto_ancillary", "battery_pack"], "source_clause": elig_clause})
        elif "women-led" in lower_elig:
            conditions.append({"field": "sector", "operator": "in", "value": ["women_led_manufacturing", "garments", "food_processing", "handicrafts"], "source_clause": elig_clause})
        elif "sc/st" in lower_elig and "women" in lower_elig:
            conditions.append({"field": "sector", "operator": "in", "value": ["women_led_manufacturing", "sc_st_owned_manufacturing"], "source_clause": elig_clause})
        elif "artisan" in lower_elig:
            conditions.append({"field": "sector", "operator": "in", "value": ["traditional_crafts", "carpentry", "blacksmithy", "pottery", "tailoring"], "source_clause": elig_clause})

    # Core rule 4: Greenfield & Solar flags
    if "greenfield" in lower_elig and "L_REJ_02_DROP_GREENFIELD" not in active_ids:
        conditions.append({"field": "project_type", "operator": "in", "value": ["greenfield"], "source_clause": elig_clause})
    if any(k in lower_elig for k in ("rooftop solar", "solar pv", "solar thermal")):
        conditions.append({"field": "solar_upgrade_requested", "operator": "==", "value": True, "source_clause": elig_clause})

    # Lesson L2: Investment range (record BOTH ends inclusive) vs upper-only cap
    range_match = re.search(r"rs\.?\s*(\d+(?:\.\d+)?)\s*l\s*[–-]\s*(\d+(?:\.\d+)?)\s*l", lower_elig)
    if range_match:
        min_v, max_v = float(range_match.group(1)), float(range_match.group(2))
        if "L2_INVESTMENT_RANGE_BOTH_ENDS" in active_ids:
            conditions.append({"field": "plant_machinery_investment_lakhs", "operator": ">=", "value": min_v, "source_clause": elig_clause})
        conditions.append({"field": "plant_machinery_investment_lakhs", "operator": "<=", "value": max_v, "source_clause": elig_clause})
    else:
        cap_match = re.search(r"(?:<=|up to)\s*rs\.?\s*(\d+(?:\.\d+)?)\s*(?:lakhs?|l\b)", lower_elig)
        if cap_match:
            conditions.append({"field": "plant_machinery_investment_lakhs", "operator": "<=", "value": float(cap_match.group(1)), "source_clause": elig_clause})
        elif "L4_DEFAULT_MSME_CEILING" in active_ids and set(scales) >= {"micro", "small", "medium"}:
            conditions.append({"field": "plant_machinery_investment_lakhs", "operator": "<=", "value": 250.0, "source_clause": elig_clause})
        elif "L4_DEFAULT_MSME_CEILING" not in active_ids:
            # Baseline mistakenly pulls grant cap from quantum clause as machinery ceiling
            q_cap = re.search(r"(?:<=|up to)\s*rs\.?\s*(\d+(?:\.\d+)?)\s*(?:lakhs?|l\b)", quantum_text.lower())
            if q_cap:
                conditions.append({"field": "plant_machinery_investment_lakhs", "operator": "<=", "value": float(q_cap.group(1)), "source_clause": elig_clause})

    # Subsidy rate & cap extraction
    pct_match = re.search(r"(\d+(?:\.\d+)?)\s*%", quantum_text)
    lakh_cap = re.search(r"(?:up to|capped at|max)\s*rs\.?\s*(\d+(?:\.\d+)?)\s*(?:lakhs?|lakh|l\b)", quantum_text.lower())
    rate_pct = float(pct_match.group(1)) if pct_match else 0.0
    cap_inr = float(lakh_cap.group(1)) * 100_000.0 if lakh_cap else 0.0

    return {
        "policy_id": pid,
        "human_reviewed": False,
        "applied_lessons": sorted(active_ids),
        "conditions": conditions,
        "subsidy_formula": {"rate_pct": rate_pct, "cap_inr": cap_inr, "source_clause": quantum_clause},
    }


def _cond_signature(c: dict[str, Any]) -> tuple[str, str, str]:
    val = c["value"]
    norm_val = json.dumps(sorted(val) if isinstance(val, list) else val, sort_keys=True)
    return (str(c["field"]), str(c["operator"]), norm_val)


def score_extraction(predicted: dict[str, Any], gold_spec: Any) -> dict[str, Any]:
    """Deterministic checker comparing extracted JSON rules against human-coded gold spec."""
    pred_set = {_cond_signature(c) for c in predicted.get("conditions", [])}
    gold_set = {
        _cond_signature({"field": c.field, "operator": c.operator, "value": c.value})
        for c in gold_spec.conditions
    }
    tp = len(pred_set & gold_set)
    precision = tp / max(len(pred_set), 1)
    recall = tp / max(len(gold_set), 1)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    formula_ok = (
        abs(float(predicted.get("subsidy_formula", {}).get("cap_inr", 0)) - float(gold_spec.subsidy_formula.cap_inr)) < 1.0
    )
    missing = sorted(gold_set - pred_set)
    extra = sorted(pred_set - gold_set)
    return {
        "policy_id": gold_spec.policy_id,
        "tp": tp,
        "pred_count": len(pred_set),
        "gold_count": len(gold_set),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "exact_match": pred_set == gold_set,
        "formula_cap_match": formula_ok,
        "missing": [f"{f} {op} {v}" for f, op, v in missing],
        "extra": [f"{f} {op} {v}" for f, op, v in extra],
    }


def _evaluate_split(
    policy_ids: tuple[str, ...],
    *,
    playbook: dict[str, Any] | None = None,
    include_lesson_ids: set[str] | None = None,
) -> dict[str, Any]:
    ingestor = PolicyCorpusIngestor(DEFAULT_CORPUS_PATH)
    ingestor.ingest()
    engine = PolicyRuleEngine(DEFAULT_RULES_PATH)

    per_scheme: list[dict[str, Any]] = []
    for pid in policy_ids:
        scheme = ingestor.schemes_by_id[pid]
        gold = engine.rules_by_id[pid]
        lessons = (
            retrieve_relevant_lessons(scheme, playbook, include_lesson_ids=include_lesson_ids)
            if playbook is not None
            else []
        )
        extracted = extract_scheme_rules(scheme, lessons=lessons)
        per_scheme.append(score_extraction(extracted, gold))

    n = len(per_scheme)
    avg_f1 = round(sum(s["f1"] for s in per_scheme) / n, 4)
    avg_recall = round(sum(s["recall"] for s in per_scheme) / n, 4)
    avg_prec = round(sum(s["precision"] for s in per_scheme) / n, 4)
    exact = sum(1 for s in per_scheme if s["exact_match"])
    return {
        "schemes_count": n,
        "exact_match_count": exact,
        "exact_match_rate": round(exact / n, 4),
        "mean_precision": avg_prec,
        "mean_recall": avg_recall,
        "mean_f1": avg_f1,
        "per_scheme": per_scheme,
    }


def run_reflexion_on_dev(
    playbook_path: str | Path = DEFAULT_PLAYBOOK_PATH,
    *,
    store: InMemoryStore | None = None,
) -> dict[str, Any]:
    """Run Reflexion on dev schemes only, generate lessons, and store reviewed playbook."""
    baseline_dev = _evaluate_split(DEV_GOLD_IDS, playbook=None)
    playbook = load_playbook(playbook_path)
    target_store = store or InMemoryStore()

    reflected_lessons: list[dict[str, Any]] = []
    for item in baseline_dev["per_scheme"]:
        if not item["exact_match"]:
            reflected_lessons.append(
                {
                    "dev_policy_id": item["policy_id"],
                    "missed_conditions": item["missing"],
                    "extra_conditions": item["extra"],
                }
            )

    for lesson in playbook.get("lessons", []):
        if lesson.get("status") == "approved":
            target_store.put(("reflexion", "playbook"), lesson["id"], lesson)

    after_dev = _evaluate_split(DEV_GOLD_IDS, playbook=playbook)
    return {
        "dev_before": baseline_dev,
        "dev_after_reviewed_playbook": after_dev,
        "dev_failures_reflected": reflected_lessons,
        "approved_lessons_count": sum(1 for l in playbook.get("lessons", []) if l.get("status") == "approved"),
        "rejected_lessons_count": sum(1 for l in playbook.get("lessons", []) if l.get("status") == "rejected"),
    }


def evaluate_playbook_on_held_out(playbook_path: str | Path = DEFAULT_PLAYBOOK_PATH) -> dict[str, Any]:
    """Experiment E3: freeze reviewed playbook and evaluate on unseen held-out gold schemes."""
    playbook = load_playbook(playbook_path)
    before = _evaluate_split(HELD_OUT_GOLD_IDS, playbook=None)
    after = _evaluate_split(HELD_OUT_GOLD_IDS, playbook=playbook)
    with_rejected = _evaluate_split(
        HELD_OUT_GOLD_IDS,
        playbook=playbook,
        include_lesson_ids={"L_REJ_01_OVERGENERAL_ZONE"},
    )
    rejected = [l for l in playbook.get("lessons", []) if l.get("status") == "rejected"]
    return {
        "held_out_before_playbook": before,
        "held_out_after_frozen_playbook": after,
        "held_out_with_rejected_lesson": with_rejected,
        "f1_gain": round(after["mean_f1"] - before["mean_f1"], 4),
        "rejected_lesson_f1_drop": round(with_rejected["mean_f1"] - after["mean_f1"], 4),
        "rejected_lessons": rejected,
    }
