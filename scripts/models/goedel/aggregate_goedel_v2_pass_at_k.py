#!/usr/bin/env python3
"""
Union pass@k after self-correction: an origin_problem_id counts as solved if any
attempt in any round has compilation_result.complete (and not apply?/exact?),
matching src/summarize.py logic.

Reads per-round pairs:
  code_compilation_repl.json, full_records.json
  code_compilation_repl_corr1.json, full_records_corr1.json
  ...

Usage:
  python aggregate_goedel_v2_pass_at_k.py --run-dir /path/to/goedel_v2_32b_full_problems
  python aggregate_goedel_v2_pass_at_k.py --run-dir ... --input-jsonl .../goedel_v2_input_full_problems.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any


def _load_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _is_correct_row(row: dict[str, Any]) -> bool:
    cr = row.get("compilation_result") or {}
    if not cr.get("complete"):
        return False
    code = row.get("code") or ""
    if "apply?" in code or "exact?" in code:
        return False
    return True


def _round_suffixes(max_correction_rounds: int) -> list[str]:
    out = [""]
    for r in range(1, max_correction_rounds + 1):
        out.append(f"_corr{r}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Union pass@k across Goedel-V2 correction rounds")
    parser.add_argument("--run-dir", required=True, help="BASE_OUTPUT_DIR from the pipeline")
    parser.add_argument(
        "--input-jsonl",
        help="Optional: exported goedel_v2_input JSONL for total origin count",
    )
    parser.add_argument(
        "--max-correction-rounds",
        type=int,
        default=2,
        help="Must match MAX_CORRECTION_ROUNDS (rounds 0..N)",
    )
    args = parser.parse_args()

    base = args.run_dir.rstrip(os.sep)
    suffixes = _round_suffixes(args.max_correction_rounds)

    solved_origins: set[str] = set()
    seen_any = False

    for suf in suffixes:
        comp_path = os.path.join(base, f"code_compilation_repl{suf}.json")
        rec_path = os.path.join(base, f"full_records{suf}.json")
        if not os.path.isfile(comp_path):
            continue
        seen_any = True
        comp = _load_json(comp_path)
        recs = _load_json(rec_path) if os.path.isfile(rec_path) else []
        id_to_origin: dict[str, str] = {}
        for r in recs:
            pid = r.get("problem_id")
            oid = r.get("origin_problem_id")
            if pid and oid:
                id_to_origin[str(pid)] = str(oid)

        for row in comp:
            if not isinstance(row, dict):
                continue
            name = row.get("name")
            if not name or not _is_correct_row(row):
                continue
            oid = id_to_origin.get(str(name))
            if oid:
                solved_origins.add(oid)

    origins_total: set[str] = set()
    if args.input_jsonl and os.path.isfile(args.input_jsonl):
        with open(args.input_jsonl, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                oid = obj.get("origin_problem_id")
                if oid:
                    origins_total.add(str(oid))
    if not origins_total and os.path.isfile(os.path.join(base, "full_records.json")):
        recs0 = _load_json(os.path.join(base, "full_records.json"))
        for r in recs0:
            oid = r.get("origin_problem_id")
            if oid:
                origins_total.add(str(oid))

    n_solved = len(solved_origins)
    if origins_total:
        n_tot = len(origins_total)
        rate = n_solved / n_tot if n_tot else 0.0
    else:
        n_tot = None
        rate = None

    report = {
        "run_dir": base,
        "origins_solved_union": n_solved,
        "origin_ids_solved": sorted(solved_origins),
        "origins_total_from_input": len(origins_total) if origins_total else None,
        "pass_rate_union": rate,
        "found_compilation_outputs": seen_any,
    }

    out_path = os.path.join(base, "pass_at_k_union_summary.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    if origins_total:
        print(
            f"[aggregate_goedel_v2_pass_at_k] union solved {n_solved}/{n_tot} "
            f"({100.0 * rate:.2f}%) -> {out_path}",
            file=sys.stderr,
        )
    else:
        print(
            f"[aggregate_goedel_v2_pass_at_k] union solved origins={n_solved} "
            f"(total unknown; pass --input-jsonl) -> {out_path}",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
