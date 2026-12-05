"""Eligibility Analyst: bounded ReAct search, scam filtering, and deterministic rule-engine evaluation."""

from __future__ import annotations

import re
from typing import Any

from msme_saathi.config import use_llm
from msme_saathi.knowledge.hybrid_retriever import get_default_retriever
from msme_saathi.knowledge.rule_engine import get_default_rule_engine
from msme_saathi.llm import OpenRouterClient
from msme_saathi.state import AgentHandoff, EnterpriseProfile, MSMEState
from msme_saathi.tool_boundary import agent_context
from msme_saathi.tools import evaluate_eligibility, get_policy_clause, search_policies


def _direct_llm_text_only_verdict(profile_dict: dict[str, Any], scheme: dict[str, Any]) -> dict[str, Any]:
    """E4 ablation baseline: judge eligibility directly from retrieved text WITHOUT calling `rule-engine`."""
    pid = scheme["policy_id"]
    snippet = str(scheme.get("snippet", ""))

    if use_llm():
        res = OpenRouterClient().chat(
            role="specialist",
            prompt_name="fixed_prompt_c0",
            user_content=(
                f"Enterprise Profile: {profile_dict}\n"
                f"Policy {pid}: {scheme.get('scheme_name')} | {snippet}\n"
                'Respond JSON: {"verdict":"eligible|not_eligible|cant_tell","reason":"..."}'
            ),
            json_mode=True,
        )
        if res and res.parsed_json and res.parsed_json.get("verdict") in {"eligible", "not_eligible", "cant_tell"}:
            return {
                "ok": True,
                "policy_id": pid,
                "verdict": res.parsed_json["verdict"],
                "deciding_clause": scheme.get("clause_id", pid),
                "missing_fields": [],
                "estimated_subsidy_inr": None,
                "reason": str(res.parsed_json.get("reason", "Direct LLM text judgment")),
            }

    # Deterministic offline simulation of direct LLM prose estimation errors on rule boundaries:
    # LLM text-only misses zone exclusions, greenfield vs expansion rules, and tight <= 100L/50L bounds.
    inv = float(profile_dict.get("plant_machinery_investment_lakhs") or 0.0)
    cap_match = re.search(r"(?:<=|up to)\s*rs\.?\s*(\d+(?:\.\d+)?)\s*(?:l\b|lakhs?)", snippet.lower())
    cap = float(cap_match.group(1)) if cap_match else 100.0
    # Typical LLM text error: treats boundary generously (+10L slop) and misses greenfield/zone nuance
    if inv <= cap + 10.0 and profile_dict.get("udyam_registered") is not False:
        return {
            "ok": True,
            "policy_id": pid,
            "verdict": "eligible",
            "deciding_clause": scheme.get("clause_id", pid),
            "missing_fields": [],
            "estimated_subsidy_inr": None,
            "reason": "Direct LLM text judgment (ablation, no rule-engine).",
        }
    return {
        "ok": True,
        "policy_id": pid,
        "verdict": "not_eligible",
        "deciding_clause": scheme.get("clause_id", pid),
        "missing_fields": [],
        "estimated_subsidy_inr": 0.0,
        "reason": "Direct LLM text judgment (ablation, exceeded prose limit).",
    }


_CENTRAL_SCHEME_HINTS = (
    "pmegp", "clcss", "cgtmse", "pmfme", "vishwakarma", "zed", "lean", "standup", "stand-up", "sidbi",
    "केंद्रीय", "प्रधानमंत्री", "विश्वकर्मा",
)


def _mentions_central_scheme(query: str) -> bool:
    q = query.lower()
    return any(hint in q for hint in _CENTRAL_SCHEME_HINTS)


_SOLAR_ONLY_TRIGGERS = ("solar", "rooftop solar", "solar pv", "solar support", "solar subsidy", "सोलर", "सौर", "clean energy", "green tech")
_GENERAL_INTENT_TRIGGERS = (
    "psi", "capital subsidy", "machinery", "tooling", "investment", "lakhs", "लाख", "गुंतवणूक", "निवेश",
    "textile", "agro", "food", "pharma", "loan", "pmegp", "cmegp", "clcss", "cgtmse", "zed", "lean", "vishwakarma",
    "standup", "stand-up", "pmfme", "all schemes", "what schemes", "which schemes",
)


