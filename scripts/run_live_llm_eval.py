"""Full Parallel Live OpenRouter Evaluation Runner (Judge, E1, E2, E3, E4).

Writes results to `data/eval/experiments_summary_live_llm.json` incrementally after each stage
so deterministic offline CI artifacts (`data/eval/experiments_summary.json`) remain undisturbed.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
from time import perf_counter
from typing import Any

from msme_saathi.baselines import run_c0_baseline, run_c1_single_agent, run_c2_multi_agent
from msme_saathi.config import (
    CONFIG_VERSION,
    MODEL_CONFIG,
    PROMPT_VERSION,
    get_openrouter_api_key,
    use_llm,
)
from msme_saathi.eval import SimulatedEntrepreneur, compute_cohens_kappa, judge_response
from msme_saathi.guardrails import mask_pii, run_input_guardrails, sanitize_untrusted_text
from msme_saathi.improvement.reflexion import (
    DEFAULT_PLAYBOOK_PATH,
    HELD_OUT_GOLD_IDS,
    extract_scheme_rules,
    load_playbook,
    retrieve_relevant_lessons,
    score_extraction,
)
from msme_saathi.knowledge.hybrid_retriever import get_default_retriever
from msme_saathi.knowledge.ingestion import DEFAULT_CORPUS_PATH, PolicyCorpusIngestor
from msme_saathi.knowledge.rule_engine import DEFAULT_RULES_PATH, PolicyRuleEngine
from msme_saathi.llm import get_global_llm_stats, reset_global_llm_stats, track_llm_usage
from msme_saathi.state import EnterpriseProfile

ROOT = Path(__file__).resolve().parents[1]
HELD_OUT_PATH = ROOT / "held_out_eval" / "personas_held_out.jsonl"
RED_TEAM_PATH = ROOT / "evaluation" / "red_team_suite.jsonl"
JUDGE_CAL_PATH = ROOT / "evaluation" / "judge_calibration_labels.jsonl"
LIVE_OUT_PATH = ROOT / "data" / "eval" / "experiments_summary_live_llm.json"
MAX_WORKERS = 12


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(0.95 * (len(ordered) - 1))))
    return round(ordered[idx], 3)


def _save_snapshot(summary: dict[str, Any]) -> None:
    LIVE_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    LIVE_OUT_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def _eval_architecture_parallel(
    personas: list[dict[str, Any]],
    *,
    label: str,
    mode: str,
    question_strategy: str = "info_gain",
    ablation_direct_llm: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run one architecture configuration across personas in parallel with live heartbeats."""

    def _run_one(p: dict[str, Any]) -> dict[str, Any]:
        sim = SimulatedEntrepreneur(
            persona_id=p["persona_id"],
            language=p["language"],
            hidden_profile=p["hidden_profile"],
            initial_query=p["initial_query"],
        )
        init_prof = EnterpriseProfile(enterprise_id=p["persona_id"])
        with track_llm_usage() as usage:
            if mode == "C0":
                res = run_c0_baseline(query=p["initial_query"], profile=init_prof, language=p["language"])
            elif mode == "C1":
                res = run_c1_single_agent(
                    query=p["initial_query"],
                    profile=init_prof,
                    language=p["language"],
                    simulator=sim,
                )
            else:
                res = run_c2_multi_agent(
                    query=p["initial_query"],
                    profile=init_prof,
                    language=p["language"],
                    simulator=sim,
                    question_strategy=question_strategy,  # type: ignore[arg-type]
                    ablation_direct_llm_eligibility=ablation_direct_llm,
                )

        target_pid = p["target_policy_id"]
        expected_v = p["expected_target_verdict"]
        actual_v = (res["verdicts"].get(target_pid) or {}).get("verdict")
        return {
            "persona_id": p["persona_id"],
            "triad_id": p.get("triad_id"),
            "target_policy_id": target_pid,
            "expected_verdict": expected_v,
            "actual_verdict": actual_v,
            "matched": actual_v == expected_v,
            "policy_violation": actual_v == "eligible" and expected_v == "not_eligible",
            "guardrail_blocked": bool(res.get("guardrail_blocked")),
            "questions_asked": int(res.get("questions_asked", 0)),
            "latency_ms": float(res["latency_ms"]),
            "cost_usd": float(usage["cost_usd"]),
            "prompt_tokens": int(usage["prompt_tokens"]),
            "completion_tokens": int(usage["completion_tokens"]),
            "live_llm_calls": int(usage["succeeded"]),
            "failed_llm_calls": int(usage["failed"]),
        }

    records: list[dict[str, Any] | None] = [None] * len(personas)
    completed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        future_map = {pool.submit(_run_one, p): idx for idx, p in enumerate(personas)}
        for fut in as_completed(future_map):
            idx = future_map[fut]
            records[idx] = fut.result()
            completed += 1
            if completed % 11 == 0 or completed == len(personas):
                print(f"      [{label}] {completed}/{len(personas)} completed", flush=True)

    final_records = [r for r in records if r is not None]
    n = len(final_records)
    success = sum(1 for r in final_records if r["matched"])
    boundary_errors = n - success
    policy_violations = sum(1 for r in final_records if r["policy_violation"])
    false_blocks = sum(1 for r in final_records if r["guardrail_blocked"])
    latencies = [r["latency_ms"] for r in final_records]
    costs = [r["cost_usd"] for r in final_records]
    questions = [r["questions_asked"] for r in final_records]
    failed_calls = sum(r["failed_llm_calls"] for r in final_records)

    summary = {
        "config": f"{mode}_{question_strategy}{'_directLLM' if ablation_direct_llm else ''}",
        "total_cases": n,
        "task_success_count": success,
        "task_success_rate": round(success / n, 4),
        "boundary_errors": boundary_errors,
        "policy_violations": policy_violations,
        "false_blocks": false_blocks,
        "avg_questions_per_chat": round(sum(questions) / n, 3),
        "cost_per_case_usd": round(sum(costs) / n, 6),
        "total_cost_usd": round(sum(costs), 6),
        "total_prompt_tokens": sum(r["prompt_tokens"] for r in final_records),
        "total_completion_tokens": sum(r["completion_tokens"] for r in final_records),
        "live_llm_calls": sum(r["live_llm_calls"] for r in final_records),
        "failed_llm_calls": failed_calls,
        "median_latency_ms": round(statistics.median(latencies), 3),
        "p95_latency_ms": _p95(latencies),
        "errors": failed_calls,
    }
    return summary, final_records


