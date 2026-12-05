"""Supervisor + Planner node: maintains visible ExecutionPlan, routes specialists, and replans."""

from __future__ import annotations

from typing import Any

from msme_saathi.agents.question_planner import select_question_fields
from msme_saathi.memory import is_forget_me_request, trim_or_summarize_messages
from msme_saathi.memory.store import get_default_memory_store
from msme_saathi.state import (
    AgentHandoff,
    EnterpriseProfile,
    ExecutionPlan,
    MSMEState,
    PlanStage,
    ReplanRecord,
)
from msme_saathi.telemetry import record_questions, record_verdict_outcome


def _replan(plan: ExecutionPlan, trigger: str, reason: str, stages: list[PlanStage]) -> ExecutionPlan:
    updated = plan.model_copy(deep=True)
    updated.version += 1
    for stage in stages:
        updated.set_status(stage, "needs_replan")
    updated.replans.append(ReplanRecord(version=updated.version, trigger=trigger, reason=reason))
    return updated


def supervisor_planner_node(state: MSMEState) -> dict[str, Any]:
    """Decide the next specialist, manage short-term trimming, handle forget-me & replanning branches."""
    plan = (state.get("plan") or ExecutionPlan()).model_copy(deep=True)
    profile = state.get("profile") or EnterpriseProfile()
    user_query = state.get("user_query", "")
    verdicts = state.get("verdicts", {})
    intake_turns = state.get("intake_turns", 0)
    replan_reason = state.get("replan_reason")

    # Short-term context management when message history grows long
    trimmed_update: dict[str, Any] = {}
    raw_messages = state.get("messages") or []
    if len(raw_messages) > 8:
        trimmed = trim_or_summarize_messages(raw_messages, max_recent_messages=6, max_tokens=1200)
        if len(trimmed) < len(raw_messages):
            trimmed_update["messages"] = trimmed

    # Privacy command: "Forget my enterprise data" (EN/HI/MR) erases long-term memory immediately
    if not state.get("forget_requested", False) and is_forget_me_request(user_query):
        get_default_memory_store().forget_me(profile.enterprise_id)
        for stage in ("profile", "candidate_schemes", "rules", "documents", "draft"):
            plan.set_status(stage, "skipped")
        return {
            **trimmed_update,
            "plan": plan,
            "forget_requested": True,
            "next_node": "response_synthesizer",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="response_synthesizer",
                    stage="synthesis",
                    summary="Executed 'Forget my enterprise data' erasure in EnterpriseMemoryStore.",
                )
            ],
        }

    # Input guardrail refusal: skip downstream tools & respond safely
    if state.get("guardrail_blocked", False):
        for stage in ("candidate_schemes", "rules", "documents", "draft"):
            plan.set_status(stage, "skipped")
        plan.set_status("profile", "completed")
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "response_synthesizer",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="response_synthesizer",
                    stage="synthesis",
                    summary="Guardrail blocked unsafe request; synthesizing safe refusal.",
                )
            ],
        }

    # Replan Branch 1a: Human reviewer chose a different eligible scheme at the approval gate
    if replan_reason == "scheme_switch":
        chosen_pid = state.get("selected_policy_id")
        plan = _replan(
            plan,
            trigger="approval_gate_scheme_switch",
            reason=f"User selected preferred scheme {chosen_pid}; regenerating draft and approval challenge.",
            stages=["draft"],
        )
        plan.set_status("draft", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "replan_reason": None,
            "draft_application": None,
            "approval_decision": None,
            "next_node": "application_draft",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="application_draft",
                    stage="draft",
                    summary=f"User switched preferred scheme to {chosen_pid}; staging new draft.",
                )
            ],
        }

    # Replan Branch 1b: User uploaded documents at the approval gate -> re-run document_checker & draft
    if replan_reason == "documents_updated":
        plan = _replan(
            plan,
            trigger="documents_uploaded",
            reason="User uploaded supporting documents; re-running document validation and refreshing draft.",
            stages=["documents", "draft"],
        )
        plan.set_status("documents", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "replan_reason": None,
            "document_report": None,
            "draft_application": None,
            "approval_decision": None,
            "human_referral_reason": None,
            "next_node": "document_checker",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="document_checker",
                    stage="documents",
                    summary="Re-validating newly uploaded compliance documents.",
                )
            ],
        }

    # Replan Branch 1b: Human reviewer chose `edit` at the approval gate
    if replan_reason == "human_edit":
        plan = _replan(
            plan,
            trigger="approval_gate_edit",
            reason="Human edited application details; re-evaluating rules and regenerating draft.",
            stages=["rules", "documents", "draft"],
        )
        return {
            **trimmed_update,
            "plan": plan,
            "replan_reason": None,
            "eligibility_checked": False,
            "verdicts": {},
            "document_report": None,
            "draft_application": None,
            "approval_decision": None,
            "next_node": "eligibility_analyst",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="eligibility_analyst",
                    stage="rules",
                    summary="Replan after human edit at approval gate.",
                )
            ],
        }

    # Step 1: Initial profile intake
    if not state.get("intake_done", False):
        plan.set_status("profile", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "intake_agent",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="intake_agent",
                    stage="profile",
                    summary="Extract typed EnterpriseProfile and screen with input guardrails.",
                )
            ],
        }

    # Step 2 & 3: Search candidate policies & run rule engine
    if not state.get("eligibility_checked", False):
        plan.set_status("profile", "completed")
        plan.set_status("candidate_schemes", "in_progress")
        plan.set_status("rules", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "eligibility_analyst",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="eligibility_analyst",
                    stage="rules",
                    summary="Search candidate policies and evaluate deterministic eligibility rules.",
                )
            ],
        }

    eligible = [v for v in verdicts.values() if v.get("verdict") == "eligible"]
    cant_tell = [v for v in verdicts.values() if v.get("verdict") == "cant_tell"]

    # Replan Branch 2: `cant_tell` verdicts -> ask minimal targeted question via chosen strategy
    # Both `info_gain` and `fixed` use the exact same `max_fields_per_question` so E4 is unconfounded.
    strategy = state.get("question_strategy", "info_gain")
    max_fields = int(state.get("max_fields_per_question", 2))
    max_turns = 8
    if cant_tell and intake_turns < max_turns:
        top_fields = select_question_fields(
            verdicts,
            profile,
            strategy=strategy,
            max_fields=max_fields,
        )
        if top_fields:
            plan = _replan(
                plan,
                trigger="cant_tell_missing_fields",
                reason=f"Missing {top_fields} for {len(cant_tell)} scheme(s); routing back to Intake ({strategy}).",
                stages=["profile", "rules"],
            )
            plan.set_status("profile", "in_progress")
            return {
                **trimmed_update,
                "plan": plan,
                "pending_missing_fields": top_fields,
                "next_node": "intake_agent",
                "handoffs": [
                    AgentHandoff(
                        from_agent="supervisor_planner",
                        to_agent="intake_agent",
                        stage="profile",
                        summary=f"Ask {strategy} follow-up question for {top_fields}.",
                    )
                ],
            }

    # Replan Branch 3: Zero eligible schemes under state filter -> broaden to central schemes
    if not eligible and not state.get("search_broadened", False):
        plan = _replan(
            plan,
            trigger="zero_eligible_broaden_search",
            reason="No state schemes qualified; broadening search to central MSME schemes.",
            stages=["candidate_schemes", "rules"],
        )
        plan.set_status("candidate_schemes", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "search_broadened": True,
            "eligibility_checked": False,
            "verdicts": {},
            "next_node": "eligibility_analyst",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="eligibility_analyst",
                    stage="candidate_schemes",
                    summary="Broaden search to pan-India Central MSME schemes.",
                )
            ],
        }

    if not eligible:
        plan.set_status("candidate_schemes", "completed")
        plan.set_status("rules", "completed")
        plan.set_status("documents", "skipped")
        plan.set_status("draft", "skipped")
        record_questions(len(state.get("questions_asked", [])))
        for v in verdicts.values():
            record_verdict_outcome(str(v.get("verdict", "cant_tell")))
        referral = (
            "One or more schemes remain 'cant_tell'; referring to DIC officer for manual check."
            if cant_tell
            else None
        )
        return {
            **trimmed_update,
            "plan": plan,
            "human_referral_reason": referral or state.get("human_referral_reason"),
            "next_node": "response_synthesizer",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="response_synthesizer",
                    stage="synthesis",
                    summary="No eligible schemes; synthesizing clause-cited explanation.",
                )
            ],
        }

    plan.set_status("profile", "completed")
    plan.set_status("candidate_schemes", "completed")
    plan.set_status("rules", "completed")

    # Step 4: Document check
    if state.get("document_report") is None:
        plan.set_status("documents", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "document_checker",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="document_checker",
                    stage="documents",
                    summary=f"Verify checklists & uploaded docs for {len(eligible)} eligible scheme(s).",
                )
            ],
        }
    plan.set_status("documents", "completed")

    # Step 5: Draft -> Approval Gate (interrupt) -> Submit
    if state.get("draft_application") is None:
        preferred_id = state.get("selected_policy_id")
        eligible_by_id = {v["policy_id"]: v for v in eligible}
        chosen = (
            eligible_by_id[preferred_id]
            if preferred_id and preferred_id in eligible_by_id
            else max(eligible, key=lambda v: v.get("estimated_subsidy_inr") or 0)
        )
        plan.set_status("draft", "in_progress")
        return {
            **trimmed_update,
            "plan": plan,
            "selected_policy_id": chosen["policy_id"],
            "next_node": "application_draft",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="application_draft",
                    stage="draft",
                    summary=f"Stage draft payload for {chosen['policy_id']}.",
                )
            ],
        }

    approval = state.get("approval_decision")
    if approval is None:
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "approval_gate",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="approval_gate",
                    stage="approval",
                    summary="Pause at HMAC-signed approval gate before portal write.",
                )
            ],
        }

    if approval.get("decision") == "reject":
        plan.set_status("draft", "skipped")
        record_questions(len(state.get("questions_asked", [])))
        for v in verdicts.values():
            record_verdict_outcome(str(v.get("verdict", "cant_tell")))
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "response_synthesizer",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="response_synthesizer",
                    stage="synthesis",
                    summary="Draft rejected by human; synthesizing final summary.",
                )
            ],
        }

    if approval.get("decision") == "approve" and state.get("submission_result") is None:
        return {
            **trimmed_update,
            "plan": plan,
            "next_node": "application_submit",
            "handoffs": [
                AgentHandoff(
                    from_agent="supervisor_planner",
                    to_agent="application_submit",
                    stage="draft",
                    summary="Human signed approval granted; submitting application.",
                )
            ],
        }

    plan.set_status("draft", "completed")
    record_questions(len(state.get("questions_asked", [])))
    for v in verdicts.values():
        record_verdict_outcome(str(v.get("verdict", "cant_tell")))
    return {
        **trimmed_update,
        "plan": plan,
        "next_node": "response_synthesizer",
        "handoffs": [
            AgentHandoff(
                from_agent="supervisor_planner",
                to_agent="response_synthesizer",
                stage="synthesis",
                summary="Workflow complete; compiling final cited response.",
            )
        ],
    }
