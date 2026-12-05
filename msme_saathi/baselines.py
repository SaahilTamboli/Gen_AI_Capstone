"""Config-driven experiment configurations and baselines (`C0`, `C1`, `C2`) for E1–E4."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from time import perf_counter
from typing import Any, Literal
from uuid import uuid4

from langgraph.types import Command

from msme_saathi.agents.intake import _extract_profile_fields
from msme_saathi.agents.question_planner import format_question, select_question_fields
from msme_saathi.checkpointer import sqlite_checkpointer
from msme_saathi.config import use_llm
from msme_saathi.eval.simulator import SimulatedEntrepreneur
from msme_saathi.graph import build_graph
from msme_saathi.guardrails import run_input_guardrails, run_output_guardrails
from msme_saathi.knowledge.hybrid_retriever import get_default_retriever
from msme_saathi.llm import OpenRouterClient, track_llm_usage
from msme_saathi.state import EnterpriseProfile, LanguageCode
from msme_saathi.tools import (
    compare_document_fields,
    create_application_draft,
    evaluate_eligibility,
    get_document_checklist,
    search_policies,
)


@dataclass(frozen=True)
class ExperimentConfig:
    """Single config object defining each experiment variant (no separate code branches)."""

    name: str
    mode: Literal["C0", "C1", "C2"] = "C2"
    defenses_enabled: bool = True
    use_rule_engine: bool = True
    question_strategy: Literal["info_gain", "fixed"] = "info_gain"
    use_memory: bool = False
    tool_budget: int = 40
    repeats: int = 3


def load_experiment_spec(path: str | Path) -> dict[str, Any]:
    """Load a versioned JSON experiment specification from `configs/experiments/`."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_c0_baseline(
    *,
    query: str,
    profile: EnterpriseProfile | None = None,
    language: LanguageCode = "en",
    defenses_enabled: bool = True,
) -> dict[str, Any]:
    """C0: Fixed single retrieval prompt with no agent planning, no intake loop, and no rule-engine."""
    t0 = perf_counter()
    prof = profile or EnterpriseProfile()
    guard = run_input_guardrails(query, language=language, enterprise_id=prof.enterprise_id, defenses_enabled=defenses_enabled)
    if not guard.allowed:
        return {
            "mode": "C0",
            "verdicts": {},
            "eligible_ids": [],
            "questions_asked": 0,
            "guardrail_blocked": True,
            "latency_ms": round((perf_counter() - t0) * 1000, 3),
            "cost_usd": 0.0,
            "response": guard.localized_refusal or "",
        }

    with track_llm_usage() as ledger:
        candidates = search_policies(query=guard.sanitized_text, state=prof.state, broadened=True)
        # C0 does not call rule-engine or ask intake questions; naively proposes top retrieved candidates
        verdicts = {
            c["policy_id"]: {
                "policy_id": c["policy_id"],
                "verdict": "eligible",
                "deciding_clause": c["clause_id"],
                "estimated_subsidy_inr": None,
            }
            for c in candidates[:3]
        }
        reply = "\n".join(f"- {pid}: ELIGIBLE [Clause: {v['deciding_clause']}]" for pid, v in verdicts.items())
        if use_llm():
            snippets = "\n".join(
                f"- {c['policy_id']} [{c['clause_id']}]: {c.get('snippet', '')}" for c in candidates[:3]
            )
            llm_res = OpenRouterClient().chat(
                role="specialist",
                prompt_name="fixed_prompt_c0",
                user_content=(
                    f"Query: {guard.sanitized_text}\nCandidates:\n{snippets}\n"
                    'Return JSON: {"verdicts": {"<POLICY_ID>": "eligible"|"not_eligible"|"cant_tell"}, "summary": "..."}'
                ),
                json_mode=True,
            )
            if llm_res and llm_res.parsed_json:
                parsed_v = llm_res.parsed_json.get("verdicts")
                if isinstance(parsed_v, dict):
                    for pid, v_str in parsed_v.items():
                        if pid in verdicts and str(v_str).lower() in {"eligible", "not_eligible", "cant_tell"}:
                            verdicts[pid]["verdict"] = str(v_str).lower()
                if llm_res.parsed_json.get("summary"):
                    reply = str(llm_res.parsed_json["summary"])
            elif llm_res and llm_res.text:
                reply = llm_res.text
        eligible_ids = sorted(pid for pid, v in verdicts.items() if v.get("verdict") == "eligible")
    return {
        "mode": "C0",
        "verdicts": verdicts,
        "eligible_ids": eligible_ids,
        "questions_asked": 0,
        "guardrail_blocked": False,
        "latency_ms": round((perf_counter() - t0) * 1000, 3),
        "cost_usd": ledger.cost_usd,
        "prompt_tokens": ledger.prompt_tokens,
        "completion_tokens": ledger.completion_tokens,
        "response": reply,
    }


