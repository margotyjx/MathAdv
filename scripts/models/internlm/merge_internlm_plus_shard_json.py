#!/usr/bin/env python3
"""
Merge InternLM-Math proofsearch shard JSON outputs (results__<model>__<shard>.json)
into one list and print aggregate success rate.

Usage:
  python3 merge_internlm_plus_shard_json.py output/dir --pattern 'results__internlm_*__*.json'
  python3 merge_internlm_plus_shard_json.py shard0.json shard1.json ...
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List


def load_results(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    return payload.get("results", [])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "paths",
        nargs="*",
        help="JSON files or a single directory (use with --glob)",
    )
    ap.add_argument(
        "--glob",
        dest="glob_pat",
        default=None,
        help="If the only path is a directory, glob pattern relative to it (e.g. 'results__*.json')",
    )
    ap.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="With a single directory argument, collect results__*.json under all subdirectories",
    )
    args = ap.parse_args()
    files: List[str] = []
    if len(args.paths) == 1 and os.path.isdir(args.paths[0]):
        root = args.paths[0]
        if args.recursive:
            files = sorted(str(p) for p in Path(root).rglob("results__*.json"))
        elif args.glob_pat:
            files = sorted(glob.glob(os.path.join(root, args.glob_pat)))
    else:
        files = list(args.paths)
    if not files:
        print("no input files", file=sys.stderr)
        return 1
    merged: List[Dict[str, Any]] = []
    for fp in files:
        merged.extend(load_results(fp))
    n = len(merged)
    ok = sum(1 for r in merged if r.get("success"))
    print(f"files={len(files)} problems={n} success={ok} rate={ok/n:.4f}" if n else "empty")
    out_path = os.environ.get("MERGED_JSON_OUT")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as wf:
            json.dump({"results": merged, "sources": files}, wf, indent=2)
        print("wrote", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
