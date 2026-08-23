#!/usr/bin/env python3
"""
Run baseline verification without any model generation.
It verifies original/transformed Lean4 theorems per source problem and writes
one combined result row per source problem.
"""

import os
import sys
import json
import argparse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from benchmark_paths import category_folder_segment
from verify_lean4 import verify_lean4_file, DEFAULT_HEADER


BENCHMARK_ROOT = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(BENCHMARK_ROOT, "data_4_9")
RESULTS_ROOT = os.path.join(BENCHMARK_ROOT, "results")


def filter_rows_by_category(rows, category_args):
    """If category_args is set, keep rows whose ``category`` is in the parsed set."""
    if not category_args:
        return rows
    wanted = set()
    for item in category_args:
        for part in str(item).split(","):
            p = part.strip()
            if p:
                wanted.add(p)
    if not wanted:
        return rows
    return [r for r in rows if r.get("category") in wanted]


def load_combined_problems(data_dir):
    path = os.path.join(data_dir, "combined_prover_problems.jsonl")
    if os.path.isfile(path):
        rows = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    # Backward-compatible fallback for older prepared data directories.
    path = os.path.join(data_dir, "prover_problems.jsonl")
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    by_source = {}
    for i, row in enumerate(rows):
        source_id = row.get("source_id", i)
        rec = by_source.setdefault(source_id, {
            "id": source_id,
            "source_id": source_id,
            "category": row.get("category"),
            "original_problem": None,
            "original_theorem": None,
            "transformed_problem": None,
            "transformed_theorem": None,
        })
        task_type = row.get("task_type", "main")
        if task_type == "transformed":
            rec["transformed_problem"] = row.get("problem")
            rec["transformed_theorem"] = row.get("lean4_theorem")
        else:
            rec["original_problem"] = row.get("problem")
            rec["original_theorem"] = row.get("lean4_theorem")
            rec["transformed_problem"] = row.get("transformed_problem")
            rec["transformed_theorem"] = row.get("lean4_transformed_theorem")
    return [by_source[k] for k in sorted(by_source.keys())]


def verify_theorem(theorem, lake_path=None, lean_workspace=None):
    if not theorem:
        return {
            "pass": None,
            "complete": None,
            "verify_time": None,
            "errors": None,
            "generated_preview": None,
        }
    code = DEFAULT_HEADER.strip() + "\n\n" + theorem.strip()
    v = verify_lean4_file(
        code,
        lake_path=lake_path,
        lean_workspace=lean_workspace,
        header="",
    )
    return {
        "pass": v.get("pass", False),
        "complete": v.get("complete", False),
        "verify_time": v.get("verify_time"),
        "errors": v.get("errors", []),
        "generated_preview": (code[:500] + "...") if len(code) > 500 else code,
    }


def main():
    parser = argparse.ArgumentParser(description="Verify baseline original/transformed theorems without model output")
    parser.add_argument(
        "--data-dir",
        default=DATA_DIR,
        help="Directory containing combined_prover_problems.jsonl (or prover_problems.jsonl fallback)",
    )
    parser.add_argument(
        "--out-dir",
        default=os.path.join(RESULTS_ROOT, "no_model_baseline"),
        help="Output directory under results/",
    )
    parser.add_argument("--lake-path", default=None, help="Path to lake binary")
    parser.add_argument("--lean-workspace", default=None, help="Path to Lean workspace for lake exe repl")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit for quick testing")
    parser.add_argument(
        "--out-file",
        default="results.jsonl",
        help="Output filename inside --out-dir (default: results.jsonl)",
    )
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help=(
            "Restrict to this problem category (``source_file`` stem, e.g. combinatorial_4_9). "
            "Repeat flag or use comma-separated values. Output goes under --out-dir/<category>/ when set."
        ),
    )
    args = parser.parse_args()

    rows = load_combined_problems(args.data_dir)
    rows = filter_rows_by_category(rows, args.category)
    out_dir = args.out_dir
    cat_seg = category_folder_segment(args.category)
    if cat_seg:
        out_dir = os.path.join(out_dir, cat_seg)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, args.out_file)
    if os.path.isfile(out_path):
        os.remove(out_path)

    original_pass_count = 0
    original_complete_count = 0
    transformed_pass_count = 0
    transformed_complete_count = 0
    transformed_total = 0
    total = 0

    for i, row in enumerate(rows):
        if args.limit is not None and i >= args.limit:
            break
        original = verify_theorem(
            row.get("original_theorem"),
            lake_path=args.lake_path,
            lean_workspace=args.lean_workspace,
        )
        transformed = verify_theorem(
            row.get("transformed_theorem"),
            lake_path=args.lake_path,
            lean_workspace=args.lean_workspace,
        )
        total += 1
        if original.get("pass"):
            original_pass_count += 1
        if original.get("complete"):
            original_complete_count += 1
        if transformed.get("pass") is not None:
            transformed_total += 1
            if transformed.get("pass"):
                transformed_pass_count += 1
            if transformed.get("complete"):
                transformed_complete_count += 1

        rec = {
            "id": row.get("id", row.get("source_id", i)),
            "source_id": row.get("source_id"),
            "category": row.get("category"),
            "original_problem": row.get("original_problem"),
            "original_theorem": row.get("original_theorem"),
            "original_pass": original.get("pass"),
            "original_complete": original.get("complete"),
            "original_verify_time": original.get("verify_time"),
            "original_errors": original.get("errors"),
            "original_generated_preview": original.get("generated_preview"),
            "transformed_problem": row.get("transformed_problem"),
            "transformed_theorem": row.get("transformed_theorem"),
            "transformed_pass": transformed.get("pass"),
            "transformed_complete": transformed.get("complete"),
            "transformed_verify_time": transformed.get("verify_time"),
            "transformed_errors": transformed.get("errors"),
            "transformed_generated_preview": transformed.get("generated_preview"),
        }
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(
        "Baseline (no model) original: "
        f"pass={original_pass_count}/{total}, complete={original_complete_count}/{total}"
    )
    print(
        "Baseline (no model) transformed: "
        f"pass={transformed_pass_count}/{transformed_total}, "
        f"complete={transformed_complete_count}/{transformed_total}"
    )
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    main()

