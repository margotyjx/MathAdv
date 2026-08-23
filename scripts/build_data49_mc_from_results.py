#!/usr/bin/env python3
"""
Build a Data49 MC-ready dataset directory (full_problems.jsonl) from source data_4_9,
optionally aligned to IDs observed in one or more prior benchmark results.jsonl files.
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any


def _read_jsonl(path: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def _parse_main_id_to_int(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, int):
        return v
    s = str(v).strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    # Data49 prover ids commonly look like "<n>_main".
    if s.endswith("_main"):
        lead = s[: -len("_main")]
        if lead.isdigit():
            return int(lead)
    return None


def _collect_allowed_source_ids(result_jsonl_paths: list[str]) -> set[int]:
    allowed: set[int] = set()
    for path in result_jsonl_paths:
        rows = _read_jsonl(path)
        for row in rows:
            sid = _parse_main_id_to_int(row.get("source_id"))
            if sid is not None:
                allowed.add(sid)
                continue
            sid = _parse_main_id_to_int(row.get("id"))
            if sid is not None:
                allowed.add(sid)
    return allowed


def _is_mc_ready(row: dict[str, Any]) -> bool:
    for key in ("problem", "question", "answer"):
        v = row.get(key)
        if v is None:
            return False
        if isinstance(v, str) and not v.strip():
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build a Data49 MC subset as a dataset directory containing full_problems.jsonl, "
            "optionally aligned to prior results.jsonl IDs."
        )
    )
    parser.add_argument(
        "--source-jsonl",
        default="/export/jyuan98/benchmarkdata_lean4/lean4_benchmark/data_4_9/full_problems.jsonl",
        help="Path to source Data49 full_problems.jsonl.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Output dataset directory (will contain full_problems.jsonl).",
    )
    parser.add_argument(
        "--results-jsonl",
        action="append",
        default=[],
        help=(
            "Path to prior results.jsonl used for ID alignment. Repeat flag for multiple files. "
            "When omitted, keeps all MC-ready rows."
        ),
    )
    parser.add_argument(
        "--category",
        action="append",
        default=[],
        help="Optional category filter; can be repeated or comma-separated.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Optional limit after filtering (0 means no limit).")
    args = parser.parse_args()

    rows = _read_jsonl(args.source_jsonl)
    rows = [r for r in rows if _is_mc_ready(r)]

    wanted_categories: set[str] = set()
    for item in args.category:
        for part in str(item).split(","):
            p = part.strip()
            if p:
                wanted_categories.add(p)
    if wanted_categories:
        rows = [r for r in rows if r.get("category") in wanted_categories]

    if args.results_jsonl:
        allowed_ids = _collect_allowed_source_ids(args.results_jsonl)
        rows = [r for r in rows if _parse_main_id_to_int(r.get("id")) in allowed_ids]

    rows.sort(key=lambda r: (r.get("category") or "", int(r.get("id", 10**9))))
    if args.limit and args.limit > 0:
        rows = rows[: args.limit]

    os.makedirs(args.output_dir, exist_ok=True)
    out_path = os.path.join(args.output_dir, "full_problems.jsonl")
    with open(out_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"source_jsonl={args.source_jsonl}")
    print(f"results_alignment_files={len(args.results_jsonl)}")
    print(f"kept_rows={len(rows)}")
    print(f"output_jsonl={out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
