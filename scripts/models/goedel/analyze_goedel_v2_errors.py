#!/usr/bin/env python3
import argparse
import csv
import json
import os
import re
from collections import Counter, defaultdict


ROUND_SUFFIXES = ["", "_corr1", "_corr2"]


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_message(msg: str) -> str:
    if not msg:
        return "UNKNOWN"
    m = msg.strip().lower()
    if "timeout" in m:
        return "TIMEOUT"
    if "eof" in m:
        return "EOF"
    if "jsondecode" in m:
        return "JSON_DECODE"
    if "unsolved goals" in m:
        return "UNSOLVED_GOALS"
    if "type mismatch" in m:
        return "TYPE_MISMATCH"
    if "application type mismatch" in m:
        return "APPLICATION_TYPE_MISMATCH"
    if "unknown identifier" in m:
        return "UNKNOWN_IDENTIFIER"
    if "synthesize" in m and "instance" in m:
        return "TYPECLASS_INFERENCE"
    if "tactic" in m and "failed" in m:
        return "TACTIC_FAILED"
    if "rewrite" in m and "failed" in m:
        return "REWRITE_FAILED"
    # fallback to first phrase for coarse bucketing
    return re.split(r"[:\n]", msg.strip())[0][:140]


def read_input_origins(input_jsonl):
    origins = set()
    category_by_origin = {}
    with open(input_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            oid = str(obj.get("origin_problem_id"))
            origins.add(oid)
            category_by_origin[oid] = obj.get("category") or "UNKNOWN"
    return origins, category_by_origin


def is_union_solved(compilation_result, code_text):
    if not (compilation_result or {}).get("complete", False):
        return False
    code = code_text or ""
    return ("apply?" not in code) and ("exact?" not in code)


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)


