#!/usr/bin/env python3
"""Verify a JSONL file has LeanDojo columns expected by proofsearch_internLM2-plus.py."""
from __future__ import annotations

import argparse
import json
import sys

REQUIRED = ("url", "commit", "file_path", "full_name", "split")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("jsonl", help="Path to miniF2F-style JSONL")
    p.add_argument("--max-lines", type=int, default=5, help="How many lines to validate (default 5)")
    args = p.parse_args()
    missing_any = False
    with open(args.jsonl, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= args.max_lines:
                break
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            miss = [k for k in REQUIRED if not row.get(k)]
            if miss:
                print(f"line {i+1}: missing empty keys {miss!r}", file=sys.stderr)
                missing_any = True
            else:
                print(f"line {i+1}: ok full_name={row['full_name']!r} file_path={row['file_path']!r}")
    if missing_any:
        return 1
    print("schema check passed for sampled lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
