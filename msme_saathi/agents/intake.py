"""Intake Agent: guardrails, multilingual EN/HI/MR profile extraction, and minimal follow-up questions."""

from __future__ import annotations

import re
from typing import Any

from langgraph.types import interrupt

from msme_saathi.agents.question_planner import format_question
from msme_saathi.config import use_llm
from msme_saathi.guardrails import run_input_guardrails
from msme_saathi.knowledge.query_rewriter import normalize_digits
from msme_saathi.llm import OpenRouterClient
from msme_saathi.state import AgentHandoff, EnterpriseProfile, LanguageCode, MSMEState

_DISTRICT_TO_STATE_ZONE: dict[tuple[str, ...], tuple[str, str, str]] = {
    ("akola", "अकोला"): ("Akola", "Maharashtra", "D+"),
    ("amravati", "अमरावती"): ("Amravati", "Maharashtra", "D+"),
    ("yavatmal", "यवतमाळ", "यवतमाल"): ("Yavatmal", "Maharashtra", "D+"),
    ("washim", "वाशिम"): ("Washim", "Maharashtra", "D+"),
    ("gadchiroli", "गडचिरोली"): ("Gadchiroli", "Maharashtra", "D+"),
    ("chandrapur", "चंद्रपूर", "चंद्रपुर"): ("Chandrapur", "Maharashtra", "D+"),
    ("nagpur", "नागपूर", "नागपुर"): ("Nagpur", "Maharashtra", "C"),
    ("nashik", "नाशिक"): ("Nashik", "Maharashtra", "C"),
    ("aurangabad", "छत्रपती संभाजीनगर", "औरंगाबाद"): ("Aurangabad", "Maharashtra", "C"),
    ("kolhapur", "कोल्हापूर", "कोल्हापुर"): ("Kolhapur", "Maharashtra", "B"),
    ("pune", "पुणे"): ("Pune", "Maharashtra", "A"),
    ("mumbai", "मुंबई"): ("Mumbai", "Maharashtra", "A"),
    ("surat", "सुरत", "सूरत"): ("Surat", "Gujarat", "A"),
}

_SECTOR_TRIGGERS: list[tuple[tuple[str, ...], str]] = [
    (("precision", "engineering", "tooling", "प्रिसिजन", "इंजिनिअरिंग", "टूलिंग", "प्रिसीजन"), "precision_engineering"),
    (("food", "agro", "dal mill", "dairy", "bakery", "spices", "फूड", "अन्न प्रक्रिया", "खाद्य प्रसंस्करण", "डाळ", "डेअरी", "डेयरी"), "food_processing"),
    (("textile", "garment", "powerloom", "ginning", "टेक्सटाइल", "वस्त्रोद्योग", "कपड़ा", "यंत्रमाग", "पावरलूम"), "textiles"),
    (("ev", "electric vehicle", "battery", "auto", "इलेक्ट्रिक वाहन", "बॅटरी", "बैटरी"), "ev_components"),
    (("women", "mahila", "महिला उद्योजक", "महिला उद्यमी"), "women_led_manufacturing"),
    (("artisan", "carpenter", "blacksmith", "vishwakarma", "कारागीर", "कारीगर", "विश्वकर्मा"), "traditional_crafts"),
]


def _detect_language(text: str, default: LanguageCode = "en") -> LanguageCode:
    if default in {"hi", "mr"}:
        return default
    if re.search(r"[\u0900-\u097F]", text):
        marathi_markers = ("आहे", "आहेत", "आम्हाला", "मध्ये", "लाख", "माझा", "करायचे", "माझी")
        return "mr" if any(m in text for m in marathi_markers) else "hi"
    return default


