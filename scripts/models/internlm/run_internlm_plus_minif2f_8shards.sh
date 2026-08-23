#!/usr/bin/env bash
# Same layout as InternLM-Math/minif2f/scripts/eval_internLM2-plus_7b.sh:
# 8 background shards, one GPU index per shard (CUDA_VISIBLE_DEVICES=0..7).
# Requires 8 GPUs. For a single GPU use run_internlm_plus_proofsearch.sh with NUM_SHARDS=1.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
INTERNLM_MATH_ROOT="${INTERNLM_MATH_ROOT:-/export/jyuan98/InternLM-Math/minif2f}"
MINIF2F_JSONL="${MINIF2F_JSONL:-$INTERNLM_MATH_ROOT/data/minif2f-lean4.7.0.jsonl}"
NAME="${NAME:-internLM2-plus-7b}"
OUTPUT_PARENT="${OUTPUT_PARENT:-$INTERNLM_MATH_ROOT/output/${NAME}_minif2f_test}"
LOG_DIR="${LOG_DIR:-$INTERNLM_MATH_ROOT/logs}"

mkdir -p "$LOG_DIR" "$OUTPUT_PARENT"

export MODE=minif2f
export MINIF2F_JSONL
export MINIF2F_DATASET_NAME="${MINIF2F_DATASET_NAME:-minif2f-test}"
export NUM_SHARDS=8

for SHARD in 0 1 2 3 4 5 6 7; do
  export SHARD
  export CUDA_VISIBLE_DEVICES="$SHARD"
  export OUTPUT_DIR="$OUTPUT_PARENT/shard_${SHARD}"
  echo "launch shard $SHARD on GPU $SHARD -> $OUTPUT_DIR"
  # shellcheck disable=SC2094
  "$BENCH_ROOT/scripts/models/internlm/run_internlm_plus_proofsearch.sh" \
    &> "$LOG_DIR/${NAME}_shard${SHARD}.out" &
done

wait
echo "all shards finished; logs under $LOG_DIR ; merge with:"
echo "  python3 $BENCH_ROOT/scripts/models/internlm/merge_internlm_plus_shard_json.py $OUTPUT_PARENT --recursive"