def write_csv(path, headers, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def analyze_round(run_dir, suffix):
    comp_path = os.path.join(run_dir, f"code_compilation_repl{suffix}.json")
    rec_path = os.path.join(run_dir, f"full_records{suffix}.json")
    if not os.path.isfile(comp_path):
        return None

    comp_rows = load_json(comp_path)
    rec_rows = load_json(rec_path) if os.path.isfile(rec_path) else []

    pid_to_origin = {}
    pid_to_category = {}
    for rr in rec_rows:
        pid = rr.get("problem_id")
        oid = rr.get("origin_problem_id")
        if pid is not None and oid is not None:
            spid = str(pid)
            soid = str(oid)
            pid_to_origin[spid] = soid
            pid_to_category[spid] = rr.get("category") or "UNKNOWN"

    totals = {
        "total_rows": len(comp_rows),
        "complete": 0,
        "pass_not_complete": 0,
        "failed": 0,
        "bad_tactic_outputs": 0,
    }
    system_counter = Counter()
    lean_counter = Counter()
    by_category = defaultdict(lambda: {"total": 0, "complete": 0, "failed": 0})
    per_origin_success = Counter()

    for row in comp_rows:
        if not isinstance(row, dict):
            continue
        pid = str(row.get("name"))
        category = pid_to_category.get(pid, "UNKNOWN")
        by_category[category]["total"] += 1

        code = row.get("code") or ""
        if "apply?" in code or "exact?" in code:
            totals["bad_tactic_outputs"] += 1

        cr = row.get("compilation_result") or {}
        if cr.get("complete"):
            totals["complete"] += 1
            by_category[category]["complete"] += 1
        elif cr.get("pass"):
            totals["pass_not_complete"] += 1
            by_category[category]["failed"] += 1
        else:
            totals["failed"] += 1
            by_category[category]["failed"] += 1

        if cr.get("system_errors"):
            system_counter[normalize_message(cr.get("system_errors"))] += 1

        for e in cr.get("errors") or []:
            lean_counter[normalize_message(e.get("data", ""))] += 1

        oid = pid_to_origin.get(pid)
        if oid and is_union_solved(cr, code):
            per_origin_success[oid] += 1

    return {
        "suffix": suffix,
        "totals": totals,
        "system_counter": system_counter,
        "lean_counter": lean_counter,
        "by_category": by_category,
        "per_origin_success": per_origin_success,
    }


def main():
    p = argparse.ArgumentParser(description="Analyze Goedel V2 Lean error patterns")
    p.add_argument("--run-dir", required=True, help="Path to .../goedel_v2_32b_full_problems")
    p.add_argument(
        "--output-dir",
        default="",
        help="Output directory (default: <run-dir>/error_analysis)",
    )
    args = p.parse_args()

    run_dir = os.path.abspath(args.run_dir)
    output_dir = args.output_dir or os.path.join(run_dir, "error_analysis")
    ensure_dir(output_dir)

    input_jsonl = os.path.join(run_dir, "goedel_v2_input_full_problems.jsonl")
    if not os.path.isfile(input_jsonl):
        raise FileNotFoundError(f"missing input jsonl: {input_jsonl}")
    all_origins, input_category_by_origin = read_input_origins(input_jsonl)

    round_data = []
    union_success_count = Counter()
    for suffix in ROUND_SUFFIXES:
        r = analyze_round(run_dir, suffix)
        if r is None:
            continue
        round_data.append(r)
        union_success_count.update(r["per_origin_success"])

    solved_union = {oid for oid, c in union_success_count.items() if c > 0}
    unsolved_union = all_origins - solved_union

    # 1) union per-problem outcomes
    per_problem_rows = []
    for oid in sorted(all_origins):
        cc = union_success_count.get(oid, 0)
        per_problem_rows.append(
            [
                oid,
                input_category_by_origin.get(oid, "UNKNOWN"),
                cc,
                1 if cc > 0 else 0,
            ]
        )
    write_csv(
        os.path.join(output_dir, "per_problem_union_outcomes.csv"),
        ["origin_problem_id", "category", "correct_count_union", "answered_correctly_union"],
        per_problem_rows,
    )

    # 2) round summary
    round_summary_rows = []
    for r in round_data:
        t = r["totals"]
        round_name = "round0" if r["suffix"] == "" else r["suffix"].lstrip("_")
        round_summary_rows.append(
            [
                round_name,
                t["total_rows"],
                t["complete"],
                t["pass_not_complete"],
                t["failed"],
                t["bad_tactic_outputs"],
            ]
        )
    write_csv(
        os.path.join(output_dir, "round_summary.csv"),
        ["round", "total_rows", "complete", "pass_not_complete", "failed", "bad_tactic_outputs"],
        round_summary_rows,
    )

    # 3) top error patterns per round
    error_rows = []
    for r in round_data:
        round_name = "round0" if r["suffix"] == "" else r["suffix"].lstrip("_")
        for k, v in r["system_counter"].most_common(30):
            error_rows.append([round_name, "system_error", k, v])
        for k, v in r["lean_counter"].most_common(50):
            error_rows.append([round_name, "lean_error", k, v])
    write_csv(
        os.path.join(output_dir, "error_patterns_by_round.csv"),
        ["round", "error_type", "pattern", "count"],
        error_rows,
    )

    # 4) category breakdown by round
    cat_rows = []
    for r in round_data:
        round_name = "round0" if r["suffix"] == "" else r["suffix"].lstrip("_")
        for cat, vals in sorted(r["by_category"].items()):
            total = vals["total"]
            complete = vals["complete"]
            failed = vals["failed"]
            rate = (complete / total) if total else 0.0
            cat_rows.append([round_name, cat, total, complete, failed, f"{rate:.6f}"])
    write_csv(
        os.path.join(output_dir, "category_breakdown_by_round.csv"),
        ["round", "category", "total_attempts", "complete_attempts", "failed_attempts", "complete_rate"],
        cat_rows,
    )

    # 5) trajectory summary
    round_solved_sets = []
    for r in round_data:
        solved = {oid for oid, c in r["per_origin_success"].items() if c > 0}
        round_solved_sets.append(solved)

    newly_solved_rows = []
    seen = set()
    for idx, solved in enumerate(round_solved_sets):
        round_name = "round0" if idx == 0 else f"corr{idx}"
        new = solved - seen
        seen |= solved
        newly_solved_rows.append([round_name, len(new), len(seen)])
    write_csv(
        os.path.join(output_dir, "trajectory_newly_solved.csv"),
        ["round", "newly_solved_origins", "cumulative_solved_origins"],
        newly_solved_rows,
    )

    # 6) markdown report
    report_path = os.path.join(output_dir, "analysis_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Goedel V2 Error Analysis\n\n")
        f.write(f"- Run dir: `{run_dir}`\n")
        f.write(f"- Total origins: **{len(all_origins)}**\n")
        f.write(f"- Union solved origins: **{len(solved_union)}**\n")
        f.write(f"- Union unsolved origins: **{len(unsolved_union)}**\n\n")
        f.write("## Round Summary\n\n")
        for row in round_summary_rows:
            f.write(
                f"- `{row[0]}`: total={row[1]}, complete={row[2]}, "
                f"pass_not_complete={row[3]}, failed={row[4]}, bad_tactic_outputs={row[5]}\n"
            )
        f.write("\n## Top Error Patterns (per round)\n\n")
        for r in round_data:
            round_name = "round0" if r["suffix"] == "" else r["suffix"].lstrip("_")
            f.write(f"### {round_name}\n\n")
            f.write("Top system errors:\n")
            for k, v in r["system_counter"].most_common(10):
                f.write(f"- {k}: {v}\n")
            f.write("\nTop Lean errors:\n")
            for k, v in r["lean_counter"].most_common(15):
                f.write(f"- {k}: {v}\n")
            f.write("\n")
        f.write("## Generated Files\n\n")
        for name in [
            "per_problem_union_outcomes.csv",
            "round_summary.csv",
            "error_patterns_by_round.csv",
            "category_breakdown_by_round.csv",
            "trajectory_newly_solved.csv",
        ]:
            f.write(f"- `{os.path.join(output_dir, name)}`\n")

    print(report_path)
    print(os.path.join(output_dir, "per_problem_union_outcomes.csv"))
    print(os.path.join(output_dir, "error_patterns_by_round.csv"))


if __name__ == "__main__":
    main()
