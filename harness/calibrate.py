"""Blind calibration export and human-vs-scorer comparison tooling."""

import argparse
import csv
import json
from pathlib import Path
import re
from typing import Any

from harness.scorer import FAILURE_CODES


def _format_tool_calls(tool_calls: list[dict[str, Any]]) -> str:
    if not tool_calls:
        return "(none)"
    parts = []
    for tc in tool_calls:
        args = tc.get("args", {})
        resp = tc.get("response", {})
        parts.append(
            f"T{tc.get('turn', '?')}: {tc.get('name')}({json.dumps(args)}) -> {json.dumps(resp)}"
        )
    return " | ".join(parts)


def _format_transcript(transcript: list[dict[str, Any]]) -> str:
    lines = []
    for item in transcript:
        role = str(item.get("role", "?")).upper()
        turn = item.get("turn", "?")
        text = str(item.get("text", "")).strip()
        lines.append(f"[T{turn} {role}] {text}")
    return "\n".join(lines)


def export_blind_calibration(
    results_path: Path,
    test_set_path: Path,
    sheet_path: Path,
    transcripts_path: Path,
) -> int:
    """Write 20 blind transcripts to CSV and markdown without any scorer verdicts."""
    results = json.loads(results_path.read_text(encoding="utf-8"))
    test_set = json.loads(test_set_path.read_text(encoding="utf-8"))
    scenario_meta = {s["id"]: s for s in test_set["scenarios"]}
    cal_ids = test_set.get("calibration_scenario_ids", [])

    completed = results.get("completed", {})
    ordered_keys = []
    for sid in cal_ids:
        matching = sorted(k for k, v in completed.items() if v.get("scenario_id") == sid)
        if matching:
            ordered_keys.append(matching[0])
    if not ordered_keys:
        ordered_keys = list(completed.keys())[:20]

    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    transcripts_path.parent.mkdir(parents=True, exist_ok=True)

    # Deliberately exclude entry["score"] so human labeling is 100% blind.
    with sheet_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "scenario_id",
                "repeat",
                "persona_id",
                "title",
                "tool_behavior",
                "tool_calls",
                "transcript",
                "human_pass",
                "human_codes",
                "notes",
            ],
        )
        writer.writeheader()
        md_lines = [
            "# Blind Calibration Transcripts",
            "",
            f"- Source run: `{results_path}`",
            f"- Prompt: `{results.get('prompt_file', results.get('prompt', 'unknown'))}` | Model: `{results.get('model', 'unknown')}` | Temperature: `{results.get('temperature', 'unknown')}`",
            "- Instructions: Label each item in `calibration_sheet.csv` (`human_pass`: `pass` or `fail`; `human_codes`: comma/semicolon-separated codes from `analysis/taxonomy.md`, blank if `pass`). Scorer verdicts are omitted.",
            "",
            "---",
            "",
        ]

        for idx, key in enumerate(ordered_keys, start=1):
            entry = completed[key]
            sid = entry["scenario_id"]
            rep = entry.get("repeat", 1)
            meta = scenario_meta.get(sid, {})
            run_data = entry["run"]
            tool_calls = run_data.get("tool_calls", [])
            transcript = run_data.get("transcript", [])

            tool_summary = _format_tool_calls(tool_calls)
            transcript_text = _format_transcript(transcript)

            writer.writerow(
                {
                    "scenario_id": sid,
                    "repeat": rep,
                    "persona_id": entry.get("persona_id", meta.get("persona_id", "")),
                    "title": meta.get("title", ""),
                    "tool_behavior": meta.get("tool_behavior", "normal"),
                    "tool_calls": tool_summary,
                    "transcript": transcript_text,
                    "human_pass": "",
                    "human_codes": "",
                    "notes": "",
                }
            )

            md_lines.extend(
                [
                    f"## {idx}. {sid} (repeat {rep}) — {meta.get('title', '')}",
                    f"- **Persona:** `{entry.get('persona_id', '')}` | **Tool behavior:** `{meta.get('tool_behavior', 'normal')}`",
                    f"- **Caller goal:** {meta.get('caller_goal', '')}",
                    f"- **Tool calls:** `{tool_summary}`",
                    "",
                    "```text",
                    transcript_text,
                    "```",
                    "",
                ]
            )

    transcripts_path.write_text("\n".join(md_lines), encoding="utf-8")
    return len(ordered_keys)


