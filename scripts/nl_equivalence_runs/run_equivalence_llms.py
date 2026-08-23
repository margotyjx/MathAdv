#!/usr/bin/env python3
"""
Run LLM judges on equivalence_tasks.jsonl (yes/no: same math / equivalent reasoning).
Reuses providers from scripts/run_llms.py; writes under results-dir/llm/<provider>_<model>/ like run_llms.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS_DIR = os.path.dirname(_SCRIPT_DIR)
_BENCH_ROOT = os.path.dirname(_SCRIPTS_DIR)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from benchmark_paths import category_folder_segment  # noqa: E402
from run_llms import (  # noqa: E402
    PROVIDERS,
    _parse_yes_no_answer,
    call_anthropic,
    call_deepseek,
    call_google,
    call_huggingface_causal_lm,
    call_openai,
    get_hf_causal_runner,
    normalize_hf_model_id,
)

RESULTS_DIR_DEFAULT = os.path.join(_BENCH_ROOT, "results")

EQUIVALENCE_SYSTEM = (
    "You judge whether two mathematical problem statements are equivalent in the sense that they "
    "ask for the same mathematical conclusion or can be solved using the same core mathematical reasoning.\n"
    "Reply with exactly one word: yes or no. No punctuation, no explanation."
)

EQUIVALENCE_USER_TEMPLATE = (
    "Statement A:\n{text_a}\n\nStatement B:\n{text_b}\n\n"
    "Are these two statements mathematically equivalent, or solvable with the same core mathematical reasoning?\n"
    "Reply with only yes or no."
)


def _write_raw(path: str, content: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as wf:
        wf.write(content if content is not None else "")
    return path


def _sanitize_folder(s: str) -> str:
    return str(s).replace("/", "_").replace(" ", "_")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LLM NL equivalence judging on equivalence_tasks.jsonl")
    parser.add_argument("--tasks", required=True, help="Path to equivalence_tasks.jsonl")
    parser.add_argument(
        "--results-dir",
        default=RESULTS_DIR_DEFAULT,
        help="Model root (same as run_llms --results-dir); outputs go under .../llm/<provider>_<model>/",
    )
    parser.add_argument("--provider", required=True, choices=list(PROVIDERS.keys()))
    parser.add_argument("--model", default=None, help="Override model id (default per provider)")
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help="Optional category subfolder under llm/... (repeat or comma-separated)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Process at most this many task lines")
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=64,
        help="Max new tokens (short yes/no answers)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip lines whose task_key already appears in equivalence_results.jsonl",
    )
    args = parser.parse_args()

    tasks_path = os.path.abspath(os.path.expanduser(args.tasks))
    if not os.path.isfile(tasks_path):
        print(f"error: --tasks not found: {tasks_path}", file=sys.stderr)
        sys.exit(2)

    key, default_model = PROVIDERS[args.provider]
    model_name = args.model or default_model
    provider_folder = _sanitize_folder(args.provider)
    model_folder = _sanitize_folder(model_name)
    results_subdir = os.path.join(args.results_dir, "llm", f"{provider_folder}_{model_folder}")
    cat_seg = category_folder_segment(args.category)
    if cat_seg:
        results_subdir = os.path.join(results_subdir, cat_seg)
    os.makedirs(results_subdir, exist_ok=True)

    results_path = os.path.join(results_subdir, "equivalence_results.jsonl")
    raw_subdir = os.path.join(results_subdir, "raw_outputs", "equivalence")

    done_keys: set = set()
    if args.resume and os.path.isfile(results_path):
        with open(results_path, "r", encoding="utf-8") as rf:
            for line in rf:
                line = line.strip()
                if not line:
                    continue
                try:
                    done_keys.add(json.loads(line).get("task_key"))
                except json.JSONDecodeError:
                    continue
        append_mode = True
    else:
        append_mode = False
        if os.path.isfile(results_path):
            os.remove(results_path)

    if key == "call_openai":
        def provider_fn(prompt, system, max_tokens=64):
            return call_openai(prompt, system, model=model_name, max_tokens=max_tokens)
    elif key == "call_deepseek":
        def provider_fn(prompt, system, max_tokens=64):
            return call_deepseek(prompt, system, model=model_name, max_tokens=max_tokens)
    elif key == "call_google":
        def provider_fn(prompt, system, max_tokens=64):
            return call_google(prompt, system, model=model_name, max_tokens=max_tokens)
    elif key == "call_huggingface":
        def provider_fn(prompt, system, max_tokens=64):
            return call_huggingface_causal_lm(prompt, system, model=model_name, max_tokens=max_tokens)
    else:
        def provider_fn(prompt, system, max_tokens=64):
            return call_anthropic(prompt, system, model=model_name, max_tokens=max_tokens)

    if key == "call_huggingface":
        print(
            f"[hf] Preloading model: {normalize_hf_model_id(model_name)}",
            file=sys.stderr,
            flush=True,
        )
        get_hf_causal_runner(model_name)

    mode = "a" if append_mode else "w"

    total = 0
    correct = 0
    parse_fail = 0
    lines_seen = 0
    with open(tasks_path, "r", encoding="utf-8") as tf, open(results_path, mode, encoding="utf-8") as outf:
        for line in tf:
            line = line.strip()
            if not line:
                continue
            if args.limit is not None and args.limit > 0 and lines_seen >= args.limit:
                break
            lines_seen += 1
            task = json.loads(line)
            tkey = task.get("task_key")
            if args.resume and tkey in done_keys:
                continue
            total += 1
            user = EQUIVALENCE_USER_TEMPLATE.format(text_a=task["text_a"], text_b=task["text_b"])
            gen_err = None
            try:
                raw = provider_fn(user, EQUIVALENCE_SYSTEM, max_tokens=args.max_tokens)
            except Exception as e:
                raw = ""
                gen_err = str(e)
            pred = _parse_yes_no_answer(raw)
            gold = bool(task["gold_yes"])
            if pred is None:
                parse_fail += 1
                ok = False
            else:
                ok = pred == gold
            if ok:
                correct += 1
            safe_key = str(tkey).replace(os.sep, "_").replace("/", "_")
            raw_path = _write_raw(os.path.join(raw_subdir, f"{safe_key}.txt"), raw or "")
            rec = {
                "task_key": tkey,
                "source_id": task.get("source_id"),
                "pair_index": task.get("pair_index"),
                "category": task.get("category"),
                "variant": task.get("variant"),
                "gold_yes": gold,
                "pred_yes": pred,
                "correct": ok,
                "model_output_path": raw_path,
                "raw_generation_preview": (raw[:200] + "...") if len(raw or "") > 200 else raw,
            }
            if gen_err:
                rec["generation_error"] = gen_err
            outf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            outf.flush()

    print(
        f"Equivalence judge {model_name}: {correct}/{total} correct "
        f"({parse_fail} non-yes/no parse failures)",
        file=sys.stderr,
    )
    print(f"Wrote {results_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