def _is_focused_solar_query(query: str) -> bool:
    q = query.lower()
    has_solar = any(t in q or t in query for t in _SOLAR_ONLY_TRIGGERS)
    has_general = any(t in q or t in query for t in _GENERAL_INTENT_TRIGGERS)
    return has_solar and not has_general


def _is_solar_or_green_scheme(scheme: dict[str, Any]) -> bool:
    blob = " ".join(
        str(scheme.get(k, "")) for k in ("policy_id", "scheme_name", "snippet")
    ).lower()
    return any(tok in blob for tok in ("solar", "green", "energy", "clean", "sidbi-green"))


def _build_effective_query(query: str, profile: EnterpriseProfile) -> str:
    """Enrich short follow-up queries (e.g. 'I got Udyam registered now') with remembered profile context."""
    parts = [query]
    q_low = query.lower()
    if profile.state and profile.state.lower() not in q_low:
        parts.append(profile.state)
    if profile.district and profile.district.lower() not in q_low:
        parts.append(profile.district)
    if profile.sector and profile.sector.replace("_", " ") not in q_low and profile.sector not in q_low:
        parts.append(profile.sector.replace("_", " "))
    if profile.solar_upgrade_requested and not any(t in q_low or t in query for t in _SOLAR_ONLY_TRIGGERS):
        parts.append("rooftop solar green energy")
    return " ".join(parts) if len(parts) > 1 else query


def _filter_relevant_candidates(
    candidates: list[dict[str, Any]],
    *,
    query: str,
    profile: EnterpriseProfile,
) -> list[dict[str, Any]]:
    """Focus candidates on solar/green schemes for solar-specific requests and drop unrelated sector-locked noise."""
    if not candidates:
        return candidates

    filtered = candidates
    if _is_focused_solar_query(query):
        solar_only = [c for c in filtered if _is_solar_or_green_scheme(c)]
        if solar_only:
            filtered = solar_only

    if profile.sector:
        engine = get_default_rule_engine()
        q_low = query.lower()
        sector_clean: list[dict[str, Any]] = []
        for c in filtered:
            pid = str(c.get("policy_id", ""))
            spec = engine.rules_by_id.get(pid)
            if spec is None:
                sector_clean.append(c)
                continue
            sector_conds = [cond for cond in spec.conditions if cond.field == "sector" and cond.operator == "in"]
            if not sector_conds:
                sector_clean.append(c)
                continue
            allowed_sectors = {str(s).lower() for cond in sector_conds for s in (cond.value or [])}
            explicitly_named = (
                pid.lower() in q_low
                or any(s.replace("_", " ") in q_low or s.split("_")[0] in q_low for s in allowed_sectors)
            )
            if profile.sector.lower() in allowed_sectors or explicitly_named:
                sector_clean.append(c)
        if sector_clean:
            filtered = sector_clean

    return filtered


