#!/usr/bin/env python3
"""
Build equivalence_tasks.jsonl: pairs of NL problem statements for math-equivalence judging.

Reads full_problems.jsonl (same layout as prepare_data.py / run_llms.py).
See plan: original problem vs transformed (gold yes) or vs other rows' problem in same category (gold no).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import defaultdict
from typing import Any, Dict, List, Optional

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS_DIR = os.path.dirname(_SCRIPT_DIR)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from run_llms import filter_problems_by_category, load_full_problems  # noqa: E402


def _strip_problem(row: Dict[str, Any]) -> Optional[str]:
    p = row.get("problem")
    if p is None:
        return None
    s = str(p).strip()
    return s if s else None


def _strip_transformed(row: Dict[str, Any]) -> Optional[str]:
    t = row.get("transformed_problem")
    if t is None:
        return None
    s = str(t).strip()
    return s if s else None


def _build_pairs_for_anchor(
    anchor: Dict[str, Any],
    pool: List[Dict[str, Any]],
    rng: random.Random,
) -> Optional[List[Dict[str, Any]]]:
    """
    pool: same-category rows excluding anchor, each with non-empty problem.
    Returns list of 3 task dicts (metadata without task_key) or None if skipped.
    """
    aid = anchor["id"]
    cat = anchor.get("category")
    orig = _strip_problem(anchor)
    if not orig:
        return None
    trans = _strip_transformed(anchor)
    out: List[Dict[str, Any]] = []

    if trans:
        if len(pool) < 2:
            return None
        d1, d2 = rng.sample(pool, 2)
        p1 = _strip_problem(d1)
        p2 = _strip_problem(d2)
        if not p1 or not p2:
            return None
        out.append(
            {
                "pair_index": 0,
                "gold_yes": True,
                "variant": "transform_1pos2neg",
                "text_a": orig,
                "text_b": trans,
                "distractor_source_id": None,
            }
        )
        out.append(
            {
                "pair_index": 1,
                "gold_yes": False,
                "variant": "transform_1pos2neg",
                "text_a": orig,
                "text_b": p1,
                "distractor_source_id": d1["id"],
            }
        )
        out.append(
            {
                "pair_index": 2,
                "gold_yes": False,
                "variant": "transform_1pos2neg",
                "text_a": orig,
                "text_b": p2,
                "distractor_source_id": d2["id"],
            }
        )
    else:
        if len(pool) < 3:
            return None
        d1, d2, d3 = rng.sample(pool, 3)
        p1, p2, p3 = _strip_problem(d1), _strip_problem(d2), _strip_problem(d3)
        if not p1 or not p2 or not p3:
            return None
        for i, (d, pb) in enumerate(zip((d1, d2, d3), (p1, p2, p3))):
            out.append(
                {
                    "pair_index": i,
                    "gold_yes": False,
                    "variant": "no_transform_3neg",
                    "text_a": orig,
                    "text_b": pb,
                    "distractor_source_id": d["id"],
                }
            )
    for t in out:
        t["source_id"] = aid
        t["category"] = cat
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Build NL equivalence task JSONL from full_problems.jsonl")
    parser.add_argument("--data-dir", required=True, help="Directory containing full_problems.jsonl")
    parser.add_argument("--out", required=True, help="Output equivalence_tasks.jsonl path")
    parser.add_argument("--seed", type=int, default=0, help="RNG seed for distractor sampling")
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help="Restrict to categories (repeat or comma-separated); same as run_llms.py",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of anchor rows to emit (by ascending id among eligible anchors)",
    )
    args = parser.parse_args()

    problems = load_full_problems(args.data_dir)
    problems = filter_problems_by_category(problems, args.category)

    by_cat: Dict[Any, List[Dict[str, Any]]] = defaultdict(list)
    for row in problems:
        cat = row.get("category")
        if cat is None:
            continue
        if _strip_problem(row) is None:
            continue
        by_cat[cat].append(row)

    anchors: List[Dict[str, Any]] = []
    for cat in sorted(by_cat.keys(), key=lambda x: str(x)):
        anchors.extend(sorted(by_cat[cat], key=lambda r: (r.get("id", 0),)))

    if args.limit is not None and args.limit > 0:
        anchors = anchors[: args.limit]

    rng = random.Random(args.seed)
    written = 0
    skipped = 0
    out_abs = os.path.abspath(args.out)
    out_parent = os.path.dirname(out_abs)
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fout:
        for anchor in anchors:
            cat = anchor["category"]
            peers = by_cat[cat]
            pool = [r for r in peers if r["id"] != anchor["id"]]
            triple = _build_pairs_for_anchor(anchor, pool, rng)
            if not triple:
                skipped += 1
                continue
            sid = anchor["id"]
            for item in triple:
                task_key = f"{sid}_eq_{item['pair_index']}"
                rec = {
                    "task_key": task_key,
                    **item,
                }
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                written += 1

    print(f"Wrote {written} pair-rows to {args.out} (anchors skipped: {skipped})", file=sys.stderr)


if __name__ == "__main__":
    main()