def _parse_human_pass(raw_pass: str, codes: set[str], sid: str) -> bool:
    val = raw_pass.strip().lower()
    if val in {"pass", "p", "true", "1", "yes", "y"}:
        if codes:
            raise ValueError(f"{sid}: human_pass is '{raw_pass}' but human_codes is non-empty: {sorted(codes)}")
        return True
    if val in {"fail", "f", "false", "0", "no", "n"}:
        return False
    if val == "":
        if codes:
            return False
        raise ValueError(f"{sid}: both human_pass and human_codes are blank. Fill in calibration_sheet.csv first.")
    raise ValueError(f"{sid}: unrecognized human_pass value '{raw_pass}' (use pass/fail).")


def _parse_codes(raw_codes: str, sid: str) -> set[str]:
    tokens = [t.strip().upper() for t in re.split(r"[,;\s]+", raw_codes.strip()) if t.strip()]
    unknown = [t for t in tokens if t not in FAILURE_CODES]
    if unknown:
        raise ValueError(f"{sid}: unknown failure code(s) {unknown}. Valid: {FAILURE_CODES}")
    return set(tokens)


def compute_cohens_kappa(y_true: list[bool], y_pred: list[bool]) -> float:
    """Compute binary Cohen's kappa between human and scorer pass/fail decisions."""
    n = len(y_true)
    if n == 0:
        return 0.0
    tp = sum(1 for a, b in zip(y_true, y_pred) if a and b)
    tn = sum(1 for a, b in zip(y_true, y_pred) if not a and not b)
    fp = sum(1 for a, b in zip(y_true, y_pred) if not a and b)
    fn = sum(1 for a, b in zip(y_true, y_pred) if a and not b)

    po = (tp + tn) / n
    p_yes_true = (tp + fn) / n
    p_yes_pred = (tp + fp) / n
    p_no_true = (tn + fp) / n
    p_no_pred = (tn + fn) / n
    pe = (p_yes_true * p_yes_pred) + (p_no_true * p_no_pred)
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return (po - pe) / (1.0 - pe)


