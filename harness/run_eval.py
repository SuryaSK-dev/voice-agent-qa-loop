"""CLI runner for text simulation QA with dry-run, checkpointing, and resume."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import time
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors

from harness.agent import load_system_prompt, run_scenario
from harness.caller import estimate_max_turns
from harness.scorer import FAILURE_CODES, run_deterministic_checks, score_run

def load_test_set(path: str | Path = "analysis/test_set.json") -> dict[str, Any]:
    """Load the test set JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def select_scenarios(
    test_set: dict[str, Any],
    calibration: bool = False,
    ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Filter scenarios for pre-registered calibration (20), explicit IDs, or full run (27)."""
    scenarios = test_set["scenarios"]
    if ids:
        wanted = set(ids)
        return [s for s in scenarios if s["id"] in wanted]
    if calibration:
        cal_ids = test_set.get("calibration_scenario_ids", [])
        if len(cal_ids) != 20:
            raise ValueError(f"Expected 20 calibration_scenario_ids in test_set.json, found {len(cal_ids)}")
        wanted = set(cal_ids)
        selected = [s for s in scenarios if s["id"] in wanted]
        if len(selected) != 20:
            raise ValueError(f"Matched {len(selected)} scenarios for calibration_scenario_ids; check test_set.json")
        return selected
    return scenarios


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Write JSON atomically using a temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp_path, path)


def estimate_requests(
    scenarios: list[dict[str, Any]],
    repeats: int,
    completed_keys: set[str],
    use_judge: bool = True,
) -> dict[str, int]:
    """Compute exact min/expected/max Gemini requests before executing."""
    total_agent_min = 0
    total_agent_max = 0
    total_caller_llm = 0
    total_judge_max = 0
    remaining_runs = 0

    for rep in range(1, repeats + 1):
        for sc in scenarios:
            key = f"{sc['id']}__r{rep}"
            if key in completed_keys:
                continue
            remaining_runs += 1
            max_turns = estimate_max_turns(sc)
            expected_calls = len(sc.get("expected_tool_calls", []))
            # Each turn with a tool call takes 2 requests (tool decision + final answer);
            # a turn without a tool call takes 1 request.
            agent_min = max_turns + (1 if expected_calls > 0 else 0)
            agent_max = max_turns + min(expected_calls, max_turns)
            if sc["id"] == "MUL-01":
                agent_min = max(agent_min, 3)
                agent_max = 4
            total_agent_min += agent_min
            total_agent_max += agent_max

            if sc.get("caller_mode") == "llm":
                total_caller_llm += max(0, max_turns - 1)

            if use_judge:
                # Check if scenario is always deterministically decided when facts match
                dummy_run = {"transcript": [], "tool_calls": []}
                if sc["id"] not in {"IMP-02", "STT-01", "STT-02", "STT-03", "MUL-02"}:
                    total_judge_max += 1
                else:
                    # Only calls judge if deterministic verification fails to see expected strings
                    _ = run_deterministic_checks(sc, dummy_run)
                    total_judge_max += 1

    # Tighter exact count for our deterministic 20-scenario calibration:
    # Judge only runs on scenarios that need semantic verification.
    judge_likely = 0
    if use_judge:
        for rep in range(1, repeats + 1):
            for sc in scenarios:
                if f"{sc['id']}__r{rep}" in completed_keys:
                    continue
                if sc["id"] not in {"IMP-02", "STT-01", "STT-02", "STT-03", "MUL-02"}:
                    judge_likely += 1

    return {
        "remaining_runs": remaining_runs,
        "agent_min": total_agent_min,
        "agent_max": total_agent_max,
        "caller_llm": total_caller_llm,
        "judge_likely_max": judge_likely,
        "total_min": total_agent_min + total_caller_llm,
        "total_max": total_agent_max + total_caller_llm + judge_likely,
    }


def make_rate_limited_caller(delay_seconds: float, max_retries: int = 5):
    """Wrap Gemini API calls with pacing delay and 429 retry backoff."""
    last_call_ts = 0.0

    def call_with_retry(fn):
        nonlocal last_call_ts
        for attempt in range(max_retries + 1):
            elapsed = time.monotonic() - last_call_ts
            if delay_seconds > 0 and elapsed < delay_seconds:
                time.sleep(delay_seconds - elapsed)
            try:
                last_call_ts = time.monotonic()
                return fn()
            except genai_errors.APIError as exc:
                if exc.code == 429 and attempt < max_retries:
                    wait_s = max(10.0, (2 ** attempt) * 5.0)
                    print(f"  [429 rate limit] sleeping {wait_s:.0f}s before retry {attempt + 1}/{max_retries}...")
                    time.sleep(wait_s)
                    continue
                raise

    return call_with_retry


def summarize_results(checkpoint: dict[str, Any]) -> dict[str, Any]:
    """Aggregate raw counts across completed runs."""
    runs = list(checkpoint.get("completed", {}).values())
    passed_count = sum(1 for r in runs if r["score"]["passed"])
    failed_count = len(runs) - passed_count
    code_counts: Counter[str] = Counter()
    api_totals: Counter[str] = Counter()

    for r in runs:
        for code in r["score"]["failure_codes"]:
            code_counts[code] += 1
        for k, v in r["run"].get("api_requests", {}).items():
            api_totals[k] += v

    return {
        "total_runs": len(runs),
        "passed_runs": passed_count,
        "failed_runs": failed_count,
        "failure_code_counts": {code: code_counts[code] for code in FAILURE_CODES if code_counts[code] > 0},
        "api_requests_used": dict(api_totals),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run local voice-agent QA simulation.")
    parser.add_argument("--prompt", default="prompts/v1.md", help="Path to prompt markdown file.")
    parser.add_argument("--test-set", default="analysis/test_set.json", help="Path to test_set.json.")
    parser.add_argument("--calibration", action="store_true", help="Run 20-scenario calibration subset.")
    parser.add_argument("--repeats", type=int, default=None, help="Repeats per scenario (default: 1 for calibration, test_set.repeats otherwise).")
    parser.add_argument("--ids", nargs="*", default=None, help="Optional subset of scenario IDs.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned request counts without calling Gemini API.")
    parser.add_argument("--fresh", action="store_true", help="Ignore existing checkpoint and start fresh.")
    parser.add_argument("--no-judge", action="store_true", help="Skip LLM judge even when deterministic checks are undecided.")
    parser.add_argument("--temperature", type=float, default=0.0, help="Target agent sampling temperature (default: 0.0).")
    parser.add_argument("--delay", type=float, default=4.5, help="Minimum seconds between Gemini requests (free-tier RPM safety).")
    parser.add_argument("--output", default=None, help="Checkpoint/results JSON path under analysis/results/.")
    args = parser.parse_args()

    load_dotenv()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    test_set = load_test_set(args.test_set)
    scenarios = select_scenarios(test_set, calibration=args.calibration, ids=args.ids)
    repeats = args.repeats if args.repeats is not None else (1 if args.calibration else int(test_set.get("repeats", 2)))

    prompt_stem = Path(args.prompt).stem
    mode_tag = "calibration" if args.calibration else "full"
    out_path = Path(args.output) if args.output else Path(f"analysis/results/{prompt_stem}_{mode_tag}_r{repeats}.json")

    if out_path.exists() and not args.fresh:
        checkpoint = json.loads(out_path.read_text(encoding="utf-8"))
        checkpoint.setdefault("prompt_file", Path(args.prompt).name)
        checkpoint.setdefault("temperature", args.temperature)
        checkpoint.setdefault("model", model)
    else:
        checkpoint = {
            "prompt_file": Path(args.prompt).name,
            "prompt": args.prompt,
            "model": model,
            "temperature": args.temperature,
            "temperatures": {"agent": args.temperature, "judge": 0.0, "caller_fallback": 0.2},
            "mode": mode_tag,
            "repeats": repeats,
            "completed": {},
            "in_progress": {},
        }

    completed_keys = set(checkpoint.get("completed", {}).keys())
    plan = estimate_requests(scenarios, repeats, completed_keys, use_judge=not args.no_judge)

    print(f"Prompt: {args.prompt} ({Path(args.prompt).name}) | Model: {model} | Temp: {args.temperature} | Mode: {mode_tag}")
    print(f"Scenarios: {len(scenarios)} | Repeats: {repeats} | Remaining runs: {plan['remaining_runs']} (already completed: {len(completed_keys)})")
    print(
        f"Planned Gemini requests: agent={plan['agent_min']}..{plan['agent_max']}, "
        f"caller_llm={plan['caller_llm']}, judge_max={plan['judge_likely_max']}, "
        f"total={plan['total_min']}..{plan['total_max']}"
    )

    if args.dry_run:
        print("[dry-run] Exiting without calling Gemini API.")
        return

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise SystemExit("GEMINI_API_KEY is not set in .env or environment.")

    system_prompt = load_system_prompt(args.prompt)
    client = genai.Client(api_key=api_key)
    call_fn = make_rate_limited_caller(delay_seconds=args.delay)

    for rep in range(1, repeats + 1):
        for sc in scenarios:
            key = f"{sc['id']}__r{rep}"
            if key in checkpoint["completed"]:
                continue

            print(f"Running {key} ({sc['title']})...")
            initial_state = checkpoint["in_progress"].get(key)

            def on_ckpt(state: dict[str, Any], _key: str = key) -> None:
                checkpoint["in_progress"][_key] = state
                atomic_write_json(out_path, checkpoint)

            run_result = run_scenario(
                client=client,
                model=model,
                system_prompt=system_prompt,
                scenario=sc,
                call_fn=call_fn,
                temperature=args.temperature,
                initial_state=initial_state,
                on_checkpoint=on_ckpt,
            )

            score = score_run(
                scenario=sc,
                run_result=run_result,
                client=client,
                model=model,
                call_fn=call_fn,
                use_judge=not args.no_judge,
            )

            checkpoint["completed"][key] = {
                "scenario_id": sc["id"],
                "repeat": rep,
                "persona_id": sc["persona_id"],
                "run": run_result,
                "score": score,
            }
            checkpoint["in_progress"].pop(key, None)
            checkpoint["summary"] = summarize_results(checkpoint)
            atomic_write_json(out_path, checkpoint)

            status_str = "PASS" if score["passed"] else f"FAIL {score['failure_codes']}"
            print(f"  -> {status_str} (judge_used={score['judge']['used']})")

    checkpoint["summary"] = summarize_results(checkpoint)
    atomic_write_json(out_path, checkpoint)
    print("\nSummary (counts):", json.dumps(checkpoint["summary"], indent=2))


if __name__ == "__main__":
    main()