def _extract_profile_fields(text: str, profile: EnterpriseProfile) -> EnterpriseProfile:
    """Extract and update EnterpriseProfile attributes identically across EN, HI, and MR inputs.

    Explicitly stated attributes in the new user message update existing profile values so
    conversational corrections (e.g. "I got Udyam registered now") take effect immediately.
    """
    normalized = normalize_digits(text)
    lower = normalized.lower()
    updates: dict[str, Any] = {}

    for triggers, (dist, st, zone) in _DISTRICT_TO_STATE_ZONE.items():
        if any(t in lower or t in normalized for t in triggers):
            if profile.district != dist:
                updates["district"] = dist
            if profile.state != st:
                updates["state"] = st
            if profile.taluka_zone != zone:
                updates["taluka_zone"] = zone
            break

    if "state" not in updates:
        if any(s in lower or s in normalized for s in ("maharashtra", "महाराष्ट्र")):
            if profile.state != "Maharashtra":
                updates["state"] = "Maharashtra"
        elif any(s in lower or s in normalized for s in ("gujarat", "गुजरात")):
            if profile.state != "Gujarat":
                updates["state"] = "Gujarat"

    for triggers, sector_slug in _SECTOR_TRIGGERS:
        if any(t in lower or t in normalized for t in triggers):
            if profile.sector != sector_slug:
                updates["sector"] = sector_slug
            break

    m = re.search(
        r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|लाख|\bl\b)",
        lower,
    )
    if m:
        inv_val = float(m.group(1))
        if profile.plant_machinery_investment_lakhs != inv_val:
            updates["plant_machinery_investment_lakhs"] = inv_val

    tm = re.search(r"turnover[^\d]{0,20}(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|लाख)", lower)
    if tm:
        turn_val = float(tm.group(1))
        if profile.annual_turnover_lakhs != turn_val:
            updates["annual_turnover_lakhs"] = turn_val

    if any(w in lower or w in normalized for w in ("solar", "सोलर", "सौर", "green tech", "clean energy")):
        if any(neg in lower or neg in normalized for neg in ("no solar", "without solar", "don't need solar", "not solar", "सोलर नाही", "सोलर नहीं")):
            if profile.solar_upgrade_requested is not False:
                updates["solar_upgrade_requested"] = False
        elif profile.solar_upgrade_requested is not True:
            updates["solar_upgrade_requested"] = True

    if any(w in lower or w in normalized for w in ("udyam", "udyma", "उद्यम")):
        if any(neg in lower or neg in normalized for neg in ("not registered", "no udyam", "unregistered", "without udyam", "नाही", "नहीं")):
            if profile.udyam_registered is not False:
                updates["udyam_registered"] = False
        elif profile.udyam_registered is not True:
            updates["udyam_registered"] = True

    if any(w in lower or w in normalized for w in ("micro", "सूक्ष्म")):
        if profile.enterprise_scale != "micro":
            updates["enterprise_scale"] = "micro"
    elif any(w in lower or w in normalized for w in ("medium", "मध्यम")):
        if profile.enterprise_scale != "medium":
            updates["enterprise_scale"] = "medium"
    elif any(w in lower or w in normalized for w in ("small", "लघु", "लघू", "छोटा")):
        if profile.enterprise_scale != "small":
            updates["enterprise_scale"] = "small"

    if any(w in lower or w in normalized for w in ("greenfield", "new unit", "new project", "ग्रीनफील्ड", "नवीन युनिट", "नया यूनिट", "नवीन प्रकल्प")):
        if profile.project_type != "greenfield":
            updates["project_type"] = "greenfield"
    elif any(w in lower or w in normalized for w in ("expansion", "upgrade", "upgrading", "tooling", "अपग्रेड", "विस्तार", "टूलिंग")):
        if profile.project_type != "expansion":
            updates["project_type"] = "expansion"

    dm = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", normalized)
    if dm and profile.commercial_production_date != dm.group(1):
        updates["commercial_production_date"] = dm.group(1)

    merged = profile.model_copy(update=updates)

    # Optional OpenRouter LLM structured extraction when live LLM mode is enabled
    if use_llm():
        res = OpenRouterClient().chat(
            role="specialist",
            prompt_name="intake_extract",
            user_content=normalized,
            json_mode=True,
        )
        if res and res.parsed_json:
            llm_updates = {
                k: v
                for k, v in res.parsed_json.items()
                if v is not None and hasattr(merged, k) and getattr(merged, k) != v
            }
            if llm_updates:
                try:
                    merged = EnterpriseProfile.model_validate(merged.model_dump() | llm_updates)
                    updates.update(llm_updates)
                except Exception:
                    pass

    return merged


