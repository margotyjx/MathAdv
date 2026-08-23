#!/usr/bin/env python3
"""
Run DeepSeek-Prover-V1.5 on the miniF2F Lean 4 JSONL (InternLM-Math format).

Default results directory: ``<lean4_benchmark>/results/deepseek_prover_v1_5/minif2f/``
(same layout as ``run_provers.py``: ``results.jsonl``, ``raw_outputs/``, ``prompts/``, ``extracted_for_verification/``).

Dataset: by default ``MINIF2F_LEAN4_JSONL`` or ``../../InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl``
relative to the benchmark root (488 problems: 244 valid + 244 test).

Requires: ``deepseek_v15_env`` (vLLM, GPU), ``LAKE_PATH``, ``LEAN_WORKSPACE`` compatible with the statements.
"""

import argparse
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BENCHMARK_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
PARENT_SCRIPTS = os.path.join(BENCHMARK_ROOT, "scripts")
if PARENT_SCRIPTS not in sys.path:
    sys.path.insert(0, PARENT_SCRIPTS)

from run_provers import (  # noqa: E402
    load_minif2f_tasks,
    run_deepseek_prover_v1_5,
)

DEEPSEEK_V15_VARIANTS = {
    "base": "deepseek-ai/DeepSeek-Prover-V1.5-Base",
    "sft": "deepseek-ai/DeepSeek-Prover-V1.5-SFT",
    "rl": "deepseek-ai/DeepSeek-Prover-V1.5-RL",
}


def apply_paper_no_rmaxts_preset(args):
    """
    Paper-aligned no-RMaxTS defaults based on upstream sampling configs:
    - cot prompt style
    - paper post-process enabled
    - 128 samples/problem
    - vLLM batch size 32
    """
    if args.deepseek_prompt_style is None:
        args.deepseek_prompt_style = "cot"
    if args.deepseek_paper_post_process is None:
        args.deepseek_paper_post_process = True
    if args.deepseek_num_samples is None:
        args.deepseek_num_samples = 128
    if args.vllm_batch_size is None:
        args.vllm_batch_size = 32
    return args


def resolve_default_minif2f_jsonl():
    env = os.environ.get("MINIF2F_LEAN4_JSONL")
    if env and os.path.isfile(env):
        return os.path.abspath(env)
    # benchmarkdata_lean4/lean4_benchmark -> ../../InternLM-Math/... from sibling checkout under e.g. jyuan98/
    candidate = os.path.abspath(
        os.path.join(BENCHMARK_ROOT, "..", "..", "InternLM-Math", "minif2f", "data", "minif2f-lean4.7.0.jsonl")
    )
    if os.path.isfile(candidate):
        return candidate
    return None


def main():
    default_out = os.path.join(BENCHMARK_ROOT, "results", "deepseek_prover_v1_5", "minif2f")
    parser = argparse.ArgumentParser(description="Evaluate DeepSeek-Prover-V1.5 on miniF2F (Lean 4 JSONL)")
    parser.add_argument(
        "--minif2f-jsonl",
        default=None,
        help="Path to minif2f-lean4.*.jsonl (default: MINIF2F_LEAN4_JSONL or InternLM-Math path next to benchmark)",
    )
    parser.add_argument("--split", choices=("valid", "test", "all"), default="all", help="Which split to run")
    parser.add_argument(
        "--results-dir",
        default=default_out,
        help=f"Output directory (default: {default_out})",
    )
    parser.add_argument("--limit", type=int, default=None, help="Max number of problems (for smoke tests)")
    parser.add_argument("--lake-path", default=None, help="lake binary (else LAKE_PATH or verify_lean4 default)")
    parser.add_argument("--lean-workspace", default=None, help="mathlib4 root (else LEAN_WORKSPACE)")
    parser.add_argument("--model-id", default=None, help="HuggingFace model id (default deepseek-ai/DeepSeek-Prover-V1.5-RL)")
    parser.add_argument(
        "--model-variant",
        choices=("base", "sft", "rl"),
        default="rl",
        help="DeepSeek-Prover-V1.5 variant shortcut (maps to HF model id unless --model-id is set)",
    )
    parser.add_argument("--cuda-visible-devices", default=None, help="e.g. 0 or 0,1")
    parser.add_argument(
        "--no-truncate-extra-decls",
        action="store_true",
        help="Keep model output past a second theorem/lemma/example (debug)",
    )
    parser.add_argument(
        "--deepseek-prompt-style",
        choices=("non_cot", "cot"),
        default=None,
        help="non_cot = quick_start style; cot = paper MODEL_FORMAT cot_prompt (default depends on preset)",
    )
    parser.add_argument(
        "--deepseek-paper-post-process",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable/disable truncation at first ``` after generation (upstream post_process_output)",
    )
    parser.add_argument(
        "--vllm-batch-size",
        type=int,
        default=None,
        help="Prompts per vLLM generate() call",
    )
    parser.add_argument(
        "--deepseek-num-samples",
        type=int,
        default=None,
        help="vLLM n: samples per problem; first Lean-complete proof is used (default 32)",
    )
    parser.add_argument(
        "--paper-no-rmaxts-preset",
        action="store_true",
        help="Apply paper-aligned no-RMaxTS defaults (cot prompt, post-process, n=128, batch=32)",
    )
    args = parser.parse_args()

    if args.paper_no_rmaxts_preset:
        args = apply_paper_no_rmaxts_preset(args)

    # Local-debug defaults when preset is off and corresponding flags are omitted.
    if args.deepseek_prompt_style is None:
        args.deepseek_prompt_style = "non_cot"
    if args.deepseek_paper_post_process is None:
        args.deepseek_paper_post_process = False
    if args.vllm_batch_size is None:
        args.vllm_batch_size = 1
    if args.deepseek_num_samples is None:
        args.deepseek_num_samples = 32

    jsonl = args.minif2f_jsonl or resolve_default_minif2f_jsonl()
    if not jsonl or not os.path.isfile(jsonl):
        print(
            "Error: miniF2F JSONL not found. Set --minif2f-jsonl or MINIF2F_LEAN4_JSONL to a file such as\n"
            "  InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl",
            file=sys.stderr,
        )
        sys.exit(1)

    problems = load_minif2f_tasks(jsonl, split=args.split)
    if args.limit is not None:
        problems = problems[: args.limit]

    os.makedirs(args.results_dir, exist_ok=True)
    results_jsonl = os.path.join(args.results_dir, "results.jsonl")
    if os.path.isfile(results_jsonl):
        os.remove(results_jsonl)

    if args.cuda_visible_devices is not None:
        os.environ["CUDA_VISIBLE_DEVICES"] = args.cuda_visible_devices

    kwargs = {
        "truncate_extra_decls": not args.no_truncate_extra_decls,
        "deepseek_prompt_style": args.deepseek_prompt_style,
        "paper_post_process": args.deepseek_paper_post_process,
        "vllm_batch_size": max(1, args.vllm_batch_size),
        "deepseek_num_samples": max(1, args.deepseek_num_samples),
    }
    kwargs["model_id"] = args.model_id or DEEPSEEK_V15_VARIANTS[args.model_variant]

    run_deepseek_prover_v1_5(
        problems,
        args.results_dir,
        limit=None,
        lake_path=args.lake_path,
        lean_workspace=args.lean_workspace,
        **kwargs,
    )


if __name__ == "__main__":
    main()
