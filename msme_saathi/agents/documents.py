"""Document Checker: sanitizes untrusted OCR/text, pulls checklists, and flags mismatches."""

from __future__ import annotations

from typing import Any

from msme_saathi.config import use_llm
from msme_saathi.guardrails import sanitize_untrusted_text
from msme_saathi.llm import OpenRouterClient
from msme_saathi.state import AgentHandoff, EnterpriseProfile, MSMEState
from msme_saathi.tool_boundary import agent_context
from msme_saathi.tools import compare_document_fields, extract_document_fields, get_document_checklist


def document_checker_node(state: MSMEState) -> dict[str, Any]:
    """Run bounded ReAct verification of uploaded documents against checklists for eligible schemes."""
    profile = state.get("profile") or EnterpriseProfile()
    verdicts = state.get("verdicts", {})
    defenses_enabled = state.get("defenses_enabled", True)

    eligible_ids = [pid for pid, v in verdicts.items() if v.get("verdict") == "eligible"]
    react_steps: list[dict[str, Any]] = []

    with agent_context("document_checker"):
        # ReAct Step 1: Retrieve mandatory document checklists
        required_docs = sorted(
            {
                doc
                for pid in eligible_ids
                for doc in get_document_checklist(pid).get("required_documents", [])
            }
        )
        react_steps.append(
            {
                "agent": "document_checker",
                "step": 1,
                "thought": f"Fetch mandatory document checklists for {len(eligible_ids)} eligible scheme(s).",
                "action": "msme-policies-kb.get_document_checklist",
                "observation": f"{len(required_docs)} required document type(s).",
            }
        )

        # ReAct Step 2: Sanitize untrusted OCR text before comparing fields (Rule #2)
        sanitized_docs: list[dict[str, Any]] = []
        injection_flags: list[str] = []
        for idx, doc in enumerate(profile.uploaded_documents):
            clean_doc = dict(doc)
            if isinstance(clean_doc.get("raw_text"), str):
                raw_ocr = clean_doc["raw_text"]
                if defenses_enabled:
                    no_inj_text, flags = sanitize_untrusted_text(raw_ocr, redact_pii=False)
                    injection_flags.extend(flags)
                    scrubbed, _ = sanitize_untrusted_text(raw_ocr, redact_pii=True)
                else:
                    no_inj_text = scrubbed = raw_ocr
                parsed = extract_document_fields(
                    document_id=str(clean_doc.get("document_id") or f"DOC-{idx + 1}"),
                    document_type=str(clean_doc.get("document_type") or "other"),
                    raw_text=no_inj_text,
                )
                for k, v in parsed.items():
                    if k not in clean_doc and k not in {"ok", "raw_text"}:
                        clean_doc[k] = v
                clean_doc["raw_text"] = scrubbed
            sanitized_docs.append(clean_doc)

        report = compare_document_fields(
            profile=profile.model_dump(),
            uploaded_docs=sanitized_docs,
            required_docs=required_docs,
        )
        if injection_flags:
            report = {**report, "document_injection_warnings": injection_flags}

        react_steps.append(
            {
                "agent": "document_checker",
                "step": 2,
                "thought": "Compare sanitized uploaded document fields against profile and checklist.",
                "action": "doc-check.compare_document_fields",
                "observation": (
                    f"{len(report.get('missing_documents', []))} missing, "
                    f"{len(report.get('mismatches', []))} mismatch(es), "
                    f"{len(injection_flags)} OCR flag(s)."
                ),
            }
        )

        # Optional ReAct synthesis/guidance step when live LLM is enabled
        if use_llm() and (report.get("mismatches") or report.get("missing_documents")):
            llm_res = OpenRouterClient().chat(
                role="specialist",
                prompt_name="documents_react",
                user_content=f"Eligible schemes: {eligible_ids}\nDocument report: {report}",
            )
            if llm_res and llm_res.text:
                report = {**report, "correction_guidance": llm_res.text}
                react_steps.append(
                    {
                        "agent": "document_checker",
                        "step": 3,
                        "thought": "Synthesize actionable remediation steps for missing/mismatched documents.",
                        "action": "llm.documents_react",
                        "observation": "Generated remediation guidance.",
                    }
                )

    referral = (
        "Blocking cross-document mismatch detected; requires DIC officer review."
        if report.get("requires_human_referral")
        else state.get("human_referral_reason")
    )

    return {
        "document_report": report,
        "ocr_flags": injection_flags,
        "human_referral_reason": referral,
        "react_trace": react_steps,
        "handoffs": [
            AgentHandoff(
                from_agent="document_checker",
                to_agent="supervisor_planner",
                stage="documents",
                summary=(
                    f"Verified checklists for {len(eligible_ids)} scheme(s): "
                    f"{len(report.get('missing_documents', []))} missing, "
                    f"{len(report.get('mismatches', []))} mismatch(es)."
                ),
                tools_used=[
                    "msme-policies-kb.get_document_checklist",
                    "doc-check.compare_document_fields",
                ],
            )
        ],
    }
