#!/usr/bin/env python3
"""
Build a smaller LeanDojo JSONL from a *full* ``data49_leandojo.jsonl`` without re-exporting or rebuilding.

LeanDojo / InternLM use ``url`` + ``commit`` + ``file_path`` + ``full_name``. If the full JSONL was
generated from a package that already contains every category in ``BenchmarkData49/<category>.lean``,
you only need to **subset the rows** for a smoke run. Same repo, same ``lake build``, no second GitHub
project.

Examples::

  # First 5 theorems in calculus_4_9 (order matches the full export for that category)
  python3 slice_data49_leandojo_jsonl.py \\
    --input  "$BENCH_ROOT/leandojo_data49_package/data49_leandojo.jsonl" \\
    --output "$BENCH_ROOT/leandojo_data49_package/data49_leandojo_smoke_calculus5.jsonl" \\
    --category calculus_4_9 --limit 5

  # All calculus rows, no cap
  python3 slice_data49_leandojo_jsonl.py -i full.jsonl -o calculus.jsonl --category calculus_4_9
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", "-i", required=True, help="Full data49_leandojo.jsonl")
    ap.add_argument("--output", "-o", required=True, help="Where to write the subset JSONL")
    ap.add_argument(
        "--category",
        "-c",
        default="calculus_4_9",
        help="Category name (must match BenchmarkData49/<name>.lean). Default: calculus_4_9",
    )
    ap.add_argument(
        "--limit",
        "-n",
        type=int,
        default=None,
        help="Max rows after filter (default: no limit)",
    )
    args = ap.parse_args()

    in_path = Path(args.input)
    if not in_path.is_file():
        print(f"error: missing input {in_path}", file=sys.stderr)
        return 1

    expected_path = f"BenchmarkData49/{args.category}.lean"
    out: list[dict] = []
    with open(in_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            fp = row.get("file_path") or ""
            if fp != expected_path and not fp.endswith(f"/{args.category}.lean"):
                continue
            out.append(row)
            if args.limit is not None and len(out) >= args.limit:
                break

    if not out:
        print(
            f"error: no rows matched category={args.category!r} (expected file_path like {expected_path!r})",
            file=sys.stderr,
        )
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as wf:
        for row in out:
            wf.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"wrote {len(out)} rows -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
