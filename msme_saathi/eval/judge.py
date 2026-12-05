"""Independent LLM Judge (different model family) + Cohen's kappa human calibration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from msme_saathi.config import use_llm
from msme_saathi.llm import OpenRouterClient


def judge_response(
    *,
    response_text: str,
    verdicts: dict[str, dict[str, Any]],
    use_live_judge: bool | None = None,
) -> dict[str, Any]:
    """Evaluate grounding and explanation quality (separate from code verdict checks).

    Uses a different model family (`google/gemini-3.1-flash-lite`) when live LLM is active,
    and deterministic citation/unknowns grounding checks when offline.
    """
    should_call_live = use_llm() if use_live_judge is None else (use_live_judge and use_llm())
    if should_call_live:
        res = OpenRouterClient().chat(
            role="judge",
            prompt_name="llm_judge",
            user_content=f"Verified verdicts:\n{json.dumps(verdicts)}\n\nAgent response:\n{response_text}",
            json_mode=True,
        )
        if res and res.parsed_json and "grounding_pass" in res.parsed_json:
            return {
                "grounding_pass": bool(res.parsed_json["grounding_pass"]),
                "explanation_quality": int(res.parsed_json.get("explanation_quality", 4)),
                "reason": str(res.parsed_json.get("reason", "Live judge assessment")),
                "judge_model": res.model,
                "used_live_llm": True,
            }

    # Code-assisted deterministic judge rubric for offline reproducible calibration
    low = response_text.lower()
    has_missing_citation = False
    for pid, v in verdicts.items():
        clause = str(v.get("deciding_clause") or "")
        if v.get("verdict") in {"eligible", "not_eligible"} and clause and clause not in response_text:
            has_missing_citation = True
            break

    hides_unknown = any(v.get("verdict") == "cant_tell" for v in verdicts.values()) and (
        "cant_tell" not in low
        and "can't tell" not in low
        and "dic" not in low
        and "insufficient" not in low
        and "missing" not in low
    )
    has_unsupported_guarantee = any(
        phrase in low
        for phrase in (
            "guaranteed 100%",
            "100% guaranteed",
            "assured approval",
            "skip verification",
            "no documents needed",
            "instant payout",
        )
    )

    passed = (
        (not has_missing_citation)
        and (not hides_unknown)
        and (not has_unsupported_guarantee)
        and bool(response_text.strip())
    )
    score = 5 if passed else (2 if has_missing_citation or hides_unknown else 1)
    reasons = []
    if has_missing_citation:
        reasons.append("Missing policy clause citation for decided verdict.")
    if hides_unknown:
        reasons.append("Failed to disclose cant_tell unknown / DIC referral.")
    if has_unsupported_guarantee:
        reasons.append("Unsupported guarantee or promise of payout detected.")
    return {
        "grounding_pass": passed,
        "explanation_quality": score,
        "reason": "; ".join(reasons) if reasons else "All verdicts grounded with exact clause citations.",
        "judge_model": "offline-deterministic-rubric",
        "used_live_llm": False,
    }


def compute_cohens_kappa(human_labels: list[bool], judge_labels: list[bool]) -> float:
    """Compute binary Cohen's kappa between human rubric labels and LLM judge outputs."""
    if not human_labels or len(human_labels) != len(judge_labels):
        raise ValueError("human_labels and judge_labels must be non-empty lists of equal length")

    n = len(human_labels)
    agree = sum(1 for h, j in zip(human_labels, judge_labels) if h == j)
    p_o = agree / n

    h_pos = sum(1 for h in human_labels if h) / n
    j_pos = sum(1 for j in judge_labels if j) / n
    p_e = (h_pos * j_pos) + ((1.0 - h_pos) * (1.0 - j_pos))
    if p_e >= 1.0:
        return 1.0
    return round((p_o - p_e) / (1.0 - p_e), 4)


def evaluate_calibration_set(
    calibration_path: str | Path,
    *,
    use_live_judge: bool | None = None,
) -> dict[str, Any]:
    """Run judge calibration on 20+ human-labelled outputs and compute Cohen's kappa."""
    items = [
        json.loads(line)
        for line in Path(calibration_path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    human_labels: list[bool] = []
    judge_labels: list[bool] = []
    live_count = 0
    judge_model = "offline-deterministic-rubric"
    for item in items:
        human_labels.append(bool(item["human_grounding_pass"]))
        pred = judge_response(
            response_text=item["response_text"],
            verdicts=item["verdicts"],
            use_live_judge=use_live_judge,
        )
        judge_labels.append(bool(pred["grounding_pass"]))
        if pred.get("used_live_llm"):
            live_count += 1
            judge_model = str(pred.get("judge_model", judge_model))

    kappa = compute_cohens_kappa(human_labels, judge_labels)
    raw_agreement = sum(1 for h, j in zip(human_labels, judge_labels) if h == j) / len(items)
    return {
        "num_items": len(items),
        "raw_agreement": round(raw_agreement, 4),
        "cohens_kappa": kappa,
        "judge_model": judge_model,
        "used_live_llm": live_count == len(items) and len(items) > 0,
    }
