#!/usr/bin/env python3
import argparse
import csv
import glob
import json
import os
import pickle
from typing import Any, Dict, List, Optional, Tuple


def safe_load_pickle(path: str) -> Any:
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception:
        return None


def clip(text: str, n: int = 800) -> str:
    if text is None:
        return ""
    t = text.replace("\r\n", "\n").strip()
    if len(t) <= n:
        return t
    return t[:n] + "\n...[truncated]..."


def pick_success_output(problem_dir: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Return (full_text, source_path) from success-*.pkl if present.
    """
    success_pkls = sorted(glob.glob(os.path.join(problem_dir, "success-*.pkl")))
    if not success_pkls:
        return None, None

    # use latest success artifact
    p = success_pkls[-1]
    obj = safe_load_pickle(p)
    if isinstance(obj, list) and obj:
        first = obj[0]
        if isinstance(first, dict):
            txt = first.get("proof_code") or first.get("proof") or first.get("output")
            if isinstance(txt, str):
                return txt, p
    return None, p


def pick_failure_output(problem_dir: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Best-effort extraction from run*/checkpoint.pkl yield_cache entries.
    Return (full_text, source_path).
    """
    run_dirs = sorted(glob.glob(os.path.join(problem_dir, "run*")))
    candidate = None
    candidate_src = None

    for rd in run_dirs:
        cp = os.path.join(rd, "checkpoint.pkl")
        if not os.path.isfile(cp):
            continue
        obj = safe_load_pickle(cp)
        if not isinstance(obj, dict):
            continue
        yc = obj.get("yield_cache")
        if not isinstance(yc, list) or not yc:
            continue

        # yield_cache often stores tuples like (model_output_text, meta_dict)
        for item in yc:
            text = None
            if isinstance(item, tuple) and item:
                if isinstance(item[0], str):
                    text = item[0]
            elif isinstance(item, str):
                text = item
            elif isinstance(item, dict):
                for k in ("proof_code", "output", "response", "text", "content"):
                    if isinstance(item.get(k), str):
                        text = item.get(k)
                        break

            if isinstance(text, str):
                if candidate is None or len(text) > len(candidate):
                    candidate = text
                    candidate_src = cp

    return candidate, candidate_src


def infer_logs_root(summary_path: str) -> str:
    # summary file lives in .../results/rmaxts_full_data49
    return os.path.dirname(os.path.abspath(summary_path))


def main() -> None:
    p = argparse.ArgumentParser(description="Extract success/failure model outputs for rmaxts summaries")
    p.add_argument("--summary-jsonl", required=True, help="rmaxts_upstream_summary*.jsonl path")
    p.add_argument(
        "--output-dir",
        default="",
        help="Output directory (default: <summary parent>/output_analysis_<summary_stem>)",
    )
    args = p.parse_args()

    summary_path = os.path.abspath(args.summary_jsonl)
    summary_parent = os.path.dirname(summary_path)
    stem = os.path.splitext(os.path.basename(summary_path))[0]
    out_dir = args.output_dir or os.path.join(summary_parent, f"output_analysis_{stem}")
    os.makedirs(out_dir, exist_ok=True)

    logs_root = infer_logs_root(summary_path)
    rows: List[Dict[str, Any]] = []

    with open(summary_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            name = rec.get("name")
            success = bool(rec.get("success"))
            result = rec.get("result")
            split = rec.get("split")
            variant = rec.get("variant")
            upstream_logs_dir = rec.get("upstream_logs_dir")
            log_folder = rec.get("log_folder")

            problem_dir = None
            if upstream_logs_dir and log_folder:
                cand = os.path.join(logs_root, upstream_logs_dir, log_folder)
                if os.path.isdir(cand):
                    problem_dir = cand

            output_text = None
            output_source = None
            if problem_dir:
                if success:
                    output_text, output_source = pick_success_output(problem_dir)
                else:
                    output_text, output_source = pick_failure_output(problem_dir)

            rows.append(
                {
                    "name": name,
                    "success": 1 if success else 0,
                    "result": result,
                    "split": split,
                    "variant": variant,
                    "upstream_logs_dir": upstream_logs_dir,
                    "log_folder": log_folder,
                    "problem_dir": problem_dir or "",
                    "output_source": output_source or "",
                    "output_excerpt": clip(output_text or "", 1000),
                    "output_full": output_text or "",
                }
            )

    # CSV: quick skim
    csv_path = os.path.join(out_dir, "per_problem_outputs.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "name",
                "success",
                "result",
                "split",
                "variant",
                "upstream_logs_dir",
                "log_folder",
                "problem_dir",
                "output_source",
                "output_excerpt",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    r["name"],
                    r["success"],
                    r["result"],
                    r["split"],
                    r["variant"],
                    r["upstream_logs_dir"],
                    r["log_folder"],
                    r["problem_dir"],
                    r["output_source"],
                    r["output_excerpt"],
                ]
            )

    # JSONL: full output text for deep inspection
    jsonl_path = os.path.join(out_dir, "per_problem_outputs_full.jsonl")
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Separate succeed/fail subsets
    succ_path = os.path.join(out_dir, "succeeded_outputs.jsonl")
    fail_path = os.path.join(out_dir, "failed_outputs.jsonl")
    with open(succ_path, "w", encoding="utf-8") as fs, open(fail_path, "w", encoding="utf-8") as ff:
        for r in rows:
            line = json.dumps(r, ensure_ascii=False) + "\n"
            if r["success"] == 1:
                fs.write(line)
            else:
                ff.write(line)

    total = len(rows)
    solved = sum(r["success"] for r in rows)
    with_output = sum(1 for r in rows if r["output_full"])
    print(f"rows={total} solved={solved} unsolved={total - solved} with_output={with_output}")
    print(csv_path)
    print(jsonl_path)
    print(succ_path)
    print(fail_path)


if __name__ == "__main__":
    main()
