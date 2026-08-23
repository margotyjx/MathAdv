#!/usr/bin/env bash
# Re-run upstream DeepSeek-Prover-V1.5 prover.summarize on smoke RMaxTS logs under
# results/smoke_deepseek_eval_modes/ (success rate from success* files per problem).
#
# Required:
#   DEEPSEEK_PROVER_V15_ROOT — clone of DeepSeek-Prover-V1.5 (same as run_deepseek_upstream_rmaxts.sh)
#
# Optional (defaults match scripts/smoke_deepseek_eval_modes.sh):
#   SMOKE_ROOT — default: <lean4_benchmark>/results/smoke_deepseek_eval_modes
#   DEEPSEEK_RMAXTS_DATA_JSONL — default: $SMOKE_ROOT/rmaxts_step4_export.jsonl
#   DEEPSEEK_RMAXTS_LOG_DIR — default: $SMOKE_ROOT/rmaxts_upstream_logs
#   DEEPSEEK_RMAXTS_CONFIG — default: configs/deepseek_rmaxts/rmaxts_paper_reference.py
#   DEEPSEEK_RMAXTS_SPLIT — default: valid
#   DEEPSEEK_RMAXTS_DATA_REPEAT — default: 1
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
SMOKE_ROOT="${SMOKE_ROOT:-$BENCH_ROOT/results/smoke_deepseek_eval_modes}"

if [[ -z "${DEEPSEEK_PROVER_V15_ROOT:-}" ]]; then
  echo "error: set DEEPSEEK_PROVER_V15_ROOT to your DeepSeek-Prover-V1.5 clone" >&2
  exit 1
fi

JSONL="${DEEPSEEK_RMAXTS_DATA_JSONL:-$SMOKE_ROOT/rmaxts_step4_export.jsonl}"
LOG_DIR="${DEEPSEEK_RMAXTS_LOG_DIR:-$SMOKE_ROOT/rmaxts_upstream_logs}"
CONFIG="${DEEPSEEK_RMAXTS_CONFIG:-$BENCH_ROOT/configs/deepseek_rmaxts/rmaxts_paper_reference.py}"

for path in "$JSONL" "$LOG_DIR" "$CONFIG"; do
  if [[ ! -e "$path" ]]; then
    echo "error: missing path: $path" >&2
    exit 1
  fi
done

cd "$DEEPSEEK_PROVER_V15_ROOT"
export DEEPSEEK_RMAXTS_DATA_JSONL="$JSONL"
export DEEPSEEK_RMAXTS_SPLIT="${DEEPSEEK_RMAXTS_SPLIT:-valid}"
export DEEPSEEK_RMAXTS_DATA_REPEAT="${DEEPSEEK_RMAXTS_DATA_REPEAT:-1}"

exec python -m prover.summarize --config="$CONFIG" --log_dir="$LOG_DIR"
