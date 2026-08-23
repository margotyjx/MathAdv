#!/usr/bin/env bash
# InternLM proofsearch on data_4_9 (LeanDojo) with ONE Lake package and ONE git remote.
#
# Layout: export puts each category in BenchmarkData49/<category>.lean (already true). You build once.
#
# ONE-TIME (full data under data_4_9):
#   export BENCH_ROOT=/export/jyuan98/benchmarkdata_lean4/lean4_benchmark
#   python3 "$BENCH_ROOT/scripts/models/internlm/export_data49_leandojo_package.py" \
#     --data-dir "$BENCH_ROOT/data_4_9" --output "$BENCH_ROOT/leandojo_data49_package"
#   cd "$BENCH_ROOT/leandojo_data49_package"
#   export MATHLIB_NO_CACHE_ON_UPDATE=1   # if cache fetch fails
#   lake update && lake build
#   git init && git add -A && git commit -m "data49 full"
#   git remote add origin <YOUR_URL> && git push -u origin main
#   Re-run export with --repo-url / --repo-commit OR edit data49_leandojo.jsonl url+commit to match.
#
# FULL evaluation (all rows in data49_leandojo.jsonl):
#   export BENCH_ROOT=...
#   export DATA49_LEANDOJO_JSONL="$BENCH_ROOT/leandojo_data49_package/data49_leandojo.jsonl"
#   CUDA_VISIBLE_DEVICES=0 "$BENCH_ROOT/scripts/models/internlm/run_internlm_data49.sh"
#
# SMOKE (first 5 calculus problems only — SAME repo, NO re-export, NO second lake build):
#   python3 "$BENCH_ROOT/scripts/models/internlm/slice_data49_leandojo_jsonl.py" \
#     -i "$BENCH_ROOT/leandojo_data49_package/data49_leandojo.jsonl" \
#     -o "$BENCH_ROOT/leandojo_data49_package/data49_leandojo_smoke_calculus5.jsonl" \
#     --category calculus_4_9 --limit 5
#   export DATA49_LEANDOJO_JSONL="$BENCH_ROOT/leandojo_data49_package/data49_leandojo_smoke_calculus5.jsonl"
#   CUDA_VISIBLE_DEVICES=0 "$BENCH_ROOT/scripts/models/internlm/run_internlm_data49.sh"
#
# Default proofsearch output: ``$BENCH_ROOT/results/<MODEL_NAME with /→_>/internlm_plus_data49_shard<N>``
# (see run_internlm_plus_proofsearch.sh). Override OUTPUT_DIR to choose a different root.
#
# Override InternLM paths:
#   INTERNLM_MATH_ROOT, MODEL_NAME, OUTPUT_DIR, NUM_SHARDS, SHARD, etc.
#
# GPU selection (passed through to run_internlm_plus_proofsearch.sh):
#   CUDA_VISIBLE_DEVICES   default: 0  (e.g. 0,1 or 1)
#
set -euo pipefail

export ELAN_HOME=/export/jyuan98/elan
export PATH=/export/jyuan98/elan/bin:$PATH
export HF_HOME=/export/jyuan98/.cache
export HUGGINGFACE_HUB_CACHE=/export/jyuan98/.cache/huggingface/hub
export TRANSFORMERS_CACHE=/export/jyuan98/.cache/transformers
export XDG_CONFIG_HOME=/export/jyuan98/.config
export CACHE_DIR=/export/jyuan98/.cache/lean_dojo
export LD_LIBRARY_PATH="/export/jyuan98/miniconda3/envs/internlm_env/lib/python3.10/site-packages/nvidia/nccl/lib:${LD_LIBRARY_PATH:-}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-3}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
INTERNLM_MATH_ROOT="${INTERNLM_MATH_ROOT:-/export/jyuan98/InternLM-Math/minif2f}"

MODE="${MODE:-data49}"
DATA49_LEANDOJO_JSONL="${DATA49_LEANDOJO_JSONL:-$BENCH_ROOT/leandojo_data49_package/data49_leandojo_smoke_calculus5.jsonl}"

if [[ ! -f "$DATA49_LEANDOJO_JSONL" ]]; then
  echo "error: DATA49_LEANDOJO_JSONL not found: $DATA49_LEANDOJO_JSONL" >&2
  echo "  Export the full package first, or pass the path to a sliced JSONL." >&2
  exit 1
fi

export MODE
export DATA49_LEANDOJO_JSONL

exec "$BENCH_ROOT/scripts/models/internlm/run_internlm_plus_proofsearch.sh"
