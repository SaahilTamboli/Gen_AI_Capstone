"""Application Agent nodes: Draft -> Approval Gate (interrupt) -> Submit -> Final Reply."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import ValidationError

from msme_saathi.approval import ACTION, current, matches, new_review, signature
from msme_saathi.state import EnterpriseProfile, MSMEState
from msme_saathi.tools import create_application_draft, submit_application


def application_draft_node(state: MSMEState) -> dict[str, Any]:
    """Prepare the subsidy draft payload via `mock-portal.create_application_draft`."""
    profile = state.get("profile") or EnterpriseProfile()
    policy_id = state.get("selected_policy_id") or "UNKNOWN"
    revision = state.get("draft_revision", 0) + 1

    draft = create_application_draft(
        enterprise_id=profile.enterprise_id,
        policy_id=policy_id,
        profile=profile.model_dump(),
        revision=revision,
    )
    return {
        "draft_application": draft, "draft_revision": revision,
        "approval_decision": None, "approval_review": new_review(),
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
    if action in ("approve", "edit") and (
        not current(review) or not matches(decision.get("challenge"), challenge)
    ):
        return {"approval_decision": {"decision": "reject", "reason": "Invalid or expired review"}}
    if action == "approve":
        token = signature("grant", *binding)
        return {"approval_decision": {"decision": "approve", "approval_token": token}}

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
        }

    return {"approval_decision": {"decision": "reject", "reason": "Rejected by reviewer"}}


def application_submit_node(state: MSMEState, config: RunnableConfig) -> dict[str, Any]:
    """Submit the approved draft via `mock-portal.submit_application` (write access isolated here)."""
    draft = state.get("draft_application")
    approval = state.get("approval_decision") or {}
    result = submit_application(
        draft_id=draft["draft_id"],
        payload=draft["payload"],
        approval_token=approval.get("approval_token") if approval.get("decision") == "approve" else None,
        review=state.get("approval_review"),
        thread_id=config.get("configurable", {}).get("thread_id"),
    )
    return {"submission_result": result}


def response_synthesizer_node(state: MSMEState) -> dict[str, Any]:
    """Compile a concise, clause-cited final summary."""
    plan = state.get("plan")
    verdicts = state.get("verdicts", {})
    doc_report = state.get("document_report")
    submission = state.get("submission_result")

    lines = [f"Plan v{plan.version} (replans: {len(plan.replans)})" if plan else "Plan: N/A"]
    for v in verdicts.values():
        lines.append(f"- {v['policy_id']}: {v['verdict'].upper()} [Clause: {v['deciding_clause']}]")
    if doc_report and doc_report.get("mismatches"):
        lines.append(f"- Document Mismatches: {len(doc_report['mismatches'])} (DIC review required)")
    if submission and submission.get("ok"):
        lines.append(f"- Submitted to mock portal: {submission['tracking_id']}")
    else:
        lines.append("- Submission: Not submitted")

    reply = "\n".join(lines)
    return {"final_response": reply, "messages": [AIMessage(content=reply)]}
