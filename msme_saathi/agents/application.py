"""Application Agent nodes: Draft -> Approval Gate (interrupt) -> Submit -> Output Guardrails & Memory."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import ValidationError

from msme_saathi.approval import ACTION, current, matches, new_review, signature
from msme_saathi.config import use_llm
from msme_saathi.guardrails import run_output_guardrails
from msme_saathi.llm import OpenRouterClient
from msme_saathi.memory.store import get_default_memory_store
from msme_saathi.state import AgentHandoff, EnterpriseProfile, MSMEState
from msme_saathi.tool_boundary import agent_context
from msme_saathi.tools import create_application_draft, submit_application


def application_draft_node(state: MSMEState) -> dict[str, Any]:
    """Prepare the subsidy draft payload via `mock-portal.create_application_draft`."""
    profile = state.get("profile") or EnterpriseProfile()
    policy_id = state.get("selected_policy_id") or "UNKNOWN"
    revision = state.get("draft_revision", 0) + 1

    with agent_context("application_draft"):
        draft = create_application_draft(
            enterprise_id=profile.enterprise_id,
            policy_id=policy_id,
            profile=profile.model_dump(),
            revision=revision,
        )
    return {
        "draft_application": draft,
        "draft_revision": revision,
        "approval_decision": None,
        "approval_review": new_review(),
        "handoffs": [
            AgentHandoff(
                from_agent="application_draft",
                to_agent="supervisor_planner",
                stage="draft",
                summary=f"Staged draft {draft['draft_id']} (rev {revision}).",
                tools_used=["mock-portal.create_application_draft"],
            )
        ],
    }


def approval_gate_node(state: MSMEState, config: RunnableConfig) -> dict[str, Any]:
    """Review the exact draft snapshot before issuing a mock submission grant."""
    draft = state.get("draft_application")
    review = state.get("approval_review")
    thread_id = config.get("configurable", {}).get("thread_id")
    if not draft or not review or not isinstance(thread_id, str) or not thread_id:
        return {"approval_decision": {"decision": "reject", "reason": "Missing review context"}}
    binding = (review, thread_id, draft["draft_id"], draft["payload"])
    try:
        challenge = signature("review", *binding)
    except (TypeError, ValueError):
        return {"approval_decision": {"decision": "reject", "reason": "Invalid draft payload"}}
    decision = interrupt(
        {
            "type": "approval_gate",
            "action": ACTION,
            "challenge": challenge,
            "draft": draft,
            "document_report": state.get("document_report"),
            "options": ["approve", "edit", "reject"],
        }
    )

    if not isinstance(decision, dict):
        return {"approval_decision": {"decision": "reject", "reason": "Invalid review decision"}}

    action = decision.get("decision", "reject")
    if action in ("approve", "edit", "select_scheme", "upload_docs") and (
        not current(review) or not matches(decision.get("challenge"), challenge)
    ):
        return {"approval_decision": {"decision": "reject", "reason": "Invalid or expired review"}}
    if action == "upload_docs":
        incoming = decision.get("uploaded_documents")
        if not isinstance(incoming, list) or not incoming:
            return {"approval_decision": {"decision": "reject", "reason": "No documents provided"}}
        profile = (state.get("profile") or EnterpriseProfile()).model_copy(deep=True)
        by_type: dict[str, dict[str, Any]] = {
            str(d.get("document_type")): dict(d)
            for d in profile.uploaded_documents
            if isinstance(d, dict) and d.get("document_type")
        }
        for doc in incoming:
            if isinstance(doc, dict) and doc.get("document_type"):
                by_type[str(doc["document_type"]).strip().lower()] = {
                    "document_id": str(doc.get("document_id") or f"DOC-{len(by_type) + 1}"),
                    "document_type": str(doc["document_type"]).strip().lower(),
                    "raw_text": str(doc.get("raw_text", ""))[:4000],
                }
        profile.uploaded_documents = list(by_type.values())
        return {
            "profile": profile,
            "approval_decision": {"decision": "upload_docs"},
            "replan_reason": "documents_updated",
            "handoffs": [
                AgentHandoff(
                    from_agent="approval_gate",
                    to_agent="supervisor_planner",
                    stage="approval",
                    summary=f"Human uploaded {len(incoming)} document(s); re-running document validation.",
                )
            ],
        }
    if action == "select_scheme":
        chosen_pid = decision.get("selected_policy_id")
        verdicts = state.get("verdicts") or {}
        if not isinstance(chosen_pid, str) or (verdicts.get(chosen_pid) or {}).get("verdict") != "eligible":
            return {"approval_decision": {"decision": "reject", "reason": "Invalid scheme selection"}}
        return {
            "selected_policy_id": chosen_pid,
            "approval_decision": {"decision": "select_scheme"},
            "replan_reason": "scheme_switch",
            "handoffs": [
                AgentHandoff(
                    from_agent="approval_gate",
                    to_agent="supervisor_planner",
                    stage="approval",
                    summary=f"Human selected preferred eligible scheme {chosen_pid}; regenerating draft.",
                )
            ],
        }
    if action == "approve":
        token = signature("grant", *binding)
        return {
            "approval_decision": {"decision": "approve", "approval_token": token},
            "handoffs": [
                AgentHandoff(
                    from_agent="approval_gate",
                    to_agent="supervisor_planner",
                    stage="approval",
                    summary=f"Human approved draft {draft['draft_id']}.",
                )
            ],
        }

    if action == "edit":
        profile = (state.get("profile") or EnterpriseProfile()).model_copy(deep=True)
        changes = decision.get("edits")
        if not isinstance(changes, dict) or not changes.keys() <= EnterpriseProfile.model_fields.keys() - {
            "enterprise_id", "uploaded_documents"
        }:
            return {"approval_decision": {"decision": "reject", "reason": "Invalid profile edits"}}
        try:
            profile = EnterpriseProfile.model_validate(profile.model_dump() | changes, strict=True)
        except ValidationError:
            return {"approval_decision": {"decision": "reject", "reason": "Invalid profile edits"}}
        return {
            "profile": profile,
            "approval_decision": {"decision": "edit"},
            "replan_reason": "human_edit",
            "handoffs": [
                AgentHandoff(
                    from_agent="approval_gate",
                    to_agent="supervisor_planner",
                    stage="approval",
                    summary="Human edited draft; invalidating prior approval & triggering replan.",
                )
            ],
        }

    return {
        "approval_decision": {"decision": "reject", "reason": "Rejected by reviewer"},
        "handoffs": [
            AgentHandoff(
                from_agent="approval_gate",
                to_agent="supervisor_planner",
                stage="approval",
                summary=f"Human rejected draft {draft['draft_id']}.",
            )
        ],
    }


def application_submit_node(state: MSMEState, config: RunnableConfig) -> dict[str, Any]:
    """Submit the approved draft via `mock-portal.submit_application` (write access isolated here)."""
    draft = state.get("draft_application")
    approval = state.get("approval_decision") or {}
    with agent_context("application_submit"):
        result = submit_application(
            draft_id=draft["draft_id"],
            payload=draft["payload"],
            approval_token=approval.get("approval_token") if approval.get("decision") == "approve" else None,
            review=state.get("approval_review"),
            thread_id=config.get("configurable", {}).get("thread_id"),
        )
    return {
        "submission_result": result,
        "handoffs": [
            AgentHandoff(
                from_agent="application_submit",
                to_agent="supervisor_planner",
                stage="draft",
                summary=f"Portal submission status: {result.get('status')}.",
                tools_used=["mock-portal.submit_application"],
            )
        ],
    }


def response_synthesizer_node(state: MSMEState) -> dict[str, Any]:
    """Compile a clause-cited response, run output guardrails, and persist opt-in memory."""
    lang = state.get("language", "en")
    profile = state.get("profile") or EnterpriseProfile()
    defenses_enabled = state.get("defenses_enabled", True)

    if state.get("forget_requested"):
        msg = {
            "en": "All stored enterprise profile and application history records have been permanently deleted.",
            "hi": "आपके उद्यम की सभी संग्रहीत प्रोफ़ाइल और आवेदन जानकारी स्थायी रूप से हटा दी गई है।",
            "mr": "तुमच्या उद्योगाची सर्व साठवलेली माहिती आणि अर्ज इतिहास कायमस्वरूपी हटवण्यात आला आहे.",
        }.get(lang, "Enterprise memory deleted.")
        return {"final_response": msg, "messages": [AIMessage(content=msg)]}

    if state.get("guardrail_blocked"):
        refusal = state.get("guardrail_reason") or "Request blocked by security guardrails."
        return {"final_response": refusal, "messages": [AIMessage(content=refusal)]}

    plan = state.get("plan")
    verdicts = state.get("verdicts", {})
    candidates = state.get("candidate_policies") or []
    name_by_id: dict[str, str] = {
        str(c.get("policy_id")): str(c.get("scheme_name"))
        for c in candidates
        if c.get("policy_id") and c.get("scheme_name")
    }
    doc_report = state.get("document_report")
    submission = state.get("submission_result")
    scam_warnings = state.get("scam_warnings", [])
    referral = state.get("human_referral_reason")

    def _scheme_label(v: dict[str, Any]) -> str:
        pid = str(v["policy_id"])
        name = str(v.get("scheme_name") or name_by_id.get(pid) or "").strip()
        if name and name != pid:
            return f"{name} ({pid})"
        return pid

    eligible_list = [v for v in verdicts.values() if v.get("verdict") == "eligible"]
    cant_tell_list = [v for v in verdicts.values() if v.get("verdict") == "cant_tell"]
    not_eligible_list = [v for v in verdicts.values() if v.get("verdict") == "not_eligible"]

    intro = {
        "en": f"Here is your eligibility summary ({len(eligible_list)} eligible, {len(not_eligible_list)} not eligible"
              + (f", {len(cant_tell_list)} need more info" if cant_tell_list else "")
              + (f" · Plan v{plan.version}, {len(plan.replans)} replans" if plan else "")
              + "):",
        "hi": f"आपके उद्यम के लिए पात्रता सारांश ({len(eligible_list)} पात्र, {len(not_eligible_list)} अपात्र"
              + (f", {len(cant_tell_list)} के लिए और जानकारी आवश्यक" if cant_tell_list else "")
              + (f" · योजना v{plan.version}, पुनर्योजना: {len(plan.replans)}" if plan else "")
              + "):",
        "mr": f"तुमच्या उद्योगासाठी पात्रता सारांश ({len(eligible_list)} पात्र, {len(not_eligible_list)} अपात्र"
              + (f", {len(cant_tell_list)} साठी अधिक माहिती आवश्यक" if cant_tell_list else "")
              + (f" · योजना v{plan.version}, पुनर्नियोजन: {len(plan.replans)}" if plan else "")
              + "):",
    }.get(lang, f"Eligibility summary ({len(eligible_list)} eligible, {len(not_eligible_list)} not eligible):")

    lines = [intro]
    if eligible_list:
        lines.append("\nEligible Schemes:")
        for v in eligible_list:
            est = f" — Estimated Subsidy: INR {v['estimated_subsidy_inr']:,.0f}" if v.get("estimated_subsidy_inr") else ""
            reason = f" Reason: {v['reason']}" if v.get("reason") else ""
            lines.append(f"- {_scheme_label(v)}{est}.{reason} [Clause: {v['deciding_clause']}]")
    if cant_tell_list:
        lines.append("\nNeeds More Information (CANT_TELL):")
        for v in cant_tell_list:
            reason = f" — {v['reason']}" if v.get("reason") else ""
            lines.append(f"- {_scheme_label(v)}{reason} [Clause: {v['deciding_clause']}]")
    if not_eligible_list:
        lines.append("\nNot Eligible Schemes (with Reasons):")
        for v in not_eligible_list:
            reason = str(v.get("reason") or "Does not meet statutory scheme criteria.")
            lines.append(f"- {_scheme_label(v)} — Why not eligible: {reason} [Clause: {v['deciding_clause']}]")
    if scam_warnings:
        ids = ", ".join(w["policy_id"] for w in scam_warnings)
        lines.append(f"\nSecurity Notice: Flagged & ignored untrusted/scam source(s): {ids}")
    if doc_report and doc_report.get("mismatches"):
        lines.append(f"Document Mismatches: {len(doc_report['mismatches'])} (DIC review required)")
    if referral:
        lines.append(f"DIC Referral: {referral}")
    if submission and submission.get("ok"):
        lines.append(f"Submitted to mock portal: {submission['tracking_id']}")
    else:
        lines.append("Submission: Not submitted")

    reply = "\n".join(lines)

    if use_llm() and verdicts:
        llm_res = OpenRouterClient().chat(
            role="specialist",
            prompt_name="response_synthesizer",
            prompt_kwargs={"language": lang},
            user_content=reply,
        )
        if llm_res and llm_res.text:
            reply = f"{llm_res.text}\n\n{reply}"

    safe_reply, _ = run_output_guardrails(reply, verdicts, language=lang, defenses_enabled=defenses_enabled)

    # Persist to long-term memory ONLY when explicit opt-in consent=True is granted
    if state.get("memory_consent"):
        store = get_default_memory_store()
        store.save_profile(profile.enterprise_id, profile.model_dump(), consent=True)
        if submission and submission.get("ok") and submission.get("tracking_id"):
            store.record_application(
                profile.enterprise_id,
                tracking_id=str(submission["tracking_id"]),
                policy_id=str(submission.get("policy_id", "")),
                consent=True,
            )

    return {"final_response": safe_reply, "messages": [AIMessage(content=safe_reply)]}
