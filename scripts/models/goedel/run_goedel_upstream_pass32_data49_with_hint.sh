#!/usr/bin/env bash
# Wrapper to run Goedel upstream pass@32 with MC-derived prompt hints enabled.
#
# This keeps the original script behavior unchanged unless explicitly using this wrapper.
#
# Usage:
#   ./run_goedel_upstream_pass32_data49_with_hint.sh
#   ./run_goedel_upstream_pass32_data49_with_hint.sh --all
#   ./run_goedel_upstream_pass32_data49_with_hint.sh --all-pooled

set -euo pipefail

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
# PyTorch/torch.compile + Triton default to ~/.cache on AFS; keep compile caches on /export.
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-/export/jyuan98/.cache}"
export TORCHINDUCTOR_CACHE_DIR="${TORCHINDUCTOR_CACHE_DIR:-/export/jyuan98/.cache/torch/inductor}"
export TRITON_CACHE_DIR="${TRITON_CACHE_DIR:-/export/jyuan98/.cache/triton}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"

CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-3}"
export CUDA_VISIBLE_DEVICES


SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
BASE_SCRIPT="${SCRIPT_DIR}/run_goedel_upstream_pass32_data49.sh"
EXPORTER="${BENCH_ROOT}/scripts/models/deepseek_local/export_deepseek_rmaxts_jsonl.py"

if [[ ! -x "$BASE_SCRIPT" ]]; then
  echo "error: base script not found or not executable: $BASE_SCRIPT" >&2
  exit 1
fi
if [[ ! -f "$EXPORTER" ]]; then
  echo "error: exporter not found: $EXPORTER" >&2
  exit 1
fi

# Inject --use-mc-hint into exporter calls made by the base script.
python3() {
  if [[ "${1:-}" == "$EXPORTER" ]]; then
    shift
    command python3 "$EXPORTER" --use-mc-hint "$@"
    return
  fi
  command python3 "$@"
}

export -f python3
export EXPORTER

"$BASE_SCRIPT" "$@"
