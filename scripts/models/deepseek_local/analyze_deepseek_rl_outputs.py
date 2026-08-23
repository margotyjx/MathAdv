#!/usr/bin/env python3
import argparse
import csv
import glob
import json
import os
import pickle
from typing import Any, Dict, List, Optional


def read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def clip(text: str, limit: int = 1000) -> str:
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    return t[:limit] + "\n...[truncated]..."


def safe_load_pickle(path: str) -> Any:
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception:
        return None


def pick_problem_dir(upstream_logs: str, source_id_original: Any, source_id: Any) -> str:
    sid0 = str(source_id_original)
    cands = glob.glob(os.path.join(upstream_logs, f"*_{sid0}_main"))
    if not cands:
        return ""
    # Prefer folder whose prefix matches source_id when available: "<prefix>_<sid0>_main"
    if source_id is not None:
        target_prefix = str(source_id)
        for c in cands:
            base = os.path.basename(c)
            prefix = base.split("_", 1)[0]
            if prefix == target_prefix:
                return c
    # fallback: newest
    cands.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return cands[0]


def extract_from_candidates(candidates: Any, chosen_idx: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "chosen_candidate_found": 0,
        "chosen_error_count": 0,
        "chosen_warning_count": 0,
        "chosen_system_error": "",
        "chosen_first_error": "",
        "chosen_proof_code_excerpt": "",
        "chosen_proof_code_full": "",
    }
    row = None
    if isinstance(candidates, list):
        try:
            idx = int(chosen_idx)
        except Exception:
            idx = -1
        if 0 <= idx < len(candidates):
            row = candidates[idx]
    elif isinstance(candidates, dict):
        # Some success pickles store a single sample dict.
        row = candidates

    if row is None:
        return out
    if not isinstance(row, dict):
        return out

    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    errs = result.get("errors") if isinstance(result.get("errors"), list) else []
    warns = result.get("warnings") if isinstance(result.get("warnings"), list) else []
    first_error = ""
    if errs:
        first = errs[0]
        if isinstance(first, dict):
            first_error = str(first.get("data", ""))
        else:
            first_error = str(first)

    proof_code = row.get("proof_code")
    proof_code = proof_code if isinstance(proof_code, str) else ""

    out.update(
        {
            "chosen_candidate_found": 1,
            "chosen_error_count": len(errs),
            "chosen_warning_count": len(warns),
            "chosen_system_error": str(result.get("system_errors") or ""),
            "chosen_first_error": first_error,
            "chosen_proof_code_excerpt": clip(proof_code, 1000),
            "chosen_proof_code_full": proof_code,
        }
    )
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Extract outputs and errors from deepseek_v15_no_rmaxts_compare/data49_rl")
    p.add_argument("--results-jsonl", required=True, help="Path to results__...jsonl")
    p.add_argument("--upstream-logs", required=True, help="Path to upstream_logs directory")
    p.add_argument("--output-dir", default="", help="Output directory (default: sibling folder under results root)")
    args = p.parse_args()

    results_jsonl = os.path.abspath(args.results_jsonl)
    upstream_logs = os.path.abspath(args.upstream_logs)
    stem = os.path.splitext(os.path.basename(results_jsonl))[0]
    parent = os.path.dirname(results_jsonl)
    out_dir = args.output_dir or os.path.join(parent, f"output_analysis_{stem}")
    os.makedirs(out_dir, exist_ok=True)

    rows: List[Dict[str, Any]] = []
    with open(results_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)

            source_id_original = rec.get("source_id_original", rec.get("source_id"))
            source_id = rec.get("source_id")
            problem_dir = pick_problem_dir(upstream_logs, source_id_original, source_id)

            output_text = read_text(rec.get("model_output_path", ""))
            input_text = read_text(rec.get("model_input_path", ""))
            extracted_text = read_text(rec.get("extracted_for_verification_path", ""))

            # Try to load candidate details from success/failure pickle in upstream folder.
            candidate_info: Dict[str, Any] = {
                "chosen_candidate_found": 0,
                "chosen_error_count": 0,
                "chosen_warning_count": 0,
                "chosen_system_error": "",
                "chosen_first_error": "",
                "chosen_proof_code_excerpt": "",
                "chosen_proof_code_full": "",
            }
            chosen_pickle = ""
            if problem_dir:
                # Prefer success/failure matching pass flag
                pass_flag = bool(rec.get("pass"))
                patt = "success-*.pkl" if pass_flag else "failure-*.pkl"
                pkls = sorted(glob.glob(os.path.join(problem_dir, patt)))
                if not pkls:
                    # fallback to any pkl
                    pkls = sorted(glob.glob(os.path.join(problem_dir, "*.pkl")))
                if pkls:
                    chosen_pickle = pkls[-1]
                    cands = safe_load_pickle(chosen_pickle)
                    candidate_info = extract_from_candidates(cands, rec.get("deepseek_chosen_sample_index"))

            row = {
                "id": rec.get("id"),
                "source_id": source_id,
                "source_id_original": source_id_original,
                "pass": 1 if rec.get("pass") else 0,
                "complete": 1 if rec.get("complete") else 0,
                "verify_time": rec.get("verify_time"),
                "generation_status": rec.get("generation_status"),
                "deepseek_chosen_sample_index": rec.get("deepseek_chosen_sample_index"),
                "deepseek_num_samples": rec.get("deepseek_num_samples"),
                "deepseek_pass_at_k": 1 if rec.get("deepseek_pass_at_k") else 0,
                "model_id": rec.get("model_id"),
                "from_result_file": rec.get("from_result_file", ""),
                "problem_dir": problem_dir,
                "chosen_pickle": chosen_pickle,
                "model_output_path": rec.get("model_output_path", ""),
                "model_input_path": rec.get("model_input_path", ""),
                "extracted_for_verification_path": rec.get("extracted_for_verification_path", ""),
                "raw_generation_preview": rec.get("raw_generation_preview", ""),
                "generated_preview": rec.get("generated_preview", ""),
                "result_errors_len_field": len(rec.get("errors") or []),
                "result_errors_field": rec.get("errors") or [],
                "model_output_excerpt": clip(output_text, 1000),
                "model_output_full": output_text,
                "model_input_excerpt": clip(input_text, 600),
                "extracted_for_verification_excerpt": clip(extracted_text, 600),
            }
            row.update(candidate_info)
            rows.append(row)

    csv_path = os.path.join(out_dir, "per_problem_outputs_and_errors.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "source_id_original",
                "pass",
                "complete",
                "verify_time",
                "deepseek_chosen_sample_index",
                "deepseek_num_samples",
                "deepseek_pass_at_k",
                "problem_dir",
                "chosen_pickle",
                "model_output_path",
                "model_output_excerpt",
                "result_errors_len_field",
                "chosen_candidate_found",
                "chosen_error_count",
                "chosen_warning_count",
                "chosen_system_error",
                "chosen_first_error",
                "chosen_proof_code_excerpt",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    r["id"],
                    r["source_id_original"],
                    r["pass"],
                    r["complete"],
                    r["verify_time"],
                    r["deepseek_chosen_sample_index"],
                    r["deepseek_num_samples"],
                    r["deepseek_pass_at_k"],
                    r["problem_dir"],
                    r["chosen_pickle"],
                    r["model_output_path"],
                    r["model_output_excerpt"],
                    r["result_errors_len_field"],
                    r["chosen_candidate_found"],
                    r["chosen_error_count"],
                    r["chosen_warning_count"],
                    r["chosen_system_error"],
                    r["chosen_first_error"],
                    r["chosen_proof_code_excerpt"],
                ]
            )

    full_jsonl = os.path.join(out_dir, "per_problem_outputs_and_errors_full.jsonl")
    with open(full_jsonl, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    succ_jsonl = os.path.join(out_dir, "succeeded_outputs_and_errors.jsonl")
    fail_jsonl = os.path.join(out_dir, "failed_outputs_and_errors.jsonl")
    with open(succ_jsonl, "w", encoding="utf-8") as fs, open(fail_jsonl, "w", encoding="utf-8") as ff:
        for r in rows:
            line = json.dumps(r, ensure_ascii=False) + "\n"
            if r["pass"] == 1:
                fs.write(line)
            else:
                ff.write(line)

    total = len(rows)
    passed = sum(r["pass"] for r in rows)
    with_model_output = sum(1 for r in rows if r.get("model_output_full"))
    with_chosen_err = sum(1 for r in rows if r.get("chosen_candidate_found") == 1)
    print(f"rows={total} pass={passed} fail={total-passed}")
    print(f"rows_with_model_output_text={with_model_output}")
    print(f"rows_with_chosen_candidate_from_pkl={with_chosen_err}")
    print(csv_path)
    print(full_jsonl)
    print(succ_jsonl)
    print(fail_jsonl)


if __name__ == "__main__":
    main()