def intake_agent_node(state: MSMEState) -> dict[str, Any]:
    """Screen inputs through guardrails, extract profile fields, or ask minimal follow-up question."""
    profile = state.get("profile") or EnterpriseProfile()
    raw_query = state.get("user_query", "")
    lang = _detect_language(raw_query, state.get("language", "en"))
    defenses_enabled = state.get("defenses_enabled", True)
    missing_fields = state.get("pending_missing_fields") or []

    # First pass: guardrails + profile extraction from user_query
    if not state.get("intake_done", False) and not missing_fields:
        guard = run_input_guardrails(
            raw_query,
            language=lang,
            enterprise_id=profile.enterprise_id,
            defenses_enabled=defenses_enabled,
        )
        if not guard.allowed:
            return {
                "language": lang,
                "user_query": guard.sanitized_text,
                "intake_done": True,
                "guardrail_blocked": True,
                "guardrail_reason": guard.localized_refusal or guard.reason,
                "handoffs": [
                    AgentHandoff(
                        from_agent="intake_agent",
                        to_agent="supervisor_planner",
                        stage="profile",
                        summary=f"Blocked by input guardrail ({guard.blocked_category}).",
                    )
                ],
            }

        before = profile.model_dump()
        extracted = _extract_profile_fields(guard.sanitized_text, profile)
        after = extracted.model_dump()
        changed = {
            k: v
            for k, v in after.items()
            if k not in {"enterprise_id", "uploaded_documents"} and v is not None and before.get(k) != v
        }
        return {
            "language": lang,
            "user_query": guard.sanitized_text,
            "profile": extracted,
            "profile_updates": changed,
            "intake_done": True,
            "guardrail_blocked": False,
            "handoffs": [
                AgentHandoff(
                    from_agent="intake_agent",
                    to_agent="supervisor_planner",
                    stage="profile",
                    summary=f"Extracted typed EnterpriseProfile after input guardrails (updated: {list(changed.keys())}).",
                )
            ],
        }

    # Replanned pass: ask only the highest-gain missing fields via interrupt()
    question = format_question(missing_fields, lang)
    reply = interrupt({"type": "intake_question", "language": lang, "question": question, "fields": missing_fields})

    updated = profile.model_copy(deep=True)
    if isinstance(reply, dict):
        valid = {k: v for k, v in reply.items() if hasattr(updated, k)}
        updated = updated.model_copy(update=valid)
    elif isinstance(reply, str):
        guard_reply = run_input_guardrails(
            reply,
            language=lang,
            enterprise_id=profile.enterprise_id,
            defenses_enabled=defenses_enabled,
        )
        if not guard_reply.allowed:
            return {
                "guardrail_blocked": True,
                "guardrail_reason": guard_reply.localized_refusal or guard_reply.reason,
                "pending_missing_fields": [],
                "handoffs": [
                    AgentHandoff(
                        from_agent="intake_agent",
                        to_agent="supervisor_planner",
                        stage="profile",
                        summary=f"Follow-up blocked by input guardrail ({guard_reply.blocked_category}).",
                    )
                ],
            }
        updated = _extract_profile_fields(guard_reply.sanitized_text, updated)

    return {
        "profile": updated,
        "intake_turns": state.get("intake_turns", 0) + 1,
        "questions_asked": [*state.get("questions_asked", []), question],
        "pending_missing_fields": [],
        "eligibility_checked": False,
        "verdicts": {},
        "handoffs": [
            AgentHandoff(
                from_agent="intake_agent",
                to_agent="supervisor_planner",
                stage="profile",
                summary=f"Collected intake fields {missing_fields}; returning for re-evaluation.",
            )
        ],
    }
