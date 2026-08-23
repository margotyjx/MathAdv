#!/usr/bin/env python3
"""
Export data_4_9 JSONL to Goedel-Prover-V2 inference schema (lean4_code per row).

Each output line must include:
  - lean4_code: theorem ending with := by ... sorry (as in benchmark JSONL)
  - origin_problem_id: stable string (used by src/inference.py for grouping)

Modes:
  full_problems:     lean4_theorem + optional lean4_transformed_theorem
  prover_problems:   same keys, ids from row["id"]
  combined_prover:   original_theorem + optional transformed_theorem
  auto:              infer from --input filename or first row keys
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any, Iterator


def _strip_lines(s: str) -> str:
    return (s or "").strip()


def _ensure_by_sorry(lean: str) -> str:
    """
    Goedel inference uses split(':= by'); keep a single ':=' proof slot with sorry.
    Benchmark rows already use ':= by' + sorry; normalize admit/sorry on last slot if needed.
    """
    s = _strip_lines(lean)
    if not s:
        return ""
    lines = s.splitlines()
    for i, line in enumerate(lines):
        tok = line.strip()
        if tok not in {"sorry", "admit"}:
            continue
        j = i - 1
        while j >= 0 and not lines[j].strip():
            j -= 1
        if j >= 0 and re.search(r":=\s*$", lines[j]):
            lines[j] = re.sub(r":=\s*$", ":= by", lines[j])
        lines[i] = re.sub(r"^\s*(?:sorry|admit)\s*$", "  sorry", line)
    return "\n".join(lines).strip()


def _emit_rows_full(row: dict[str, Any]) -> Iterator[dict[str, Any]]:
    base_id = row.get("id")
    if base_id is None:
        return
    base_str = str(base_id).replace(os.sep, "_").replace("/", "_")
    lt = row.get("lean4_theorem")
    if isinstance(lt, str) and _strip_lines(lt):
        code = _ensure_by_sorry(lt)
        if code:
            oid = f"{base_str}_main"
            yield {
                "origin_problem_id": oid,
                "lean4_code": code,
                "category": row.get("category"),
                "source": "full_problems",
                "variant": "main",
            }
    ltr = row.get("lean4_transformed_theorem")
    if isinstance(ltr, str) and _strip_lines(ltr):
        code = _ensure_by_sorry(ltr)
        if code:
            oid = f"{base_str}_transformed"
            yield {
                "origin_problem_id": oid,
                "lean4_code": code,
                "category": row.get("category"),
                "source": "full_problems",
                "variant": "transformed",
            }


def _emit_rows_prover(row: dict[str, Any]) -> Iterator[dict[str, Any]]:
    pid = row.get("id")
    if pid is None:
        return
    oid_main = str(pid)
    lt = row.get("lean4_theorem")
    if isinstance(lt, str) and _strip_lines(lt):
        code = _ensure_by_sorry(lt)
        if code:
            yield {
                "origin_problem_id": oid_main,
                "lean4_code": code,
                "category": row.get("category"),
                "source": "prover_problems",
                "variant": "main",
            }
    ltr = row.get("lean4_transformed_theorem")
    if isinstance(ltr, str) and _strip_lines(ltr):
        code = _ensure_by_sorry(ltr)
        if code:
            # Second task: stable id — append suffix if id is like "0_main"
            base = oid_main
            if base.endswith("_main"):
                oid_t = base[:-5] + "_transformed"
            else:
                oid_t = f"{base}_transformed"
            yield {
                "origin_problem_id": oid_t,
                "lean4_code": code,
                "category": row.get("category"),
                "source": "prover_problems",
                "variant": "transformed",
            }


def _emit_rows_combined(row: dict[str, Any]) -> Iterator[dict[str, Any]]:
    base_id = row.get("id")
    if base_id is None:
        return
    base_str = str(base_id)
    ot = row.get("original_theorem")
    if isinstance(ot, str) and _strip_lines(ot):
        code = _ensure_by_sorry(ot)
        if code:
            yield {
                "origin_problem_id": f"{base_str}_original",
                "lean4_code": code,
                "category": row.get("category"),
                "source": "combined_prover_problems",
                "variant": "original",
            }
    tt = row.get("transformed_theorem")
    if isinstance(tt, str) and _strip_lines(tt):
        code = _ensure_by_sorry(tt)
        if code:
            yield {
                "origin_problem_id": f"{base_str}_transformed",
                "lean4_code": code,
                "category": row.get("category"),
                "source": "combined_prover_problems",
                "variant": "transformed",
            }


def _detect_mode(path: str, sample: dict[str, Any] | None) -> str:
    name = os.path.basename(path).lower()
    if "full_problems" in name:
        return "full_problems"
    if "prover_problems" in name and "combined" not in name:
        return "prover_problems"
    if "combined" in name:
        return "combined_prover"
    if sample:
        if "original_theorem" in sample:
            return "combined_prover"
        if "lean4_theorem" in sample and "task_type" in sample:
            return "prover_problems"
        if "lean4_theorem" in sample:
            return "full_problems"
    return "full_problems"


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Goedel-Prover-V2 lean4_code JSONL")
    parser.add_argument("--input", required=True, help="Input JSONL (data_4_9)")
    parser.add_argument("--output", required=True, help="Output JSONL path")
    parser.add_argument(
        "--format",
        choices=("auto", "full_problems", "prover_problems", "combined_prover"),
        default="auto",
    )
    parser.add_argument("--limit", type=int, default=0, help="Max output rows (0 = all)")
    args = parser.parse_args()

    with open(args.input, encoding="utf-8") as f:
        all_rows = [json.loads(ln) for ln in f if ln.strip()]
    sample = all_rows[0] if all_rows else None

    mode = args.format if args.format != "auto" else _detect_mode(args.input, sample)
    emitters = {
        "full_problems": _emit_rows_full,
        "prover_problems": _emit_rows_prover,
        "combined_prover": _emit_rows_combined,
    }
    emit = emitters[mode]

    n_out = 0
    lim = args.limit if args.limit and args.limit > 0 else None

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(args.output, "w", encoding="utf-8") as fout:
        for row in all_rows:
            for rec in emit(row):
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                n_out += 1
                if lim is not None and n_out >= lim:
                    break
            if lim is not None and n_out >= lim:
                break

    if not all_rows:
        print(f"[export_goedel_prover_v2_jsonl] warning: empty input {args.input}", file=sys.stderr)
    print(f"[export_goedel_prover_v2_jsonl] mode={mode} rows={n_out} -> {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
