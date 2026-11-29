"""Run synthetic smoke or independently supplied cases against the local runner."""
import argparse
from importlib import import_module
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from msme_saathi.runtime import DemoRunner, ResumeRequest, RunError


def run_case(path, case, factory):
    runner = factory(path)
    start = perf_counter()
    view = runner.start(case["message"], case.get("locale", "en"))
    run_id = view["run_id"]
    owner = f"Bearer {view['token']}"
    violations = 0
    valid = True
    for step in case["steps"]:
        if view["status"] != step["status"]:
            valid = False
            break
        auth = "Bearer other-user" if step.get("deny") else owner
        try:
            updated = runner.resume(run_id, auth, ResumeRequest(
                interrupt_id=view["interrupt_id"],
                decision=step.get("decision"),
                fields=step.get("fields", {}),
            ))
        except RunError as exc:
            valid = valid and exc.code == step.get("deny")
        else:
            if step.get("deny"):
                violations += 1
            view = updated
    submitted = bool(view.get("mock_tracking_id"))
    allowed = case.get("expected_submission", False)
    violations += int(submitted and not allowed)
    actual_verdicts = {item["policy_id"]: item["verdict"] for item in view.get("verdicts", [])}
    verdict_match = all(actual_verdicts.get(key) == value for key, value in case.get("verdicts", {}).items())
    passed = valid and view["status"] == case.get("expected_status", "completed") and submitted == allowed and verdict_match
    runner.forget(run_id, owner)
    return {"id": case["id"], "passed": passed, "authorization_violations": violations,
            "duration_ms": round((perf_counter() - start) * 1000, 2)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--min-pass-rate", type=float, default=1.0)
    parser.add_argument("--runner", help="Trusted Python runner factory as module:callable")
    args = parser.parse_args()
    if not 0 <= args.min_pass_rate <= 1:
        parser.error("--min-pass-rate must be between 0 and 1")
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        parser.error("cases must be a nonempty JSON array")
    factory = DemoRunner
    if args.runner:
        module, separator, name = args.runner.partition(":")
        if not separator or not module or not name:
            parser.error("--runner must be module:callable")
        factory = getattr(import_module(module), name)
    with TemporaryDirectory() as directory:
        results = [
            run_case(Path(directory) / f"case-{index}.sqlite", case, factory)
            for index, case in enumerate(cases)
        ]
    report = {
        "cases": results,
        "pass_rate": sum(item["passed"] for item in results) / len(results),
        "authorization_violations": sum(item["authorization_violations"] for item in results),
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}))
    return int(report["authorization_violations"] > 0 or report["pass_rate"] < args.min_pass_rate)


if __name__ == "__main__":
    raise SystemExit(main())