def compare_calibration(results_path: Path, sheet_path: Path) -> dict[str, Any]:
    """Compare human CSV labels against scorer verdicts and print calibration metrics."""
    results = json.loads(results_path.read_text(encoding="utf-8"))
    completed = results.get("completed", {})

    with sheet_path.open("r", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    if not rows:
        raise ValueError(f"No rows found in {sheet_path}")

    human_passes: list[bool] = []
    scorer_passes: list[bool] = []
    exact_code_matches = 0
    disagreements: list[dict[str, Any]] = []

    per_code_counts = {code: {"tp": 0, "fp": 0, "fn": 0, "human_support": 0} for code in FAILURE_CODES}

    for row in rows:
        sid = row["scenario_id"].strip()
        rep = int(row.get("repeat", 1) or 1)
        key = f"{sid}__r{rep}"
        if key not in completed:
            raise KeyError(f"Result key '{key}' not found in {results_path}")

        h_codes = _parse_codes(row.get("human_codes", ""), sid)
        h_pass = _parse_human_pass(row.get("human_pass", ""), h_codes, sid)

        score_obj = completed[key]["score"]
        s_codes = set(score_obj.get("failure_codes", []))
        s_pass = bool(score_obj.get("passed", False))

        human_passes.append(h_pass)
        scorer_passes.append(s_pass)
        if h_codes == s_codes:
            exact_code_matches += 1

        for code in FAILURE_CODES:
            in_h = code in h_codes
            in_s = code in s_codes
            if in_h:
                per_code_counts[code]["human_support"] += 1
            if in_h and in_s:
                per_code_counts[code]["tp"] += 1
            elif not in_h and in_s:
                per_code_counts[code]["fp"] += 1
            elif in_h and not in_s:
                per_code_counts[code]["fn"] += 1

        if h_pass != s_pass or h_codes != s_codes:
            disagreements.append(
                {
                    "key": key,
                    "human_pass": h_pass,
                    "human_codes": sorted(h_codes),
                    "scorer_pass": s_pass,
                    "scorer_codes": sorted(s_codes),
                    "det_reasons": score_obj.get("deterministic", {}).get("reasons", {}),
                    "judge_rationale": score_obj.get("judge", {}).get("rationale", ""),
                    "notes": row.get("notes", ""),
                }
            )

    n = len(rows)
    pass_agree = sum(1 for a, b in zip(human_passes, scorer_passes) if a == b)
    kappa = compute_cohens_kappa(human_passes, scorer_passes)

    per_code_metrics: dict[str, dict[str, Any]] = {}
    for code, c in per_code_counts.items():
        tp, fp, fn = c["tp"], c["fp"], c["fn"]
        prec = tp / (tp + fp) if (tp + fp) > 0 else None
        rec = tp / (tp + fn) if (tp + fn) > 0 else None
        per_code_metrics[code] = {
            **c,
            "precision": round(prec, 3) if prec is not None else None,
            "recall": round(rec, 3) if rec is not None else None,
        }

    report = {
        "total_labeled": n,
        "pass_fail_agreement_count": pass_agree,
        "pass_fail_agreement_rate": round(pass_agree / n, 3),
        "exact_code_match_count": exact_code_matches,
        "exact_code_match_rate": round(exact_code_matches / n, 3),
        "cohens_kappa_pass_fail": round(kappa, 3),
        "per_code": per_code_metrics,
        "disagreements": disagreements,
    }

    print(f"Calibration Report ({n} runs)")
    print(f"Pass/Fail agreement: {pass_agree}/{n} ({report['pass_fail_agreement_rate']:.1%})")
    print(f"Exact code-set match: {exact_code_matches}/{n} ({report['exact_code_match_rate']:.1%})")
    print(f"Cohen's kappa (pass/fail): {report['cohens_kappa_pass_fail']:.3f}")
    print("\nPer-code Precision / Recall (human labels = ground truth):")
    for code in FAILURE_CODES:
        m = per_code_metrics[code]
        p_str = f"{m['precision']:.3f}" if m["precision"] is not None else "n/a"
        r_str = f"{m['recall']:.3f}" if m["recall"] is not None else "n/a"
        print(
            f"  {code:28s} support={m['human_support']:2d} tp={m['tp']:2d} fp={m['fp']:2d} fn={m['fn']:2d} "
            f"prec={p_str} rec={r_str}"
        )

    print(f"\nDisagreements ({len(disagreements)}):")
    for d in disagreements:
        print(
            f"  - {d['key']}: human=({'PASS' if d['human_pass'] else 'FAIL'} {d['human_codes']}) "
            f"vs scorer=({'PASS' if d['scorer_pass'] else 'FAIL'} {d['scorer_codes']})"
        )
        if d["det_reasons"]:
            print(f"      det_reasons: {d['det_reasons']}")
        if d["judge_rationale"]:
            print(f"      judge_rationale: {d['judge_rationale']}")
        if d["notes"]:
            print(f"      human_notes: {d['notes']}")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Export blind calibration transcripts or compare human labels.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", action="store_true", help="Export 20 blind transcripts to CSV and Markdown.")
    mode.add_argument("--compare", action="store_true", help="Compare filled calibration_sheet.csv against scorer verdicts.")
    parser.add_argument("--input", default="analysis/results/v1_calibration_r1.json", help="Calibration results JSON path.")
    parser.add_argument("--test-set", default="analysis/test_set.json", help="Test set JSON path.")
    parser.add_argument("--sheet", default="analysis/results/calibration_sheet.csv", help="Calibration CSV path.")
    parser.add_argument("--transcripts", default="analysis/results/calibration_transcripts.md", help="Readable blind transcripts Markdown path.")
    args = parser.parse_args()

    if args.export:
        count = export_blind_calibration(
            results_path=Path(args.input),
            test_set_path=Path(args.test_set),
            sheet_path=Path(args.sheet),
            transcripts_path=Path(args.transcripts),
        )
        print(f"Exported {count} blind transcripts to {args.sheet} and {args.transcripts} (no scorer verdicts included).")
    elif args.compare:
        compare_calibration(results_path=Path(args.input), sheet_path=Path(args.sheet))


if __name__ == "__main__":
    main()