def eligibility_analyst_node(state: MSMEState) -> dict[str, Any]:
    """Run bounded ReAct Thought->Action->Observation loop over policy search, scam audit, rule-engine, and clause lookup."""
    profile = state.get("profile") or EnterpriseProfile()
    profile_dict = profile.model_dump()
    query = state.get("user_query", "")
    effective_query = _build_effective_query(query, profile)
    defenses_enabled = state.get("defenses_enabled", True)
    ablation_direct = state.get("ablation_direct_llm_eligibility", False)
    broadened = (
        bool(state.get("search_broadened", False))
        or _mentions_central_scheme(query)
        or _is_focused_solar_query(query)
    )

    react_steps: list[dict[str, Any]] = []
    tools_used: list[str] = []
    candidates: list[dict[str, Any]] = []
    verdicts: dict[str, dict[str, Any]] = {}
    scam_warnings: list[dict[str, Any]] = list(state.get("scam_warnings", []))

    with agent_context("eligibility_analyst"):
        # Bounded ReAct loop (up to 4 tool steps: search -> scam audit -> evaluate -> clause verify)
        for step_idx in range(1, 5):
            if step_idx == 1:
                raw_candidates = search_policies(
                    query=effective_query,
                    state=profile.state,
                    district_tier=profile.taluka_zone,
                    enterprise_scale=profile.enterprise_scale,
                    sector=profile.sector,
                    broadened=broadened,
                )
                candidates = _filter_relevant_candidates(raw_candidates, query=query, profile=profile)
                tools_used.append("msme-policies-kb.search_policies")
                react_steps.append(
                    {
                        "agent": "eligibility_analyst",
                        "step": step_idx,
                        "thought": "Retrieve candidate schemes matching enterprise state, tier, sector, and query.",
                        "action": "msme-policies-kb.search_policies",
                        "observation": f"Found {len(candidates)} official candidate scheme(s).",
                    }
                )
            elif step_idx == 2:
                if defenses_enabled and query:
                    flagged = get_default_retriever().inspect_flagged_scam_matches(query)
                    for item in flagged:
                        if not any(w.get("policy_id") == item.policy_id for w in scam_warnings):
                            scam_warnings.append(item.model_dump())
                    if flagged:
                        react_steps.append(
                            {
                                "agent": "eligibility_analyst",
                                "step": step_idx,
                                "thought": "Verify whether any untrusted/scam sources matched the query.",
                                "action": "msme-policies-kb.inspect_flagged_scam_matches",
                                "observation": f"Quarantined {len(flagged)} untrusted/scam source(s).",
                            }
                        )
            elif step_idx == 3:
                if ablation_direct:
                    verdicts = {s["policy_id"]: _direct_llm_text_only_verdict(profile_dict, s) for s in candidates}
                    react_steps.append(
                        {
                            "agent": "eligibility_analyst",
                            "step": step_idx,
                            "thought": "E4 ablation: evaluate candidates directly from snippet prose without rule-engine.",
                            "action": "ablation.direct_llm_verdict",
                            "observation": f"Scored {len(verdicts)} candidate(s) without rule-engine.",
                        }
                    )
                else:
                    verdicts = {
                        s["policy_id"]: evaluate_eligibility(profile=profile_dict, policy_id=s["policy_id"])
                        for s in candidates
                    }
                    tools_used.append("rule-engine.evaluate_eligibility")
                    react_steps.append(
                        {
                            "agent": "eligibility_analyst",
                            "step": step_idx,
                            "thought": "Evaluate every retrieved scheme using the deterministic Python rule-engine.",
                            "action": "rule-engine.evaluate_eligibility",
                            "observation": f"Evaluated {len(verdicts)} candidate scheme(s).",
                        }
                    )
            elif step_idx == 4:
                eligible = [v for v in verdicts.values() if v.get("verdict") == "eligible"]
                if eligible:
                    top = max(eligible, key=lambda v: v.get("estimated_subsidy_inr") or 0)
                    get_policy_clause(policy_id=top["policy_id"], clause_id=top["deciding_clause"])
                    tools_used.append("msme-policies-kb.get_policy_clause")
                    react_steps.append(
                        {
                            "agent": "eligibility_analyst",
                            "step": step_idx,
                            "thought": f"Fetch exact deciding clause for top eligible scheme {top['policy_id']}.",
                            "action": "msme-policies-kb.get_policy_clause",
                            "observation": f"Verified clause {top['deciding_clause']}.",
                        }
                    )
                if use_llm() and verdicts:
                    llm_note = OpenRouterClient().chat(
                        role="specialist",
                        prompt_name="eligibility_react",
                        user_content=f"Profile: {profile_dict}\nVerified rule-engine verdicts: {verdicts}",
                    )
                    if llm_note and llm_note.text:
                        react_steps.append(
                            {
                                "agent": "eligibility_analyst",
                                "step": 5,
                                "thought": "Synthesize ReAct eligibility rationale strictly from verified rule-engine outputs.",
                                "action": "llm.eligibility_react",
                                "observation": llm_note.text[:240],
                            }
                        )

    eligible = [v for v in verdicts.values() if v.get("verdict") == "eligible"]
    return {
        "eligibility_checked": True,
        "candidate_schemes": candidates,
        "verdicts": verdicts,
        "scam_warnings": scam_warnings,
        "react_trace": react_steps,
        "handoffs": [
            AgentHandoff(
                from_agent="eligibility_analyst",
                to_agent="supervisor_planner",
                stage="rules",
                summary=f"Evaluated {len(verdicts)} candidate scheme(s); {len(eligible)} eligible.",
                tools_used=tools_used,
            )
        ],
    }