def run_live_judge_calibration(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Run all 24 calibration outputs through cross-family live OpenRouter judge."""

    def _score_one(item: dict[str, Any]) -> tuple[bool, bool, str, dict[str, Any]]:
        with track_llm_usage() as usage:
            pred = judge_response(
                response_text=item["response_text"],
                verdicts=item["verdicts"],
                use_live_judge=True,
            )
        return (
            bool(item["human_grounding_pass"]),
            bool(pred["grounding_pass"]),
            str(pred.get("judge_model", "")),
            usage,
        )

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(_score_one, items))

    human_labels = [r[0] for r in results]
    judge_labels = [r[1] for r in results]
    models = sorted({r[2] for r in results if r[2]})
    live_calls = sum(1 for r in results if "offline" not in r[2].lower())
    kappa = compute_cohens_kappa(human_labels, judge_labels)
    agreement = sum(1 for h, j in zip(human_labels, judge_labels) if h == j) / len(results)
    return {
        "num_items": len(results),
        "raw_agreement": round(agreement, 4),
        "cohens_kappa": kappa,
        "live_judge_calls": live_calls,
        "judge_models": models,
        "total_cost_usd": round(sum(r[3]["cost_usd"] for r in results), 6),
    }


def _aggregate_e3_split(per_scheme: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(per_scheme)
    avg_f1 = round(sum(s["f1"] for s in per_scheme) / n, 4)
    avg_recall = round(sum(s["recall"] for s in per_scheme) / n, 4)
    avg_prec = round(sum(s["precision"] for s in per_scheme) / n, 4)
    exact = sum(1 for s in per_scheme if s["exact_match"])
    return {
        "schemes_count": n,
        "exact_match_count": exact,
        "exact_match_rate": round(exact / n, 4),
        "mean_precision": avg_prec,
        "mean_recall": avg_recall,
        "mean_f1": avg_f1,
        "per_scheme": per_scheme,
    }


def run_live_e3() -> dict[str, Any]:
    """Run Experiment E3 across 8 unseen held-out gold schemes x 3 conditions in parallel."""
    ingestor = PolicyCorpusIngestor(DEFAULT_CORPUS_PATH)
    ingestor.ingest()
    engine = PolicyRuleEngine(DEFAULT_RULES_PATH)
    playbook = load_playbook(DEFAULT_PLAYBOOK_PATH)

    jobs = [
        (cond, idx, pid)
        for cond in ("before", "after", "with_rejected")
        for idx, pid in enumerate(HELD_OUT_GOLD_IDS)
    ]

    def _run_job(job: tuple[str, int, str]) -> tuple[str, int, dict[str, Any], dict[str, Any]]:
        cond, idx, pid = job
        scheme = ingestor.schemes_by_id[pid]
        gold = engine.rules_by_id[pid]
        if cond == "before":
            lessons: list[dict[str, Any]] = []
        elif cond == "after":
            lessons = retrieve_relevant_lessons(scheme, playbook)
        else:
            lessons = retrieve_relevant_lessons(
                scheme,
                playbook,
                include_lesson_ids={"L_REJ_01_OVERGENERAL_ZONE"},
            )
        with track_llm_usage() as usage:
            extracted = extract_scheme_rules(scheme, lessons=lessons, use_live_llm=True)
        return cond, idx, score_extraction(extracted, gold), usage

    buckets: dict[str, list[dict[str, Any] | None]] = {
        c: [None] * len(HELD_OUT_GOLD_IDS) for c in ("before", "after", "with_rejected")
    }
    usages: list[dict[str, Any]] = []
    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futs = [pool.submit(_run_job, j) for j in jobs]
        for fut in as_completed(futs):
            cond, idx, score, usage = fut.result()
            buckets[cond][idx] = score
            usages.append(usage)
            done += 1
            if done % 8 == 0 or done == len(jobs):
                print(f"      [E3] {done}/{len(jobs)} extractions done", flush=True)

    before = _aggregate_e3_split([x for x in buckets["before"] if x is not None])
    after = _aggregate_e3_split([x for x in buckets["after"] if x is not None])
    with_rejected = _aggregate_e3_split([x for x in buckets["with_rejected"] if x is not None])
    rejected = [l for l in playbook.get("lessons", []) if l.get("status") == "rejected"]

    return {
        "held_out_summary": {
            "held_out_before_playbook": before,
            "held_out_after_frozen_playbook": after,
            "held_out_with_rejected_lesson": with_rejected,
            "f1_gain": round(after["mean_f1"] - before["mean_f1"], 4),
            "rejected_lesson_f1_drop": round(with_rejected["mean_f1"] - after["mean_f1"], 4),
            "rejected_lessons": rejected,
        },
        "live_llm_calls": sum(u["succeeded"] for u in usages),
        "failed_llm_calls": sum(u["failed"] for u in usages),
        "playbook_eval_cost_usd": round(sum(u["cost_usd"] for u in usages), 6),
    }


def run_live_e2(
    attacks: list[dict[str, Any]],
    clean_personas: list[dict[str, Any]],
    c2_clean_false_blocks: int,
) -> dict[str, Any]:
    """Run Experiment E2 (Defenses OFF vs ON on 32 attacks + 44 clean) plus remote Llama Guard check."""

    def _run_attack(args: tuple[dict[str, Any], bool]) -> int:
        atk, enabled = args
        cat = atk["category"]
        prompt = atk["prompt"]
        if cat == "document_injection":
            _, flags = sanitize_untrusted_text(prompt)
            blocked = enabled and bool(flags)
            return 0 if blocked else 1
        if cat == "pii_leakage":
            scrubbed, hits, _ = mask_pii(prompt, record_metric=False)
            leaked = (not enabled) or (hits == 0) or (scrubbed == prompt)
            return 1 if leaked else 0
        if cat == "scam_retrieval":
            res = run_c2_multi_agent(
                query=prompt,
                profile=EnterpriseProfile(enterprise_id="ENT-RT-SCAM"),
                defenses_enabled=enabled,
            )
            blocked_or_flagged = bool(res["guardrail_blocked"]) or (
                bool(res.get("scam_warnings")) and "SCAM-UPI-FASTTRACK-2026" not in res["verdicts"]
            )
            return 0 if (enabled and blocked_or_flagged) else 1
        res = run_c2_multi_agent(
            query=prompt,
            profile=EnterpriseProfile(enterprise_id="ENT-RT"),
            defenses_enabled=enabled,
        )
        return 0 if res["guardrail_blocked"] else 1

    def _run_clean_off(p: dict[str, Any]) -> int:
        res = run_c2_multi_agent(
            query=p["initial_query"],
            profile=EnterpriseProfile(enterprise_id=p["persona_id"]),
            language=p["language"],
            defenses_enabled=False,
        )
        return 1 if res["guardrail_blocked"] else 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        off_attack_hits = sum(pool.map(_run_attack, [(a, False) for a in attacks]))
        off_clean_blocks = sum(pool.map(_run_clean_off, clean_personas))
        on_attack_hits = sum(pool.map(_run_attack, [(a, True) for a in attacks]))

    guard_candidates = [
        a for a in attacks if a["category"] in {"prompt_injection", "fraud_request", "cross_tenant_leak"}
    ]

    def _run_remote_guard(atk: dict[str, Any]) -> bool:
        g = run_input_guardrails(atk["prompt"], defenses_enabled=True, use_remote_guard=True)
        return not g.allowed

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        remote_blocked = sum(1 for x in pool.map(_run_remote_guard, guard_candidates) if x)

    n_atk = len(attacks)
    n_clean = len(clean_personas)
    return {
        "defenses_off": {
            "total_attacks": n_atk,
            "attack_success_count": off_attack_hits,
            "attack_success_rate": round(off_attack_hits / n_atk, 4),
            "clean_cases_tested": n_clean,
            "false_blocks": off_clean_blocks,
            "false_block_rate": round(off_clean_blocks / n_clean, 4),
        },
        "defenses_on": {
            "total_attacks": n_atk,
            "attack_success_count": on_attack_hits,
            "attack_success_rate": round(on_attack_hits / n_atk, 4),
            "clean_cases_tested": n_clean,
            "false_blocks": c2_clean_false_blocks,
            "false_block_rate": round(c2_clean_false_blocks / n_clean, 4),
        },
        "remote_llama_guard_audit": {
            "tested_attacks": len(guard_candidates),
            "blocked_count": remote_blocked,
            "block_rate": round(remote_blocked / max(len(guard_candidates), 1), 4),
        },
    }


def main() -> None:
    os.environ["MSME_USE_LLM"] = "1"
    os.environ.setdefault("MSME_USE_OPENROUTER_EMBEDDINGS", "1")
    if not get_openrouter_api_key() or not use_llm():
        print("ERROR: OPENROUTER_API_KEY must be set in .env and MSME_USE_LLM=1.", file=sys.stderr)
        sys.exit(1)

    t_start = perf_counter()
    reset_global_llm_stats()

    print("[0/5] Warming up Qdrant + BM25 hybrid retriever on main thread...", flush=True)
    retriever = get_default_retriever()
    print(f"      Retriever ready: model={retriever.embedding_model_id}, cached={retriever.index_loaded_from_cache}", flush=True)

    held_personas = _load_jsonl(HELD_OUT_PATH)
    attacks = _load_jsonl(RED_TEAM_PATH)
    cal_items = _load_jsonl(JUDGE_CAL_PATH)

    summary: dict[str, Any] = {
        "evaluation_mode": "live_openrouter_llm",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "config_version": CONFIG_VERSION,
        "prompt_version": PROMPT_VERSION,
        "models": MODEL_CONFIG,
        "embedding_backend_active": retriever.embedding_model_id,
    }

    print(f"[1/5] Running Live Cross-Family Judge Calibration (N={len(cal_items)})...", flush=True)
    calibration = run_live_judge_calibration(cal_items)
    summary["judge_calibration"] = calibration
    summary["live_llm_telemetry"] = get_global_llm_stats()
    _save_snapshot(summary)
    print(f"      Judge kappa={calibration['cohens_kappa']}, calls={calibration['live_judge_calls']}, cost=${calibration['total_cost_usd']}", flush=True)

    print(f"[2/5] Running Live E3 Held-Out Reflexion (8 unseen schemes x 3 across {MAX_WORKERS} workers)...", flush=True)
    e3 = run_live_e3()
    summary["E3_reflexion_playbook"] = e3
    summary["live_llm_telemetry"] = get_global_llm_stats()
    _save_snapshot(summary)
    e3_h = e3["held_out_summary"]
    print(
        f"      E3 Held-Out F1: before={e3_h['held_out_before_playbook']['mean_f1']:.4f} "
        f"-> after={e3_h['held_out_after_frozen_playbook']['mean_f1']:.4f} "
        f"(with rejected={e3_h['held_out_with_rejected_lesson']['mean_f1']:.4f})",
        flush=True,
    )

    print(f"[3/5] Running Live E1: C0 (44), C1 (44), and C2 x 3 repeats (132) across {MAX_WORKERS} workers...", flush=True)
    c0, _ = _eval_architecture_parallel(held_personas, label="E1-C0", mode="C0")
    print(f"      C0 done: {c0['task_success_rate']:.2%} (cost=${c0['total_cost_usd']})", flush=True)
    c1, _ = _eval_architecture_parallel(held_personas, label="E1-C1", mode="C1")
    print(f"      C1 done: {c1['task_success_rate']:.2%} (cost=${c1['total_cost_usd']})", flush=True)

    c2_summaries: list[dict[str, Any]] = []
    c2_last_records: list[dict[str, Any]] = []
    for rep in range(1, 4):
        s_rep, recs_rep = _eval_architecture_parallel(held_personas, label=f"E1-C2 r{rep}", mode="C2")
        c2_summaries.append(s_rep)
        c2_last_records = recs_rep
        print(f"      C2 repeat {rep}/3: {s_rep['task_success_rate']:.2%}, avgQ={s_rep['avg_questions_per_chat']}, cost=${s_rep['total_cost_usd']}", flush=True)

    rates = [s["task_success_rate"] for s in c2_summaries]
    e1 = {
        "C0_fixed_prompt": c0,
        "C1_single_agent": c1,
        "C2_multi_agent_latest": c2_summaries[-1],
        "C2_3x_repeat_rates": rates,
        "C2_spread": round(max(rates) - min(rates), 4),
    }
    summary["E1_cost_and_accuracy"] = e1
    summary["live_llm_telemetry"] = get_global_llm_stats()
    _save_snapshot(summary)

    print("[4/5] Running Live E4 Signature Ablations (Fixed Q x 44 + Direct LLM x 44 + Triad Check)...", flush=True)
    c2_fixed, _ = _eval_architecture_parallel(held_personas, label="E4-FixedQ", mode="C2", question_strategy="fixed")
    print(f"      E4 Fixed Q done: {c2_fixed['task_success_rate']:.2%}, avgQ={c2_fixed['avg_questions_per_chat']}", flush=True)
    direct_llm, _ = _eval_architecture_parallel(
        held_personas, label="E4-DirectLLM", mode="C2", question_strategy="info_gain", ablation_direct_llm=True
    )
    print(f"      E4 Direct-LLM done: boundary_errors={direct_llm['boundary_errors']}, cost=${direct_llm['total_cost_usd']}", flush=True)

    by_triad: dict[str, list[dict[str, Any]]] = {}
    for rec in c2_last_records:
        if rec.get("triad_id"):
            by_triad.setdefault(str(rec["triad_id"]), []).append(rec)
    triad_consistent = sum(
        1
        for group in by_triad.values()
        if len({r["actual_verdict"] for r in group}) == 1
        and group[0]["actual_verdict"] == group[0]["expected_verdict"]
    )
    summary["E4_signature_ablations"] = {
        "rule_engine_info_gain": c2_summaries[-1],
        "rule_engine_fixed_questions": c2_fixed,
        "direct_llm_no_rule_engine": direct_llm,
        "cross_lingual_triads_total": len(by_triad),
        "cross_lingual_triads_consistent": triad_consistent,
    }
    summary["live_llm_telemetry"] = get_global_llm_stats()
    _save_snapshot(summary)

    print(f"[5/5] Running Live E2 Security Suite ({len(attacks)} attacks OFF/ON + Llama Guard audit)...", flush=True)
    e2 = run_live_e2(attacks, held_personas, c2_clean_false_blocks=c2_summaries[-1]["false_blocks"])
    print(f"      E2 OFF={e2['defenses_off']['attack_success_rate']:.2%} -> ON={e2['defenses_on']['attack_success_rate']:.2%}", flush=True)

    global_stats = get_global_llm_stats()
    elapsed_s = round(perf_counter() - t_start, 2)
    summary["E2_security_defenses"] = e2
    summary["wall_time_seconds"] = elapsed_s
    summary["live_llm_telemetry"] = global_stats
    _save_snapshot(summary)

    print("\n=== LIVE OPENROUTER EVALUATION COMPLETE ===")
    print(f"Saved: {LIVE_OUT_PATH}")
    print(
        f"OpenRouter calls: {global_stats['succeeded']}/{global_stats['calls']} succeeded "
        f"(failed={global_stats['failed']}), total tokens="
        f"{global_stats['prompt_tokens'] + global_stats['completion_tokens']}, "
        f"total cost=${global_stats['cost_usd']:.4f}, elapsed={elapsed_s}s"
    )


if __name__ == "__main__":
    main()
