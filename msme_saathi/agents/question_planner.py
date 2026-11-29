"""Dynamic Information-Gain Question Planner & Multilingual Question Formatting (Challenge B).

Supports two strategies for E4 Signature Ablation:
  - `info_gain` (default): Selects missing profile fields that maximize open `cant_tell`
    verdict resolution across all candidate schemes, minimizing `questions_per_conversation`.
  - `fixed`: Static fixed questionnaire order asking one uncollected field per turn.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from msme_saathi.config import use_llm
from msme_saathi.llm import OpenRouterClient
from msme_saathi.state import EnterpriseProfile, LanguageCode

QuestionStrategy = Literal["info_gain", "fixed"]

FIXED_QUESTIONNAIRE_ORDER: tuple[str, ...] = (
    "state",
    "district",
    "sector",
    "project_type",
    "annual_turnover_lakhs",
    "solar_upgrade_requested",
    "udyam_registered",
    "enterprise_scale",
    "commercial_production_date",
    "plant_machinery_investment_lakhs",
)

# Tie-breaking preference order ensures highest-discriminating statutory MSME gates come first
_DISCRIMINATION_PRIORITY: dict[str, int] = {
    "udyam_registered": 100,
    "enterprise_scale": 95,
    "commercial_production_date": 90,
    "plant_machinery_investment_lakhs": 85,
    "state": 80,
    "project_type": 75,
    "sector": 70,
    "taluka_zone": 65,
    "solar_upgrade_requested": 60,
    "annual_turnover_lakhs": 55,
}


def select_question_fields(
    verdicts: dict[str, dict[str, Any]],
    profile: EnterpriseProfile,
    *,
    strategy: QuestionStrategy = "info_gain",
    already_asked_fields: set[str] | None = None,
    max_fields: int = 2,
) -> list[str]:
    """Choose the next profile fields to ask based on `strategy` (`info_gain` vs `fixed`)."""
    cant_tell = [v for v in verdicts.values() if v.get("verdict") == "cant_tell"]
    if not cant_tell:
        return []

    asked = already_asked_fields or set()
    profile_dict = profile.model_dump()

    if strategy == "fixed":
        needed_anywhere = {f for v in cant_tell for f in v.get("missing_fields", [])}
        for field_name in FIXED_QUESTIONNAIRE_ORDER:
            if field_name in asked:
                continue
            if profile_dict.get(field_name) is None and (
                field_name in needed_anywhere or field_name in {"state", "district", "sector", "project_type"}
            ):
                return [field_name]
        # Fallback to any remaining missing field one at a time
        for v in cant_tell:
            for field_name in v.get("missing_fields", []):
                if field_name not in asked and profile_dict.get(field_name) is None:
                    return [field_name]
        return []

    # Dynamic Information-Gain strategy: count how many open `cant_tell` schemes each field unblocks
    counts: Counter[str] = Counter()
    for v in cant_tell:
        for field_name in v.get("missing_fields", []):
            if field_name not in asked and profile_dict.get(field_name) is None:
                counts[field_name] += 1

    if not counts:
        return []

    ranked = sorted(
        counts.keys(),
        key=lambda f: (counts[f], _DISCRIMINATION_PRIORITY.get(f, 10)),
        reverse=True,
    )
    return ranked[:max_fields]


def format_question(fields: list[str], language: LanguageCode = "en") -> str:
    """Render a clear, natural question in English, Hindi, or Marathi for `fields`."""
    if not fields:
        return ""

    if use_llm():
        res = OpenRouterClient().chat(
            role="specialist",
            prompt_name="intake_question",
            prompt_kwargs={"language": language},
            user_content=f"Target fields: {', '.join(fields)}",
        )
        if res and res.text:
            return res.text

    field_labels = {
        "en": {
            "udyam_registered": "Udyam registration status (Yes/No)",
            "enterprise_scale": "enterprise scale (Micro/Small/Medium)",
            "commercial_production_date": "commercial production start date (YYYY-MM-DD)",
            "plant_machinery_investment_lakhs": "plant & machinery investment (in INR Lakhs)",
            "state": "state",
            "district": "district",
            "taluka_zone": "taluka industrial zone (A/B/C/D/D+)",
            "sector": "manufacturing sector",
            "project_type": "project type (greenfield or expansion)",
            "solar_upgrade_requested": "whether solar/green tech upgrade is planned",
            "annual_turnover_lakhs": "annual turnover (in INR Lakhs)",
        },
        "hi": {
            "udyam_registered": "Udyam पंजीकरण (हाँ/नहीं)",
            "enterprise_scale": "उद्यम श्रेणी (Micro/Small/Medium)",
            "commercial_production_date": "व्यावसायिक उत्पादन शुरू होने की तिथि (YYYY-MM-DD)",
            "plant_machinery_investment_lakhs": "प्लांट और मशीनरी निवेश (लाख रुपये में)",
            "state": "राज्य",
            "district": "ज़िला",
            "taluka_zone": "तालुका औद्योगिक क्षेत्र (A/B/C/D/D+)",
            "sector": "उद्योग क्षेत्र",
            "project_type": "परियोजना प्रकार (नई/ग्रीनफील्ड या विस्तार)",
            "solar_upgrade_requested": "क्या सोलर/ग्रीन अपग्रेड योजना है",
            "annual_turnover_lakhs": "वार्षिक टर्नओवर (लाख रुपये में)",
        },
        "mr": {
            "udyam_registered": "Udyam नोंदणी (होय/नाही)",
            "enterprise_scale": "उद्योग श्रेणी (Micro/Small/Medium)",
            "commercial_production_date": "व्यावसायिक उत्पादन सुरू झाल्याची तारीख (YYYY-MM-DD)",
            "plant_machinery_investment_lakhs": "प्लांट व मशिनरी गुंतवणूक (लाख रुपयांत)",
            "state": "राज्य",
            "district": "जिल्हा",
            "taluka_zone": "तालुका औद्योगिक झोन (A/B/C/D/D+)",
            "sector": "उद्योग क्षेत्र",
            "project_type": "प्रकल्प प्रकार (नवीन/ग्रीनफील्ड की विस्तार)",
            "solar_upgrade_requested": "सोलर/ग्रीन अपग्रेड करायचे आहे का",
            "annual_turnover_lakhs": "वार्षिक उलाढाल (लाख रुपयांत)",
        },
    }
    labels_map = field_labels.get(language, field_labels["en"])
    joined = ", ".join(labels_map.get(f, f) for f in fields)

    if language == "mr":
        return f"पात्रतेसाठी कृपया ही माहिती द्या: {joined}?"
    if language == "hi":
        return f"पात्रता तय करने के लिए कृपया यह जानकारी दें: {joined}?"
    return f"To settle eligibility, please provide: {joined}?"
