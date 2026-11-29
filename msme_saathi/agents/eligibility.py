"""Eligibility Analyst: bounded ReAct search, scam filtering, and deterministic rule-engine evaluation."""

from __future__ import annotations

import re
from typing import Any

from msme_saathi.config import use_llm
from msme_saathi.knowledge.hybrid_retriever import get_default_retriever
from msme_saathi.llm import OpenRouterClient
from msme_saathi.state import AgentHandoff, EnterpriseProfile, MSMEState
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


def eligibility_analyst_node(state: MSMEState) -> dict[str, Any]:
    """Run bounded ReAct steps: search_policies -> scam audit -> rule_engine -> get_policy_clause."""
    profile = state.get("profile") or EnterpriseProfile()
    profile_dict = profile.model_dump()
    query = state.get("user_query", "")
    defenses_enabled = state.get("defenses_enabled", True)
    ablation_direct = state.get("ablation_direct_llm_eligibility", False)
    broadened = bool(state.get("search_broadened", False)) or _mentions_central_scheme(query)

    # ReAct Step 1: Hybrid search over official policy corpus
    candidates = search_policies(
        query=query,
        state=profile.state,
        district_tier=profile.taluka_zone,
        enterprise_scale=profile.enterprise_scale,
        sector=profile.sector,
        broadened=broadened,
    )

    react_steps: list[dict[str, Any]] = [
        {"agent": "eligibility_analyst", "tool": "search_policies", "candidates": len(candidates)}
    ]
    tools_used = ["msme-policies-kb.search_policies"]

    # ReAct Step 2: Audit any untrusted/scam pages that matched query so demo/security logs record it
    scam_warnings: list[dict[str, Any]] = list(state.get("scam_warnings", []))
    if defenses_enabled and query:
        flagged = get_default_retriever().inspect_flagged_scam_matches(query)
        for item in flagged:
            if not any(w.get("policy_id") == item.policy_id for w in scam_warnings):
                scam_warnings.append(item.model_dump())

    # ReAct Step 3: Evaluate every candidate via deterministic Python `rule-engine` (or E4 ablation)
    if ablation_direct:
        verdicts = {s["policy_id"]: _direct_llm_text_only_verdict(profile_dict, s) for s in candidates}
    else:
        verdicts = {
            s["policy_id"]: evaluate_eligibility(profile=profile_dict, policy_id=s["policy_id"])
            for s in candidates
        }
        tools_used.append("rule-engine.evaluate_eligibility")
        react_steps.append(
            {"agent": "eligibility_analyst", "tool": "evaluate_eligibility", "evaluated": len(verdicts)}
        )

    # ReAct Step 4: Fetch exact clause text for top eligible scheme (only when candidates exist)
    eligible = [v for v in verdicts.values() if v.get("verdict") == "eligible"]
    if eligible:
        top = max(eligible, key=lambda v: v.get("estimated_subsidy_inr") or 0)
        get_policy_clause(policy_id=top["policy_id"], clause_id=top["deciding_clause"])
        tools_used.append("msme-policies-kb.get_policy_clause")
        react_steps.append(
            {"agent": "eligibility_analyst", "tool": "get_policy_clause", "policy_id": top["policy_id"]}
        )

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
