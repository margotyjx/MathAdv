#!/usr/bin/env python3
"""
Smoke test + reporting helper for LeanOfThought on miniF2F.

1) Without GPU: validate JSONL and task shape (same as run_provers --minif2f-jsonl).
2) After a run: summarize results.jsonl and list failures (first Lean error line).

Full benchmark (GPU, vLLM, LoT):
  ./run_lot_minif2f.sh test 30
  # or
  python3 run_provers.py --model lean_of_thought --lot-search --lot-longcot \\
    --minif2f-jsonl /path/to/minif2f-lean4.7.0.jsonl --minif2f-split test --limit 30 ...

NL flags (match run_provers): ``--lot-nl-mode``, ``--minif2f-informal-jsonl`` (by full_name),
``--lot-problem-jsonl`` (by id, for data_4_9-style rows). Paper budgets: ``--lot-sample-preset``.

Aggregate:
  python3 summarize_results.py results/lean_of_thought_*_ma_search_minif2f_test/results.jsonl
"""

import argparse
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BENCH_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
PARENT_SCRIPTS = os.path.join(BENCH_ROOT, "scripts")
if PARENT_SCRIPTS not in sys.path:
    sys.path.insert(0, PARENT_SCRIPTS)

from run_provers import (  # noqa: E402
    enrich_problems_for_lot,
    load_lot_problem_sidecar_by_id,
    load_minif2f_informal_map,
    load_minif2f_tasks,
)


def main():
    p = argparse.ArgumentParser(description="miniF2F + LoT smoke / report")
    p.add_argument(
        "--minif2f-jsonl",
        default="/export/jyuan98/InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl",
        help="Path to minif2f-lean4.7.0.jsonl",
    )
    p.add_argument("--split", choices=("valid", "test", "all"), default="test")
    p.add_argument("--limit", type=int, default=None, help="Only show first N tasks in smoke mode")
    p.add_argument(
        "--results-jsonl",
        default=None,
        help="If set, print pass/complete summary and short failure reasons (no GPU).",
    )
    p.add_argument(
        "--lot-nl-mode",
        default="use_json",
        choices=("use_json", "name_only", "formal_fallback", "append_formal"),
        help="Same as run_provers --lot-nl-mode (applied after optional sidecars).",
    )
    p.add_argument(
        "--minif2f-informal-jsonl",
        default=None,
        help="Optional JSONL full_name → informal (same as run_provers).",
    )
    p.add_argument(
        "--lot-problem-jsonl",
        default=None,
        help="Optional JSONL id → text for prover_problems-style rows (same as run_provers).",
    )
    args = p.parse_args()

    if args.results_jsonl:
        return _report_results(args.results_jsonl)

    if not os.path.isfile(args.minif2f_jsonl):
        print(f"error: file not found: {args.minif2f_jsonl}", file=sys.stderr)
        sys.exit(1)

    tasks = load_minif2f_tasks(args.minif2f_jsonl, args.split)
    if args.minif2f_informal_jsonl:
        imap = load_minif2f_informal_map(args.minif2f_informal_jsonl)
        for t in tasks:
            fn = t.get("minif2f_full_name")
            if fn and fn in imap:
                t["problem"] = imap[fn]
    if args.lot_problem_jsonl:
        side = load_lot_problem_sidecar_by_id(args.lot_problem_jsonl)
        for t in tasks:
            tid = t.get("id")
            if tid is not None and str(tid) in side:
                t["problem"] = side[str(tid)]
    enrich_problems_for_lot(tasks, args.lot_nl_mode)
    n = len(tasks)
    print(f"Loaded {n} tasks from {args.minif2f_jsonl} (split={args.split})")
    if n == 0:
        sys.exit(1)
    for i, t in enumerate(tasks if args.limit is None else tasks[: args.limit]):
        print(f"  [{i}] id={t['id']!r} problem_field={t.get('problem')!r}")
    if args.limit is not None and n > args.limit:
        print(f"  ... ({n - args.limit} more)")
    print("OK: tasks compatible with run_provers --model lean_of_thought --minif2f-jsonl ...")
    return 0


def _report_results(path):
    if not os.path.isfile(path):
        print(f"error: not found: {path}", file=sys.stderr)
        sys.exit(1)
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    n = len(rows)
    comp = sum(1 for r in rows if r.get("complete"))
    pas = sum(1 for r in rows if r.get("pass"))
    pak = sum(1 for r in rows if r.get("lot_pass_at_k"))
    print(f"results: {path}")
    print(f"  n={n}  complete={comp}  pass={pas}  lot_pass_at_k={pak}")
    for r in rows:
        e = (r.get("errors") or [{}])[0]
        msg = (e.get("data") or "")[:120].replace("\n", " ")
        print(f"  {r.get('id')}: complete={r.get('complete')} status={r.get('generation_status')} err0={msg!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
