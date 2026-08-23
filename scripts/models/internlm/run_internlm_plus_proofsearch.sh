#!/usr/bin/env bash
# Wrapper: InternLM-Math proofsearch driver (default ``proofsearch_internLM2-plus.py``),
# same flags as ``InternLM-Math/minif2f/scripts/eval_internLM2-plus_7b.sh`` (single shard by default).
#
# Other checkpoints: set ``PROOFSEARCH_SCRIPT`` and ``MODEL_NAME`` to a matching driver
# (prompt format must match the model), e.g.:
#   PROOFSEARCH_SCRIPT=proofsearch_internLM2.5-StepProver.py MODEL_NAME=internlm/... \\
#     MODE=data49 DATA49_LEANDOJO_JSONL=... ./scripts/models/internlm/run_internlm_plus_proofsearch.sh
#
# Modes:
#   MODE=minif2f  — miniF2F Lean 4 JSONL (default path below)
#   MODE=data49   — set DATA49_LEANDOJO_JSONL to ``data49_leandojo.jsonl`` from export_data49_leandojo_package.py
#
# Environment:
#   export GITHUB_ACCESS_TOKEN=...   # LeanDojo (see lean_dojo lean.py)
#   conda activate internlm_env      # vLLM + transformers + lean-dojo + torch
#   export CONTAINER=native          # if CONTAINER=docker but Docker is unavailable (common on clusters)
#
# For data_4_9 (full vs smoke JSONL slice, one Lake package), prefer:
#   scripts/run_internlm_data49.sh
#
# Examples:
#   ./scripts/models/internlm/run_internlm_plus_proofsearch.sh
#   MODE=data49 DATA49_LEANDOJO_JSONL=$BENCH_ROOT/leandojo_data49_package/data49_leandojo.jsonl \
#     CUDA_VISIBLE_DEVICES=0 ./scripts/models/internlm/run_internlm_plus_proofsearch.sh
#
# Default output (unless OUTPUT_DIR is set): ``$BENCH_ROOT/results/<model_id>/internlm_plus_<MODE>_shard<N>``
# where ``<model_id>`` is MODEL_NAME with ``/`` replaced by ``_`` (e.g. ``internlm_internlm2-math-plus-7b``).
# Override: ``export OUTPUT_DIR=...`` or ``BENCH_ROOT=...`` (default: parent of this ``scripts/`` directory).
#
set -euo pipefail

export ELAN_HOME=/export/jyuan98/elan
export PATH=/export/jyuan98/elan/bin:$PATH
export HF_HOME=/export/jyuan98/.cache
export HUGGINGFACE_HUB_CACHE=/export/jyuan98/.cache/huggingface/hub
export TRANSFORMERS_CACHE=/export/jyuan98/.cache/transformers
export XDG_CONFIG_HOME=/export/jyuan98/.config
export CACHE_DIR=/export/jyuan98/.cache/lean_dojo

# LeanDojo asserts Docker at import when CONTAINER=docker; many HPC nodes have no daemon.
if ! docker version >/dev/null 2>&1; then
  export CONTAINER=native
fi

INTERNLM_MATH_ROOT="${INTERNLM_MATH_ROOT:-/export/jyuan98/InternLM-Math/minif2f}"
_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "$_SCRIPT_DIR/../../.." && pwd)}"
MODE="${MODE:-minif2f}"
PROOFSEARCH_SCRIPT="${PROOFSEARCH_SCRIPT:-proofsearch_internLM2-plus.py}"

MODEL_NAME="${MODEL_NAME:-internlm/internlm2-math-plus-7b}"
MAX_ITERS="${MAX_ITERS:-100}"
NUM_SAMPLES="${NUM_SAMPLES:-32}"
TIMEOUT="${TIMEOUT:-600}"
SHARD="${SHARD:-0}"
NUM_SHARDS="${NUM_SHARDS:-1}"
TP_DEGREE="${TP_DEGREE:-1}"
OUTPUT_DIR="${OUTPUT_DIR:-}"
RESUME_FROM="${RESUME_FROM:-}"

cd "$INTERNLM_MATH_ROOT"

if [[ ! -f "$PROOFSEARCH_SCRIPT" ]]; then
  echo "error: PROOFSEARCH_SCRIPT not found: $INTERNLM_MATH_ROOT/$PROOFSEARCH_SCRIPT" >&2
  exit 1
fi

case "$MODE" in
  minif2f)
    DATASET_PATH="${MINIF2F_JSONL:-$INTERNLM_MATH_ROOT/data/minif2f-lean4.7.0.jsonl}"
    DATASET_NAME="${MINIF2F_DATASET_NAME:-minif2f-test}"
    ;;
  data49)
    if [[ -z "${DATA49_LEANDOJO_JSONL:-}" ]]; then
      echo "error: MODE=data49 requires DATA49_LEANDOJO_JSONL (exported LeanDojo JSONL)" >&2
      exit 1
    fi
    DATASET_PATH="$DATA49_LEANDOJO_JSONL"
    DATASET_NAME="${DATA49_DATASET_NAME:-minif2f-test}"
    ;;
  *)
    echo "error: MODE must be minif2f or data49 (got $MODE)" >&2
    exit 1
    ;;
esac

if [[ -z "$OUTPUT_DIR" ]]; then
  # Match proofsearch JSON naming: model id with org/repo slash -> underscore
  MODEL_SUBDIR="${MODEL_NAME//\//_}"
  OUTPUT_DIR="$BENCH_ROOT/results/$MODEL_SUBDIR/internlm_plus_${MODE}_shard${SHARD}"
fi

if [[ -n "$RESUME_FROM" && ! -e "$RESUME_FROM" ]]; then
  echo "error: RESUME_FROM not found: $RESUME_FROM" >&2
  exit 1
fi

echo "=== internlm proofsearch ==="
echo "script=$PROOFSEARCH_SCRIPT  MODE=$MODE  dataset_path=$DATASET_PATH  dataset_name=$DATASET_NAME"
echo "model=$MODEL_NAME  shard=$SHARD/$NUM_SHARDS  max_iters=$MAX_ITERS num_samples=$NUM_SAMPLES timeout=$TIMEOUT"
echo "output_dir=$OUTPUT_DIR"
if [[ -n "$RESUME_FROM" ]]; then
  echo "resume_from=$RESUME_FROM"
fi

BENCH_SCRIPTS="$(cd "$(dirname "$0")" && pwd)"
VERSIONS_SCRIPT="$BENCH_SCRIPTS/print_internlm_proofsearch_versions.py"
if [[ -f "$VERSIONS_SCRIPT" ]]; then
  python3 "$VERSIONS_SCRIPT" || true
else
  echo "note: optional $VERSIONS_SCRIPT missing (run from lean4_benchmark/scripts/ to print versions)" >&2
fi

RESUME_ARGS=()
if [[ -n "$RESUME_FROM" ]]; then
  RESUME_ARGS+=(--resume-from "$RESUME_FROM")
fi

python3 "$PROOFSEARCH_SCRIPT" \
  --model-name "$MODEL_NAME" \
  --dataset-name "$DATASET_NAME" \
  --dataset-path "$DATASET_PATH" \
  --shard "$SHARD" \
  --num-shards "$NUM_SHARDS" \
  --max-iters "$MAX_ITERS" \
  --num-samples "$NUM_SAMPLES" \
  --timeout "$TIMEOUT" \
  --temperatures 0.0 \
  --tp-degree "$TP_DEGREE" \
  --early-stop \
  "${RESUME_ARGS[@]}" \
  --output-dir "$OUTPUT_DIR"