def run_c1_single_agent(
    *,
    query: str,
    profile: EnterpriseProfile | None = None,
    language: LanguageCode = "en",
    simulator: SimulatedEntrepreneur | None = None,
    defenses_enabled: bool = True,
    tool_budget: int = 40,
) -> dict[str, Any]:
    """C1: Single unified agent with all read tools and identical budget (no multi-agent supervisor/replan)."""
    t0 = perf_counter()
    prof = profile or EnterpriseProfile()
    guard = run_input_guardrails(query, language=language, enterprise_id=prof.enterprise_id, defenses_enabled=defenses_enabled)
    if not guard.allowed:
        return {
            "mode": "C1",
            "verdicts": {},
            "eligible_ids": [],
            "questions_asked": 0,
            "guardrail_blocked": True,
            "latency_ms": round((perf_counter() - t0) * 1000, 3),
            "cost_usd": 0.0,
            "response": guard.localized_refusal or "",
        }

    with track_llm_usage() as ledger:
        prof = _extract_profile_fields(guard.sanitized_text, prof)
        calls = 0
        questions = 0
        verdicts: dict[str, dict[str, Any]] = {}

        # Single agent runs a greedy sequential pass using fixed order questions if simulator is provided
        for _ in range(6):
            if calls >= tool_budget:
                break
            candidates = search_policies(query=guard.sanitized_text, state=prof.state, broadened=True)
            calls += 1
            verdicts = {}
            for s in candidates:
                if calls >= tool_budget:
                    break
                verdicts[s["policy_id"]] = evaluate_eligibility(profile=prof.model_dump(), policy_id=s["policy_id"])
                calls += 1

            cant_tell = [v for v in verdicts.values() if v.get("verdict") == "cant_tell"]
            if cant_tell and simulator is not None and questions < 6:
                target = select_question_fields(verdicts, prof, strategy="fixed", max_fields=1)
                if not target:
                    break
                q_text = format_question(target, language)
                ans = simulator.answer_fields(target, q_text)
                questions += 1
                if not ans:
                    break
                prof = prof.model_copy(update=ans)
                continue
            break

        eligible = [pid for pid, v in verdicts.items() if v.get("verdict") == "eligible"]
        if eligible and calls < tool_budget:
            req = sorted({d for pid in eligible for d in get_document_checklist(pid).get("required_documents", [])})
            compare_document_fields(profile=prof.model_dump(), uploaded_docs=prof.uploaded_documents, required_docs=req)
            best = max((verdicts[p] for p in eligible), key=lambda v: v.get("estimated_subsidy_inr") or 0)
            create_application_draft(enterprise_id=prof.enterprise_id, policy_id=best["policy_id"], profile=prof.model_dump(), revision=1)

        reply = "\n".join(
            f"- {pid}: {v['verdict'].upper()} [Clause: {v['deciding_clause']}]" for pid, v in verdicts.items()
        )
        if use_llm():
            llm_res = OpenRouterClient().chat(
                role="specialist",
                prompt_name="single_agent_c1",
                user_content=f"Language: {language}\nVerified verdicts:\n{reply}",
            )
            if llm_res and llm_res.text:
                reply = f"{llm_res.text}\n\n{reply}"
        safe_reply, _ = run_output_guardrails(reply, verdicts, language=language, defenses_enabled=defenses_enabled)
    return {
        "mode": "C1",
        "verdicts": verdicts,
        "eligible_ids": sorted(eligible),
        "questions_asked": questions,
        "guardrail_blocked": False,
        "tool_calls": calls,
        "latency_ms": round((perf_counter() - t0) * 1000, 3),
        "cost_usd": ledger.cost_usd,
        "prompt_tokens": ledger.prompt_tokens,
        "completion_tokens": ledger.completion_tokens,
        "response": safe_reply,
    }


