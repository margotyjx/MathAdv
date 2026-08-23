#!/usr/bin/env python3
"""
Aggregate run_provers.py results.jsonl: pass/complete counts, generation_status histogram,
LoT extraction flags, and pass@k (lot_pass_at_k) when present.
"""

import argparse
import json
import statistics
import sys
from collections import Counter


def main():
    parser = argparse.ArgumentParser(description="Summarize results.jsonl from lean4_benchmark run_provers")
    parser.add_argument("results_jsonl", help="Path to results.jsonl")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON summary to stdout",
    )
    args = parser.parse_args()

    rows = []
    try:
        with open(args.results_jsonl, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except OSError as e:
        print(f"Error reading {args.results_jsonl}: {e}", file=sys.stderr)
        sys.exit(1)

    n = len(rows)
    if n == 0:
        print("No rows found.")
        sys.exit(0)

    complete = sum(1 for r in rows if r.get("complete"))
    passed = sum(1 for r in rows if r.get("pass"))
    status_hist = Counter(r.get("generation_status") or "" for r in rows)
    verify_times = [r.get("verify_time") or 0 for r in rows if r.get("verify_time") is not None]

    lot_pass_k = sum(1 for r in rows if r.get("lot_pass_at_k"))
    deepseek_pass_k = sum(1 for r in rows if r.get("deepseek_pass_at_k"))
    deepseek_rows = sum(1 for r in rows if "deepseek_pass_at_k" in r)
    deepseek_k_values = sorted({int(r.get("deepseek_k")) for r in rows if r.get("deepseek_k") is not None})
    unclosed = sum(1 for r in rows if (r.get("extraction_diagnostics") or {}).get("unclosed_output_fallback"))
    ext_nonempty = sum(
        1 for r in rows if (r.get("extraction_diagnostics") or {}).get("extracted_proof_nonempty")
    )

    summary = {
        "n": n,
        "complete": complete,
        "complete_rate": complete / n if n else 0.0,
        "pass": passed,
        "pass_rate": passed / n if n else 0.0,
        "generation_status": dict(status_hist),
        "verify_time_mean": statistics.mean(verify_times) if verify_times else None,
        "verify_time_median": statistics.median(verify_times) if verify_times else None,
        "lot_pass_at_k_true": lot_pass_k,
        "lot_pass_at_k_rate": lot_pass_k / n if n else 0.0,
        "deepseek_pass_at_k_true": deepseek_pass_k,
        "deepseek_pass_at_k_rate": (deepseek_pass_k / deepseek_rows) if deepseek_rows else None,
        "deepseek_k_values": deepseek_k_values,
        "unclosed_output_fallback_count": unclosed,
        "extracted_proof_nonempty_count": ext_nonempty,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
        return

    print(f"Problems: {n}")
    print(f"complete: {complete} ({100.0 * complete / n:.1f}%)")
    print(f"pass:     {passed} ({100.0 * passed / n:.1f}%)")
    if any("lot_pass_at_k" in r for r in rows):
        print(f"lot_pass_at_k (any attempt complete): {lot_pass_k} ({100.0 * lot_pass_k / n:.1f}%)")
    if deepseek_rows:
        k_label = ",".join(str(k) for k in deepseek_k_values) if deepseek_k_values else "K"
        print(
            f"deepseek_pass@{k_label} (any sample complete): "
            f"{deepseek_pass_k}/{deepseek_rows} ({100.0 * deepseek_pass_k / deepseek_rows:.1f}%)"
        )
    if verify_times:
        print(f"verify_time mean: {statistics.mean(verify_times):.3f}s median: {statistics.median(verify_times):.3f}s")
    print("generation_status:")
    for k, v in sorted(status_hist.items(), key=lambda x: -x[1]):
        print(f"  {k or '(empty)'}: {v}")
    if any(r.get("extraction_diagnostics") for r in rows):
        print(f"extraction: unclosed_output_fallback={unclosed}, extracted_proof_nonempty={ext_nonempty}")


if __name__ == "__main__":
    main()
