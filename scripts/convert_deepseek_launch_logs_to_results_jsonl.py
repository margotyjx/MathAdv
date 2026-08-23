#!/usr/bin/env python3
"""
Convert upstream DeepSeek-Prover-V1.5 launch logs (success/failure *.pkl files)
into benchmark-style results.jsonl plus raw_outputs/prompts/extracted_for_verification.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import pickle
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from verify_lean4 import DEFAULT_HEADER  # noqa: E402


def load_jsonl(path: str) -> list[dict[str, Any]]:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _safe_read(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def _extract_problem_log_dir(log_dir: str, prob_idx: int, prob_name: str) -> str:
    return os.path.join(log_dir, f"{prob_idx}_{prob_name}")


def _load_sample_items(prob_log_dir: str) -> list[dict[str, Any]]:
    paths = sorted(glob.glob(os.path.join(prob_log_dir, "success-*.pkl"))) + sorted(
        glob.glob(os.path.join(prob_log_dir, "failure-*.pkl"))
    )
    items: list[dict[str, Any]] = []
    for p in paths:
        try:
            with open(p, "rb") as f:
                data = pickle.load(f)
            if isinstance(data, list):
                for it in data:
                    if isinstance(it, dict):
                        items.append(it)
        except Exception:
            continue
    return items


def _choose_best_item(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not items:
        return None
    # complete-first, then longest proof code.
    best = None
    best_score = -1
    for it in items:
        result = it.get("result") or {}
        proof_code = (it.get("proof_code") or "").strip()
        score = int(bool(result.get("complete"))) * 1_000_000 + len(proof_code)
        if score > best_score:
            best = it
            best_score = score
    return best


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert DeepSeek upstream launch logs to benchmark results.jsonl")
    parser.add_argument("--dataset-jsonl", required=True, help="JSONL used as DEEPSEEK_SAMPLING_DATA_JSONL")
    parser.add_argument("--log-dir", required=True, help="prover.launch --log_dir")
    parser.add_argument("--results-dir", required=True, help="Target benchmark results directory")
    parser.add_argument("--k", type=int, default=128, help="pass@K metadata (default 128)")
    parser.add_argument("--model-id", default=None, help="Model id metadata")
    parser.add_argument("--prompt-style", default="non_cot", choices=("non_cot", "cot"))
    args = parser.parse_args()

    os.makedirs(args.results_dir, exist_ok=True)
    raw_dir = os.path.join(args.results_dir, "raw_outputs")
    prompt_dir = os.path.join(args.results_dir, "prompts")
    extr_dir = os.path.join(args.results_dir, "extracted_for_verification")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)
    os.makedirs(extr_dir, exist_ok=True)

    rows = load_jsonl(args.dataset_jsonl)
    out_path = os.path.join(args.results_dir, "results.jsonl")
    if os.path.isfile(out_path):
        os.remove(out_path)

    for prob_idx, row in enumerate(rows):
        name = str(row.get("name", f"prob_{prob_idx}"))
        split = row.get("split", "")
        task_id = f"{split}_{name}" if split and not name.startswith(f"{split}_") else name
        prob_log_dir = _extract_problem_log_dir(args.log_dir, prob_idx, name)

        prompt = (
            "Complete the following Lean 4 code:\n\n```lean4\n"
            f"{row.get('header','')}{row.get('informal_prefix','')}{row.get('formal_statement','')}"
        )
        items = _load_sample_items(prob_log_dir)
        chosen = _choose_best_item(items)

        if chosen is None:
            proof_code = ""
            result = {"pass": False, "complete": False, "errors": [], "verify_time": 0.0}
            chosen_cost = None
        else:
            proof_code = chosen.get("proof_code") or ""
            result = chosen.get("result") or {"pass": False, "complete": False, "errors": []}
            sample_info = chosen.get("sample_info") or {}
            chosen_cost = sample_info.get("cost")

        nonempty_count = sum(int(bool((it.get("proof_code") or "").strip())) for it in items)
        pass_at_k = any(bool((it.get("result") or {}).get("complete")) for it in items)
        raw_text = proof_code if proof_code.strip() else "<EMPTY_GENERATION>"
        extracted = f"{row.get('header', DEFAULT_HEADER)}{row.get('formal_statement','')}{proof_code}"

        raw_path = os.path.join(raw_dir, f"{task_id}.txt")
        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        extr_path = os.path.join(extr_dir, f"{task_id}.lean")
        with open(raw_path, "w", encoding="utf-8") as f:
            f.write(raw_text)
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(prompt)
        with open(extr_path, "w", encoding="utf-8") as f:
            f.write(extracted)

        rec = {
            "id": task_id,
            "source_id": prob_idx,
            "task_type": "minif2f" if "minif2f" in os.path.basename(args.dataset_jsonl).lower() else "main",
            "deepseek_prompt_style": args.prompt_style,
            "deepseek_num_samples": args.k,
            "deepseek_k": args.k,
            "deepseek_pass_at_k": pass_at_k,
            "deepseek_nonempty_candidates": nonempty_count,
            "deepseek_chosen_sample_index": chosen_cost,
            "model_id": args.model_id,
            "generation_status": "body_inserted" if proof_code.strip() else "empty_generation",
            "pass": bool(result.get("complete", False)),
            "complete": bool(result.get("complete", False)),
            "verify_time": result.get("verify_time", 0.0),
            "errors": result.get("errors", []),
            "model_output_path": raw_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extr_path,
            "raw_generation_preview": (proof_code[:500] + "...") if len(proof_code) > 500 else proof_code,
            "generated_preview": (extracted[:500] + "...") if len(extracted) > 500 else extracted,
        }
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"Wrote converted benchmark results: {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
