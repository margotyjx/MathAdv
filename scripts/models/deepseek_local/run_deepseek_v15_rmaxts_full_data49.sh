#!/usr/bin/env bash
# Run DeepSeek-Prover-V1.5 RL + RMaxTS on full data_4_9 (all categories), then summarize.
#
# Usage:
#   bash scripts/run_deepseek_v15_rmaxts_full_data49.sh
#
# Optional env overrides:
#   BENCH_ROOT
#   DEEPSEEK_PROVER_V15_ROOT
#   OUT_ROOT
#   EXPORT_JSONL
#   DEEPSEEK_RMAXTS_CONFIG
#   DEEPSEEK_RMAXTS_SPLIT              (default: valid)
#   DEEPSEEK_RMAXTS_CATEGORY           (default: real_analysis_4_9; comma-separated accepted by exporter)
#   DEEPSEEK_RMAXTS_SAMPLE_NUM         (default: 128 = pass@128; set in script)
#   DEEPSEEK_RMAXTS_CONCURRENT_NUM     (optional; default min(sample_num, 32))
#   DEEPSEEK_RMAXTS_DATA_REPEAT        (default from config: 16)
#   RUN_SUMMARY                        (1 default; set 0 to skip summarize)
#   VLLM_NCCL_SO_PATH                  (auto-detected if unset)
#   CUDA_VISIBLE_DEVICES               (default: 0)
#
set -euo pipefail

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"

DEEPSEEK_PROVER_V15_ROOT="${DEEPSEEK_PROVER_V15_ROOT:-/export/jyuan98/DeepSeek-Prover-V1.5}"

TS="$(date +%Y-%m-%d_%H-%M-%S)"
OUT_ROOT="${OUT_ROOT:-$BENCH_ROOT/results/rmaxts_full_data49}"
EXPORT_JSONL="${EXPORT_JSONL:-$OUT_ROOT/full_all_categories.jsonl}"
export DEEPSEEK_RMAXTS_LOG_DIR="${DEEPSEEK_RMAXTS_LOG_DIR:-$OUT_ROOT/upstream_logs_${TS}}"

export DEEPSEEK_PROVER_V15_ROOT
export DEEPSEEK_RMAXTS_DATA_JSONL="$EXPORT_JSONL"
export DEEPSEEK_RMAXTS_CONFIG="${DEEPSEEK_RMAXTS_CONFIG:-$BENCH_ROOT/configs/deepseek_rmaxts/rmaxts_paper_reference.py}"
export DEEPSEEK_RMAXTS_SPLIT="${DEEPSEEK_RMAXTS_SPLIT:-valid}"
export DEEPSEEK_RMAXTS_CATEGORY="${DEEPSEEK_RMAXTS_CATEGORY:-real_analysis_4_9}"
# pass@K: K = sample_num for RMaxTS
export DEEPSEEK_RMAXTS_SAMPLE_NUM="${DEEPSEEK_RMAXTS_SAMPLE_NUM:-128}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-5}"
RUN_SUMMARY="${RUN_SUMMARY:-1}"

mkdir -p "$OUT_ROOT"

if [[ ! -d "$DEEPSEEK_PROVER_V15_ROOT" ]]; then
  echo "error: DeepSeek-Prover-V1.5 root not found: $DEEPSEEK_PROVER_V15_ROOT" >&2
  exit 1
fi
if [[ ! -f "$SCRIPT_DIR/export_deepseek_rmaxts_jsonl.py" ]]; then
  echo "error: export script not found under $SCRIPT_DIR" >&2
  exit 1
fi
if [[ ! -f "$SCRIPT_DIR/run_deepseek_upstream_rmaxts.sh" ]]; then
  echo "error: launch script not found under $SCRIPT_DIR" >&2
  exit 1
fi

# Auto-detect NCCL path for vLLM if user didn't pre-set it.
if [[ -z "${VLLM_NCCL_SO_PATH:-}" ]]; then
  NCCL_CANDIDATE="$(python - <<'PY'
import importlib.util
import os

spec = importlib.util.find_spec("nvidia")
if spec and spec.submodule_search_locations:
    base = spec.submodule_search_locations[0]
    cand = os.path.join(base, "nccl", "lib", "libnccl.so.2")
    print(cand if os.path.isfile(cand) else "")
else:
    print("")
PY
)"
  if [[ -f "$NCCL_CANDIDATE" ]]; then
    export VLLM_NCCL_SO_PATH="$NCCL_CANDIDATE"
    echo "Using VLLM_NCCL_SO_PATH=$VLLM_NCCL_SO_PATH"
  fi
fi

echo "=== 1) Export full data_4_9 (all categories) to JSONL ==="
EXPORT_ARGS=(
  --source prover
  --data-dir "$BENCH_ROOT/data_4_9"
  --output "$EXPORT_JSONL"
)
if [[ -n "${DEEPSEEK_RMAXTS_CATEGORY:-}" ]]; then
  EXPORT_ARGS+=(--category "$DEEPSEEK_RMAXTS_CATEGORY")
fi
python3 "$SCRIPT_DIR/export_deepseek_rmaxts_jsonl.py" "${EXPORT_ARGS[@]}"

echo "=== 2) Launch DeepSeek-Prover-V1.5 RMaxTS (pass@${DEEPSEEK_RMAXTS_SAMPLE_NUM}) ==="
"$SCRIPT_DIR/run_deepseek_upstream_rmaxts.sh"

if [[ "$RUN_SUMMARY" == "1" ]]; then
  echo "=== 3) Summarize ==="
  (
    cd "$DEEPSEEK_PROVER_V15_ROOT"
    python -m prover.summarize \
      --config="$DEEPSEEK_RMAXTS_CONFIG" \
      --log_dir="$DEEPSEEK_RMAXTS_LOG_DIR"
  )
fi

echo ""
echo "Done."
echo "Export JSONL: $EXPORT_JSONL"
echo "Logs:         $DEEPSEEK_RMAXTS_LOG_DIR"
