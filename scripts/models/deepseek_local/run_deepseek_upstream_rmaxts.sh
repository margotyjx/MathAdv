#!/usr/bin/env bash
# Launch DeepSeek-Prover-V1.5 upstream RMaxTS from this benchmark's config templates.
#
# Required:
#   DEEPSEEK_PROVER_V15_ROOT  — path to cloned DeepSeek-Prover-V1.5 (with mathlib4 built)
#   DEEPSEEK_RMAXTS_DATA_JSONL — absolute path to JSONL from export_deepseek_rmaxts.py
#
# Optional:
#   DEEPSEEK_RMAXTS_CONFIG    — config .py path (default: smoke_rmaxts.py next to this script)
#   DEEPSEEK_RMAXTS_LOG_DIR    — log directory (default: $DEEPSEEK_PROVER_V15_ROOT/logs/benchmark_rmaxts)
#   CUDA_VISIBLE_DEVICES
#
set -euo pipefail

export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
# Prevent network HEAD/metadata checks when models/tokenizers are already cached.
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
DEFAULT_CONFIG="$BENCH_ROOT/configs/deepseek_rmaxts/smoke_rmaxts.py"

if [[ -z "${DEEPSEEK_PROVER_V15_ROOT:-}" ]]; then
  echo "Set DEEPSEEK_PROVER_V15_ROOT to your DeepSeek-Prover-V1.5 clone." >&2
  exit 1
fi
if [[ -z "${DEEPSEEK_RMAXTS_DATA_JSONL:-}" ]]; then
  echo "Set DEEPSEEK_RMAXTS_DATA_JSONL to the exported JSONL absolute path." >&2
  exit 1
fi

CONFIG="${DEEPSEEK_RMAXTS_CONFIG:-$DEFAULT_CONFIG}"
LOG_DIR="${DEEPSEEK_RMAXTS_LOG_DIR:-$DEEPSEEK_PROVER_V15_ROOT/logs/benchmark_rmaxts}"

export DEEPSEEK_RMAXTS_DATA_JSONL

if [[ -z "${DEEPSEEK_RMAXTS_MODEL_PATH:-}" ]] && [[ "${HF_HUB_OFFLINE:-0}" == "1" || "${TRANSFORMERS_OFFLINE:-0}" == "1" ]]; then
  DEEPSEEK_RMAXTS_MODEL_PATH="$(python - <<'PY'
import glob
import os

repo_cache = "models--deepseek-ai--DeepSeek-Prover-V1.5-RL"
hub_cache = os.environ.get("HUGGINGFACE_HUB_CACHE")
if not hub_cache:
    hf_home = os.environ.get("HF_HOME", "")
    hub_cache = os.path.join(hf_home, "huggingface", "hub") if hf_home else ""
snapshots_dir = os.path.join(hub_cache, repo_cache, "snapshots")
cands = sorted(glob.glob(os.path.join(snapshots_dir, "*")))
print(cands[-1] if cands else "")
PY
)"
  if [[ -n "$DEEPSEEK_RMAXTS_MODEL_PATH" ]]; then
    export DEEPSEEK_RMAXTS_MODEL_PATH
    echo "Resolved DEEPSEEK_RMAXTS_MODEL_PATH=$DEEPSEEK_RMAXTS_MODEL_PATH"
  else
    echo "error: offline mode is enabled but cached DeepSeek-Prover-V1.5-RL snapshot was not found." >&2
    echo "Set DEEPSEEK_RMAXTS_MODEL_PATH to a local model directory, or disable offline mode." >&2
    exit 1
  fi
fi

cd "$DEEPSEEK_PROVER_V15_ROOT"
# Upstream verifier reads LEAN_WORKSPACE / LAKE_PATH (see prover/lean/verifier.py).
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-$DEEPSEEK_PROVER_V15_ROOT/mathlib4}"
export LAKE_PATH="${LAKE_PATH:-lake}"

exec python -m prover.launch --config="$CONFIG" --log_dir="$LOG_DIR"
