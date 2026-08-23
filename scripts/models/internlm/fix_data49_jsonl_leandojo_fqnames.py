#!/usr/bin/env python3
"""Rewrite ``full_name`` in data49 LeanDojo JSONL for LeanDojo's traced AST.

Older exports used ``BenchmarkData49.<category>.<ns>.<thm>``; ``TracedFile.get_traced_theorem``
matches only ``<ns>.<thm>`` (in-file namespaces). This script strips the module prefix.

Usage::

  python3 scripts/fix_data49_jsonl_leandojo_fqnames.py -i path/to/data49_leandojo.jsonl -o path/out.jsonl
  python3 scripts/fix_data49_jsonl_leandojo_fqnames.py -i path/to/data49_leandojo.jsonl --in-place

"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def strip_module_prefix(file_path: str, full_name: str) -> str:
    stem = Path(file_path).stem
    prefix = f"BenchmarkData49.{stem}."
    if full_name.startswith(prefix):
        return full_name[len(prefix) :]
    return full_name


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-i", "--input", required=True, help="Input JSONL")
    ap.add_argument("-o", "--output", default="", help="Output JSONL (default: stdout)")
    ap.add_argument(
        "--in-place",
        action="store_true",
        help="Write back to -i (uses a temp file then replace)",
    )
    args = ap.parse_args()
    inp = Path(args.input)
    if not inp.is_file():
        print(f"error: not a file: {inp}", file=sys.stderr)
        return 1

    if args.in_place:
        out_path = inp.with_suffix(".jsonl.tmpfix")
    elif args.output:
        out_path = Path(args.output)
    else:
        out_path = None

    lines_out: list[str] = []
    n_fix = 0
    with inp.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            old = rec.get("full_name", "")
            fp = rec.get("file_path", "")
            new = strip_module_prefix(str(fp), str(old))
            if new != old:
                n_fix += 1
            rec["full_name"] = new
            lines_out.append(json.dumps(rec, ensure_ascii=False))

    text = "\n".join(lines_out) + ("\n" if lines_out else "")
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        if args.in_place:
            out_path.replace(inp)
        print(f"fixed {n_fix} full_name(s) -> {inp if args.in_place else out_path}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