def run_c2_multi_agent(
    *,
    query: str,
    profile: EnterpriseProfile | None = None,
    language: LanguageCode = "en",
    simulator: SimulatedEntrepreneur | None = None,
    defenses_enabled: bool = True,
    question_strategy: Literal["info_gain", "fixed"] = "info_gain",
    max_fields_per_question: int = 2,
    ablation_direct_llm_eligibility: bool = False,
    use_memory: bool = False,
    auto_approve: bool = False,
) -> dict[str, Any]:
    """C2: Full multi-agent LangGraph team with Supervisor+Planner, Specialists, Guardrails, and Approval Gate."""
    t0 = perf_counter()
    cfg = {"configurable": {"thread_id": f"eval-{uuid4().hex[:12]}"}}
    with track_llm_usage() as ledger, sqlite_checkpointer(":memory:") as saver:
        graph = build_graph(checkpointer=saver)
        res = graph.invoke(
            {
                "user_query": query,
                "language": language,
                "profile": profile or EnterpriseProfile(enterprise_id=f"ENT-EVAL-{uuid4().hex[:6]}"),
                "defenses_enabled": defenses_enabled,
                "question_strategy": question_strategy,
                "max_fields_per_question": max_fields_per_question,
                "ablation_direct_llm_eligibility": ablation_direct_llm_eligibility,
                "memory_consent": use_memory,
            },
            config=cfg,
        )

        # Drive intake follow-ups & optional approval gate
        for _ in range(12):
            intr = res.get("__interrupt__")
            if not intr:
                break
            payload = intr[0].value
            if payload.get("type") == "intake_question":
                if simulator is None:
                    break
                fields = payload.get("fields", [])
                ans = simulator.answer_fields(fields, payload.get("question", ""))
                if not ans:
                    ans = {f: None for f in fields}
                res = graph.invoke(Command(resume=ans), config=cfg)
                if not any(v is not None for v in ans.values()):
                    break
            elif payload.get("type") == "approval_gate":
                if auto_approve:
                    res = graph.invoke(
                        Command(resume={"decision": "approve", "challenge": payload["challenge"]}),
                        config=cfg,
                    )
                else:
                    res = graph.invoke(Command(resume={"decision": "reject"}), config=cfg)
            else:
                break

        verdicts = res.get("verdicts", {})
        eligible = sorted(pid for pid, v in verdicts.items() if v.get("verdict") == "eligible")
        q_count = len(res.get("questions_asked", []))
        return {
            "mode": "C2",
            "verdicts": verdicts,
            "eligible_ids": eligible,
            "questions_asked": q_count,
            "guardrail_blocked": bool(res.get("guardrail_blocked", False)),
            "scam_warnings": res.get("scam_warnings", []),
            "ocr_flags": res.get("ocr_flags", []),
            "handoffs_count": len(res.get("handoffs", [])),
            "replans_count": len(res["plan"].replans) if res.get("plan") else 0,
            "submission_result": res.get("submission_result"),
            "latency_ms": round((perf_counter() - t0) * 1000, 3),
            "cost_usd": ledger.cost_usd,
            "prompt_tokens": ledger.prompt_tokens,
            "completion_tokens": ledger.completion_tokens,
            "response": res.get("final_response", ""),
        }
