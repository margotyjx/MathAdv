#!/usr/bin/env python3
"""Convert InternLM step-prover style results JSON to JSONL aligned with data49_rl DeepSeek results format."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def id_suffix_for_full_name(full_name: str | None) -> str:
    """Match DeepSeek: valid_<n>_main vs valid_<n>_transformed (task_type stays 'main')."""
    fn = full_name or ""
    is_tr = "_transformed." in fn or (
        "." in fn and fn.split(".", 1)[0].endswith("_transformed")
    )
    return "transformed" if is_tr else "main"


def convert(data: dict) -> list[dict]:
    run_args = data.get("args", {})
    model_id = run_args.get("model_name", "")
    temps = run_args.get("temperatures") or [None]
    temp0 = temps[0] if len(temps) == 1 else temps

    n_samples = run_args.get("num_samples")
    max_iters = run_args.get("max_iters")
    timeout_sec = run_args.get("timeout")

    rows: list[dict] = []
    for i, r in enumerate(data["results"]):
        ex = r.get("example", {})
        fp = ex.get("file_path", "")
        domain = fp.split("/")[-1].replace(".lean", "") if "/" in fp else "unknown"
        succ = bool(r.get("success", False))
        attempt_results = r.get("attempt_results") or []
        fr = None
        for ar in attempt_results:
            if not ar.get("success"):
                fr = ar.get("failure_reason")
                break
        if not succ and fr is None and attempt_results:
            fr = attempt_results[0].get("failure_reason")

        full_name = ex.get("full_name")
        suffix = id_suffix_for_full_name(full_name)
        rid = f"valid_{i}_{suffix}"
        is_tr = suffix == "transformed"

        stmt_preview = (ex.get("statement") or "")[:500]

        # Parallel to DeepSeek data49_rl lines: task_type is always "main" (see e.g. valid_192_transformed).
        rec = {
            "id": rid,
            "source_id": i,
            "task_type": "main",
            "internlm_prompt_style": "step_prover",
            "internlm_num_samples": n_samples,
            "internlm_k": n_samples,
            "internlm_pass_at_k": False,
            "internlm_nonempty_candidates": n_samples,
            "internlm_chosen_sample_index": None,
            "internlm_max_iters": max_iters,
            "internlm_timeout_sec": timeout_sec,
            "internlm_temperature": temp0,
            "model_id": model_id,
            "generation_status": "proved" if succ else "failed",
            "pass": succ,
            "complete": succ,
            "verify_time": None,
            "errors": [] if succ else [],
            "model_output_path": None,
            "model_input_path": None,
            "extracted_for_verification_path": None,
            "raw_generation_preview": None,
            "generated_preview": None,
            "benchmark_domain": domain,
            "full_name": full_name,
            "file_path": fp,
            "statement_preview": stmt_preview,
            "is_transformed": is_tr,
            "failure_reason": fr if not succ else None,
        }
        rows.append(rec)
    return rows


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, type=Path, help="results__*.json from InternLM runner")
    p.add_argument("--output", required=True, type=Path, help="aligned JSONL path")
    args = p.parse_args()

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    rows = convert(data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as out:
        for rec in rows:
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")

    n = len(rows)
    tr = sum(1 for r in rows if r["is_transformed"])
    passed = sum(1 for r in rows if r["pass"])
    print(f"Wrote {args.output} ({n} lines, {tr} transformed ids, {passed} pass)")


if __name__ == "__main__":
    main()
